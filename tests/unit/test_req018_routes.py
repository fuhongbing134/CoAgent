"""Offline delivery admission, cancellation and handoff with a temporary workbench."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from functools import partial
from http.client import HTTPMessage
from io import BytesIO
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery.service import DeliveryService, Grant, MAX_ROOMS
from workbench.execution import web_runs
from workbench.prompts.routing import resolve_message_recipients
from workbench.storage.database_schema import ensure_schema
from workbench.web import routes
from workbench.workers import dispatch


class DeliveryRouteTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / 'empty.db'
        ensure_schema(self.path)
        self.service = DeliveryService(SimpleNamespace(repo='owner/repo', check=Mock()), 'fixture', (1, 2))
        h = self.handler = routes.ChatHandler.__new__(routes.ChatHandler)
        h.server = SimpleNamespace(server_port=8765, delivery=self.service)
        h.path = '/api/messages'
        h.CAPABILITY_TOKEN = 'fixture'
        h.client_address = ('127.0.0.1', 1234)
        h.MAX_MESSAGE_LENGTH = 20000
        h.AGENT_LABELS = {'codex': 'Codex'}
        h.resolve_message_recipients = resolve_message_recipients
        h.resolve_codex_command = lambda: 'never-launched'
        h.resolve_working_directory = lambda room: root
        h.utc_now = lambda: 'created'
        h.connect_workbench = partial(sqlite3.connect, self.path)
        h.ACTIVE_RUNS = {}
        h.ACTIVE_RUNS_LOCK = threading.RLock()
        registry = dict(ACTIVE_RUNS=h.ACTIVE_RUNS, ACTIVE_RUNS_LOCK=h.ACTIVE_RUNS_LOCK)
        h.register_active_run = partial(web_runs.register_active_run, utc_now=h.utc_now, **registry)
        self.active = partial(web_runs.active_run, **registry)
        self.begin = Mock(side_effect=AssertionError('unexpected admission'))
        h.run_agent_task = partial(dispatch.run_agent_task, COLLAB_CONTEXT=threading.local(),
            connect_workbench=h.connect_workbench, active_run=self.active, begin_execution=self.begin,
            unregister_active_run=partial(web_runs.unregister_active_run, **registry),
            agent_worker=Mock(), finish_execution=Mock(), collaboration_service=Mock(),
            fail_entry_message=Mock(side_effect=AssertionError('unexpected failure')), is_run_cancelled=Mock())

    def post(self, status=202, *, start_error=None, **changes):
        h = self.handler
        payload = dict(conversation_id='room', content='status', recipients=['codex'])
        if 'delivery_version' not in changes:
            payload['delivery_version'] = self.service.view('room')['version']
        body = json.dumps({**payload, **changes}).encode()
        h.rfile = BytesIO(body)
        h.headers = HTTPMessage()
        h.headers['Host'] = '127.0.0.1:8765'
        h.headers['Origin'] = 'http://127.0.0.1:8765'
        h.headers['X-Capability-Token'] = h.CAPABILITY_TOKEN
        h.headers['Content-Type'] = 'application/json'
        h.headers['Content-Length'] = str(len(body))
        h.send_json = Mock()
        with patch.object(routes.threading, 'Thread') as thread:
            thread.return_value.start.side_effect = start_error
            h.do_POST()
        h.send_json.assert_called_once()
        actual, result = h.send_json.call_args.args
        self.assertEqual(actual, status, result)
        if status != 202:
            thread.assert_not_called()
            return result
        thread.return_value.start.assert_called_once()
        worker = thread.call_args.kwargs
        self.dispatch = partial(worker['target'], *worker['args'])
        return result['assistant_message_ids']['codex']

    def stop(self, mid):
        self.assertTrue(web_runs.stop_active_run(mid, DB_PATH=self.path, active_run=self.active,
            connect_workbench=self.handler.connect_workbench, utc_now=self.handler.utc_now))

    def statuses(self):
        with closing(self.handler.connect_workbench()) as db:
            return db.execute("SELECT status FROM workbench_messages WHERE sender_id='codex' ORDER BY id").fetchall()

    def test_stop_before_dispatch_allows_a_new_send(self):
        first = self.post()
        grant = self.active(first)['delivery']
        self.assertTrue(self.service.current('room', grant.version))
        self.stop(first)
        self.dispatch()
        self.begin.assert_not_called()
        self.assertTrue(grant.closed.is_set())
        self.assertEqual(self.handler.ACTIVE_RUNS, {})
        self.assertFalse(self.service.busy)
        second = self.post()
        self.assertNotEqual(first, second)
        self.assertEqual(self.statuses(), [('cancelled',), ('pending',)])
        self.stop(second)
        self.dispatch()

    def test_concurrent_owner_keeps_registration_and_grant(self):
        mid = self.post()
        run = self.active(mid)
        self.stop(mid)
        for state in (dict(claimed=True), dict(execution=object())):
            entered, resume = threading.Event(), threading.Event()

            def pause_dispatch(*args):
                entered.set()
                self.assertTrue(resume.wait(5))

            self.handler.run_agent_task = pause_dispatch
            with self.subTest(state=state), patch.dict(run), ThreadPoolExecutor(max_workers=1) as pool:
                worker = pool.submit(self.dispatch)
                try:
                    self.assertTrue(entered.wait(5))
                    with run['state_lock']:
                        run.update(state)
                finally:
                    resume.set()
                worker.result(timeout=5)
                self.assertIs(self.active(mid), run)
                self.assertFalse(run['delivery'].closed.is_set())
                self.assertTrue(self.service.current('room', run['delivery'].version))

    def test_replacement_during_dispatch_is_not_deleted(self):
        mid = self.post()
        old = self.active(mid)
        self.stop(mid)
        replacement = dict(old)
        self.handler.run_agent_task = lambda *_: self.handler.ACTIVE_RUNS.update({mid: replacement})
        self.dispatch()
        self.assertIs(self.active(mid), replacement)
        self.assertTrue(old['delivery'].closed.is_set())

    def test_rebound_grant_cannot_be_dispatched_by_the_old_thread(self):
        mid = self.post()
        run = self.active(mid)
        self.stop(mid)
        old = run['delivery']
        self.service.release('room', old.version)
        version = self.service.consume('room', old.version)
        new = run['delivery'] = Grant(self.service, version, 'room', old.user_id, mid)
        self.handler.run_agent_task = Mock()
        self.dispatch()
        self.handler.run_agent_task.assert_not_called()
        self.assertIs(self.active(mid), run)
        self.assertTrue(old.closed.is_set())
        self.assertFalse(new.closed.is_set())
        self.assertTrue(self.service.current('room', version))

    def test_full_capacity_returns_busy_without_admission(self):
        for index in range(MAX_ROOMS):
            room = str(index)
            self.service.consume(room, self.service.view(room)['version'])
        result = self.post(409, delivery_version='expired')
        self.assertIn('繁忙', result['error'])
        self.assertEqual(len(self.service.busy), MAX_ROOMS)
        self.assertFalse(self.statuses())

    def test_unencodable_text_rejected_before_reservation(self):
        version = self.service.view('room')['version']
        for field in ('conversation_id', 'content'):
            with self.subTest(field=field):
                self.post(400, **{field: '\ud800'})
                self.assertEqual(self.service.view('room')['version'], version)
                self.assertFalse(self.service.busy)
        self.assertFalse(self.statuses())

    def test_non_database_error_after_reservation_propagates_and_releases(self):
        old = self.service.view('room')['version']
        self.handler.utc_now = Mock(side_effect=RuntimeError('clock failure'))
        with self.assertRaisesRegex(RuntimeError, 'clock failure'):
            self.post()
        self.assertNotEqual(old, self.service.view('room')['version'])
        self.assertFalse(self.service.busy)
        self.assertFalse(self.statuses())

    def test_thread_start_failure_releases_registration_and_reservation(self):
        self.post(start_error=RuntimeError('cannot start'))
        self.assertFalse(self.service.busy)
        self.assertFalse(self.handler.ACTIVE_RUNS)
        self.assertEqual(self.statuses(), [('failed',)])

    def test_requires_explicit_codex_and_no_at_even_in_nonrouting_text(self):
        for changes in (dict(recipients=None), dict(recipients=['grok']), dict(content='@Codex status'),
                        dict(content='@all status'), dict(content='a@example.org'), dict(content='@Grok status'),
                        dict(content='code `@Codex`')):
            with self.subTest(changes=changes):
                self.post(400, **changes)
        self.assertFalse(self.service.busy)
        self.assertFalse(self.statuses())
