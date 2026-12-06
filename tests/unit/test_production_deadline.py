"""A4 production integration tests on a disposable schema-v4 SQLite database.

No real Agent, production workspace, user DB or browser are involved.
"""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration import production_deadline
from tests.unit.test_collaboration_foundation import payload


class DeadlineProductionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Path(self.temp.name) / 'a4.db'
        self.now = 0
        self.invocations = []
        self.cancels = []
        def invoke(job, agent, role, prompt, **kwargs):
            self.invocations.append((role,prompt))
            item = payload()
            item.pop('plan')
            return 'completed', 'Controlled final\n```agent-collaboration\n' + json.dumps(item) + '\n```'
        def cancel(job):
            self.cancels.append(job)
            return True
        self.service = CollaborationService(self.db, invoke, cancel,
                                            deadline_enabled=True, deadline_clock=lambda: self.now)

    def entry(self, job='job'):
        item = payload()
        item.update(status='waiting_user',questions=['Which reviewer?'])
        item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='brief',agent_id='codex',instruction='Work after question',depends_on=[])])
        self.service.register_entry(job,'room','codex','Original',item,'Controlled entry')
        return self.service.store.view(job,'room')

    def answer(self,op='a',text='Reviewer A', *, generation='entry',job='job'):
        return self.service.store.operate(job,'room',op,'answer',text,
                                          question_generation=generation)

    def reopen_service(self, wait_seconds):
        self.service = CollaborationService(self.db, self.service.invoke, self.service.cancel,
            deadline_enabled=True, deadline_clock=lambda: self.now,
            deadline_wait_seconds=wait_seconds)

    def test_configured_wait_uses_strict_300_second_cutoff(self):
        self.reopen_service(300)
        for confirmed_ms, timing in ((299999, 'on_time'), (300000, 'late'), (300001, 'late')):
            with self.subTest(confirmed_ms=confirmed_ms):
                job = f'configured-{confirmed_ms}'
                self.now = 0
                view = self.entry(job)
                self.assertEqual(view['deadline']['deadline_ms'], 300000)
                self.now = confirmed_ms
                self.assertTrue(self.answer(job=job))
                view = self.service.store.view(job, 'room')
                self.assertEqual(view['deadline']['receipts'][0]['timing'], timing)
                self.assertEqual(view['deadline']['decision'], 'answered' if timing == 'on_time' else 'expired')
                self.assertEqual([e['kind'] for e in view['events']].count('resume_owner'),
                                 1 if timing == 'on_time' else 0)

    def test_reconfigured_service_preserves_old_question_deadline_and_reason(self):
        self.entry('old')
        self.reopen_service(300)
        self.now = 1000
        self.entry('new')
        with self.service.store.transaction() as db:
            old = production_deadline.question(db, 'old')
            self.assertFalse(production_deadline.publish(db, 'old', 'entry', old['question_json'],
                                                        self.now, wait_seconds=300))
        self.assertEqual(self.service.store.view('old', 'room')['deadline']['deadline_ms'], 180000)
        self.assertEqual(self.service.store.view('new', 'room')['deadline']['deadline_ms'], 301000)
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('old'), 'expired')
        self.assertIn('满180秒', self.service.store.snapshot('old')['reason'])
        self.assertIsNone(self.service.store.process_deadline('new'))
        self.now = 301000
        self.assertEqual(self.service.store.process_deadline('new'), 'expired')
        self.assertIn('满300秒', self.service.store.snapshot('new')['reason'])

    def test_configured_wait_applies_to_owner_result_publication(self):
        self.reopen_service(300)
        item = payload()
        item.update(status='continue_work', questions=[])
        item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='brief', agent_id='codex', instruction='After clarification', depends_on=[])])
        self.service.register_entry('job', 'room', 'codex', 'Original', item, 'Controlled entry')
        self.service.store.reserve_attempt('job', 'owner-next', 'codex', 'owner', 'Ask reviewer')
        reply = payload()
        reply.pop('plan')
        reply.update(status='waiting_user', questions=['Who reviews?'])
        self.now = 1500
        self.assertTrue(self.service.store.accept_result('job', 'owner-next', 'Owner asks', reply))
        deadline = self.service.store.view('job', 'room')['deadline']
        self.assertEqual(deadline['generation'], 'owner-next')
        self.assertEqual(deadline['issued_ms'], 1500)
        self.assertEqual(deadline['deadline_ms'], 301500)

    def test_configured_wait_applies_to_replanned_question(self):
        self.reopen_service(300)
        entry = payload()
        entry.pop('plan')
        entry.update(status='waiting_user', questions=['Who owns the work?'])
        raw = 'Clarify\n```agent-collaboration\n' + json.dumps(entry) + '\n```'
        self.service.register_entry('job', 'room', 'codex', 'Original', entry, raw)
        self.now = 1000
        self.assertTrue(self.answer(text='Codex'))
        followup = payload()
        followup.update(status='waiting_user', questions=['Which reviewer?'])
        followup['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='brief', agent_id='codex', instruction='After clarification', depends_on=[])])
        followup_raw = 'Follow-up\n```agent-collaboration\n' + json.dumps(followup) + '\n```'
        self.service.invoke = lambda *_args, **_kwargs: ('completed', followup_raw)
        self.service.replan('job', self.service.store.view('job', 'room'))
        deadline = self.service.store.view('job', 'room')['deadline']
        self.assertNotEqual(deadline['generation'], 'entry')
        self.assertEqual(deadline['issued_ms'], 1000)
        self.assertEqual(deadline['deadline_ms'], 301000)

    def test_no_budget_message_uses_each_saved_question_duration(self):
        for seconds in (180, 300):
            with self.subTest(seconds=seconds):
                self.reopen_service(seconds)
                self.now = 0
                job = f'no-budget-{seconds}'
                self.entry(job)
                with self.service.store.transaction() as db:
                    db.execute('UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id=?', (job,))
                self.reopen_service(600)
                self.now = seconds * 1000
                self.service.drive(job)
                state = self.service.store.snapshot(job)
                self.assertEqual(state['phase'], 'completed')
                self.assertIn(f'答复{seconds}秒已到期', state['final_text'])
                self.assertEqual(self.invocations, [])

    def test_invalid_wait_configuration_is_rejected_before_database_creation(self):
        for index, value in enumerate((0, -1, 1.5, '300', True, None, (1 << 63) // 1000 + 1)):
            with self.subTest(value=value):
                path = Path(self.temp.name) / f'invalid-{index}.db'
                with self.assertRaisesRegex(ValueError, 'positive integer'):
                    CollaborationService(path, self.service.invoke, self.service.cancel,
                                         deadline_enabled=True, deadline_wait_seconds=value)
                self.assertFalse(path.exists())

    def test_configured_deadline_overflow_is_rejected_without_partial_publication(self):
        self.entry()
        with self.service.store.transaction() as db:
            with self.assertRaisesRegex(ValueError, 'SQLite timestamp range'):
                production_deadline.publish(db, 'job', 'overflow', '["Question"]',
                                            (1 << 63) - 1001, wait_seconds=2)
            self.assertIsNone(production_deadline.question(db, 'job', 'overflow'))

    def test_cannot_disable_deadlines_while_a_deadline_job_is_open(self):
        from workbench.collaboration.collaboration_actions import ActionStore
        self.entry()
        with self.assertRaisesRegex(RuntimeError,'Unfinished A4 deadline'):
            ActionStore(self.db)
        self.now=180000
        self.service.store.process_deadline('job')
        with self.assertRaisesRegex(RuntimeError,'Unfinished A4 deadline'):
            ActionStore(self.db)
        self.service.drive('job')
        self.assertIsNotNone(ActionStore(self.db))

    def test_waiting_publication_is_persistent_and_bound_to_exact_generation(self):
        view = self.entry()
        self.assertEqual(view['state']['phase'],'waiting_user')
        self.assertEqual(view['deadline']['issued_ms'],0)
        self.assertEqual(view['deadline']['deadline_ms'],180000)
        # New process uses the same saved deadline; it is never refreshed by a read.
        reopened = self.service.store.__class__(self.db, deadline_enabled=True,
                                                 deadline_clock=lambda: 50000)
        self.assertEqual(reopened.view('job','room')['deadline']['deadline_ms'],180000)
        with self.assertRaisesRegex(ValueError,'Unknown question'):
            self.answer(generation='wrong')
        self.assertEqual(reopened.snapshot('job')['phase'],'waiting_user')

    def test_179999_is_timely_and_owner_review_precedes_ordinary_task(self):
        self.entry()
        self.now = 179999
        self.assertTrue(self.answer())
        self.assertFalse(self.answer())
        view = self.service.store.view('job','room')
        self.assertEqual(view['deadline']['decision'],'answered')
        self.assertEqual(view['deadline']['receipts'][0]['timing'],'on_time')
        self.assertEqual(view['state']['phase'],'working')
        self.assertEqual(view['updates'][0]['content'],'Reviewer A')
        self.assertIn('复核',view['state']['reason'])
        self.assertEqual(self.service.store.process_deadline('job'),None)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM collab_events WHERE kind='resume_owner'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM collab_deadline_receipts").fetchone()[0],1)

    def test_exact_deadline_expires_once_and_delivers_existing_material(self):
        self.entry()
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'),'expired')
        self.assertIsNone(self.service.store.process_deadline('job'))
        before = self.service.store.view('job','room')
        self.assertEqual(before['deadline']['decision'],'expired')
        self.assertEqual(before['deadline']['final_snapshot']['budget']['used'],1)
        self.assertEqual(before['deadline']['final_snapshot']['tasks'][0]['state'],'pending')
        self.assertEqual(before['state']['phase'],'quiescing')
        self.assertEqual(before['deadline']['final_snapshot']['questions'],['Which reviewer?'])
        # No new ordinary work is reserved after expiry.
        with self.assertRaisesRegex(ValueError,'Waiting question'):
            self.service.store.reserve_attempt('job','bad','codex','collaborator',
                                               'Work after question',task_id='brief')
        self.service.drive('job')
        finished = self.service.store.view('job','room')
        self.assertEqual(finished['state']['phase'],'completed')
        self.assertEqual([v[0] for v in self.invocations],['final'])
        self.assertIn('等待期限到期',self.invocations[0][1])
        self.assertIn('满180秒',self.invocations[0][1])
        self.assertEqual(len(self.cancels),1)
        self.assertEqual(finished['deadline']['final_snapshot'],before['deadline']['final_snapshot'])

    def test_late_answer_retained_never_releases_task_or_replaces_final(self):
        self.entry()
        self.now=180000
        self.service.store.process_deadline('job')
        self.service.drive('job')
        final=self.service.store.snapshot('job')['final_text']
        self.now=180001
        self.assertTrue(self.answer('late','Reviewer B'))
        self.assertFalse(self.answer('late','Reviewer B'))
        with self.assertRaisesRegex(ValueError,'Operation ID reused'):
            self.answer('late','Conflicting replay')
        view=self.service.store.view('job','room')
        self.assertEqual(view['state']['phase'],'completed')
        self.assertEqual(view['state']['final_text'],final)
        self.assertEqual(view['deadline']['receipts'][0]['timing'],'late')
        self.assertEqual([v[0] for v in self.invocations],['final'])
        self.assertEqual(view['updates'][0]['content'],'Reviewer B')

    def test_commit_uncertainty_at_boundary_is_not_authorized(self):
        self.entry()
        observations=iter([179999,180000,180000])
        self.service.store.deadline_clock=lambda: next(observations)
        self.assertTrue(self.answer('cross','Uncertain'))
        view=self.service.store.view('job','room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'],'unproven')
        self.assertEqual(view['deadline']['decision'],'expired')
        self.assertEqual(view['state']['phase'],'quiescing')
        self.assertFalse(any(e['kind']=='resume_owner' for e in view['events']))

    def test_recovery_scan_handles_expired_job_without_republishing(self):
        first=self.entry()
        restarted=CollaborationService(self.db,lambda *_args,**_kw:('failed','not called'),
                                       lambda job:True,deadline_enabled=True,
                                       deadline_clock=lambda:180000)
        self.assertEqual(restarted.store.process_deadline('job'),'expired')
        self.assertEqual(restarted.store.view('job','room')['deadline']['deadline_ms'],
                         first['deadline']['deadline_ms'])
        self.assertEqual(restarted.store.process_deadline('job'),None)

    def test_old_job_without_issue_does_not_get_guessed_deadline(self):
        # A pre-v4 waiting row can survive a schema migration. No late clock
        # may be manufactured from its old phase or current observation time.
        self.entry()
        with self.service.store.transaction() as db:
            db.execute('DELETE FROM collab_deadline_questions')
        self.now=999999
        self.assertEqual(self.service.store.due_deadline_jobs(),[])
        self.assertIsNone(self.service.store.view('job','room')['deadline'])
        self.assertEqual(self.service.store.snapshot('job')['phase'],'waiting_user')

    def test_timely_answer_waits_for_original_scoped_call_without_expiring(self):
        from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED
        item=payload()
        item.update(status='waiting_user',questions=['Review scope?'],
                    independent_task_ids=['independent'])
        item['plan']=dict(owner_id='codex',final_responder_id='codex',tasks=[
            dict(task_id='independent',agent_id='codex',instruction='Read available facts',depends_on=[]),
            dict(task_id='affected',agent_id='codex',instruction='Wait for response',depends_on=[])])
        self.service.register_entry('job','room','codex','Original',item,'Controlled entry')
        reservation=self.service.store.reserve_attempt('job','call-scope','codex','collaborator',
                                                        'Read available facts',task_id='independent')
        self.assertTrue(reservation['created'])
        self.now=179999
        self.assertTrue(self.answer())
        self.assertEqual(self.service.store.snapshot('job')['phase'],'waiting_user')
        self.now=180000
        self.assertIsNone(self.service.store.process_deadline('job'))
        self.assertEqual(self.service.store.view('job','room')['deadline']['decision'],'pending')
        completed=payload();completed.pop('plan')
        result=self.service.store.accept_result('job','call-scope','Controlled scoped result',completed)
        self.assertTrue(result)
        self.assertEqual(self.service.store.process_deadline('job'),'answered')
        self.assertEqual(self.service.store.snapshot('job')['reason'],ANSWER_REVIEW_REQUIRED)
        with self.service.store.transaction() as db:
            self.assertEqual(db.execute("SELECT state FROM collab_tasks WHERE task_id='affected'").fetchone()[0],
                             'pending')

    def test_expired_scoped_call_cannot_be_admitted_before_scanner_runs(self):
        from workbench.execution.stop_start_arbitration import validate_call, CollaborationStopped
        item=payload()
        item.update(status='waiting_user',questions=['Scope?'],independent_task_ids=['independent'])
        item['plan']=dict(owner_id='codex',final_responder_id='codex',tasks=[
            dict(task_id='independent',agent_id='codex',instruction='Read',depends_on=[])])
        self.service.register_entry('job','room','codex','Original',item,'Controlled entry')
        self.service.store.reserve_attempt('job','call-scope','codex','collaborator','Read',task_id='independent')
        self.now=180000
        with patch.object(production_deadline,'utc_ms',return_value=self.now):
            with self.service.store.job_transaction('job') as db:
                with self.assertRaises(CollaborationStopped):
                    validate_call(db,'job','call-scope','codex','room',role='collaborator')
        self.assertEqual(self.service.store.process_deadline('job'),'expired')
        self.assertEqual(self.service.store.snapshot('job')['phase'],'quiescing')

    def test_restart_after_cancel_confirmation_resumes_only_unstarted_final(self):
        self.entry()
        self.now=180000
        self.service.store.process_deadline('job')
        self.service.events('job')  # cancellation confirmed, no final reserved yet
        self.assertEqual(self.service.store.snapshot('job')['phase'],'final_ready')
        self.service.store.interrupt_running()
        self.assertEqual(self.service.store.snapshot('job')['phase'],'final_ready')
        self.assertIn('job',self.service.store.due_deadline_jobs())
        self.service.drive('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'],'completed')
        self.assertEqual([role for role,_ in self.invocations],['final'])

    def test_cancel_failure_survives_restart_and_retries(self):
        self.entry()
        self.now=180000
        self.assertEqual(self.service.store.process_deadline('job'),'expired')
        self.service.cancel=lambda job:False
        self.service.drive('job')
        view=self.service.store.view('job','room')
        self.assertEqual(view['state']['phase'],'quiescing')
        self.assertTrue(self.service.store.deadline_cancellation_pending('job'))
        self.assertIn('job',self.service.store.due_deadline_jobs())
        # Server restart must retain pending timeout cancellation, not stamp
        # the job interrupted and discard its only finalization event.
        self.service.store.interrupt_running()
        self.assertEqual(self.service.store.snapshot('job')['phase'],'quiescing')
        self.service.cancel=lambda job:True
        self.service.drive('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'],'completed')
        self.assertFalse(self.service.store.deadline_cancellation_pending('job'))

    def test_no_budget_final_is_truthful_and_does_not_invoke_agent(self):
        self.entry()
        with self.service.store.transaction() as db:
            db.execute('UPDATE collab_lifecycle SET round_limit=2,used=2 WHERE job_id=?',('job',))
        self.now=180000
        self.service.store.process_deadline('job')
        self.service.drive('job')
        view=self.service.store.view('job','room')
        self.assertEqual(view['state']['phase'],'completed')
        self.assertIn('预算不足',view['state']['final_text'])
        self.assertIn('Which reviewer?',view['state']['final_text'])
        self.assertEqual(self.invocations,[])
        self.assertEqual(view['state']['used'],2)

    def test_expired_final_prompt_separates_historical_questions_from_protocol(self):
        prompts = []
        original_invoke = self.service.invoke

        def invoke(job, agent, role, prompt, **kwargs):
            prompts.append((role, prompt))
            return original_invoke(job, agent, role, prompt, **kwargs)

        self.service.invoke = invoke
        self.entry()
        self.now = 180000
        self.service.drive('job')
        self.assertEqual([role for role, _ in prompts], ['final'])
        self.assertIn('其他状态的 questions 必须为 []', prompts[0][1])
        self.assertIn('历史未答问题写入正文或 handoff', prompts[0][1])
        self.assertIn('status=completed、questions=[]', prompts[0][1])
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'completed')

    def test_expired_final_with_active_questions_stays_failed_without_replay(self):
        invalid = payload()
        invalid.pop('plan')
        invalid['questions'] = ['Which reviewer?']
        raw = 'Preserved rejected final\n```agent-collaboration\n' + json.dumps(invalid) + '\n```'
        roles = []

        def invoke(job, agent, role, prompt, **kwargs):
            roles.append(role)
            return 'completed', raw

        self.service.invoke = invoke
        self.entry()
        self.now = 180000
        self.service.drive('job')
        self.service.drive('job')
        view, tasks, calls = self.service.material('job')
        self.assertEqual(roles, ['final'])
        self.assertEqual(view['state']['phase'], 'failed')
        self.assertEqual(view['state']['final_text'], '')
        self.assertEqual(view['state']['reason'], 'questions required only for waiting_user')
        self.assertEqual(view['deadline']['decision'], 'expired')
        self.assertEqual(view['deadline']['deadline_ms'], 180000)
        self.assertEqual([task['state'] for task in tasks], ['cancelled'])
        self.assertEqual(calls[-1]['state'], 'failed')
        self.assertEqual(calls[-1]['text'], raw)
        self.assertFalse(view['cleanup_pending'])

    def test_version_three_migration_requires_explicit_ack_and_does_not_backfill(self):
        from workbench.storage.database_schema import ensure_schema
        self.entry()
        # Build a structurally valid old-v3 database in this disposable copy.
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('ALTER TABLE execution_domains DROP COLUMN recovery_operation_id')
            db.execute('ALTER TABLE execution_domains DROP COLUMN fresh_required')
            db.execute('DROP TABLE execution_session_quarantine')
            db.execute('DROP TABLE execution_recovery_operations')
            db.execute('DROP TABLE collab_deadline_final')
            db.execute('DROP TABLE collab_deadline_receipts')
            db.execute('DROP TABLE collab_deadline_questions')
            db.execute('PRAGMA user_version=3')
        with self.assertRaisesRegex(RuntimeError,'old writers'):
            ensure_schema(self.db)
        backup=ensure_schema(self.db,allow_legacy=True)
        self.assertIn('.pre-v5-',backup.name)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],5)
            self.assertEqual(db.execute('SELECT count(*) FROM collab_deadline_questions').fetchone()[0],0)
        self.assertIsNone(self.service.store.view('job','room')['deadline'])

    def test_migration_rejects_existing_malformed_a4_table(self):
        from workbench.storage.database_schema import ensure_schema
        self.entry()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('DROP TABLE collab_deadline_final')
            db.execute('DROP TABLE collab_deadline_receipts')
            db.execute('DROP TABLE collab_deadline_questions')
            db.execute('CREATE TABLE collab_deadline_questions(job_id TEXT PRIMARY KEY)')
            db.execute('PRAGMA user_version=3')
        with self.assertRaisesRegex(RuntimeError,'A4 deadline schema'):
            ensure_schema(self.db,allow_legacy=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],3)

    def test_readable_deadline_survives_http_and_untrusted_origin_is_rejected(self):
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from http.client import HTTPConnection
        from threading import Thread
        from workbench.collaboration.collaboration_http import handle_action_request
        self.entry()
        test=self
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                handle_action_request(self,test.service.store,'a4-test-token')
            def send_json(self,status,data):
                raw=json.dumps(data).encode()
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def post(body,token='a4-test-token'):
            conn=HTTPConnection('127.0.0.1',server.server_port,timeout=5)
            try:
                conn.request('POST','/api/collaboration/action',json.dumps(body),{
                    'Host':f'127.0.0.1:{server.server_port}',
                    'Origin':f'http://127.0.0.1:{server.server_port}',
                    'X-Capability-Token':token})
                response=conn.getresponse()
                return response.status,json.loads(response.read())
            finally:conn.close()
        common=dict(job_id='job',conversation_id='room',action='answer',
                    operation_id='http',content='Reviewer A',question_generation='entry')
        self.assertEqual(post(common,token='wrong')[0],403)
        self.now=179999
        status,reply=post(common)
        self.assertEqual(status,200)
        self.assertEqual(reply['task']['deadline']['decision'],'answered')
        self.assertEqual(post(common)[1]['changed'],False)
        self.assertEqual(post(dict(common,question_generation='wrong'))[0],400)

    def test_historical_answer_without_generation_is_rejected_on_new_cards(self):
        self.entry()
        with self.assertRaisesRegex(ValueError,'question_generation'):
            self.service.store.operate('job','room','a','answer','Should not apply')
        self.assertEqual(self.service.store.snapshot('job')['phase'],'waiting_user')


    def test_plan_b_post_commit_observation_does_not_extend_fixed_deadline(self):
        # Plan B explicitly starts from the timestamp stored by the server in
        # the issuing transaction, not physical SQLite first visibility.
        times = iter((0, 1000))
        self.service.store.deadline_clock = lambda: next(times)
        view = self.entry()
        self.assertEqual(view['deadline']['issued_ms'], 0)
        self.assertEqual(view['deadline']['issued_upper_ms'], 1000)
        self.assertEqual(view['deadline']['deadline_ms'], 180000)
        self.assertEqual(view['deadline']['deadline_policy'], 'server_persisted_issue_v1')
        self.service.store.deadline_clock = lambda: self.now
        self.now = 179999
        self.assertIsNone(self.service.store.process_deadline('job'))
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')

    def test_receipt_after_fixed_deadline_is_not_authorized(self):
        times = iter((0, 1000))
        self.service.store.deadline_clock = lambda: next(times)
        self.entry()
        self.service.store.deadline_clock = lambda: self.now
        self.now = 180100  # After the one authoritative deadline.
        self.assertTrue(self.answer())
        v = self.service.store.view('job', 'room')
        self.assertEqual(v['deadline']['receipts'][0]['timing'], 'late')
        self.assertEqual(v['deadline']['decision'], 'expired')
        self.assertEqual(v['state']['phase'], 'quiescing')
        self.assertNotIn('resume_owner', [e['kind'] for e in self.service.store.view('job', 'room')['events']])

    def test_publication_confirmation_loss_does_not_renew_window_on_restart(self):
        with patch.object(self.service.store, 'confirm_deadline_publication', return_value=False):
            self.entry()
        v = self.service.store.view('job', 'room')
        self.assertIsNone(v['deadline']['issued_upper_ms'])
        self.now = 179999
        self.assertIn('job', self.service.store.due_deadline_jobs())
        self.assertIsNone(self.service.store.process_deadline('job'))
        v = self.service.store.view('job', 'room')
        self.assertEqual(v['deadline']['issued_upper_ms'], 179999)
        self.assertEqual(v['deadline']['deadline_ms'], 180000)
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')

    def test_restarted_without_issuance_observation_expires_at_original_cutoff(self):
        with patch.object(self.service.store, 'confirm_deadline_publication', return_value=False):
            self.entry()
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['deadline']['deadline_ms'], 180000)
        self.assertEqual(view['deadline']['issued_upper_ms'], 180000)
        self.assertIsNone(self.service.store.process_deadline('job'))

    def test_answer_before_deadline_but_confirmed_at_deadline_is_unproven(self):
        self.entry()
        times = iter((179999, 180000, 180000))
        self.service.store.deadline_clock = lambda: next(times)
        self.assertTrue(self.answer('boundary','submitted before confirmation'))
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertEqual(view['deadline']['decision'], 'expired')
        self.assertEqual(view['state']['phase'], 'quiescing')
        self.assertEqual(view['deadline']['final_snapshot']['receipts'][0]['answer'],
                         'submitted before confirmation')
        self.assertFalse(any(e['kind'] == 'resume_owner' for e in view['events']))

    def test_no_read_after_publication_restarts_the_180_seconds(self):
        self.entry()
        self.now = 90000
        for _ in range(5):
            self.assertEqual(self.service.store.view('job','room')['deadline']['deadline_ms'], 180000)
        self.service.store.interrupt_running()
        self.assertEqual(self.service.store.view('job','room')['deadline']['deadline_ms'], 180000)
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')

    def test_clock_reversal_is_persisted_and_never_authorizes_on_time(self):
        times = iter((100, 90))
        self.service.store.deadline_clock = lambda: next(times)
        self.entry()
        v = self.service.store.view('job', 'room')
        self.assertTrue(v['deadline']['clock_untrusted'])
        self.assertIsNone(v['deadline']['issued_upper_ms'])
        self.service.store.deadline_clock = lambda: self.now
        self.now = 101
        self.assertIsNone(self.service.store.process_deadline('job'))
        self.assertEqual(self.service.store.view('job', 'room')['deadline']['issued_upper_ms'], 101)
        self.now = 200
        self.assertTrue(self.answer())
        v = self.service.store.view('job', 'room')
        self.assertEqual(v['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertEqual(v['state']['phase'], 'waiting_user')
        self.now = 180101
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        self.assertIn('时钟回拨', self.service.store.snapshot('job')['reason'])

    def test_pub_confirmation_is_persisted_for_owner_result_path(self):
        # New owner-produced questions use the owner's original call ID.
        item = payload()
        item.update(status='continue_work', questions=[])
        item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='brief', agent_id='codex', instruction='After clarification', depends_on=[])])
        self.service.register_entry('job', 'room', 'codex', 'Original', item, 'Controlled entry')
        self.service.store.reserve_attempt('job', 'owner-next', 'codex', 'owner',
                                            'Ask reviewer to clarify')
        reply = payload()
        reply.pop('plan')
        reply.update(status='waiting_user', questions=['Who reviews?'])
        accepted = self.service.store.accept_result('job', 'owner-next', 'Owner asks', reply)
        self.assertEqual(accepted.disposition, 'accepted')
        v = self.service.store.view('job', 'room')
        self.assertEqual(v['deadline']['generation'], 'owner-next')
        self.assertEqual(v['deadline']['issued_upper_ms'], self.now)
        self.assertEqual(v['deadline']['deadline_ms'], self.now + 180000)

    def test_receipt_before_persisted_issue_marks_clock_untrusted(self):
        self.now = 1000
        self.entry()
        self.now = 500
        self.assertTrue(self.answer('rewound', 'Keep this answer'))
        view = self.service.store.view('job', 'room')
        self.assertTrue(view['deadline']['clock_untrusted'])
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertEqual(view['state']['phase'], 'waiting_user')
        self.assertEqual(view['deadline']['deadline_ms'], 181000)
        self.assertFalse(any(e['kind'] == 'resume_owner' for e in view['events']))
        self.now = 1100
        self.answer('recovered-clock', 'A later answer')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')
        self.now = 181000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        self.assertIn('时钟回拨', self.service.store.snapshot('job')['reason'])

    def test_receipt_before_publication_observation_retains_rollback_after_recovery(self):
        times = iter((1000, 2000))
        self.service.store.deadline_clock = lambda: next(times)
        self.entry()
        # The clock recovers between receipt persistence and confirmation.
        times = iter((1500, 2100, 2100))
        self.service.store.deadline_clock = lambda: next(times)
        self.assertTrue(self.answer('between-times', 'Preserve original text'))
        view = self.service.store.view('job', 'room')
        self.assertTrue(view['deadline']['clock_untrusted'])
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertEqual(view['state']['phase'], 'waiting_user')
        self.assertEqual(view['deadline']['receipts'][0]['answer'], 'Preserve original text')

    def test_receipt_confirmation_rollback_persists_across_reopen(self):
        self.entry()
        times = iter((100, 90, 110))
        self.service.store.deadline_clock = lambda: next(times)
        self.assertTrue(self.answer('cross-rewind', 'Persist anomalous answer'))
        reopened = self.service.store.__class__(self.db, deadline_enabled=True,
                                                 deadline_clock=lambda: 120)
        view = reopened.view('job', 'room')
        self.assertTrue(view['deadline']['clock_untrusted'])
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertIsNone(reopened.process_deadline('job'))
        self.assertEqual(reopened.snapshot('job')['phase'], 'waiting_user')

    def test_budget_blocked_receipt_cannot_resume_after_known_clock_rollback(self):
        self.entry()
        with self.service.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id='job'")
        self.now = 100
        self.assertTrue(self.answer('before-rewind', 'Previously timely'))
        self.assertEqual(self.service.store.process_deadline('job'), 'budget_blocked')
        self.now = 90
        self.service.store.operate('job', 'room', 'raise-budget', 'set_limit', round_limit=3)
        self.assertIsNone(self.service.store.process_deadline('job'))
        view = self.service.store.view('job', 'room')
        self.assertTrue(view['deadline']['clock_untrusted'])
        self.assertEqual(view['deadline']['decision'], 'pending')
        self.assertFalse(any(e['kind'] == 'resume_owner' for e in view['events']))


    def test_receipt_post_commit_crash_is_recovered_before_deadline(self):
        # Simulate a crash after the answer and user update are committed,
        # but before the post-commit receipt observation is saved.
        self.entry()
        self.now = 100
        with patch.object(production_deadline, 'observe_receipt',
                          side_effect=RuntimeError('simulated process crash')):
            with self.assertRaisesRegex(RuntimeError, 'simulated process crash'):
                self.answer('crashed', 'Recovered answer')
        with self.service.store.transaction() as db:
            r = db.execute("SELECT upper_ms,timing FROM collab_deadline_receipts WHERE operation_id='crashed'").fetchone()
            self.assertIsNone(r['upper_ms'])
            self.assertEqual(r['timing'], 'unproven')
            self.assertEqual(db.execute("SELECT count(*) FROM collab_user_updates WHERE operation_id='crashed'").fetchone()[0], 1)
        self.assertIn('job', self.service.store.due_deadline_jobs())
        # Reopen the same database through a distinct service instance.
        # Its scanner can only use a new observed upper bound.
        self.now = 150
        restarted = CollaborationService(self.db,lambda *_a,**_kw:('failed','unused'),
                                         lambda job: True,deadline_enabled=True,
                                         deadline_clock=lambda: self.now)
        self.assertEqual(restarted.store.process_deadline('job'), 'answered')
        view = restarted.store.view('job', 'room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'on_time')
        self.assertEqual(view['deadline']['receipts'][0]['upper_ms'], 150)
        self.assertEqual(view['state']['phase'], 'working')
        self.assertEqual(view['updates'][0]['content'], 'Recovered answer')
        self.assertEqual(restarted.store.process_deadline('job'), None)
        self.assertEqual([e['kind'] for e in view['events']].count('resume_owner'), 1)

    def test_receipt_post_commit_crash_after_deadline_is_retained_not_replayed(self):
        self.entry()
        self.now = 179999
        with patch.object(production_deadline, 'observe_receipt',
                          side_effect=RuntimeError('crash between receipt transactions')):
            with self.assertRaisesRegex(RuntimeError, 'crash between receipt transactions'):
                self.answer('cross-crash', 'Potentially timely')
        self.now = 180001
        self.assertIn('job', self.service.store.due_deadline_jobs())
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'unproven')
        self.assertEqual(view['deadline']['receipts'][0]['upper_ms'], 180001)
        self.assertEqual(view['deadline']['final_snapshot']['receipts'][0]['answer'], 'Potentially timely')
        self.assertIn('已保存1条准时性未获证实的答复', view['state']['reason'])
        self.assertFalse(any(e['kind'] == 'resume_owner' for e in view['events']))
        self.assertEqual(len(view['updates']), 1)
        self.assertEqual(self.service.store.process_deadline('job'), None)

    def test_proven_timely_answer_with_no_budget_does_not_resume_or_expire(self):
        self.entry()
        with self.service.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id='job'")
        self.now = 100
        self.assertTrue(self.answer('budget', 'Preserve this timely answer'))
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'on_time')
        self.assertEqual(view['deadline']['decision'], 'pending')
        self.assertEqual(view['state']['phase'], 'waiting_user')
        self.assertIn('预算不足', view['state']['reason'])
        self.assertFalse(any(e['kind'] == 'resume_owner' for e in view['events']))
        self.now = 179999
        self.assertEqual(self.service.store.process_deadline('job'), 'budget_blocked')
        self.assertEqual(self.service.store.view('job', 'room')['deadline']['decision'], 'pending')
        # Raising the budget must use the SAME stored reply exactly once.
        self.service.store.operate('job','room','raise-limit','set_limit',round_limit=3)
        self.assertEqual(self.service.store.process_deadline('job'), 'answered')
        view = self.service.store.view('job','room')
        self.assertEqual(view['deadline']['decision'], 'answered')
        self.assertEqual(view['state']['phase'], 'working')
        self.assertEqual([e['kind'] for e in view['events']].count('resume_owner'), 1)
        self.assertEqual(len(view['deadline']['receipts']), 1)
        self.assertEqual(view['state']['used'], 2)

    def test_non_owner_final_responder_requires_two_continuation_rounds(self):
        item = payload()
        item.update(status='waiting_user', questions=['Which reviewer?'])
        item['plan'] = dict(owner_id='codex',final_responder_id='deepseek-harness',tasks=[
            dict(task_id='brief',agent_id='codex',instruction='Work later',depends_on=[])])
        self.service.register_entry('job','room','codex','Original',item,'Controlled entry')
        with self.service.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET used=19,round_limit=20 WHERE job_id='job'")
        self.now = 100
        self.assertTrue(self.answer('budget-two','Save this answer'))
        view = self.service.store.view('job','room')
        self.assertEqual(view['deadline']['decision'], 'pending')
        self.assertIn('预算不足', view['state']['reason'])
        self.service.store.operate('job','room','raise-limit','set_limit',round_limit=21)
        self.assertEqual(self.service.store.process_deadline('job'), 'answered')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'working')


    def test_budget_blocked_timely_reply_at_deadline_finalizes_truthfully(self):
        self.entry()
        with self.service.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET used=2,round_limit=2 WHERE job_id='job'")
        self.now = 100
        self.assertTrue(self.answer('no-capacity', 'Already submitted'))
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')
        self.now = 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        view = self.service.store.view('job','room')
        self.assertEqual(view['deadline']['receipts'][0]['timing'], 'on_time')
        self.assertIn('已收到可证明准时的答复',view['state']['reason'])
        self.assertEqual(view['deadline']['final_snapshot']['receipts'][0]['answer'], 'Already submitted')
        self.service.drive('job')
        completed = self.service.store.view('job','room')
        self.assertEqual(completed['state']['phase'], 'completed')
        self.assertIn('已记录准时答复，但预算不足',completed['state']['final_text'])
        self.assertNotIn('未得到足以证明截止前',completed['state']['final_text'])
        self.assertEqual(self.invocations, [])



if __name__=='__main__':
    unittest.main()
