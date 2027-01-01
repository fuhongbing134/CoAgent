"""REQ-022. Failure boundaries use native transactions, never the user's workspace."""
from contextlib import nullcontext
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.unit.test_req022_file_commit import NEW, OLD, Sample, files, metadata, request

if os.name == 'nt':
    from workbench.adapters import member_commit_windows as native


def hook_commit(callback):
    manager, create = native._apis()
    shim = SimpleNamespace(
        CreateTransaction=manager.CreateTransaction, RollbackTransaction=manager.RollbackTransaction,
        CommitTransaction=lambda handle: callback(manager.CommitTransaction, handle))
    return patch.object(native, '_apis', return_value=(shim, create))


class InterruptedView:
    def __init__(self, stream, fault):
        self.stream = stream
        self.fault = fault

    def __getattr__(self, name):
        return getattr(self.stream, name)

    def write(self, data):
        if self.fault == 'space':
            raise OSError(28, 'no space')
        if self.fault == 'short':
            return self.stream.write(data[:3])
        return self.stream.write(data)

    def truncate(self):
        if self.fault == 'truncate':
            raise OSError('truncate failed')
        return self.stream.truncate()


@unittest.skipUnless(os.name == 'nt', 'Windows project file channel')
class TransactionFaults(Sample):
    def test_rollback_before_publish(self):
        real = files._write_verified
        sync = os.fsync
        original = metadata(self.target), self.target.stat().st_mtime_ns
        for failure in ('short', 'truncate', 'space', 'sync', 'verify'):
            points = []

            def write(stream, text, stamp):
                def flush(fd):
                    if failure == 'sync':
                        raise OSError('sync failed')
                    return sync(fd)

                points.append('preparing')
                with patch.object(os, 'fsync', flush):
                    digest = real(InterruptedView(stream, failure), text, stamp)
                if failure == 'verify':
                    raise OSError('cannot verify')
                return digest

            with self.subTest(failure=failure), patch.object(files, '_write_verified', write), \
                    hook_commit(lambda *_: self.fail('committed incomplete change')):
                self.begin()
                self.edit('refused')
                self.assertEqual(points, ['preparing'])
                self.assertEqual(self.target.read_bytes(), OLD)
                self.assertEqual(original, (metadata(self.target), self.target.stat().st_mtime_ns))
                self.assertEqual(set(self.root.iterdir()), {self.target, self.other})

    def test_uncertain_commit_or_readback_preserves_the_actual_version(self):
        real = files._read
        for failure, expected in [('not_published', OLD), ('lost_reply', NEW.encode()),
                                  ('readback', NEW.encode()), ('later_edit', b'X')]:
            self.target.write_bytes(OLD)
            committed = []

            def publish(commit, handle):
                if failure == 'not_published':
                    return 0
                self.assertTrue(commit(handle))
                committed.append(True)
                if failure == 'later_edit':
                    self.target.write_bytes(b'X')
                return int(failure != 'lost_reply')

            def read(stream):
                if committed and failure == 'readback':
                    raise OSError('post-commit read failed')
                return real(stream)

            with self.subTest(failure=failure), patch.object(files, '_read', read), hook_commit(publish):
                self.begin()
                self.assertIn('核对', self.edit('unknown'))
                self.assertEqual(self.target.read_bytes(), expected)
                self.assertTrue(request(self.call, 'edit_file', text='no replay')['isError'])
                self.assertEqual(self.target.read_bytes(), expected)
            self.begin()
            self.assertEqual(self.target.read_bytes(), expected)


def abrupt_exit(base, point):
    """The disposable host exits without running any Python finalizers."""
    save = files._save
    write = files._write_verified
    project = base / 'project'

    def stage(stream, text, stamp):
        if point == 'partial':
            stream.seek(0)
            stream.write(text.encode()[:3])
            os._exit(73)
        return write(stream, text, stamp)

    def publish(commit, handle):
        if point == 'before':
            os._exit(73)
        if not commit(handle):
            raise OSError('test commit failed')
        if point == 'after':
            os._exit(73)
        return 1

    def record(path, data):
        if data.get('status') == 'edited' and point == 'verified':
            os._exit(73)
        save(path, data)
        if data.get('status') == 'edited' and point == 'recorded':
            os._exit(73)

    with hook_commit(publish), patch.object(files, '_write_verified', stage), \
            patch.object(files, '_save', record), \
            files.journal(project, base / point, 'write', lambda *_: nullcontext()) as call:
        request(call, 'read_file')
        request(call, 'edit_file', text=NEW)
    raise AssertionError('exit point was not reached')


@unittest.skipUnless(os.name == 'nt', 'Windows project file channel')
class HostExitTests(Sample):
    def test_host_disappears_on_either_side_of_publish(self):
        code = ('import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); '
                'from tests.unit.test_req022_interruption import abrupt_exit; '
                'abrupt_exit(Path(sys.argv[2]), sys.argv[3])')
        for point in ('partial', 'before', 'after', 'verified', 'recorded'):
            with self.subTest(point=point):
                (self.base / point).mkdir()
                self.target.write_bytes(OLD)
                before = metadata(self.target)
                child = subprocess.run([sys.executable, '-I', '-B', '-c', code,
                                        str(Path(__file__).resolve().parents[2]), str(self.base), point],
                                       timeout=20)
                self.assertEqual(child.returncode, 73)
                expected = OLD if point in ('partial', 'before') else NEW.encode()
                self.assertEqual(self.target.read_bytes(), expected)
                self.assertEqual(metadata(self.target), before)
                self.assertEqual(set(self.root.iterdir()), {self.target, self.other})
                if point == 'recorded':
                    self.assertEqual(files.receipts(self.base / point)[-1]['status'], 'edited')
                else:
                    self.assertRaises(ValueError, files.receipts, self.base / point)
                # Start a fresh journal and only read the file. Never repair the previous run.
                self.begin()
                self.assertEqual(self.target.read_bytes(), expected)
                self.assertEqual([r['status'] for r in files.receipts(self.folder)], ['read'])
