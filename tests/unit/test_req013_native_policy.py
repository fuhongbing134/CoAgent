"""REQ-013 native policy regressions; no credentials or external endpoints."""
from concurrent.futures import ThreadPoolExecutor
import gzip
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.adapters import parallel_policy as policy
from workbench.adapters.grok_adapter import command as grok_command


def codex_command(prepared, directory):
    return [prepared.executable, *prepared.args, 'exec', '--sandbox', 'read-only', '--cd', prepared.cwd,
            '--ephemeral', '--json', '--skip-git-repo-check', '--output-last-message',
            str(directory / 'codex-answer.txt'), '-']


class NativePolicyTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.exe = self.root / 'fixture.exe'
        self.exe.write_bytes(b'unknown fixture')
        self.env = {'USERPROFILE': str(self.root)}

    def test_bounded_model_and_effort_arguments(self):
        for agent in ('codex', 'grok'):
            self.assertEqual(policy.model_arguments(agent), ())
            self.assertEqual(policy.model_arguments(agent, 'default', 'default'), ())
            for args in (('--help', None), ('', None), (None, False), (None, 'default '), ([], {})):
                with self.assertRaises(ValueError):
                    policy.model_arguments(agent, *args)
        with self.assertRaises(ValueError):
            policy.model_arguments('codex', 'grok-4.6')
        with self.assertRaises(ValueError):
            policy.model_arguments('deepseek_harness')
        self.assertEqual(policy.model_arguments('codex', 'gpt-6-sol', 'high'),
                         ('--model', 'gpt-6-sol', '-c', 'model_reasoning_effort="high"'))
        self.assertEqual(policy.model_arguments('grok', 'grok-4.7', 'low'),
                         ('--model', 'grok-4.7', '--reasoning-effort', 'low'))

    def test_unknown_image_and_unsupported_historical_arguments_fail_before_probe(self):
        self.assertFalse(policy.verified_binary('codex', self.exe))
        self.assertFalse(policy.verified_binary('codex', self.root / 'missing.exe'))
        with patch.object(policy, '_probe') as probe:
            with self.assertRaises(RuntimeError):
                policy.prepare_text_policy('codex', self.exe, self.root, self.env)
            for agent, digest in policy.VERIFIED_BINARIES.items():
                with patch.object(policy, '_binary_digest', return_value=digest):
                    self.assertTrue(policy.verified_binary(agent, self.exe))
                    self.assertFalse(policy.verified_binary('other', self.exe))
                    if agent == 'codex':
                        with self.assertRaises(RuntimeError):
                            policy.prepare_text_policy('codex', self.exe, self.root, self.env, effort='high')
            probe.assert_not_called()

    def test_original_codex_default_cannot_switch_build_after_preparation(self):
        with patch.object(policy, '_binary_digest', return_value=policy.VERIFIED_BINARIES['codex']), \
                patch.object(policy, '_probe', side_effect=['shell_tool stable true', '[]', 'shell_tool stable false', '[]']):
            prepared = policy.prepare_text_policy('codex', self.exe, self.root, self.env)
        self.assertIsNone(prepared.catalog_path)
        with patch.object(policy, '_binary_digest', return_value=policy.CODEX_01773_SHA256):
            with self.assertRaises(RuntimeError):
                prepared.check()

    def test_codex_catalog_source_and_contents_are_both_checked(self):
        with patch.object(policy, '_binary_digest', return_value=policy.CODEX_01773_SHA256), \
                patch.object(policy, '_probe', side_effect=['shell_tool stable true', '{"models":[]}']):
            self.assertTrue(policy.verified_binary('codex', self.exe))
            self.assertFalse(policy.verified_binary('grok', self.exe))
            with self.assertRaisesRegex(RuntimeError, 'unknown Codex model catalog'):
                policy.prepare_text_policy('codex', self.exe, self.root, self.env, policy_dir=self.root)
        with patch.object(policy, '_probe', return_value='{"models":[]}'), \
                patch.object(policy, 'CODEX_01773_BUNDLED_SHA256', hashlib.sha256(b'{"models":[]}').hexdigest()):
            with self.assertRaisesRegex(RuntimeError, 'unverified Codex model catalog'):
                policy._restricted_catalog(self.exe, self.root, self.env, lambda: False, self.root)
        self.assertFalse((self.root / 'r6-model-catalog.json').exists())

    def test_enabled_and_ambiguous_tools_fail_closed(self):
        for features, servers in (
                ('shell_tool stable true', '[]'),
                ('shell_tool stable false', '[{"name":"test","enabled":true}]'),
                ('shell_tool stable true\nshell_tool stable false', '[]'),
                ('shell_tool stable false', '[{"name":"test","enabled":true},{"name":"test","enabled":false}]')):
            with patch.object(policy, '_probe', side_effect=[features, servers]), self.assertRaises(RuntimeError):
                policy._codex_fingerprint(self.exe, [], self.root, self.env, lambda: False)

    def test_grok_inspection_and_deny_all_command_share_frozen_arguments(self):
        inspection = json.dumps(dict(hooks=[], plugins=[], mcpServers=[], lspServers=[],
                                     configSources={'layers': []},
                                     permissions={'managedSettingsExists': False, 'managedSettingsActive': False}))
        with patch.object(policy, '_binary_digest', return_value=policy.VERIFIED_BINARIES['grok']), \
                patch.object(policy, '_probe', return_value=inspection) as probe:
            prepared = policy.prepare_text_policy('grok', self.exe, self.root, self.env,
                                                  model='grok-4.6', effort='medium')
            prepared.check()
        args = ['--model', 'grok-4.6', '--reasoning-effort', 'medium']
        self.assertEqual(probe.call_args.args[1][-6:], [*args, 'inspect', '--json'])
        command = grok_command(str(self.exe), self.root / 'prompt', self.root, 'session', True) + args
        self.assertEqual(len(prepared.check_command(command)), 64)
        for changed in (command[:-4], command[:-1] + ['high'], command + ['--allow', 'Bash']):
            with self.assertRaises(RuntimeError):
                prepared.check_command(changed)


class ParallelRecheckTests(unittest.TestCase):
    def test_ultra_rejection_aborts_waiting_peer_with_zero_business_starts(self):
        gate = policy.ParallelLaunchGate()
        started = []

        def grok():
            gate.wait(lambda: False)
            started.append('grok')

        with ThreadPoolExecutor(max_workers=1) as workers:
            other = workers.submit(grok)
            try:
                with gate.condition:
                    self.assertTrue(gate.condition.wait_for(lambda: gate.arrived == 1, timeout=2))
                with self.assertRaisesRegex(RuntimeError, 'Ultra'), \
                        patch.object(policy, '_verified_digest', return_value=policy.CODEX_01773_SHA256):
                    policy.prepare_text_policy('codex', 'fixture', '.', {}, model='gpt-6.3-astra', effort='ultra')
                    started.append('codex')
            finally:
                gate.abort()  # Same cleanup as workers.dispatch.invoke_collaboration.
            with self.assertRaisesRegex(RuntimeError, 'parallel preparation cancelled'):
                other.result(timeout=2)
        self.assertEqual(started, [])
        self.assertFalse(gate.released)

    def test_both_recheck_after_arrival_and_neither_proceeds_before_peer(self):
        gate, checking, allow = policy.ParallelLaunchGate(), threading.Event(), threading.Event()

        def slow_check():
            checking.set()
            self.assertTrue(allow.wait(3))

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(gate.wait, lambda: False, revalidate=slow_check)
            with gate.condition:
                self.assertTrue(gate.condition.wait_for(lambda: gate.arrived == 1, timeout=2))
            self.assertFalse(checking.is_set())
            second = workers.submit(gate.wait, lambda: False, revalidate=lambda: None)
            self.assertTrue(checking.wait(2))
            self.assertFalse(first.done())
            self.assertFalse(second.done())
            allow.set()
            first.result(timeout=3)
            second.result(timeout=3)
        self.assertTrue(gate.released)
        with self.assertRaisesRegex(RuntimeError, 'already used'):
            gate.wait(lambda: False)

    def test_no_release_until_both_local_checks_complete(self):
        gate = policy.ParallelLaunchGate()
        finished, resume = threading.Event(), threading.Event()

        def confirm():
            self.assertEqual(gate.checked, 2)
            finished.set()
            self.assertTrue(resume.wait(3))

        with ThreadPoolExecutor(max_workers=2) as workers:
            slow = workers.submit(gate.wait, lambda: False, revalidate=lambda: confirm)
            fast = workers.submit(gate.wait, lambda: False, revalidate=lambda: lambda: None)
            try:
                self.assertTrue(finished.wait(2))
                with gate.condition:
                    self.assertTrue(gate.condition.wait_for(lambda: gate.confirmed == 1, timeout=1))
                    self.assertFalse(gate.released)
                self.assertFalse(fast.done())
            finally:
                resume.set()
            slow.result(timeout=3)
            fast.result(timeout=3)
        self.assertTrue(gate.released)

    def test_cancellation_during_recheck_aborts_both_routes(self):
        gate, cancelled = policy.ParallelLaunchGate(), threading.Event()
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(gate.wait, cancelled.is_set, revalidate=lambda: None)
            second = workers.submit(gate.wait, lambda: False, revalidate=cancelled.set)
            for participant in (first, second):
                with self.assertRaises(RuntimeError):
                    participant.result(timeout=3)
        self.assertFalse(gate.released)

    def test_waiting_route_catalog_or_cli_state_drift_starts_neither_business_process(self):
        for change in ('catalog', 'features', 'picker'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temporary:
                self.check_drift(Path(temporary).resolve(), change)

    def test_withdrawal_after_first_probe_before_peer_finishes_starts_neither(self):
        for change in ('late_codex', 'late_grok'):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temporary:
                self.check_drift(Path(temporary).resolve(), change)

    def check_drift(self, root, change):
        from workbench.execution.execution_runtime import Execution
        from workbench.execution.web_runs import run_managed_process
        from workbench.storage.database_schema import ensure_schema
        from workbench.agents.model_settings import defaults

        gate = policy.ParallelLaunchGate()
        settings = defaults()
        env = {'CODEX_HOME': str(root)}
        menu = root / 'models_cache.json'
        args = ()
        grok_args, grok_env = (), {'GROK_HOME': str(root)}
        if change == 'late_grok':
            settings['agents']['grok'].update(model='grok-4.7', effort='xhigh')
            grok_args = policy.model_arguments('grok', 'grok-4.7', 'xhigh')
            row = dict(id='grok-4.7', hidden=False, supports_reasoning_effort=True, reasoning_efforts=['xhigh'])
            menu.write_text(json.dumps(dict(grok_version='1.0.77', models={'grok-4.7': {'info': row}})), encoding='utf8')
        if change in ('picker', 'late_codex'):
            settings['agents']['codex'].update(model='gpt-6.3-astra', effort='max')
            args = policy.model_arguments('codex', 'gpt-6.3-astra', 'max')
            menu.write_text(json.dumps(dict(client_version='0.177.3', models=[
                dict(slug='gpt-6.3-astra', visibility='list', supported_reasoning_levels=[dict(effort='max')])
            ])), encoding='utf8')
        db = root / 'isolated.db'
        ensure_schema(db)
        catalog = root / 'catalog.json'
        catalog.write_bytes(b'initial')
        digest = hashlib.sha256(catalog.read_bytes()).hexdigest()
        exe = root / 'fixture.exe'
        exe.write_bytes(b'fixture')
        codex = policy.NativeTextPolicy('codex', str(exe), args, 'initial', str(root), env, lambda: False,
                                       binary_sha256=policy.CODEX_01773_SHA256, catalog_path=catalog)
        grok = policy.NativeTextPolicy('grok', str(exe), grok_args, 'initial', str(root), grok_env, lambda: False,
                                      model_args=grok_args, binary_sha256=policy.VERIFIED_BINARIES['grok'])
        commands = [codex_command(codex, root),
                    grok_command(str(exe), root / 'prompt', root, None, True) + list(grok_args)]
        images = {'codex': codex.binary_sha256, 'grok': grok.binary_sha256}

        def inspect_peer(target):
            if change == 'late_' + target and gate.arrived == 2:
                # Withdraw the faster side's choice while its peer is still
                # inspecting the CLI. Both agents must be stopped at the gate.
                with gate.condition:
                    self.assertTrue(gate.condition.wait_for(lambda: gate.checked == 1, timeout=1))
                    self.assertFalse(gate.released)
                cleared = (dict(client_version='0.177.3', models=[]) if target == 'codex'
                           else dict(grok_version='1.0.77', models={}))
                menu.write_text(json.dumps(cleared), encoding='utf8')
            return 'initial'

        with (patch('workbench.execution.recovery.REGISTRY'),
              patch('workbench.execution.execution_runtime.ManagedProcess',
                    side_effect=AssertionError('business launch after withdrawal')) as business_process,
              patch('workbench.adapters.model_selection.capability',
                    side_effect=lambda agent, *a, **kw: ('1.0.77' if agent == 'grok' else '0.177.3', True)),
              patch('workbench.adapters.codex_diagnostics.cli_version', return_value='fixture'),
              patch.object(policy, 'CODEX_01773_CATALOG_SHA256', digest),
              patch.object(policy, '_verified_digest', side_effect=lambda agent, path: images[agent]),
              patch.object(policy, '_codex_fingerprint', return_value='initial') as cli_state,
              patch.object(policy, '_probe', return_value='{}'),
              patch.object(policy, '_grok_empty', side_effect=lambda *_: inspect_peer('codex')),
              ThreadPoolExecutor(max_workers=2) as workers):
            if change == 'late_grok':
                cli_state.side_effect = lambda *_: inspect_peer('grok')
            runs = {}
            for index, agent in enumerate(('codex', 'grok')):
                execution = Execution(db, instance_id='fixture', agent_id=agent, conversation_id='room',
                                      working_directory=root, source_kind='workbench', message_id=index + 1,
                                      model_settings=settings)
                execution.parallel_launch_gate = gate
                runs[index] = dict(execution=execution, agent_id=agent)
            first = workers.submit(run_managed_process, 0, commands[0], runs.get, cwd=root, env=env,
                                   native_text_policy=codex)
            try:
                with gate.condition:
                    self.assertTrue(gate.condition.wait_for(lambda: gate.arrived == 1, timeout=2))
                if change == 'catalog':
                    catalog.write_bytes(b'changed')
                elif change == 'picker':
                    menu.write_text('{"client_version":"0.177.3","models":[]}', encoding='utf8')
                elif change == 'features':
                    cli_state.return_value = 'changed'
                second = workers.submit(run_managed_process, 1, commands[1], runs.get, cwd=root, env=grok_env,
                                        native_text_policy=grok)
                if change == 'late_grok':
                    first, second = second, first
                with self.assertRaisesRegex(RuntimeError, 'catalog changed|configuration changed|目录不支持'):
                    first.result(timeout=3)
                with self.assertRaisesRegex(RuntimeError, 'parallel preparation cancelled'):
                    second.result(timeout=3)
                self.assertFalse(gate.released)
                business_process.assert_not_called()
            finally:
                gate.abort()
            for run in runs.values():
                self.assertTrue(run['execution'].finish('failed'))


@unittest.skipUnless(os.name == 'nt' and os.environ.get('REQ013_NATIVE_LOOPBACK') == '1',
                     'opt-in Windows native policy check using a synthetic local endpoint')
class NativeLoopbackTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='req013-local-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        profile = self.root / 'profile'
        self.cwd = self.root / 'empty'
        self.home = profile / '.codex'
        temp = self.root / 'tmp'
        for directory in (self.home, profile / '.grok', self.cwd, temp):
            directory.mkdir(parents=True)
        self.env = {key: os.environ[key] for key in ('PATH', 'SYSTEMROOT', 'WINDIR', 'PATHEXT', 'COMSPEC',
                    'SYSTEMDRIVE', 'OS', 'PROCESSOR_ARCHITECTURE', 'NUMBER_OF_PROCESSORS') if key in os.environ}
        self.env.update(CODEX_HOME=str(self.home), GROK_HOME=str(profile / '.grok'), USERPROFILE=str(profile),
                        HOME=str(profile), APPDATA=str(profile), LOCALAPPDATA=str(profile), TEMP=str(temp),
                        TMP=str(temp), NO_PROXY='127.0.0.1,localhost', GROK_DISABLE_AUTOUPDATER='1')

    def test_grok_local_inspection(self):
        for model, effort in (('grok-4.6', 'high'), ('grok-4.7', 'medium')):
            prepared = policy.prepare_text_policy('grok', shutil.which('grok.exe'), self.cwd, self.env,
                                                  model=model, effort=effort)
            prepared.check()

    def test_missing_codex_cache_uses_offline_catalog_in_private_home(self):
        menu = policy.offline_codex_menu(shutil.which('codex.exe'))
        self.assertIn('ultra', menu['gpt-6.3-astra'])
        self.assertNotIn('persistent', menu['gpt-6.3-astra'])
        self.assertNotIn('ultra', menu['gpt-6-luna'])
        self.assertNotIn('gpt-reserve', menu)

    def test_codex_01773_declares_no_tools_and_uses_selected_arguments(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"data":[],"models":[]}')

            def do_POST(self):
                raw = self.rfile.read(int(self.headers['Content-Length']))
                if self.headers.get('Content-Encoding') == 'gzip':
                    raw = gzip.decompress(raw)
                requests.append(json.loads(raw))
                # Stop at outbound payload inspection. No generated answer or tool call.
                self.send_response(400)
                self.end_headers()

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        self.addCleanup(runner.join, 2)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        (self.home / 'config.toml').write_text(f"""
model_provider = "r6_fixture"
[model_providers.r6_fixture]
name = "R6 synthetic local endpoint"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
[mcp_servers.fixture]
command = "not-a-real-command.exe"
""", encoding='utf-8')
        for model, effort in ((None, None), ('gpt-6.1-sol', 'high'), ('gpt-6-sol', 'medium'),
                              ('gpt-6.3-astra', 'max')):
            directory = self.root / str(model)
            directory.mkdir()
            prepared = policy.prepare_text_policy('codex', shutil.which('codex.exe'), self.cwd, self.env,
                                                  policy_dir=directory, model=model, effort=effort)
            self.assertEqual(prepared.binary_sha256, policy.CODEX_01773_SHA256)
            self.assertIn('mcp_servers.fixture.enabled=false', prepared.args)
            prepared.check()
            # An empty user cache must not start another CLI during joint confirmation.
            from workbench.adapters.model_selection import client_menu
            with patch('workbench.adapters.model_selection.offline_codex_menu') as extra_probe:
                menu = client_menu('codex', prepared.executable, '0.177.3', True,
                                   env={'CODEX_HOME': str(directory)}, restricted_catalog=prepared.check_files())
                self.assertTrue(menu.allows('gpt-6.3-astra', 'max'))
                self.assertFalse(menu.allows('gpt-6-luna', 'ultra'))
                extra_probe.assert_not_called()
            command = codex_command(prepared, directory)
            prepared.check_command(command)
            with self.assertRaises(RuntimeError):
                prepared.check_command([command[0], '--model', 'gpt-6-sol', *command[1:]])
            result = policy.ManagedProcess().run(command, input=b'REQ013_SYNTHETIC_ONLY', cwd=self.cwd,
                                                env=self.env, timeout=20)
            self.assertEqual(result.exit_evidence, 'confirmed')
            self.assertEqual(len(requests), 1)
            body = requests.pop()
            self.assertEqual(body['model'], model or 'gpt-6.3-astra')
            if effort:
                self.assertEqual(body['reasoning']['effort'], effort)
            self.assertIn('REQ013_SYNTHETIC_ONLY', json.dumps(body['input']))
            self.assertEqual(body.get('tools', []), [])
            for item in body['input']:
                if item.get('type') == 'additional_tools':
                    self.assertEqual(item.get('tools', []), [])
            prepared.catalog_path.write_bytes(b'{}')
            with self.assertRaisesRegex(RuntimeError, 'catalog changed'):
                prepared.check()


if __name__ == '__main__':
    unittest.main()
