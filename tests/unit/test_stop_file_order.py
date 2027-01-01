"""S12. Order a real single-message HTTP stop against the Windows file broker.

The broker is a controlled peer on a separate Job: it keeps sending even after
the real execution's stop. This directly tests the permission gate, not merely
that a killed client cannot make calls.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import threading
import unittest
from unittest.mock import patch

import web_chat as web
from tests.unit import test_req020_file_permissions as files
from tests.unit.test_stop_scope import StopFixture
from workbench.adapters import member_files


@unittest.skipUnless(os.name == 'nt', 'Windows pipe and process ownership')
class FileOrderTests(StopFixture):
    def setUp(self):
        super().setUp()
        self.mid = self.send('room')['codex']
        self.b = self.send('B')['codex']
        self.proof_a = self.proof(self.mid, 'room')
        self.exec_a = web.begin_execution(self.mid, source_kind='workbench')
        self.exec_b = web.begin_execution(self.b, source_kind='workbench')
        self.addCleanup(web.finish_execution, self.b, outcome='failed')
        self.addCleanup(web.finish_execution, self.mid, outcome='cancelled')
        self.peer = files.ProjectFixture()
        self.addCleanup(self.peer.doCleanups)
        self.peer.setUp()
        self.peer.execution.effect_gate = self.exec_a.effect_gate
        self.peer.execution._stop_requested = self.exec_a._stop_requested

    def checked_stop(self):
        return self.stop(self.mid, self.proof_a)

    def exercise(self):
        events = files.LiveToolTests.exercise(self.peer, [
            ('read_file', 'a.txt', None), ('edit_file', 'a.txt', 'saved'),
            ('read_file', 'a.txt', None)])
        self.assertTrue(self.exec_a.cancelled.is_set())
        self.assertFalse(self.exec_b.cancelled.is_set())
        self.assertEqual(self.sql('SELECT conversation_id,cancel_requested FROM execution_runs ORDER BY 1'),
                         [('B', 0), ('room', 1)])
        return events

    def stop_after(self, status):
        called = []
        original = member_files._save

        def saved(path, row):
            original(path, row)
            if row.get('status') == status and not called:
                called.append(self.checked_stop())

        with patch.object(member_files, '_save', saved):
            events = self.exercise()
        self.assertEqual(called, [200])
        return events

    def test_before_effect_blocks_the_next_write(self):
        self.assertEqual(self.stop_after('read'), ['read', 'refused', 'refused'])
        self.assertEqual(self.peer.file.read_bytes(), b'original')

    def test_after_effect_retains_the_file_and_the_receipt(self):
        self.assertEqual(self.stop_after('edited'), ['read', 'edited', 'refused'])
        self.assertEqual(self.peer.file.read_bytes(), b'saved')
        notice, _ = files.access.file_outcome(self.peer.execution, 'late', 'cancelled')
        self.assertIn('未自动回退', notice)

    def test_inside_effect_waits_without_locking_the_database(self):
        gate = self.exec_a.effect_gate
        seeking = threading.Event()
        finished = threading.Event()
        checked = []
        original = self.peer.host._authorize

        @contextmanager
        def stop_gate():
            seeking.set()
            with gate:
                yield

        def authorize(run, stack):
            check = original(run, stack)

            @contextmanager
            def guarded(operation, args):
                with check(operation, args):
                    if operation == 'edit_file':
                        # The file side already owns the actual gate. Only observe
                        # when the HTTP worker attempts to acquire that same gate.
                        self.exec_a.effect_gate = stop_gate()
                        pending.append(pool.submit(self.checked_stop))
                        self.assertTrue(seeking.wait(5))
                        self.assertFalse(self.exec_a.cancelled.is_set())
                        self.assertFalse(pending[0].done())
                        self.sql("UPDATE workbench_messages SET content='B continues' WHERE id=?", self.b)
                        checked.append(self.peer.file.read_bytes())
                    yield
                if operation == 'edit_file':
                    self.assertEqual(pending[0].result(6), 200)
                    finished.set()
            return guarded

        pending = []
        with ThreadPoolExecutor(1) as pool, patch.object(self.peer.host, '_authorize', authorize):
            self.assertEqual(self.exercise(), ['read', 'edited', 'refused'])
        self.assertTrue(finished.is_set())
        self.assertEqual(checked, [b'original'])
        self.assertEqual(self.peer.file.read_bytes(), b'saved')
        self.assertEqual(self.sql('SELECT content FROM workbench_messages WHERE id=?', self.b), [('B continues',)])
