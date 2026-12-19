"""Synthetic checkout and disposable journal. No Git, network or model process."""
from dataclasses import replace
import json
import os
import unittest
from unittest.mock import patch

from tests.unit import test_req018_repair_files as samples
from workbench.delivery import repair_files, watch_recovery as recovery
from workbench.delivery.journal import Journal
from workbench.delivery.reader import Unavailable


@unittest.skipUnless(os.name == 'nt', 'Requires Windows file sharing')
class RecoveryTests(unittest.TestCase):
    def setUp(self):
        # The synthetic checkout uses ordinary files and a fixed Git reply table.
        case = self.case = samples.RepairFileTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        self.snapshot = case.capture()
        self.directory = case.root.parent / 'journal'
        self.journal = Journal(case.target, directory=self.directory)
        self.before = {p: (case.root / p).read_bytes() for p in samples.FIX}

    def install(self):
        with self.journal.acquire() as db:
            return recovery.install(self.journal, db, self.case.target, samples.current, self.snapshot, samples.FIX)

    def latest(self):
        with self.journal.acquire() as db:
            return self.journal.last(db)

    def recover(self, *, active=samples.current):
        # Reopen to ensure recovery can use only durable evidence, never the old task.
        journal = Journal(self.case.target, directory=self.directory)
        with journal.acquire() as db, patch.object(repair_files, 'apply_files') as write:
            try:
                return recovery.reconcile(journal, db, self.case.target, active, journal.last(db))
            finally:
                write.assert_not_called()

    def assert_pending(self, **kwargs):
        with self.assertRaisesRegex(Unavailable, '^pending$'):
            self.recover(**kwargs)
        self.assertIsNone(self.latest()['verified'])

    def interrupt(self, index, *, tear=False):
        calls = []
        apply = repair_files._install

        def fail(file, data):
            calls.append(data)
            if len(calls) == index:
                if tear:
                    file.seek(0)
                    file.write(b'partial')
                raise OSError('sensitive failure')
            apply(file, data)

        with patch.object(repair_files, '_install', side_effect=fail), self.assertRaises(
                repair_files.WriteInterrupted) as stopped:
            self.install()
        self.assertIsNone(self.latest()['verified'])
        return stopped.exception

    def test_success_persists_hashes_only_and_verifies_crlf(self):
        op = self.install()
        row = self.latest()
        self.assertEqual((row['id'], row['action']), (op, 'apply'))
        self.assertIsNotNone(row['verified'])
        self.assertEqual(self.case.one.read_bytes(), 'one = "改"\r\n'.encode())
        self.assertIn('未提交', row['result'])
        evidence = json.loads(row['evidence'])
        self.assertEqual(evidence['result_status'], 'verified')
        self.assertEqual((evidence['head'], evidence['branch']), (samples.HEAD, 'feature'))
        self.assertEqual(len(evidence['files']), 3)
        for key, record in evidence['files'].items():
            self.assertRegex(key, '^[0-9a-f]{64}$')
            self.assertEqual(len(set(record)), 3)
            for value in record:
                self.assertRegex(value, '^[0-9a-f]{64}$')
        for secret in [*samples.FIX, 'two = 2', 'value = 123456789', str(self.case.root)]:
            self.assertNotIn(secret, row['evidence'] + row['result'])

    def test_preflight_denied_preserves_user_edits(self):
        self.case.two.write_bytes(b'local edit')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.install()
        row = self.latest()
        self.assertIsNotNone(row['verified'])
        self.assertEqual(json.loads(row['evidence'])['result_status'], 'denied')
        self.assertEqual(self.case.one.read_bytes(), self.before[samples.ONE])
        self.assertEqual(self.case.two.read_bytes(), b'local edit')

    def test_stale_target_scope_or_revocation_cannot_register_new_intent(self):
        target = self.case.target
        with self.journal.acquire() as db, patch.object(repair_files, 'apply_files') as write:
            for actor, live, edits in ((replace(target, account='other'), samples.current, samples.FIX),
                                       (target, samples.current, {samples.DOC: 'invalid'}),
                                       (target, lambda: False, samples.FIX)):
                with self.assertRaises(Unavailable):
                    recovery.install(self.journal, db, actor, live, self.snapshot, edits)
                self.assertIsNone(self.journal.last(db))
            write.assert_not_called()

    def test_partial_known_result_is_observed_without_writing_or_resuming(self):
        stopped = self.interrupt(2)
        self.assertEqual((stopped.written, stopped.unknown, stopped.unwritten),
                         ([samples.ONE], [samples.TWO], [samples.THREE]))
        observed = self.recover()
        self.assertEqual(observed['status'], 'observed')
        self.assertIn('部分写回', observed['message'])
        self.assertEqual(observed['message'], self.latest()['result'])
        self.assertEqual(json.loads(self.latest()['evidence'])['result_status'], 'observed')
        self.assertEqual(self.case.one.read_bytes(), 'one = "改"\r\n'.encode())
        self.assertEqual(self.case.two.read_bytes(), self.before[samples.TWO])
        self.assertEqual((self.case.root / samples.THREE).read_bytes(), self.before[samples.THREE])

    def test_unknown_file_keeps_whole_action_pending_until_observed(self):
        self.interrupt(2, tear=True)
        partial = self.case.two.read_bytes()
        self.assert_pending()
        self.assertEqual(self.case.two.read_bytes(), partial)
        self.assertIsNone(self.latest()['result'])
        self.case.two.write_bytes(self.before[samples.TWO])
        self.assertIn('部分写回', self.recover()['message'])

    def test_none_written_after_interrupt_and_all_written_after_lost_ack(self):
        self.interrupt(1)
        self.assertIn('写回前的原内容', self.recover()['message'])
        with patch.object(self.journal, 'finish', side_effect=OSError('lost ack')), \
                self.assertRaisesRegex(Unavailable, '^pending$'):
            self.install()
        self.assertIsNone(self.latest()['verified'])
        self.assertIn('均与核准的修复内容一致', self.recover()['message'])

    def test_unknown_exception_and_unconfirmed_exit_never_mark_denied(self):
        for failure in (OSError('do not disclose'), Unavailable('exit_unknown'), Unavailable('unknown')):
            with patch.object(repair_files, 'apply_files', side_effect=failure), \
                    self.assertRaisesRegex(Unavailable, '^pending$'):
                self.install()
            self.assertIsNone(self.latest()['verified'])
            self.assertIn('写回前的原内容', self.recover()['message'])

    def test_incompatible_head_stop_writer_and_replacement_never_clear_pending(self):
        self.interrupt(1)
        self.assert_pending(active=lambda: False)
        self.case.ref.write_bytes(samples.CHILD.encode() + b'\n')
        self.case.tip = samples.CHILD
        self.assert_pending()
        self.case.tip = samples.HEAD
        self.case.ref.write_bytes(samples.HEAD.encode() + b'\n')
        with self.case.two.open('r+b'):
            self.assert_pending()
        self.case.one.write_bytes(self.before[samples.ONE].replace(b'\r\n', b'\n'))
        self.assert_pending()
        self.case.one.write_bytes(self.before[samples.ONE])
        new = self.case.root / 'replacement'
        new.write_bytes(self.before[samples.ONE])
        new.replace(self.case.one)
        with patch.object(repair_files, '_read', wraps=repair_files._read) as read:
            self.assert_pending()
            read.assert_not_called()

    def test_corrupt_or_substituted_evidence_cannot_close_an_intent(self):
        self.interrupt(1)
        row = self.latest()
        for case in ('unknown_path', 'empty', 'branch', 'invalid_hash'):
            data = json.loads(row['evidence'])
            files = data['files']
            if case == 'unknown_path':
                files['0' * 64] = files.pop(next(iter(files)))
            elif case == 'empty':
                files.clear()
            elif case == 'branch':
                data['branch'] = 'other'
            else:
                next(iter(files.values()))[1] = 'bogus'
            with self.journal.acquire() as db, db:
                db.execute('UPDATE operations SET evidence=? WHERE id=?', (json.dumps(data), row['id']))
            self.assert_pending()
