"""Kill only a disposable pipe client, leaving the real Windows host alive."""
from contextlib import ExitStack
from pathlib import Path
import os
import sys
import threading
import unittest
from unittest.mock import patch

from tests.unit import test_req020_file_permissions as fixtures
from tests.unit.test_req022_interruption import hook_commit
from workbench.adapters import member_files
from workbench.desktop import project_access

_CLIENT = """
import os, sys, threading, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from workbench.desktop.member_channel import connect

def exit_on_signal():
    while not Path(sys.argv[3]).exists():
        time.sleep(.01)
    os._exit(71)

with connect(sys.argv[2]) as call:
    result = call(dict(name='read_file', arguments={'path':'a.txt'}))
    assert not result['isError']
    threading.Thread(target=exit_on_signal, daemon=True).start()
    call(dict(name='edit_file', arguments={'path':'a.txt','text':'converted'}))
"""


@unittest.skipUnless(os.name == 'nt', 'Windows named pipe and managed child process')
class DisconnectedTool(unittest.TestCase):
    def test_lost_client_cannot_turn_a_real_change_into_business_success(self):
        for point in ('preparing', 'before', 'after', 'verified', 'recorded'):
            with self.subTest(point=point), ExitStack() as stack:
                case = fixtures.ProjectFixture()
                stack.callback(case.doCleanups)
                case.setUp()
                self.check_disconnect(case, point)

    def check_disconnect(self, case, point):
        signal = case.project.parent / 'exit'
        ended = threading.Event()
        ex = case.execution
        real_write, real_save = member_files._write_verified, member_files._save
        observed = []

        def client(agent, command, env, project, mode, broker):
            return [sys.executable, '-I', '-B', '-c', _CLIENT, str(Path(__file__).resolve().parents[2]),
                    broker[4], str(signal)]

        def boundary(name):
            if point == name:
                observed.append(case.file.read_bytes())
                signal.touch()
                if not ended.wait(8):
                    raise OSError('client did not exit')

        def prepare(stream, text, stamp):
            boundary('preparing')
            return real_write(stream, text, stamp)

        def publish(commit, handle):
            boundary('before')
            result = commit(handle)
            boundary('after')
            return result

        def save(path, row):
            if row.get('status') == 'edited':
                boundary('verified')
            real_save(path, row)
            if row.get('status') == 'edited':
                boundary('recorded')

        with patch('workbench.desktop.member_command.restrict', client), hook_commit(publish), \
                patch.object(member_files, '_write_verified', prepare), patch.object(member_files, '_save', save), \
                case.host.command(case.run_info, [], {'env': {}}) as command:
            ex.result = ex.process.run(command, cwd=ex.member_grant.working_folder, timeout=12)
            ended.set()
        self.assertEqual((ex.result.returncode, ex.result.exit_evidence), (71, 'confirmed'))
        self.assertEqual(observed, [b'original' if point in ('preparing', 'before') else b'converted'])
        self.assertEqual(case.file.read_bytes(), b'converted')
        self.assertEqual([row['status'] for row in ex.member_files], ['read', 'edited', 'unknown'])
        self.assertTrue(ex.member_write_uncertain)
        self.assertEqual(project_access.file_outcome(ex, 'model says success', 'completed')[1], 'failed')
        self.assertEqual(list(case.project.iterdir()), [case.file])
