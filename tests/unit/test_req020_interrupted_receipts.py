"""A41: a completed process is not an accepted result or a live sender."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from workbench.collaboration import attempt_identity, member_scope
from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.collaboration.collaboration_entry import parse_entry_response
from workbench.storage import web_store
from tests.unit.test_a8_reception_boundaries import envelope, reply
from workbench.prompts.routing import resolve_message_recipients


class InterruptedReceipts(unittest.TestCase):
    def tracked(self, db, call, agent, mid, run, *, entry_mode=False):
        attempt = attempt_identity.attempt_for_call(db, self.job, call)
        attempt_identity.bind_run(db, self.job, call, mid, run)
        db.execute("""INSERT INTO execution_domains(agent_id,conversation_id,fence) VALUES (?,'room',1)
            ON CONFLICT(agent_id,conversation_id) DO UPDATE SET fence=fence+1""", (agent,))
        fence = db.execute("SELECT fence FROM execution_domains WHERE agent_id=?", (agent,)).fetchone()[0]
        token = dict(version=1, job_id=self.job, call_id=call, message_id=mid, run_id=run,
                     instance_id='previous', database_identity=list(attempt_identity.database_identity(db)),
                     attempt_semantic_version=1, logical_task_key=attempt['logical_task_key'],
                     target_attempt=1, planning_entry=call == 'entry', fence=fence,
                     exit_evidence='confirmed', outcome='completed', pid=mid+100,
                     created_filetime=456, resume='succeeded')
        snapshot = dict(collaboration_startup=token, member_role='entry' if entry_mode else attempt['role'],
                        execution_identity=dict(fence=fence, exit_evidence='confirmed', outcome='completed'))
        db.execute("""INSERT INTO execution_runs
            (run_id,agent_id,conversation_id,source_kind,source_job_id,source_call_id,source_message_id,
             instance_id,config_snapshot,state,exit_confirmed)
            VALUES (?,?,'room','collaboration',?,?,?,'previous',?,'completed',1)""",
                   (run, agent, self.job, call, mid, json.dumps(snapshot)))
        attempt_identity.record_evidence(db, self.job, call, stage='exit:confirmed',
                                         source='execution_tracking', classification='completed')

    def setup_job(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'fixture.db'
        self.job = 'entry-2'

    def record_entry(self, content, payload, raw):
        recipients, prompts = resolve_message_recipients(content.strip())
        entry, = recipients
        with self.store.transaction() as db:
            agents = ['codex', 'grok', 'deepseek-harness']
            current = dict(members=agents, collaboration=agents, revision='rev', project_files='read',
                           files={a: 'read' for a in agents}, generations={a: 'test' for a in agents})
            request = dict(request_id='request-00000001', content=content, conversation_id='room',
                           recipients=recipients, collaboration_scope=agents, member_revision='rev',
                           room_mode='read', room_revision=1)
            audience = member_scope.request_scope(current, request)
            member_scope.prepare(db, 'room', request, audience, current)
            db.executemany("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('room',?,?,?,'now',?)""", [
                    ('user',entry,content.strip(),'completed'), (entry,'user',raw,'pending')])
            attempt_identity.register_entry_attempt(db, 2, entry, 'room', prompts[entry])
            member_scope.record(db, 'room', request, audience, 1, {entry:2}, True)
            self.tracked(db, 'entry', entry, 2, 'entry-run')
            db.execute("UPDATE workbench_messages SET status='completed' WHERE id=2")
            db.execute("INSERT INTO collaboration_entry_results VALUES (2,'room',?)", (json.dumps(payload),))
        return entry, prompts[entry], audience.registry()

    def reserve(self, role='collaborator', content='@Codex 读取一次', *, single=False):
        self.setup_job()
        store = self.store = ActionStore(self.path, finalize_message=web_store.finalize_message)
        job = self.job
        plan = dict(owner_id='codex', final_responder_id='grok', tasks=[
            dict(task_id='read-d', agent_id='codex', instruction='read', depends_on=[]),
            dict(task_id='use', agent_id='codex', instruction='use', depends_on=['read-d'])])
        if single:
            plan['tasks'] = plan['tasks'][:1]
        payload = dict(status='continue_work', plan=plan)
        entry, request, _ = self.record_entry(content, payload, 'plan')
        with store.transaction() as db:
            db.execute("INSERT INTO collab_calls VALUES (?,'entry',?,'entry','completed','plan',?)",
                       (job, entry, json.dumps(payload)))
        store.create(job, request, plan)
        store.initialize(job)
        store.bind(job, 'room')
        if role == 'final':
            store.prepare_final(job, 'budget')
        agent = 'grok' if role == 'final' else 'codex'
        store.reserve_attempt(job, 'call', agent, role, 'read',
                              task_id='read-d' if role == 'collaborator' else None)
        with store.transaction() as db:
            db.execute("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('room',?,'user','private unaccepted answer','later','pending')""", (agent,))
            attempt_identity.bind_message(db, job, 'call', 3)
            self.tracked(db, 'call', agent, 3, 'run')

    def interrupt_after_answer(self, stop, *, owner='codex', final='grok', direct=False,
                               again=False, blocked=False, append=False):
        """Drive actual registration and acceptance up to the specified exit."""
        self.setup_job()
        calls = []

        class Interrupted(BaseException):
            pass

        def invoke(job, agent, role, prompt, *, call_id, entry_mode=False):
            calls.append((agent, role, entry_mode))
            with self.store.transaction() as db:
                mid = db.execute("""INSERT INTO workbench_messages
                    (conversation_id,sender_id,recipient_id,content,created_at,status)
                    VALUES ('room',?,'user','','later','pending')""", (agent,)).lastrowid
                attempt_identity.bind_message(db, job, call_id, mid)
                self.tracked(db, call_id, agent, mid, f'run-{mid}', entry_mode=entry_mode)
            if len(calls) == stop:
                raise Interrupted()
            answer = reply()
            if entry_mode and again and len(calls) == 1:
                answer = reply('waiting_user', questions=['再次补充'])
            elif entry_mode and direct:
                answer = reply(plan=dict(owner_id=owner, final_responder_id=final, tasks=[]))
                answer['handoff']['evidence'] = '仅交流'
            elif entry_mode or (role == 'owner' and append):
                task = dict(task_id='first' if entry_mode else 'extra', agent_id=owner,
                            instruction='read' if entry_mode else 'verify calculations', depends_on=[])
                answer = reply('continue_work', plan=dict(owner_id=owner, final_responder_id=final,
                                                          tasks=[task]))
            return InvocationResult('completed', envelope(answer), True, mid)

        service = CollaborationService(self.path, invoke, lambda *args: None,
                                       finalize_message=web_store.finalize_message)
        self.store = service.store
        payload = reply('blocked', blocked_reason='missing') if blocked else reply('waiting_user', questions=['谁负责'])
        raw = envelope(payload)
        recipient, request, registry = self.record_entry('中文补充，@OpenAI 请安排', payload, raw)
        service.registry_for_job = lambda job: registry
        service.register_entry(self.job, 'room', recipient, request, parse_entry_response(raw, registry)[1],
                               raw, entry_message_id=2)
        if append:
            self.store.operate(self.job, 'room', 'append', 'append', '补充一项')
        self.store.operate(self.job, 'room', 'answer', 'answer', '继续')
        with self.assertRaises(Interrupted):
            service.drive(self.job)
            if again:
                self.store.operate(self.job, 'room', 'more', 'answer', '再补充')
                service.drive(self.job)
        self.assertEqual(len(calls), stop)
        self.assertEqual(self.snapshot()['workbench_messages'][-1][-1], 'pending')
        return service, calls

    def test_clarification_and_reassignment_reopen_without_redispatch(self):
        for stop, options in [(1, {}), (1, dict(blocked=True, append=True)), (2, dict(again=True)),
                              (3, dict(again=True)), (2, dict(owner='grok')), (2, {}),
                              (3, {}), (4, {}), (2, dict(direct=True)), (4, dict(append=True))]:
            with self.subTest(stop=stop, options=options):
                service, calls = self.interrupt_after_answer(stop, **options)
                self.store.interrupt_running()
                after = self.snapshot()
                self.assertEqual(after['workbench_messages'][-1][-1], 'failed')
                self.store.interrupt_running()
                service.drive(self.job)
                self.assertEqual(len(calls), stop)
                self.assertEqual(self.snapshot(), after)

    def test_unverified_clarification_keeps_its_hold(self):
        for mutation in (
            "UPDATE collab_calls SET agent_id='grok' WHERE role='owner'",
            "UPDATE collab_calls SET payload=json_set(payload,'$.status','invalid') WHERE role='owner'",
            "UPDATE workbench_messages SET sender_id='grok' WHERE id=3",
            "UPDATE collab_calls SET payload=json_set(payload,'$.plan.final_responder_id','codex') WHERE role='owner'",
            "UPDATE collab_calls SET payload=json_set(payload,'$.plan.tasks[0].instruction','changed') WHERE role='entry'",
            "DELETE FROM collab_attempt_evidence WHERE source='collaboration_replan'",
            "UPDATE execution_runs SET exit_confirmed=0 WHERE source_message_id=3",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.member_role','owner') WHERE source_message_id=3",
        ):
            with self.subTest(mutation=mutation):
                self.interrupt_after_answer(2)
                with self.store.transaction() as db:
                    self.assertEqual(db.execute(mutation).rowcount, 1)
                self.store.interrupt_running()
                self.assertEqual(self.snapshot()['workbench_messages'][-1][-1], 'pending')

    def test_invalid_owner_keys_do_not_abort_startup(self):
        for bad in ('[]', 'null', '["clarify",{}]', '["clarify",0]', '["clarify",{"tasks":[],"tasks":[]}]'):
            with self.subTest(key=bad):
                self.interrupt_after_answer(1)
                with self.store.transaction() as db:
                    db.execute("UPDATE collab_attempts SET logical_task_key=? WHERE role='owner'", (bad,))
                self.store.interrupt_running()
                self.assertEqual(self.snapshot()['workbench_messages'][-1][-1], 'pending')

    def snapshot(self):
        with self.store.transaction() as db:
            return {table: [tuple(row) for row in db.execute('SELECT * FROM '+table+' ORDER BY rowid')]
                    for table in ('workbench_messages','collab_calls','collab_lifecycle','collab_tasks',
                                  'collab_attempts','collab_attempt_evidence','shared_requests',
                                  'execution_runs','execution_domains')}

    def test_reopen_preserves_results_and_late_receipts_are_inert(self):
        for role in ('collaborator', 'owner', 'final'):
            with self.subTest(role=role):
                self.reserve(role)
                before = self.snapshot()
                self.store.interrupt_running()
                after = self.snapshot()
                self.assertEqual(after['collab_lifecycle'][0][1], 'interrupted')
                self.assertEqual(after['collab_calls'][-1][4], 'interrupted')
                self.assertEqual(after['workbench_messages'][:2], before['workbench_messages'][:2])
                self.assertEqual(after['workbench_messages'][2][-1], 'failed')
                self.assertNotIn('private', after['workbench_messages'][2][4])
                for key in ('execution_domains','execution_runs','shared_requests','collab_attempts','collab_attempt_evidence'):
                    self.assertEqual(after[key], before[key])
                if role == 'collaborator':
                    self.assertEqual([t[6] for t in after['collab_tasks']], ['cancelled','pending'])
                with self.store.transaction() as db:
                    messages = [dict(row) for row in db.execute('SELECT * FROM workbench_messages ORDER BY id')]
                    web_store.protect_history(db, messages)
                    self.assertNotIn('private', str(messages))
                    self.assertIn('核对', messages[2]['content'])
                restarted = ActionStore(self.path, finalize_message=web_store.finalize_message)
                restarted.interrupt_running()
                for text, expected in [('', 'duplicate'), ('private unaccepted answer', 'rejected')]:
                    receipt = restarted.accept_result(self.job, 'call', text, message_id=3)
                    self.assertEqual(receipt.disposition, expected)
                self.assertEqual(self.snapshot(), after)

    def test_previous_interrupted_record(self):
        self.reserve()
        with self.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET phase='interrupted'")
            db.execute("UPDATE collab_calls SET state='interrupted' WHERE call_id='call'")
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE state='running'")
        self.store.interrupt_running()
        self.assertEqual(self.snapshot()['workbench_messages'][2][-1], 'failed')

    def test_first_mention_can_differ_from_owner_and_later_fence(self):
        for text in ['中文需求，@Grok 请安排 @Codex 协作', ' @OpenAI 中文。 ', '@DeepSeek Harness 检查']:
            with self.subTest(text=text):
                self.reserve(content=text)
                with self.store.transaction() as db:
                    db.execute('UPDATE execution_domains SET fence=fence+2')
                    attempt_identity.record_evidence(db, self.job, 'call', stage='exit:unknown',
                                                     source='execution_tracking', classification='quiescing')
                self.store.interrupt_running()
                self.assertEqual(self.snapshot()['workbench_messages'][2][-1], 'failed')

    def test_unreadable_audience_keeps_history_protected(self):
        from functools import partial
        from workbench.collaboration import project_specs
        from workbench.desktop.focus import include_reply
        from workbench.prompts.context import build_agent_prompt

        self.reserve()
        connect = partial(web_store.connect_workbench, DB_PATH=self.path)
        opened = partial(web_store.open_database, DB_PATH=self.path)
        text = '分工已确认\n```agent-collaboration\n{"note":"hidden-block"}\n```'
        with self.store.transaction() as db:
            db.execute("UPDATE workbench_messages SET content=? WHERE id=2", (text,))
            db.execute("UPDATE shared_requests SET audience=CAST(X'80' AS TEXT)")
        with self.subTest(view='job'), self.store.transaction() as db:
            self.assertTrue(project_specs.managed_job(db, self.job))
            self.assertEqual(project_specs.managed_messages(db, [2]), ({2}, set()))
        with self.subTest(view='history'):
            rows = web_store.fetch_messages('room', 10, open_database=opened)
            self.assertEqual(next(m['content'] for m in rows if m['id'] == 2), '分工已确认')
            self.assertNotIn('hidden-block', str(rows))
        with self.subTest(view='notification'):
            focused = []
            include_reply(focused, connect, dict(conversation='room', target=2))
            self.assertEqual(focused[0]['content'], '分工已确认')
            self.assertNotIn('hidden-block', str(focused))
        with self.subTest(view='next member'):
            prompt = build_agent_prompt('room', 'grok', 4, 'new question', self.path.parent,
                                        open_database=opened, max_messages=10, max_message_chars=500,
                                        include_project=False, include_bridge=False)
            self.assertIn('new question', prompt)
            self.assertNotIn('分工已确认', prompt)
            self.assertNotIn('hidden-block', prompt)
        with self.store.transaction() as db:
            self.assertEqual(db.execute('SELECT content FROM workbench_messages WHERE id=2').fetchone()[0], text)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workbench_messages').fetchone()[0], 3)

    def test_preview_requires_a_decodable_text_grant(self):
        from workbench.collaboration import project_specs

        self.reserve()
        no_files = json.dumps(dict(room_mode='none', project_specs=False, files_mode='none'))
        with self.store.transaction() as db:
            for value, expected in [(no_files, ({2}, {2})), (no_files.encode(), ({2}, set())),
                                    ('{', ({2}, set())), ('{"room_mode":null}', (set(), set()))]:
                with self.subTest(value=value):
                    db.execute('UPDATE shared_requests SET audience=?', (value,))
                    self.assertEqual(project_specs.managed_messages(db, [2]), expected)
                    self.assertEqual(project_specs.managed_job(db, self.job), bool(expected[0]))

    def test_uncertain_or_unmanaged_message_keeps_its_hold(self):
        for mutation in (
            "UPDATE execution_runs SET state='running' WHERE run_id='run'",
            "UPDATE execution_domains SET fence=0",
            "UPDATE execution_domains SET fence='bad'",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.execution_identity.fence',7) WHERE run_id='run'",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.execution_identity.exit_evidence','unknown')",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.execution_identity',0)",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.agent_id','grok')",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.target_attempt',json('true'))",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.recovery_result.dispatch_allowed',0)",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.call_id','wrong') WHERE stage='exit:confirmed'",
            "DELETE FROM collab_attempt_evidence WHERE logical_task_key!='[\"entry\"]'",
            "UPDATE collab_attempt_evidence SET source='other'",
            "UPDATE collab_attempt_evidence SET classification='unknown'",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.exit_evidence','unknown')",
            "UPDATE shared_requests SET audience=CAST(X'80' AS TEXT)",
            "UPDATE shared_requests SET audience=json_remove(audience,'$.generations')",
            "UPDATE shared_requests SET audience=json_remove(audience,'$.room_revision')",
            "UPDATE shared_requests SET receipt=json_set(receipt,'$.user_message_id',3)",
            "UPDATE shared_requests SET receipt=json_set(receipt,'$.recipients',json_array('grok'))",
            """UPDATE shared_requests SET receipt=json_set(receipt,'$.assistant_message_ids',
               json_object('grok',2),'$.recipients',json_array('grok'))""",
            "UPDATE workbench_messages SET sender_id='grok' WHERE id=2",
            "UPDATE workbench_messages SET conversation_id='wrong' WHERE id=2",
            "UPDATE workbench_messages SET recipient_id='grok' WHERE id=1",
            "DELETE FROM workbench_messages WHERE id=2",
            "UPDATE collab_jobs SET request='changed'",
            "UPDATE collaboration_entry_results SET payload_json=json_set(payload_json,'$.plan.owner_id','grok')",
            "UPDATE collaboration_entry_results SET payload_json=json_set(payload_json,'$.plan.tasks[0].agent_id','grok')",
            "UPDATE collab_calls SET payload=json_set(payload,'$.plan.final_responder_id','codex') WHERE call_id='entry'",
            """INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_job_id,
               source_call_id,source_message_id,instance_id,config_snapshot,state,exit_confirmed)
               VALUES ('duplicate','codex','room','collaboration','entry-2','entry',4,'other','{}','completed',1)""",
            "UPDATE collab_jobs SET plan=json_set(plan,'$.tasks[0].agent_id','grok')",
            "UPDATE collab_jobs SET plan='[]'",
            "UPDATE collab_jobs SET plan=json_set(plan,'$.owner_id','grok')",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.run_id','wrong')",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',7)",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.identity_verified',1)",
            "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.target_attempt',json('true'))",
            "UPDATE collab_attempt_evidence SET details_json=CAST(X'80' AS TEXT)",
            "UPDATE execution_runs SET config_snapshot=CAST(X'80' AS TEXT) WHERE run_id='run'",
            "UPDATE collab_tasks SET instruction='conflict' WHERE task_id='read-d'",
            "UPDATE collab_attempts SET instruction='wrong' WHERE call_id='call'",
            "UPDATE collab_tasks SET state='completed',result='accepted' WHERE task_id='read-d'",
            "UPDATE execution_runs SET exit_confirmed=0 WHERE run_id='run'",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.exit_evidence','unknown')",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.collaboration_startup.database_identity',0)",
            "UPDATE execution_runs SET config_snapshot='bad json'",
            "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,'$.recovery_result',0)",
            "UPDATE execution_runs SET source_kind='workbench'",
            "UPDATE execution_domains SET state='running', owner_run_id='run', instance_id='previous'",
            "UPDATE workbench_messages SET conversation_id='wrong' WHERE id=3",
            "UPDATE collab_bindings SET conversation_id='wrong'",
            "UPDATE collab_calls SET role='owner'",
            "UPDATE collab_attempts SET logical_task_key='[]' WHERE call_id='call'",
            "UPDATE shared_requests SET audience='{}'",
            "UPDATE shared_requests SET room='other'",
            "UPDATE shared_requests SET audience=json_set(audience,'$.room_mode',null)",
            "UPDATE shared_requests SET receipt=json_set(receipt,'$.assistant_message_ids.codex',77)",
            "UPDATE shared_requests SET receipt='{broken'",
            "UPDATE shared_requests SET audience=json_set(audience,'$.members',json('[]'))",
            "ALTER TABLE shared_requests RENAME COLUMN room TO old_room",
            "DELETE FROM shared_requests",
            "DROP TABLE shared_requests",
            """INSERT INTO execution_recovery_operations VALUES
               ('closed','run',4,3,'entry-2','call','previous',1,1,'{}','{}','now')""",
            """INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_job_id,
               source_call_id,source_message_id,instance_id,config_snapshot,state,exit_confirmed)
               VALUES ('other','codex','room','collaboration','entry-2','call',4,'other','{}','completed',1)""",
        ):
            with self.subTest(mutation=mutation):
                self.reserve()
                with self.store.transaction() as db:
                    db.execute(mutation)
                self.store.interrupt_running()
                with self.store.transaction() as db:
                    self.assertEqual(tuple(db.execute('SELECT status,content FROM workbench_messages WHERE id=3').fetchone()),
                                     ('pending', 'private unaccepted answer'))

    def test_terminal_messages_are_immutable(self):
        for state in ('completed','failed','cancelled'):
            with self.subTest(state=state):
                self.reserve()
                with self.store.transaction() as db:
                    db.execute("UPDATE workbench_messages SET status=?,content='established' WHERE id=3", (state,))
                prior = self.snapshot()['workbench_messages']
                self.store.interrupt_running()
                self.assertEqual(self.snapshot()['workbench_messages'], prior)

    def test_failed_close_rolls_back_interruption(self):
        self.reserve()
        with self.store.transaction() as db:
            db.execute("""CREATE TRIGGER fail_close BEFORE UPDATE ON workbench_messages
                          BEGIN SELECT RAISE(ABORT,'synthetic failure'); END""")
        prior = self.snapshot()
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'synthetic failure'):
            self.store.interrupt_running()
        self.assertEqual(self.snapshot(), prior)

    def prepare_review(self):
        from contextlib import nullcontext
        from types import SimpleNamespace
        from workbench.collaboration import correction, review_results as review

        self.reserve(single=True)
        # Hold the authority constant here. The live pipe tests cover permission changes.
        authority = SimpleNamespace(hold=lambda: nullcontext(True), permits=lambda db, attempt: True)
        common = dict(version=1, review_final=True, scope='test', provided=[],
                      review_mode='none', files_unknown=False, files=[])
        with self.store.transaction() as db:
            db.execute("""CREATE TABLE collab_project_specs (
                job_id TEXT NOT NULL, call_id TEXT NOT NULL, run_id TEXT UNIQUE NOT NULL,
                fact TEXT NOT NULL, PRIMARY KEY(job_id,call_id))""")
            db.execute("INSERT INTO collab_project_specs VALUES (?,'call','run',?)",
                       (self.job, json.dumps(dict(common, review_kind='candidate'))))
            db.execute("UPDATE workbench_messages SET content='' WHERE id=3")

        claim = review.Review(authority, 'candidate', 'unreviewed fact')
        pending = self.store.accept_result(self.job, 'call', review.WAIT, message_id=3,
                                           error=correction.WORKER_BLOCK, review_claim=claim)
        self.assertTrue(pending, pending)
        with self.store.transaction() as db:
            self.assertEqual(db.execute('SELECT content FROM workbench_messages WHERE id=3').fetchone()[0],
                             review.WAIT)
            self.assertNotIn(claim.body, review.accepted_only(db, self.job))
        self.store.reserve_attempt(self.job, 'review', 'codex', 'owner', 'verify')
        owner = dict(common, review_kind='owner')
        with self.store.transaction() as db:
            db.execute("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('room','codex','user','','later','pending')""")
            attempt_identity.bind_message(db, self.job, 'review', 4)
            self.tracked(db, 'review', 'codex', 4, 'run-4')
            db.execute("INSERT INTO collab_project_specs VALUES (?,'review','run-4',?)",
                       (self.job, json.dumps(owner)))
        ex = SimpleNamespace(member_role='owner', spec_invocation=(self.job,), project_spec_fact=owner)
        prompt = review.prepare(ex, 'review only', lambda: sqlite3.connect(self.path))
        self.assertIn(claim.body, prompt)
        return review.Review(authority, 'owner', candidates=ex.review_items)

    def decide(self, claim, ids):
        return self.store.accept_result(self.job, 'review', 'owner quotes unreviewed fact',
                                        reply(reviewed_task_ids=ids), message_id=4, review_claim=claim)

    def test_owner_decision_publishes_only_accepted_candidates(self):
        from workbench.collaboration import review_results as review

        for accept in (True, False):
            with self.subTest(accept=accept):
                claim = self.prepare_review()
                self.assertEqual(claim.ids, ('read-d',))
                result = self.decide(claim, list(claim.ids) if accept else [])
                self.assertTrue(result, result)
                with self.store.transaction() as db:
                    state, body = db.execute('SELECT state,result FROM collab_tasks').fetchone()
                    self.assertEqual(state, 'completed' if accept else 'failed')
                    self.assertEqual('unreviewed fact' in body, accept)
                    self.assertEqual('unreviewed fact' in review.accepted_only(db, self.job), accept)
                    texts = [r[0] for r in db.execute('SELECT content FROM workbench_messages WHERE id>=3')]
                    self.assertEqual(len(texts), 2)
                    self.assertEqual(['unreviewed fact' in v for v in texts], [accept, accept])
                    self.assertEqual(db.execute('SELECT count(*) FROM execution_runs').fetchone()[0], 3)

    def test_changed_owner_facts_after_preparation_reject_publication_without_rerun(self):
        from workbench.collaboration import review_results as review

        for change in (dict(rules={'r': {'path': 'specs/r.md'}}), dict(precheck=True),
                       dict(review_mode='read'), dict(scope='changed'), dict(provided=['changed'])):
            with self.subTest(change=change):
                claim = self.prepare_review()
                with self.store.transaction() as db:
                    updated = db.execute("""UPDATE collab_project_specs SET fact=json_patch(fact, ?)
                                            WHERE job_id=? AND call_id='review'""",
                                         (json.dumps(change), self.job))
                    self.assertEqual(updated.rowcount, 1)
                self.assert_review_rejected(claim)

    def test_review_publication_rolls_back_on_changed_message_without_rerun(self):
        claim = self.prepare_review()
        with self.store.transaction() as db:
            db.execute("UPDATE workbench_messages SET content='changed' WHERE id=3")
        self.assert_review_rejected(claim)

    def assert_review_rejected(self, claim):
        from workbench.collaboration import review_results as review

        result = self.decide(claim, list(claim.ids))
        self.assertFalse(result)
        self.assertEqual(result.reason, review.INVALID)
        with self.store.transaction() as db:
            self.assertNotIn('unreviewed fact', review.accepted_only(db, self.job))
            self.assertEqual(db.execute('SELECT state FROM collab_tasks').fetchone()[0], 'failed')
            self.assertEqual(db.execute("SELECT state FROM collab_calls WHERE call_id='call'").fetchone()[0],
                             'failed')
            self.assertEqual(db.execute('SELECT count(*) FROM execution_runs').fetchone()[0], 3)
            rows = db.execute("SELECT classification FROM collab_attempt_evidence WHERE stage='review'")
            self.assertEqual([r[0] for r in rows], ['expired'])
            self.assertEqual(db.execute("SELECT content FROM workbench_messages WHERE id=3").fetchone()[0],
                             review.UNCONFIRMED)
