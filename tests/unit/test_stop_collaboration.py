"""REQ-021 single-plan acceptance, failed cleanup and deadline boundaries."""
from concurrent.futures import ThreadPoolExecutor
import threading
from unittest.mock import Mock, patch

import web_chat as web
from tests.unit.test_stop_scope import StopFixture, OTHER
from workbench.collaboration.collaboration_actions import ActionStore


class PlanStopTests(StopFixture):
    def test_one_plan_only_outbox_once_prior_result_unchanged(self):
        self.plan(reserve=True)
        self.plan('nearby', waiting=True)
        self.plan('other', 'B', reserve=True, waiting=True)
        self.sql("""INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps,state,result)
                    VALUES ('one','done','codex','earlier','[]','completed','retained')""")
        import json
        plan = self.store.view('one', 'A')['plan']
        plan['tasks'].append(dict(task_id='done', agent_id='codex', instruction='earlier', depends_on=[]))
        self.sql("UPDATE collab_jobs SET plan=? WHERE job_id='one'", json.dumps(plan))
        adjacent = self.store.view('nearby', 'A')
        remote = self.store.view('other', 'B')
        control = self.task()['stop_control']
        self.assertEqual((control['kind'], control['members'], control['pending']),
                         ('stop', ['codex'], ['remaining']))
        received, data = self.end(control)
        self.assertEqual(received, 200, data)
        self.assertTrue(data['changed'])
        self.assertEqual(data['task']['stop_outcome'], 'released')
        self.assertFalse(self.end(control)[1]['changed'])
        self.assertEqual(self.end(control, op='late')[0], 409)
        self.assertEqual(self.store.view('nearby', 'A'), adjacent)
        self.assertEqual(self.store.view('other', 'B'), remote)
        self.assertEqual(self.sql("SELECT state,result FROM collab_tasks WHERE job_id='one' ORDER BY task_id"),
                         [('completed', 'retained'), ('cancelled', ''), ('cancelled', '')])
        self.assertEqual(self.sql("SELECT state FROM collab_calls WHERE job_id='one'"), [('cancelled',)])
        self.assertEqual(self.sql("SELECT job_id,kind,state FROM collab_events"), [('one', 'cancel_then_stop', 'done')])
        self.service.cancel.assert_called_once_with('one')
        self.service.kick.assert_not_called()
        self.service.invoke.assert_not_called()

    def test_wrong_action_room_mixed_body_and_message_shortcut_are_inert(self):
        self.plan(reserve=True)
        mid = self.bind_call()
        self.plan('other', 'B', waiting=True)
        control = self.task()['stop_control']
        self.assertEqual(control['message_ids'], [mid])
        self.assertNotIn('stop_control', self.messages('A')[mid])
        proof = control['proof']
        body = dict(job_id='one', conversation_id='A', operation_id='id', action='stop')
        before = self.state()
        for change in ({'all': True}, {'job_id': ['one', 'other']}, {'message_id': mid},
                       {'content': ''}, {'question_generation': 'new'}):
            self.assertEqual(self.http('/api/collaboration/action', {**body, **change}, proof=proof)[0], 400)
        self.assertEqual(self.http('/api/collaboration/action?all=true', body, proof=proof)[0], 400)
        self.assertEqual(self.http('/api/collaboration/action', body)[0], 409)
        self.assertEqual(self.end(control, room='B')[0], 409)
        self.assertEqual(self.end(control, job='other')[0], 409)
        self.assertEqual(self.end(dict(control, kind='cleanup'))[0], 409)
        self.assertEqual(self.end(control, headers={'Origin': None})[0], 403)
        self.assertEqual(self.stop(mid, proof[:64]), 409)
        self.assertEqual(self.state(), before)
        self.service.cancel.assert_not_called()
        self.assertFalse(web.is_run_cancelled(mid))
        # A stale local map must not make a second room part of this job.
        other = self.send('B')['codex']
        web.COLLAB_MESSAGES['one'] = {other}
        self.assertEqual(self.end(control)[0], 200)
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertFalse(web.is_run_cancelled(other))

    def test_mixed_source_or_disappearing_binding_prevents_any_effect(self):
        self.plan(reserve=True)
        mid = self.bind_call()
        control = self.task()['stop_control']
        self.sql("UPDATE collab_attempts SET conversation_id='B' WHERE message_id=?", mid)
        before = self.state()
        self.assertEqual(self.end(control)[0], 409)
        self.assertEqual(self.state(), before)
        self.assertTrue(self.task()['stop_unavailable'])
        self.sql("UPDATE collab_attempts SET conversation_id='A' WHERE message_id=?", mid)
        self.sql("UPDATE workbench_messages SET sender_id='grok' WHERE id=?", mid)
        self.assertEqual(self.end(control)[0], 409)
        self.sql("DELETE FROM collab_bindings WHERE job_id='one'")
        self.assertEqual(self.end(control)[0], 409)
        self.assertFalse(web.is_run_cancelled(mid))
        self.service.cancel.assert_not_called()
        self.assertEqual(self.sql('SELECT * FROM collab_operations'), [])

    def test_old_active_card_not_lost_under_twenty_terminal_cards(self):
        self.plan(waiting=True)
        for index in range(21):
            name = f'completed-{index}'
            self.plan(name)
            self.sql("UPDATE collab_lifecycle SET phase='completed' WHERE job_id=?", name)
        control = self.task()['stop_control']
        self.assertTrue(control['waiting'])
        self.assertEqual(self.end(control)[0], 200)
        self.assertEqual(self.sql("SELECT count(*) FROM collab_jobs WHERE stopped=1"), [(1,)])

    def test_post_commit_handoff_lost_no_automatic_replay(self):
        self.plan(reserve=True)
        control = self.task()['stop_control']
        with patch.object(self.service, '_start_background', side_effect=RuntimeError('test')):
            self.assertEqual(self.end(control)[0], 503)
        self.assertEqual(self.task()['stop_outcome'], 'unconfirmed')
        self.assertFalse(self.end(control)[1]['changed'])
        self.assertNotIn('stop_control', self.task())
        self.assertEqual(self.sql("SELECT job_id,state FROM collab_events"), [('one','pending')])
        self.service.invoke.assert_not_called()
        self.service.cancel.assert_not_called()

    def test_failure_preserves_reason_and_does_not_revive(self):
        for job, room, reserve in [('one','A',True),('remote','B',True),('settled','A',False)]:
            self.plan(job, room, reserve=reserve)
        self.sql("UPDATE collab_lifecycle SET phase='failed',reason='initial failure'")
        self.assertNotIn('stop_control', self.task('settled'))
        original = self.store.view('one','A')['state']
        remote = self.store.view('remote','B')
        control = self.task()['stop_control']
        self.assertEqual((control['kind'],control['pending']), ('cleanup', []))
        self.assertEqual(self.end(dict(control,kind='stop'))[0], 409)
        self.assertEqual(self.end(control)[0], 200)
        self.assertEqual(self.task()['stop_outcome'], 'released')
        reopened = ActionStore(self.path, deadline_enabled=True)
        self.assertEqual(reopened.view('one','A')['state'], original)
        self.assertEqual(reopened.view('remote','B'), remote)
        # Startup housekeeping may retire a leftover reservation, never the verdict.
        reopened.interrupt_running()
        self.assertEqual(reopened.view('one','A')['state'], original)
        self.assertEqual(reopened.view('remote','B')['state'], remote['state'])
        self.assertEqual(self.sql('SELECT job_id FROM collab_jobs WHERE stopped=1'), [])
        self.assertEqual(self.sql("SELECT kind,state FROM collab_events"), [('cancel_then_cleanup','done')])
        self.assertNotIn('stop_control', self.task())
        self.service.invoke.assert_not_called()
        self.service.kick.assert_not_called()

    def test_actual_service_reopen_preserves_stops_failure_and_foreign_deadline(self):
        self.plan(waiting=True)
        self.plan('failed', reserve=True)
        self.plan('next', 'C', waiting=True)
        self.sql("UPDATE collab_lifecycle SET phase='failed',reason='primary' WHERE job_id='failed'")
        self.assertEqual(self.end(self.task()['stop_control'])[0], 200)
        self.assertEqual(self.end(self.task('failed')['stop_control'],job='failed')[0], 200)
        mid = self.send('A')['codex']
        self.assertEqual(self.stop(mid, self.proof(mid)), 200)
        web.unregister_active_run(mid)
        self.now = 12000
        old = self.task('next','C', seq=2)['stop_control']
        deadline = self.store.view('next','C')['deadline']
        history = self.sql("SELECT job_id,phase,reason,used FROM collab_lifecycle ORDER BY 1")
        self.serving.close()
        web.COLLAB_SERVICE = None
        self.start_service()
        self.now = 12000
        self.assertEqual(history, self.sql("SELECT job_id,phase,reason,used FROM collab_lifecycle ORDER BY 1"))
        self.assertEqual(self.sql("SELECT status FROM workbench_messages WHERE id=?",mid), [('cancelled',)])
        for job, phase in [('one','stopped'), ('failed','failed')]:
            task = self.task(job)
            self.assertEqual((task['state']['phase'],task['stop_outcome']), (phase,'released'))
            self.assertNotIn('stop_control', task)
        self.assertNotEqual(self.task('next','C',seq=2)['stop_control']['proof'],old['proof'])
        self.assertEqual(self.end(old,job='next',room='C',seq=2)[0], 409)
        self.assertEqual(self.store.view('next','C')['deadline'], deadline)
        self.assertEqual(self.sql("SELECT count(*) FROM collab_operations"), [(2,)])
        self.assertEqual(self.sql("SELECT count(*) FROM execution_runs"), [(0,)])
        self.service.invoke.assert_not_called()
        self.service.cancel.assert_not_called()

    def test_handoff_type_error_after_commit_is_indeterminate(self):
        self.plan(reserve=True)
        control = self.task()['stop_control']
        with patch.object(self.service, 'cancellation_changed', side_effect=ValueError('late failure')):
            self.assertEqual(self.end(control)[0], 503)
        self.assertEqual(self.task()['stop_outcome'], 'unconfirmed')
        self.service.kick.assert_not_called()

    def test_running_task_without_a_bound_call_has_no_authority(self):
        self.plan(reserve=True)
        old = self.task()['stop_control']
        self.sql("DELETE FROM collab_attempts WHERE job_id='one'")
        self.sql("DELETE FROM collab_calls WHERE job_id='one'")
        self.assertTrue(self.task()['stop_unavailable'])
        self.assertEqual(self.end(old)[0], 409)
        self.assertEqual(self.sql("SELECT stopped FROM collab_jobs"), [(0,)])
        self.service.cancel.assert_not_called()

    def test_terminal_or_failed_with_inconclusive_evidence(self):
        for phase in ('completed', 'failed', 'interrupted', 'stopped'):
            self.plan(phase)
            self.sql("UPDATE collab_lifecycle SET phase=? WHERE job_id=?", phase, phase)
            self.assertNotIn('stop_control', self.task(phase))
        self.sql("""INSERT INTO collab_calls(job_id,call_id,agent_id,role,state)
                 VALUES ('failed','legacy','codex','owner','reserved')""")
        self.assertTrue(self.task('failed')['stop_unavailable'])
        self.assertEqual(self.sql("SELECT count(*) FROM collab_events"), [(0,)])


class RegistrationTests(StopFixture):
    def admit(self, job, room):
        self.plan(job, room, reserve=True)
        mid = self.bind_call(job, room)
        # Scheduler fixture without an HTTP entry. Keep real execution tracking,
        # original call binding, arbiter, domain, cancellation and release.
        execution = web.web_runs.begin_execution(
            mid, source_kind='collaboration', job_id=job, call_id='call',
            DB_PATH=self.path, SERVICE_INSTANCE_ID=web.SERVICE_INSTANCE_ID,
            active_run=web.active_run, resolve_working_directory=lambda _: self.directory)
        self.addCleanup(web.unregister_active_run, mid)
        self.addCleanup(execution.finish, 'failed')
        return mid, execution

    def test_failed_active_cleanup_with_same_member_running_in_another_room(self):
        mid, first = self.admit('one', 'A')
        other, second = self.admit('other', 'B')
        self.sql("UPDATE collab_lifecycle SET phase='failed',reason='original' WHERE job_id='one'")
        self.sql("UPDATE collab_calls SET state='failed' WHERE job_id='one'")
        # An inconsistent transient index must not expand durable membership.
        web.COLLAB_MESSAGES['one'] = {other}
        control = self.task()['stop_control']
        self.assertEqual(control['kind'], 'cleanup')
        self.assertEqual(control['message_ids'], [mid])

        def finish_first():
            self.assertTrue(first.cancelled.wait(6))
            return first.finish('cancelled')

        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(finish_first)
            code, reply = self.end(control)
            self.assertEqual(code, 200, reply)
            self.assertTrue(future.result(8))
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertFalse(web.is_run_cancelled(other) or second.cancelled.is_set())
        self.assertEqual(self.sql("SELECT conversation_id,state,cancel_requested FROM execution_runs ORDER BY 1"),
                         [('A', 'cancelled', 1), ('B', 'pending', 0)])
        self.assertEqual(self.sql("SELECT phase,reason FROM collab_lifecycle WHERE job_id='one'"),
                         [('failed', 'original')])
        self.assertEqual(self.task()['stop_outcome'], 'released')
        self.sql("DELETE FROM execution_runs WHERE source_job_id='one'")
        self.assertEqual(self.task()['stop_outcome'], 'unconfirmed')
        self.service.invoke.assert_not_called()

    def test_unknown_owner_or_foreign_producer_rejects_even_a_fresh_card(self):
        mid, original = self.admit('one', 'A')
        other, sibling = self.admit('other', 'B')
        proof = self.task()['stop_control']
        self.sql('UPDATE execution_domains SET owner_run_id=? WHERE conversation_id=?', sibling.token.run_id, 'A')
        self.assertTrue(self.task()['stop_unavailable'])
        self.assertEqual(self.end(proof)[0], 409)
        self.sql('UPDATE execution_domains SET owner_run_id=? WHERE conversation_id=?', original.token.run_id, 'A')
        self.sql("UPDATE execution_runs SET source_message_id=? WHERE conversation_id='B'", mid)
        self.assertTrue(self.task()['stop_unavailable'])
        self.assertEqual(self.end(proof)[0], 409)
        self.sql("UPDATE execution_runs SET source_message_id=? WHERE conversation_id='B'", other)
        self.assertEqual(self.sql('SELECT DISTINCT cancel_requested FROM execution_runs'), [(0,)])
        self.assertEqual(self.sql('SELECT * FROM collab_operations'), [])
        self.service.cancel.assert_not_called()

    def test_workspace_change_after_commit_does_not_signal_new_service(self):
        self.plan(reserve=True)
        mid = self.bind_call()
        control = self.task()['stop_control']
        queued = []
        with patch.object(self.service, '_start_background', queued.append):
            self.assertEqual(self.end(control)[0], 200)
        self.assertEqual(len(queued), 1)
        with patch.object(web, 'SERVICE_DATABASE_IDENTITY', (0, 42)), self.assertLogs(level='WARNING'):
            queued[0]()
        self.assertFalse(web.is_run_cancelled(mid))
        self.assertEqual(self.task()['stop_outcome'], 'unconfirmed')
        self.service.invoke.assert_not_called()
        self.service.kick.assert_not_called()

    def test_preclaim_slot_closed_on_stop_and_rollback_is_all_or_nothing(self):
        self.plan(reserve=True)
        mid = self.bind_call()
        control = self.task()['stop_control']
        self.sql("""CREATE TRIGGER reject_event BEFORE INSERT ON collab_events
                    BEGIN SELECT RAISE(ABORT, 'fault'); END""")
        before = self.state()
        self.assertEqual(self.end(control)[0], 503)
        self.assertEqual(self.state(), before)
        self.service.cancel.assert_not_called()
        self.assertFalse(web.is_run_cancelled(mid))
        self.sql('DROP TRIGGER reject_event')
        self.assertEqual(self.end(control)[0], 200)
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertEqual(self.sql('SELECT status FROM workbench_messages WHERE id=?', mid), [('cancelled',)])
        self.assertFalse(self.sql('SELECT * FROM execution_runs'))

    def test_major_change_invalidates_confirmation_but_clock_diagnostic_does_not(self):
        self.plan(waiting=True)
        control = self.task()['stop_control']
        self.sql("UPDATE collab_deadline_questions SET issued_upper_ms=3")
        self.assertEqual(control, self.task()['stop_control'])
        self.sql("""INSERT INTO collab_deadline_questions(job_id,generation,conversation_id,
                 question_json,issued_ms,deadline_ms) VALUES ('one','wrong','B','[]',12,180012)""")
        self.assertTrue(self.task()['stop_unavailable'])
        self.assertEqual(self.end(control)[0], 409)
        self.assertEqual(self.sql('SELECT decision FROM collab_deadline_questions'), [('pending',),('pending',)])
        self.service.cancel.assert_not_called()


class DecisionTests(StopFixture):
    def test_a_stop_leaves_b_to_deliver_and_c_to_answer_at_its_deadline(self):
        from tests.unit.test_collaboration_foundation import payload
        a = self.send('A')['codex']
        self.plan('B-plan', 'B', reserve=True)
        self.plan('question', 'C', waiting=True)
        for state in ('blocked', 'working', 'failed'):
            self.plan(state, 'C')
            self.sql('UPDATE collab_lifecycle SET phase=? WHERE job_id=?', state, state)
        self.now = 12000
        before = {job:self.store.view(job, room) for job, room in [('B-plan', 'B'), ('question', 'C'),
                  ('blocked', 'C'), ('working', 'C'), ('failed', 'C')]}
        self.assertEqual(before['question']['deadline']['deadline_ms'] - self.now, 168000)
        self.assertEqual(self.stop(a, self.proof(a)), 200)
        self.assertEqual(before, {job:self.store.view(job, 'B' if job=='B-plan' else 'C') for job in before})
        result = payload()
        result.pop('plan')
        self.assertTrue(self.store.accept_result('B-plan', 'call', 'B done', result))
        self.store.prepare_final('B-plan', 'ready')
        self.store.reserve_attempt('B-plan', 'end', 'codex', 'final', 'deliver')
        self.assertTrue(self.store.accept_result('B-plan', 'end', 'delivered', result))
        self.assertEqual(self.store.view('B-plan','B')['state']['final_text'], 'delivered')
        self.now = 179999
        self.assertTrue(self.store.operate('question','C','reply','answer','continue',question_generation='question'))
        self.assertEqual(self.store.view('question','C')['deadline']['decision'], 'answered')

    def test_impact_changed_by_answer_reservation_or_finalize(self):
        for job in ('answer', 'reservation', 'finalize', 'late'):
            self.plan(job, waiting=job in ('answer','late'))
            control = self.task(job)['stop_control']
            if job == 'answer':
                self.store.operate(job,'A','answer','answer','ok', question_generation='question')
            elif job == 'reservation':
                self.store.reserve_attempt(job, 'call', 'codex', 'collaborator', 'work', task_id='first')
            elif job == 'finalize':
                self.store.operate(job,'A','finish','finalize')
            else:
                self.assertEqual(self.end(control,job=job)[0], 200)
                with self.assertRaises(ValueError):
                    self.store.operate(job,'A','late','answer','too late', question_generation='question')
                with self.assertRaises(ValueError):
                    self.store.operate(job,'A','finish','finalize')
                continue
            before = self.state()
            self.assertEqual(self.end(control,job=job)[0], 409)
            self.assertEqual(self.state(), before)

    def test_waiting_plus_active_and_cutoff_precedence(self):
        for index, now in enumerate((179999,180000,180001)):
            name = 'q' + str(index)
            self.now = 0
            self.plan(name, reserve=True, waiting=True)
            control = self.task(name)['stop_control']
            self.assertTrue(control['waiting'])
            self.assertEqual(control['members'], ['codex'])
            self.now = now
            if now < 180000:
                self.assertEqual(self.end(control,job=name)[0], 200)
                self.assertEqual(self.task(name)['deadline']['decision'], 'stopped')
            else:
                self.assertEqual(self.end(control,job=name)[0], 409)
                self.assertEqual(self.store.process_deadline(name), 'expired')
                self.assertEqual(self.task(name)['deadline']['decision'], 'expired')
        self.service.cancel.assert_called_once_with('q0')

    def test_stalled_event_in_a_does_not_lock_b(self):
        self.plan()
        self.plan('independent','B')
        self.store.operate('one','A','operation','stop')
        entered, release = threading.Event(), threading.Event()
        def wait_for_exit(job):
            entered.set()
            return release.wait(8)
        self.service.cancel = wait_for_exit
        with ThreadPoolExecutor(2) as pool:
            blocked = pool.submit(self.service.events, 'one')
            try:
                self.assertTrue(entered.wait(4))
                self.assertTrue(pool.submit(self.service.control, 'independent').result(3))
                self.assertFalse(blocked.done())
                self.assertIs(web.recovery_coordinator().event_lock('one'), self.service.event_lock_for('one'))
            finally:
                release.set()
            self.assertIsNone(blocked.result(5))
