"""REQ-021 real HTTP regression cases for pre-admission, deadlines and long rooms."""
import json
from unittest.mock import patch

import web_chat as web
from tests.unit.test_stop_scope import StopFixture
from workbench.execution.managed_process import ProcessResult


class LongRoomTests(StopFixture):
    def test_only_a_valid_stop_view_supplements_a_full_page_while_running(self):
        mid = self.send('A')['codex']
        self.sql("""WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<505)
            INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
            SELECT 'A','user','codex','later','2099','completed' FROM n""")
        original = self.state()
        for limit in (2, 500):
            url = f'/api/messages?conversation_id=A&limit={limit}'
            status, page = self.http(url)
            self.assertEqual((status, len(page['messages'])), (200, limit + 1))
            pinned, = [row for row in page['messages'] if row['id'] == mid]
            self.assertEqual(pinned['stop_control']['kind'], 'answer')
            regular = [row for row in page['messages'] if row['id'] != mid]
            for headers in ({'X-Stop-View': None}, {'X-Capability-Token': None},
                            {'X-Stop-View': None, 'X-Capability-Token': None}, {'X-Stop-View': 'invalid'}):
                with self.subTest(limit=limit, headers=tuple(headers.items())):
                    code, plain = self.http(url, headers=headers)
                    self.assertEqual((code, len(plain['messages'])), (200, limit))
                    self.assertNotIn('stop_supported', plain)
                    self.assertEqual(plain['messages'], regular)
        self.assertEqual(original, self.state())

    def test_legacy_limits_and_shape_with_newer_bridge_rows_and_an_exited_answer(self):
        mid = self.send('A')['codex']
        proof = self.proof(mid)
        self.sql("INSERT OR IGNORE INTO agents VALUES ('peer','Peer','v','m','r','0','0')")
        self.sql("""INSERT INTO messages(conversation_id,sender_id,recipient_id,content,created_at)
            VALUES ('A','peer','peer','newer 1','2098'), ('A','peer','peer','newer 2','2099')""")
        url = '/api/messages?conversation_id=A&limit=2'
        legacy = {'X-Stop-View': None}
        for phase in ('pending', 'cancelled'):
            with self.subTest(phase=phase):
                raw = self.http(url, headers=legacy)[1]['messages']
                self.assertEqual([m['source'] for m in raw], ['bridge', 'bridge'])
                visible = self.http(url)[1]['messages']
                self.assertEqual([m['source'] for m in visible], ['workbench', 'bridge', 'bridge'])
                self.assertEqual((visible[0]['id'], visible[0]['status']), (mid, phase))
                self.assertEqual(visible[1:], raw)
            if phase == 'pending':
                execution = web.begin_execution(mid, source_kind='workbench')
                self.assertEqual(self.stop(mid, proof), 200)
                execution.result = ProcessResult('cancelled', -1, b'', b'', 'confirmed')
                self.assertTrue(web.finish_execution(mid))
                web.unregister_active_run(mid)
        plain = self.http(
            '/api/messages?conversation_id=A&limit=10', headers=legacy)[1]['messages']
        original, = [m for m in plain if m['source'] == 'workbench' and m['id'] == mid]
        self.assertNotIn('stop_outcome', original)
        self.assertEqual(visible[0]['stop_outcome'], 'released')

    def test_cancel_result_survives_overflow_unregister_and_reopen(self):
        mid = self.send('A')['codex']
        control = self.proof(mid)
        self.sql("""WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<505)
            INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
            SELECT 'A','user','codex','newer','2099','completed' FROM n""")
        self.assertEqual(self.proof(mid), control)
        self.assertEqual(self.stop(mid, control), 200)
        web.unregister_active_run(mid)
        for reopened in (False, True):
            if reopened:
                self.serving.close()
                web.COLLAB_SERVICE = None
                self.start_service()
            status, page = self.http('/api/messages?conversation_id=A&limit=500')
            self.assertEqual(status, 200)
            rows = [m for m in page['messages'] if m['id'] == mid]
            self.assertEqual(len(rows), 1)
            plain = self.http('/api/messages?conversation_id=A&limit=500', headers={'X-Stop-View': None})
            self.assertEqual((plain[0], len(plain[1]['messages'])), (200, 500))
            self.assertNotIn(mid, [item['id'] for item in plain[1]['messages']])
            self.assertEqual(rows[0]['status'], 'cancelled')
            self.assertNotIn('stop_control', rows[0])
            self.assertNotIn(mid, self.messages('B', seq=2))
        self.assertEqual(self.sql('SELECT count(*) FROM execution_runs'), [(0,)])

    def test_recent_collaboration_stop_and_cleanup_survive_older_ids(self):
        for action in ('stop', 'cleanup'):
            with self.subTest(action=action):
                self.plan(action, reserve=True)
                with patch.object(web, 'utc_now', lambda: '2001-01-01T01:00:00+00:00'):
                    mid = self.bind_call(action)
                if action == 'cleanup':
                    self.sql("UPDATE collab_lifecycle SET phase='failed', reason='first' WHERE job_id=?", action)
                self.sql("""WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<505)
                    INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
                    SELECT 'A','codex','user','other','2002-01-01T01:00:01+00:00',
                        CASE WHEN i<=20 THEN 'cancelled' ELSE 'completed' END FROM n""")
                control = self.task(action)['stop_control']
                self.assertEqual(control['kind'], action)
                self.assertEqual(self.end(control, job=action)[0], 200)
                self.assertTrue(web.is_run_cancelled(mid))
                web.unregister_active_run(mid)
                url = '/api/messages?conversation_id=A&limit=500'
                legacy = self.http(url, headers={'X-Stop-View': None})[1]['messages']
                self.assertEqual(len(legacy), 500)
                self.assertFalse(any(row['id'] == mid for row in legacy))
                self.assertEqual(self.task(action)['stop_outcome'], 'released')
                page = self.http(url)[1]['messages']
                self.assertEqual([row['status'] for row in page if row['id'] == mid], ['cancelled'])

    def test_older_card_retains_committed_unconfirmed_and_confirmed_results(self):
        self.plan(waiting=True)
        self.plan('two', waiting=True)
        for i in range(21):
            self.plan(f'old-{i}')
        self.sql("UPDATE collab_lifecycle SET phase='completed' WHERE job_id LIKE 'old-%'")
        self.assertEqual(self.end(self.task('two')['stop_control'], job='two')[0], 200)
        with patch.object(self.service, '_start_background', side_effect=RuntimeError('handoff')):
            self.assertEqual(self.end(self.task()['stop_control'])[0], 503)
        for reopened in (False, True):
            if reopened:
                self.serving.close()
                web.COLLAB_SERVICE = None
                self.start_service()
            tasks = self.http('/api/collaboration/tasks?conversation_id=A')[1]['tasks']
            self.assertEqual(len(tasks), len({t['state']['job_id'] for t in tasks}))
            result = {t['state']['job_id']: t.get('stop_outcome') for t in tasks}
            self.assertEqual(result.get('one'), 'unconfirmed')
            self.assertEqual(result.get('two'), 'released')
            plain = self.http('/api/collaboration/tasks?conversation_id=A', headers={'X-Stop-View': None})
            self.assertEqual((plain[0], len(plain[1]['tasks'])), (200, 20))
            self.assertNotIn('stop_control', self.task())
            self.assertFalse(self.http('/api/collaboration/tasks?conversation_id=B', seq=2)[1]['tasks'])
        self.assertEqual(self.sql('SELECT count(*) FROM collab_operations'), [(2,)])
        self.service.invoke.assert_not_called()

    def test_old_unknown_exit_stays_visible_while_the_domain_is_quiescing(self):
        mid = self.send('A')['codex']
        proof = self.proof(mid)
        execution = web.begin_execution(mid, source_kind='workbench')
        self.sql("""WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<505)
            INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
            SELECT 'A','user','codex','later','2026','completed' FROM n""")
        self.assertEqual(self.stop(mid, proof), 200)
        execution.result = ProcessResult('failed', 1, b'', b'', 'unknown')
        self.assertFalse(web.finish_execution(mid))
        web.unregister_active_run(mid)
        status, page = self.http('/api/messages?conversation_id=A&limit=500')
        self.assertEqual(status, 200)
        by_id = {m['id']: m for m in page['messages']}
        self.assertEqual((len(page['messages']), len(by_id)), (501, 501))
        self.assertEqual(by_id[mid]['stop_outcome'], 'unconfirmed')
        self.assertIn('人工核验', by_id[mid]['content'])
        self.assertEqual(self.sql('SELECT state FROM execution_domains'), [('quiescing',)])

    def test_exit_needs_a_valid_original_fence_but_allows_a_later_domain_owner(self):
        mid = self.send('A')['codex']
        execution = web.begin_execution(mid, source_kind='workbench')
        self.assertEqual(self.stop(mid, self.proof(mid)), 200)
        execution.result = ProcessResult('cancelled', -1, b'', b'', 'confirmed')
        self.assertTrue(web.finish_execution(mid))
        web.unregister_active_run(mid)
        original = execution.token.fence

        def replace(value):
            self.sql("""UPDATE execution_runs SET config_snapshot=json_set(
                config_snapshot,'$.execution_identity.fence',?) WHERE source_message_id=?""", value, mid)

        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
        current = self.send('A', ('grok',))['grok']
        prior, = self.sql('SELECT config_snapshot FROM execution_runs WHERE source_message_id=?', mid)[0]
        for invalid in (2**63, 2**100):
            with self.subTest(invalid=invalid):
                damaged = json.loads(prior)
                damaged['execution_identity']['fence'] = invalid
                self.sql('UPDATE execution_runs SET config_snapshot=? WHERE source_message_id=?',
                         json.dumps(damaged), mid)
                page = self.messages('A')
                self.assertEqual(page[mid]['stop_outcome'], 'unconfirmed')
                self.assertIn('stop_control', page[current])
        self.assertEqual(self.stop(current, page[current]['stop_control']['proof']), 200)
        self.sql('UPDATE execution_runs SET config_snapshot=? WHERE source_message_id=?', prior, mid)
        for value in (0, -1, original + 1, 2**62):
            replace(value)
            self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
        replace(original)
        another = self.send('A')['codex']
        newer = web.begin_execution(another, source_kind='workbench')
        self.addCleanup(web.unregister_active_run, another)
        self.addCleanup(web.finish_execution, another, outcome='failed')
        self.assertGreater(newer.token.fence, original)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
        replace(newer.token.fence)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
        self.assertFalse(web.is_run_cancelled(another))
        replace(original)
        self.sql('UPDATE execution_runs SET cancel_requested=0 WHERE source_message_id=?', mid)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')


class PreAdmissionTests(StopFixture):
    def test_notification_cannot_claim_a_new_registration_with_the_same_ids(self):
        for timing in ('after', 'during', 'other_call', 'copied_nonce'):
            for failed in (False, True):
                job = f'{timing}-{failed}'
                with self.subTest(timing=timing, failed=failed):
                    self.plan(job, reserve=True)
                    mid = self.bind_call(job)
                    if failed:
                        self.sql("UPDATE collab_lifecycle SET phase='failed', reason='first' WHERE job_id=?", job)
                    control = self.task(job)['stop_control']
                    self.assertEqual(control['kind'], 'cleanup' if failed else 'stop')
                    old = web.active_run(mid)
                    old_nonce = old['dispatch_nonce']
                    view = self.server.stop_views.get('a' * 32 + '.1')
                    snapshot = view.registrations
                    queued = []

                    def replace():
                        web.unregister_active_run(mid, expected=old)
                        call = 'other' if timing == 'other_call' else 'call'
                        web.register_active_run(mid, 'A', 'codex', collaboration=(job, call))
                        if timing == 'copied_nonce':
                            web.active_run(mid)['dispatch_nonce'] = old_nonce

                    def read(job_id, ids):
                        data = snapshot(job_id, ids)
                        if timing == 'during':
                            replace()
                        return data

                    with (patch.object(view, 'registrations', read),
                          patch.object(self.service, '_start_background', queued.append)):
                        status = self.end(control, job=job)[0]
                    if timing != 'during':
                        replace()
                    new = web.active_run(mid)
                    self.assertIsNot(new, old)
                    if timing == 'during':
                        self.assertEqual((status, queued), (409, []))
                        self.assertEqual(self.sql("SELECT status FROM workbench_messages WHERE id=?", mid),
                                         [('pending',)])
                    else:
                        self.assertEqual((status, len(queued)), (200, 1))
                        with self.assertLogs(level='WARNING'):
                            queued[0]()
                        self.assertEqual(self.task(job)['stop_outcome'], 'unconfirmed')
                        self.assertEqual(self.sql("SELECT state FROM collab_events WHERE job_id=?", job),
                                         [('pending',)])
                    self.assertFalse(old['cancel_requested'] or new['cancel_requested'])
                    web.unregister_active_run(mid, expected=new)
                    if timing != 'during':
                        self.service.events(job, resume=False)
                        self.assertEqual(self.task(job)['stop_outcome'], 'released')
        self.service.invoke.assert_not_called()

    def test_competing_event_pump_cannot_deliver_without_the_original_slot(self):
        from workbench.collaboration.collaboration_service import DispatchHalted
        self.plan(reserve=True)
        mid = self.bind_call()
        queued = []
        control = self.task()['stop_control']
        with patch.object(self.service, '_start_background', queued.append):
            self.assertEqual(self.end(control)[0], 200)
            self.assertFalse(self.end(control)[1]['changed'])
        self.assertEqual(len(queued), 1)
        with self.assertRaises(DispatchHalted):
            self.service.events('one', resume=False)
        self.assertFalse(web.is_run_cancelled(mid))
        self.assertEqual(self.task()['stop_outcome'], 'unconfirmed')
        queued[0]()
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertEqual(self.task()['stop_outcome'], 'released')
        self.assertEqual(self.sql('SELECT count(*) FROM collab_operations'), [(1,)])
        self.service.invoke.assert_not_called()

    def test_same_agent_same_room_swapped_into_unstarted_attempt_does_not_stop_either(self):
        ordinary = self.send('A')['codex']
        normal = self.proof(ordinary)
        self.plan(reserve=True)
        expected = self.bind_call()
        control = self.task()['stop_control']
        self.sql("UPDATE collab_attempts SET message_id=? WHERE job_id='one'", ordinary)
        before = self.state()
        self.assertEqual(self.end(control)[0], 409)
        self.assertNotIn('stop_control', self.task())
        self.assertEqual(self.stop(ordinary, normal), 409)
        self.assertEqual(self.state(), before)
        self.assertFalse(web.is_run_cancelled(expected) or web.is_run_cancelled(ordinary))
        self.service.cancel.assert_not_called()
        self.sql("UPDATE collab_attempts SET message_id=? WHERE job_id='one'", expected)
        self.assertEqual(self.end(self.task()['stop_control'])[0], 200)
        self.assertTrue(web.is_run_cancelled(expected))
        self.assertFalse(web.is_run_cancelled(ordinary))
        self.assertEqual(self.sql('SELECT status FROM workbench_messages WHERE id=?', ordinary), [('pending',)])
        # The untouched answer must still be admissible, not just look pending.
        original = web.begin_execution(ordinary, source_kind='workbench')
        original.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
        web.update_workbench_message(ordinary, 'intended reply', 'completed')
        self.assertTrue(web.finish_execution(ordinary))
        self.assertEqual(self.sql('SELECT status FROM workbench_messages WHERE id=?', ordinary), [('completed',)])

    def test_missing_or_changed_registration_cannot_claim_an_unadmitted_message(self):
        self.plan(reserve=True)
        mid = self.bind_call()
        initial = self.task()['stop_control']
        web.unregister_active_run(mid)
        self.assertNotIn('stop_control', self.task())
        self.assertEqual(self.end(initial)[0], 409)
        web.register_active_run(mid, 'A', 'codex', collaboration=('one','call'))
        self.assertEqual(self.end(initial)[0], 409)
        new = self.task()['stop_control']
        self.assertNotEqual(initial['proof'], new['proof'])
        self.sql("UPDATE collab_attempts SET message_id=NULL, dispatch_stage='reserved'")
        self.assertNotIn('stop_control', self.task())
        self.assertEqual(self.end(new)[0], 409)
        self.assertFalse(web.is_run_cancelled(mid))
        self.assertEqual(self.sql("SELECT status FROM workbench_messages WHERE id=?", mid), [('pending',)])
        self.service.cancel.assert_not_called()

    def test_failed_cleanup_does_not_take_an_unrelated_slot_with_or_without_registration(self):
        ordinary = self.send('A')['codex']
        self.plan(reserve=True)
        mid = self.bind_call()
        self.sql("UPDATE collab_lifecycle SET phase='failed',reason='retain'")
        initial = self.task()['stop_control']
        self.assertEqual(initial['kind'], 'cleanup')
        self.sql('UPDATE collab_attempts SET message_id=?', ordinary)
        before = self.state()
        for registered in (True, False):
            if not registered:
                web.unregister_active_run(ordinary)
            self.assertNotIn('stop_control', self.task())
            self.assertEqual(self.end(initial)[0], 409)
            self.assertEqual(self.state(), before)
            self.assertFalse(web.is_run_cancelled(mid))
            self.service.cancel.assert_not_called()
        self.sql('UPDATE collab_attempts SET message_id=?', mid)
        self.assertEqual(self.end(self.task()['stop_control'])[0], 200)
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertEqual(self.sql('SELECT phase,reason FROM collab_lifecycle'), [('failed', 'retain')])
        self.assertEqual(self.sql('SELECT status FROM workbench_messages WHERE id=?', ordinary), [('pending',)])


class WaitingPlanTests(StopFixture):
    def enter(self, *, delegated=False, clarify=False):
        # Take the real planner path. Only the external answer is controlled.
        from tests.unit.test_r4_waiting_scope import WaitingScopeTests
        payload = WaitingScopeTests.entry(independent=None if clarify else ['independent'])
        if delegated:
            payload['plan']['owner_id'] = 'grok'
        if clarify:
            del payload['plan']
        mid = self.send('A', entry=True)['codex']
        user, = self.sql("SELECT id FROM workbench_messages WHERE sender_id='user'")

        with patch.object(web, 'run_codex', self.planner(payload)):
            web.run_agent_task('codex', 'A', '@codex plan', mid, user[0])
        return f'entry-{mid}'

    @staticmethod
    def planner(payload):
        def respond(room, prompt, message_id, _user_id):
            execution = web.active_run(message_id)['execution']
            execution.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
            reply = 'Planning\n```agent-collaboration\n' + json.dumps(payload) + '\n```'
            return web.worker_reply(message_id, reply, 'completed')
        return respond

    def _independent_result(self, *, exited, on_time=False):
        """Real reservation, dispatch and HTTP. Control the peer reply and pre-receipt ordering."""
        from tests.unit.test_r4_waiting_scope import WaitingScopeTests
        job = self.enter()
        self.service.kick.assert_called_once_with(job)  # Initial scheduling by the entry.
        self.now = 1000
        self.plan('peer', 'B', waiting=True)
        self.store.confirm_deadline_publication('peer', 'question')
        peer = self.store.view('peer', 'B')
        workers, observations = [], []

        def worker(room, prompt, mid, user):
            workers.append(mid)
            if exited:
                return self.planner(WaitingScopeTests.reply('completed'))(room, prompt, mid, user)
            if on_time:
                self.store.operate(job, 'A', 'receipt', 'answer', 'yes',
                                   question_generation=self.task(job)['deadline']['generation'])
            web.active_run(mid)['execution'].result = ProcessResult('failed', 1, b'', b'', 'unknown')
            return web.worker_reply(mid, 'failed', 'failed')

        def transport(*args, **kwargs):
            result = web.invoke_collaboration(*args, **kwargs)
            if exited:
                # A successful execution can still have a reserved business call.
                target = self.task(job)['stop_control']
                observations.append(self.end(target, job=job)[0])
            return result

        with (patch.object(self.service, 'invoke', transport),
              patch.object(web, 'run_codex', worker), patch.object(web, 'agent_worker', return_value=worker),
              patch('workbench.collaboration.production_deadline.utc_ms', lambda: self.now)):
            self.service.drive(job)
        self.assertEqual(self.store.view('peer', 'B'), peer)
        self.assertEqual(observations, [200] if exited else [])
        self.assertEqual(len(workers), 1)
        self.service.kick.assert_called_once_with(job)
        return job, workers[0], peer

    def test_failed_plan_residual_is_actionable_before_the_old_question_expires(self):
        job, mid, other = self._independent_result(exited=False)
        self.now = 12000
        self.service._scan_once()
        task = self.task(job)
        self.assertEqual((task['state']['phase'], task['deadline']['decision']), ('failed', 'pending'))
        self.assertTrue(task['cleanup_pending'])
        self.assertEqual(self.sql('SELECT state,exit_confirmed FROM execution_runs WHERE source_message_id=?', mid),
                         [('quiescing', 0)])
        control = task['stop_control']
        self.assertEqual((control['kind'], control['active'], control['waiting'], control['answered']),
                         ('cleanup', 1, False, False))
        self.sql("UPDATE collab_deadline_questions SET conversation_id='B' WHERE job_id=?", job)
        self.assertNotIn('stop_control', self.task(job))
        self.assertEqual(self.end(control, job=job)[0], 409)
        self.service.cancel.assert_not_called()
        self.sql("UPDATE collab_deadline_questions SET conversation_id='A' WHERE job_id=?", job)
        # Extra open clocks must not be silently retired by a cleanup.
        self.sql("""INSERT INTO collab_deadline_questions
            (job_id,generation,conversation_id,question_json,issued_ms,deadline_ms)
            SELECT job_id,'other','A',question_json,issued_ms-1,deadline_ms-1
            FROM collab_deadline_questions WHERE job_id=?""", job)
        self.assertNotIn('stop_control', self.task(job))
        self.assertEqual(self.end(control, job=job)[0], 409)
        self.service.cancel.assert_not_called()
        self.sql("DELETE FROM collab_deadline_questions WHERE job_id=? AND generation='other'", job)
        self.now = 179999
        self.assertEqual(self.end(control, job=job)[0], 200)
        after = self.task(job)
        self.assertEqual(after['state'], task['state'])
        self.assertEqual(after['deadline'], task['deadline'])
        self.assertEqual(after['stop_outcome'], 'unconfirmed')
        self.assertNotIn('stop_control', after)
        self.assertEqual(self.sql('SELECT state,cancel_requested,exit_confirmed FROM execution_runs WHERE source_message_id=?',
                                  mid), [('quiescing', 1, 0)])
        self.assertEqual(self.messages('A')[mid]['status'], 'failed')
        self.assertEqual(self.sql('SELECT kind,state FROM collab_events WHERE job_id=?', job),
                         [('cancel_then_cleanup', 'pending')])
        self.now = 180000
        self.service._scan_once()
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')
        self.assertEqual(self.task(job)['state'], task['state'])
        self.assertEqual(self.store.view('peer', 'B'), other)
        self.service.cancel.assert_called_once()
        self.service.kick.assert_called_once_with(job)

    def test_cleanup_preserves_received_answer_and_rechecks_retired_question(self):
        job, mid, other = self._independent_result(exited=False, on_time=True)
        before = self.task(job)
        self.assertEqual(before['deadline']['receipts'][0]['timing'], 'on_time')
        control = before['stop_control']
        self.assertFalse(control['waiting'])
        self.service._scan_once()
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')
        self.assertEqual(self.end(control, job=job)[0], 409)
        self.service.cancel.assert_not_called()
        self.assertEqual(self.end(self.task(job)['stop_control'], job=job)[0], 200)
        after = self.task(job)
        self.assertEqual(after['deadline']['receipts'], before['deadline']['receipts'])
        self.assertEqual(after['state'], before['state'])
        self.assertEqual(self.store.view('peer', 'B'), other)
        self.assertEqual(self.messages('A')[mid]['status'], 'failed')
        self.service.kick.assert_called_once_with(job)

    def _rejected_owner(self):
        """Resume a clarification. Stop after protocol rejection but before owner reception."""
        from workbench.collaboration import project_specs
        from workbench.collaboration.member_scope import Scope
        job = self.enter(clarify=True)
        self.now = 1000
        self.plan('peer', 'B', waiting=True)
        self.store.confirm_deadline_publication('peer', 'question')
        peer = self.store.view('peer', 'B')
        generation = self.task(job)['deadline']['generation']
        self.assertTrue(self.store.operate(job, 'A', 'clarified', 'answer', 'scope',
                                           question_generation=generation))
        scope = Scope('revision', ('codex',), ('1',), room_mode='none', room_revision=1)
        results = []

        def incomplete(room, prompt, mid, user):
            execution = web.active_run(mid)['execution']
            execution.member_registry = scope.registry()
            execution.member_role = web.COLLAB_CONTEXT.member_role
            execution.member_revision = scope.revision
            project_specs.prepare(execution, prompt, web.connect_workbench)
            execution.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
            return web.worker_reply(mid, 'No plan provided.', 'completed')

        def receive(*args, **kwargs):
            reply = web.invoke_collaboration(*args, **kwargs)
            mid = reply.message_id
            self.assertEqual((reply.state, reply.dispatch_allowed), ('failed', True))
            self.assertTrue(reply.receipt_error)
            self.assertEqual(self.messages('A')[mid]['status'], 'pending')
            results.append((mid, self.end(self.task(job)['stop_control'], job=job)[0]))
            return reply

        with (patch.object(self.service, 'invoke', receive),
              patch.object(web, 'agent_worker', return_value=incomplete),
              patch('workbench.collaboration.production_deadline.utc_ms', lambda: self.now)):
            self.service.drive(job)
        (mid, status), = results
        self.assertEqual(status, 200)
        return job, mid, peer

    def test_rejected_owner_finished_before_stop_retains_failed_run_and_confirmed_exit(self):
        job, mid, other = self._rejected_owner()
        self._check_finished_call(job, mid, other, 'owner', 'failed')
        self.sql('UPDATE execution_runs SET cancel_requested=1 WHERE source_message_id=?', mid)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')

    def test_finished_before_stop_and_before_reception_reports_exit_without_rewriting_run(self):
        job, mid, other = self._independent_result(exited=True)
        self._check_finished_call(job, mid, other, 'collaborator', 'completed')

    def _check_finished_call(self, job, mid, other, role, outcome):
        state = 'SELECT state,cancel_requested,exit_confirmed FROM execution_runs WHERE source_message_id=?'
        self.assertEqual(self.sql(state, mid), [(outcome, 0, 1)])
        self.assertEqual(self.sql('SELECT state FROM collab_calls WHERE role=? AND job_id=?', role, job),
                         [('cancelled',)])
        task = self.task(job)
        self.assertEqual((task['state']['phase'], task['stop_outcome']), ('stopped', 'released'))
        saved = self.messages('A')[mid]
        self.assertEqual((saved['status'], saved['stop_outcome']), ('cancelled', 'released'))
        self.serving.close()
        web.COLLAB_SERVICE = None
        self.start_service()
        self.now = 1000
        self.assertEqual(self.task(job)['stop_outcome'], 'released')
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
        self.assertEqual(self.sql(state, mid), [(outcome, 0, 1)])
        self.service.invoke.assert_not_called()
        self.service.cancel.assert_not_called()
        self.assertEqual(self.store.view('peer', 'B'), other)

    def test_finished_call_with_conflicting_evidence_never_claims_exit(self):
        job, mid, _ = self._independent_result(exited=True)
        original, = self.sql('SELECT config_snapshot FROM execution_runs WHERE source_message_id=?', mid)[0]
        for source, key, bad in (('collaboration_startup', 'outcome', 'failed'),
                                 ('execution_identity', 'exit_evidence', 'unknown'),
                                 ('collaboration_startup', 'fence', 2**63)):
            with self.subTest(source=source, key=key):
                value = json.loads(original)
                value[source][key] = bad
                self.sql('UPDATE execution_runs SET config_snapshot=? WHERE source_message_id=?',
                         json.dumps(value), mid)
                self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
                self.assertEqual(self.task(job)['stop_outcome'], 'unconfirmed')
        self.sql('UPDATE execution_runs SET config_snapshot=? WHERE source_message_id=?', original, mid)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
        for table, field, bad, good in (('collab_events', 'kind', 'cancel_then_finalize', 'cancel_then_stop'),
                                        ('collab_events', 'state', 'cancelled', 'done'),
                                        ('collab_bindings', 'conversation_id', 'B', 'A')):
            with self.subTest(table=table, field=field):
                query = f'UPDATE {table} SET {field}=? WHERE job_id=?'
                self.sql(query, bad, job)
                self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
                self.sql(query, good, job)
                self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
        self.sql("UPDATE collab_calls SET state='completed' WHERE role='collaborator' AND job_id=?", job)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')

    def replan(self, job, *, owner):
        from tests.unit.test_r4_waiting_scope import WaitingScopeTests
        question = self.task(job)['deadline']
        old = self.task(job)['stop_control']
        self.now += 12000
        self.assertTrue(self.store.operate(job, 'A', f'more-{self.now}', 'answer', 'scope',
                                           question_generation=question['generation']))
        payload = WaitingScopeTests.entry()
        if owner is None:
            del payload['plan']
        else:
            payload['plan']['owner_id'] = payload['plan']['final_responder_id'] = owner
            for task in payload['plan']['tasks']:
                task['agent_id'] = owner
        reply = self.planner(payload)
        with (patch.object(self.service, 'invoke', wraps=web.invoke_collaboration) as invoked,
              patch.object(web, 'run_codex', reply), patch.object(web, 'agent_worker', return_value=reply),
              patch('workbench.collaboration.production_deadline.utc_ms', lambda: self.now)):
            self.service.drive(job)
            self.assertEqual(invoked.call_count, 1)
        self.assertEqual(self.task(job)['state']['phase'], 'waiting_user')
        self.assertEqual(self.end(old, job=job)[0], 409)

    def _prelaunch(self, action, notify, *, refused=False, damaged=False, stop_at_ready=False):
        """Run the actual HTTP action and driver, ordering the background callback deterministically."""
        from tests.unit.test_r4_waiting_scope import WaitingScopeTests
        job = self.enter()
        self.plan('peer', 'B')
        peer = self.store.view('peer', 'B')
        initial = self.store.snapshot(job)
        del self.service.kick  # Restore the real per-job drive and deferred resume.
        self.service.invoke = web.invoke_collaboration
        if refused:
            self.service.cancel = lambda job_id: False
        register, unregister = web.register_active_run, web.unregister_active_run
        original, calls, notifications, responses = [], [], [], []

        def on_register(mid, *args, **kw):
            register(mid, *args, **kw)
            if original:
                return
            original.append(mid)
            with patch.object(self.service, '_start_background', notifications.append):
                if action == 'stop':
                    responses.append(self.end(self.task(job)['stop_control'], job=job))
                elif action == 'expiry':
                    self.now = 180001
                    self.service._scan_once()
                else:
                    responses.append(self.http('/api/collaboration/action', dict(
                        action='finalize', job_id=job, conversation_id='A', operation_id='finish-once')))
            if notify == 'early':
                notifications.pop()()
                if damaged:
                    self.sql("UPDATE collab_operations SET body=? WHERE job_id=? AND operation_id=?",
                             '{"action":"append"}', job, 'finish-once')

        def on_unregister(mid, *args, **kw):
            unregister(mid, *args, **kw)
            if original == [mid] and notify == 'middle':
                notifications.pop()()
                if stop_at_ready:
                    responses.append(self.end(self.task(job)['stop_control'], job=job))

        def worker(*args):
            calls.extend(self.sql('SELECT role FROM collab_attempts WHERE message_id=?', args[2]))
            return self.planner(WaitingScopeTests.reply('completed'))(*args)

        with (patch.object(web, 'register_active_run', on_register),
              patch.object(web, 'unregister_active_run', on_unregister),
              patch.object(web, 'run_codex', worker), patch.object(web, 'agent_worker', return_value=worker),
              patch('workbench.collaboration.production_deadline.utc_ms', lambda: self.now)):
            self.assertTrue(self.service.kick(job))
            if notify == 'late':
                notifications.pop()()
            self.assertFalse(notifications)
            for self.now in (190000, 480000):
                self.service._scan_once()

        self.assertEqual(len(responses), int(action != 'expiry') + int(stop_at_ready))
        for code, result in responses:
            self.assertEqual(code, 200, result)
            self.assertTrue(result['changed'])
        self.assertEqual(len(original), 1)
        self.assertEqual(self.sql('SELECT count(*) FROM execution_runs WHERE source_message_id=?',
                                  original[0]), [(0,)])
        self.assertEqual(self.store.view('peer', 'B'), peer)
        self.assertFalse(web.ACTIVE_RUNS)
        self.assertFalse(self.service._rerun)
        held = refused or damaged
        stopped = action == 'stop' or stop_at_ready
        expected = 'quiescing' if held else 'stopped' if stopped else 'completed'
        self.assertEqual(self.task(job)['state']['phase'], expected)
        closed = expected == 'completed'
        self.assertEqual(calls, [('final',)] if closed else [])
        state = self.store.snapshot(job)
        self.assertEqual(state['round_limit'], initial['round_limit'])
        self.assertEqual(state['used'] - initial['used'], 1 + int(closed))
        self.assertEqual(bool(state['final_text']), closed)
        if closed:
            self.assertTrue(state['final_text'].startswith('Planning'))
        self.assertEqual(self.sql('SELECT count(*) FROM collab_deadline_final WHERE job_id=?', job),
                         [(int(action == 'expiry'),)])
        self.assertEqual(self.sql('SELECT kind,state FROM collab_events WHERE job_id=? ORDER BY rowid', job),
                         ([('cancel_then_finalize', 'done')] if stop_at_ready else []) +
                         [('cancel_then_stop' if stopped else 'cancel_then_finalize',
                           'pending' if held else 'done')])
        if action == 'expiry':
            self.assertEqual(self.sql('SELECT decision FROM collab_deadline_questions WHERE job_id=?', job),
                             [('expired',)])

    def test_finalize_notification_before_unregister_releases_once(self):
        self._prelaunch('finalize', 'early')

    def test_finalize_notification_after_unregister_before_return_preserves_ready(self):
        self._prelaunch('finalize', 'middle')

    def test_late_finalize_notification_cannot_duplicate_delivery(self):
        self._prelaunch('finalize', 'late')

    def test_delayed_pending_notice_does_not_overwrite_the_accepted_close_reason(self):
        from workbench.collaboration.collaboration_service import DispatchHalted
        job = self.enter()
        self.store.operate(job, 'A', 'saved-operation', 'finalize', 'Keep this reason')
        self.service.events(job, resume=False)
        self.assertEqual(self.store.snapshot(job)['phase'], 'final_ready')
        with patch.object(self.service, 'events', side_effect=DispatchHalted('stale notice')):
            self.service.action_changed(job)
        self.assertEqual(self.store.snapshot(job)['reason'], 'Keep this reason')
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')
        self.service.invoke.assert_not_called()

    def test_expiry_before_unregister_uses_the_original_frozen_result(self):
        self._prelaunch('expiry', 'early')

    def test_expiry_between_unregister_and_return_preserves_ready(self):
        self._prelaunch('expiry', 'middle')

    def test_expiry_after_return_never_restarts_old_work(self):
        self._prelaunch('expiry', 'late')

    def test_early_stop_never_resumes_original_collaborator(self):
        self._prelaunch('stop', 'early')

    def test_late_stop_cannot_start_finalization(self):
        self._prelaunch('stop', 'late')

    def test_stop_between_unregister_and_return_never_delivers(self):
        self._prelaunch('stop', 'middle')

    def test_fresh_stop_after_final_ready_wins_over_deferred_delivery(self):
        self._prelaunch('finalize', 'middle', stop_at_ready=True)

    def test_unknown_release_cannot_resume_finalization(self):
        self._prelaunch('finalize', 'early', refused=True)

    def test_unconfirmed_release_after_unregister_cannot_start_delivery(self):
        self._prelaunch('finalize', 'middle', refused=True)

    def test_late_unconfirmed_release_keeps_original_event_pending(self):
        self._prelaunch('finalize', 'late', refused=True)

    def test_unverified_operation_cannot_be_used_as_a_finalize_wakeup(self):
        self._prelaunch('finalize', 'early', damaged=True)

    def test_replanned_clarification_accepts_new_owner_and_rejects_wrong_source(self):
        job = self.enter(clarify=True)
        self.replan(job, owner='grok')
        card = self.task(job)
        self.assertEqual(card['plan']['owner_id'], 'grok')
        self.assertIn('stop_control', card)
        current = card['stop_control']
        self.assertTrue(current['waiting'])
        # A forged owner cannot inherit another agent's historical clarification.
        self.sql("UPDATE collab_calls SET agent_id='grok' WHERE role='owner'")
        self.assertNotIn('stop_control', self.task(job))
        self.assertEqual(self.end(current, job=job)[0], 409)
        self.sql("UPDATE collab_calls SET agent_id='codex' WHERE role='owner'")
        self.assertEqual(self.end(current, job=job)[0], 200)
        self.assertEqual(self.task(job)['stop_outcome'], 'released')
        self.service.invoke.assert_not_called()

    def test_delegation_needs_the_accepted_replan_and_its_original_producer(self):
        job = self.enter(clarify=True)
        self.replan(job, owner='grok')
        control = self.task(job)['stop_control']
        for table, field, where, bad in (
            ('collab_attempt_evidence', 'classification', "source='collaboration_replan'", 'unknown'),
            ('collab_attempt_evidence', 'details_json', "source='collaboration_replan'", '{}'),
            ('collab_calls', 'payload', "role='entry'", '{}'),
            ('collab_calls', 'payload', "role='owner'", '{"status":"waiting_user"}'),
            ('collab_calls', 'state', "role='owner'", 'reserved'),
        ):
            with self.subTest(field=field, where=where):
                old, = self.sql(f'SELECT {field} FROM {table} WHERE {where}')
                self.sql(f'UPDATE {table} SET {field}=? WHERE {where}', bad)
                snapshot = self.state()
                self.assertNotIn('stop_control', self.task(job))
                self.assertEqual(self.end(control, job=job)[0], 409)
                self.assertEqual(snapshot, self.state())
                self.sql(f'UPDATE {table} SET {field}=? WHERE {where}', old[0])
        self.service.cancel.assert_not_called()
        self.assertEqual(self.end(control, job=job)[0], 200)

    def test_repeated_clarifications_do_not_require_the_new_owner_to_have_asked_them(self):
        job = self.enter(clarify=True)
        self.replan(job, owner=None)
        self.replan(job, owner='grok')
        self.assertEqual(self.end(self.task(job)['stop_control'], job=job)[0], 200)
        self.assertEqual(self.task(job)['stop_outcome'], 'released')
        self.assertEqual(self.sql("SELECT decision FROM collab_deadline_questions ORDER BY rowid"),
                         [('answered',), ('answered',), ('stopped',)])
        self.service.invoke.assert_not_called()

    def test_replanned_owner_may_also_be_the_original_agent(self):
        job = self.enter(clarify=True)
        self.replan(job, owner='codex')
        self.assertEqual(self.end(self.task(job)['stop_control'], job=job)[0], 200)
        self.assertEqual(self.task(job)['stop_outcome'], 'released')

    def test_dispatch_between_message_binding_and_registration_requires_fresh_confirmation(self):
        job = self.enter()
        self.store.reserve_attempt(job, 'work', 'codex', 'collaborator',
                                   'Read known material', task_id='independent')
        reserved = self.task(job)['stop_control']
        register = web.register_active_run
        changes = []

        def pause(mid, *args, **kwargs):
            # Dispatch already owns a pending row, but has not registered it yet.
            self.assertNotIn('stop_control', self.task(job))
            snapshot = self.state()
            changes.append(self.end(reserved, job=job)[0])
            self.assertEqual(self.state(), snapshot)
            register(mid, *args, **kwargs)
            newer = self.task(job)['stop_control']
            self.assertNotEqual(reserved['proof'], newer['proof'])
            changes.append(self.end(newer, job=job)[0])
            self.assertTrue(web.is_run_cancelled(mid))

        with (patch('workbench.collaboration.production_deadline.utc_ms', lambda: self.now),
              patch.object(web, 'register_active_run', pause),
              patch.object(web, 'run_codex', side_effect=AssertionError('provider must not start')) as provider):
            result = web.invoke_collaboration(job, 'codex', 'collaborator', 'work', call_id='work')
        provider.assert_not_called()
        self.assertEqual(changes, [409, 200])
        self.assertEqual(result.state, 'cancelled')
        self.assertFalse(web.ACTIVE_RUNS)
        bound, = self.sql("SELECT message_id FROM collab_attempts WHERE job_id=? AND call_id='work'", job)
        self.assertGreater(bound[0], 0)
        self.assertEqual(self.sql("SELECT count(*) FROM execution_runs WHERE source_message_id=?", bound[0]), [(0,)])

    def test_planning_agent_can_delegate_ownership(self):
        job = self.enter(delegated=True)
        task = self.task(job)
        self.assertEqual(task['plan']['owner_id'], 'grok')
        self.assertEqual(self.sql("SELECT agent_id FROM collab_calls WHERE role='entry'"), [('codex',)])
        self.assertEqual(self.end(task['stop_control'], job=job)[0], 200)
        self.assertEqual(self.task(job)['stop_outcome'], 'released')
        self.service.invoke.assert_not_called()

    def test_clarification_placeholder_is_not_a_user_task(self):
        job = self.enter(clarify=True)
        control = self.task(job)['stop_control']
        self.assertTrue(control['waiting'])
        self.assertEqual(control['pending'], [])
        self.assertEqual(self.end(control, job=job)[0], 200)
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')

    def test_append_can_revoke_independence_without_changing_the_question(self):
        job = self.enter()
        original = self.task(job)['stop_control']
        self.assertTrue(self.store.operate(job, 'A', 'more', 'append', 'extra context'))
        self.assertEqual(self.end(original, job=job)[0], 409)
        valid = self.task(job)['stop_control']
        self.assertTrue(valid['waiting'])
        stored, = self.sql('SELECT questions FROM collab_lifecycle')
        self.sql('UPDATE collab_lifecycle SET questions=?', '["different question"]')
        self.assertNotIn('stop_control', self.task(job))
        self.assertEqual(self.end(valid, job=job)[0], 409)
        self.sql('UPDATE collab_lifecycle SET questions=?', stored[0])
        self.sql("DELETE FROM collab_user_updates WHERE operation_id='more'")
        self.assertNotIn('stop_control', self.task(job))
        self.sql("INSERT INTO collab_user_updates VALUES (?, 'more', 'extra context')", job)
        self.assertEqual(self.end(self.task(job)['stop_control'], job=job)[0], 200)
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')

    def test_budget_hold_discloses_saved_answer_but_does_not_extend_deadline(self):
        job = self.enter()
        self.sql("UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id=?", job)
        self.now = 12000
        self.assertTrue(self.store.operate(job, 'A', 'reply', 'answer', 'yes', question_generation='entry'))
        self.assertEqual(self.store.process_deadline(job), 'budget_blocked')
        self.now = 179999
        control = self.task(job)['stop_control']
        self.assertTrue(control['answered'])
        self.assertFalse(control['waiting'])
        self.assertEqual(control['active'], 0)
        self.now = 180000
        self.assertNotIn('stop_control', self.task(job))
        self.assertEqual(self.end(control, job=job)[0], 409)
        self.assertEqual(self.store.process_deadline(job), 'expired')
        self.assertEqual(self.sql('SELECT timing,answer FROM collab_deadline_receipts'), [('on_time','yes')])
        self.assertEqual(self.sql('SELECT used,round_limit FROM collab_lifecycle'), [(2, 2)])
        self.service.cancel.assert_not_called()

    def test_timely_answer_with_independent_work_still_permits_stopping_after_cutoff(self):
        job = self.enter()
        self.store.reserve_attempt(job, 'worker', 'codex', 'collaborator',
                                   'Read known material', task_id='independent')
        initial = self.task(job)['stop_control']
        self.now = 12000
        self.assertTrue(self.store.operate(job, 'A', 'reply', 'answer', 'yes', question_generation='entry'))
        self.assertEqual(self.end(initial, job=job)[0], 409)
        confirmed = self.task(job)['stop_control']
        self.assertFalse(confirmed['waiting'])
        for self.now in (179999, 180000, 180001, 480000):
            self.assertIsNone(self.store.process_deadline(job))
            self.assertEqual(self.task(job)['stop_control'], confirmed)
        self.assertEqual(self.end(confirmed, job=job)[0], 200)
        self.assertEqual(self.task(job)['deadline']['decision'], 'stopped')
        self.assertEqual(self.sql("SELECT timing,answer FROM collab_deadline_receipts"), [('on_time','yes')])
        self.assertEqual(self.sql("SELECT state FROM collab_calls WHERE call_id='worker'"), [('cancelled',)])
        self.assertFalse(self.sql('SELECT * FROM collab_deadline_final'))
        self.service.invoke.assert_not_called()
        self.service.cancel.assert_called_once_with(job)
