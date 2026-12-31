"""The Windows member tools run as isolated stdio processes over synthetic projects."""
from contextlib import ExitStack, nullcontext
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workbench.adapters import member_files


@unittest.skipUnless(os.name == 'nt', 'Windows handle-relative file operations')
class MemberFilesTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.project = base / 'project'
        self.folder = base / 'receipts'
        self.project.mkdir()
        self.folder.mkdir()
        self.source = self.project / 'note.txt'
        self.source.write_bytes(b'first\r\n')

    def start(self, mode='write'):
        from workbench.desktop import member_channel

        self.server = self.enterContext(ExitStack())
        started = Event()
        execution = SimpleNamespace(process=None, member_role='ordinary')

        # Popen has no managed job. Only admit this exact child on the real host pipe.
        def child_only(process, handle):
            return (started.wait(5) and self.child.poll() is None
                    and ctypes.windll.kernel32.GetProcessId(ctypes.c_void_p(handle)) == self.child.pid)

        self.server.enter_context(patch.object(member_channel, '_member', child_only))
        channel = self.server.enter_context(member_channel.serve(
            execution, self.project, self.folder, mode, lambda op, args: nullcontext()))
        self.child = subprocess.Popen(
            [sys.executable, '-I', '-B', member_files.__file__, channel, str(self.project), str(self.folder), mode],
            cwd=self.project, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(self.stop)
        started.set()

    def stop(self):
        if self.child.stdin.closed:
            return
        try:
            out, err = self.child.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.communicate()
            raise
        finally:
            self.server.close()
        self.assertEqual((self.child.returncode, out, err), (0, b'', b''))

    def request(self, method, **params):
        line = dict(jsonrpc='2.0', id=3, method=method, params=params)
        self.child.stdin.write(json.dumps(line).encode() + b'\n')
        self.child.stdin.flush()
        response = json.loads(self.child.stdout.readline())
        self.assertEqual(response['id'], 3)
        return response['result']

    def call(self, op, path, text=None, refused=False):
        args = dict(path=path)
        if text is not None:
            args['text'] = text
        reply = self.request('tools/call', name=op, arguments=args)
        self.assertIs(reply['isError'], refused, (op, path))
        return reply['content'][0]['text']

    def records(self):
        self.stop()
        return member_files.receipts(self.folder)

    def test_no_standalone_file_operations_without_a_live_host(self):
        message = dict(jsonrpc='2.0', id=1, method='tools/call', params=dict(
            name='create_file', arguments=dict(path='new.txt', text='no')))
        for channel in (['0-' + '0' * 32], ['invalid'], []):
            with self.subTest(channel=channel):
                result = subprocess.run(
                    [sys.executable, '-I', '-B', member_files.__file__, *channel,
                     str(self.project), str(self.folder), 'write'],
                    cwd=self.project, input=json.dumps(message).encode() + b'\n',
                    capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stdout, result.stderr), (2, b'', b''))
                self.assertEqual(list(self.project.iterdir()), [self.source])
                self.assertEqual(self.source.read_bytes(), b'first\r\n')
                self.assertEqual(list(self.folder.iterdir()), [])

    def test_real_stdio_read_edit_create(self):
        (self.project / 'docs').mkdir()
        self.start()
        self.assertIn('tools', self.request('initialize')['capabilities'])
        self.assertEqual([t['name'] for t in self.request('tools/list')['tools']],
                         ['read_file', 'create_file', 'edit_file'])
        self.assertEqual('first\r\n', self.call('read_file', 'note.txt'))
        self.call('edit_file', 'note.txt', '新')
        self.call('create_file', 'docs/新.md', '新文档')
        self.assertEqual('新文档', self.call('read_file', r'docs\新.md'))
        rows = self.records()
        self.assertEqual([row['status'] for row in rows], ['read', 'edited', 'created', 'read'])
        self.assertEqual(self.source.read_bytes(), '新'.encode())
        self.assertEqual(rows[1]['before'], sha256(b'first\r\n').hexdigest())
        self.assertEqual(rows[1]['after'], sha256(self.source.read_bytes()).hexdigest())
        self.assertEqual(rows[2]['after'], rows[3]['before'])
        self.assertNotIn('新文档', str(rows))

    def test_read_only_and_no_deletion(self):
        self.start('read')
        self.assertEqual([t['name'] for t in self.request('tools/list')['tools']], ['read_file'])
        self.call('read_file', 'note.txt')
        self.call('edit_file', 'note.txt', 'second', refused=True)
        self.call('create_file', 'other.txt', 'other', refused=True)
        self.call('delete_file', 'note.txt', refused=True)
        self.assertEqual([r['status'] for r in self.records()], ['read'] + 3 * ['refused'])
        self.assertEqual(self.source.read_bytes(), b'first\r\n')
        self.assertFalse((self.project / 'other.txt').exists())

    def test_create_refused_on_first_call_in_read_mode(self):
        self.start('read')
        self.call('create_file', 'other.txt', 'other', refused=True)
        self.assertEqual([(r['operation'], r['status']) for r in self.records()], [('create_file', 'refused')])
        self.assertEqual(list(self.project.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), b'first\r\n')

    def test_unknown_action_is_not_an_edit_even_with_write_permission(self):
        self.start()
        self.call('delete_file', 'note.txt', 'replace', refused=True)
        self.assertEqual([(r['operation'], r['status']) for r in self.records()], [('invalid', 'refused')])
        self.assertEqual(list(self.project.iterdir()), [self.source])
        self.assertEqual(self.source.read_bytes(), b'first\r\n')

    def test_baseline_is_necessary(self):
        self.start()
        self.call('edit_file', 'note.txt', 'second', refused=True)
        self.assertEqual(self.source.read_bytes(), b'first\r\n')

    def test_never_overwrite_with_create(self):
        self.start()
        self.call('create_file', 'note.txt', 'second', refused=True)
        self.assertEqual(self.source.read_bytes(), b'first\r\n')

    def test_external_change_pauses_subsequent_operations(self):
        self.start()
        self.call('read_file', 'note.txt')
        self.source.write_bytes(b'other\r\n')
        self.call('edit_file', 'note.txt', 'second', refused=True)
        self.assertEqual(self.source.read_bytes(), b'other\r\n')
        self.call('create_file', 'new.txt', 'content', refused=True)
        self.assertFalse((self.project / 'new.txt').exists())
        self.assertEqual([r['status'] for r in self.records()], ['read', 'refused', 'refused'])

    def test_baseline_is_single_use(self):
        self.start()
        self.call('read_file', 'note.txt')
        self.call('edit_file', 'note.txt', 'first\r\n')
        self.call('edit_file', 'note.txt', 'second', refused=True)
        self.assertEqual([r['status'] for r in self.records()],
                         ['read', 'unchanged', 'refused'])

    def test_replaced_same_content_and_mtime_requires_new_review(self):
        self.start()
        self.call('read_file', 'note.txt')
        stamp = self.source.stat()
        previous = self.source.with_suffix('.old')
        self.source.rename(previous)
        self.source.write_bytes(previous.read_bytes())
        os.utime(self.source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.call('edit_file', 'note.txt', 'other', refused=True)
        self.assertEqual(previous.read_bytes(), self.source.read_bytes())

    def test_linked_parent_directory_is_not_followed(self):
        outside = self.project.parent / 'other'
        outside.mkdir()
        try:
            (self.project / 'docs').symlink_to(outside, target_is_directory=True)
        except OSError as error:
            if getattr(error, 'winerror', None) == 1314:
                self.skipTest('Windows symbolic links not available')
            raise
        self.start()
        self.call('create_file', 'docs/sample.txt', 'other', refused=True)
        self.assertEqual(list(outside.iterdir()), [])

    def test_oversize_writes_rejected_before_creation(self):
        self.start()
        self.call('create_file', 'sample.txt', 'a' * (1024 * 1024 + 1), refused=True)
        self.assertFalse((self.project / 'sample.txt').exists())

    def test_no_absolute_escape_hidden_sensitive_link_or_binary(self):
        outside = self.project.parent / 'outside.txt'
        outside.write_text('outside')
        os.link(outside, self.project / 'hard.txt')
        for name in ('hidden.txt', 'token.txt', '.env', '.git', 'account', 'history.db', 'binary'):
            (self.project / name).write_bytes(b'x' if name != 'binary' else b'abc\0xyz')
        self.assertTrue(ctypes.windll.kernel32.SetFileAttributesW(str(self.project / 'hidden.txt'), 2))
        denied = (str(outside), '../outside.txt', 'hard.txt', 'hidden.txt', 'token.txt', '.env',
                  '.git', 'account', 'history.db', 'binary', 'note.txt:stream', 'note.txt.')
        for i, name in enumerate(denied):
            with self.subTest(path=name):
                self.folder = self.project.parent / str(i)
                self.folder.mkdir()
                self.start()
                self.call('read_file', name, refused=True)
                self.assertEqual([row['status'] for row in self.records()], ['refused'])
        self.folder = self.project.parent / 'guard'
        self.folder.mkdir()
        self.start()
        self.call('create_file', '../other.txt', 'other', refused=True)
        self.assertEqual(outside.read_text(), 'outside')
        self.assertFalse((outside.parent / 'other.txt').exists())

    def test_corrupt_spec_digests_fail_at_the_journal_reader(self):
        (self.project / 'specs').mkdir()
        (self.project / 'specs' / 'units.md').write_bytes(b'original rule')
        self.start('read')
        self.call('read_file', 'specs/units.md')
        row, = self.records()
        self.assertEqual(row['after'], sha256(b'original rule').hexdigest())
        for digest in ('x', 1):
            with self.subTest(digest=digest):
                damaged = dict(row, before=digest, after=digest)
                (self.folder / '000001.json').write_text(json.dumps(damaged), encoding='utf-8')
                with self.assertRaises(ValueError):
                    member_files.receipts(self.folder)

    def test_missing_last_receipt_is_not_an_unused_tool(self):
        self.start()
        self.call('read_file', 'note.txt')
        self.stop()
        (self.folder / '000001.json').unlink()
        with self.assertRaises(ValueError):
            member_files.receipts(self.folder)

    def test_receipts_gate_file_tasks_and_do_not_change_the_protocol(self):
        from unittest.mock import Mock
        from workbench.desktop.project_access import file_outcome
        from workbench.workers.dispatch import worker_reply
        for mode, rows in [('read', []), ('write', ['read']), ('write', ['created', 'unknown']),
                           ('write', ['refused']), ('read', ['edited'])]:
            execution = SimpleNamespace(member_role='collaborator', member_files_mode=mode,
                                        member_files=[{'status': s} for s in rows])
            text, state = file_outcome(execution, 'done', 'completed')
            self.assertEqual(state, 'failed')
            self.assertIn('不能确认任务完成', text)
        for mode, action in [('read', 'read'), ('write', 'created'), ('write', 'edited'), ('write', 'unchanged')]:
            execution = SimpleNamespace(member_role='collaborator', member_files_mode=mode,
                                        member_files=[{'status': action, 'path': 'note.txt'}],
                                        result=object(), session_validation=object())
            original = 'summary\n' + chr(96)*3 + 'agent-collaboration\n{}\n' + chr(96)*3
            text, state = file_outcome(execution, original, 'completed')
            run = dict(execution=execution, collaboration=('job', 'call'))
            stage = Mock()
            result = worker_reply(1, text, state, active_run=lambda m:run, stage_collaboration_reply=stage,
                                  update_workbench_message=Mock())
            self.assertEqual((result.text, result.status), (original, 'completed'))
            self.assertIn('note.txt', stage.call_args.args[-1])
            self.assertTrue(stage.call_args.args[-1].endswith(original))
            self.assertEqual(file_outcome(execution, original, 'cancelled')[1], 'cancelled')

    def test_no_start_distinct_from_unused_or_incomplete_tool(self):
        with self.assertRaises(ValueError):
            member_files.receipts(self.folder)
        self.start()
        self.request('tools/list')
        self.assertEqual(self.records(), [])
        (self.folder / '000001.pending').write_text('{}')
        with self.assertRaises(ValueError):
            member_files.receipts(self.folder)
