"""Private resources and real loopback/controlled-process rehearsal; no models."""
from contextlib import contextmanager, closing, nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch, Mock
import urllib.error

from tools.req005_acceptance import acceptance as tool


class SourcePinTests(unittest.TestCase):
    def setUp(self):
        parent = tool.DEFAULT_ROOT / 'req005-test-temp'
        parent.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='public-source-',dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.repo = self.root/'snapshot'
        self.repo.mkdir()
        self.empty = self.root/'empty-config'
        self.empty.mkdir()
        (self.empty/'gitconfig').write_bytes(b'')
        approved = tool.source_manifest()
        for name in approved['files']:
            destination = self.repo/name
            destination.parent.mkdir(parents=True,exist_ok=True)
            destination.write_bytes((tool.SOURCE/name).read_bytes())
        self.git('init','-q','--template='+str(self.empty))
        self.git('add','--all')
        self.git('commit','-q','-m','Synthetic public application snapshot')

    def git(self,*args,check=True):
        environment = {key:value for key,value in tool.os.environ.items() if not key.startswith('GIT_')}
        environment.update(GIT_CONFIG_GLOBAL=str(self.empty/'gitconfig'),GIT_CONFIG_NOSYSTEM='1',
                           GIT_NO_LAZY_FETCH='1',GIT_TERMINAL_PROMPT='0')
        result = subprocess.run(['git','--no-optional-locks','-c','core.autocrlf=false','-c','core.fsmonitor=false',
            '-c','commit.gpgSign=false','-c','core.hooksPath='+str(self.empty),'-c','user.name=REQ005 Fixture',
            '-c','user.email=fixture@example.invalid','-C',str(self.repo),*args],env=environment,
            stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        if check:
            result.check_returncode()
        return result

    def test_public_head_with_approved_bytes_needs_no_private_commit(self):
        self.assertNotEqual(self.git('cat-file','-e',tool.APP_COMMIT+'^{commit}',check=False).returncode,0)
        with patch.object(tool,'SOURCE',self.repo):
            actual = tool.source_manifest()
        self.assertEqual(actual['fingerprint'],tool.APP_FINGERPRINT)
        self.assertEqual(actual['app_commit'],tool.APP_COMMIT)
        self.assertEqual(len(actual['files']),62)

    def test_changed_public_head_is_rejected_even_when_raw_files_match_head(self):
        path = self.repo/'web_chat.py'
        path.write_bytes(path.read_bytes()+b'\n# Different committed application bytes.\n')
        self.git('add','web_chat.py')
        self.git('commit','-q','-m','Different application snapshot')
        with patch.object(tool,'SOURCE',self.repo),self.assertRaisesRegex(ValueError,'application fingerprint changed'):
            tool.source_manifest()


class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        parent = tool.DEFAULT_ROOT / 'req005-test-temp'
        parent.mkdir(exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='tool-', dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.parent = Path(self.temp.name)
        self.target = self.parent / (tool.PREFIX + 'fixture')
        self.prepared = tool.prepare(self.target, self.parent)
        self.token = self.prepared['token']

    @contextmanager
    def serving(self, mode='fixture'):
        with tool.running_target(self.target, self.token, mode=mode, port=0) as (server, ready):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                yield ready
            finally:
                server.shutdown()
                thread.join(5)

    def settle(self):
        deadline = time.monotonic() + 15
        old = [case['old_message'] for case in tool.read(self.target, 'scenario.json')['cases']]
        while time.monotonic() < deadline:
            with closing(sqlite3.connect(self.target / 'acceptance.db')) as db:
                pending = db.execute('SELECT count(*) FROM workbench_messages WHERE status=? AND id NOT IN (?,?,?,?)',
                                     ('pending', *old)).fetchone()[0]
            if pending == 0:
                return
            time.sleep(0.05)
        self.fail('Controlled worker did not settle within the finite deadline')

    def test_prepare_new_only_and_seed_is_unknown_without_closure(self):
        with self.assertRaises(ValueError):
            tool.prepare(self.target, self.parent)
        with self.assertRaises(ValueError):
            tool.target_path(self.parent / 'ordinary-directory')
        manifest = tool.read(self.target, 'source_manifest.json')
        self.assertFalse(any('auth' in name or name.startswith('.codex/') for name in manifest['files']))
        report = tool.collect(self.target, self.token)
        self.assertEqual((report['old_closed'], report['new_managed_runs']), (0, 0))
        self.assertTrue(report['old_unknown_preserved'])
        self.assertFalse((self.target / 'scratch' / '.codex').exists())
        self.assertFalse((self.target / 'dsh-home').exists())
        self.assertEqual(tool.read(self.target, 'dsh-text-isolation.patch.yml'), tool.DSH_OVERLAY)

    def test_marker_token_and_manifest_refuse_before_opening_database(self):
        with patch.object(tool.sqlite3, 'connect', side_effect=AssertionError('DB must not open')):
            with self.assertRaises(ValueError):
                tool.collect(self.target, 'wrong-token')
            manifest = tool.read(self.target, 'source_manifest.json')
            manifest['fingerprint'] = 'modified'
            tool.save(self.target, 'source_manifest.json', manifest)
            with self.assertRaises(ValueError):
                tool.collect(self.target, self.token)

    def test_database_replacement_refused_before_open(self):
        path = self.target / 'acceptance.db'
        path.rename(self.target / 'original.db')
        path.write_bytes(b'not the prepared database')
        with patch.object(tool.sqlite3, 'connect', side_effect=AssertionError('DB must not open')):
            with self.assertRaises(ValueError):
                tool.collect(self.target, self.token)

    def test_live_start_has_no_automatic_model_submission(self):
        tool.application()
        import web_chat
        worker = Mock(side_effect=AssertionError('No automatic model'))
        delegate = Mock(return_value='delegated-unchanged')
        prior_tempdir = tempfile.tempdir
        with patch.object(web_chat, 'agent_worker', worker), \
                patch.object(web_chat, 'run_managed_process', delegate), self.serving('live') as ready:
            self.assertEqual(tempfile.tempdir,str(self.target/'temp'))
            self.assertEqual(ready['automatic_model_submissions'], 0)
            worker.assert_not_called()
            self.assertEqual(tool.collect(self.target, self.token)['new_managed_runs'], 0)
            web_chat.ACTIVE_RUNS[999] = {'agent_id': 'codex', 'execution': SimpleNamespace(cancelled=threading.Event())}
            try:
                command = ['fixture-program', '--resume', 'private-id-never-log']
                with patch.object(tool, 'native_command', return_value=(command, {}, {'status': 'verified'})):
                    self.assertEqual(web_chat.run_managed_process(999, command, env={}, test_option='unchanged'), 'delegated-unchanged')
                delegate.assert_called_once_with(999, command, env={}, test_option='unchanged')
                observed = (self.target / 'invocations.jsonl').read_text(encoding='ascii')
                self.assertNotIn('private-id-never-log', observed)
                self.assertTrue(json.loads(observed)['has_resume'])
                original_plain = tool.plain
                def diagnostic_io_failure(path):
                    if Path(path).name == 'process_results.jsonl':
                        raise OSError('Controlled diagnostic sink failure')
                    return original_plain(path)
                with patch.object(tool, 'native_command', return_value=(command, {}, {'status': 'verified'})), \
                        patch.object(tool, 'plain', side_effect=diagnostic_io_failure):
                    self.assertEqual(web_chat.run_managed_process(999, command, env={}), 'delegated-unchanged')
                    original_error = OSError('Original delegate failure')
                    delegate.side_effect = original_error
                    with self.assertRaises(OSError) as caught:
                        web_chat.run_managed_process(999, command, env={})
                    self.assertIs(caught.exception, original_error)
                delegate.side_effect = None
                delegate.reset_mock()
                with patch.object(tool, 'native_command', side_effect=RuntimeError('Native initialization remains enabled')):
                    with self.assertRaisesRegex(RuntimeError, 'no business launch'):
                        web_chat.run_managed_process(999, command, env={})
                delegate.assert_not_called()
                policies = [json.loads(line) for line in (self.target / 'native_policy.jsonl').read_text().splitlines()]
                self.assertEqual(policies[-1]['status'], 'blocked')
            finally:
                web_chat.ACTIVE_RUNS.pop(999)
        self.assertEqual(tempfile.tempdir,prior_tempdir)

    def test_backend_timeouts_are_preserved_and_reported_without_starting_service(self):
        tool.application()
        import web_chat
        configured = dict(AGENT_CODEX_TIMEOUT_SECONDS=317, AGENT_DEEPSEEK_TIMEOUT_SECONDS=419,
                          AGENT_GROK_TIMEOUT_SECONDS=None)
        prior = {name:getattr(web_chat,name) for name in configured}
        actual = lambda: {name:getattr(web_chat,name) for name in configured}
        with patch.multiple(web_chat,**configured), patch.object(web_chat,'startup_server',
                return_value=nullcontext(SimpleNamespace(server_port=8899))) as startup:
            self.assertEqual(actual(),configured)
            with tool.running_target(self.target,self.token) as (_server,ready):
                self.assertEqual(actual(),configured)
                expected = {'codex':317,'deepseek-harness':419,'grok':None}
                self.assertEqual(ready['worker_timeout_seconds'],expected)
                self.assertEqual(tool.read(self.target,'ready.json')['worker_timeout_seconds'],expected)
                self.assertEqual(ready['backend_home_policy'],{'deepseek-harness':'existing_native_home'})
            self.assertEqual(actual(),configured)
            startup.assert_called_once_with(8899)
        self.assertEqual(actual(),prior)

    def test_live_preflight_only_checks_selected_backend(self):
        with self.serving('live') as ready:
            ready = dict(ready, cli_available={'codex_cli_available': True,
                'grok_cli_available': False, 'dsh_cli_available': True}, dsh_patch_present=False)
            with patch.object(tool, 'private_ready', return_value=ready), \
                    patch.object(tool, 'private_page', side_effect=OSError('No test network')) as page:
                self.assertEqual(tool.submit(self.target, self.token, 'codex')['status'], 'outcome_unknown')
                with self.assertRaisesRegex(ValueError, 'Selected live prerequisite is missing'):
                    tool.submit(self.target, self.token, 'deepseek-harness')
                self.assertEqual(page.call_count, 1)
            with patch.object(tool,'private_ready',return_value=dict(ready,native_isolation_version=1)), \
                    patch.object(tool,'private_page') as page,self.assertRaisesRegex(ValueError,'current native isolation'):
                tool.submit(self.target,self.token,'grok')
            page.assert_not_called()

    def test_live_mcp_denial_reaches_failed_message_without_native_delegate(self):
        tool.application()
        import web_chat
        from workbench.adapters import parallel_policy as native
        delegate = Mock(side_effect=AssertionError('No business process may launch'))
        def metadata(executable, arguments, *rest):
            if arguments[-2:] == ['features', 'list']:
                return 'shell_tool stable true\n'
            return '[{"name":"agent_bridge","enabled":true,"env":{"AGENT_BRIDGE_DB":"outside-private-test.db"}}]'
        with patch.object(web_chat, 'run_managed_process', delegate), \
                patch.object(web_chat, 'resolve_codex_command', return_value=sys.executable), \
                patch.object(web_chat.ChatHandler, 'resolve_codex_command', return_value=sys.executable), \
                patch.object(native, '_binary_digest', return_value=native.VERIFIED_BINARIES['codex']), \
                patch.object(native, '_probe', side_effect=metadata), self.serving('live'):
            self.assertEqual(tool.submit(self.target, self.token, 'codex')['status'], 'accepted')
            self.settle()
            delegate.assert_not_called()
            report = tool.collect(self.target, self.token)
            self.assertEqual((report['old_closed'],report['new_managed_runs'],report['failed_new_messages']), (1,1,1))
            case = tool.read(self.target, 'evidence.json')['cases'][0]
            self.assertEqual(case['native_isolation'][0]['status'], 'blocked')
            self.assertEqual(case['launch_observations'], [])
            self.assertEqual(case['process_diagnostics'][0]['status'], 'not_observed')
            self.assertFalse(case['process_diagnostics'][0]['delegated'])
            self.assertEqual(case['new_runs'][0]['execution_identity']['exit_evidence'], 'not_started')
            self.assertTrue(report['old_unknown_preserved'])
            self.assertNotIn('outside-private-test.db', (self.target / 'native_policy.jsonl').read_text())

    def test_collect_separates_original_result_from_final_failed_tracker(self):
        from workbench.execution.execution_tracking import ExecutionTracker
        from workbench.execution.recovery import RecoveryCoordinator
        case = tool.read(self.target, 'scenario.json')['cases'][0]
        path = self.target / 'acceptance.db'
        with closing(sqlite3.connect(path)) as db, db:
            message = db.execute("INSERT INTO workbench_messages VALUES(NULL,?,'codex','user','','new','pending')",
                                 (case['room'],)).lastrowid
        RecoveryCoordinator(path,'test-current',enabled=True).close_for_request('codex',case['room'],message)
        tracker = ExecutionTracker(path)
        token = tracker.begin_run(agent_id='codex',conversation_id=case['room'],instance_id='test-current',
            source_kind='workbench',source_message_id=message,config_snapshot={})
        tracker.finish_run(token,outcome='failed',exit_evidence='not_started')
        execution = ProcessObservationTests().execution(normal=False,stdout=b'{"type":"error","message":"PRIVATE-TEXT"}')
        self.assertTrue(tool.record_process_observation(self.target,threading.Lock(),message,'codex',execution,True))
        with (self.target / 'process_results.jsonl').open('a',encoding='ascii') as stream:
            stream.write('incomplete-json\n')
        tool.collect(self.target,self.token)
        evidence = tool.read(self.target,'evidence.json')
        observed = evidence['cases'][0]
        self.assertEqual(observed['new_runs'][0]['state'],'failed')
        self.assertEqual(observed['process_diagnostics'][0]['process_result']['outcome'],'completed')
        self.assertIs(observed['new_runs'][0]['normal_completion_observed'],False)
        self.assertEqual(evidence['process_diagnostic_parse_errors'],1)
        self.assertNotIn('PRIVATE-',json.dumps(evidence))

    def test_real_http_fixture_then_controlled_start_failure(self):
        with self.serving() as ready:
            for agent in tool.AGENTS:
                self.assertEqual(tool.submit(self.target, self.token, agent)['status'], 'accepted')
            self.settle()
            report = tool.collect(self.target, self.token)
            self.assertEqual((report['old_closed'], report['new_managed_runs'], report['completed_new_messages']), (3, 3, 3))
            self.assertTrue(report['old_unknown_preserved'])
            self.assertEqual(report['http']['status'], 'captured')
            evidence = tool.read(self.target, 'evidence.json')
            self.assertEqual(evidence['collaboration_jobs'], 0)
            for case in evidence['cases'][:3]:
                self.assertTrue(case['original_text_preserved'])
                self.assertTrue(case['old_session_quarantined'])
                self.assertEqual(case['domain']['fresh_required'], 0)
                self.assertEqual(case['new_runs'][0]['exit_confirmed'], 1)
                self.assertTrue(case['new_runs'][0]['fixture'])
            duplicate = tool.submit(self.target, self.token, 'codex')
            self.assertEqual(duplicate['status'], 'already_attempted')
        with self.serving('fail-start'):
            self.assertEqual(tool.submit(self.target, self.token, 'codex')['status'], 'accepted')
            report = tool.collect(self.target, self.token)
            self.assertEqual((report['old_closed'], report['new_managed_runs'], report['failed_new_messages']), (4, 3, 1))
            failure = tool.read(self.target, 'evidence.json')['cases'][3]
            self.assertEqual(failure['new_managed_run_count'], 0)
            self.assertEqual(failure['domain']['fresh_required'], 1)

    def test_ack_unknown_consumes_attempt_without_post_replay(self):
        with self.serving():
            with patch.object(tool, 'private_page', side_effect=OSError('lost connection')):
                first = tool.submit(self.target, self.token, 'codex')
            self.assertEqual(first['status'], 'outcome_unknown')
            with patch.object(tool.HTTP, 'open', side_effect=AssertionError('No replay network')):
                self.assertEqual(tool.submit(self.target, self.token, 'codex')['status'], 'already_attempted')

    def test_http_does_not_redirect_or_use_environment_proxy(self):
        paths = []
        class Redirect(BaseHTTPRequestHandler):
            def do_GET(self):
                paths.append(self.path)
                self.send_response(302)
                self.send_header('Location', '/must-not-receive-token')
                self.end_headers()
            def log_message(self, *_):
                pass
        with ThreadingHTTPServer(('127.0.0.1', 0), Redirect) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch.dict(tool.os.environ, {'HTTP_PROXY': 'http://invalid.invalid:1', 'NO_PROXY': ''}):
                    with self.assertRaises(urllib.error.HTTPError) as caught:
                        tool.HTTP.open('http://127.0.0.1:' + str(server.server_port), timeout=2)
                    self.assertEqual(caught.exception.code, 302)
                self.assertEqual(paths, ['/'])
            finally:
                server.shutdown()
                thread.join(5)


class ProcessObservationTests(unittest.TestCase):
    def execution(self, *, outcome='completed', normal=True, stdout=b'', error_type=None):
        tool.application()
        from workbench.execution.managed_process import ProcessResult
        from workbench.execution.execution_tracking import SessionValidation
        return SimpleNamespace(result=ProcessResult(outcome, 0, stdout, b'PRIVATE-STDERR', 'confirmed', error_type),
            session_validation=SessionValidation('verified', 'PRIVATE-SESSION', normal, ('PRIVATE-SESSION',)),
            legacy_validation=SessionValidation('verified', 'PRIVATE-SESSION', normal, ('PRIVATE-SESSION',)),
            tracker_outcome='failed')

    def test_original_timeout_is_recorded_without_raw_text(self):
        data = tool.process_observation(self.execution(outcome='timeout', normal=False, error_type='ExecutionTimeout'), True)
        self.assertEqual(data['process_result']['outcome'], 'timeout')
        self.assertEqual(data['process_result']['error_type'], 'ExecutionTimeout')
        self.assertEqual(data['process_result']['exit_evidence'], 'confirmed')
        self.assertNotIn('PRIVATE-', json.dumps(data))

    def test_completed_native_error_signal_is_distinct_from_timeout(self):
        stdout = (b'{"type":"thread.started","thread_id":"PRIVATE-ID"}\n'
                  b'{"type":"error","error":{"code":"PRIVATE-CODE","message":"PRIVATE-TEXT"}}\n'
                  b'{"type":"turn.completed"}\n')
        data = tool.process_observation(self.execution(normal=False, stdout=stdout), True)
        self.assertEqual(data['process_result']['outcome'], 'completed')
        self.assertIsNone(data['process_result']['error_type'])
        self.assertFalse(data['session_validation']['normal_completion'])
        self.assertFalse(data['legacy_validation']['normal_completion'])
        self.assertEqual(data['stdout_events']['sequence'], ['thread.started','error','turn.completed'])
        self.assertEqual(data['stdout_events']['error_categories'], {'unknown':1})
        self.assertNotIn('PRIVATE-', json.dumps(data))

    def test_later_tracker_failure_does_not_replace_native_success(self):
        data = tool.process_observation(self.execution(normal=True, stdout=b'{"type":"turn.completed"}'), True)
        self.assertEqual(data['process_result']['outcome'], 'completed')
        self.assertTrue(data['session_validation']['normal_completion'])
        missing = tool.process_observation(SimpleNamespace(result=None), False)
        self.assertEqual(missing['status'], 'not_observed')
        self.assertIsNone(missing['process_result'])

    def test_event_projection_is_bounded_and_parse_failures_are_explicit(self):
        data = tool.process_observation(self.execution(stdout=b'{"type":"turn.failed"}\n' * 200 + b'bad-json\n[]\n'), True)
        self.assertEqual(len(data['stdout_events']['sequence']),128)
        self.assertEqual(data['stdout_events']['counts']['turn.failed'],200)
        self.assertEqual(data['stdout_events']['parse_errors'],1)
        self.assertEqual(data['stdout_events']['nonobjects'],1)
        self.assertTrue(data['stdout_events']['truncated'])
        self.assertTrue(data['stdout_events']['counts_complete'])
        huge = tool.process_observation(self.execution(stdout=b'x' * (2 * 1024 * 1024 + 1)), True)
        self.assertFalse(huge['stdout_events']['counts_complete'])


class NativeIsolationTests(unittest.TestCase):
    def setUp(self):
        tool.application()
        from workbench.adapters import parallel_policy
        self.native = parallel_policy
        self.temp = tempfile.TemporaryDirectory(dir=tool.DEFAULT_ROOT / 'req005-test-temp')
        self.addCleanup(self.temp.cleanup)
        self.cwd = Path(self.temp.name)
        self.exe = str(Path(sys.executable).resolve())

    def codex_command(self):
        return [self.exe, 'exec', '--sandbox', 'workspace-write', '--cd', str(self.cwd),
                '--json', '--skip-git-repo-check', '--output-last-message', str(self.cwd / 'answer'), '-']

    def codex_probe(self, executable, args, cwd, env, cancelled):
        if args[-2:] == ['features', 'list']:
            return 'apps stable ' + ('false' if '--disable' in args else 'true') + '\nshell_tool stable true\n'
        disabled = 'mcp_servers.agent_bridge.enabled=false' in args
        return json.dumps([{'name': 'agent_bridge', 'enabled': not disabled,
            'env': {'AGENT_BRIDGE_DB': 'outside-private-test.db', 'SECRET': 'never-record-this'}}])

    def test_codex_disables_native_mcp_override_preserving_ordinary_permissions(self):
        command = self.codex_command()
        with patch.object(self.native, '_binary_digest', return_value=self.native.VERIFIED_BINARIES['codex']), \
                patch.object(self.native, '_probe', side_effect=self.codex_probe):
            actual, environment, proof = tool.native_command('codex', command, self.cwd, {'KEEP': 'same'}, lambda: False)
        self.assertIn('mcp_servers.agent_bridge.enabled=false', actual)
        self.assertEqual(actual[-len(command) + 1:], command[1:])
        self.assertNotIn('--ephemeral', actual)
        self.assertEqual(environment, {'KEEP': 'same'})
        self.assertTrue(proof['all_mcp_disabled'])
        self.assertNotIn('outside-private-test.db', json.dumps(proof))
        self.assertNotIn('never-record-this', json.dumps(proof))

    def test_codex_refuses_effective_mcp_still_enabled(self):
        def overridden(executable, args, *rest):
            if args[-2:] == ['features', 'list']:
                return 'shell_tool stable true\n'
            return '[{"name":"agent_bridge","enabled":true}]'
        with patch.object(self.native, '_binary_digest', return_value=self.native.VERIFIED_BINARIES['codex']), \
                patch.object(self.native, '_probe', side_effect=overridden), \
                self.assertRaisesRegex(RuntimeError, 'remains enabled'):
            tool.native_command('codex', self.codex_command(), self.cwd, {}, lambda: False)

    def test_unknown_binary_and_dsh_shape_do_not_probe_or_launch(self):
        with patch.object(self.native, '_binary_digest', return_value='unverified'), \
                patch.object(self.native, '_probe') as probe:
            with self.assertRaisesRegex(RuntimeError, 'version is unverified'):
                tool.native_command('codex', self.codex_command(), self.cwd, {}, lambda: False)
            with self.assertRaisesRegex(RuntimeError, 'original headless/fresh/auth reference'):
                tool.native_command('deepseek-harness', self.codex_command(), self.cwd, {}, lambda: False)
            probe.assert_not_called()

    def grok_inspection(self):
        config = self.cwd / 'config.toml'
        config.write_text('[cli]\nuse_leader = false\n[provider]\nkey = "never-persist-test-value"\n', encoding='ascii')
        return dict(hooks=[], plugins=[], mcpServers=[], lspServers=[], skills=[],
                    permissions=dict(managedSettingsExists=False, managedSettingsActive=False),
                    configSources=dict(layers=[dict(role='user', path=str(config))]))

    def grok_command(self):
        return [self.exe, '--prompt-file', str(self.cwd / 'prompt'), '--output-format', 'streaming-json',
                '--cwd', str(self.cwd), '--permission-mode', 'dontAsk', '--agent', str(self.cwd / 'profile.md'),
                '--allow', 'Bash', '--allow', 'MCPTool(workbench_files__*)', '--no-subagents']

    def test_grok_empty_native_proof_removes_generated_mcp_profile(self):
        inspection = self.grok_inspection()
        inspection['skills'] = [{'name':'catalog-entry','userInvocable':True,'source':{'type':'user'}}] * 22
        with patch.object(self.native, '_binary_digest', return_value=self.native.VERIFIED_BINARIES['grok']), \
                patch.object(self.native, '_probe', return_value=json.dumps(inspection)):
            command, environment, proof = tool.native_command('grok', self.grok_command() + ['--permission-mode','auto'], self.cwd, {}, lambda: False)
        self.assertNotIn('--agent', command)
        self.assertNotIn('--allow', command)
        self.assertIn('--deny', command)
        self.assertIn('--disable-web-search', command)
        self.assertEqual(command.count('--permission-mode'),1)
        self.assertEqual(command[command.index('--permission-mode')+1],'dontAsk')
        self.assertNotIn('--ephemeral', command)
        self.assertEqual(environment['GROK_MANAGED_MCPS_ENABLED'], '0')
        self.assertNotIn('never-persist-test-value', json.dumps(proof))

    def test_grok_unknown_or_nonempty_connections_refuse(self):
        inspection = self.grok_inspection()
        for field in ('mcpServers', 'hooks', 'plugins', 'lspServers'):
            changed = dict(inspection, **{field: [{'name': 'external'}]})
            with self.subTest(field=field), \
                    patch.object(self.native, '_binary_digest', return_value=self.native.VERIFIED_BINARIES['grok']), \
                    patch.object(self.native, '_probe', return_value=json.dumps(changed)), self.assertRaises(RuntimeError):
                tool.native_command('grok', self.grok_command(), self.cwd, {}, lambda: False)
        with patch.object(self.native, '_binary_digest', return_value=self.native.VERIFIED_BINARIES['grok']), \
                patch.object(self.native, '_probe', return_value=json.dumps(dict(inspection,skills={}))), self.assertRaises(RuntimeError):
            tool.native_command('grok', self.grok_command(), self.cwd, {}, lambda: False)

    def test_grok_argument_terminator_cannot_hide_canonical_policy(self):
        with patch.object(self.native,'_binary_digest',return_value=self.native.VERIFIED_BINARIES['grok']), \
                patch.object(self.native,'_probe') as probe,self.assertRaisesRegex(RuntimeError,'argument terminator'):
            tool.native_command('grok',self.grok_command()+['--'],self.cwd,{},lambda:False)
        probe.assert_not_called()

    def dsh_fixture(self):
        root = self.cwd / (tool.PREFIX + 'native')
        root.mkdir()
        scratch = root / 'scratch'
        scratch.mkdir()
        self.backend_home = self.cwd / 'vendor-user' / '.dsh'
        profile = self.backend_home / 'profiles' / 'headless'
        profile.mkdir(parents=True)
        (profile / 'cordis.yml').write_text('# Existing ordinary generated root\n[]\n',encoding='ascii')
        (self.backend_home / 'vendor-cache.txt').write_text('existing vendor lifecycle',encoding='ascii')
        self.dsh_env = {'DSH_HOME':str(self.backend_home)}
        tool.save(root, 'marker.json', {'target': str(root)})
        tool.save(root, 'dsh-text-isolation.patch.yml', tool.DSH_OVERLAY)
        entry = Path(self.exe).parent / 'resources' / 'app.asar' / 'dsh' / 'node_modules' / '@deepseek-ai' / 'dsh' / 'lib' / 'bin.js'
        command = [self.exe, '--expose-internals', str(entry), '--profile', 'headless',
                   '--patch', str(tool.SOURCE / 'dsh-headless-auth.patch.yml'), '--json', '-']
        return root, scratch, command, self.dsh_effective_rows(tool.DSH_OVERLAY)

    def dsh_effective_rows(self, patches):
        rows = [{'id': key, 'name': name} for key, name in sorted(tool.DSH_IDENTITIES) if key in tool.DSH_REQUIRED]
        for row in rows:
            if row['id'] in ('hmr', 'session-telemetry-otel'):
                row['disabled'] = False
            if row['id'] == 'agent-default-model':
                row['config'] = {'provider':'deepseek-account','model':'synthetic-account-model'}
            for patch in patches:
                if patch['id'] == row['id']:
                    row.update(json.loads(json.dumps(patch)))
        return rows

    def test_dsh_explicit_overlay_disables_both_initializers_before_dump_gate(self):
        self.assertEqual(tool.DSH_OVERLAY, [
            {'id':'permission','config':{'defaultPreset':'req005-text','presets':{'req005-text':tool.DSH_PRESET}}},
            {'id':'hmr','disabled':True}, {'id':'session-telemetry-otel','disabled':True}])
        self.assertTrue(tool.dsh_configuration(json.dumps(self.dsh_effective_rows(tool.DSH_OVERLAY)))['telemetry_disabled'])
        for name in ('hmr','session-telemetry-otel'):
            missing = [patch for patch in tool.DSH_OVERLAY if patch['id']!=name]
            disabled_false = [dict(patch,disabled=False) if patch['id']==name else patch for patch in tool.DSH_OVERLAY]
            for patches in (missing,disabled_false):
                with self.subTest(name=name,patches=patches),self.assertRaisesRegex(RuntimeError,'enabled or unknown'):
                    tool.dsh_configuration(json.dumps(self.dsh_effective_rows(patches)))

    def test_dsh_existing_home_exact_overlay_and_persistent_fresh(self):
        root, scratch, command, rows = self.dsh_fixture()
        rows.append({'id':'plugin-manager','name':'@deepseek-ai/dsh-plugin-manager',
                     'disabled':{'__jsExpr':True}})
        for row in rows:
            if row['id'] == 'headless-runner':
                row['inject'] = True
                row['config'] = {'json':{'__jsExpr':True}}
        environment = dict(self.dsh_env,HOME='ORIGINAL-HOME',USERPROFILE='ORIGINAL-PROFILE',DSH_TELEMETRY_DISABLED='')
        with patch.object(tool,'dsh_installation_check') as version, \
                patch.object(self.native,'_probe',return_value=json.dumps(rows)) as probe:
            actual, env, proof = tool.native_command('deepseek-harness',command,scratch,environment,lambda:False)
        self.assertEqual(env['DSH_HOME'],environment['DSH_HOME'])
        self.assertEqual(env['HOME'],environment['HOME'])
        self.assertEqual(env['USERPROFILE'],environment['USERPROFILE'])
        self.assertEqual(env['DSH_TELEMETRY_DISABLED'],'1')
        self.assertEqual(actual.count('--patch'),2)
        self.assertIn(str(tool.SOURCE/'dsh-headless-auth.patch.yml'),actual)
        self.assertEqual(actual[-6:],['--permission-mode','req005-text','--approval-policy','never','--json','-'])
        self.assertNotIn('--session-id',actual)
        self.assertNotIn('--ephemeral',actual)
        self.assertEqual(probe.call_count,1)
        self.assertEqual(probe.call_args.args[1][-1],'--dump-config')
        self.assertEqual(version.call_count,2)
        self.assertEqual(proof['extra_includes'],0)
        self.assertTrue(proof['existing_native_home'])
        self.assertTrue(proof['private_workspace'])
        self.assertTrue(proof['private_database'])
        self.assertNotIn('private_home',proof)
        self.assertNotIn('ORIGINAL-',json.dumps(proof))
        opaque = tool.dsh_configuration(json.dumps(rows).replace('{"__jsExpr": true}', '!!js "never execute this"'))
        self.assertEqual(opaque['entry_count'],len(rows))

    def test_dsh_metadata_negative_boundaries_never_return_a_launch(self):
        root, scratch, command, rows = self.dsh_fixture()
        variants = {}
        for key in ('permission','headless-runner','session-persistence-jsonl','llm-deepseek',
                    'deepseek-account','credentials','authorization'):
            variants['missing-'+key] = [r for r in rows if r['id']!=key]
        for key in ('hmr','session-telemetry-otel'):
            variants['enabled-'+key] = [dict(r,disabled=False) if r['id']==key else r for r in rows]
        variants['permission'] = [dict(r,config={'defaultPreset':'danger'}) if r['id']=='permission' else r for r in rows]
        variants['connector'] = rows + [{'id':'mcp','name':'@deepseek-ai/dsh-mcp-client'}]
        variants['hook'] = rows + [{'id':'hook','name':'external-hook'}]
        variants['include'] = rows + [{'include':'outside.yml'}]
        variants['unknown-identity'] = rows + [{'id':{'__jsExpr':True},'name':'unknown'}]
        variants['required-opaque-disabled'] = [dict(r,disabled={'__jsExpr':True}) if r['id']=='session' else r for r in rows]
        for name, value in variants.items():
            with self.subTest(name=name),patch.object(tool,'dsh_installation_check'), \
                    patch.object(self.native,'_probe',return_value=json.dumps(value)),self.assertRaises(RuntimeError):
                tool.native_command('deepseek-harness',command,scratch,self.dsh_env,lambda:False)
        for text in ('!!python/object/apply:os.system [never-execute]', '!!js {unknown: shape}', '[]',
                     '- id: permission\n  id: other\n  name: unknown\n'):
            with self.subTest(text=text), self.assertRaises(Exception):
                tool.dsh_configuration(text)
        with patch.object(tool,'SOURCE',self.backend_home),self.assertRaisesRegex(RuntimeError,'home/profile'):
            tool.dsh_existing_home(self.dsh_env,scratch)
        with patch.object(tool,'dsh_installation_check',side_effect=RuntimeError('DSH version mismatch')), \
                patch.object(self.native,'_probe') as probe,self.assertRaises(RuntimeError):
            tool.native_command('deepseek-harness',command,scratch,self.dsh_env,lambda:False)
        probe.assert_not_called()
        generated = self.backend_home/'profiles'/'headless'/'cordis.yml'
        generated.write_text('- unexpected: entry\n',encoding='ascii')
        with patch.object(self.native,'_probe') as probe,self.assertRaisesRegex(RuntimeError,'empty list'):
            tool.native_command('deepseek-harness',command,scratch,self.dsh_env,lambda:False)
        probe.assert_not_called()
        generated.unlink()
        with patch.object(self.native,'_probe') as probe,self.assertRaisesRegex(RuntimeError,'generated profile root'):
            tool.native_command('deepseek-harness',command,scratch,self.dsh_env,lambda:False)
        probe.assert_not_called()

    def test_dsh_default_home_is_inherited_without_reading_credentials(self):
        _root,scratch,command,rows = self.dsh_fixture()
        environment = {'HOME':str(self.backend_home.parent),'USERPROFILE':str(self.backend_home.parent)}
        original_read = tool.Path.read_text
        def metadata_only(path,*args,**kwargs):
            if 'credentials' in path.name:
                raise AssertionError('Helper must not read vendor credentials')
            return original_read(path,*args,**kwargs)
        with patch.object(tool.Path,'home',return_value=self.backend_home.parent), \
                patch.object(tool.Path,'read_text',metadata_only),patch.object(tool,'dsh_installation_check'), \
                patch.object(self.native,'_probe',return_value=json.dumps(rows)):
            relative = tool.os.path.relpath(self.backend_home,scratch)
            for configured in (None,'   ','~/.dsh',relative):
                current = dict(environment,**({'DSH_HOME':configured} if configured is not None else {}))
                with self.subTest(configured=configured):
                    _command,actual,proof = tool.native_command('deepseek-harness',command,scratch,current,lambda:False)
                    self.assertEqual(actual.get('DSH_HOME'),configured)
                    self.assertEqual(actual['HOME'],environment['HOME'])
                    self.assertEqual(actual['USERPROFILE'],environment['USERPROFILE'])
                    self.assertTrue(proof['existing_native_home'])

    def test_dsh_existing_account_selector_is_required_without_guessing_model(self):
        _root,scratch,command,rows = self.dsh_fixture()
        variants = ({'provider':'deepseek-official','model':'existing-model'},
                    {'provider':'deepseek-account'}, {'provider':'deepseek-account','model':''},
                    {'provider':'deepseek-account','model':{'__jsExpr':True}},
                    {'provider':{'__jsExpr':True},'model':'existing-model'})
        for selection in variants:
            changed = [dict(row,config=selection) if row['id']=='agent-default-model' else row for row in rows]
            with self.subTest(selection=selection),patch.object(tool,'dsh_installation_check'), \
                    patch.object(self.native,'_probe',return_value=json.dumps(changed)), \
                    self.assertRaisesRegex(RuntimeError,'account model selection'):
                tool.native_command('deepseek-harness',command,scratch,self.dsh_env,lambda:False)


if __name__ == '__main__':
    unittest.main()
