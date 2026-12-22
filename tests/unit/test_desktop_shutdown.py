"""REQ-019 D5. Real temporary schema, local HTTP only, no model or account."""
import http.client
import io
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
from contextlib import closing
from functools import partial
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace as State
from unittest.mock import Mock, patch

from tests.unit.test_collaboration_foundation import payload
from workbench.agents.capability_probe import ProbeManager
from workbench.collaboration.attempt_identity import register_entry_attempt
from workbench.collaboration.collaboration_http import handle_action_request
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED
from workbench.delivery.journal import Journal
from workbench.desktop.shutdown import ShutdownGate
from workbench.documents import service as docs_service
from workbench.storage.web_store import connect_workbench
from workbench.web.transport import WorkbenchRequestHandler


class ShutdownTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.db = self.root / 'fixture.db'
        self.gate = ShutdownGate()
        self.service = CollaborationService(self.db, None, None, deadline_enabled=True)
        self.service.desktop_gate = self.gate
        self.workbench = State(ACTIVE_RUNS_LOCK=threading.Lock(), ACTIVE_RUNS={},
                               DOCS_SERVICE=None, CAPABILITY_PROBES=ProbeManager(),
                               SERVICE_INSTANCE_ID='here',
                               connect_workbench=partial(connect_workbench, DB_PATH=self.db))
        self.server = State()

    def check(self, commit=False):
        return self.gate.check(self.workbench, self.server, commit=commit)

    def wait_idle(self):
        self.assertTrue(self.gate.drain(timeout=5))

    def plan(self):
        item = payload()
        item["status"] = "continue_work"
        item["plan"]["tasks"] = item["plan"]["tasks"][:1]
        self.service.register_entry('job', 'room', 'codex', 'request', item, 'entry')

    def parent_eof(self):
        from workbench.desktop.child import control

        self.workbench.SERVICE_DATABASE_IDENTITY = (1, 2)
        self.workbench.stop_all_active_runs = Mock()
        self.server.socket = State(share=lambda pid: b'fixture')
        self.server.server_port = 1
        self.server.serve_forever = lambda poll_interval: None
        self.server.shutdown = Mock()
        with patch('sys.stdin', io.StringIO('')):
            control(self.workbench, self.server, State(gate=self.gate), Mock(), 'token', 1)

    def test_parent_eof_settles_inflight_collaborator_without_owner_or_final(self):
        self.plan()
        calls = []
        started, release = threading.Event(), threading.Event()

        def invoke(job, agent, role, prompt, **kwargs):
            calls.append(role)
            started.set()
            release.wait(5)
            reply = payload()
            del reply['plan']
            return 'completed', 'fixture\n```agent-collaboration\n' + json.dumps(reply) + '\n```'

        drain = self.gate.drain

        def release_on_drain(timeout):
            self.workbench.stop_all_active_runs.assert_called_once()
            self.assertTrue(self.gate.stopped.is_set())
            release.set()
            return drain(timeout)

        self.service.invoke = invoke
        self.assertTrue(self.service.kick('job'))
        try:
            self.assertTrue(started.wait(3))
            with patch.object(self.gate, 'drain', release_on_drain):
                self.parent_eof()
            # At control return, before any cleanup wait, the receipt must exist.
            self.assertFalse(self.gate._active)
            view, tasks, rows = self.service.material('job')
            self.assertEqual(calls, ['collaborator'])
            self.assertEqual([c['role'] for c in rows], ['entry', 'collaborator'])
            self.assertEqual((view['state']['used'], tasks[0]['state'], rows[-1]['state']), (2, 'completed', 'completed'))
        finally:
            release.set()

    def test_parent_eof_timeout_does_not_acknowledge_unsettled_work(self):
        release = threading.Event()
        self.gate.start_collaboration(lambda: release.wait(5))
        drain = self.gate.drain
        try:
            with patch.object(self.gate, 'drain', lambda timeout: drain(.01)):
                with self.assertRaises(RuntimeError):
                    self.parent_eof()
            self.assertTrue(self.gate.stopped.is_set())
            self.assertFalse(drain(0))
        finally:
            release.set()
            self.wait_idle()

    def test_disconnect_before_reservation_debit(self):
        self.plan()
        self.service.invoke = Mock()
        reserve = self.service.store.reserve_attempt

        def disconnect(*args, **kwargs):
            self.gate.disconnect()
            return reserve(*args, **kwargs)

        with patch.object(self.service.store, 'reserve_attempt', disconnect):
            self.service.drive('job')
        self.service.invoke.assert_not_called()
        self.assertEqual(self.service.store.snapshot('job')['used'], 1)

    def test_disconnect_between_parallel_reservation_and_transport(self):
        item = payload()
        item['status'] = 'request_collaboration'
        item['plan']['tasks'][1].update(agent_id='grok', depends_on=[])
        self.service.readonly_parallel = True
        self.service.register_entry('job', 'room', 'codex', 'request', item, 'Plan\n@Grok')
        self.service.invoke = Mock()
        reserve = self.service.store.reserve_ready_group

        def disconnect(*args):
            result = reserve(*args)
            self.gate.disconnect()
            return result

        with patch.object(self.service.store, 'reserve_ready_group', disconnect):
            self.service.drive('job')
        self.service.invoke.assert_not_called()
        view, tasks, rows = self.service.material('job')
        self.assertEqual(view['state']['used'], 3)
        self.assertEqual([c['state'] for c in rows[1:]], ['failed', 'failed'])
        self.assertEqual([t['state'] for t in tasks], ['failed', 'failed'])

    def web_fixture(self):
        import web_chat as web
        self.enterContext(patch.multiple(
            web, DB_PATH=self.db, SERVICE_INSTANCE_ID='here', SERVICE_DATABASE_IDENTITY=None,
            ACTIVE_RUNS_LOCK=self.workbench.ACTIVE_RUNS_LOCK, ACTIVE_RUNS=self.workbench.ACTIVE_RUNS,
            COLLAB_MESSAGES={}, COLLAB_SERVICE=self.service))
        return web

    @unittest.skipUnless(sys.platform == 'win32', 'Windows suspended process')
    def test_disconnect_before_native_resume_skips_process_and_releases_execution(self):
        web = self.web_fixture()
        self.plan()
        self.service.invoke = web.invoke_collaboration
        self.service.store.finalize_message = web.finalize_message
        stages = []

        def stage(name, owner):
            stages.append(name)
            if name == 'before_resume':
                self.gate.disconnect()

        def worker(conversation, prompt, message, user):
            execution = web.active_run(message)['execution']
            result = execution.launch([sys.executable, '-B', '-X', 'utf8', '-c', 'pass'],
                                      snapshot={}, timeout=5, on_stage=stage)
            return web.worker_reply(message, result.outcome, result.outcome)

        with patch.object(web, 'agent_worker', return_value=worker), \
             patch.object(web, 'resolve_working_directory', return_value=self.root), \
             patch.object(web, 'retry_admission_context', return_value=None):
            self.service.drive('job')
        self.assertIn('resume_skipped', stages)
        self.assertNotIn('resume_succeeded', stages)
        self.assertFalse(self.workbench.ACTIVE_RUNS)
        with closing(self.workbench.connect_workbench()) as db:
            self.assertEqual(db.execute('SELECT state,exit_confirmed FROM execution_runs').fetchall(),
                             [('cancelled', 1)])
            self.assertEqual(db.execute('SELECT state FROM execution_domains').fetchall(), [('idle',)])

    def stopped_entry(self, web, message, prompt):
        with closing(self.workbench.connect_workbench()) as db, db:
            db.execute("""INSERT INTO workbench_messages
                (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (?,'room','codex','user','','','pending')""", (message,))
            if prompt.startswith('@'):
                register_entry_attempt(db, message, 'codex', 'room', prompt)
        web.register_active_run(message, 'room', 'codex')
        self.assertTrue(web.stop_active_run(message))
        self.assertEqual(web.list_active_runs(), [])
        return web.active_run(message)

    def test_stop_before_worker_reclaims_cancelled_plain_and_planning_entries(self):
        web = self.web_fixture()
        with patch.object(web, 'begin_execution') as begin:
            for number, prompt in enumerate(('request', '@Codex request'), 1):
                self.stopped_entry(web, number, prompt)
                self.assertTrue(self.check(True))
                web.run_agent_task('codex', 'room', prompt, number, 0)
                self.assertFalse(self.workbench.ACTIVE_RUNS)
            begin.assert_not_called()
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(True), [])

    def test_early_cleanup_preserves_owned_run_and_concurrent_replacement(self):
        web = self.web_fixture()
        run = self.stopped_entry(web, 1, 'request')
        run['claimed'] = True
        web.run_agent_task('codex', 'room', 'request', 1, 0)
        self.assertIs(web.active_run(1), run)
        self.assertTrue(self.check(True))
        original = self.stopped_entry(web, 2, 'request')
        unregister = web.unregister_active_run

        def replace(message, *, expected):
            self.assertIs(expected, original)
            unregister(message)
            web.register_active_run(message, 'room', 'codex')
            unregister(message, expected=expected)

        with patch.object(web, 'unregister_active_run', replace):
            web.run_agent_task('codex', 'room', 'request', 2, 0)
        self.assertFalse(web.active_run(2)['claimed'])

    def test_docs_failed_last_save_warns_only_after_worker_and_write_finish(self):
        source, data = self.root / 'source', self.root / 'data'
        source.mkdir()
        backend = State(status=lambda: {'available': True})
        self.workbench.DOCS_SERVICE = docs = docs_service.DocsService(source, data, backend=backend)
        self.addCleanup(docs.close)
        manifest = dict(snapshot_id='snapshot', scope_digest='scope', scope=['sample.md'],
                        collection_id=docs.catalog.collection_id, source_commit='offline')
        self.enterContext(patch.object(docs_service.Catalog, 'load_snapshot',
                                       return_value={'manifest': manifest, 'files': []}))
        with patch.object(docs.catalog, 'build_snapshot', return_value=manifest):
            docs._publish(dict(mode='manual', branch=None, updated_at=None, missing_paths=[],
                               paths=manifest['scope'], source_commit='offline'), authorized=True)
        self.assertEqual(self.check(), [])
        entered, release = threading.Event(), threading.Event()
        write = docs_service.atomic_json

        def fail_last_write(path, state, **kwargs):
            if state['active_request_id'] is None:
                entered.set()
                release.wait(5)
                raise OSError('fixture disk full')
            write(path, state, **kwargs)

        with patch.object(docs_service, 'atomic_json', fail_last_write), \
             patch.object(docs_service, 'retrieve', return_value=[]):
            docs.ask('private', docs.state['active_conversation_id'], 'snapshot', 'private_id')
            try:
                self.assertTrue(entered.wait(3))
                thread = docs.threads['private_id']
                with self.assertLogs(level='WARNING'):
                    self.assertTrue(self.check(True))  # Incomplete final write under lock.
            finally:
                release.set()
            thread.join(3)
        self.assertTrue(docs.closed)
        self.assertFalse(docs.threads or docs.cancelled)
        self.assertEqual(docs.state['active_request_id'], 'private_id')
        self.assertTrue(self.check(True))  # This risk was absent at preview.
        self.assertEqual(self.check(), [])
        self.assertIn('未能保存', ''.join(self.gate.notices))
        self.assertNotIn('private', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])
        docs.close()
        reopened = docs_service.DocsService(source, data, backend=backend)
        self.addCleanup(reopened.close)
        self.assertIsNone(reopened.state['active_request_id'])
        self.assertEqual(reopened.request('private_id')['status'], 'insufficient_evidence')

    def test_closed_docs_worker_or_cancel_handle_still_blocks_exit(self):
        self.workbench.DOCS_SERVICE = docs = State(
            threads={'rid': object()}, lock=threading.RLock(), cancelled={'rid': threading.Event()},
            state={'active_request_id': 'rid'}, closed=True)
        self.assertIn('资料', ''.join(self.check(True)))
        docs.threads.clear()
        self.assertIn('资料', ''.join(self.check(True)))
        docs.cancelled.clear()
        docs.closed = False
        self.assertIn('资料', ''.join(self.check(True)))

    def answer(self):
        request = dict(job_id='job', conversation_id='room', operation_id='private_id',
                       action='answer', content='private answer', question_generation='entry')
        data = json.dumps(request).encode()
        handler = State(headers={'Host': 'localhost:1', 'Origin': 'http://localhost:1',
                                 'Content-Length': str(len(data)), 'X-Capability-Token': 'ok'},
                        rfile=io.BytesIO(data), server=State(server_port=1), send_json=Mock())
        handle_action_request(handler, self.service.store, 'ok', self.service.action_changed)
        return handler.send_json.call_args.args

    def waiting(self):
        request = payload()
        request.update(status='waiting_user', questions=['private question'])
        self.service.register_entry('job', 'room', 'codex', 'request', request, 'entry')
        self.service.invoke = Mock()
        self.assertEqual(self.check(), [])

    def test_saved_answer_on_thread_start_failure_is_not_replayed_or_silently_lost(self):
        self.waiting()
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('private error')):
            status, result = self.answer()
        self.assertEqual(status, 503)
        self.assertIn('已保存', result['error'])
        self.assertNotIn('private', result['error'])
        self.assertFalse(self.answer()[1]['changed'])
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertIn('回答已保存', ''.join(self.gate.notices))
        self.assertIn('尚未执行', ''.join(self.gate.notices))
        self.assertNotIn('private', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])
        self.service.store.interrupt_running()
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['state']['phase'], 'interrupted')
        self.assertEqual([u['content'] for u in view['updates']], ['private answer'])
        self.service.invoke.assert_not_called()

    def fail_drive_start(self):
        start = threading.Thread.start

        def only_first(thread):
            if threading.current_thread() is not threading.main_thread():
                raise RuntimeError('cannot start drive')
            return start(thread)

        return patch.object(threading.Thread, 'start', only_first)

    def test_answer_not_acknowledged_when_second_thread_cannot_start(self):
        self.waiting()
        with self.fail_drive_start():
            self.assertEqual(self.answer()[0], 200)
            self.wait_idle()
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['state']['reason'], ANSWER_REVIEW_REQUIRED)
        self.assertEqual(view['events'][-1]['state'], 'pending')
        self.assertEqual(self.check(), [])
        self.assertIn('回答已保存', ''.join(self.gate.notices))
        self.service.invoke.assert_not_called()

    def test_explicit_finalize_warns_before_and_after_cancellation_handoff_failure(self):
        self.waiting()
        self.service.cancel = Mock(return_value=True)
        self.service.store.operate('job', 'room', 'private_op', 'finalize')
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('private error')):
            with self.assertRaises(RuntimeError):
                self.service.action_changed('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'quiescing')
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertIn('提前收尾请求已保存', ''.join(self.gate.notices))
        self.service.cancel.assert_not_called()

        # Advance the same persisted event to a confirmed cancellation. The
        # failed drive must still require a new confirmation at final_ready.
        with self.fail_drive_start():
            self.service.action_changed('job')
            self.wait_idle()
        view = self.service.store.view('job', 'room')
        self.assertEqual(view['state']['phase'], 'final_ready')
        self.assertEqual(view['events'][-1]['state'], 'done')
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertIn('最终汇总尚未执行', ''.join(self.gate.notices))
        self.assertNotIn('private', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])
        self.service.cancel.assert_called_once_with('job')
        self.service.invoke.assert_not_called()

    def test_expiry_and_stop_are_not_explicit_finalize_requests(self):
        self.service.store.deadline_clock = lambda: 0
        self.waiting()
        self.service.cancel = lambda job: True
        self.service.store.deadline_clock = lambda: 180000
        self.assertEqual(self.service.store.process_deadline('job'), 'expired')
        for phase in ('quiescing', 'final_ready'):
            self.assertEqual(self.service.store.snapshot('job')['phase'], phase)
            self.assertEqual(self.check(), [])
            self.assertEqual(self.gate.notices, [])
            self.service.events('job')
        self.service.store.operate('job', 'room', 'stop', 'stop')
        self.assertEqual(self.check(True), [])
        self.assertEqual(self.gate.notices, [])
        self.service.invoke.assert_not_called()

    def test_completed_explicit_finalize_has_no_handoff_warning(self):
        self.waiting()
        self.service.cancel = lambda job: True
        self.service.store.operate('job', 'room', 'op', 'finalize')
        reply = payload()
        del reply['plan']
        self.service.invoke.return_value = ('completed', 'fixture\n```agent-collaboration\n' + json.dumps(reply) + '\n```')
        self.service.drive('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'completed')
        self.assertEqual(self.check(True), [])
        self.assertEqual(self.gate.notices, [])
        self.service.invoke.assert_called_once()

    def test_http_stop_refused_while_post_active_and_never_admitted_after_commit(self):
        arrived, release = threading.Event(), threading.Event()
        calls = []

        class Handler(WorkbenchRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                calls.append('read')
                self.send_json(200, {})

            def do_POST(self):
                calls.append('write')
                arrived.set()
                release.wait(5)
                self.send_json(202, {})

        with ThreadingHTTPServer(('127.0.0.1', 0), self.gate.wrap(Handler)) as server:
            runner = threading.Thread(target=server.serve_forever, args=(.02,))
            runner.start()
            try:
                with closing(http.client.HTTPConnection(*server.server_address, timeout=3)) as client:
                    client.request('POST', '/')
                    self.assertTrue(arrived.wait(2))
                    self.assertTrue(self.check(commit=True))
                    release.set()
                    reply = client.getresponse()
                    self.assertEqual(reply.status, 202)
                    reply.read()
                    client.request('GET', '/')
                    self.assertEqual(client.getresponse().status, 200)
                    self.assertEqual(self.check(commit=True), [])
                    for method in ('POST', 'GET'):
                        client.request(method, '/')
                        self.assertEqual(client.getresponse().status, 503)
                self.assertEqual(calls, ['write', 'read'])
            finally:
                release.set()
                server.shutdown()
                runner.join(3)

    def test_cancelled_registry_and_unsettled_persisted_execution_each_block(self):
        self.workbench.ACTIVE_RUNS[7] = {'cancel_requested': True}
        self.assertIn('取消', ''.join(self.check(True)))
        self.workbench.ACTIVE_RUNS.clear()
        with closing(self.workbench.connect_workbench()) as db, db:
            db.execute("""INSERT INTO execution_runs(run_id,agent_id,conversation_id,
                source_kind,instance_id,config_snapshot,state,cancel_requested)
                VALUES ('rid','codex','one','workbench','here','{}','quiescing',1)""")
            db.execute("""INSERT INTO execution_domains(agent_id,conversation_id,
                owner_run_id,instance_id,state) VALUES('codex','one','rid','here','quiescing')""")
        self.assertIn('未确认', ''.join(self.check(True)))
        with closing(self.workbench.connect_workbench()) as db, db:
            db.execute("UPDATE execution_domains SET instance_id='old'")
            db.execute("UPDATE execution_runs SET instance_id='old'")
        self.assertTrue(self.check(True))  # no consent for stale ownership
        self.assertEqual(self.check(), [])
        self.assertIn('遗留', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])

    def test_waiting_question_added_during_preview_requires_new_confirmation(self):
        self.assertEqual(self.check(), [])
        request = payload()
        request.update(status='waiting_user', questions=['sensitive question'])
        self.service.register_entry('job', 'room', 'codex', 'request', request, 'entry')
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertIn('截止时间', ''.join(self.gate.notices))
        self.assertNotIn('sensitive', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')

    def test_agent_to_collaboration_handoff_and_thread_start_failure(self):
        ready, release = threading.Event(), threading.Event()
        service = self.service

        class Handler:
            @staticmethod
            def run_agent_task():
                ready.set()
                release.wait(3)

        cls = self.gate.wrap(Handler)
        task = threading.Thread(target=cls().run_agent_task)
        task.start()
        try:
            self.assertTrue(ready.wait(1))
            self.assertIn('交接', ''.join(self.check(True)))
        finally:
            release.set()
            task.join(3)
        with patch.object(threading.Thread, 'start', side_effect=RuntimeError('unavailable')):
            with self.assertRaises(RuntimeError):
                service.kick('job')
        self.assertEqual(self.check(), [])
        ready.clear()
        release.clear()
        service.drive = lambda job: (ready.set(), release.wait(3))
        self.assertTrue(service.kick('job'))
        try:
            self.assertTrue(ready.wait(1))
            self.assertIn('协作', ''.join(self.check(True)))
        finally:
            release.set()
            with self.gate._condition:
                self.assertTrue(self.gate._condition.wait_for(lambda: not self.gate._active, 2))
        self.assertEqual(self.check(True), [])
        with self.assertRaises(RuntimeError):
            service.action_changed('job')

    def test_scanner_not_interrupted_and_parent_loss_seals_new_work(self):
        ready, release = threading.Event(), threading.Event()
        self.service._scan_once = lambda: (ready.set(), release.wait(3))
        self.service.start_deadline_scanner()
        try:
            self.assertTrue(ready.wait(1))
            self.assertTrue(self.check(True))
        finally:
            release.set()
            self.service.stop_deadline_scanner()
        self.gate.disconnect()
        self.assertFalse(self.gate.scan(lambda: self.fail("scanner reactivated")))
        self.assertTrue(self.check(True))

    def test_component_cleanup_and_ambiguous_snapshots(self):
        self.workbench.DOCS_SERVICE = docs = State(
            threads={'rid': object()}, cancelled={}, lock=threading.RLock(),
            state={'active_request_id': None}, closed=False)
        self.server.text_chat = api = State(lock=threading.Lock(), active=State(done=True),
                                            unsaved=None, connections={})
        self.workbench.CAPABILITY_PROBES.running = True
        self.server.delivery_actions = actions = State(
            lock=threading.Lock(), active=object(), journal=None, watch=None)
        self.assertEqual(len(self.check(True)), 4)
        docs.threads.clear()
        api.active = actions.active = None
        self.workbench.CAPABILITY_PROBES.running = False
        actions.watch = State(lock=threading.Lock(), task=State(phase='review'), thread=None)
        self.assertIn('关注', ''.join(self.check(True)))
        actions.watch.task.phase = 'done'
        self.assertEqual(self.check(), [])
        self.assertNotIn("DeepSeek API", "".join(self.gate.notices))
        api.connections['unpublished'] = object()
        api.unsaved = ('room', 'id', 'unpublished')
        docs.closed = True
        self.assertEqual(self.check(), [])
        self.assertNotIn('unpublished', ''.join(self.gate.notices))
        self.assertEqual(len(self.gate.notices), 3)
        self.assertIn("重新连接 DeepSeek API", "".join(self.gate.notices))
        with self.assertLogs(level='WARNING') as log:
            with api.lock:
                self.assertTrue(self.check(True))
            for error in (sqlite3.Error('private'), TypeError('private')):
                with patch.object(self.workbench, 'connect_workbench', side_effect=error):
                    self.assertIn('无法核实', ''.join(self.check(True)))
        self.assertNotIn('private', ''.join(log.output))
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertEqual(self.check(True), [])

    def test_unverified_delivery_journal_is_not_replayed_or_acknowledged(self):
        target = State(root=self.root / 'sample', repo='sample/offline', account='sample', identity='id')
        journal = Journal(target, directory=self.root / 'delivery')
        self.server.delivery_actions = State(
            lock=threading.Lock(), active=None, watch=None, journal=journal)
        self.assertEqual(self.check(), [])
        self.assertFalse(journal.path.exists())
        with journal.acquire() as db:
            op = journal.start(db, 'push', {})
        self.assertTrue(self.check(True))
        self.assertEqual(self.check(), [])
        self.assertIn(f'#{op}', ''.join(self.gate.notices))
        self.assertEqual(self.check(True), [])
        with journal.acquire() as db:
            self.assertIsNone(journal.last(db)['verified'])
            self.assertEqual(db.execute('SELECT count(*) FROM operations').fetchone()[0], 1)


if __name__ == '__main__':
    unittest.main()
