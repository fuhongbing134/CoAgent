"""REQ-015 T2/T4/T6–T9. All paths and messages here are disposable fixtures."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workbench.api_chat.history import History, HistoryError


class HistoryTests(unittest.TestCase):
    identity = (1234, 2**80 + 99)  # Some Windows file IDs exceed signed SQLite integers.
    usage = {'prompt_tokens': 1, 'completion_tokens': 2, 'total_tokens': 3}

    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name) / 'history'
        self.open()
        self.cid = self.history.create('同名')['id']

    def open(self):
        self.history = History(self.root, self.identity)
        self.addCleanup(self.history.close)

    def begin(self, rid):
        revision = self.history.chat(self.cid)['revision']
        return self.history.begin(self.cid, revision, rid, '题' + rid, 'deepseek-flash', 'low')

    def complete(self, rid):
        self.begin(rid)
        self.assertTrue(self.history.mark_sending(self.cid, rid))
        self.assertTrue(self.history.finish(self.cid, rid, 'completed', answer='答' + rid,
                                            reported_model='deepseek-flash', usage=self.usage))

    def test_paged_history_reopens_and_deletes_only_exact_revision(self):
        second = self.history.create('同名')
        self.assertNotEqual(second['id'], self.cid)
        self.assertRegex(self.cid, r'^api:[0-9a-f]{32}$')
        for n in range(1, 52):
            self.complete(str(n))
        before = self.history.turns(self.cid)
        self.history.close()
        self.open()
        page = self.history.turns(self.cid)
        self.assertEqual(page, before)
        self.assertEqual([t['seq'] for t in page], list(range(2, 52)))
        older = self.history.turns(self.cid, before=page[0]['seq'])
        self.assertEqual([(t['seq'], t['answer']) for t in older], [(1, '答1')])
        self.assertEqual(page[-1]['usage'], self.usage)
        self.assertEqual(page[-1]['reported_model'], 'deepseek-flash')
        self.assertIsNone(self.history.turn(second['id'], '51'))
        self.assertEqual(self.history.chat(self.cid)['count'], 51)
        self.assertEqual(self.history.chat(self.cid)['revision'], 102)
        with self.assertRaises(HistoryError):
            self.history.delete(self.cid, 101)
        self.history.delete(self.cid, 102)
        self.assertFalse(self.history.finish(self.cid, '51', 'completed', answer='late'))
        with self.assertRaises(HistoryError):
            self.history.begin(self.cid, 102, '52', 'old draft', 'model', 'off')
        self.history.close()
        self.open()
        self.assertEqual(self.history.list_chats(), [second])
        self.assertIsNone(self.history.turn(self.cid, '51'))

    def test_recent_success_only_and_no_partial_or_raw_usage(self):
        for rid in ('1', '2', '3'):
            self.complete(rid)
        for rid, status in [('4', 'failed'), ('4a', 'incomplete'), ('4b', 'stopped')]:
            self.begin(rid)
            self.assertTrue(self.history.finish(self.cid, rid, status, answer='PARTIAL_SECRET',
                                                reason='未完成', usage={**self.usage, 'raw': 'RAW_SECRET'}))
            self.assertEqual(self.history.turn(self.cid, rid)['answer'], '')
        for rid in ('5', '6'):
            self.complete(rid)
        self.assertEqual([t['request_id'] for t in self.history.recent(self.cid)], list('12356'))
        self.complete('7')
        self.assertEqual([t['request_id'] for t in self.history.recent(self.cid)], list('23567'))
        self.begin('8')
        self.history.finish(self.cid, '8', 'failed', usage={**self.usage, 'total_tokens': 4})
        self.assertIsNone(self.history.turn(self.cid, '8')['usage'])
        self.history.close()
        raw = self.history.path.read_bytes()
        self.assertNotIn(b'PARTIAL_SECRET', raw)
        self.assertNotIn(b'RAW_SECRET', raw)

    def test_stop_before_sending_and_duplicate_id(self):
        self.assertEqual(self.begin('r')['status'], 'accepted')
        self.assertFalse(self.history.finish(self.cid, 'r', 'completed', answer='not sent'))
        with self.assertRaises(HistoryError):
            self.history.delete(self.cid, 1)
        other = self.history.create('')
        self.assertTrue(other['title'])
        with self.assertRaises(HistoryError):
            self.history.begin(other['id'], 0, 'r2', 'concurrent', 'm', 'off')
        self.assertTrue(self.history.finish(self.cid, 'r', 'stopped'))
        self.assertFalse(self.history.mark_sending(self.cid, 'r'))
        self.assertFalse(self.history.finish(self.cid, 'r', 'completed', answer='late'))
        with self.assertRaises(HistoryError):
            self.begin('r')
        self.assertEqual(self.history.chat(self.cid)['revision'], 2)

    def test_two_pages_compete_for_generation_then_single_terminal(self):
        barrier = Barrier(2)

        def start(rid):
            barrier.wait(timeout=5)
            try:
                self.history.begin(self.cid, 0, rid, 'question', 'm', 'off')
                return rid
            except HistoryError:
                return None

        def end(status):
            barrier.wait(timeout=5)
            return self.history.finish(self.cid, rid, status, answer='ok')

        with ThreadPoolExecutor(max_workers=2) as pool:
            accepted = list(filter(None, pool.map(start, ['a', 'b'])))
            self.assertEqual(len(accepted), 1)
            rid = accepted[0]
            self.assertTrue(self.history.mark_sending(self.cid, rid))
            self.assertFalse(self.history.mark_sending(self.cid, rid))
            with self.assertRaises(HistoryError):
                self.history.delete(self.cid, 1)
            first, second = pool.map(end, ['completed', 'stopped'])
        self.assertNotEqual(first, second)
        row = self.history.turn(self.cid, rid)
        self.assertEqual(row['status'], 'completed' if first else 'stopped')
        self.assertEqual(row['answer'], 'ok' if first else '')
        with self.assertRaises(HistoryError):
            self.history.begin(self.cid, 0, 'stale', 'stale', 'm', 'off')

    def test_recovery_only_after_lock_and_owner_verified(self):
        self.complete('saved')
        for state in ['accepted', 'running']:
            self.begin(state)
            if state == 'running':
                self.history.mark_sending(self.cid, state)
            before = self.history.path.read_bytes()
            with self.assertRaises(HistoryError):
                History(self.root, self.identity)
            self.assertEqual(self.history.path.read_bytes(), before)
            self.assertEqual(self.history.turn(self.cid, state)['status'], state)
            self.history.close()
            with self.assertRaises(HistoryError):
                History(self.root, (1234, 456))
            self.assertEqual(self.history.path.read_bytes(), before)
            self.open()
            self.assertEqual(self.history.turn(self.cid, state)['status'], 'interrupted')
            self.assertFalse(self.history.mark_sending(self.cid, state))
        self.assertEqual([row['answer'] for row in self.history.recent(self.cid)], ['答saved'])
        self.assertEqual(self.history.chat(self.cid)['revision'], 6)

    def test_unrecognized_owner_or_schema_is_not_initialized(self):
        path = self.history.path
        self.history.close()
        with self.assertRaises(HistoryError):
            self.history.list_chats()
        with closing(sqlite3.connect(path)) as db:
            db.execute('PRAGMA user_version=2')
        before = path.read_bytes()
        with self.assertRaises(HistoryError):
            self.open()
        self.assertEqual(path.read_bytes(), before)
        with closing(sqlite3.connect(path)) as db:
            db.execute('PRAGMA user_version=1')
            db.execute('CREATE TABLE sqliteUnrelated (id INTEGER)')
        before = path.read_bytes()
        with self.assertRaises(HistoryError):
            self.open()
        self.assertEqual(path.read_bytes(), before)
        for owner in [None, (1, 0), (-1, 3)]:
            with self.assertRaises(HistoryError):
                History(self.root / 'unused', owner)
        self.assertFalse((self.root / 'unused').exists())

    def test_reject_shared_file_metadata_before_opening_database(self):
        # Simulate an additional hard link without requiring link-creation rights.
        path = self.history.path
        self.history.close()
        before = path.read_bytes()
        original = Path.lstat

        def shared(item):
            info = original(item)
            return info if item != path else SimpleNamespace(st_mode=info.st_mode, st_nlink=2)

        with patch.object(Path, 'lstat', shared), self.assertRaisesRegex(HistoryError, '链接'):
            self.open()
        self.assertEqual(path.read_bytes(), before)

    def test_read_only_recovery_shows_history_without_replaying_work(self):
        self.complete('saved')
        self.begin('unfinished')
        self.history.close()
        before = self.history.path.read_bytes()
        connect = sqlite3.connect

        def read_only(filename, **options):
            return connect(filename.replace('?mode=rw', '?mode=ro'), **options)

        with patch.object(sqlite3, 'connect', read_only):
            self.open()
        self.assertEqual(self.history.recent(self.cid)[0]['answer'], '答saved')
        last = self.history.turn(self.cid, 'unfinished')
        self.assertEqual(last['status'], 'interrupted')
        self.assertIn('未能保存', last['reason'])
        with self.assertRaisesRegex(HistoryError, '只读'):
            self.begin('new')
        self.history.close()
        self.assertEqual(self.history.path.read_bytes(), before)
        self.open()
        self.assertEqual(self.history.chat(self.cid)['revision'], 4)
        self.complete('new')

    def test_write_failure_rolls_back_answer_and_revision(self):
        self.history._db.execute('PRAGMA query_only=ON')
        with self.assertRaises(HistoryError):
            self.begin('not saved')
        self.assertEqual(self.history.turns(self.cid), [])
        self.history._db.execute('PRAGMA query_only=OFF')
        self.begin('save')
        self.history.mark_sending(self.cid, 'save')
        self.history._db.execute("""CREATE TEMP TRIGGER reject_write BEFORE UPDATE ON chats
            BEGIN SELECT RAISE(ABORT,'sensitive detail'); END""")
        with self.assertRaises(HistoryError) as caught:
            self.history.finish(self.cid, 'save', 'completed', answer='not committed')
        self.assertNotIn('sensitive detail', str(caught.exception))
        self.assertEqual(self.history.turn(self.cid, 'save')['status'], 'running')
        self.assertEqual(self.history.chat(self.cid)['revision'], 1)
        self.history.close()
        self.open()
        self.assertEqual(self.history.turn(self.cid, 'save')['status'], 'interrupted')
        self.assertEqual(self.history.recent(self.cid), [])

    def test_invalid_page_or_status_does_not_change_state(self):
        for before, limit in [(True, 2), (0, 5), (None, 51), (None, -1)]:
            with self.assertRaises(HistoryError):
                self.history.turns(self.cid, before, limit)
        self.begin('r')
        self.history.mark_sending(self.cid, 'r')
        for status in ('invalid', 'completed'):
            with self.assertRaises(HistoryError):
                self.history.finish(self.cid, 'r', status, answer=' ')
        self.assertEqual(self.history.turn(self.cid, 'r')['status'], 'running')
