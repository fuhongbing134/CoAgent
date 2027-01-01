"""REQ-021. Real loopback HTTP and disposable SQLite, never a provider CLI."""
import http.client
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing, ExitStack
from pathlib import Path
from unittest.mock import Mock, patch

import web_chat as web
from workbench.collaboration import production_deadline
from workbench.collaboration.attempt_identity import bind_message, database_identity
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.execution.managed_process import ProcessResult
from workbench.execution.stop_scope import StopViews
from workbench.execution.web_runs import AgentRunCancelled


TAB = 'a' * 32
OTHER = 'b' * 32
AGENTS = ('codex', 'deepseek-harness', 'grok')


class StopFixture(unittest.TestCase):
    def desktop(self):
        return None

    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'isolated.db'
        for key, value in [('DB_PATH', self.path), ('PROJECT_DIR', self.directory), ('COLLAB_SERVICE', None),
                           ('ACTIVE_RUNS', {}), ('COLLAB_MESSAGES', {}),
                           ('resolve_working_directory', lambda room: self.directory)]:
            self.enterContext(patch.object(web, key, value))
        self.enterContext(patch.dict(os.environ, {
            'AGENT_TEXT_CHAT': '0', 'AGENT_MODEL_SETTINGS_DIR': str(self.directory / 'models'),
            'AGENT_A4_DEADLINE': '1', 'AGENT_R6_READONLY_PARALLEL': '0', 'AGENT_R3_SAFE_RETRY': '0'}))
        self.enterContext(patch.object(CollaborationService, 'start_deadline_scanner', lambda _: None))

        class FixturePage(web.ChatHandler):
            ACTIVE_RUNS = web.ACTIVE_RUNS
            run_agent_task = staticmethod(lambda *a: None)  # Hold at publication.
            resolve_codex_command = resolve_dsh_command = resolve_grok_command = staticmethod(lambda: sys.executable)
            fetch_agents = staticmethod(lambda: [dict(agent_id=a, name=web.AGENT_LABELS[a]) for a in AGENTS])
            cli_availability = staticmethod(lambda: dict(codex_cli_available=True,
                                                         dsh_cli_available=True, grok_cli_available=True))
            log_message = lambda *args: None

        for command in ('resolve_codex_command', 'resolve_grok_command', 'resolve_dsh_command'):
            self.enterContext(patch.object(web, command, getattr(FixturePage, command)))
        self.handler = self.enterContext(patch.object(web, 'ChatHandler', FixturePage))
        self.start_service()

    def start_service(self):
        self.serving = self.enterContext(ExitStack())
        self.server = self.serving.enter_context(web.startup_server(0, docs_enabled=False, desktop=self.desktop()))
        self.service = web.collaboration_service()
        self.store = self.service.store
        self.now = 0
        self.store.deadline_clock = lambda: self.now
        self.service._start_background = lambda work: work()
        self.service.invoke = Mock(side_effect=AssertionError('stop dispatched business work'))
        self.service.kick = Mock()
        self.service.cancel = Mock(wraps=web.cancel_collaboration)
        thread = threading.Thread(target=self.server.serve_forever, args=(.03,), daemon=True)
        thread.start()
        self.serving.callback(thread.join, 3)
        self.serving.callback(self.server.shutdown)

    def http(self, path, body=None, *, tab=TAB, seq=1, proof='', headers=None, repeat=None):
        port = self.server.server_port
        h = {'Host': f'127.0.0.1:{port}', 'Origin': f'http://127.0.0.1:{port}',
             'Content-Type': 'application/json', 'X-Capability-Token': web.CAPABILITY_TOKEN,
             'X-Stop-View': f'{tab}.{seq}', 'X-Stop-Proof': proof, **(headers or {})}
        if body is not None:
            body = (body if isinstance(body, str) else json.dumps(body)).encode()
            h['Content-Length'] = str(len(body))
        with closing(http.client.HTTPConnection('127.0.0.1', port, timeout=14)) as client:
            client.putrequest('POST' if body is not None else 'GET', path, skip_host=True)
            for key, value in h.items():
                if value is not None:
                    client.putheader(key, value)
            if repeat:
                client.putheader(repeat, h[repeat])
            client.endheaders(body)
            response = client.getresponse()
            return response.status, json.loads(response.read())

    def send(self, room, agents=('codex',), entry=False):
        status, result = self.http('/api/messages', dict(conversation_id=room, recipients=list(agents),
                                                         content='@codex plan' if entry else 'fixture'))
        self.assertEqual(status, 202, result)
        return result['assistant_message_ids']

    def messages(self, room, **options):
        status, result = self.http('/api/messages?conversation_id=' + room + '&limit=2', **options)
        self.assertEqual(status, 200, result)
        return {m['id']: m for m in result['messages'] if m['source'] == 'workbench'}

    def proof(self, mid, room='A', **options):
        return self.messages(room, **options)[mid]['stop_control']['proof']

    def stop(self, mid, proof, **options):
        return self.http('/api/stop', {'message_id': mid}, proof=proof, **options)[0]

    def sql(self, sql, *args):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(sql, args).fetchall()

    def state(self):
        with closing(sqlite3.connect(self.path)) as db:
            return list(db.iterdump())

    def plan(self, job='one', room='A', *, reserve=False, waiting=False):
        steps = [dict(task_id=name, agent_id='codex', instruction='work', depends_on=[])
                 for name in ('first', 'remaining')]
        self.store.create(job, 'fixture', dict(owner_id='codex', final_responder_id='codex', tasks=steps))
        self.store.initialize(job)
        self.store.bind(job, room)
        if reserve:
            self.store.reserve_attempt(job, 'call', 'codex', 'collaborator', 'work', task_id='first')
        if waiting:
            questions = '["是否继续核对样本？"]'
            with self.store.transaction() as db:
                db.execute("UPDATE collab_lifecycle SET phase='waiting_user',questions=? WHERE job_id=?",
                           (questions, job))
                production_deadline.publish(db, job, 'question', questions, self.now, wait_seconds=180)

    def task(self, job='one', room='A', **options):
        code, result = self.http('/api/collaboration/tasks?conversation_id=' + room, **options)
        self.assertEqual(code, 200, result)
        return next(t for t in result['tasks'] if t['state']['job_id'] == job)

    def end(self, control, job='one', room='A', op='decision', **options):
        return self.http('/api/collaboration/action',
                         dict(job_id=job, conversation_id=room, operation_id=op, action=control['kind']),
                         proof=control['proof'], **options)

    def bind_call(self, job='one', room='A'):
        with self.store.transaction() as db:
            mid = db.execute("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (?,'codex','user','',?,'pending')""", (room,web.utc_now())).lastrowid
            bind_message(db, job, 'call', mid)
        web.register_active_run(mid, room, 'codex', collaboration=(job, 'call'))
        return mid


class AnswerTests(StopFixture):
    def test_only_one_of_three_and_other_room_can_finish(self):
        # The second admission check uses the persisted registration, not
        # the fixture's status view. Register only in the temporary database.
        with self.store.transaction() as db:
            db.execute('INSERT INTO agents VALUES (?,?,?,?,?,?,?)',
                       ('deepseek-harness', 'fixture', '', '', '', '', ''))
        group = self.send('A', AGENTS)
        other = self.send('B')['codex']
        chosen = group['codex']
        proof = self.proof(chosen)
        self.assertEqual(self.stop(chosen, proof), 200)
        self.assertEqual(self.stop(chosen, proof), 409)
        with self.assertRaises(AgentRunCancelled):
            web.begin_execution(chosen, source_kind='workbench')
        for mid in (group['grok'], group['deepseek-harness'], other):
            self.assertFalse(web.is_run_cancelled(mid))
            execution = web.begin_execution(mid, source_kind='workbench')
            execution.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
            web.update_workbench_message(mid, 'complete', 'completed')
            self.assertTrue(web.finish_execution(mid))
        self.assertEqual(self.sql("SELECT id FROM workbench_messages WHERE status='cancelled'"), [(chosen,)])
        self.assertEqual(self.sql("SELECT count(*) FROM workbench_messages WHERE content='complete'"), [(3,)])
        self.service.cancel.assert_not_called()

    def test_bulk_duplicate_unauthorized_and_forged_are_inert(self):
        mid = self.send('A')['codex']
        other = self.send('B')['codex']
        self.plan('waiting', 'C', waiting=True)
        proof = self.proof(mid)
        before = self.state()
        with patch.object(web, 'stop_all_active_runs') as shutdown:
            for body in ({'all': True}, {'all': False, 'message_id': mid}, {'conversation_id': 'A', 'all': True},
                         {'message_ids': [mid, other]}, [mid], None, 0, {'message_id': True}, {'message_id': []},
                         {'message_id': -1}, {'message_id': 1.1}, {'message_id': str(mid)},
                         '{"message_id":123,"message_id":' + str(mid) + '}', '{"message_id":NaN}',
                         '{"all":true,"all":false}', {'message_id': 2**53}):
                with self.subTest(body=body):
                    self.assertEqual(self.http('/api/stop', body if body is not None else 'null',
                                               proof=proof)[0], 400)
            self.assertEqual(self.http('/api/stop?all=true', {'message_id': mid}, proof=proof)[0], 400)
            for key in ('Origin', 'Host', 'X-Capability-Token'):
                self.assertEqual(self.stop(mid, proof, headers={key: 'wrong'}), 403)
                self.assertEqual(self.stop(mid, proof, repeat=key), 403)
            for key in ('X-Stop-View', 'X-Stop-Proof'):
                self.assertEqual(self.stop(mid, proof, repeat=key), 409)
            self.assertEqual(self.stop(other, proof), 409)
            self.assertEqual(self.stop(mid, ''), 409)
            self.assertEqual(self.stop(mid, proof, headers={'Content-Type': 'text/plain'}), 400)
            self.assertNotIn('stop_control', self.messages('A', headers={'X-Capability-Token': None})[mid])
            shutdown.assert_not_called()
        self.assertEqual(self.state(), before)
        self.assertEqual(len(web.list_active_runs()), 2)
        self.service.cancel.assert_not_called()
        self.service.kick.assert_not_called()

    def test_only_original_unstarted_delivery_grant_is_closed(self):
        from workbench.delivery.service import DeliveryService
        service = self.server.delivery = DeliveryService(Mock(repo='fixture/project'),
                                                          web.SERVICE_INSTANCE_ID, web.SERVICE_DATABASE_IDENTITY)
        ready, resume = threading.Event(), threading.Event()

        def hold(*args):
            ready.set()
            resume.wait(8)

        peer = self.send('B')['codex']
        with patch.object(self.handler, 'run_agent_task', staticmethod(hold)):
            try:
                status, result = self.http('/api/messages', dict(
                    content='status', recipients=['codex'], conversation_id='A',
                    delivery_version=service.view('A')['version']))
                self.assertEqual(status, 202, result)
                self.assertTrue(ready.wait(5))
                mid = result['assistant_message_ids']['codex']
                grant = web.active_run(mid)['delivery']
                self.assertTrue(service.current('A', grant.version))
                self.assertEqual(self.stop(mid, self.proof(mid)), 200)
            finally:
                resume.set()
            self.assertTrue(grant.closed.wait(5))
        self.assertFalse(service.current('A', grant.version))
        self.assertIsNone(web.active_run(mid))
        self.assertFalse(web.is_run_cancelled(peer))
        self.assertEqual(self.sql("SELECT count(*) FROM execution_runs"), [(0,)])

    def test_room_window_and_registration_epochs(self):
        mid = self.send('A')['codex']
        first = self.proof(mid)
        independent = self.proof(mid, tab=OTHER)
        self.assertNotEqual(first, independent)
        self.assertEqual(self.stop(mid, first, tab=OTHER), 409)
        self.messages('B', seq=2)
        self.assertEqual(self.stop(mid, first), 409)
        returned = self.proof(mid, seq=3)
        self.assertNotEqual(returned, first)
        self.assertNotIn('stop_control', self.messages('A')[mid])
        self.assertEqual(self.stop(mid, first, seq=3), 409)
        self.assertEqual(self.proof(mid, tab=OTHER), independent)
        original = web.active_run(mid)
        web.unregister_active_run(mid)
        web.register_active_run(mid, 'A', 'codex')
        self.assertEqual(self.stop(mid, independent, tab=OTHER), 409)
        self.assertFalse(original['cancel_requested'])
        self.assertFalse(web.is_run_cancelled(mid))
        self.assertNotIn('stop_control', self.messages('A', tab=OTHER)[mid])

    def test_detached_reference_during_acceptance_cannot_cancel_replacement(self):
        from workbench.web import stop_http
        mid = self.send('A')['codex']
        old, proof = web.active_run(mid), self.proof(mid)
        original = stop_http.stop_message

        def swap(view, proof, run, **kwargs):
            web.unregister_active_run(mid, expected=run)
            web.register_active_run(mid, 'A', 'codex')
            return original(view, proof, run, **kwargs)

        before = self.state()
        with patch.object(stop_http, 'stop_message', swap):
            self.assertEqual(self.stop(mid, proof), 409)
        self.assertEqual(self.state(), before)
        self.assertIsNot(web.active_run(mid), old)
        self.assertFalse(web.is_run_cancelled(mid) or old['cancel_requested'])

    def test_entry_stops_after_admission_and_cannot_commit_late(self):
        mid = self.send('A', entry=True)['codex']
        execution = web.begin_execution(mid, source_kind='collaboration',
                                        job_id=f'entry-{mid}', call_id='entry', planning_entry=True)
        self.assertEqual(self.stop(mid, self.proof(mid)), 200)
        self.assertTrue(execution.cancelled.is_set())
        web.update_workbench_message(mid, 'late plan', 'completed')
        self.assertTrue(web.finish_execution(mid))
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'before_start')
        self.assertEqual(self.sql('SELECT * FROM collab_jobs'), [])
        self.assertEqual(self.sql('SELECT * FROM collaboration_entry_results'), [])
        self.sql("UPDATE collab_attempts SET run_id=NULL,dispatch_stage='dispatched' WHERE message_id=?", mid)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')

    def test_signal_fault_is_not_a_rejection_and_ambiguous_evidence_is_not_exit(self):
        mid = self.send('A')['codex']
        execution = web.begin_execution(mid, source_kind='workbench')
        proof = self.proof(mid)
        with patch.object(execution, 'signal_cancel', side_effect=ValueError('simulated notification failure')):
            self.assertEqual(self.stop(mid, proof), 503)
            self.assertEqual(self.stop(mid, proof), 409)
        self.assertTrue(web.is_run_cancelled(mid))
        self.assertTrue(execution.cancelled.is_set())
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
        self.assertTrue(web.finish_execution(mid))
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'before_start')
        self.sql("""UPDATE execution_runs SET config_snapshot='{"execution_identity":{},' ||
                    substr(config_snapshot,2)""")
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')

    def test_entry_creation_and_message_completion_take_precedence(self):
        mid = self.send('A', entry=True)['codex']
        control = self.messages('A')[mid]['stop_control']
        self.assertEqual(control['kind'], 'entry')
        execution = web.begin_execution(mid, source_kind='collaboration', job_id=f'entry-{mid}',
                                        call_id='entry', planning_entry=True)
        self.sql("UPDATE workbench_messages SET status='completed' WHERE id=?", mid)
        self.plan('entry-' + str(mid))
        execution.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
        self.assertTrue(web.finish_execution(mid))
        self.assertEqual(self.stop(mid, control['proof']), 409)
        self.assertFalse(web.is_run_cancelled(mid))
        second = self.send('B', entry=True)['codex']
        self.assertEqual(self.stop(second, self.proof(second, 'B', tab=OTHER), tab=OTHER), 200)
        with self.assertRaises(AgentRunCancelled):
            web.begin_execution(second, source_kind='collaboration', job_id=f'entry-{second}',
                                call_id='entry', planning_entry=True)
        last = self.send('C')['codex']
        proof = self.proof(last, 'C', seq=2)
        self.sql("UPDATE workbench_messages SET status='completed' WHERE id=?", last)
        self.assertEqual(self.stop(last, proof, seq=2), 409)
        self.service.cancel.assert_not_called()

    def test_pending_page_and_failed_commit_no_notification(self):
        mid = self.send('A')['codex']
        proof = self.proof(mid)
        execution = web.begin_execution(mid, source_kind='workbench')
        for _ in range(4):
            self.sql("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('A','user','codex','fixture','2099','completed')""")
        self.assertEqual(self.proof(mid), proof)
        self.sql("""CREATE TRIGGER no_stop BEFORE UPDATE OF status ON workbench_messages
                    WHEN NEW.status='cancelled' BEGIN SELECT RAISE(ABORT,'test fault'); END""")
        self.assertEqual(self.stop(mid, proof), 503)
        self.assertFalse(execution.cancelled.is_set())
        self.assertEqual(self.sql("SELECT cancel_requested FROM execution_runs"), [(0,)])
        self.assertFalse(web.is_run_cancelled(mid))
        self.sql("DROP TRIGGER no_stop")
        self.assertEqual(self.stop(mid, proof), 200)
        web.update_workbench_message(mid, 'late', 'completed')
        self.assertTrue(web.finish_execution(mid, outcome='completed'))
        self.assertEqual(self.sql("SELECT status FROM workbench_messages WHERE id=?", mid), [('cancelled',)])
        self.assertEqual(self.sql('SELECT state,exit_confirmed FROM execution_runs'), [('cancelled', 0)])

    def test_duplicate_posts_and_unknown_exit_do_not_release(self):
        from concurrent.futures import ThreadPoolExecutor
        mid = self.send('A')['codex']
        execution = web.begin_execution(mid, source_kind='workbench')
        proof = self.proof(mid)
        with patch.object(execution, 'signal_cancel', wraps=execution.signal_cancel) as notify:
            with ThreadPoolExecutor(2) as pool:
                futures = [pool.submit(self.stop, mid, proof) for _ in range(2)]
                self.assertEqual(sorted(f.result(15) for f in futures), [200, 409])
            notify.assert_called_once()
        execution.result = ProcessResult('failed', 1, b'', b'', 'unknown')
        with self.assertLogs(level='ERROR'):
            self.assertFalse(web.finish_execution(mid))
        web.unregister_active_run(mid)
        self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'unconfirmed')
        self.assertEqual(self.sql("SELECT state,owner_run_id FROM execution_domains"),
                         [('quiescing', execution.token.run_id)])

    def test_expired_window_foreign_database_and_missing_original(self):
        mid = self.send('A')['codex']
        with patch('workbench.execution.stop_scope.time.monotonic', return_value=0):
            proof = self.proof(mid)
        with patch('workbench.execution.stop_scope.time.monotonic', return_value=181):
            self.assertEqual(self.stop(mid, proof), 409)
        with patch.object(self.server, 'stop_views', StopViews((999, 999), registrations=web.stop_registrations)):
            self.assertEqual(self.stop(mid, self.proof(mid)), 409)
        proof = self.proof(mid)
        self.sql("UPDATE workbench_messages SET conversation_id='B' WHERE id=?", mid)
        self.assertEqual(self.stop(mid, proof), 409)
        self.assertFalse(web.is_run_cancelled(mid))

    @unittest.skipUnless(os.name == 'nt', 'Windows native Job and suspend/resume')
    def test_real_process_before_resume_and_live_sibling(self):
        from concurrent.futures import ThreadPoolExecutor
        # Real processes write only in the fixture. B waits for an explicit release.
        a, b = [self.send(room)['codex'] for room in ('A', 'B')]
        first = self.proof(a)
        other = web.begin_execution(b, source_kind='workbench')
        ready = threading.Event()
        def native(execution, script, callback):
            return execution.launch([sys.executable, '-I', '-B', '-c', script],
                                    cwd=self.directory, snapshot={}, timeout=16, on_stage=callback)
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(native, other,
                'from pathlib import Path\nimport time\nwhile not Path("go").exists():time.sleep(.02)\nprint(42)',
                lambda name, _: ready.set() if name == 'after_resume' else None)
            try:
                self.assertTrue(ready.wait(8))
                for mid, proof, phase in [(a, first, 'before_resume'), (None, None, 'after_resume')]:
                    if mid is None:
                        mid = self.send('A')['codex']
                        proof = self.proof(mid)
                    execution = web.begin_execution(mid, source_kind='workbench')
                    observations = []
                    def stage(name, process):
                        if name == 'resume_succeeded':
                            observations.append('started')
                        if name == phase:
                            observations.append(self.stop(mid, proof))
                    result = native(execution, 'import time; time.sleep(10)', stage)
                    expected = [200] if phase == 'before_resume' else ['started', 200]
                    self.assertEqual(observations, expected)
                    self.assertEqual((result.outcome, result.exit_evidence), ('cancelled', 'confirmed'))
                    self.assertTrue(web.finish_execution(mid))
                    web.unregister_active_run(mid)
                    self.assertEqual(self.messages('A')[mid]['stop_outcome'], 'released')
                    self.assertFalse(future.done())
                    self.assertFalse(other.cancelled.is_set())
            finally:
                (self.directory / 'go').touch()
            result = future.result(12)
            self.assertEqual((result.outcome, result.stdout.strip()), ('completed', b'42'))
            web.update_workbench_message(b, '42', 'completed')
            self.assertTrue(web.finish_execution(b))
            self.assertEqual(self.sql("SELECT cancel_requested,state FROM execution_runs WHERE conversation_id='B'"),
                             [(0, 'completed')])
