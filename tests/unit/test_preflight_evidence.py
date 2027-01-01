"""Real dispatch/reception with an explicit isolated pre-adapter fault.

No real CLI is failed or retried. Positive facts are produced by the production
gate and real file reads; race/error tests perturb inputs, not clean evidence.
"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench.collaboration.collaboration_service import CollaborationService, DispatchHalted
from workbench.execution.execution_inspection import read_attempt_snapshot
from workbench.execution.execution_runtime import Execution
from workbench.execution.execution_tracking import ExecutionTracker, SessionIdentity, StaleRun
from workbench.execution import preflight_evidence as evidence
from workbench.execution.preflight_evidence import ControlledPreflight, ControlledPreflightFailure
from workbench.execution.stop_start_arbitration import JobArbitration
import web_chat as web
from tests.fixtures.bound_cancellation import bound_cancellation


class PreflightEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.control = ControlledPreflight.create(self.root / 'scope')
        self.path = self.control.database
        # Nonempty rewritten text and a Windows executable-extension file are
        # essential: an empty-directory test misses path-stat/fstat differences.
        self.sample = self.control.workspace / 'material.txt'
        self.sample.write_bytes(b'first')
        self.sample.write_bytes('preserved 验证 material'.encode())
        (self.control.workspace / 'fixture.cmd').write_bytes(b'@echo off\r\n')
        self.selected_control = self.control
        self.service = CollaborationService(self.path, self.invoke, bound_cancellation(self.path),
                                             finalize_message=web.finalize_message)
        self.store = self.service.store
        for name, value in [('DB_PATH', self.path), ('SERVICE_INSTANCE_ID', 'preflight-fixture')]:
            self.enterContext(patch.object(web, name, value))
        self.enterContext(patch.object(web, 'resolve_working_directory', return_value=self.control.workspace))
        self.enterContext(patch.object(web, 'collaboration_service', return_value=self.service))
        self.selector = self.enterContext(patch.object(web, 'agent_worker',
            side_effect=AssertionError('Controlled gate must not enter an adapter')))
        original_begin = web.begin_execution
        def observe_begin(*args, **kwargs):
            self.execution = original_begin(*args, **kwargs)
            return self.execution
        self.enterContext(patch.object(web, 'begin_execution', side_effect=observe_begin))
        self.addCleanup(self.clear_runs)

    @staticmethod
    def clear_runs():
        with web.ACTIVE_RUNS_LOCK:
            web.ACTIVE_RUNS.clear()
            web.COLLAB_MESSAGES.clear()

    def invoke(self, *args, **kwargs):
        return web.invoke_collaboration(*args, **kwargs, preflight_control=self.selected_control)

    def create(self, *, agent='codex', dependency=False, job='job'):
        tasks = [dict(task_id='t', agent_id=agent, instruction='work', depends_on=['base'] if dependency else []),
                 dict(task_id='downstream', agent_id=agent, instruction='next', depends_on=['t'])]
        if dependency:
            tasks.insert(0, dict(task_id='base', agent_id='codex', instruction='base', depends_on=[]))
        self.store.create(job, 'Original request', dict(owner_id='codex', final_responder_id='codex', tasks=tasks))
        self.store.initialize(job)
        self.store.bind(job, 'room-' + job)
        with self.store.job_transaction(job) as db:
            if agent != 'codex':
                db.execute('INSERT INTO collab_authorizations VALUES (?,?)', (job, json.dumps([agent])))
            if dependency:
                db.execute("UPDATE collab_tasks SET state='completed',result='fixture prerequisite' WHERE job_id=? AND task_id='base'", (job,))

    def call(self, *, agent='codex', job='job'):
        return self.service.call(job, agent, 'collaborator', 'work', task_id='t')

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]

    def snapshot(self, job='job'):
        return read_attempt_snapshot(self.path, job)

    def fact(self, stage=evidence.FACT_STAGE):
        return next(item['details'] for item in self.snapshot()['evidence'] if item['stage'] == stage)

    def current(self):
        return self.snapshot()['current_u2_evaluation'][0]

    def boundary(self):
        return json.loads(self.rows('execution_runs')[0]['config_snapshot'])['collaboration_startup']['adapter_boundary']

    def assert_zero_retry(self, *, downstream_state='pending'):
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(len(self.rows('collab_calls')), 1)
        self.assertEqual([item['target_attempt'] for item in self.rows('collab_attempts')], [1])
        self.assertEqual(len(self.rows('execution_runs')), 1)
        self.assertEqual(len(self.rows('workbench_messages')), 1)
        downstream = next(item for item in self.rows('collab_tasks') if item['task_id'] == 'downstream')
        self.assertEqual(downstream['state'], downstream_state)

    def test_real_single_call_collects_and_settles_without_retry_or_downstream(self):
        self.create()
        before = self.sample.read_bytes()
        self.assertIsNone(self.call())
        self.selector.assert_not_called()
        self.assertEqual(self.sample.read_bytes(), before)
        self.assertEqual(self.rows('collab_calls')[0]['state'], 'failed')
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'failed')
        self.assertEqual(self.rows('workbench_messages')[0]['status'], 'failed')
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'failed')
        self.assertEqual(self.rows('execution_domains')[0]['state'], 'idle')
        self.assertIsNone(self.execution.dispatch_error)
        self.assertTrue(self.execution.released)
        self.assertEqual(self.boundary()['state'], 'blocked')
        fact = self.fact()
        self.assertEqual((fact['file_changes'], fact['external_effects']), ('absent', 'absent'))
        self.assertEqual(fact['file_evidence']['before']['sha256'], fact['file_evidence']['after']['sha256'])
        files = {item['path']: item for item in fact['file_evidence']['before']['entries']}
        self.assertEqual(files['material.txt']['sha256'], hashlib.sha256(before).hexdigest())
        self.assertIn('fixture.cmd', files)
        self.assertTrue(self.fact(evidence.QUALIFICATION_STAGE)['eligible'])
        current = self.current()
        self.assertTrue(current['eligible'])
        self.assertFalse(current['retry_allowed'])
        self.assertFalse(current['automatic_retry_enabled'])
        self.assertFalse(current['filesystem_rescanned'])
        self.assertTrue(current['future_execution_requires_revalidation'])
        management = fact['scope']['management_scope']
        self.assertTrue(management['paths_are_candidates_not_existence_claims'])
        self.assertFalse(management['driver_output']['created_by_this_attempt'])
        self.assertEqual(management['job_arbitration'], self.execution.arbitration.resource_descriptor())
        for candidate in management['sqlite_paths_may_write']:
            self.assertFalse(Path(candidate).resolve().is_relative_to(self.control.workspace.resolve()))
        if os.name == 'posix':
            lock = Path(management['job_arbitration']['path'])
            self.assertTrue(lock.is_file())
            self.assertFalse(lock.resolve().is_relative_to(self.control.workspace.resolve()))
        # Earlier generic stages remain unknown; the new fact never overwrites them.
        for item in self.snapshot()['evidence']:
            if item['stage'] not in {evidence.FACT_STAGE, evidence.QUALIFICATION_STAGE}:
                self.assertEqual(item['details']['file_changes'], 'unknown')
        self.assert_zero_retry()

    def test_duplicate_dispatch_reception_and_service_call_do_not_replay(self):
        self.create(); self.call()
        before = {table: self.rows(table) for table in ('collab_calls', 'collab_attempts', 'collab_attempt_evidence', 'execution_runs')}
        attempt = self.snapshot()['attempts'][0]
        call = self.rows('collab_calls')[0]
        for _ in range(2):
            repeated = web.invoke_collaboration('job', 'codex', 'collaborator', 'work', call_id=attempt['call_id'], preflight_control=self.control)
            self.assertEqual(repeated.message_id, attempt['message_id'])
            receipt = self.store.accept_result('job', attempt['call_id'], call['text'], error='failed',
                                             message_id=attempt['message_id'], failure_stage='transport')
            self.assertEqual(receipt.disposition, 'duplicate')
            with self.assertRaises(DispatchHalted):
                self.call()
        self.assertEqual({table: self.rows(table) for table in before}, before)
        self.selector.assert_not_called()
        self.assert_zero_retry()

    def test_default_worker_enters_before_execution_and_not_started_is_insufficient(self):
        self.create(); self.selected_control = None
        seen = []
        def worker(conversation, prompt, message, user):
            seen.append(self.boundary()['state'])
            return web.worker_reply(message, 'Natural temporary-looking error', 'failed')
        self.selector.side_effect = None
        self.selector.return_value = worker
        self.call()
        self.assertEqual(seen, ['entered'])
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'failed')
        self.assertFalse(self.current()['eligible'])
        self.assertIn('trusted_pre_adapter_evidence_missing', self.current()['reasons'])
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assert_zero_retry()

    def test_filesystem_difference_is_unknown_retained_and_not_attributed(self):
        self.create()
        original = evidence.capture_manifest
        count = 0
        residual = self.control.workspace / 'unattributed.txt'
        def capture(root):
            nonlocal count
            result = original(root)
            count += 1
            if count == 1:
                residual.write_bytes(b'concurrent unowned change')
            return result
        with patch.object(evidence, 'capture_manifest', side_effect=capture):
            self.call()
        fact = self.fact()
        self.assertEqual(fact['file_changes'], 'unknown')
        self.assertIn('unattributed.txt', fact['file_evidence']['changed_paths'])
        self.assertEqual(fact['file_evidence']['attribution'], 'unknown')
        self.assertEqual(residual.read_bytes(), b'concurrent unowned change')
        self.assertFalse(self.fact(evidence.QUALIFICATION_STAGE)['eligible'])
        self.assert_zero_retry()

    def test_unreadable_file_is_unknown_without_fallback_or_empty_clean(self):
        self.create()
        original = os.open
        def opened(path, *args, **kwargs):
            if Path(path) == self.sample:
                raise PermissionError('fixture read denied')
            return original(path, *args, **kwargs)
        with patch.object(evidence.os, 'open', side_effect=opened):
            self.call()
        self.assertEqual(self.fact()['file_changes'], 'unknown')
        self.assertEqual(self.fact()['file_evidence']['before']['reason'], 'PermissionError')
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_stop_during_scan_wins_before_seal_and_never_records_positive_fact(self):
        self.create()
        original = evidence.capture_manifest
        count = 0
        def capture(root):
            nonlocal count
            result = original(root)
            count += 1
            if count == 1:
                self.store.operate('job', 'room-job', 'stop-first', 'stop')
            return result
        with patch.object(evidence, 'capture_manifest', side_effect=capture):
            self.call()
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'cancelled')
        self.assertEqual(self.rows('workbench_messages')[0]['status'], 'cancelled')
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()
        self.assert_zero_retry(downstream_state='cancelled')

    def test_stop_after_seal_retains_fact_but_reception_cannot_be_eligible(self):
        self.create()
        original = Execution.before_adapter
        def stop_after(execution, control=None):
            try:
                return original(execution, control)
            except ControlledPreflightFailure:
                self.store.operate('job', 'room-job', 'stop-after', 'stop')
                raise
        with patch.object(Execution, 'before_adapter', stop_after):
            self.call()
        self.assertEqual(self.fact()['file_changes'], 'absent')
        self.assertFalse(self.fact(evidence.QUALIFICATION_STAGE)['eligible'])
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'cancelled')
        self.assertFalse(self.current()['eligible'])
        self.assert_zero_retry(downstream_state='cancelled')

    def _entry_during_scan(self, action):
        self.create()
        original = evidence.capture_manifest
        count = 0
        def capture(root):
            nonlocal count
            result = original(root)
            count += 1
            if count == 1:
                tracker = ExecutionTracker(self.path)
                action(tracker, self.execution.token)
            return result
        with patch.object(evidence, 'capture_manifest', side_effect=capture):
            self.call()
        self.assertEqual(self.boundary()['state'], 'entered')
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()
        self.assert_zero_retry()

    def test_other_tracker_legacy_selection_consumes_pending_before_seal(self):
        self._entry_during_scan(lambda tracker, token: tracker.select_legacy_session(token, 'codex'))
        snapshot = json.loads(self.rows('execution_runs')[0]['config_snapshot'])
        self.assertEqual(snapshot['legacy_selection']['adapter'], 'codex')

    def test_other_tracker_session_claim_consumes_pending_before_seal(self):
        identity = SessionIdentity('codex', 'fixture', 'configuration', str(self.control.workspace))
        self._entry_during_scan(lambda tracker, token: tracker.claim_session(token, identity))
        snapshot = json.loads(self.rows('execution_runs')[0]['config_snapshot'])
        self.assertEqual(snapshot['session_claim']['config_fingerprint'], 'configuration')

    def test_other_tracker_launch_snapshot_consumes_pending_before_seal(self):
        self._entry_during_scan(lambda tracker, token: tracker.set_launch_snapshot(token, {'executable': sys.executable}))

    def _other_run(self):
        tracker = ExecutionTracker(self.path)
        token = tracker.begin_run(agent_id='grok', conversation_id='other-room', instance_id='other-fixture',
            source_kind='workbench', source_message_id=9999, config_snapshot={},
            workspace_id=str(self.control.workspace), workspace_version=0)
        self.addCleanup(lambda: tracker.finish_run(token, outcome='failed', exit_evidence='not_started'))
        return token

    def test_other_active_run_before_scan_prevents_controlled_proof(self):
        self.create(); self._other_run(); self.call()
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_other_active_run_during_scan_prevents_sealing_proof(self):
        self.create()
        original = evidence.capture_manifest
        count = 0
        def capture(root):
            nonlocal count
            result = original(root)
            count += 1
            if count == 1:
                self._other_run()
            return result
        with patch.object(evidence, 'capture_manifest', side_effect=capture):
            self.call()
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_other_active_run_after_failure_invalidates_only_current_evaluation(self):
        self.create(); self.call()
        original = self.fact(evidence.QUALIFICATION_STAGE)
        self.assertTrue(original['eligible'])
        self._other_run()
        self.assertIn('controlled_scope_has_another_active_run', self.current()['reasons'])
        self.assertEqual(self.fact(evidence.QUALIFICATION_STAGE), original)
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    @unittest.skipUnless(os.name == 'posix', 'POSIX file-lock scope boundary')
    def test_actual_framework_lock_inside_workspace_cannot_be_excluded(self):
        self.create()
        lock_path = self.control.workspace / 'framework.lock'
        with patch.object(JobArbitration, '_lock_path', return_value=lock_path):
            self.call()
        self.assertTrue(lock_path.is_file())
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_blocked_cannot_reenter_resolver_session_snapshot_or_cli_probe(self):
        self.create()
        original = web.finish_execution
        calls = []
        def inspect_before_finish(message, **kwargs):
            execution = self.execution
            tracker = ExecutionTracker(self.path)
            resolver = lambda *args: calls.append('resolver')
            with patch.object(web, 'SESSION_CONFIGURATION_RESOLVER', resolver), \
                 patch('workbench.adapters.codex_diagnostics.cli_version') as version:
                for operation in (
                        lambda: web.prepare_execution_session(message, 'codex', sys.executable, {}),
                        lambda: web.run_managed_process(message, [sys.executable]),
                        lambda: tracker.select_legacy_session(execution.token, 'codex'),
                        lambda: tracker.claim_session(execution.token, SessionIdentity('codex', 'fixture', 'config', str(self.control.workspace))),
                        lambda: tracker.set_launch_snapshot(execution.token, {}),
                        lambda: execution.launch([sys.executable], snapshot={})):
                    with self.assertRaises((StaleRun, RuntimeError)):
                        operation()
                version.assert_not_called()
            return original(message, **kwargs)
        with patch.object(web, 'finish_execution', side_effect=inspect_before_finish):
            self.call()
        self.assertEqual(calls, [])
        self.assertTrue(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_failed_evidence_commit_never_enters_worker_or_leaves_a_half_receipt(self):
        self.create()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_fact BEFORE INSERT ON collab_attempt_evidence WHEN NEW.stage='pre_adapter:v1' BEGIN SELECT RAISE(ABORT,'fact fault'); END")
        self.call()
        self.assertEqual(self.boundary()['state'], 'pending')
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.selector.assert_not_called()
        self.assertFalse(self.current()['eligible'])
        self.assert_zero_retry()

    def test_blocked_original_cannot_gain_resume_permission_from_direct_tracker(self):
        self.create()
        original = web.finish_execution
        def inspect_before_finish(message, **kwargs):
            tracker, token = self.execution.tracker, self.execution.token
            # Synthetic late process receipt tests only the lower-level permit;
            # no process is created and confirmed cleanup is fixture evidence.
            tracker.record_process(token, 123, 456)
            with tracker.resume_guard(token) as permitted:
                self.assertFalse(permitted)
            tracker.finish_run(token, outcome='cancelled', exit_evidence='confirmed')
            self.execution.released = True
            self.execution.done.set()
            return original(message, **kwargs)
        with patch.object(web, 'finish_execution', side_effect=inspect_before_finish):
            self.call()
        self.assertFalse(self.current()['eligible'])
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'cancelled')
        self.selector.assert_not_called()

    def test_schema3_legacy_run_missing_boundary_is_not_guessed_or_backfilled(self):
        self.create(); self.selected_control = None
        original = web.begin_execution
        def old_run(*args, **kwargs):
            execution = original(*args, **kwargs)
            with self.store.transaction() as db:
                snapshot = json.loads(db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?',
                                                (execution.token.run_id,)).fetchone()[0])
                snapshot['collaboration_startup'].pop('adapter_boundary')
                db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                           (json.dumps(snapshot), execution.token.run_id))
            return execution
        with patch.object(web, 'begin_execution', side_effect=old_run):
            self.call()
        self.selector.assert_not_called()
        startup = json.loads(self.rows('execution_runs')[0]['config_snapshot'])['collaboration_startup']
        self.assertNotIn('adapter_boundary', startup)
        self.assertEqual(startup['exit_evidence'], 'not_started')
        self.assertFalse(self.current()['eligible'])

    def test_failed_qualification_commit_rolls_back_call_and_task_settlement(self):
        self.create()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_u2 BEFORE INSERT ON collab_attempt_evidence WHEN NEW.stage='u2_reception:v1' BEGIN SELECT RAISE(ABORT,'qualification fault'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'qualification fault'):
            self.call()
        self.assertEqual(self.rows('collab_calls')[0]['state'], 'reserved')
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'running')
        self.assertFalse(self.current()['eligible'])
        self.assert_zero_retry()

    def test_current_dynamic_changes_do_not_rewrite_historical_qualification(self):
        self.create(agent='grok', dependency=True)
        self.call(agent='grok')
        original = self.fact(evidence.QUALIFICATION_STAGE)
        self.assertTrue(original['eligible'])
        before = self.rows('collab_attempt_evidence')
        with self.store.job_transaction('job') as db:
            db.execute("UPDATE collab_authorizations SET targets='[]' WHERE job_id='job'")
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE job_id='job' AND task_id='base'")
            db.execute("UPDATE collab_lifecycle SET round_limit=4 WHERE job_id='job'")
        current = self.current()
        self.assertFalse(current['eligible'])
        self.assertTrue({'current_authorization_missing', 'dependencies_no_longer_ready', 'insufficient_budget_with_retained_capacity'} <= set(current['reasons']))
        self.assertEqual(self.rows('collab_attempt_evidence'), before)
        self.assertEqual(self.fact(evidence.QUALIFICATION_STAGE), original)
        self.assert_zero_retry()

    def test_reception_rechecks_budget_after_failure_before_settlement(self):
        self.create()
        original = self.store.accept_result
        def changed(*args, **kwargs):
            with self.store.job_transaction('job') as db:
                db.execute("UPDATE collab_lifecycle SET round_limit=4 WHERE job_id='job'")
            return original(*args, **kwargs)
        with patch.object(self.store, 'accept_result', side_effect=changed):
            self.call()
        self.assertIn('insufficient_budget_with_retained_capacity', self.fact(evidence.QUALIFICATION_STAGE)['reasons'])
        self.assert_zero_retry()

    def test_wrong_receipt_version_binding_or_missing_marker_cannot_qualify(self):
        self.create(); self.call()
        run = self.rows('execution_runs')[0]
        original = json.loads(run['config_snapshot'])
        for change in ('version', 'other_run', 'missing', 'entered'):
            snapshot = json.loads(json.dumps(original))
            boundary = snapshot['collaboration_startup']['adapter_boundary']
            if change == 'version':
                boundary['version'] = 2
            elif change == 'other_run':
                boundary['identity']['run_id'] = 'unrelated-run'
            elif change == 'missing':
                snapshot['collaboration_startup'].pop('adapter_boundary')
            else:
                boundary['state'] = 'entered'
            with self.subTest(change=change), self.store.transaction() as db:
                db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?', (json.dumps(snapshot), run['run_id']))
            self.assertFalse(self.current()['eligible'])
        self.assertTrue(self.fact(evidence.QUALIFICATION_STAGE)['eligible'])

    def test_corrupt_authorization_or_dependencies_do_not_become_permissions(self):
        self.create(agent='grok'); self.call(agent='grok')
        with self.store.transaction() as db:
            db.execute('UPDATE collab_authorizations SET targets=?', (json.dumps('grok'),))
        self.assertIn('current_plan_unverified', self.current()['reasons'])
        with self.store.transaction() as db:
            db.execute('UPDATE collab_authorizations SET targets=?', (json.dumps(['grok']),))
            db.execute("UPDATE collab_tasks SET deps='\"\"' WHERE task_id='t'")
        self.assertIn('current_plan_unverified', self.current()['reasons'])

    def test_consistent_receipt_pair_still_requires_the_actual_original_identity(self):
        self.create(); self.call()
        fact = self.fact()
        fact['identity']['run_id'] = 'another-original-run'
        run = self.rows('execution_runs')[0]
        snapshot = json.loads(run['config_snapshot'])
        boundary = snapshot['collaboration_startup']['adapter_boundary']
        boundary.update(identity=fact['identity'], receipt_sha256=evidence.digest(fact))
        with self.store.transaction() as db:
            db.execute('UPDATE collab_attempt_evidence SET details_json=? WHERE stage=?',
                       (json.dumps(fact), evidence.FACT_STAGE))
            db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                       (json.dumps(snapshot), run['run_id']))
        self.assertIn('trusted_pre_adapter_evidence_missing', self.current()['reasons'])

    def test_same_path_replacement_of_workspace_does_not_count_as_clean(self):
        self.create()
        previous = self.control.root / 'preserved-original-workspace'
        self.control.workspace.rename(previous)
        self.control.workspace.mkdir()
        self.call()
        self.assertTrue((previous / 'material.txt').is_file())
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.assertFalse(self.current()['eligible'])
        self.selector.assert_not_called()

    def test_wrong_scope_and_reused_control_never_produce_a_second_fact(self):
        self.create()
        with patch.object(web, 'resolve_working_directory', return_value=self.root):
            self.call()
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot()['evidence']))
        self.create(job='second')
        self.call(job='second')
        self.assertFalse(any(item['stage'] == evidence.FACT_STAGE for item in self.snapshot('second')['evidence']))
        self.selector.assert_not_called()

    def _durable_stop_with_real_codex(self, after_session):
        self.create(); self.selected_control = None
        self.selector.side_effect = None
        self.selector.return_value = web.run_codex
        original_prepare = web.prepare_execution_session
        def request_stop():
            self.execution.tracker.request_cancel(self.execution.token)
            message = self.rows('workbench_messages')[0]['id']
            self.assertFalse(web.is_run_cancelled(message))
        def resolve():
            if not after_session:
                request_stop()
            return sys.executable
        def prepare(*args, **kwargs):
            selected = original_prepare(*args, **kwargs)
            request_stop()
            return selected
        with patch.object(web, 'resolve_codex_command', side_effect=resolve), \
             patch.object(web, 'prepare_execution_session', side_effect=prepare if after_session else original_prepare), \
             patch.object(web, 'build_agent_prompt', return_value='fixture'), \
             patch('workbench.adapters.codex_diagnostics.cli_version') as version:
            self.call()
            version.assert_not_called()
        self.assertEqual(self.rows('workbench_messages')[0]['status'], 'cancelled')
        self.assertEqual(self.rows('execution_runs')[0]['state'], 'cancelled')
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'cancelled')
        self.assertFalse(self.current()['eligible'])

    def test_persistent_only_stop_maps_to_cancel_before_session_resolver(self):
        self._durable_stop_with_real_codex(False)

    def test_persistent_only_stop_maps_to_cancel_before_cli_version_probe(self):
        self._durable_stop_with_real_codex(True)

    def test_read_only_snapshot_does_not_initialize_or_upgrade_old_version(self):
        self.create(); self.call()
        before = self.rows('collab_attempt_evidence')
        for _ in range(2):
            self.assertTrue(self.current()['eligible'])
        self.assertEqual(self.rows('collab_attempt_evidence'), before)
        with closing(sqlite3.connect(self.path)) as db:
            db.execute('PRAGMA user_version=2')
        with self.assertRaisesRegex(RuntimeError, 'Schema version 2'):
            self.snapshot()
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)


class ManifestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.root / 'sample.cmd'
        self.file.write_bytes(b'initial')
        self.file.write_bytes(b'rewritten regular file\r\n')

    def test_nonempty_file_descriptor_and_path_metadata_are_stable(self):
        first, second = evidence.capture_manifest(self.root), evidence.capture_manifest(self.root)
        self.assertEqual((first['status'], second['status']), ('complete', 'complete'))
        self.assertEqual(first['sha256'], second['sha256'])
        entry = next(item for item in first['entries'] if item['path'] == 'sample.cmd')
        self.assertEqual(entry['sha256'], hashlib.sha256(self.file.read_bytes()).hexdigest())
        self.assertIn('descriptor_metadata', entry)

    def test_hardlink_is_unknown(self):
        try:
            os.link(self.file, self.root / 'linked')
        except OSError as error:
            self.skipTest('File hard links unavailable: ' + str(error))
        result = evidence.capture_manifest(self.root)
        self.assertEqual((result['status'], result['reason']), ('unknown', 'file_hardlink'))

    def test_symlink_is_unknown_and_not_followed(self):
        try:
            (self.root / 'linked').symlink_to(self.file)
        except OSError as error:
            self.skipTest('Symbolic links unavailable: ' + str(error))
        result = evidence.capture_manifest(self.root)
        self.assertEqual((result['status'], result['reason']), ('unknown', 'link_or_reparse_point'))

    @unittest.skipUnless(os.name == 'nt', 'Windows junction/reparse manifest boundary')
    def test_junction_is_unknown_without_scanning_its_target(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (target / 'outside.txt').write_bytes(b'not part of the workspace')
        alias = self.root / 'junction'
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(alias), str(target)],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        try:
            self.assertFalse(stat.S_ISLNK(alias.lstat().st_mode))
            self.assertTrue(alias.lstat().st_file_attributes & 0x400)
            manifest = evidence.capture_manifest(self.root)
            self.assertEqual((manifest['status'], manifest['reason']), ('unknown', 'link_or_reparse_point'))
            self.assertFalse(any(item['path'].endswith('outside.txt') for item in manifest['entries']))
        finally:
            os.rmdir(alias)

    def test_directory_entry_limit_stops_enumeration_without_sorting_everything(self):
        for index in range(8):
            (self.root / str(index)).touch()
        with patch.object(evidence, 'MAX_ENTRIES', 4):
            result = evidence.capture_manifest(self.root)
        self.assertEqual((result['status'], result['reason']), ('unknown', 'manifest_limit'))
        self.assertEqual(len(result['entries']), 1)

    def test_changed_file_during_actual_fd_read_is_unknown(self):
        original = os.read
        changed = False
        def read(descriptor, size):
            nonlocal changed
            result = original(descriptor, size)
            if result and not changed:
                changed = True
                self.file.write_bytes(b'changed during read')
            return result
        with patch.object(evidence.os, 'read', side_effect=read):
            result = evidence.capture_manifest(self.root)
        self.assertEqual((result['status'], result['reason']), ('unknown', 'manifest_race'))


if __name__ == '__main__':
    unittest.main()
