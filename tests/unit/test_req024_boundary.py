"""A10. Test real desktop worker exclusion separately from per-room admission."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.unit.test_req023_send import Fixture, TEAM, request, roster, web


@unittest.skipUnless(os.name == 'nt', 'Windows desktop member mutex')
class ExecutionBoundary(Fixture):
    def test_accepted_in_b_does_not_mean_second_execution(self):
        from workbench.desktop import project_access

        profile = SimpleNamespace(project=self.tmp / 'project', database=self.path,
                                  project_id=(11, 1), database_id=(11, 2))
        profile.project.mkdir()
        access = project_access.ProjectAccess(self.tmp / 'settings', profile, web)
        store = access.store
        store.root.mkdir(parents=True)
        rows = {a: dict(command='fixture', account=a, generation='test-account',
                        files='read', collaboration=True) for a in TEAM}
        for agent in TEAM:
            (self.tmp / agent / 'client').mkdir(parents=True)

        # Supply only synthetic identities and binaries. Retain ProjectAccess.worker,
        # MemberStore.pin, the native Windows gate and the worker's failure return.
        self.h.desktop_members = lambda: roster(TEAM)
        self.enterContext(patch.object(store, 'details', side_effect=rows.get))
        self.enterContext(patch.object(store, '_account', side_effect=lambda a: self.tmp / a))
        self.enterContext(patch.object(store, '_program', side_effect=lambda *_: nullcontext()))
        self.enterContext(patch.object(access, 'current', side_effect=lambda a, _: store._public(rows[a])))
        self.enterContext(patch.object(project_access, 'Grant'))
        self.enterContext(patch.object(web, 'DESKTOP_ACCESS', access))
        self.enterContext(patch.object(web, 'active_run', side_effect=self.h.ACTIVE_RUNS.get))
        failed = self.enterContext(patch.object(web, 'worker_reply', return_value='blocked'))

        def admit(label, who):
            ack = self.accept(request(label, [who], managed=True), [who])
            mid = ack['assistant_message_ids'][who]
            run = self.h.ACTIVE_RUNS[mid]
            run['execution'] = SimpleNamespace(parallel_launch_gate=None, working_directory=profile.project,
                                               member_files_mode='none', member_audience=SimpleNamespace(on_demand=False))
            return run

        # Only a controlled worker can run. B and C are both submitted while A
        # holds its grant. After release a fresh request must enter; B is not retried.
        entered = []

        @web._member_worker
        def execute(room, prompt, mid, uid):
            entered.append(mid)
            return 'entered'

        def run_one(label, who):
            run = admit(label, who)
            _, room, text, mid, uid = self.calls[-1]['args']
            return run['message_id'], pool.submit(execute, room, text, mid, uid).result(10)

        with ThreadPoolExecutor(max_workers=1) as pool:
            for who, other in zip(TEAM, TEAM[1:] + TEAM[:1]):
                with self.subTest(agent=who, other=other):
                    a = admit('A', who)
                    with access.worker(a):
                        b, state = run_one('B', who)
                        self.assertEqual(state, 'blocked')
                        failed.assert_called_once_with(b, '该成员正在使用，请等待操作结束后再试。', 'failed')
                        failed.reset_mock()
                        c, state = run_one('C', other)
                        self.assertEqual(state, 'entered')
                        self.assertIsNotNone(a['execution'].member_grant)
                    d, state = run_one('D', who)
                    self.assertEqual(state, 'entered')
                    self.assertEqual(entered, [c, d])
                    entered.clear()
        self.assertEqual(len(self.calls), 12)
