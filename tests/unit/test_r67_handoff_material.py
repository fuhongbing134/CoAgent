"""Frozen handoff facts through real private-SQLite stores; no native/model claim.

ExecutionTracker exit assertions below are synthetic fixtures, never OS evidence.
Only this module's fresh temporary databases are initialized or fault-injected.
"""
from contextlib import closing
import copy
import json
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench.collaboration.attempt_identity import bind_message, material_snapshot
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.execution.execution_tracking import ExecutionTracker
from workbench.storage.web_store import finalize_message, stage_collaboration_reply
from tests.unit.test_collaboration_foundation import payload


def wire(item):
    return 'Controlled handoff result\n```agent-collaboration\n' + json.dumps(item) + '\n```'


def completed():
    item = payload()
    item.pop('plan')
    return item


class PromptCaptured(Exception):
    """Stop before reception when inspecting an artificially stale snapshot."""


class HandoffMaterialTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='r67-handoff-')))

    def prepared(self, name='scene', invoke=None):
        self.path = self.directory / (name + '.db')
        service = CollaborationService(self.path, invoke or self.no_transport,
            lambda job: True, finalize_message=finalize_message)
        entry = payload()
        entry.update(status='request_collaboration', plan=dict(
            owner_id='codex', final_responder_id='grok', tasks=[
                dict(task_id='a', agent_id='codex', instruction='Original A', depends_on=[]),
                dict(task_id='b', agent_id='grok', instruction='Original B', depends_on=[])]))
        service.register_entry('job', 'room', 'codex', 'Controlled text only',
                               entry, wire(entry) + '\n@Grok')
        return service

    @staticmethod
    def no_transport(*args, **kwargs):
        raise AssertionError('Unexpected transport in a reservation-only test')

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]

    def database_state(self):
        return {table: self.rows(table) for table in (
            'collab_lifecycle', 'collab_tasks', 'collab_calls', 'collab_attempts',
            'workbench_messages', 'execution_runs', 'execution_domains')}

    def summary(self, service):
        with service.store.transaction() as db:
            return material_snapshot(db, 'job')[0]['execution_summary']

    def task_row(self, service, task):
        return next(row for row in self.summary(service)['runs']
                    if row['original_task_id'] == task)

    def reserve_task(self, service, task):
        return service.store.reserve_attempt('job', 'call-' + task,
            'codex' if task == 'a' else 'grok', 'collaborator',
            'Original ' + task.upper(), task_id=task)

    def admit(self, service, call_id):
        with service.store.job_transaction('job') as db:
            attempt = db.execute('SELECT * FROM collab_attempts WHERE call_id=?', (call_id,)).fetchone()
            number = db.execute('''INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('room',?,'user','','fixture','pending')''', (attempt['agent_id'],)).lastrowid
            bind_message(db, 'job', call_id, number)
            agent = attempt['agent_id']
        tracker = ExecutionTracker(self.path)
        token = tracker.begin_run(agent_id=agent, conversation_id='room',
            instance_id='fixture-instance', source_kind='collaboration', source_job_id='job',
            source_call_id=call_id, source_message_id=number,
            config_snapshot={'private_fixture': 'PRIVATE_CONFIG_MUST_NOT_BE_PROJECTED'})
        return tracker, token, number

    def observed_running(self, tracker, token):
        tracker.mark_running(token)
        tracker.record_observation(token, 'resumed_after', time.monotonic_ns())
        self.assertTrue(tracker.record_progress(token, 'PROGRESS_BODY_MUST_NOT_BE_PROJECTED',
            source=dict(source_type='item.completed', source_id='fixture-item',
                        source_sha256='a' * 64, preview_truncated=False)))
        self.assertTrue(tracker.record_progress_visible(token, 1, time.monotonic_ns()))

    def stage(self, call_id, number, text, token):
        stage_collaboration_reply(number, 'job', call_id, text, token=token,
                                  connect_workbench=lambda: sqlite3.connect(self.path))

    def settle_task(self, service, task):
        reservation = self.reserve_task(service, task)
        call_id = reservation['attempt']['call_id']
        tracker, token, number = self.admit(service, call_id)
        self.observed_running(tracker, token)
        tracker.record_observation(token, 'exit_observed', time.monotonic_ns())
        text = wire(completed())
        self.stage(call_id, number, text, token)
        tracker.finish_run(token, outcome='completed', exit_evidence='confirmed')
        self.assertTrue(service.store.accept_result('job', call_id, text, completed(), message_id=number))
        return tracker, token

    def alter_snapshot(self, service, run_id, change):
        with service.store.transaction() as db:
            snapshot = json.loads(db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?',
                                             (run_id,)).fetchone()[0])
            change(snapshot)
            db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                       (json.dumps(snapshot), run_id))

    def test_confirmed_history_survives_owner_advancing_the_same_domain_fence(self):
        service = self.prepared()
        _, original = self.settle_task(service, 'a')
        self.settle_task(service, 'b')
        service.store.reserve_attempt('job', 'owner', 'codex', 'owner', 'Review')
        tracker, owner, _ = self.admit(service, 'owner')
        tracker.mark_running(owner)
        row = self.task_row(service, 'a')
        self.assertEqual((row['identity_verified'], row['run_state'], row['exit_evidence'], row['exit_confirmed']),
                         (True, 'completed', 'confirmed', True))
        self.assertEqual(row['run_id'], original.run_id)
        self.assertEqual(row['fence'], original.fence)
        self.assertEqual(row['domain']['owner_run_id'], owner.run_id)
        self.assertGreater(row['domain']['fence'], row['fence'])

    def test_running_visible_observations_do_not_complete_or_leak_business_text(self):
        service = self.prepared()
        self.reserve_task(service, 'a')
        tracker, token, number = self.admit(service, 'call-a')
        self.observed_running(tracker, token)
        before = self.database_state()
        summary = self.summary(service)
        self.assertEqual(self.database_state(), before)
        self.assertEqual((summary['version'], summary['source']),
                         (1, 'execution_runs.config_snapshot.collaboration_startup'))
        row = self.task_row(service, 'a')
        self.assertEqual((row['identity_verified'], row['run_state'], row['exit_evidence'], row['exit_confirmed']),
                         (True, 'running', 'unknown', False))
        self.assertEqual(row['r7_progress']['first_visible']['seq'], 1)
        self.assertEqual(row['r7_progress']['events'][0]['source_sha256'], 'a' * 64)
        self.assertNotIn('PROGRESS_BODY_MUST_NOT_BE_PROJECTED', json.dumps(summary))
        self.assertNotIn('PRIVATE_CONFIG_MUST_NOT_BE_PROJECTED', json.dumps(summary))
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'running')
        self.assertEqual(next(c for c in self.rows('collab_calls') if c['call_id'] == 'call-a')['state'], 'reserved')
        self.assertEqual(next(m for m in self.rows('workbench_messages') if m['id'] == number)['status'], 'pending')

    def test_completed_labels_without_original_exit_proof_remain_unknown(self):
        for missing in ('run', 'protected_exit', 'confirmation_flag'):
            with self.subTest(missing=missing):
                service = self.prepared(missing)
                if missing == 'run':
                    self.reserve_task(service, 'a')
                    self.assertTrue(service.store.accept('job', 'call-a', wire(completed()), completed()))
                else:
                    _, token = self.settle_task(service, 'a')
                    if missing == 'protected_exit':
                        self.alter_snapshot(service, token.run_id,
                            lambda s: s['collaboration_startup'].pop('exit_evidence'))
                    else:
                        with service.store.transaction() as db:
                            db.execute('UPDATE execution_runs SET exit_confirmed=0 WHERE run_id=?', (token.run_id,))
                row = self.task_row(service, 'a')
                self.assertEqual((row['exit_evidence'], row['exit_confirmed']), ('unknown', False))
                self.assertEqual(next(t for t in self.rows('collab_tasks') if t['task_id'] == 'a')['state'], 'completed')

    def test_misbound_protected_run_is_unknown_without_damaging_the_other_route(self):
        service = self.prepared()
        _, first = self.settle_task(service, 'a')
        self.settle_task(service, 'b')
        self.alter_snapshot(service, first.run_id,
            lambda s: s['collaboration_startup'].update(call_id='call-b'))
        before = self.database_state()
        bad, good = self.task_row(service, 'a'), self.task_row(service, 'b')
        self.assertEqual((bad['identity_verified'], bad['exit_evidence'], bad['exit_confirmed']),
                         (False, 'unknown', False))
        self.assertEqual((good['identity_verified'], good['exit_evidence']), (True, 'confirmed'))
        self.assertEqual(self.database_state(), before)

    def test_not_started_requires_consistent_never_created_facts(self):
        for field, value in ((None, None), ('created_filetime', 123), ('resume', 'succeeded')):
            with self.subTest(conflicting_field=field):
                service = self.prepared('not-started-' + str(field))
                self.reserve_task(service, 'a')
                tracker, token, _ = self.admit(service, 'call-a')
                # Never mark running or create a process: exercise Tracker's
                # legitimate pending/reserved -> failed/not_started contract.
                tracker.finish_run(token, outcome='failed', exit_evidence='not_started')
                if field is not None:
                    self.alter_snapshot(service, token.run_id,
                        lambda s: s['collaboration_startup'].update({field: value}))
                row = self.task_row(service, 'a')
                self.assertTrue(row['identity_verified'])
                self.assertEqual(row['run_state'], 'failed')
                self.assertFalse(row['exit_confirmed'])
                self.assertEqual(row['exit_evidence'], 'not_started' if field is None else 'unknown')

    def test_owner_and_final_receive_the_reserved_snapshot_not_later_database_facts(self):
        for role, agent in (('owner', 'codex'), ('final', 'grok')):
            with self.subTest(role=role):
                captured = []
                def capture(job, target, kind, prompt, call_id, **kwargs):
                    captured.append(prompt)
                    raise PromptCaptured('No formal reception in this snapshot-only probe')
                service = self.prepared(role)
                _, original = self.settle_task(service, 'a')
                self.settle_task(service, 'b')
                if role == 'final':
                    service.store.prepare_final('job', 'Controlled final fixture')
                reservation = service.store.reserve_attempt('job', role, agent, role, 'Review frozen facts')
                frozen = copy.deepcopy(reservation['material'][0]['execution_summary'])
                self.assertNotIn(role, [r['call_id'] for r in frozen['runs']])
                self.alter_snapshot(service, original.run_id,
                    lambda s: s['collaboration_startup'].update(exit_evidence='unknown'))
                self.assertEqual(self.task_row(service, 'a')['exit_evidence'], 'unknown')
                # Inspect the actual assembled prompt at the transport boundary,
                # before its normal error handler can settle a failed transport.
                with patch.object(service, '_invoke', side_effect=capture):
                    with self.assertRaises(PromptCaptured):
                        service._execute_reserved('job', reservation)
                material, _ = json.JSONDecoder().raw_decode(captured[0].split('\n完整材料：', 1)[1])
                self.assertEqual(material['view']['execution_summary'], frozen)
                self.assertIn('不是Agent自述', captured[0])
                self.assertEqual(next(c for c in self.rows('collab_calls') if c['call_id'] == role)['state'], 'reserved')

    def test_normal_review_and_final_use_system_facts_once_without_replaying_tasks(self):
        invoked = []
        def invoke(job, agent, role, prompt, *, call_id, **kwargs):
            material, _ = json.JSONDecoder().raw_decode(prompt.split('\n完整材料：', 1)[1])
            if role in {'owner', 'final'}:
                original = [r for r in material['view']['execution_summary']['runs'] if r['original_task_id']]
                self.assertEqual(len(original), 2)
                self.assertTrue(all(r['identity_verified'] and r['exit_evidence'] == 'confirmed' for r in original))
            invoked.append((agent, role))
            tracker, token, number = self.admit(service, call_id)
            self.observed_running(tracker, token)
            tracker.record_observation(token, 'exit_observed', time.monotonic_ns())
            text = wire(completed())
            self.stage(call_id, number, text, token)
            tracker.finish_run(token, outcome='completed', exit_evidence='confirmed')
            return InvocationResult('completed', text, True, number)
        service = self.prepared(invoke=invoke)
        service.drive('job')
        before = self.database_state()
        service.drive('job')
        service.drive('job')
        self.assertEqual(self.database_state(), before)
        self.assertEqual(invoked, [('codex', 'collaborator'), ('grok', 'collaborator'),
                                  ('codex', 'owner'), ('grok', 'final')])
        life = service.store.snapshot('job')
        self.assertEqual((life['phase'], life['used'], life['round_limit']), ('completed', 5, 20))
        self.assertEqual(len(self.rows('collab_calls')), 5)
        attempts = self.rows('collab_attempts')
        self.assertEqual([(a['original_task_id'], a['target_attempt']) for a in attempts if a['role'] == 'collaborator'],
                         [('a', 1), ('b', 1)])
        self.assertTrue(all(m['content'] == wire(completed()) and m['status'] == 'completed'
                            for m in self.rows('workbench_messages')))


if __name__ == '__main__':
    unittest.main()
