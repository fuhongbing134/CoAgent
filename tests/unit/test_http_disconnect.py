"""Response failures must not become backend errors or lose committed dispatch.

Faults are injected at the file boundary installed by the real handler.setup;
GET/POST parsing, routes, SQLite transactions and entry registration stay real.
Only model-thread creation is recorded rather than executed.
"""

import errno
import http.client
import io
import json
import socket
import sqlite3
import threading
import unittest
import uuid
from http.server import HTTPServer
from types import SimpleNamespace
from unittest.mock import Mock, patch

from workbench.storage.schema_definition import ATTEMPT_SCHEMA_SQL, SCHEMA_SQL
from workbench.web import routes, transport


def disconnect_errors():
    return (BrokenPipeError(errno.EPIPE, 'peer closed'),
            ConnectionResetError(errno.ECONNRESET, 'peer reset'),
            ConnectionAbortedError(10053, 'host aborted connection'))


class FaultSink:
    """Fail once so an incorrect second response would visibly succeed."""

    def __init__(self, phase=None, error=None):
        self.phase, self.error = phase, error
        self.data = bytearray()
        self.write_calls = self.flush_calls = self.close_calls = 0
        self.failures = 0
        self.closed = False

    def fail(self, phase):
        if phase == self.phase and not self.failures:
            self.failures += 1
            raise self.error

    def write(self, data):
        self.write_calls += 1
        self.fail('headers' if data.startswith(b'HTTP/') else 'body')
        self.data.extend(data)
        return len(data)

    def flush(self):
        self.flush_calls += 1
        self.fail('flush')

    def close(self):
        self.close_calls += 1
        self.closed = True
        self.fail('close')


class FixtureSocket:
    def __init__(self, request, sink):
        self.input, self.sink = io.BytesIO(request), sink

    def makefile(self, mode, *args):
        return self.input if 'r' in mode else self.sink


class Harness(routes.ChatHandler):
    # A buffered setup selects makefile(), providing a precise response-file
    # fault. A separate native-socket test covers the default unbuffered path.
    wbufsize = 1

    def log_request(self, code='-', size='-'):
        self.statuses.append(code)

    def log_message(self, *args):
        pass

    def fetch_conversations(self):
        if self.backend_error:
            raise self.backend_error
        return [{'conversation_id': 'synthetic-http-only'}]


def handler_fixture(phase=None, error=None, *, post=None, keepalive=False):
    sink = FaultSink(phase, error)
    method, path = ('GET', '/api/conversations') if post is None else ('POST', '/api/messages')
    body = b'' if post is None else json.dumps(post).encode('utf-8')
    request = (f'{method} {path} HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n'
               f'Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n').encode() + body
    handler = Harness.__new__(Harness)
    handler.request = FixtureSocket(request + (request if keepalive else b''), sink)
    handler.client_address = ('127.0.0.1', 12345)
    handler.server = SimpleNamespace(server_port=8765)
    handler.statuses, handler.backend_error = [], None
    handler.close_connection = False
    if keepalive:
        handler.protocol_version = 'HTTP/1.1'
    handler.setup()
    return handler, sink


class HttpDisconnectTests(unittest.TestCase):
    def test_get_known_disconnect_never_replies_503_or_writes_again(self):
        for phase in ('headers', 'body', 'flush'):
            for error in disconnect_errors():
                with self.subTest(phase=phase, error=type(error).__name__):
                    handler, sink = handler_fixture(phase, error)
                    try:
                        handler.handle_one_request()
                        self.assertEqual(sink.failures, 1, 'injection must be reached')
                        self.assertTrue(handler.close_connection)
                        self.assertEqual(handler.statuses, [200], 'no second status after response failed')
                        writes, flushes = sink.write_calls, sink.flush_calls
                        handler.send_json(503, {'error': 'must not be sent'})
                        handler.wfile.flush()
                        self.assertEqual((sink.write_calls, sink.flush_calls), (writes, flushes))
                    finally:
                        handler.finish()
                    self.assertTrue(sink.closed)
                    self.assertTrue(handler.rfile.closed)

    def test_real_backend_errors_remain_single_503_even_for_same_exception_class(self):
        errors = (sqlite3.OperationalError('synthetic database failure'),
                  OSError(errno.ENOENT, 'synthetic backend file missing'),
                  ConnectionAbortedError(10053, 'backend operation, not response send'))
        for error in errors:
            with self.subTest(error=type(error).__name__):
                handler, sink = handler_fixture()
                handler.backend_error = error
                try:
                    handler.handle_one_request()
                    self.assertEqual(handler.statuses, [503])
                    payload = json.loads(bytes(sink.data).split(b'\r\n\r\n', 1)[1])
                    self.assertEqual(payload['error'], str(error))
                finally:
                    handler.finish()

    def test_unknown_send_error_is_diagnostic_with_original_cause_not_backend_503(self):
        for phase in ('headers', 'body', 'flush'):
            with self.subTest(phase=phase):
                cause = OSError(errno.EIO, 'unclassified response failure')
                handler, sink = handler_fixture(phase, cause)
                try:
                    with self.assertRaises(transport.ResponseWriteError) as raised:
                        handler.handle_one_request()
                    self.assertIs(raised.exception.__cause__, cause)
                    self.assertTrue(handler.close_connection)
                    self.assertEqual(handler.statuses, [200])
                    writes, flushes = sink.write_calls, sink.flush_calls
                    handler.send_json(503, {'error': 'no second response'})
                    handler.wfile.flush()
                    self.assertEqual((sink.write_calls, sink.flush_calls), (writes, flushes))
                finally:
                    handler.finish()

    def test_finish_known_flush_or_close_disconnect_releases_both_streams(self):
        for phase in ('flush', 'close'):
            for error in disconnect_errors():
                with self.subTest(phase=phase, error=type(error).__name__):
                    handler, sink = handler_fixture(phase, error)
                    handler.finish()
                    self.assertEqual(sink.failures, 1)
                    self.assertTrue(handler.close_connection)
                    self.assertEqual(sink.close_calls, 1)
                    self.assertTrue(sink.closed)
                    self.assertTrue(handler.rfile.closed)

    def test_finish_unknown_failure_still_closes_both_streams_and_remains_visible(self):
        for phase in ('flush', 'close'):
            with self.subTest(phase=phase):
                cause = OSError(errno.EIO, 'unclassified finish failure')
                handler, sink = handler_fixture(phase, cause)
                with self.assertRaises(transport.ResponseWriteError) as raised:
                    handler.finish()
                self.assertIs(raised.exception.__cause__, cause)
                self.assertTrue(handler.close_connection)
                self.assertEqual(sink.close_calls, 1)
                self.assertTrue(sink.closed)
                self.assertTrue(handler.rfile.closed)

    def post_with_fault(self, phase, error, *, unknown=False):
        uri = 'file:http-disconnect-' + uuid.uuid4().hex + '?mode=memory&cache=shared'
        observer = sqlite3.connect(uri, uri=True)
        self.addCleanup(observer.close)
        observer.executescript(SCHEMA_SQL + ATTEMPT_SCHEMA_SQL)
        observer.commit()
        content = '@Codex synthetic text-only request'
        handler, sink = handler_fixture(phase, error, post={
            'conversation_id': 'synthetic-http-only', 'content': content, 'recipients': ['codex']})
        handler.MAX_MESSAGE_LENGTH = 100_000
        handler.ACTIVE_RUNS_LOCK, handler.ACTIVE_RUNS = threading.RLock(), {}
        handler.AGENT_LABELS = {'codex': 'Codex'}
        handler.connect_workbench = lambda **kwargs: sqlite3.connect(uri, uri=True)
        handler.resolve_message_recipients = lambda text: (['codex'], {'codex': text})
        handler.resolve_codex_command = lambda: 'never-executed-native-fixture'
        handler.utc_now = lambda: '2026-12-05T00:00:00Z'
        handler.run_agent_task = Mock(side_effect=AssertionError('no model execution in this unit'))
        registrations = []

        def register(message_id, conversation, agent):
            registrations.append((message_id, conversation, agent))
            handler.ACTIVE_RUNS[message_id] = {'conversation_id': conversation, 'agent_id': agent}

        handler.register_active_run = register
        try:
            with patch.object(routes.threading, 'Thread') as thread:
                if unknown:
                    with self.assertRaises(transport.ResponseWriteError) as raised:
                        handler.handle_one_request()
                    self.assertIs(raised.exception.__cause__, error)
                else:
                    handler.handle_one_request()
                self.assertEqual(sink.failures, 1, 'ack fault must be reached')
                rows = observer.execute('SELECT id,sender_id,status,content FROM workbench_messages ORDER BY id').fetchall()
                self.assertEqual(len(rows), 2, 'one committed user and one pending reply, no replay')
                self.assertEqual(rows[0][1:], ('user', 'completed', content))
                self.assertEqual(rows[1][1:], ('codex', 'pending', ''))
                attempts = observer.execute('SELECT job_id,call_id,role,message_id,dispatch_stage FROM collab_attempts').fetchall()
                self.assertEqual(attempts, [(f'entry-{rows[1][0]}', 'entry', 'entry', rows[1][0], 'dispatched')])
                self.assertEqual(registrations, [(rows[1][0], 'synthetic-http-only', 'codex')])
                thread.assert_called_once()
                self.assertEqual(thread.call_args.kwargs['args'], ('codex', 'synthetic-http-only', content, rows[1][0], rows[0][0]))
                thread.return_value.start.assert_called_once()
                handler.run_agent_task.assert_not_called()
                self.assertEqual(handler.statuses, [202])
                self.assertTrue(handler.close_connection)
                handler.send_json(202, {'must': 'not replay'})
                self.assertEqual(observer.execute('SELECT count(*) FROM workbench_messages').fetchone()[0], 2)
                thread.return_value.start.assert_called_once()
        finally:
            handler.finish()

    def test_committed_post_known_ack_disconnect_dispatches_original_entry_once(self):
        for phase in ('headers', 'body', 'flush'):
            for error in disconnect_errors():
                with self.subTest(phase=phase, error=type(error).__name__):
                    self.post_with_fault(phase, error)

    def test_committed_post_unknown_ack_error_dispatches_once_and_propagates(self):
        for phase in ('headers', 'body', 'flush'):
            with self.subTest(phase=phase):
                self.post_with_fault(phase, OSError(errno.EIO, 'unknown ack write'), unknown=True)

    def test_healthy_keepalive_does_not_leak_response_failure_state(self):
        handler, sink = handler_fixture(keepalive=True)
        try:
            handler.handle_one_request()
            self.assertFalse(handler.close_connection)
            handler.handle_one_request()
            self.assertEqual(handler.statuses, [200, 200])
            self.assertEqual(bytes(sink.data).count(b'HTTP/1.1 200'), 2)
            self.assertEqual(sink.failures, 0)
        finally:
            handler.finish()

    def test_default_writer_real_loopback_serves_json_without_database(self):
        class NativeHandler(routes.ChatHandler):
            def fetch_conversations(self):
                return [{'conversation_id': 'native-socket-fixture'}]

            def log_message(self, *args):
                pass

        server = HTTPServer(('127.0.0.1', 0), NativeHandler)
        server.timeout = 3
        worker = threading.Thread(target=server.handle_request, daemon=True)
        worker.start()
        client = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=3)
        try:
            client.request('GET', '/api/conversations')
            reply = client.getresponse()
            self.assertEqual(reply.status, 200)
            self.assertEqual(json.loads(reply.read()), {'conversations': [{'conversation_id': 'native-socket-fixture'}]})
        finally:
            client.close()
            worker.join(4)
            server.server_close()
        self.assertFalse(worker.is_alive(), 'one bounded native HTTP request must terminate')

    def test_default_writer_real_closed_peer_does_not_escape_route(self):
        previous_timeout = socket.getdefaulttimeout()
        try:
            socket.setdefaulttimeout(2)
            left, right = socket.socketpair()
        finally:
            socket.setdefaulttimeout(previous_timeout)
        left.settimeout(2)
        handler = Harness.__new__(Harness)
        handler.wbufsize = 0
        handler.request = left
        handler.client_address = ('127.0.0.1', 12345)
        handler.server = SimpleNamespace(server_port=8765)
        handler.statuses, handler.backend_error = [], None
        handler.close_connection = False
        handler.setup()
        handler.path, handler.request_version = '/api/conversations', 'HTTP/1.1'
        right.shutdown(socket.SHUT_RDWR)
        right.close()
        try:
            # Peer is already gone, so this tests an actual socket send failure,
            # not a timing race against browser cancellation.
            handler.do_GET()
            handler.send_bytes(200, 'text/plain', b'x' * 1_048_576)
            self.assertTrue(handler.close_connection)
            self.assertNotIn(503, handler.statuses)
        finally:
            handler.finish()
            left.close()


if __name__ == '__main__':
    unittest.main()
