"""Exercise the real daily PowerShell entry with a harmless capture command."""
import contextlib
import io
import json
import os
from pathlib import Path
from unittest.mock import patch
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
POWERSHELL = shutil.which('powershell.exe')


class DirectStartupTests(unittest.TestCase):
    def test_root_argument_preserves_value_and_rejects_duplicate_or_partial_switch(self):
        import web_chat as web
        with patch.object(web, 'startup_server') as start, patch.object(web, 'serve'), \
             patch.object(web.chat_runtime, 'pin_chat_cli'), contextlib.redirect_stderr(io.StringIO()):
            for value in (None, '', r'C:\中文 project', '--port=9999'):
                extra = [] if value is None else ['--codex-git-root=' + value]
                with patch('sys.argv', ['web_chat.py', *extra]):
                    web.main()
                self.assertEqual(start.call_args.kwargs['codex_git_root'], value)
                self.assertEqual(start.call_args.args[0], 8765)
            start.reset_mock()
            for args in (['--codex-git-root'], ['--codex-git-r=bad'],
                         ['--codex-git-root=a', '--codex-git-root=b']):
                with patch('sys.argv', ['web_chat.py', *args]), self.assertRaises(SystemExit):
                    web.main()
            start.assert_not_called()


@unittest.skipUnless(POWERSHELL, 'Windows PowerShell is required')
class DailyStartupTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.database = self.root / 'existing database.db'
        self.database.write_bytes(b'synthetic marker, not an application database')
        self.record = self.root / 'captured.json'
        self.capture = self.root / 'capture.ps1'
        target = str(self.record).replace("'", "''")
        self.capture.write_text(
            "[pscustomobject]@{arguments=@($args | ForEach-Object { [string]$_ });database=$env:AGENT_BRIDGE_DB;"
            "recovery=$env:AGENT_EXECUTION_RECOVERY;deadline=$env:AGENT_A4_DEADLINE;"
            "seconds=$env:AGENT_A4_WAIT_SECONDS;version=$PSVersionTable.PSVersion.ToString()} "
            "| ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath '" + target + "'\nexit 0\n",
            encoding='ascii')
        self.env = os.environ.copy()
        for key in ('AGENT_BRIDGE_DB', 'AGENT_EXECUTION_RECOVERY', 'AGENT_A4_DEADLINE', 'AGENT_A4_WAIT_SECONDS'):
            self.env.pop(key, None)

    def launch(self, *extra):
        return subprocess.run([POWERSHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
            '-File', str(ROOT / 'start_workbench.ps1'), '-Python', str(self.capture),
            '-Database', str(self.database), '-Port', '8879', *extra], env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=20)

    def test_existing_database_and_defaults_reach_the_service_command(self):
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        record = json.loads(self.record.read_text(encoding='utf-8-sig'))
        self.assertEqual(record['arguments'], ['-u', '-B', str(ROOT / 'web_chat.py'), '--port', '8879'])
        # PowerShell can preserve a junction in TEMP that Path.resolve() expands.
        self.assertTrue(Path(record['database']).is_absolute())
        self.assertTrue(Path(record['database']).samefile(self.database))
        self.assertEqual((record['recovery'], record['deadline'], record['seconds']), ('1', '1', '180'))
        self.assertTrue(record['version'].startswith('5.1.'), record['version'])
        self.assertEqual(self.database.read_bytes(), b'synthetic marker, not an application database')

    def test_git_root_is_one_native_argument_and_never_another_option(self):
        # A .ps1 capture cannot detect the quoting applied at the native boundary.
        shutil.copy(ROOT / 'start_workbench.ps1', self.root)
        (self.root / 'web_chat.py').write_text(
            'import json, sys\nprint(json.dumps(sys.argv[1:]))\n', encoding='ascii')
        directory = str(self.root / '中文 project')
        for value, expected in ((directory, directory), (directory + '\\', directory + '/'),
                                ('', ''), ('--port=9999', '--port=9999'), ('bad" path', '')):
            with self.subTest(value=value):
                result = subprocess.run([POWERSHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy',
                    'Bypass', '-File', str(self.root / 'start_workbench.ps1'), '-Python', sys.executable,
                    '-Database', str(self.database), '-Port', '8879', '-CodexGitRoot', value],
                    env=self.env, capture_output=True, timeout=20)
                self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
                self.assertEqual(json.loads(result.stdout.splitlines()[-1]),
                                 ['--port', '8879', '--codex-git-root=' + expected])

    def test_delivery_defaults_to_read_only_and_accepts_only_explicit_subsets(self):
        registration = ('-DeliveryRoot', str(self.root), '-DeliveryRepo', 'owner/repo', '-DeliveryAccount', 'owner')
        for extra, expected in [((), []), (('-MergeCheck',), ['--merge-check']),
                                (('-MergeCheck', '-DeliveryActions'), ['--merge-check', '--delivery-actions']),
                                (('-DeliveryActions',), ['--delivery-actions']),
                                (('-DeliveryActions', '-AllowedActions', 'branch,commit,push,pr'),
                                 ['--delivery-actions=branch,commit,push,pr']),
                                (('-DeliveryActions', '-MergeCheck', '-DeliveryB1', '-AllowedActions', 'commit,push'),
                                 ['--merge-check', '--delivery-b1', '--delivery-actions=commit,push']),
                                (('-DeliveryActions', '-AllowedActions', 'commit,pr'), ['--delivery-actions=commit,pr'])]:
            result = self.launch(*registration, *extra)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            args = json.loads(self.record.read_text(encoding='utf-8-sig'))['arguments']
            self.assertEqual(args[5:], ['--delivery-root=' + str(self.root), '--delivery-repo=owner/repo',
                                        '--delivery-account=owner', *expected])
        for extra in [('-MergeCheck',), ('-DeliveryActions',), (*registration, '-AllowedActions', 'commit'),
                      (*registration, '-DeliveryB1', '-DeliveryActions'),
                      (*registration, '-DeliveryB1', '-MergeCheck'),
                      (*registration, '-DeliveryB1', '-MergeCheck', '-DeliveryActions', '-AllowedActions', 'push'),
                      (*registration, '-DeliveryActions', '-AllowedActions', 'branch'),
                      (*registration, '-DeliveryActions', '-AllowedActions', 'merge')]:
            self.assertNotEqual(self.launch(*extra).returncode, 0)

    def test_explicit_disable_and_custom_wait_are_preserved(self):
        self.env.update(AGENT_EXECUTION_RECOVERY='0', AGENT_A4_DEADLINE='0', AGENT_A4_WAIT_SECONDS='300')
        result = self.launch()
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
        record = json.loads(self.record.read_text(encoding='utf-8-sig'))
        self.assertEqual((record['recovery'], record['deadline'], record['seconds']), ('0', '0', '300'))

    def test_missing_database_is_not_created_and_service_is_not_invoked(self):
        self.database = self.root / 'missing.db'
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.database.exists())
        self.assertFalse(self.record.exists())

    def test_invalid_recovery_value_does_not_start_the_service(self):
        self.env['AGENT_EXECUTION_RECOVERY'] = 'true'
        self.assertNotEqual(self.launch().returncode, 0)
        self.assertFalse(self.record.exists())
