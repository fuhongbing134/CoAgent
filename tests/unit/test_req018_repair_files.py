"""REQ-018 A16/A17/A20/A22. Synthetic Git replies, real Windows file handles."""
from dataclasses import replace
from hashlib import sha256
import mmap
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from workbench.delivery import local, repair_files as repair
from workbench.delivery.local_guard import Git
from workbench.delivery.reader import CAPTURE_BYTES, Registration, Unavailable, require

BASE, HEAD, MERGE, TREE, CHILD = (letter * 40 for letter in 'abcde')
PIN = dict(branch='feature', source=HEAD, head=HEAD, base=BASE, candidate=MERGE, tree=TREE)
ONE, TWO, THREE = 'workbench/a.py', 'workbench/src/b.py', 'workbench/c.py'
TEST, DOC, SAME = 'tests/check.py', 'docs/page.md', 'workbench/same.py'
FIX = {ONE: 'one = "改"\n', TWO: 'two = 2\n', THREE: 'three = 3\n'}


def current():
    return True


@unittest.skipUnless(os.name == 'nt', 'Requires Windows file sharing')
class RepairFileTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(temp), ProgramFiles=str(temp)))
        # Nothing invokes this marker. No child process, Git history or network.
        marker = temp / 'Git/cmd/git.exe'
        marker.parent.mkdir(parents=True)
        marker.touch()
        self.enterContext(patch.object(Git, '_invoke', self.reply))
        self.root = temp / 'checkout'
        self.meta = self.root / '.git'
        self.ref = self.meta / 'refs/heads/feature'
        self.ref.parent.mkdir(parents=True)
        (self.meta / 'objects').mkdir()
        (self.meta / 'HEAD').write_bytes(b'ref: refs/heads/feature\n')
        (self.meta / 'index').write_bytes(b'initial index')
        (self.meta / 'config').touch()
        self.ref.write_bytes(HEAD.encode() + b'\n')
        self.target = Registration.create(str(self.root), 'owner/project', 'owner')
        self.tip, self.ancestor, self.parents = HEAD, BASE, HEAD
        self.status, self.attrs = b'', b''
        self.reads = []
        self.blobs, self.trees = {}, {HEAD: {}, BASE: {}}
        for path in [ONE, TWO, THREE, TEST, DOC, SAME]:
            self.entry(BASE, path, b'unchanged\n' if path == SAME else b'old = 0\n')
            self.entry(HEAD, path, b'unchanged\n' if path == SAME else b'value = 123456789\n')
        self.one, self.two = self.root / ONE, self.root / TWO
        self.unselected = (self.root / TEST).read_bytes()

    def entry(self, version, path, data):
        oid = local._blob(data)
        self.blobs[oid] = data
        self.trees[version][path] = ['100644', oid]
        if version == self.tip:
            file = self.root / path
            file.parent.mkdir(exist_ok=True, parents=True)
            file.write_bytes(data.replace(b'\n', b'\r\n') if path == ONE else data)

    def reply(self, command, cwd, *, limit=CAPTURE_BYTES, **kwargs):
        if command[0] == 'config':
            if '--name-only' in command:
                return b'core.repositoryformatversion\0remote.origin.url\0'
            return b'core.repositoryformatversion\n0\0remote.origin.url\nhttps://github.com/owner/project\0'
        pos = command.index('--work-tree=' + str(self.root)) + 1
        name, *args = command[pos:]
        if name == 'symbolic-ref':
            return b'refs/heads/feature\n'
        if name == 'rev-parse':
            return ((TREE if args[-1] == HEAD + '^{tree}' else self.tip) + '\n').encode()
        if name == 'ls-tree':
            return b''.join(f'{mode} blob {oid}\t{p}\0'.encode() for p, (mode, oid) in self.trees[args[-1]].items())
        if name == 'ls-files':
            return b''.join(f'H {mode} {oid} 0\t{p}\0'.encode() for p, (mode, oid) in self.trees[self.tip].items())
        if name == 'status':
            return self.status + b''.join(
                f' M {path}\0'.encode() for path, (_, oid) in self.trees[self.tip].items()
                if (self.root / path).read_bytes().replace(b'\r\n', b'\n') != self.blobs[oid])
        if name == 'merge-base':
            self.assertEqual(args, [BASE, HEAD])
            return self.ancestor.encode() + b'\n'
        if name == 'check-ignore':
            return b''
        if name == 'check-attr':
            return self.attrs
        if name == 'cat-file':
            self.assertEqual(args[0], 'blob')
            self.reads.append(args[1])
            raw = self.blobs[args[1]]
            require(len(raw) <= limit, 'too_large')
            return raw
        if name == 'diff':
            if '--cached' in args:
                return b''
            self.assertIn('--no-ext-diff', args)
            self.assertIn('--no-textconv', args)
            self.assertEqual(args[-3:], [BASE, HEAD, '--'])
            result = b''.join(f'--- {p}\n+++ {p}\n'.encode() for p in self.trees[HEAD]
                              if self.trees[HEAD][p] != self.trees[BASE][p])
            require(len(result) <= limit, 'too_large')
            return result
        if name == 'log':
            return self.parents.encode() + b'\n'
        self.fail('Unexpected Git operation ' + name)

    def capture(self, **pin):
        return repair.capture(self.target, current, dict(PIN, **pin))

    def apply(self, snapshot, edits=FIX, active=current):
        repair.apply_files(self.target, active, snapshot, edits)

    def test_approved_subset_locked_and_verified_without_touching_other_files(self):
        snapshot = self.capture()
        self.assertEqual((snapshot.branch, snapshot.head, snapshot.tree), ('feature', HEAD, TREE))
        self.assertEqual(snapshot.eligible, [ONE, TWO, THREE])
        self.assertEqual(set(snapshot.files), {ONE, TWO, THREE, TEST, DOC})
        self.assertEqual(snapshot.files[ONE], 'value = 123456789\n')
        self.assertEqual(snapshot.base[DOC], 'old = 0\n')
        self.assertIn(TEST, snapshot.changes)
        self.assertNotIn(self.trees[HEAD][SAME][1], self.reads)
        original = repair._install
        before = {p: (self.root / p).read_bytes() for p in [THREE, TEST, DOC, SAME]}

        def install(file, data):
            self.assertTrue((self.meta / 'index.lock').exists())
            for path in (self.one, self.two, self.ref, self.meta / 'index'):
                with self.assertRaises(PermissionError):
                    path.write_bytes(b'concurrent')
            with self.assertRaises(PermissionError):
                self.one.rename(self.root / 'replaced')
            original(file, data)

        edits = {ONE: FIX[ONE], TWO: FIX[TWO]}
        with patch.object(repair, '_install', side_effect=install):
            self.apply(snapshot, edits)
        self.assertEqual(self.one.read_bytes(), 'one = "改"\r\n'.encode())
        self.assertEqual(self.two.read_bytes(), b'two = 2\n')
        self.assertEqual(before, {p: (self.root / p).read_bytes() for p in before})
        self.assertEqual((self.meta / 'index').read_bytes(), b'initial index')
        self.assertFalse((self.meta / 'index.lock').exists())
        repair.verify_files(self.target, current, snapshot, edits)
        self.one.write_bytes(FIX[ONE].encode())  # Same Git blob, not the approved checkout bytes.
        with self.assertRaisesRegex(Unavailable, 'changed'):
            repair.verify_files(self.target, current, snapshot, edits)

    def test_reject_wrong_branch_versions_ancestry_and_dirty_workspace(self):
        for pin in [dict(branch='other'), dict(head=CHILD), dict(source=CHILD),
                    dict(tree=CHILD), dict(candidate=None), dict(base='--other')]:
            with self.subTest(pin=pin), self.assertRaises(Unavailable):
                self.capture(**pin)
        self.ancestor = CHILD
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            self.capture()
        self.ancestor = BASE
        self.status = b'?? untracked.py\0'
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.capture()
        self.assertEqual(self.reads, [])

    def test_packed_only_branch_stops_before_collecting_files(self):
        (self.meta / 'packed-refs').write_bytes(f'{HEAD} refs/heads/feature\n'.encode())
        self.ref.unlink()
        with self.assertRaisesRegex(Unavailable, '^loose_ref$'):
            self.capture()
        self.assertEqual(self.reads, [])
        # An existing loose ref can coexist with packed history. If packed away
        # after planning, the independent write-time protection must still stop.
        self.ref.write_bytes(HEAD.encode() + b'\n')
        snapshot = self.capture()
        self.ref.unlink()
        before = self.one.read_bytes()
        with self.assertRaises(Unavailable):
            self.apply(snapshot)
        self.assertEqual(self.one.read_bytes(), before)
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_no_new_files_renames_mode_changes_or_unsafe_scope(self):
        self.entry(HEAD, 'workbench/new.py', b'x = 1')
        with self.assertRaisesRegex(Unavailable, 'selection'):
            self.capture()
        del self.trees[HEAD]['workbench/new.py']
        self.trees[BASE][ONE][0] = '100755'
        with self.assertRaisesRegex(Unavailable, 'selection'):
            self.capture()
        self.trees[BASE][ONE][0] = '100644'
        for path in ('workbench/policy.py', 'workbench/cli_permissions.py', 'workbench/remote_auth.py',
                     'workbench/token.py', 'workbench/test_all.py', 'other/code.py', '.github/workflows/ci.yml'):
            self.entry(BASE, path, b'old')
            self.entry(HEAD, path, b'new')
            with self.subTest(path=path), self.assertRaisesRegex(Unavailable, 'unsafe_path'):
                self.capture()
            del self.trees[BASE][path], self.trees[HEAD][path]
        self.assertEqual(self.reads, [])
        for i in range(4):
            self.entry(BASE, f'workbench/x{i}.py', b'old')
            self.entry(HEAD, f'workbench/x{i}.py', b'new')
        with self.assertRaisesRegex(Unavailable, 'selection'):
            self.capture()

    def test_old_new_and_edited_sensitive_or_ambiguous_bytes_stop(self):
        old = self.trees[BASE][ONE]
        self.entry(BASE, ONE, b'api_key = "example-value"')
        with self.assertRaisesRegex(Unavailable, 'sensitive'):
            self.capture()
        self.trees[BASE][ONE] = old
        for data, code in [(b'x' * 49153, 'too_large'), (b'x\x00', 'binary'),
                           (b'# coding: latin1\nx', 'binary'), (b'token = "example-value"', 'sensitive')]:
            self.entry(HEAD, TWO, data)
            with self.subTest(data=data[:16]), self.assertRaisesRegex(Unavailable, code):
                self.capture()
        self.entry(HEAD, TWO, b'x\nx\n')
        self.two.write_bytes(b'x\nx\r\n')
        with self.assertRaisesRegex(Unavailable, 'binary'):
            self.capture()

    def test_typed_and_punctuated_credentials_block_entire_review_scope(self):
        for version, path, value in (
                (BASE, ONE, b'API_KEY: str = "!fixture@123"'),
                (HEAD, ONE, b'password = "$?a!"'),
                (BASE, TEST, b"service_token: str | None = 'a?b!'"),
                (HEAD, DOC, b'{"access-key": "a@b!"}')):
            # The synthetic Git diff only lists paths, never the file context.
            old = self.blobs[self.trees[version][path][1]]
            self.entry(version, path, value + b'\n' * 10)
            with self.subTest(version=version, path=path), self.assertRaisesRegex(Unavailable, '^sensitive$'):
                self.capture()
            self.entry(version, path, old)
        snapshot = self.capture()
        before = self.one.read_bytes()
        with self.assertRaisesRegex(Unavailable, '^sensitive$'):
            self.apply(snapshot, {ONE: FIX[ONE], TWO: 'cfg["password"] = "a@b!"'})
        self.assertEqual(self.one.read_bytes(), before)

    def test_material_protects_session_credentials_and_panel_values_without_executing_source(self):
        for field in ('Cookie', 'Set-Cookie', 'SESSIONID', 'session_key', 'SID', 'auth', 'GITHUB_PAT',
                      'SSH_PASSPHRASE', 'passcode', 'DB_PASS', '密码', '口令', '令牌', '私钥', '签名密钥',
                      '授权码', 'preview_id', 'plan_id', 'panel_id', 'delivery_version'):
            with self.subTest(field=field), self.assertRaisesRegex(Unavailable, '^sensitive$'):
                repair.check_material(f'{field} = ("demo", "!fixture")')
        for value in ('ab12' * 8, 'cd34' * 16, 'Basic ZGVtbzp0ZXN0', 'eyJdemo.eyJfixture.example',
                      'Ｃｏｏｋｉｅ: id=example'):
            with self.subTest(kind=len(value)), self.assertRaisesRegex(Unavailable, '^sensitive$'):
                repair.check_material(value)
        repair.check_material('def authorized(session):\n    pass\n', 'a' * 40)

    def test_blob_mismatch_and_hidden_repository_eol_change_stop_before_review(self):
        oid = self.trees[BASE][ONE][1]
        with patch.dict(self.blobs, {oid: b'other bytes\n'}), self.assertRaisesRegex(Unavailable, 'changed'):
            self.capture()
        self.entry(BASE, ONE, b'old = 0\r\n')
        with self.assertRaisesRegex(Unavailable, 'binary'):
            self.capture()

    def test_reject_all_edits_before_any_write_when_one_invalid(self):
        snapshot = self.capture()
        original = self.one.read_bytes()
        for bad in ({TEST: 'pass'}, {DOC: 'new'}, {SAME: 'new'}, {'../other.py': 'new'},
                    {TWO: snapshot.files[TWO]}, {TWO: ' '}, {TWO: 'x\r\n'}, {TWO: '\ufeffx'},
                    {TWO: 'x' * 49153}, {TWO: 'password="example123"'}):
            with self.subTest(path=next(iter(bad))), self.assertRaises(Unavailable):
                self.apply(snapshot, {ONE: FIX[ONE], **bad})
            self.assertEqual(self.one.read_bytes(), original)
        self.assertEqual((self.root / TEST).read_bytes(), self.unselected)
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_registration_index_attributes_and_identity_drift_prevent_write(self):
        snapshot = self.capture()
        before = self.one.read_bytes()
        with self.assertRaisesRegex(Unavailable, 'root'):
            repair.apply_files(replace(self.target, account='other'), current, snapshot, FIX)
        (self.meta / 'index').write_bytes(b'new index')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.apply(snapshot)
        (self.meta / 'index').write_bytes(b'initial index')
        self.attrs = b'workbench/a.py\0filter\0custom\0'
        with self.assertRaisesRegex(Unavailable, 'attributes'):
            self.apply(snapshot)
        self.attrs = b''
        replacement = self.root / 'other'
        replacement.write_bytes(self.two.read_bytes())
        replacement.replace(self.two)
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.apply(snapshot)
        self.assertEqual(self.one.read_bytes(), before)

    def test_existing_writer_writable_mapping_and_user_edit_stop_batch(self):
        snapshot = self.capture()
        before = self.one.read_bytes()
        with self.two.open('r+b') as writer:
            with self.assertRaisesRegex(Unavailable, '^busy$'):
                self.apply(snapshot)
            mapped = mmap.mmap(writer.fileno(), 0, access=mmap.ACCESS_WRITE)
        with mapped, self.assertRaises(Unavailable):
            self.apply(snapshot)
        self.two.write_bytes(b'my edit')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.apply(snapshot)
        self.assertEqual(self.two.read_bytes(), b'my edit')
        self.assertEqual(self.one.read_bytes(), before)

    def test_hardlink_in_second_target_blocks_whole_batch(self):
        snapshot = self.capture()
        before = self.one.read_bytes()
        link = self.root / 'linked'
        try:
            link.hardlink_to(self.two)
        except PermissionError:
            self.skipTest('This Windows process cannot create hard links')
        with self.assertRaises(Unavailable):
            self.apply(snapshot)
        self.assertEqual(self.one.read_bytes(), before)
        self.assertEqual(link.read_bytes(), b'value = 123456789\n')

    def test_interruption_distinguishes_written_unknown_unwritten_and_never_rolls_back(self):
        snapshot = self.capture()
        original = repair._install
        last = (self.root / THREE).read_bytes()

        def partial(file, data):
            if data == FIX[TWO].encode():
                file.seek(0)
                file.write(b'partial')
                raise OSError('local error, not for display')
            original(file, data)

        with patch.object(repair, '_install', side_effect=partial), self.assertRaises(repair.WriteInterrupted) as ctx:
            self.apply(snapshot)
        error = ctx.exception
        self.assertEqual(str(error), 'write_interrupted')
        self.assertEqual((error.written, error.unknown, error.unwritten), ([ONE], [TWO], [THREE]))
        self.assertEqual(self.one.read_bytes(), 'one = "改"\r\n'.encode())
        self.assertTrue(self.two.read_bytes().startswith(b'partial'))
        self.assertEqual((self.root / THREE).read_bytes(), last)
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_stop_before_first_or_between_files_and_postcheck_failure(self):
        snapshot = self.capture()
        with self.assertRaisesRegex(Unavailable, 'expired'):
            self.apply(snapshot, active=lambda: False)
        original = repair._install
        active = True

        def stop(file, data):
            nonlocal active
            original(file, data)
            active = False

        with patch.object(repair, '_install', side_effect=stop), self.assertRaises(repair.WriteInterrupted) as ctx:
            self.apply(snapshot, active=lambda: active)
        self.assertEqual(ctx.exception.written, [ONE])
        self.assertEqual(ctx.exception.unwritten, [TWO, THREE])
        self.assertEqual(ctx.exception.unknown, [])
        self.one.write_bytes(b'value = 123456789\r\n')
        fresh = self.capture()

        def unrelated(file, data):
            original(file, data)
            self.status = b'?? user-file\0'

        with patch.object(repair, '_install', side_effect=unrelated), self.assertRaises(repair.WriteInterrupted) as ctx:
            self.apply(fresh, {ONE: FIX[ONE]})
        self.assertEqual(ctx.exception.written, [ONE])

    def test_r3_plan_requires_same_signatures_and_exact_git_entries(self):
        snapshot = self.capture()
        edits = {ONE: FIX[ONE]}
        self.apply(snapshot, edits)
        info = self.one.stat()
        signatures = {ONE: dict(device=info.st_dev, file=info.st_ino, digest=sha256(self.one.read_bytes()).hexdigest())}
        entries = {ONE: ['100644', local._blob(edits[ONE].encode())]}
        plan = dict(branch='feature', head=HEAD, index=snapshot.index, signatures=signatures, entries=entries,
                    files=[dict(path=ONE, status='modified')], paths=[ONE])
        repair.verify_plan(snapshot, edits, plan)
        for altered in [dict(head=CHILD), dict(paths=[TEST]),
                        dict(entries={ONE: ['100644', local._blob(self.one.read_bytes())]}),
                        dict(signatures={}), dict(files=[]), dict(branch='other'), dict(index='different')]:
            with self.subTest(changed=list(altered)), self.assertRaisesRegex(Unavailable, 'changed'):
                repair.verify_plan(snapshot, edits, dict(plan, **altered))

    def test_new_unrelated_edit_before_next_write_stops_remaining_files(self):
        snapshot = self.capture()
        original = repair._install

        def unrelated(file, data):
            original(file, data)
            (self.root / SAME).write_bytes(b'user edit\n')

        with patch.object(repair, '_install', side_effect=unrelated), self.assertRaises(repair.WriteInterrupted) as ctx:
            self.apply(snapshot)
        self.assertEqual(ctx.exception.written, [ONE])
        self.assertEqual(ctx.exception.unwritten, [TWO, THREE])
        self.assertEqual((self.root / SAME).read_bytes(), b'user edit\n')
        self.assertEqual(self.two.read_bytes(), b'value = 123456789\n')

    def test_post_commit_read_checks_only_direct_child_and_entire_tree(self):
        snapshot = self.capture()
        self.apply(snapshot)
        # Model a previous independently confirmed action only by changing read fixtures.
        self.trees[CHILD] = dict(self.trees[HEAD])
        for path, text in FIX.items():
            self.entry(CHILD, path, text.encode())
        self.tip = CHILD
        self.ref.write_bytes(CHILD.encode() + b'\n')
        (self.meta / 'index').write_bytes(b'child index')
        repair.verify_commit(self.target, current, snapshot, FIX, CHILD)
        for parents in (BASE, HEAD + ' ' + BASE):
            self.parents = parents
            with self.assertRaisesRegex(Unavailable, 'changed'):
                repair.verify_commit(self.target, current, snapshot, FIX, CHILD)
        self.parents = HEAD
        self.entry(CHILD, SAME, b'unapproved\n')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            repair.verify_commit(self.target, current, snapshot, FIX, CHILD)


class MaterialChecks(unittest.TestCase):
    def test_model_maps_keys_values_hints_and_diffs_use_one_screen(self):
        repair.check_material({ONE: 'values = 3\n'}, 'Python 编译错误 · workbench/a.py · 第 2 行')
        for item in ({ONE: 'ＡＰＩ_ＫＥＹ: str = "a!@"'}, {'token="!?"': 'plain text'},
                     '+settings["passwd"] = "!?!"', 'Authorization: Basic ?!', 'ghp_' + 'x' * 32,
                     {ONE: ['unknown']}):
            with self.subTest(kind=type(item)), self.assertRaisesRegex(Unavailable, '^sensitive$'):
                repair.check_material({ONE: 'value = 2'}, item)
