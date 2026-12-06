"""Explicit schema-3 A3 retry claim, without automatic CLI/adapter dispatch."""
from contextlib import closing, contextmanager
import gc
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.collaboration.collaboration_service import CollaborationService, DispatchHalted
from workbench.collaboration.retry_coordinator import (
    ControlledRetryCoordinator, SCHEDULE_STAGE, CLAIM_STAGE, DISPOSITION_STAGE, RetryDispatchFailure)
from workbench.collaboration.retry_coordinator import retire_dispatch_failure
from workbench.collaboration.attempt_identity import validate_attempt, RETRY_DISPATCH_STAGE, database_identity
from workbench.execution.preflight_evidence import ControlledPreflight
from workbench.execution.service_instance import ServiceInstanceLock
import web_chat as web


class RetryCoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.control = ControlledPreflight.create(self.root / 'scope')
        self.path = self.control.database
        (self.control.workspace / 'readme.txt').write_text('untouched', encoding='utf8')
        self.service = CollaborationService(self.path, self._invoke, web.cancel_collaboration,
                                            finalize_message=web.finalize_message)
        self.store = self.service.store
        self.ticks = 10000
        self.retry = ControlledRetryCoordinator(self.store, clock_ms=lambda: self.ticks)
        self.enterContext(patch.object(web, 'DB_PATH', self.path))
        self.enterContext(patch.object(web, 'SERVICE_INSTANCE_ID', 'retry-control-instance'))
        self.enterContext(patch.object(web, 'resolve_working_directory', return_value=self.control.workspace))
        self.enterContext(patch.object(web, 'collaboration_service', return_value=self.service))
        self.agent = self.enterContext(patch.object(web, 'agent_worker',
                                side_effect=AssertionError('No adapter may start in this fixture')))
        self.addCleanup(self._clear_runs)
        self.store.create('job','Original request',dict(owner_id='codex',final_responder_id='codex',tasks=[
            dict(task_id='task',agent_id='codex',instruction='work',depends_on=[]),
            dict(task_id='downstream',agent_id='codex',instruction='later',depends_on=['task'])]))
        self.store.initialize('job')
        self.store.bind('job','room')
        self.assertIsNone(self.service.call('job','codex','collaborator','work',task_id='task'))
        self.assertEqual(self.store.snapshot('job')['used'],2)
        self.assertEqual(self.state('collab_tasks','task'),'failed')

    @staticmethod
    def _clear_runs():
        with web.ACTIVE_RUNS_LOCK:
            web.ACTIVE_RUNS.clear()
            web.COLLAB_MESSAGES.clear()

    def _invoke(self,*args,**kwargs):
        return web.invoke_collaboration(*args,**kwargs,preflight_control=self.control)

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(x) for x in db.execute('SELECT * FROM '+table+' ORDER BY rowid')]

    def state(self,table,task):
        return next(x['state'] for x in self.rows(table) if x['task_id']==task)

    def original_call(self):
        return self.rows('collab_calls')[0]['call_id']

    def claimed_permit(self):
        self.retry.schedule('job', self.original_call())
        self.ticks = 11000
        claimed = self.retry.claim('job', 'task')
        return claimed, self.retry.authorize_dispatch_start('job', claimed['call_id'])

    def reject_messages(self):
        with self.store.transaction() as db:
            db.execute("""CREATE TRIGGER reject_message BEFORE INSERT ON workbench_messages
                BEGIN SELECT RAISE(ABORT, 'message-write-rejected'); END""")

    def assert_paused_dispatch(self, call_id, *, message_count):
        call = next(row for row in self.rows('collab_calls') if row['call_id'] == call_id)
        self.assertEqual(call['state'], 'failed')
        self.assertEqual(self.state('collab_tasks', 'task'), 'failed')
        self.assertEqual(self.state('collab_tasks', 'downstream'), 'pending')
        self.assertEqual(self.store.snapshot('job')['phase'], 'failed')
        self.assertEqual(self.store.snapshot('job')['reason'], call['text'])
        self.assertEqual(self.store.snapshot('job')['used'], 3)
        self.assertEqual(len(self.rows('collab_attempts')), 2)
        self.assertEqual(len(self.rows('execution_runs')), 1)
        self.assertEqual(len(self.rows('workbench_messages')), message_count)
        dispositions = [row for row in self.rows('collab_attempt_evidence') if row['stage'] == DISPOSITION_STAGE]
        self.assertEqual(len(dispositions), 1)
        details = json.loads(dispositions[0]['details_json'])
        self.assertEqual(details['exit_evidence'], 'unknown')
        self.assertEqual(details['external_effects'], 'unknown')
        self.assertFalse(details['replay_permitted'])
        self.assertFalse(self.retry.authorize_dispatch_start('job', call_id))
        self.agent.assert_not_called()

    def test_permit_rejects_copied_database_without_spending_original(self):
        claimed, permit = self.claimed_permit()
        copied = self.root / 'copied.db'
        with closing(sqlite3.connect(self.path)) as source, closing(sqlite3.connect(copied)) as target:
            source.backup(target)
        other = type(self.store)(copied)
        with other.job_transaction('job') as db:
            with self.assertRaisesRegex(ValueError, 'permit absent'):
                validate_attempt(db, job_id='job', call_id=claimed['call_id'], agent_id='codex',
                                 conversation_id='room', role='collaborator', retry_permit=permit)
        self.assertEqual(len(self.rows('workbench_messages')), 1)
        # A different store object for the same physical file remains legitimate.
        reopened = type(self.store)(self.path)
        with reopened.job_transaction('job') as db:
            attempt = validate_attempt(db, job_id='job', call_id=claimed['call_id'], agent_id='codex',
                                       conversation_id='room', role='collaborator', retry_permit=permit)
            consumed = attempt.pop('_retry_consumption')
            self.assertIsNotNone(consumed)
            self.assertEqual(attempt['target_attempt'], 2)
        self.assertIsNone(retire_dispatch_failure(other, 'job', claimed['call_id'], consumed, 'wrong database'))
        self.assertIsNone(retire_dispatch_failure(self.store, 'job', claimed['call_id'], object(), 'invalid proof'))
        with reopened.job_transaction('job') as db:
            with self.assertRaisesRegex(ValueError, 'permit absent'):
                validate_attempt(db, job_id='job', call_id=claimed['call_id'], agent_id='codex',
                                 conversation_id='room', role='collaborator', retry_permit=permit)
        self.assertEqual(self.state('collab_tasks', 'task'), 'running')
        self.assertEqual(self.store.snapshot('job')['used'], 3)

    def test_database_identity_rejects_memory_and_hardlinked_file(self):
        with closing(sqlite3.connect(':memory:')) as db:
            self.assertIsNone(database_identity(db))
        alias = self.root / 'alias.db'
        try:
            os.link(self.path, alias)
        except OSError as error:
            self.skipTest('Host does not allow hardlink creation: ' + str(error))
        try:
            with closing(sqlite3.connect(self.path)) as db:
                self.assertIsNone(database_identity(db))
        finally:
            alias.unlink()

    def test_service_rejected_permit_does_not_burn_rightful_retry_call(self):
        claimed, permit = self.claimed_permit()
        self.service.invoke = lambda *args, **kwargs: web.invoke_collaboration(*args, **kwargs)
        before = self.rows('collab_calls'), self.rows('collab_tasks'), self.store.snapshot('job')
        with self.assertRaisesRegex(DispatchHalted, 'permit absent'):
            self.service._invoke('job', 'codex', 'collaborator', 'work', claimed['call_id'])
        self.assertEqual((self.rows('collab_calls'), self.rows('collab_tasks'), self.store.snapshot('job')), before)
        self.agent.assert_not_called()
        self.agent.side_effect = None
        self.agent.return_value = lambda conversation, prompt, message, user: web.worker_reply(message, 'rightful result', 'completed')
        self.service.invoke = lambda *args, **kwargs: web.invoke_collaboration(*args, **kwargs, retry_permit=permit)
        reply = self.service._invoke('job', 'codex', 'collaborator', 'work', claimed['call_id'])
        self.assertEqual(reply.state, 'completed')
        self.assertEqual(self.agent.call_count, 1)
        self.assertEqual(len(self.rows('execution_runs')), 2)
        self.assertEqual(self.store.snapshot('job')['used'], 3)
        self.assertFalse(any(row['stage'] == DISPOSITION_STAGE for row in self.rows('collab_attempt_evidence')))

    def test_message_insert_rollback_settles_exact_call_without_retry_or_refund(self):
        claimed, permit = self.claimed_permit()
        original_failure = self.rows('collab_calls')[0]['text']
        self.reject_messages()
        self.service.invoke = lambda *args, **kwargs: web.invoke_collaboration(*args, **kwargs, retry_permit=permit)
        with self.assertRaisesRegex(DispatchHalted, 'message-write-rejected'):
            self.service._invoke('job', 'codex', 'collaborator', 'work', claimed['call_id'])
        self.assert_paused_dispatch(claimed['call_id'], message_count=1)
        self.assertEqual(self.rows('collab_calls')[0]['text'], original_failure)
        self.assertIsNone(self.retry.claim('job', 'task'))

    def test_commit_succeeded_but_ack_failed_marks_original_message_failed_unknown(self):
        claimed, permit = self.claimed_permit()
        original_transaction = self.store.job_transaction
        first = True
        @contextmanager
        def commit_then_raise(job_id):
            nonlocal first
            with original_transaction(job_id) as db:
                yield db
            if first:
                first = False
                raise sqlite3.OperationalError('commit acknowledgement lost')
        with patch.object(self.store, 'job_transaction', commit_then_raise):
            with self.assertRaisesRegex(RetryDispatchFailure, 'commit acknowledgement lost'):
                web.invoke_collaboration('job', 'codex', 'collaborator', 'work',
                                         call_id=claimed['call_id'], retry_permit=permit)
        self.assert_paused_dispatch(claimed['call_id'], message_count=2)
        message = self.rows('workbench_messages')[-1]
        self.assertEqual(message['status'], 'failed')
        self.assertIn('commit acknowledgement lost', message['content'])

    def test_disposition_refuses_mismatched_or_terminal_bound_message(self):
        claimed, permit = self.claimed_permit()
        with self.store.job_transaction('job') as db:
            attempt = validate_attempt(db, job_id='job', call_id=claimed['call_id'], agent_id='codex',
                                       conversation_id='room', role='collaborator', retry_permit=permit)
            consumed = attempt.pop('_retry_consumption')
            message_id = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('other','grok','user','preserve','now','pending')").lastrowid
            db.execute("UPDATE collab_attempts SET message_id=?,dispatch_stage='dispatched' WHERE job_id='job' AND call_id=?",
                       (message_id, claimed['call_id']))
        for terminal in (False, True):
            if terminal:
                with self.store.transaction() as db:
                    db.execute("UPDATE workbench_messages SET conversation_id='room',sender_id='codex',status='cancelled' WHERE id=?", (message_id,))
            before = self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')
            self.assertIsNone(retire_dispatch_failure(self.store, 'job', claimed['call_id'], consumed, 'registration fault'))
            self.assertEqual((self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')), before)
        self.assertFalse(any(row['stage'] == DISPOSITION_STAGE for row in self.rows('collab_attempt_evidence')))

    def test_failed_disposition_preserves_original_error_then_orphan_pauses_once(self):
        claimed, permit = self.claimed_permit()
        self.reject_messages()
        def failed_registration():
            with patch('workbench.collaboration.retry_coordinator.retire_dispatch_failure',
                       side_effect=sqlite3.OperationalError('disposition disk failure')) as retire:
                with self.assertLogs(level='ERROR') as logged:
                    with self.assertRaisesRegex(sqlite3.IntegrityError, 'message-write-rejected'):
                        web.invoke_collaboration('job', 'codex', 'collaborator', 'work',
                                                 call_id=claimed['call_id'], retry_permit=permit)
                self.assertIn('disposition disk failure', '\n'.join(logged.output))
                # The mock and log records otherwise retain the live frame/proof.
                retire.side_effect = None
                retire.reset_mock()
        failed_registration()
        self.assertEqual(self.state('collab_tasks', 'task'), 'running')
        gc.collect()  # A new host has no in-memory receipt; no dispatch is replayed.
        reason = self.retry.pause_abandoned_dispatch('job', claimed['call_id'])
        self.assertIsNotNone(reason)
        self.assertEqual(self.retry.pause_abandoned_dispatch('job', claimed['call_id']), reason)
        self.assert_paused_dispatch(claimed['call_id'], message_count=1)

    def test_orphan_api_does_not_interrupt_live_permit_or_overwrite_stop(self):
        claimed, permit = self.claimed_permit()
        with ServiceInstanceLock(self.path):
            with self.assertRaisesRegex(RuntimeError, 'execution-service lock'):
                self.retry.pause_abandoned_dispatch('job', claimed['call_id'])
        self.assertIsNone(self.retry.pause_abandoned_dispatch('job', claimed['call_id']))
        self.assertEqual(self.state('collab_tasks', 'task'), 'running')
        self.store.operate('job', 'room', 'stop-live-permit', 'stop')
        del permit
        gc.collect()
        before = self.rows('collab_calls'), self.rows('collab_tasks'), self.store.snapshot('job')
        self.assertIsNone(self.retry.pause_abandoned_dispatch('job', claimed['call_id']))
        self.assertEqual((self.rows('collab_calls'), self.rows('collab_tasks'), self.store.snapshot('job')), before)
        self.assertFalse(any(row['stage'] == DISPOSITION_STAGE for row in self.rows('collab_attempt_evidence')))

    def test_bound_run_and_duplicate_message_do_not_get_retired(self):
        claimed, permit = self.claimed_permit()
        self.agent.side_effect = None
        self.agent.return_value = lambda conversation, prompt, message, user: web.worker_reply(message, 'raw result', 'completed')
        reply = web.invoke_collaboration('job', 'codex', 'collaborator', 'work',
                                         call_id=claimed['call_id'], retry_permit=permit)
        before = self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')
        with patch('workbench.collaboration.retry_coordinator.retire_dispatch_failure',
                   side_effect=AssertionError('Duplicate message must not have consumption proof')):
            repeated = web.invoke_collaboration('job', 'codex', 'collaborator', 'work',
                                                call_id=claimed['call_id'], retry_permit=permit)
        self.assertEqual(repeated.message_id, reply.message_id)
        self.assertEqual(self.agent.call_count, 1)
        run_id = self.rows('collab_attempts')[-1]['run_id']
        for run_state in ('quiescing', 'completed'):
            with self.store.transaction() as db:
                db.execute('UPDATE execution_runs SET state=? WHERE run_id=?', (run_state, run_id))
            self.assertIsNone(self.retry.pause_abandoned_dispatch('job', claimed['call_id']))
        self.assertEqual((self.rows('collab_calls'), self.rows('collab_tasks'), self.rows('workbench_messages')), before)

    def test_due_boundary_unique_claim_and_no_dispatch(self):
        schedule = self.retry.schedule('job',self.original_call())
        self.assertEqual(schedule['due_ms'],11000)
        self.assertEqual(self.retry.schedule('job',self.original_call()),schedule)
        self.assertIsNone(self.retry.claim('job','task'))
        self.ticks=10999
        self.assertIsNone(self.retry.claim('job','task'))
        self.ticks=11000
        claimed = self.retry.claim('job','task')
        self.assertEqual(claimed['target_attempt'],2)
        self.assertFalse(claimed['may_launch'])
        self.assertEqual(claimed['dispatch_stage'],'reserved')
        self.assertEqual(self.store.snapshot('job')['used'],3)
        self.assertEqual([x['target_attempt'] for x in self.rows('collab_attempts') if x['role']=='collaborator'],[1,2])
        self.assertEqual([x['state'] for x in self.rows('collab_calls')],['failed','reserved'])
        self.assertEqual(self.state('collab_tasks','task'),'running')
        self.assertEqual(self.state('collab_tasks','downstream'),'pending')
        self.assertEqual(len(self.rows('execution_runs')),1)
        self.assertEqual(len(self.rows('workbench_messages')),1)
        self.assertIsNone(self.retry.claim('job','task'))
        self.assertEqual(self.store.snapshot('job')['used'],3)
        self.agent.assert_not_called()
        self.assertEqual([x['stage'] for x in self.rows('collab_attempt_evidence')].count(CLAIM_STAGE),1)

    def test_reopen_uses_same_deadline_without_rescheduling(self):
        schedule=self.retry.schedule('job',self.original_call())
        self.ticks=11000
        fresh=ControlledRetryCoordinator(self.store,clock_ms=lambda:self.ticks)
        self.assertEqual(fresh.schedule('job',self.original_call()),schedule)
        self.assertEqual(fresh.claim('job','task')['target_attempt'],2)
        self.assertIsNone(self.retry.claim('job','task'))

    def test_no_qualification_and_wrong_clock_cannot_schedule(self):
        self.assertRaises(ValueError,lambda:ControlledRetryCoordinator(self.store,clock_ms=lambda:1.5).schedule('job',self.original_call()))
        with self.store.transaction() as db:
            db.execute('DELETE FROM collab_attempt_evidence WHERE stage=?',('u2_reception:v1',))
        self.assertIsNone(self.retry.schedule('job',self.original_call()))

    def test_stop_prevents_claim_even_after_due(self):
        self.assertIsNotNone(self.retry.schedule('job',self.original_call()))
        self.store.operate('job','room','stop1','stop')
        self.ticks=11000
        self.assertIsNone(self.retry.claim('job','task'))
        self.assertEqual(len(self.rows('collab_calls')),1)
        self.assertEqual(self.store.snapshot('job')['used'],2)

    def test_authorization_revoked_before_claim(self):
        self.assertIsNotNone(self.retry.schedule('job',self.original_call()))
        with self.store.transaction() as db:
            db.execute("UPDATE collab_jobs SET plan=? WHERE job_id='job'",(json.dumps(dict(
                owner_id='grok',final_responder_id='grok',tasks=[
                dict(task_id='task',agent_id='codex',instruction='work',depends_on=[]),
                dict(task_id='downstream',agent_id='codex',instruction='later',depends_on=['task'])])),))
        self.ticks=11000
        self.assertIsNone(self.retry.claim('job','task'))
        self.assertEqual(self.store.snapshot('job')['used'],2)

    def test_workspace_changes_prevent_claim(self):
        self.assertIsNotNone(self.retry.schedule('job',self.original_call()))
        (self.control.workspace / 'readme.txt').write_text('changed',encoding='utf8')
        self.ticks=11000
        self.assertIsNone(self.retry.claim('job','task'))
        self.assertEqual(self.store.snapshot('job')['used'],2)

    def test_budget_limit_prevents_schedule_and_claim(self):
        with self.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET round_limit=4 WHERE job_id='job'")
        self.assertIsNone(self.retry.schedule('job',self.original_call()))
        self.assertEqual(self.store.snapshot('job')['used'],2)

    def test_failed_insert_rolls_back_budget_and_call(self):
        self.assertIsNotNone(self.retry.schedule('job',self.original_call()))
        with self.store.transaction() as db:
            db.execute("""CREATE TRIGGER reject_retry BEFORE INSERT ON collab_attempts
                WHEN NEW.target_attempt=2 BEGIN SELECT RAISE(ABORT, 'reject-retry'); END""")
        self.ticks=11000
        with self.assertRaises(sqlite3.IntegrityError):
            self.retry.claim('job','task')
        self.assertEqual(self.store.snapshot('job')['used'],2)
        self.assertEqual(len(self.rows('collab_calls')),1)
        self.assertEqual(self.state('collab_tasks','task'),'failed')
        with self.store.transaction() as db:
            db.execute('DROP TRIGGER reject_retry')
        self.assertIsNotNone(self.retry.claim('job','task'))

    def test_concurrent_claims_only_one_debit(self):
        self.retry.schedule('job',self.original_call());self.ticks=11000
        results=[]; errors=[]
        def runner():
            try:results.append(self.retry.claim('job','task'))
            except Exception as error:errors.append(error)
        threads=[threading.Thread(target=runner) for _ in range(3)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(10)
        self.assertFalse(errors)
        self.assertEqual(len([r for r in results if r is not None]),1)
        self.assertEqual(self.store.snapshot('job')['used'],3)

    def test_claim_is_not_launch_authority_until_unique_start_commit(self):
        self.retry.schedule('job',self.original_call());self.ticks=11000
        claimed=self.retry.claim('job','task')
        with self.store.job_transaction('job') as db:
            with self.assertRaisesRegex(ValueError, 'Retry start'):
                validate_attempt(db,job_id='job',call_id=claimed['call_id'],
                                 agent_id='codex',conversation_id='room',role='collaborator')
        permit = self.retry.authorize_dispatch_start('job',claimed['call_id'])
        self.assertTrue(permit)
        self.assertFalse(self.retry.authorize_dispatch_start('job',claimed['call_id']))
        with self.store.job_transaction('job') as db:
            with self.assertRaisesRegex(ValueError, 'permit absent'):
                validate_attempt(db,job_id='job',call_id=claimed['call_id'],
                    agent_id='codex',conversation_id='room',role='collaborator')
        with self.store.job_transaction('job') as db:
            self.assertEqual(validate_attempt(db,job_id='job',call_id=claimed['call_id'],
                agent_id='codex',conversation_id='room',role='collaborator',retry_permit=permit)['target_attempt'],2)
        with self.store.job_transaction('job') as db:
            with self.assertRaisesRegex(ValueError, 'permit absent'):
                validate_attempt(db,job_id='job',call_id=claimed['call_id'],
                    agent_id='codex',conversation_id='room',role='collaborator',retry_permit=permit)
        self.assertEqual([x['stage'] for x in self.rows('collab_attempt_evidence')].count(RETRY_DISPATCH_STAGE),1)
        self.assertEqual(self.store.snapshot('job')['used'],3)
        self.assertEqual(len(self.rows('execution_runs')),1)  # Start marker is not a run.

    def test_stop_after_claim_prevents_start_and_later_reopen(self):
        self.retry.schedule('job',self.original_call());self.ticks=11000
        claimed=self.retry.claim('job','task')
        self.store.operate('job','room','stop-after-claim','stop')
        self.assertFalse(self.retry.authorize_dispatch_start('job',claimed['call_id']))
        self.assertEqual(self.store.snapshot('job')['used'],3)  # No refund of claimed attempt.
        self.assertEqual(len(self.rows('execution_runs')),1)

    def test_abandoned_start_intent_after_restart_never_becomes_dispatch_permit(self):
        self.retry.schedule('job', self.original_call()); self.ticks = 11000
        claimed = self.retry.claim('job', 'task')
        permit = self.retry.authorize_dispatch_start('job', claimed['call_id'])
        self.assertTrue(permit)
        del permit
        gc.collect()  # Models losing the in-process permission at crash.
        reopened = ControlledRetryCoordinator(self.store, clock_ms=lambda: self.ticks)
        self.assertFalse(reopened.authorize_dispatch_start('job', claimed['call_id']))
        with self.assertRaisesRegex(ValueError, 'permit absent'):
            web.invoke_collaboration('job','codex','collaborator','work',call_id=claimed['call_id'])
        self.assertEqual(len(self.rows('workbench_messages')), 1)
        self.assertEqual(len(self.rows('execution_runs')), 1)
        self.agent.assert_not_called()
        self.assertEqual(self.store.snapshot('job')['used'],3)

    def test_file_change_after_claim_prevents_start(self):
        self.retry.schedule('job',self.original_call());self.ticks=11000
        claimed=self.retry.claim('job','task')
        (self.control.workspace / 'readme.txt').write_text('later change',encoding='utf8')
        self.assertFalse(self.retry.authorize_dispatch_start('job',claimed['call_id']))
        self.assertEqual(self.store.snapshot('job')['used'],3)

    def test_explicit_start_enters_real_execution_boundary_once(self):
        self.retry.schedule('job',self.original_call());self.ticks=11000
        claimed=self.retry.claim('job','task')
        permit = self.retry.authorize_dispatch_start('job',claimed['call_id'])
        self.assertTrue(permit)
        # Only a trusted unit-test callback is installed; no actual CLI.
        payload=dict(protocol_version=1,status='completed',questions=[],handoff={
            'original_question':'work','response_or_changes':'done','evidence':'test fixture',
            'rejected_alternatives':'none','uncertainties':'none','expected_action':'none'})
        text='Done.\n```agent-collaboration\n'+json.dumps(payload)+'\n```'
        self.agent.side_effect=None
        self.agent.return_value=lambda conversation,prompt,message,user:web.worker_reply(message,text,'completed')
        reply=web.invoke_collaboration('job','codex','collaborator','work',
            call_id=claimed['call_id'],preflight_control=None,retry_permit=permit)
        self.assertEqual(reply.state,'completed')
        self.assertTrue(reply.dispatch_allowed)
        self.assertIsNotNone(reply.message_id)
        receipt=self.store.accept_result('job',claimed['call_id'],reply.text,payload,message_id=reply.message_id)
        self.assertEqual(receipt.disposition,'accepted')
        self.assertEqual(self.state('collab_tasks','task'),'completed')
        self.assertEqual(self.state('collab_tasks','downstream'),'pending')
        self.assertEqual(self.store.snapshot('job')['used'],3)
        self.assertEqual(len(self.rows('execution_runs')),2)
        self.assertEqual(len(self.rows('workbench_messages')),2)
        self.assertIsNone(self.retry.claim('job','task'))

    def test_schedule_not_an_authorization_or_budget_debit(self):
        baseline={name:len(self.rows(name)) for name in ('collab_attempts','collab_calls','execution_runs')}
        result=self.retry.schedule('job',self.original_call())
        self.assertFalse(result['may_launch'])
        self.assertEqual(self.store.snapshot('job')['used'],2)
        self.assertEqual({name:len(self.rows(name)) for name in baseline},baseline)
        self.assertEqual([x['stage'] for x in self.rows('collab_attempt_evidence')].count(SCHEDULE_STAGE),1)
        self.assertIsNone(self.retry.claim('job','downstream'))


if __name__ == '__main__':
    unittest.main()
