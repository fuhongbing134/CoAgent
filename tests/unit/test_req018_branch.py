"""Local branch creation. Use only disposable repos, fake users and a private operation journal."""
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from workbench.delivery import branch, branch_backup
from workbench.delivery.actions import Actions
from workbench.delivery.local_guard import Git
from workbench.delivery.reader import Registration, Unavailable, _environment
from workbench.delivery.service import DeliveryService


GIT = Path(os.environ.get('ProgramFiles', '')) / 'Git/cmd/git.exe'


class BranchPolicyTests(unittest.TestCase):
    def test_names_compatible_with_later_delivery(self):
        for name in ('feat/20261219-153026', 'fix/a.b-c_1', 'work'):
            self.assertEqual(branch._name(name), 'refs/heads/' + name)
        for name in ('main', 'MAin', 'HEAD', '-d', 'x/y.lock', 'x/.hidden', 'x/../y', 'bad name',
                     'a//b', 'a.', 'a\\b', 'a\nb', 'a' * 161, 'feature/CON', 'fix/aux.txt'):
            with self.subTest(name=name), self.assertRaises(Unavailable):
                branch._name(name)

    def test_agent_and_unresolved_occupation_prevent_changes(self):
        import web_chat as web
        with patch.object(web, 'read_occupancy_snapshot', return_value=[dict(blocked=True)]) as read:
            with patch.dict(web.ACTIVE_RUNS, {1: {'cancel_requested': True}}):
                with self.assertRaisesRegex(Unavailable, 'branch_busy'), web._branch_guard():
                    self.fail()
                read.assert_not_called()
            with self.assertRaisesRegex(Unavailable, 'branch_busy'), web._branch_guard():
                self.fail()
            read.return_value = []
            with web._branch_guard():
                self.assertTrue(web._BRANCH_GATE.locked())
            self.assertFalse(web._BRANCH_GATE.locked())


@unittest.skipUnless(os.name == 'nt' and GIT.is_file(), 'Requires Git for Windows')
class BranchTests(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(self.base)))
        self.root = self.base / 'workspace'
        self.root.mkdir()
        self.meta = self.root / '.git'
        self.git('init', '-b', 'main')
        self.git('config', 'user.name', 'Fixture')
        self.git('config', 'user.email', 'local@example.org')
        self.git('remote', 'add', 'origin', 'https://github.com/fixture/offline.git')
        self.file = self.root / 'tracked.txt'
        self.file.write_bytes(b'base\n')
        self.git('add', '--all')
        self.git('commit', '-m', 'base')
        self.head = self.git('rev-parse', 'HEAD')
        self.target = Registration.create(str(self.root), 'fixture/offline', 'fixture')
        self.service = DeliveryService(self.target, 'fixture', (1, 2))
        self.panel = dict(panel_id='a' * 32, conversation_id='test', delivery_version=self.service.view('test')['version'])
        self.fields = dict(action='branch', name='feat/20261219-123456', head=self.head)
        self.actions = self.boot()

    def git(self, *args):
        return subprocess.run([GIT, *args], cwd=self.root, env=_environment(GIT),
                              capture_output=True, check=True, timeout=10).stdout.decode().strip()

    def boot(self, allowed=('commit', 'branch')):
        return Actions(self.service, allowed=allowed, directory=self.base / 'journal', branch_guard=nullcontext)

    def request(self, command, **fields):
        return self.actions.handle(command, self.panel | fields, lambda room: self.root)

    def preview(self):
        return self.request('preview', **self.fields)['preview_id']

    def test_dirty_tree_keep_files_and_index(self):
        self.file.write_bytes(b'local work')
        new = self.root / 'notes.txt'
        new.write_bytes(b'untracked notes')
        index = (self.meta / 'index').read_bytes()
        state = self.request('inspect')
        self.assertEqual(state['branch'], 'main')
        self.assertTrue(state['can_create_branch'])
        self.assertEqual(len(state['files']), 2)
        preview = self.request('preview', **self.fields)
        self.assertNotIn('local work', preview['summary'])
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        result = self.request('confirm', preview_id=preview['preview_id'])
        self.assertEqual(result['status'], 'verified')
        self.assertEqual(self.git('branch', '--show-current'), self.fields['name'])
        self.assertEqual(self.git('rev-parse', 'main'), self.head)
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual((self.meta / 'index').read_bytes(), index)
        self.assertEqual((new.read_bytes(), self.file.read_bytes()), (b'untracked notes', b'local work'))
        self.assertEqual(self.git('for-each-ref', 'refs/remotes'), '')
        self.assertEqual(self.request('inspect')['files'], state['files'])
        with self.assertRaisesRegex(Unavailable, 'stale'):
            self.request('confirm', preview_id=preview['preview_id'])

    def test_clean_custom_name_cancel_then_confirm(self):
        self.fields.update(name='fix/custom')
        ticket = self.preview()
        self.request('cancel', preview_id=ticket)
        with self.assertRaisesRegex(Unavailable, 'stale'):
            self.request('confirm', preview_id=ticket)
        self.assertEqual(self.git('branch', '--format=%(refname:short)'), 'main')
        result = self.request('confirm', preview_id=self.preview())
        self.assertIn('fix/custom', result['message'])
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(self.git('rev-parse', 'HEAD'), self.head)
        self.assertEqual(self.git('rev-parse', '--abbrev-ref', 'HEAD'), 'fix/custom')

    def test_backup_clean_and_restore_all_changes_on_same_base(self):
        self.git('config', 'core.autocrlf', 'true')
        removed = self.root / '已移除.txt'
        removed.write_bytes(b'remove\r\n')
        self.git('add', '--all')
        self.git('commit', '-m', 'another file')
        self.head = self.git('rev-parse', 'HEAD')
        self.fields.update(mode='backup', head=self.head)
        removed.unlink()
        self.file.write_bytes(b'work in progress\r\n')
        new = self.root / 'notes' / '笔记 [1].md'
        new.parent.mkdir()
        new.write_bytes(b'personal notes')
        (self.meta / 'info/exclude').write_bytes(b'ignored.*\n')
        ignored = self.root / 'ignored.txt'
        ignored.write_bytes(b'do not touch')
        preview = self.request('preview', **self.fields)
        self.assertNotIn('personal notes', preview['summary'])
        self.assertIn('移出工作区', preview['summary'])
        self.assertFalse((self.base / 'journal/branch-backups').exists())
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        receipt = self.request('confirm', preview_id=preview['preview_id'])
        self.assertEqual(receipt['status'], 'verified')
        self.assertEqual(self.git('branch', '--show-current'), self.fields['name'])
        self.assertEqual(self.git('rev-parse', 'main'), self.head)
        self.assertEqual(self.git('status', '--porcelain'), '')
        self.assertEqual(ignored.read_bytes(), b'do not touch')
        self.assertTrue(removed.is_file())
        self.assertFalse(new.exists())
        self.actions = self.boot()
        self.assertEqual(self.request('inspect')['backup_id'], receipt['backup_id'])
        folder = self.base / 'journal/branch-backups' / receipt['backup_id']
        self.assertIn(self.head, (folder / 'README.md').read_text(encoding='utf-8'))
        self.assertEqual((folder / 'files/tracked.txt').read_bytes(), b'work in progress\r\n')
        self.assertEqual((folder / 'files/notes/笔记 [1].md').read_bytes(), b'personal notes')
        self.git('apply', '--check', '--whitespace=nowarn', str(folder / 'changes.patch'))
        self.git('apply', '--whitespace=nowarn', str(folder / 'changes.patch'))
        self.assertFalse(removed.exists())
        self.assertEqual(new.read_bytes(), b'personal notes')
        self.assertEqual(self.file.read_bytes(), b'work in progress\r\n')

    def test_backup_rejects_unverified_and_empty_inputs(self):
        self.fields.update(mode='backup')
        with self.assertRaisesRegex(Unavailable, 'backup_empty'):
            self.preview()
        for path, data, code in [('.env', b'private', 'unsafe_path'), ('unsafe.db', b'x', 'unsafe_path'),
                                 ('file.txt', b'\0', 'binary'), ('x.md', b'github_pat_' + b'j' * 36, 'sensitive'),
                                 ('big.txt', b'w' * (1024**2 + 1), 'too_large')]:
            item = self.root / path
            item.write_bytes(data)
            with self.subTest(path=path), self.assertRaisesRegex(Unavailable, code):
                self.preview()
            self.assertEqual(item.read_bytes(), data)
            item.unlink()
        self.assertEqual(self.git('branch', '--show-current'), 'main')

    def test_backup_limits_and_extra_data_stream(self):
        self.fields.update(mode='backup')
        note = self.root / 'note.txt'
        note.write_bytes(b'default stream')
        stream = Path(str(note) + ':private')
        stream.write_bytes(b'other stream')
        with self.assertRaisesRegex(Unavailable, 'branch_stream'):
            self.preview()
        self.assertEqual(stream.read_bytes(), b'other stream')
        for i in range(100):
            (self.root / f'{i}.txt').touch()
        with self.assertRaisesRegex(Unavailable, 'branch_backup'):
            self.preview()
        self.assertEqual(self.git('branch', '--show-current'), 'main')

    def test_backup_rejects_missing_parent(self):
        folder = self.root / 'missing'
        folder.mkdir()
        item = folder / 'test.md'
        item.write_bytes(b'file')
        self.git('add', '--all')
        self.git('commit', '-m', 'folder')
        item.unlink()
        folder.rmdir()
        self.fields.update(mode='backup', head=self.git('rev-parse', 'HEAD'))
        with self.assertRaisesRegex(Unavailable, 'unsafe_path'):
            self.preview()
        self.assertFalse(folder.exists())

    def test_conflicts_are_not_silently_cleared(self):
        self.git('switch', '-c', 'conflict')
        self.file.write_bytes(b'other\n')
        self.git('commit', '-a', '-m', 'other')
        self.git('switch', 'main')
        self.file.write_bytes(b'current\n')
        self.git('commit', '-a', '-m', 'current')
        with self.assertRaises(subprocess.CalledProcessError):
            self.git('merge', 'conflict')
        self.fields.update(mode='backup', head=self.git('rev-parse', 'HEAD'))
        before = self.file.read_bytes()
        with self.assertRaisesRegex(Unavailable, 'in_progress'):
            self.preview()
        self.assertTrue(self.git('ls-files', '-u'))
        self.assertEqual(self.file.read_bytes(), before)

    def test_reconcile_validates_originals_even_when_patch_is_intact(self):
        self.fields.update(mode='backup')
        self.file.write_bytes(b'be careful')
        with patch.object(self.actions.journal, 'finish', side_effect=OSError('lost receipt')):
            with self.assertRaisesRegex(Unavailable, 'pending'):
                self.request('confirm', preview_id=self.preview())
        self.actions = self.boot()
        backup = self.base / 'journal/branch-backups' / self.request('inspect')['backup_id']
        self.assertEqual(self.git('status', '--porcelain'), '')
        (backup / 'files/tracked.txt').write_bytes(b'bad copy')
        self.assertEqual(self.request('reconcile')['status'], 'denied')
        self.assertTrue((backup / 'changes.patch').is_file())

    def test_backup_detects_same_length_and_time_edit_and_does_not_clean_on_storage_failure(self):
        self.fields.update(mode='backup')
        self.file.write_bytes(b'work1')
        stamp = self.file.stat().st_mtime_ns
        ticket = self.preview()
        self.file.write_bytes(b'work2')
        os.utime(self.file, ns=(stamp, stamp))
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.request('confirm', preview_id=ticket)
        write = branch_backup._write
        def disk_full(stack, base, name, data):
            if name == 'changes.patch':
                raise OSError('disk full')
            write(stack, base, name, data)
        with patch.object(branch_backup, '_write', side_effect=disk_full):
            with self.assertRaisesRegex(Unavailable, 'backup_failed'):
                self.request('confirm', preview_id=self.preview())
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        self.assertEqual(self.file.read_bytes(), b'work2')
        self.assertFalse(self.git('branch', '--list', self.fields['name']))

    def test_replaced_file_with_identical_bytes_is_not_removed(self):
        self.fields.update(mode='backup')
        note = self.root / 'note.txt'
        note.write_bytes(b'same')
        replacement = self.base / 'replacement.txt'
        replacement.write_bytes(b'same')
        stamp = note.stat().st_mtime_ns
        os.utime(replacement, ns=(stamp, stamp))
        verify = branch_backup.available
        def switch(journal, evidence):
            verified = verify(journal, evidence)
            os.replace(replacement, note)
            return verified
        with patch.object(branch_backup, 'available', side_effect=switch):
            with self.assertRaisesRegex(Unavailable, 'pending'):
                self.request('confirm', preview_id=self.preview())
        self.assertFalse(replacement.exists())
        self.assertEqual(note.read_bytes(), b'same')

    def test_newly_ignored_file_is_not_removed(self):
        self.fields.update(mode='backup')
        note = self.root / 'note.txt'
        note.write_bytes(b'my notes')
        verify = branch_backup.available
        def ignore(journal, evidence):
            verified = verify(journal, evidence)
            (self.meta / 'info/exclude').write_bytes(b'note.txt\n')
            return verified
        with patch.object(branch_backup, 'available', side_effect=ignore):
            with self.assertRaisesRegex(Unavailable, 'pending'):
                self.request('confirm', preview_id=self.preview())
        self.assertEqual(note.read_bytes(), b'my notes')
        self.assertEqual(self.request('reconcile')['status'], 'denied')

    def test_interrupted_cleanup_reconciles_without_repeating_and_keeps_backup(self):
        self.fields.update(mode='backup')
        self.file.write_bytes(b'original work')
        with patch.object(branch_backup, 'clean', side_effect=OSError('interrupted')) as clean:
            with self.assertRaisesRegex(Unavailable, 'pending'):
                self.request('confirm', preview_id=self.preview())
            self.actions = self.boot()
            pending = self.request('inspect')
            self.assertIn('pending', pending)
            result = self.request('reconcile')
            self.assertEqual(result['status'], 'denied')
            self.assertEqual(pending['backup_id'], result['backup_id'])
            clean.assert_called_once()
        copy = self.base / 'journal/branch-backups' / result['backup_id'] / 'files/tracked.txt'
        self.assertEqual(copy.read_bytes(), b'original work')
        self.assertEqual(self.file.read_bytes(), b'original work')
        self.assertEqual(self.git('branch', '--show-current'), self.fields['name'])

    def test_not_authorized_or_staged(self):
        self.actions = self.boot(('commit',))
        self.assertFalse(self.request('inspect')['can_create_branch'])
        with self.assertRaisesRegex(Unavailable, 'disabled'):
            self.preview()
        self.actions = self.boot()
        self.file.write_bytes(b'staged')
        self.git('add', '--all')
        self.assertIn('blocked', self.request('inspect'))
        with self.assertRaisesRegex(Unavailable, 'staged'):
            self.preview()
        self.assertEqual(self.git('show', ':tracked.txt'), 'staged')

    def test_changed_file_or_branch_refuses_old_preview(self):
        self.file.write_bytes(b'a')
        preview = self.preview()
        self.file.write_bytes(b'changed')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.request('confirm', preview_id=preview)
        preview = self.preview()
        self.git('switch', '-c', 'other')
        with self.assertRaisesRegex(Unavailable, 'branch_source'):
            self.request('confirm', preview_id=preview)
        self.assertEqual(self.git('branch', '--show-current'), 'other')
        self.assertFalse(self.git('branch', '--list', self.fields['name']))

    def test_collision_busy_and_detached(self):
        self.git('branch', 'feat/example')
        self.git('pack-refs', '--all')
        for name in ('feat/example', 'Feat/EXAMPLE', 'feat', 'feat/example/nested'):
            self.fields['name'] = name
            with self.subTest(name=name), self.assertRaisesRegex(Unavailable, 'branch_exists'):
                self.preview()
        for path in ('HEAD.lock', 'index.lock', 'MERGE_HEAD', 'rebase-merge'):
            marker = self.meta / path
            marker.touch()
            with self.subTest(path=path), self.assertRaisesRegex(Unavailable, 'in_progress|busy'):
                self.preview()
            marker.unlink()
        self.git('switch', '--detach')
        with self.assertRaises(Unavailable):
            self.preview()

    def test_partial_effect_reconciles_without_repeating(self):
        preview = self.preview()
        real = Git.run
        def interrupt(git, *args, **kwargs):
            if args[0] == 'symbolic-ref' and '-m' in args:
                raise OSError('simulated interruption')
            return real(git, *args, **kwargs)
        with patch.object(Git, 'run', interrupt), self.assertRaisesRegex(Unavailable, 'pending'):
            self.request('confirm', preview_id=preview)
        self.actions = self.boot()
        self.assertIn('pending', self.request('inspect'))
        self.assertEqual(self.request('reconcile')['status'], 'denied')
        self.assertEqual(self.git('branch', '--show-current'), 'main')
        self.assertEqual(self.git('rev-parse', self.fields['name']), self.head)
        self.assertNotIn('pending', self.request('inspect'))
