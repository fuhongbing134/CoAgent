"""R5 controlled transports; these fixtures are not real Agent/OS evidence."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from workbench.collaboration.attempt_identity import bind_message
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.collaboration_protocol import validate_payload
from workbench.collaboration import recovery_closure
from workbench.execution.execution_tracking import ExecutionTracker
from workbench.execution.recovery import RecoveryConflict
from workbench.storage.web_store import finalize_message, stage_collaboration_reply
from tests.unit.test_collaboration_foundation import payload


def reply(**changes):
    item = payload()
    item.pop('plan')
    item.update(changes)
    return item


def wire(item, text='Controlled partial result'):
    return text + '\n```agent-collaboration\n' + json.dumps(item) + '\n```'


class RecoveryClosureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'r5.db'

    def entry(self, *, final='codex', waiting=False, independent=False):
        item = payload()
        item.update(status='waiting_user' if waiting else 'continue_work',
                    questions=['允许执行受影响任务吗？'] if waiting else [])
        item['plan'] = dict(owner_id='codex', final_responder_id=final, tasks=[
            dict(task_id='original', agent_id='codex', instruction='Original', depends_on=[]),
            dict(task_id='substitute', agent_id='codex', instruction='Substitute', depends_on=[]),
            dict(task_id='dependent', agent_id='codex', instruction='Dependent', depends_on=['original']),
        ])
        if independent:
            item['independent_task_ids'] = ['substitute']
        return item

    def prepared(self, *, final='codex', entry=None, invoke=None, **options):
        service = CollaborationService(self.path, invoke or (lambda *a, **k: ('completed', wire(reply()))),
                                       lambda job: True, **options)
        entry = entry or self.entry(final=final)
        service.register_entry('job', 'conversation', 'codex', 'Request', entry, wire(entry))
        return service

    def failed_fixture(self, service):
        # Injected settled task facts, not an OS exit claim.
        with service.store.transaction() as db:
            db.execute("UPDATE collab_tasks SET state='failed',result='Original failed; external effects unknown' WHERE task_id='original'")
            db.execute("UPDATE collab_tasks SET state='completed',result='Substitute retained' WHERE task_id='substitute'")

    def owner(self, service, item=None, *, call='owner', updates=0):
        service.store.reserve_attempt('job', call, 'codex', 'owner', 'Review')
        item = item or reply(close_tasks=dict(task_ids=['dependent'], reason='No further recovery'))
        return service.store.accept_result('job', call, wire(item), item, expected_updates=updates)

    def close_fixture(self, **options):
        service = self.prepared(**options)
        self.failed_fixture(service)
        self.assertTrue(self.owner(service))
        return service

    def states(self, service):
        return {t['task_id']: t['state'] for t in service.material('job')[1]}

    def test_multilevel_dependency_closes_without_rewriting_original_plan(self):
        entry = self.entry(final='grok')
        entry['plan']['tasks'].append(dict(task_id='deep', agent_id='codex', instruction='Deep', depends_on=['dependent']))
        service = self.prepared(entry=entry)
        self.failed_fixture(service)
        self.assertTrue(self.owner(service, reply(close_tasks=dict(task_ids=['dependent', 'deep'], reason='Permanent failure'))))
        service.drive('job')
        view, tasks, calls = service.material('job')
        self.assertEqual(view['plan'], entry['plan'])
        self.assertEqual((view['state']['used'], view['state']['phase']), (3, 'completed'))
        self.assertEqual(self.states(service)['deep'], 'cancelled')
        self.assertEqual([c['agent_id'] for c in calls if c['role'] == 'final'], ['grok'])

    def test_protocol_rejects_ambiguous_roles_statuses_and_bad_shapes(self):
        close = dict(task_ids=['dependent'], reason='Closed')
        for role in ('entry', 'collaborator', 'final'):
            with self.subTest(role=role), self.assertRaises(ValueError):
                validate_payload(reply(close_tasks=close), role=role)
        for status in ('blocked', 'waiting_user', 'request_collaboration'):
            item = reply(status=status, close_tasks=close)
            if status == 'waiting_user':
                item['questions'] = ['Question']
            if status == 'blocked':
                item['blocked_reason'] = 'Still blocked'
            with self.subTest(status=status), self.assertRaises(ValueError):
                validate_payload(item)
        for invalid in (False, True, None, {}, dict(task_ids=[], reason='No'),
                        dict(task_ids=['dependent'] * 2, reason='No'),
                        dict(task_ids=['__clarify_entry__'], reason='No'),
                        dict(task_ids=[[]], reason='No'), dict(task_ids=['dependent'], reason='')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate_payload(reply(close_tasks=invalid))

    def test_ordinary_blocked_does_not_close_or_consume_more_budget(self):
        service = self.prepared(invoke=lambda *a, **k: ('completed', wire(reply(status='blocked', blocked_reason='Recovery remains open'))))
        self.failed_fixture(service)
        for _ in range(3):
            service.drive('job')
        self.assertEqual(service.store.snapshot('job')['phase'], 'blocked')
        self.assertEqual(service.store.snapshot('job')['used'], 2)
        self.assertEqual(self.states(service)['dependent'], 'pending')

    def test_unrelated_completed_running_and_new_targets_are_rejected_atomically(self):
        for target in ('substitute', 'original', 'missing', 'dependent'):
            with self.subTest(target=target):
                self.path = Path(self.temp.name) / (target + '.db')
                service = self.prepared()
                self.failed_fixture(service)
                item = reply(close_tasks=dict(task_ids=[target], reason='Closed'))
                if target == 'dependent':
                    item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
                        dict(task_id='new', agent_id='codex', instruction='New', depends_on=[])])
                receipt = self.owner(service, item)
                self.assertEqual(receipt.disposition, 'rejected')
                self.assertEqual(self.states(service)['dependent'], 'pending')
                with service.store.transaction() as db:
                    self.assertEqual(recovery_closure.decisions(db, 'job'), [])

    def test_current_answer_closes_only_affected_tasks_and_keeps_independent_work(self):
        for a4 in (False, True):
            with self.subTest(a4=a4):
                self.path = Path(self.temp.name) / ('answer-' + str(a4) + '.db')
                roles = []
                def invoke(job, agent, role, prompt, **kwargs):
                    roles.append(role)
                    if len(roles) == 1:
                        self.assertEqual(role, 'owner')
                        self.assertIn('拒绝', prompt)
                        return 'completed', wire(reply(status='continue_work', close_tasks=dict(
                            task_ids=['original', 'dependent'], reason='用户拒绝；关闭受影响工作，独立成果继续')))
                    return 'completed', wire(reply())
                service = self.prepared(entry=self.entry(waiting=True, independent=True), invoke=invoke,
                                        deadline_enabled=a4, deadline_clock=lambda: 1000)
                if a4:
                    generation = service.store.view('job', 'conversation')['deadline']['generation']
                    service.store.operate('job', 'conversation', 'answer', 'answer', '拒绝原工作', question_generation=generation)
                else:
                    service.store.operate('job', 'conversation', 'answer', 'answer', '拒绝原工作')
                service.drive('job')
                self.assertEqual(roles, ['owner', 'collaborator', 'owner', 'final'])
                self.assertEqual(self.states(service), dict(original='cancelled', dependent='cancelled', substitute='completed'))
                self.assertEqual(service.store.snapshot('job')['phase'], 'completed')

    def test_whitelist_task_cannot_be_closed_on_refusal(self):
        service = self.prepared(entry=self.entry(waiting=True, independent=True))
        service.store.operate('job', 'conversation', 'answer', 'answer', '拒绝')
        result = self.owner(service, reply(close_tasks=dict(task_ids=['original', 'substitute', 'dependent'], reason='Refusal')), updates=1)
        self.assertEqual(result.disposition, 'rejected')
        self.assertEqual(set(self.states(service).values()), {'pending'})

    def test_clarification_can_create_a_second_question_and_change_owner(self):
        roles = []
        def invoke(job, agent, role, prompt, **kwargs):
            roles.append((role, agent))
            if len(roles) == 1:
                item = self.entry(waiting=True)
                item['plan']['owner_id'] = 'grok'
                item['plan']['final_responder_id'] = 'grok'
                for task in item['plan']['tasks']:
                    task['agent_id'] = 'grok'
                return 'completed', wire(item)
            if len(roles) == 2:
                return 'completed', wire(reply(close_tasks=dict(
                    task_ids=['original', 'substitute', 'dependent'], reason='Refusal after clarification')))
            return 'completed', wire(reply())
        service = CollaborationService(self.path, invoke, lambda job: True)
        first = reply(status='waiting_user', questions=['Clarify first?'])
        service.register_entry('job', 'conversation', 'codex', 'Request', first, wire(first))
        service.store.operate('job', 'conversation', 'first-answer', 'answer', 'Clarified')
        service.drive('job')
        self.assertEqual(service.store.snapshot('job')['phase'], 'waiting_user')
        service.store.operate('job', 'conversation', 'second-answer', 'answer', '拒绝')
        service.drive('job')
        self.assertEqual(roles, [('owner', 'codex'), ('owner', 'grok'), ('final', 'grok')])
        self.assertEqual(service.store.snapshot('job')['phase'], 'completed')
        self.assertEqual(set(self.states(service).values()), {'cancelled'})

    def test_missing_or_conflicting_answer_source_grants_no_cancellation(self):
        for corrupt in ('missing', 'conflict'):
            with self.subTest(corrupt=corrupt):
                self.path = Path(self.temp.name) / (corrupt + '-source.db')
                service = self.prepared(entry=self.entry(waiting=True))
                service.store.operate('job', 'conversation', 'answer', 'answer', 'Refusal')
                with service.store.transaction() as db:
                    if corrupt == 'missing':
                        db.execute("DELETE FROM collab_operations WHERE operation_id='__r5_answer__:answer'")
                    else:
                        db.execute("UPDATE collab_operations SET body='{}' WHERE operation_id='__r5_answer__:answer'")
                result = self.owner(service, reply(close_tasks=dict(
                    task_ids=['original', 'substitute', 'dependent'], reason='No source')), updates=1)
                self.assertEqual(result.disposition, 'rejected')
                self.assertEqual(set(self.states(service).values()), {'pending'})

    def test_cancel_event_fault_rolls_back_owner_and_all_targets_together(self):
        service = self.prepared()
        self.failed_fixture(service)
        with service.store.transaction() as db:
            db.execute("CREATE TRIGGER r5_fault BEFORE INSERT ON collab_events BEGIN SELECT RAISE(ABORT,'controlled fault'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            self.owner(service)
        with service.store.transaction() as db:
            self.assertEqual(db.execute("SELECT state FROM collab_calls WHERE call_id='owner'").fetchone()[0], 'reserved')
            self.assertEqual(recovery_closure.decisions(db, 'job'), [])
        self.assertEqual(self.states(service)['dependent'], 'pending')

    def final_message_fixture(self):
        store = self.close_fixture(finalize_message=finalize_message).store
        store.reserve_attempt('job', 'final', 'codex', 'final', 'Final')
        text = wire(reply(), 'Agent original body')
        with store.job_transaction('job') as db:
            number = db.execute("""INSERT INTO workbench_messages(conversation_id,sender_id,
                recipient_id,content,created_at,status) VALUES ('conversation','codex','user','','','pending')""").lastrowid
            bind_message(db, 'job', 'final', number)
        tracker = ExecutionTracker(self.path)
        token = tracker.begin_run(agent_id='codex', conversation_id='conversation', instance_id='fixture',
            source_kind='collaboration', source_job_id='job', source_call_id='final',
            source_message_id=number, config_snapshot={})
        tracker.mark_running(token)
        stage_collaboration_reply(number, 'job', 'final', text, token=token,
                                  connect_workbench=lambda: sqlite3.connect(self.path))
        tracker.finish_run(token, outcome='completed', exit_evidence='confirmed')
        return store, number, text

    def test_final_workbench_message_gets_labeled_system_partial_summary(self):
        store, number, text = self.final_message_fixture()
        self.assertTrue(store.accept_result('job', 'final', text, reply(), message_id=number))
        with store.transaction() as db:
            message = db.execute('SELECT content,status FROM workbench_messages WHERE id=?', (number,)).fetchone()
            self.assertEqual(message['status'], 'completed')
            self.assertTrue(message['content'].startswith('【系统部分成果核对】'))
            self.assertEqual(message['content'].count('【系统部分成果核对】'), 1)
            self.assertTrue(message['content'].endswith('\n\n' + text))
            self.assertEqual(db.execute("SELECT text FROM collab_calls WHERE call_id='final'").fetchone()[0], text)

    def test_final_workbench_message_rejects_mismatched_original_run(self):
        store, number, text = self.final_message_fixture()
        with store.transaction() as db:
            # Keep the ordinary call/message join valid; only the protected source differs.
            db.execute("""UPDATE execution_runs SET config_snapshot=json_replace(config_snapshot,
                '$.collaboration_startup.call_id','owner') WHERE source_message_id=?""", (number,))
        before = store.snapshot('job')
        with self.assertRaisesRegex(RecoveryConflict, 'original reception run required'):
            store.accept_result('job', 'final', text, reply(), message_id=number)
        self.assertEqual(store.snapshot('job'), before)
        with store.transaction() as db:
            message = db.execute('SELECT content,status FROM workbench_messages WHERE id=?', (number,)).fetchone()
            self.assertEqual(tuple(message), (text, 'pending'))
            call = db.execute("SELECT state,text,payload FROM collab_calls WHERE call_id='final'").fetchone()
            self.assertEqual(tuple(call), ('reserved', '', None))

    def test_legacy_question_closes_original_plan_after_owner_review(self):
        service = self.prepared(entry=self.entry(waiting=True))
        service.store.operate('job', 'conversation', 'answer', 'answer', '拒绝')
        self.assertTrue(self.owner(service, reply(close_tasks=dict(
            task_ids=['original', 'substitute', 'dependent'], reason='Owner reviewed refusal')), updates=1))
        service.drive('job')
        self.assertEqual(service.store.snapshot('job')['phase'], 'completed')

    def test_owner_question_uses_its_frozen_plan_not_tasks_appended_later(self):
        service = self.prepared()
        self.assertTrue(self.owner(service, reply(status='waiting_user', questions=['Which?'], independent_task_ids=['substitute'])))
        service.store.operate('job', 'conversation', 'answer', 'answer', '拒绝')
        amended = self.entry()['plan']
        amended['tasks'].append(dict(task_id='new', agent_id='codex', instruction='Later', depends_on=[]))
        service.append_plan('job', amended)
        result = self.owner(service, reply(close_tasks=dict(task_ids=['new'], reason='Not part of original question')), call='later', updates=1)
        self.assertEqual(result.disposition, 'rejected')
        self.assertEqual(self.states(service)['new'], 'pending')

    def test_superseded_owner_does_not_cancel(self):
        service = self.prepared()
        self.failed_fixture(service)
        service.store.reserve_attempt('job', 'owner', 'codex', 'owner', 'Review')
        service.store.operate('job', 'conversation', 'append', 'append', 'New context')
        item = reply(close_tasks=dict(task_ids=['dependent'], reason='Old decision'))
        result = service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0)
        self.assertEqual(result.disposition, 'superseded')
        self.assertEqual(self.states(service)['dependent'], 'pending')

    def test_stop_wins_before_or_after_owner_close_and_late_reply_is_inert(self):
        for before in (False, True):
            with self.subTest(before=before):
                self.path = Path(self.temp.name) / ('stop-' + str(before) + '.db')
                service = self.prepared(invoke=lambda *a, **k: self.fail('No new invocation after stop'))
                self.failed_fixture(service)
                service.store.reserve_attempt('job', 'owner', 'codex', 'owner', 'Review')
                item = reply(close_tasks=dict(task_ids=['dependent'], reason='Closed'))
                if before:
                    service.store.operate('job', 'conversation', 'stop', 'stop')
                receipt = service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0)
                if not before:
                    self.assertTrue(receipt)
                    service.store.operate('job', 'conversation', 'stop', 'stop')
                service.drive('job')
                self.assertEqual(service.store.snapshot('job')['phase'], 'stopped')
                self.assertEqual(service.store.snapshot('job')['used'], 2)
                self.assertEqual(service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0).disposition, 'cancelled')

    def add_unknown_run(self, service, call='owner'):
        with service.store.transaction() as db:
            db.execute('''INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,
                source_job_id,source_call_id,instance_id,config_snapshot,state)
                VALUES ('fixture-run','codex','conversation','collaboration','job',?,'fixture','{}','failed')''', (call,))
            db.execute("INSERT INTO execution_domains(agent_id,conversation_id) VALUES ('codex','conversation')")

    def test_failed_call_is_not_exit_evidence_and_unknown_exit_blocks_closure(self):
        service = self.prepared()
        self.failed_fixture(service)
        service.store.reserve_attempt('job', 'owner', 'codex', 'owner', 'Review')
        self.add_unknown_run(service)
        item = reply(close_tasks=dict(task_ids=['dependent'], reason='Closed'))
        receipt = service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0)
        self.assertEqual(receipt.disposition, 'rejected')
        self.assertIn('exit', receipt.reason)
        self.assertEqual(self.states(service)['dependent'], 'pending')

    def test_queued_running_tasks_block_close(self):
        for state in ('queued', 'running'):
            with self.subTest(state=state):
                self.path = Path(self.temp.name) / (state + '.db')
                service = self.prepared()
                self.failed_fixture(service)
                service.store.reserve_attempt('job', 'owner', 'codex', 'owner', 'Review')
                with service.store.transaction() as db:
                    db.execute("UPDATE collab_tasks SET state=? WHERE task_id='substitute'", (state,))
                item = reply(close_tasks=dict(task_ids=['dependent'], reason='Closed'))
                self.assertEqual(service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0).disposition, 'rejected')
                self.assertEqual(self.states(service)['dependent'], 'pending')

    def test_duplicate_and_conflicting_owner_replies_do_not_change_terminal(self):
        service = self.close_fixture()
        item = reply(close_tasks=dict(task_ids=['dependent'], reason='No further recovery'))
        self.assertEqual(service.store.accept_result('job', 'owner', wire(item), item, expected_updates=0).disposition, 'duplicate')
        service.drive('job')
        state = service.store.snapshot('job')
        self.assertEqual(service.store.accept_result('job', 'owner', 'Conflicting', reply()).disposition, 'rejected')
        self.assertEqual(service.store.snapshot('job'), state)
        with service.store.transaction() as db:
            self.assertEqual(len(recovery_closure.decisions(db, 'job')), 1)
        with self.assertRaisesRegex(ValueError, 'Reserved'):
            service.store.operate('job', 'conversation', '__r5_close__:fake', 'stop')

    def test_only_final_budget_and_zero_budget_do_not_overspend(self):
        for remaining in (0, 1):
            with self.subTest(remaining=remaining):
                self.path = Path(self.temp.name) / ('budget-' + str(remaining) + '.db')
                calls = []
                def invoke(*args, **kwargs):
                    calls.append(args[2])
                    return 'completed', wire(reply())
                service = self.close_fixture(invoke=invoke)
                with service.store.transaction() as db:
                    db.execute('UPDATE collab_lifecycle SET round_limit=used+?', (remaining,))
                service.drive('job')
                service.drive('job')
                state = service.store.snapshot('job')
                self.assertEqual(calls, ['final'] if remaining else [])
                self.assertEqual((state['phase'], state['used']), ('completed', 2 + remaining))
                self.assertIn('系统部分成果核对', state['final_text'])
                if not remaining:
                    self.assertIn('未调用最终Agent', state['reason'])
                    self.assertIn('Substitute retained', state['final_text'])
                    self.assertIn('external effects unknown', state['final_text'])

    def test_final_failure_retains_failed_call_and_system_discloses_no_retry(self):
        for transport in ('invalid', 'failed', 'exception'):
            with self.subTest(transport=transport):
                self.path = Path(self.temp.name) / (transport + '.db')
                called = []
                def invoke(*args, **kwargs):
                    called.append(args[2])
                    if transport == 'exception':
                        raise TimeoutError('Controlled failure')
                    return ('failed' if transport == 'failed' else 'completed'), 'No valid protocol'
                service = self.close_fixture(invoke=invoke)
                service.drive('job')
                service.drive('job')
                view, tasks, calls = service.material('job')
                self.assertEqual(called, ['final'])
                self.assertEqual(view['state']['phase'], 'completed')
                self.assertIn('未获得有效最终答复', view['state']['reason'])
                self.assertEqual([c['state'] for c in calls if c['role'] == 'final'], ['failed'])

    def test_unknown_final_exit_cannot_use_system_fallback(self):
        def invoke(job, agent, role, prompt, **kwargs):
            self.add_unknown_run(service, kwargs['call_id'])
            return 'failed', 'Unknown final exit fixture'
        service = self.close_fixture(invoke=invoke)
        service.drive('job')
        self.assertEqual(service.store.snapshot('job')['phase'], 'failed')
        self.assertFalse(service.store.finish_partial_without_agent('job'))
        with service.store.transaction() as db:
            db.execute("UPDATE execution_runs SET exit_confirmed=1 WHERE run_id='fixture-run'")
        self.assertTrue(service.store.finish_partial_without_agent('job'))
        self.assertEqual(service.store.snapshot('job')['used'], 3)

    def test_two_process_restart_before_and_after_final_reservation(self):
        for reserved in (False, True):
            with self.subTest(reserved=reserved):
                self.path = Path(self.temp.name) / ('restart-' + str(reserved) + '.db')
                # Producer and restarted consumer are distinct OS Python processes;
                # their transport is scripted and has no Agent/CLI exit claims.
                producer = '''
import sys
from tests.unit.test_recovery_closure import RecoveryClosureTests
t=RecoveryClosureTests(); t.path=sys.argv[1]
s=t.close_fixture()
if sys.argv[2]=='True': s.store.reserve_attempt('job','final-call','codex','final','Final')
'''
                subprocess.run([sys.executable, '-B', '-c', producer, str(self.path), str(reserved)], check=True, capture_output=True, text=True, timeout=20)
                consumer = '''
import sys,json,time
from workbench.collaboration.collaboration_service import CollaborationService
from tests.unit.test_recovery_closure import reply,wire
seen=[]
def invoke(*a,**k):
    seen.append(a[2]); return 'completed',wire(reply())
s=CollaborationService(sys.argv[1],invoke,lambda job:True)
s.store.interrupt_running(); s.start_deadline_scanner()
try:
    until=time.monotonic()+2
    while time.monotonic()<until and s.store.snapshot('job')['phase'] not in ('completed','interrupted'): time.sleep(.02)
finally: s.stop_deadline_scanner()
print(json.dumps(dict(seen=seen,state=s.store.snapshot('job'))))
'''
                result = subprocess.run([sys.executable, '-B', '-c', consumer, str(self.path)], check=True, capture_output=True, text=True, timeout=20)
                observed = json.loads(result.stdout)
                self.assertEqual(observed['seen'], [] if reserved else ['final'])
                self.assertEqual(observed['state']['phase'], 'interrupted' if reserved else 'completed')
                self.assertEqual(observed['state']['used'], 3)

    def test_permanent_failure_substitute_and_unreachable_task_deliver_once(self):
        roles = []
        def invoke(job, agent, role, prompt, **kwargs):
            roles.append(role)
            if len(roles) == 1:
                return 'failed', 'Original failed; file effects unknown, no rollback'
            if role == 'owner':
                return 'completed', wire(reply(close_tasks=dict(
                    task_ids=['dependent'], reason='Original permanently failed; substitute delivered')))
            if role == 'final':
                self.assertIn('Original failed', prompt)
                self.assertIn('Substitute delivered', prompt)
            return 'completed', wire(reply(), 'Substitute delivered')
        service = CollaborationService(self.path, invoke, lambda job: True)
        entry = self.entry()
        service.register_entry('job', 'conversation', 'codex', 'Request', entry, wire(entry))
        service.drive('job')
        service.drive('job')
        view, tasks, calls = service.material('job')
        self.assertEqual(roles, ['collaborator', 'collaborator', 'owner', 'final'])
        self.assertEqual((view['state']['phase'], view['state']['used']), ('completed', 5))
        self.assertEqual({t['task_id']: t['state'] for t in tasks},
                         dict(original='failed', substitute='completed', dependent='cancelled'))
        self.assertEqual(sum(c['role'] == 'final' for c in calls), 1)
        self.assertIn('系统部分成果核对', view['state']['final_text'])


if __name__ == '__main__':
    unittest.main()
