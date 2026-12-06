"""R6 private-SQLite behavior tests, authored by /root/audit_req004_drafts.

Scripted protocol callbacks exercise production reservation/reception/drive paths.
Callback overlap is not evidence of native-process or real-Agent A6/A7 acceptance.
"""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from tests.unit.test_collaboration_foundation import payload


class ReadyGroupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='req004-r6-ready-')
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'private.db'

    @staticmethod
    def reply(status='completed', text='controlled result'):
        item = payload()
        item.pop('plan')
        item['status'] = status
        item['handoff']['response_or_changes'] = text
        item['handoff']['evidence'] = 'Scripted callback and private SQLite; no real Agent claim'
        if status == 'blocked':
            item['blocked_reason'] = 'The failed dependency remains unavailable; recovery is still open.'
        return text + '\n```agent-collaboration\n' + json.dumps(item) + '\n```'

    @staticmethod
    def no_transport(*args, **kwargs):
        raise AssertionError('Reservation-only test unexpectedly invoked a transport')

    def registered(self, invoke=None, *, job='job', parallel=True,
                   b_depends=False, independent_c=False):
        options = {} if parallel is None else dict(readonly_parallel=parallel)
        service = CollaborationService(self.path, invoke or self.no_transport,
                                       lambda unused: True, **options)
        item = payload()
        item['status'] = 'request_collaboration'
        item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='a', agent_id='codex', instruction='Independent A', depends_on=[]),
            dict(task_id='b', agent_id='grok', instruction='Independent B',
                 depends_on=['a'] if b_depends else []),
            dict(task_id='c', agent_id='codex', instruction='Dependent C',
                 depends_on=[] if independent_c else ['a']),
        ])
        raw = 'Controlled plan\n```agent-collaboration\n' + json.dumps(item) + '\n```\n@Grok'
        service.register_entry(job, 'conversation', 'codex', 'Controlled private request', item, raw)
        return service

    @staticmethod
    def attempt(service, job, call_id):
        with service.store.transaction() as db:
            row = db.execute('SELECT * FROM collab_attempts WHERE job_id=? AND call_id=?',
                             (job, call_id)).fetchone()
            if row is None:
                raise AssertionError('Transport has no original reserved attempt')
            return dict(row)

    @staticmethod
    def task_states(service, job):
        return {task['task_id']: task['state'] for task in service.material(job)[1]}

    @staticmethod
    def admission_snapshot(service, job):
        with service.store.transaction() as db:
            return {table: [tuple(row) for row in db.execute(
                'SELECT * FROM ' + table + ' WHERE job_id=? ORDER BY rowid', (job,))]
                for table in ('collab_calls', 'collab_attempts', 'collab_tasks',
                              'collab_lifecycle', 'collab_attempt_evidence')}

    def wait_for_phase(self, service, job, phase):
        until = time.monotonic() + 5
        pause = threading.Event()
        while time.monotonic() < until:
            if service.store.snapshot(job)['phase'] == phase:
                return
            pause.wait(.01)
        self.fail('Original route did not persist phase ' + phase)

    def test_two_callbacks_overlap_then_dependency_and_owner_receive_accepted_results(self):
        barrier = threading.Barrier(2, timeout=5)
        lock = threading.Lock()
        calls = []
        active = set()
        peaks = []

        def invoke(job, agent, role, prompt, **kwargs):
            original = self.attempt(service, job, kwargs['call_id'])
            task = original['original_task_id']
            with lock:
                calls.append((task, agent, role, kwargs.get('execution_policy')))
            if task in {'a', 'b'}:
                self.assertEqual(role, 'collaborator')
                self.assertEqual(kwargs.get('execution_policy'), 'readonly_parallel_v1')
                self.assertEqual(original['target_attempt'], 1)
                with lock:
                    active.add(task)
                    peaks.append(len(active))
                try:
                    barrier.wait()
                    self.assertEqual(self.task_states(service, job)['c'], 'pending')
                    return 'completed', self.reply(text='result-' + task)
                finally:
                    with lock:
                        active.remove(task)
            if task == 'c':
                self.assertEqual(self.task_states(service, job)['a'], 'completed')
                self.assertEqual(role, 'collaborator')
                return 'completed', self.reply(text='result-c')
            self.assertEqual(role, 'owner')
            self.assertEqual(self.task_states(service, job),
                             {'a': 'completed', 'b': 'completed', 'c': 'completed'})
            return 'completed', self.reply(text='owner checked every accepted result')

        service = self.registered(invoke)
        service.drive('job')
        before_repeat = self.admission_snapshot(service, 'job')
        service.drive('job')
        self.assertEqual(before_repeat, self.admission_snapshot(service, 'job'))
        self.assertEqual(max(peaks), 2)
        self.assertCountEqual(calls[:2], [('a', 'codex', 'collaborator', 'readonly_parallel_v1'),
                                        ('b', 'grok', 'collaborator', 'readonly_parallel_v1')])
        self.assertEqual([item[0] for item in calls[2:]], ['c', None])
        with service.store.transaction() as db:
            attempts = [tuple(row) for row in db.execute(
                "SELECT original_task_id,target_attempt,count(*) FROM collab_attempts "
                "WHERE job_id='job' AND role='collaborator' GROUP BY original_task_id,target_attempt")]
        self.assertCountEqual(attempts, [('a', 1, 1), ('b', 1, 1), ('c', 1, 1)])
        self.assertEqual(service.store.snapshot('job')['phase'], 'completed')

    def test_group_reserves_both_original_attempts_and_budget_once_without_transport(self):
        service = self.registered()
        before_used = service.store.snapshot('job')['used']
        group = service.store.reserve_ready_group('job', ['a', 'b'])
        self.assertEqual(len(group), 2)
        self.assertTrue(all(item['created'] for item in group))
        self.assertCountEqual([(r['attempt']['original_task_id'], r['attempt']['agent_id'],
                                r['attempt']['role'], r['attempt']['target_attempt']) for r in group],
                              [('a', 'codex', 'collaborator', 1), ('b', 'grok', 'collaborator', 1)])
        self.assertEqual(self.task_states(service, 'job'),
                         {'a': 'running', 'b': 'running', 'c': 'pending'})
        self.assertEqual(service.store.snapshot('job')['used'], before_used + 2)
        reserved = self.admission_snapshot(service, 'job')
        with self.assertRaises(ValueError):
            service.store.reserve_ready_group('job', ['a', 'b'])
        self.assertEqual(reserved, self.admission_snapshot(service, 'job'))

    def test_invalid_group_identity_authorization_dependency_or_budget_rolls_back_every_row(self):
        for kind in ('same-agent', 'authorization', 'dependency', 'budget'):
            with self.subTest(kind=kind):
                job = 'invalid-' + kind
                service = self.registered(job=job, independent_c=kind == 'same-agent',
                                          b_depends=kind == 'dependency')
                selected = ['a', 'c'] if kind == 'same-agent' else ['a', 'b']
                with service.store.transaction() as db:
                    if kind == 'authorization':
                        # Simulate invitation revocation after a scheduler's ready view.
                        db.execute('UPDATE collab_authorizations SET targets=? WHERE job_id=?', ('[]',job))
                    elif kind == 'budget':
                        db.execute('UPDATE collab_lifecycle SET round_limit=4 WHERE job_id=?', (job,))
                before = self.admission_snapshot(service, job)
                with self.assertRaises(ValueError):
                    service.store.reserve_ready_group(job, selected)
                self.assertEqual(before, self.admission_snapshot(service, job))
                self.assertEqual(self.task_states(service, job),
                                 {'a': 'pending', 'b': 'pending', 'c': 'pending'})

    def test_unknown_exit_halts_future_dispatch_but_collects_later_sibling_success(self):
        barrier = threading.Barrier(2, timeout=5)
        invoked = []
        lock = threading.Lock()

        def invoke(job, agent, role, prompt, **kwargs):
            task = self.attempt(service, job, kwargs['call_id'])['original_task_id']
            with lock:
                invoked.append(task)
            self.assertIn(task, {'a', 'b'})
            barrier.wait()
            if task == 'a':
                return InvocationResult('failed', 'Original exit/effects remain unknown', False)
            # Require the sibling to settle after the halt was actually persisted.
            self.wait_for_phase(service, job, 'failed')
            return 'completed', self.reply(text='sibling result retained after unknown exit')

        service = self.registered(invoke)
        service.drive('job')
        self.assertCountEqual(invoked, ['a', 'b'])
        self.assertEqual(self.task_states(service, 'job'),
                         {'a': 'failed', 'b': 'completed', 'c': 'pending'})
        self.assertEqual(service.store.snapshot('job')['phase'], 'failed')
        before_repeat = self.admission_snapshot(service, 'job')
        service.drive('job')
        self.assertEqual(before_repeat, self.admission_snapshot(service, 'job'))
        _, _, stored = service.material('job')
        self.assertTrue(any('sibling result retained' in call['text']
                            for call in stored if call['state'] == 'completed'))
        self.assertFalse(any(call['role'] in {'owner','final'} for call in stored))

    def test_released_route_failure_preserves_success_and_does_not_unlock_failed_dependency(self):
        barrier = threading.Barrier(2, timeout=5)
        collaborators = []
        lock = threading.Lock()

        def invoke(job, agent, role, prompt, **kwargs):
            task = self.attempt(service, job, kwargs['call_id'])['original_task_id']
            if role == 'collaborator':
                with lock:
                    collaborators.append(task)
                self.assertIn(task, {'a', 'b'})
                barrier.wait()
                if task == 'a':
                    return InvocationResult('failed', 'Ordinary confirmed/released failure', True)
                return 'completed', self.reply(text='independent successful result')
            self.assertEqual(role, 'owner')
            self.assertEqual(self.task_states(service, job),
                             {'a': 'failed', 'b': 'completed', 'c': 'pending'})
            return 'completed', self.reply('blocked', 'Recovery still open; dependent task not executed')

        service = self.registered(invoke)
        service.drive('job')
        self.assertCountEqual(collaborators, ['a', 'b'])
        self.assertEqual(self.task_states(service, 'job'),
                         {'a': 'failed', 'b': 'completed', 'c': 'pending'})
        self.assertEqual(service.store.snapshot('job')['phase'], 'blocked')
        before_repeat = self.admission_snapshot(service, 'job')
        service.drive('job')
        self.assertEqual(before_repeat, self.admission_snapshot(service, 'job'))
        with service.store.transaction() as db:
            failed_calls = db.execute("SELECT count(*) FROM collab_calls WHERE job_id='job' AND state='failed'").fetchone()[0]
            c_attempts = db.execute("SELECT count(*) FROM collab_attempts WHERE job_id='job' AND original_task_id='c'").fetchone()[0]
        self.assertEqual((failed_calls, c_attempts), (1, 0))

    def test_default_mode_remains_serial_and_does_not_add_readonly_policy(self):
        order = []

        def invoke(job, agent, role, prompt, **kwargs):
            self.assertNotIn('execution_policy', kwargs)
            task = self.attempt(service, job, kwargs['call_id'])['original_task_id']
            if task == 'b':
                self.assertEqual(self.task_states(service, job)['a'], 'completed')
            if task == 'c':
                self.assertEqual(self.task_states(service, job)['a'], 'completed')
            if role == 'owner':
                self.assertEqual(self.task_states(service, job),
                                 {'a': 'completed', 'b': 'completed', 'c': 'completed'})
            order.append(task)
            return 'completed', self.reply(text='serial-' + str(task))

        service = self.registered(invoke, parallel=None)
        self.assertFalse(service.readonly_parallel)
        service.drive('job')
        self.assertEqual(order, ['a', 'b', 'c', None])
        self.assertEqual(service.store.snapshot('job')['phase'], 'completed')

    def test_only_width_two_and_a_real_boolean_are_supported(self):
        invalid = [dict(parallel_width=value) for value in (0, 1, 3, True, 2.0)]
        invalid += [dict(readonly_parallel=value) for value in (0, 1, '1', None)]
        for options in invalid:
            with self.subTest(options=options), self.assertRaises(ValueError):
                CollaborationService(self.path, self.no_transport, lambda unused: True, **options)
            self.assertFalse(self.path.exists(), 'Invalid settings must fail before opening a database')
        service = CollaborationService(self.path, self.no_transport, lambda unused: True,
                                       readonly_parallel=True, parallel_width=2)
        self.assertTrue(service.readonly_parallel)


if __name__ == '__main__':
    unittest.main()
