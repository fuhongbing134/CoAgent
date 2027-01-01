"""Independent writers and a continuous reader around a real NTFS commit."""
from contextlib import closing
import json
import mmap
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from tests.unit.test_req022_file_commit import NEW, OLD, Sample, metadata
from tests.unit.test_req022_interruption import hook_commit

if os.name == 'nt':
    from workbench.adapters import member_commit_windows as native


_COMPETE = """
from pathlib import Path
import json, sys, os
target = Path(sys.argv[1])
incoming = target.with_name('external.txt')
before = target.read_bytes().decode()
result = [before]
for attempt in (lambda: target.write_bytes(b'X'), lambda: incoming.replace(target),
                lambda: target.unlink(), lambda: target.parent.rename(target.parent.with_name('moved'))):
    try:
        attempt()
    except OSError as error:
        result.append(error.winerror or error.errno)
    else:
        result.append(0)
print(json.dumps(result))
"""

_ATTRIBUTES = """
from pathlib import Path
import ctypes, json, sys
root = Path(sys.argv[1])
setter = ctypes.WinDLL('kernel32', use_last_error=True).SetFileAttributesW
setter.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32]
out = []
for folder in (root, root / 'sub'):
    out.append(setter(str(folder), 2))
(root / 'sub' / 'parallel.txt').write_bytes(b'OK')
print(json.dumps(out))
"""

_OBSERVE = """
from pathlib import Path
import json, sys, time
target = Path(sys.argv[1])
counts = [0, 0, 0, 0]
data = [b'0' * 100003, b'1' * 300007]
start = time.monotonic()
while time.monotonic() - start < 12:
    try:
        content = target.read_bytes()
        counts[data.index(content)] += 1
    except PermissionError:
        counts[2] += 1
    except (ValueError, OSError):
        counts[3] += 1
    if sum(counts) == 1:
        print('ready', flush=True)
    if counts[1] >= 5 or counts[3]:
        break
print(json.dumps(counts), flush=True)
"""


def child(script, path):
    return [sys.executable, '-I', '-B', '-c', script, str(path)]


@unittest.skipUnless(os.name == 'nt', 'Windows project file channel')
class CompetingEdits(Sample):
    def test_independent_process_cannot_write_replace_delete_or_move_parent_in_gap(self):
        incoming = self.root / 'external.txt'
        incoming.write_bytes(b'external')
        attempts = []

        def publish(commit, handle):
            attempts.extend(json.loads(subprocess.check_output(child(_COMPETE, self.target), timeout=10)))
            return commit(handle)

        self.begin()
        with hook_commit(publish):
            self.edit('edited')
        self.assertEqual(attempts[0], OLD.decode())
        self.assertEqual(len(attempts), 5)
        self.assertNotIn(0, attempts[1:])
        self.assertEqual(incoming.read_bytes(), b'external')
        self.assertEqual(self.target.read_bytes(), NEW.encode())
        incoming.replace(self.target)
        self.begin()
        self.assertEqual(self.target.read_bytes(), b'external')

    def test_external_write_between_guard_open_and_transaction_wins(self):
        commit = native.commit

        def change(path, guard, prepare):
            subprocess.run(child("import sys;open(sys.argv[1], 'wb').write(b'external')", path),
                           check=True, timeout=10)
            return commit(path, guard, prepare)

        self.begin()
        with patch.object(native, 'commit', change):
            self.edit('refused')
        self.assertEqual(self.target.read_bytes(), b'external')

    def test_directories_protected_until_publish_without_blocking_sibling(self):
        sub = self.root / 'sub'
        sub.mkdir()
        target = self.target.rename(sub / 'a.txt')
        sibling = sub / 'parallel.txt'
        sibling.write_bytes(b'other')
        before = [(metadata(p), p.stat().st_mtime_ns) for p in (self.root, sub)]
        attempts = []

        def publish(commit, handle):
            attempts.extend(json.loads(subprocess.check_output(child(_ATTRIBUTES, self.root), timeout=10)))
            return commit(handle)

        self.begin('sub/a.txt')
        with hook_commit(publish):
            self.edit('edited', name='sub/a.txt')
        self.assertEqual(attempts, [0, 0])
        self.assertEqual([(metadata(p), p.stat().st_mtime_ns) for p in (self.root, sub)], before)
        self.assertEqual(sibling.read_bytes(), b'OK')
        self.assertEqual(target.read_bytes(), NEW.encode())

    def test_open_mapping_rejects_edit_and_stays_usable(self):
        self.begin()
        with self.target.open('r+b') as stream:
            mapping = mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_WRITE)
        with closing(mapping):
            self.edit('refused')
            self.assertEqual(mapping[:], OLD)
            mapping[0:1] = b'X'
            mapping.flush()
        self.assertEqual(self.target.read_bytes(), b'X' + OLD[1:])

    def test_reopen_for_each_read_sees_whole_versions_and_no_missing_name(self):
        self.target.write_bytes(b'0' * 100003)
        self.begin()

        def hold(commit, handle):
            time.sleep(.08)
            return commit(handle)

        with subprocess.Popen(child(_OBSERVE, self.target), stdout=subprocess.PIPE, text=True) as reader:
            self.assertEqual(reader.stdout.readline().strip(), 'ready')
            with hook_commit(hold):
                self.edit('edited', '1' * 300007)
            reader.wait(timeout=15)
            self.assertEqual(reader.returncode, 0)
            old, new, unavailable, invalid = json.loads(reader.stdout.readline())
        self.assertGreater(old, 0)
        self.assertGreater(new, 0)
        self.assertEqual((unavailable, invalid), (0, 0))
