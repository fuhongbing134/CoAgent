"""REQ-022. Exercise real Windows handles on disposable, independent files."""
from contextlib import ExitStack, nullcontext
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import os
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workbench.adapters import member_files as files

if os.name == 'nt':
    from workbench.adapters import member_commit_windows as native
    from workbench.adapters import workspace_files_windows as win

OLD = b'ORIGINAL-0123456789'
NEW = 'NEW-DATA'


def request(call, op, name='a.txt', text=None):
    args = {'path': name}
    if text is not None:
        args['text'] = text
    return call({'name': op, 'arguments': args})


def security(path):
    """Self-relative owner, group and DACL including protection and inheritance."""
    api = C.WinDLL('advapi32', use_last_error=True).GetFileSecurityW
    api.argtypes = [W.LPCWSTR, W.DWORD, C.c_void_p, W.DWORD, C.POINTER(W.DWORD)]
    size = W.DWORD()
    api(str(path), 7, None, 0, C.byref(size))
    data = C.create_string_buffer(size.value)
    if not api(str(path), 7, data, len(data), C.byref(size)):
        raise C.WinError(C.get_last_error())
    return data.raw


def metadata(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_nlink, info.st_birthtime_ns,
            info.st_file_attributes, security(path))


class Sample(unittest.TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.base = Path(self.stack.enter_context(TemporaryDirectory())).resolve()
        self.root = self.base / 'project'
        self.root.mkdir()
        self.target = self.root / 'a.txt'
        self.target.write_bytes(OLD)
        self.other = self.root / 'a.txt.tmp'
        self.other.write_bytes(b'unrelated')

    def begin(self, name='a.txt', mode='write', *, pre_read=True):
        folder = self.base / f'log{len(list(self.base.iterdir()))}'
        folder.mkdir()
        self.folder = folder
        self.call = self.stack.enter_context(files.journal(
            self.root, folder, mode, lambda op, args: nullcontext()))
        if pre_read:
            reply = request(self.call, 'read_file', name)
            self.assertFalse(reply['isError'], reply)
            self.assertEqual(reply['content'][0]['text'].encode(), (self.root / name).read_bytes())

    def edit(self, status, text=NEW, name='a.txt'):
        reply = request(self.call, 'edit_file', name, text)
        self.assertEqual(reply['isError'], status in ('refused', 'unknown'), reply)
        row = files.receipts(self.folder)[-1]
        self.assertEqual(row['status'], status, reply)
        if status in ('refused', 'unknown'):
            self.assertIsNone(row['after'])
        else:
            self.assertEqual(row['after'], sha256(text.encode()).hexdigest())
        return reply['content'][0]['text']

    def tearDown(self):
        self.assertEqual(self.other.read_bytes(), b'unrelated')


@unittest.skipUnless(os.name == 'nt', 'Windows project file channel')
class FileCommitTests(Sample):
    def test_exact_text_identity_and_acl(self):
        for value in ('long' * 512, '', '\ufeff中文\r\n\n🙂\r', 'z', '字' * 349525 + 'x', NEW):
            with self.subTest(size=len(value.encode())):
                old = self.target.read_bytes()
                before = metadata(self.target)
                self.begin()
                self.edit('edited', value)
                self.assertEqual(metadata(self.target), before)
                self.assertEqual(self.target.read_bytes(), value.encode())
                self.assertEqual(set(self.root.iterdir()), {self.target, self.other})
                self.assertEqual(files.receipts(self.folder)[1]['before'], sha256(old).hexdigest())
                reread = request(self.call, 'read_file')
                self.assertEqual(reread['content'][0]['text'], value)

    def test_protected_dacl_owner_and_creation_time_remain_bound_to_original(self):
        # Convert inherited access to explicit access on this disposable file only.
        program = Path(os.environ['SYSTEMROOT']) / 'System32' / 'icacls.exe'
        subprocess.run([str(program), str(self.target), '/inheritance:d'], check=True,
                       capture_output=True, timeout=10)
        before = metadata(self.target)
        self.assertTrue(int.from_bytes(before[-1][2:4], 'little') & 0x1000)
        self.begin()
        self.edit('edited')
        self.assertEqual(metadata(self.target), before)
        self.assertEqual(self.target.read_bytes(), NEW.encode())

    def test_same_text_no_write_and_no_second_use(self):
        self.begin()
        before = metadata(self.target), self.target.stat().st_mtime_ns
        with patch.object(files, '_write_verified', side_effect=AssertionError):
            self.edit('unchanged', OLD.decode())
            self.edit('refused')
        self.assertEqual(before, (metadata(self.target), self.target.stat().st_mtime_ns))
        self.assertEqual(self.target.read_bytes(), OLD)

    def test_wrong_baseline_or_mode(self):
        for pre_read, name, mode in [(False, 'a.txt', 'write'), (True, 'A.txt', 'write'),
                                     (True, 'a.txt', 'read')]:
            with self.subTest(pre_read=pre_read, name=name, mode=mode):
                self.begin(pre_read=pre_read, mode=mode)
                self.edit('refused', name=name)
                self.assertEqual(self.target.read_bytes(), OLD)

    def test_replaced_directory_with_same_file(self):
        here = self.root / 'sub'
        here.mkdir()
        self.target.rename(here / self.target.name)
        self.begin('sub/a.txt')
        moved = here.rename(self.root / 'previous')
        here.mkdir()
        (moved / 'a.txt').rename(here / 'a.txt')
        self.edit('refused', name='sub/a.txt')
        self.assertEqual((here / 'a.txt').read_bytes(), OLD)

    def test_root_rechecked_on_every_call_after_read(self):
        setter = win.kernel.SetFileAttributesW
        setter.argtypes = [W.LPCWSTR, W.DWORD]
        old = self.root.stat().st_file_attributes
        for attr in (stat.FILE_ATTRIBUTE_HIDDEN, stat.FILE_ATTRIBUTE_SYSTEM):
            for op in ('read_file', 'create_file', 'edit_file'):
                with self.subTest(attr=attr, op=op):
                    self.begin()
                    self.assertTrue(setter(str(self.root), attr))
                    try:
                        name = 'new.txt' if op == 'create_file' else 'a.txt'
                        reply = request(self.call, op, name, None if op == 'read_file' else NEW)
                        self.assertTrue(reply['isError'])
                        self.assertEqual(files.receipts(self.folder)[-1]['status'], 'refused')
                        self.assertFalse((self.root / 'new.txt').exists())
                        self.assertEqual(self.target.read_bytes(), OLD)
                    finally:
                        self.assertTrue(setter(str(self.root), old))

    def test_attributes_changed_after_relative_open_or_unavailable_directory_permission(self):
        setter = win.kernel.SetFileAttributesW
        setter.argtypes = [W.LPCWSTR, W.DWORD]
        sub = self.root / 'sub'
        sub.mkdir()
        target = self.target.rename(sub / 'a.txt')
        tm, create = native._apis()
        for path in (self.root, sub):
            for failure in ('hidden', 'denied', 'other_id'):
                with self.subTest(path=path.name, failure=failure):
                    self.begin('sub/a.txt')
                    old = path.stat().st_file_attributes
                    actual_id = native.identity
                    directories = []

                    def open_view(name, *args):
                        if name.endswith(str(path)):
                            if failure == 'denied':
                                raise PermissionError
                            if failure == 'hidden':
                                self.assertTrue(setter(str(path), stat.FILE_ATTRIBUTE_HIDDEN))
                            handle = create(name, *args)
                            directories.append(handle)
                            return handle
                        return create(name, *args)

                    def identify(handle):
                        if failure == 'other_id' and handle in directories:
                            return b'X' * 24
                        return actual_id(handle)

                    try:
                        with patch.object(native, '_apis', return_value=(tm, open_view)), \
                                patch.object(native, 'identity', identify), \
                                patch.object(files, '_write_verified', side_effect=AssertionError):
                            self.edit('refused', name='sub/a.txt')
                        self.assertEqual(target.read_bytes(), OLD)
                    finally:
                        if path.stat().st_file_attributes != old:
                            self.assertTrue(setter(str(path), old))

    def test_target_changed_despite_equal_length_and_time(self):
        self.begin()
        before = self.target.stat()
        later = b'X' * len(OLD)
        self.target.write_bytes(later)
        os.utime(self.target, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.edit('refused')
        self.assertEqual(self.target.read_bytes(), later)

    def test_write_busy_and_hardlink_after_read(self):
        self.begin()
        with self.target.open('r+b'):
            self.edit('refused')
        self.begin()
        alias = self.root / 'other.txt'
        alias.hardlink_to(self.target)
        self.edit('refused')
        self.assertEqual(self.target.read_bytes(), OLD)
        self.assertEqual(alias.read_bytes(), OLD)

    def test_extra_stream_is_not_lost(self):
        self.begin()
        ads = Path(str(self.target) + ':extra')
        ads.write_bytes(b'keep')
        self.edit('refused')
        self.assertEqual((self.target.read_bytes(), ads.read_bytes()), (OLD, b'keep'))

    def test_attributes_rechecked(self):
        set_attr = win.kernel.SetFileAttributesW
        set_attr.argtypes = [W.LPCWSTR, W.DWORD]
        for attr in (stat.FILE_ATTRIBUTE_READONLY, stat.FILE_ATTRIBUTE_SYSTEM,
                     stat.FILE_ATTRIBUTE_HIDDEN):
            with self.subTest(attr=attr):
                self.begin()
                self.assertTrue(set_attr(str(self.target), attr))
                try:
                    before = metadata(self.target)
                    self.edit('refused')
                    self.assertEqual(metadata(self.target), before)
                    self.assertEqual(self.target.read_bytes(), OLD)
                finally:
                    self.assertTrue(set_attr(str(self.target), stat.FILE_ATTRIBUTE_ARCHIVE))

    def test_bad_source_and_target_sizes_and_encoding(self):
        for raw in (b'\xff', b'zero\0', b'o' * 1048577):
            self.target.write_bytes(raw)
            self.begin(pre_read=False)
            self.assertTrue(request(self.call, 'read_file')['isError'])
            self.edit('refused')
            self.assertEqual(self.target.read_bytes(), raw)
        self.target.write_bytes(OLD)
        for new in ('字' * 349525 + 'ab', '\0', '\ud801'):
            self.begin()
            self.edit('refused', text=new)
            self.assertEqual(self.target.read_bytes(), OLD)

    def test_unsupported_never_falls_back_or_removes_read_create(self):
        for index, failure in enumerate((patch.object(native, '_volume', side_effect=ValueError),
                                         patch.object(native, '_apis', side_effect=OSError),
                                         patch.object(native, 'identity', return_value=None))):
            with self.subTest(index=index), failure:
                self.begin()
                self.assertIn('NTFS', self.edit('refused'))
                self.assertEqual(self.target.read_bytes(), OLD)
                self.begin()
                name = f'new{index}.txt'
                self.assertFalse(request(self.call, 'create_file', name, 'new')['isError'])
                self.assertTrue(request(self.call, 'create_file', name, 'again')['isError'])
                self.assertEqual((self.root / name).read_bytes(), b'new')

    def test_volume_type_name_and_transaction_capability_independently_required(self):
        for kind, name, flags in ((4, 'NTFS', 0x200000), (3, 'ReFS', 0x200000), (3, 'NTFS', 0)):
            def fake_volume(handle, label, n, serial, component, caps, fs, size):
                C.cast(caps, C.POINTER(W.DWORD))[0] = flags
                fs.value = name
                return 1

            with self.subTest(kind=kind, name=name, flags=flags), \
                    patch.object(win.kernel, 'GetDriveTypeW', return_value=kind), \
                    patch.object(win.kernel, 'GetVolumeInformationByHandleW', fake_volume), \
                    patch.object(native, '_apis', side_effect=AssertionError):
                self.begin()
                self.edit('refused')
                self.assertEqual(self.target.read_bytes(), OLD)
