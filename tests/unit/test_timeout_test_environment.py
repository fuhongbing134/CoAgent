"""Timeout launcher and policy checks using only temporary resources and loopback."""
from contextlib import closing, contextmanager
import json
from pathlib import Path
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tools import timeout_test_environment as environment
from workbench.prompts.context import build_agent_prompt


class TestWorkspacePolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()

    def test_three_backend_prompts_read_policy_from_isolated_directory(self):
        database = self.root / 'context.db'
        with closing(sqlite3.connect(database)) as db:
            db.executescript('''
                CREATE TABLE agents(agent_id TEXT, name TEXT);
                CREATE TABLE workbench_messages(sender_id TEXT, recipient_id TEXT,
                    content TEXT, created_at TEXT, id INTEGER, conversation_id TEXT, status TEXT);
                CREATE TABLE messages(sender_id TEXT, recipient_id TEXT,
                    content TEXT, created_at TEXT, id INTEGER, conversation_id TEXT);
            ''')
        def opened():
            db = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
            db.row_factory = sqlite3.Row
            return db
        with self.assertRaises(FileNotFoundError):
            build_agent_prompt('test', 'codex', 1, 'hello', self.workspace,
                               open_database=opened, max_messages=30, max_message_chars=3000)
        environment.prepare_workspace_policy(self.workspace)
        for agent in ('codex', 'deepseek-harness', 'grok'):
            with self.subTest(agent=agent):
                prompt = build_agent_prompt('test', agent, 1, 'hello', self.workspace,
                    open_database=opened, max_messages=30, max_message_chars=3000)
                self.assertIn(str(self.workspace), prompt)
                self.assertIn('requirements-analysis-spec', prompt)
                self.assertIn((environment.SOURCE / 'specs' / 'CODE_WRITING_SPEC.md').as_posix(), prompt)
        self.assertEqual(len(list((self.workspace / 'specs').glob('*.md'))), 8)

    def fixture_source(self):
        source = self.root / 'source'
        (source / 'specs').mkdir(parents=True)
        (source / 'AGENTS.md').write_text('[index](specs/README.md)', encoding='utf-8')
        (source / 'specs' / 'README.md').write_text('[entry](../AGENTS.md#heading)', encoding='utf-8')
        return source

    def test_repeat_and_source_refresh_preserve_task_files(self):
        source = self.fixture_source()
        user = self.workspace / 'user.txt'
        user.write_text('keep', encoding='utf-8')
        with patch.object(environment, 'SOURCE', source):
            environment.prepare_workspace_policy(self.workspace)
            first = (self.workspace / 'AGENTS.md').read_bytes()
            environment.prepare_workspace_policy(self.workspace)
            self.assertEqual((self.workspace / 'AGENTS.md').read_bytes(), first)
            (source / 'AGENTS.md').write_text('updated', encoding='utf-8')
            environment.prepare_workspace_policy(self.workspace)
        self.assertIn('updated', (self.workspace / 'AGENTS.md').read_text(encoding='utf-8'))
        self.assertEqual(user.read_text(encoding='utf-8'), 'keep')
        self.assertIn(source.as_posix() + '/AGENTS.md#heading',
                      (self.workspace / 'specs' / 'README.md').read_text(encoding='utf-8'))

    def test_modified_policy_refuses_before_updating_other_files(self):
        source = self.fixture_source()
        with patch.object(environment, 'SOURCE', source):
            environment.prepare_workspace_policy(self.workspace)
            agents = self.workspace / 'AGENTS.md'
            agents.write_text('user policy', encoding='utf-8')
            index = self.workspace / 'specs' / 'README.md'
            original = index.read_bytes()
            (source / 'specs' / 'README.md').write_text('new index', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'overwrite user policy'):
                environment.prepare_workspace_policy(self.workspace)
            self.assertEqual(agents.read_text(encoding='utf-8'), 'user policy')
            self.assertEqual(index.read_bytes(), original)

    def test_existing_unmanaged_policy_is_not_overwritten(self):
        agents = self.workspace / 'AGENTS.md'
        agents.write_text('custom entry', encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'overwrite user policy'):
            environment.prepare_workspace_policy(self.workspace)
        self.assertEqual(agents.read_text(encoding='utf-8'), 'custom entry')

    def test_hardlinked_policy_is_rejected_without_changing_original(self):
        original = self.root / 'original.md'
        original.write_text('keep original', encoding='utf-8')
        try:
            os.link(original, self.workspace / 'AGENTS.md')
        except PermissionError:
            self.skipTest('Host denies hard-link creation')
        with self.assertRaisesRegex(RuntimeError, 'share storage'):
            environment.prepare_workspace_policy(self.workspace)
        self.assertEqual(original.read_text(encoding='utf-8'), 'keep original')


def isolated_environment(root):
    env = {k: v for k, v in os.environ.items()
           if k.upper() in {'SYSTEMROOT', 'WINDIR', 'COMSPEC', 'PATH', 'PATHEXT', 'LANG'}}
    env.update(HOME=str(root), USERPROFILE=str(root), LOCALAPPDATA=str(root / 'local'),
               APPDATA=str(root / 'roaming'), TMP=str(root), TEMP=str(root), TMPDIR=str(root),
               AGENT_BRIDGE_DB=str(root / 'fixture.db'), AGENT_DOCS_SOURCE_ROOT=str(root / 'source'),
               AGENT_DOCS_DATA_ROOT=str(root / 'docs'), AGENT_DOCS_CREATE='1',
               AGENT_DOCS_CODEX_EXE=str(root / 'unused.exe'))
    return env


POWERSHELL = shutil.which('powershell.exe')


@unittest.skipUnless(POWERSHELL and os.name == 'nt', 'Requires Windows PowerShell')
class TimeoutLauncherTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix='test host ')
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.python = Path(sys._base_executable).resolve()
        self.env = isolated_environment(self.root)
        self.env['PATH'] = str(self.python.parent)
        self.script = self.root / 'start_timeout_test.ps1'
        shutil.copyfile(environment.SOURCE / self.script.name, self.script)
        tools = self.root / 'tools'
        tools.mkdir()
        shutil.copyfile(environment.__file__, tools / 'timeout_test_environment.py')
        # Supply a synthetic MCP distribution, even on hosts without an installed copy.
        package = tools / 'mcp'
        (package / 'server').mkdir(parents=True)
        (package / '__init__.py').touch()
        (package / 'server/__init__.py').touch()
        self.transport = package / 'server/fastmcp.py'
        self.transport.write_text('FastMCP = object\n', encoding='ascii')
        self.metadata = tools / 'mcp-1.9.0.dist-info/METADATA'
        self.metadata.parent.mkdir()
        self.metadata.write_text('Name: mcp\nVersion: 1.9.0\n', encoding='ascii')
        (self.root / 'AGENTS.md').touch()
        (self.root / 'specs').mkdir()
        (self.root / 'specs/README.md').touch()
        # Stop at the server boundary. Do not bind the requested port.
        (self.root / 'web_chat.py').write_text(
            'import json, sys\nfrom pathlib import Path\n'
            'AGENT_CODEX_TIMEOUT_SECONDS = AGENT_DEEPSEEK_TIMEOUT_SECONDS = AGENT_GROK_TIMEOUT_SECONDS = None\n'
            'AGENT_A4_WAIT_SECONDS = 180\n'
            'def startup_server(port, *, docs_enabled):\n'
            '    state = [sys.executable, port, docs_enabled, "--smoke-test" in sys.argv]\n'
            '    Path("capture.json").write_text(json.dumps(state), encoding="ascii")\n'
            '    raise SystemExit(0)\n', encoding='ascii')
        self.artifacts = self.root / 'local-artifacts'

    def launch(self, *args):
        return subprocess.run([POWERSHELL, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                               '-File', str(self.script), *args], cwd=self.root, env=self.env,
                              capture_output=True, timeout=30)

    def assert_rejected(self, *args):
        result = self.launch(*args)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'-Python', result.stderr)
        self.assertFalse(self.artifacts.exists())

    def test_explicit_and_default_select_one_interpreter_and_keep_switches(self):
        for args, expected in [([], [18765, False, False]),
                               (['-Python', str(self.python), '-Port', '18881', '-SmokeTest'], [18881, False, True])]:
            with self.subTest(args=args):
                if args:
                    self.env['PATH'] = str(self.root)
                result = self.launch(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                capture = self.artifacts / 'timeout-test/workspace/capture.json'
                python, *values = json.loads(capture.read_text(encoding='ascii'))
                self.assertEqual(Path(python).resolve(), self.python)
                self.assertEqual(values, expected)

    def test_no_fallback_or_artifacts_for_missing_interpreters(self):
        self.assert_rejected('-Python', str(self.root / 'absent.exe'))
        self.assert_rejected('-Python', POWERSHELL)
        no_console = self.root / 'pythonw.exe'
        no_console.touch()
        self.assert_rejected('-Python', str(no_console))
        self.env['PATH'] = str(self.root)
        self.assert_rejected()

    def test_missing_dependency_and_incompatible_version_fail_before_setup(self):
        self.metadata.write_text('Name: mcp\nVersion: 2.0.0\n', encoding='ascii')
        self.assert_rejected()
        self.transport.write_text('raise ImportError("missing FastMCP")\n', encoding='ascii')
        self.assert_rejected()

    def test_marker_conflict_keeps_diagnostic_without_host_hint(self):
        marker = self.artifacts / 'timeout-test/environment.json'
        marker.parent.mkdir(parents=True)
        marker.write_text('{}', encoding='ascii')
        result = self.launch()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(b'Test environment marker does not match', result.stderr)
        self.assertNotIn(b'Specify -Python', result.stderr)
        self.assertEqual(list(marker.parent.iterdir()), [marker])

    def test_unexpected_executable_and_virtual_environment_rejected(self):
        with self.assertRaisesRegex(ValueError, 'executable'):
            environment.check_host(self.script)
        with patch.object(sys, 'prefix', 'synthetic-venv'), self.assertRaisesRegex(ValueError, 'Virtual'):
            environment.check_host(Path(sys.executable))


class TimeoutDocumentTests(unittest.TestCase):
    def test_missing_console_output_is_rejected_before_setup(self):
        for stream in ('stdout', 'stderr'):
            with self.subTest(stream=stream), patch.object(sys, stream, None):
                with self.assertRaisesRegex(ValueError, 'console output'):
                    environment.check_host(Path(sys.executable))

    def test_smoke_checks_require_ok_nonempty_page_and_isolated_workspace(self):
        from types import SimpleNamespace

        workspace = Path('fixture-workspace')
        for status, body, directory, error in (
                (503, b'error', str(workspace), 'HTTP status'),
                (200, b'', str(workspace), 'Empty page'),
                (200, b'home', 'other', 'default task directory')):
            with self.subTest(error=error), self.assertRaisesRegex(RuntimeError, error):
                response = SimpleNamespace(status=status, read=lambda: body)
                environment.check_smoke_response(response, lambda _: directory, workspace)
        environment.check_smoke_response(
            SimpleNamespace(status=200, read=lambda: b'home'),
            lambda name: str(workspace) if name == 'test-unconfigured' else '', workspace)

    def test_disabled_server_and_normal_restart(self):
        # Use a fresh interpreter to isolate service globals and the database.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            result = subprocess.run([sys.executable, '-B', '-c',
                'from tests.unit.test_timeout_test_environment import TimeoutDocumentTests; '
                'TimeoutDocumentTests().check_servers()'], cwd=environment.SOURCE,
                env=isolated_environment(root), capture_output=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((root / 'docs').exists())
            self.assertFalse((root / 'local/CoAgent/docs-qa').exists())

    def check_servers(self):
        from http.client import HTTPConnection
        from threading import Thread
        from types import SimpleNamespace
        from workbench.documents import startup

        # The bridge only needs tool registration for this offline SQLite test.
        registrar = SimpleNamespace(tool=lambda: lambda function: function)
        sys.modules['mcp.server.fastmcp'] = SimpleNamespace(FastMCP=lambda name: registrar)
        import web_chat as web
        self.assertEqual(web.DB_PATH, Path(os.environ['HOME']) / 'fixture.db')
        web.PROJECT_DIR = Path(os.environ['HOME'])

        sentinels = [Path(os.environ[key]) for key in
                     ('AGENT_DOCS_SOURCE_ROOT', 'AGENT_DOCS_DATA_ROOT', 'AGENT_DOCS_CODEX_EXE')]
        file_events = []

        def audit(event, args):
            if event in ('open', 'os.scandir', 'os.listdir', 'os.mkdir') and isinstance(args[0], str):
                if any(Path(args[0]).is_relative_to(root) for root in sentinels):
                    file_events.append((event, args[0]))

        # This audit hook lives only in the test's dedicated child process.
        sys.addaudithook(audit)

        @contextmanager
        def serving(**options):
            with web.startup_server(0, **options) as server:
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                try:
                    def read(path, method='GET', **extra):
                        headers = {'Origin': f'http://127.0.0.1:{server.server_port}',
                                   'X-Capability-Token': web.CAPABILITY_TOKEN, **extra}
                        with closing(HTTPConnection('127.0.0.1', server.server_port, timeout=5)) as conn:
                            conn.request(method, path, headers=headers)
                            with conn.getresponse() as response:
                                return response.status, response.read()
                    yield read
                finally:
                    server.shutdown()
                    thread.join(5)
                self.assertFalse(thread.is_alive())

        def fail(stage, instance):
            if stage == 'after_retry_recovery':
                raise RuntimeError('controlled failure')

        with patch.object(startup, 'capture', return_value={}) as capture, \
                patch.object(startup, 'resolve') as resolve, \
                patch.object(web.ChatHandler, 'docs_service') as service, \
                patch('workbench.documents.generation.NativeBackend.generate') as generate:
            with self.assertRaisesRegex(RuntimeError, 'controlled failure'):
                with web.startup_server(0, docs_enabled=False, _startup_check=fail):
                    self.fail('startup should have stopped')
            with serving(docs_enabled=False) as read:
                self.assertIsNone(web.DOCS_SOURCE)
                self.assertIsNone(web.DOCS_STARTUP)
                self.assertIsNone(web.DOCS_SERVICE)
                status, page = read('/')
                self.assertEqual(status, 200)
                self.assertNotIn(b'href="/docs"', page)
                for path in ('/docs', '/api/docs/collection', '/api/docs/prepare'):
                    for method in ('GET', 'POST'):
                        self.assertEqual(read(path, method)[0], 404)
                self.assertEqual(read('/docs', Host='invalid')[0], 403)
                self.assertEqual(read('/api/docs/collection', **{'X-Capability-Token': 'wrong'})[0], 403)
                self.assertEqual(read('/api/docs/prepare', 'POST', Origin='http://wrong')[0], 403)
            capture.assert_not_called()
            service.assert_not_called()
            self.assertEqual(file_events, [])
            service.return_value.collection.return_value = {}
            with serving() as read:
                capture.assert_called_once_with(os.environ['AGENT_DOCS_SOURCE_ROOT'])
                self.assertIn(b'href="/docs"', read('/')[1])
                self.assertEqual(read('/docs')[0], 200)
                self.assertEqual(read('/api/docs/collection'), (200, b'{}'))
            service.assert_called_once()
            resolve.assert_not_called()
            generate.assert_not_called()


if __name__ == '__main__':
    unittest.main()
