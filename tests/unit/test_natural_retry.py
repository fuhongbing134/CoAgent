"""Finite Windows production-boundary tests; native Python fixtures, no model."""
from contextlib import closing, contextmanager
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import web_chat as web
from workbench.collaboration.collaboration_service import CollaborationService, DispatchHalted
from workbench.collaboration.retry_coordinator import NaturalRetryCoordinator, NATURAL_SCHEDULE, NATURAL_CLOSE
from workbench.execution.admission_retry import FACT_STAGE, QUALIFICATION_STAGE, local_scope
from workbench.execution.service_instance import ServiceInstanceLock
from workbench.collaboration.attempt_identity import validate_attempt, bind_message
from workbench.storage.database_schema import ensure_schema


@unittest.skipUnless(os.name == 'nt', 'Windows original process handles and fixed-volume scope')
class NaturalRetryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        self.path = self.root / 'natural.db'
        self.epoch = 'natural-host'
        self.tick = time.monotonic_ns()
        self.enterContext(patch.dict(os.environ, AGENT_R3_SAFE_RETRY='1'))
        for key, value in [('DB_PATH', self.path), ('PROJECT_DIR', self.workspace), ('SERVICE_INSTANCE_ID', self.epoch)]:
            self.enterContext(patch.object(web, key, value))
        self.service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration,
            finalize_message=web.finalize_message, retry_epoch=self.epoch,
            retry_contexts=web.retry_admission_context, retry_clock_ns=lambda: self.tick)
        self.store = self.service.store
        self.enterContext(patch.object(web, 'COLLAB_SERVICE', self.service))
        self.workers = self.enterContext(patch.object(web, 'agent_worker', return_value=self.worker))
        self.executed = []
        self.addCleanup(self.clear_registry)
        self.plan = dict(owner_id='grok', final_responder_id='grok', tasks=[
            dict(task_id='task', agent_id='codex', instruction='work', depends_on=[]),
            dict(task_id='downstream', agent_id='grok', instruction='after', depends_on=['task'])])
        entry = {**self.payload('request_collaboration'), 'plan': self.plan}
        raw = self.text(entry) + '\n@Codex'
        self.service.register_entry('job', 'room', 'grok', 'R3 controlled native acceptance', entry, raw)

    @staticmethod
    def payload(status='completed'):
        return dict(protocol_version=1, status=status, questions=[], handoff={
            key: 'Controlled native fixture' for key in ('original_question', 'response_or_changes',
                'evidence', 'rejected_alternatives', 'uncertainties', 'expected_action')})

    @staticmethod
    def text(payload):
        return 'Controlled result\n```agent-collaboration\n' + json.dumps(payload) + '\n```'

    @staticmethod
    def clear_registry():
        with web.ACTIVE_RUNS_LOCK:
            web.ACTIVE_RUNS.clear()
            web.COLLAB_MESSAGES.clear()

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]

    def worker(self, conversation, prompt, message, user):
        call = next(r for r in self.rows('collab_calls') if r['call_id'] == web.active_run(message)['collaboration'][1])
        self.executed.append((call['role'], call['agent_id']))
        payload = self.payload()
        if getattr(self, 'exhaust', False) and call['role'] == 'owner':
            payload['close_tasks'] = dict(task_ids=['downstream'], reason='负责人确认自动机会耗尽，不再恢复失败依赖。')
        text = self.text(payload)
        execution = web.active_run(message)['execution']
        result = execution.launch([sys.executable, '-I', '-B', '-c', 'print(' + repr(text) + ')'],
                                  snapshot={}, cwd=str(self.workspace), timeout=5)
        return web.worker_reply(message, result.stdout.decode('utf-8'),
                                'completed' if result.outcome == 'completed' else 'failed')

    def owner(self, agent='codex'):
        with self.store.transaction() as db:
            number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room',?,'user','','now','pending')", (agent,)).lastrowid
        web.register_active_run(number, 'room', agent)
        execution = web.begin_execution(number, source_kind='workbench')
        release = self.root / ('release-' + str(number))
        running = threading.Event()
        results = []
        script = 'import time;from pathlib import Path;p=Path(' + repr(str(release)) + ')\nwhile not p.exists(): time.sleep(.01)'
        def run():
            results.append(execution.launch([sys.executable, '-I', '-B', '-c', script], snapshot={},
                cwd=str(self.workspace), timeout=10,
                on_observation=lambda kind, stamp: running.set() if kind == 'resumed_after' else None))
            web.update_workbench_message(number, 'Ordinary owner fixture ended', 'completed')
            web.finish_execution(number, outcome='completed')
            web.unregister_active_run(number)
        thread = threading.Thread(target=run)
        thread.start()
        def finish():
            release.touch(exist_ok=True)
            thread.join(12)
            self.assertFalse(thread.is_alive())
        self.addCleanup(finish)
        self.assertTrue(running.wait(3), results)
        self.assertIsNotNone(execution.process.alive_observation())
        return finish, execution

    def fail_original(self):
        self.assertIsNone(self.service.call('job', 'codex', 'collaborator', 'work', task_id='task'))
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'failed')
        self.assertEqual(len([r for r in self.rows('collab_attempt_evidence') if r['stage'] == FACT_STAGE]), 1)
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.workers.assert_not_called()

    def test_real_owner_outlives_due_then_service_retries_and_releases_downstream_once(self):
        finish, owner = self.owner()
        self.fail_original()
        self.service.drive('job')
        schedule = next(r for r in self.rows('collab_attempt_evidence') if r['stage'] == NATURAL_SCHEDULE)
        due = json.loads(schedule['details_json'])['due_ns']
        time.sleep(1.05)  # Actual original handle stays alive longer than the production first delay.
        self.tick = time.monotonic_ns()
        self.assertGreaterEqual(self.tick, due)
        self.assertIsNotNone(owner.process.alive_observation())
        self.service.drive('job')
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertFalse(self.executed)
        self.assertEqual(len([r for r in self.rows('collab_attempt_evidence') if r['stage'] == NATURAL_SCHEDULE]), 1)
        finish()
        self.service.drive('job')
        self.service.drive('job')
        tasks = self.rows('collab_tasks')
        self.assertEqual([r['state'] for r in tasks], ['completed', 'completed'])
        self.assertEqual(self.executed, [('collaborator', 'codex'), ('collaborator', 'grok'), ('owner', 'grok')])
        self.assertEqual(self.store.snapshot('job')['phase'], 'completed')
        self.assertEqual(self.store.snapshot('job')['used'], 5)
        attempts = [r for r in self.rows('collab_attempts') if r['original_task_id'] == 'task']
        self.assertEqual([r['target_attempt'] for r in attempts], [1, 2])
        self.assertIsNone(attempts[0]['run_id'])
        self.assertIsNotNone(attempts[1]['run_id'])
        run = next(r for r in self.rows('execution_runs') if r['run_id'] == attempts[1]['run_id'])
        self.assertEqual((run['state'], run['exit_confirmed']), ('completed', 1))
        self.assertFalse(self.service.retry.ready_jobs())

    def test_raw_scope_and_custom_resolver_never_get_natural_receipt(self):
        for raw in ('\\\\server\\share', 'C:relative', '\\\\?\\C:\\test', '%USERPROFILE%\\x', '~\\x'):
            self.assertIsNone(local_scope(raw))
        with patch.object(web, 'resolve_working_directory', return_value=self.workspace) as injected:
            self.assertIsNone(web.retry_admission_context('room'))
            injected.assert_not_called()
        with patch('ctypes.WinDLL') as native:
            native.return_value.GetDriveTypeW.return_value = 4  # A mapped remote drive is not a local C: label.
            self.assertIsNone(local_scope(str(self.workspace)))

    def test_reception_temporarily_ineligible_is_rechecked_after_other_work_releases(self):
        finish, _ = self.owner()
        other_finish, _ = self.owner('grok')
        self.fail_original()
        reception = next(r for r in self.rows('collab_attempt_evidence') if r['stage'] == QUALIFICATION_STAGE)
        self.assertFalse(json.loads(reception['details_json'])['may_schedule'])
        other_finish()
        self.service.drive('job')
        self.assertTrue(any(r['stage'] == NATURAL_SCHEDULE for r in self.rows('collab_attempt_evidence')))
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        finish()

    def test_post_claim_new_owner_fence_blocks_final_permit_without_refund(self):
        finish, _ = self.owner()
        self.fail_original()
        self.service.retry.advance('job')
        finish()
        self.tick += 2_000_000_000
        claimed = self.service.retry.advance('job')['reservation']
        self.assertIsNotNone(claimed)
        # A real new ordinary admission and normal unstarted release changes the fence.
        with self.store.transaction() as db:
            mid = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room','codex','user','','now','pending')").lastrowid
        web.register_active_run(mid, 'room', 'codex')
        competing = web.begin_execution(mid, source_kind='workbench')
        competing.finish('failed')
        web.update_workbench_message(mid, 'Refused before CLI', 'failed')
        web.unregister_active_run(mid)
        self.assertFalse(self.service.retry.authorize_dispatch_start('job', claimed['call_id']))
        self.assertTrue(self.service.retry.fail_unadmitted_claim('job', claimed['call_id'], 'Final owner identity changed'))
        self.assertEqual(self.store.snapshot('job')['used'], 3)
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'failed')
        self.assertEqual(self.rows('collab_calls')[-1]['state'], 'failed')
        self.workers.assert_not_called()

    def test_old_epoch_closes_under_real_instance_lock_without_replaying_or_canceling_pending(self):
        finish, _ = self.owner()
        self.fail_original()
        self.service.retry.advance('job')
        entry = {**self.payload('request_collaboration'), 'plan': self.plan}
        self.service.register_entry('claimed-job', 'room', 'grok', 'Cold claim interruption fixture',
                                    entry, self.text(entry) + '\n@Codex')
        self.assertIsNone(self.service.call('claimed-job', 'codex', 'collaborator', 'work', task_id='task'))
        self.service.retry.advance('claimed-job')
        finish()
        self.tick += 2_000_000_000
        claimed = self.service.retry.advance('claimed-job')['reservation']
        self.assertIsNotNone(claimed)  # Crash boundary: debit committed, no start intent/bearer yet.
        fresh = NaturalRetryCoordinator(self.store, epoch='next-host', contexts=web.retry_admission_context)
        with self.assertRaises(ValueError):
            fresh.recover(ServiceInstanceLock(self.path))
        with ServiceInstanceLock(self.path) as instance:
            fresh.recover(instance)
            fresh.recover(instance)
        self.assertEqual(self.store.snapshot('job')['phase'], 'failed')
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(self.rows('collab_tasks')[1]['state'], 'pending')
        self.assertEqual(len([r for r in self.rows('collab_attempt_evidence') if r['stage'] == NATURAL_CLOSE and r['job_id'] == 'job']), 1)
        self.assertEqual(self.store.snapshot('claimed-job')['used'], 3)
        self.assertEqual(self.store.snapshot('claimed-job')['phase'], 'failed')
        self.assertEqual(next(r['state'] for r in self.rows('collab_calls') if r['call_id'] == claimed['call_id']), 'failed')
        self.assertEqual(next(r['state'] for r in self.rows('collab_tasks') if r['job_id'] == 'claimed-job' and r['task_id'] == 'downstream'), 'pending')
        self.workers.assert_not_called()

    def test_original_handle_failure_remains_unknown_without_retry(self):
        finish, owner = self.owner()
        with patch.object(owner.process, 'alive_observation', side_effect=OSError('handle observation unavailable')):
            with self.assertRaises(DispatchHalted):
                self.service.call('job', 'codex', 'collaborator', 'work', task_id='task')
        self.assertFalse(any(r['stage'] == FACT_STAGE for r in self.rows('collab_attempt_evidence')))
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(self.rows('collab_tasks')[1]['state'], 'pending')
        self.assertIsNotNone(owner.process.alive_observation())
        self.workers.assert_not_called()
        finish()

    def test_receipt_seal_failure_never_qualifies_or_enters_worker(self):
        finish, _ = self.owner()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER reject_fact BEFORE INSERT ON collab_attempt_evidence WHEN NEW.stage='admission_refusal:v1' BEGIN SELECT RAISE(ABORT,'refusal-seal-failed'); END")
        with self.assertRaises(DispatchHalted):
            self.service.call('job', 'codex', 'collaborator', 'work', task_id='task')
        self.assertFalse(any(r['stage'] == FACT_STAGE for r in self.rows('collab_attempt_evidence')))
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(self.rows('collab_tasks')[1]['state'], 'pending')
        self.workers.assert_not_called()
        finish()

    def test_abandoned_seal_gate_durably_quarantines_before_any_positive_fact(self):
        from workbench.execution import admission_retry
        from workbench.execution.stop_start_arbitration import JobArbitration
        finish, owner = self.owner()
        original, native = admission_retry.seal_refusal, JobArbitration._native
        sealed = []

        @contextmanager
        def abandoned_gate(gate):
            with native(gate):
                yield True  # Controlled notification only; not a new OS abandonment claim.

        def seal(*args):
            # Scope the notification to sealing, after the normal first admission gate.
            with patch.object(JobArbitration, '_native', abandoned_gate):
                try:
                    return original(*args)
                finally:
                    # Read committed quarantine before the worker's generic error path.
                    sealed.append((self.rows('collab_jobs')[0]['stopped'],
                                   self.rows('collab_lifecycle')[0]))

        with patch.object(admission_retry, 'seal_refusal', seal):
            with self.assertRaises(DispatchHalted):
                self.service.call('job', 'codex', 'collaborator', 'work', task_id='task')
        self.assertEqual(sealed[0][0], 1)
        self.assertEqual(sealed[0][1]['phase'], 'failed')
        self.assertIn('Abandoned startup arbitration', sealed[0][1]['reason'])
        self.assertEqual(self.rows('collab_jobs')[0]['stopped'], 1)
        self.assertEqual(self.rows('collab_lifecycle')[0]['phase'], 'failed')
        self.assertEqual(self.store.snapshot('job')['phase'], 'stopped')
        self.assertEqual(self.rows('collab_calls')[-1]['state'], 'cancelled')
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertFalse(any(r['stage'] == FACT_STAGE for r in self.rows('collab_attempt_evidence')))
        # A normal subsequent acquisition cannot lose the consumed one-shot pause.
        with self.assertRaises(ValueError):
            self.store.reserve('job', [('late-call', 'codex', 'collaborator')])
        self.assertEqual([r['target_attempt'] for r in self.rows('collab_attempts')
                          if r['original_task_id'] == 'task'], [1])
        self.assertIsNotNone(owner.process.alive_observation())
        self.workers.assert_not_called()
        finish()

    def test_known_runless_failure_cannot_accept_forged_completed_protocol(self):
        finish, _ = self.owner()
        reservation = self.store.reserve_attempt('job', 'raw-refusal', 'codex', 'collaborator', 'work', task_id='task')
        reply = web.invoke_collaboration('job', 'codex', 'collaborator', 'work', call_id='raw-refusal')
        self.assertFalse(reply.dispatch_allowed)
        self.assertIsNotNone(reply.admission_refusal)
        before = self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')
        with self.assertRaisesRegex(RuntimeError, 'association mismatch'):
            self.store.accept_result('job', 'raw-refusal', self.text(self.payload()), self.payload(), message_id=reply.message_id)
        self.assertEqual((self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')), before)
        self.assertEqual(reservation['attempt']['target_attempt'], 1)
        self.workers.assert_not_called()
        finish()

    def test_two_real_refusal_retries_exhaust_then_owner_delivers_partial_once(self):
        finish, _ = self.owner()
        self.fail_original()
        self.service.retry.advance('job')
        finish()
        self.exhaust = True
        competing_owners = []
        def invoke(*args, **kwargs):
            if kwargs.get('retry_permit') is not None:
                competing_owners.append(self.owner()[0])
            return web.invoke_collaboration(*args, **kwargs)
        self.service.invoke = invoke
        self.tick += 2_000_000_000
        self.service.drive('job')  # Target2 loses real admission to another genuine owner.
        self.assertEqual(self.store.snapshot('job')['used'], 3)
        competing_owners[-1]()
        self.tick += 3_000_000_000
        self.service.drive('job')  # Target3 also loses admission; there is no target4.
        self.service.drive('job')
        attempts = [r for r in self.rows('collab_attempts') if r['original_task_id'] == 'task']
        self.assertEqual([r['target_attempt'] for r in attempts], [1, 2, 3])
        self.assertTrue(all(r['run_id'] is None for r in attempts))
        self.assertEqual([r['state'] for r in self.rows('collab_tasks')], ['failed', 'cancelled'])
        self.assertEqual(self.executed, [('owner', 'grok'), ('final', 'grok')])
        self.assertEqual(self.store.snapshot('job')['used'], 6)
        self.assertEqual(self.store.snapshot('job')['phase'], 'completed')
        self.assertFalse(self.service.retry.ready_jobs())

    def test_start_receipt_write_failure_settles_charged_claim_without_bearer_or_replay(self):
        finish, _ = self.owner()
        self.fail_original()
        self.service.retry.advance('job')
        finish()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER reject_start BEFORE INSERT ON collab_attempt_evidence WHEN NEW.stage='retry_dispatch_start:v1' BEGIN SELECT RAISE(ABORT,'start-receipt-failed'); END")
        self.tick += 2_000_000_000
        self.service.drive('job')
        self.assertEqual(self.store.snapshot('job')['phase'], 'failed')
        self.assertEqual(self.store.snapshot('job')['used'], 3)
        self.assertIn('自动重试已停止', self.store.snapshot('job')['reason'])
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'failed')
        self.assertEqual(self.rows('collab_tasks')[1]['state'], 'pending')
        self.assertEqual(self.rows('collab_calls')[-1]['state'], 'failed')
        attempt = self.rows('collab_attempts')[-1]
        self.assertEqual(attempt['target_attempt'], 2)
        self.assertIsNone(attempt['message_id'])
        self.assertIsNone(attempt['run_id'])
        self.assertFalse(any(r['stage'] == 'retry_dispatch_start:v1' for r in self.rows('collab_attempt_evidence')))
        self.workers.assert_not_called()

    def test_host_startup_recovers_runless_message_before_generic_cleanup_and_fresh_schema4(self):
        finish, _ = self.owner()
        self.fail_original()
        self.service.retry.advance('job')
        finish()
        self.tick += 2_000_000_000
        claimed = self.service.retry.advance('job')['reservation']
        permit = self.service.retry.authorize_dispatch_start('job', claimed['call_id'])
        with self.store.job_transaction('job') as db:
            attempt = validate_attempt(db, job_id='job', call_id=claimed['call_id'], agent_id='codex',
                                       conversation_id='room', role='collaborator', retry_permit=permit)
            attempt.pop('_retry_consumption')  # Crash loses this capability, never a replay token.
            message = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room','codex','user','','now','pending')").lastrowid
            bind_message(db, 'job', claimed['call_id'], message)
        # Bind an ephemeral local port without serving requests or invoking a backend.
        with web.startup_server(0):
            self.assertEqual(next(r['status'] for r in self.rows('workbench_messages') if r['id'] == message), 'failed')
            self.assertEqual(next(r['state'] for r in self.rows('collab_calls') if r['call_id'] == claimed['call_id']), 'failed')
            self.assertEqual(self.rows('collab_tasks')[1]['state'], 'pending')
            self.assertIn('服务已重启', self.store.snapshot('job')['reason'])
        fresh = self.root / 'fresh-schema4.db'
        ensure_schema(fresh)
        with patch.object(web, 'DB_PATH', fresh), patch.object(web, 'COLLAB_SERVICE', None):
            with web.startup_server(0):
                self.assertIsNotNone(web.collaboration_service().retry)
                with closing(sqlite3.connect(fresh)) as db:
                    self.assertEqual(db.execute('SELECT count(*) FROM collab_jobs').fetchone()[0], 0)
        self.workers.assert_not_called()

    def test_local_scope_rejects_real_junction_before_resolving_target(self):
        alias = self.root / 'alias'
        result = subprocess.run(['cmd', '/c', 'mklink', '/J', str(alias), str(self.workspace)],
                                capture_output=True, text=True, timeout=5)
        if result.returncode:
            self.skipTest('Host does not allow junction creation: ' + result.stderr)
        try:
            self.assertTrue(alias.lstat().st_file_attributes & 0x400)
            self.assertIsNone(local_scope(str(alias)))
        finally:
            os.rmdir(alias)
