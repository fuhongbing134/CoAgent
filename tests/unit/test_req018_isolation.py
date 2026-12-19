"""REQ-018 isolation at the stop, launch, pipe and terminal-message boundaries."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import channel, policy
from workbench.delivery.reader import Reader, Unavailable
from workbench.delivery.service import DeliveryService, Grant
from workbench.execution import web_runs
from workbench.execution.managed_process import ManagedProcess


class DeliveryIsolationTests(unittest.TestCase):
    def setUp(self):
        service = DeliveryService(Mock(), 'fixture', (1, 2))
        version = service.consume('room', service.view('room')['version'])
        g = self.g = Grant(service, version, 'room', 1, 2)
        g.thread_seen.set()
        x = SimpleNamespace(cancelled=threading.Event(), done=threading.Event(), released=False,
                            token=object(), working_directory=Path.cwd(), session_configuration=None,
                            before_adapter=Mock(), observe_session=Mock())
        self.run = dict(execution=x, delivery=g, state_lock=threading.Lock(), agent_id='codex')
        g.execution, g.active_run = x, lambda mid: self.run
        # Source identity has separate SQL coverage. Exercise real lifetime,
        # locking, terminal-write and subprocess behavior here.
        g.valid = lambda **kw: g.live() and not self.run.get('cancel_requested')

    def stop(self):
        with self.run['state_lock']:
            self.run['cancel_requested'] = True
            self.g.execution.cancelled.set()

    def test_stop_between_verified_result_and_receive(self):
        import web_chat
        self.g.verified, self.g.snapshot = True, {'local': None}
        self.stop()
        with patch.object(web_chat, 'active_run', self.g.active_run), patch.object(
                web_chat.web_store, 'update_workbench_message') as write:
            with self.assertRaises(Unavailable):
                web_chat.update_workbench_message(2, 'answer', 'completed')
            write.assert_not_called()
        self.assertNotIn('snapshot', self.g.service.view('room'))

    def test_receive_serializes_write_and_publish_and_requires_durable_acceptance(self):
        import web_chat
        g = self.g
        g.verified, g.snapshot = True, {'local': None}
        publish = g.service.publish
        calls = []

        def check_publish(*args):
            calls.append(('publish', self.run['state_lock'].locked()))
            publish(*args)

        def accept(*args, **kwargs):
            calls.append(('write', self.run['state_lock'].locked()))

        with patch.object(web_chat, 'active_run', g.active_run), patch.object(
                web_chat.web_store, 'update_workbench_message', return_value=False) as write, patch.object(
                g.service, 'publish', side_effect=check_publish):
            with self.assertRaises(Unavailable):
                web_chat.update_workbench_message(2, 'stale', 'completed')
            self.assertNotIn('snapshot', g.service.view('room'))
            write.side_effect = accept
            web_chat.update_workbench_message(2, 'answer', 'completed')
        self.assertEqual(calls, [('write', True), ('publish', True)])
        self.assertEqual(g.service.view('room')['message_id'], 2)
        self.assertTrue(g.closed.is_set())

    @unittest.skipUnless(os.name == 'nt', 'Windows process suspension')
    def test_stop_after_on_running_prevents_host_resume(self):
        outcomes = []

        def barrier(name, process):
            if name == 'before_resume':
                self.stop()

        def read(reader):
            # Exercise the reader's actual guard after the earlier on_running check.
            result = ManagedProcess().run(
                [sys.executable, '-I', '-B', '-c', 'print("unexpected")'], timeout=4,
                on_running=lambda _: outcomes.append(reader.valid()), on_stage=barrier,
                resume_guard=reader.resume_guard)
            outcomes.append((result.outcome, result.exit_evidence, result.stdout))
            return {'local': None}

        with patch.object(Reader, 'snapshot', read), self.assertRaises(Unavailable):
            self.g.query(lambda: True)
        self.assertEqual(outcomes, [True, ('cancelled', 'confirmed', b'')])
        self.assertIsNone(self.g.receipt)

    def test_cold_and_repeat_queries_skip_inheriting_diagnostics(self):
        from workbench.adapters import codex_diagnostics as diag
        x = self.g.execution
        x.launch = Mock(return_value=SimpleNamespace(
            stdout=b'', stderr=b'', outcome='completed', exit_evidence='confirmed', returncode=0))
        with patch.dict(os.environ, GH_TOKEN='fixture-gh', GITHUB_TOKEN='fixture-github'), patch.object(
                diag, 'cli_version') as version, patch.object(diag, 'MxcProcessObservation') as observe:
            for _ in range(2):
                web_runs.run_managed_process(2, [sys.executable, 'exec', '--sandbox', 'read-only'],
                                             self.g.active_run, env=policy.environment())
            version.assert_not_called()
            observe.assert_not_called()
            self.assertEqual(x.launch.call_count, 2)
            for call in x.launch.call_args_list:
                self.assertEqual(call.kwargs['snapshot']['cli_version'], policy.CLI_VERSION)
                self.assertFalse({'GH_TOKEN', 'GITHUB_TOKEN'} & call.kwargs['env'].keys())
                self.assertNotIn('on_stage', call.kwargs)

    def test_global_instruction_files_refused_before_probes(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(policy, '_probe') as probe:
            for file in ('AGENTS.override.md', 'AGENTS.md'):
                with self.subTest(file=file):
                    home = Path(folder) / file.split('.')[1]
                    home.mkdir()
                    (home / file).write_text('synthetic', encoding='utf-8')
                    with self.assertRaisesRegex(Unavailable, 'instructions'):
                        policy.arguments('unused', folder, {'CODEX_HOME': str(home)},
                                         lambda: False, policy_dir=folder)
            probe.assert_not_called()

    def test_delivery_exec_ignores_private_config_for_new_and_resume(self):
        # Check the command actually dispatched, not just the policy constants.
        for suffix in ([], ['resume', 'original']):
            cmd = ['codex.exe', 'exec', '--sandbox', 'read-only', *suffix, '-']
            launch = Mock(return_value=SimpleNamespace(returncode=0, stdout=''))
            with (patch.object(policy, 'arguments', return_value=['-c', 'notify=[]']),
                  patch.object(policy, 'check_instructions'),
                  patch.object(channel, 'serve', return_value=nullcontext({'LOCATOR': 'test'})),
                  patch.object(policy, 'verified', return_value=True)):
                self.g.launch(launch, 2, cmd, cwd='.', env={}, policy_dir='.',
                              model='default', effort='default')
            sent = launch.call_args.args[1]
            self.assertEqual(sent[sent.index('exec'):],
                             ['exec', '--ignore-user-config', '--ignore-rules', *cmd[2:]])
            self.assertNotIn('step1-git', sent)
            self.assertTrue(self.g.verified)

    @unittest.skipUnless(os.name == 'nt', 'Windows CLI isolation')
    def test_private_metadata_and_allowlist(self):
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            parent = Path(folder)
            project, home, policy_dir = [parent / n for n in ('repo', 'home', 'policy')]
            for directory in (project, home, policy_dir):
                directory.mkdir()
            cli = parent / 'codex.exe'
            cli.write_bytes(b'fixture only')
            env = {'CODEX_HOME': str(home), 'USERPROFILE': folder}

            def probe(exe, args, cwd, child, cancelled):
                seen.append((cwd, child['CODEX_HOME']))
                if args[-2:] == ['features', 'list']:
                    active = 'false' if 'new_tool' in args else 'true'
                    return '\n'.join([f'{name} stable false' for name in policy.DISABLE]
                                     + ['new_tool stable ' + active])
                transport = {}
                for arg in args:
                    if arg.startswith('mcp_servers.delivery_probe.'):
                        key, value = arg.split('=', 1)
                        transport[key.split('.')[-1]] = json.loads(value)
                if not transport:
                    return '[]'
                return json.dumps([dict(name=policy.SERVER, enabled=True,
                                        transport=dict(transport, type='stdio'))])

            with (patch.object(policy, '_probe', side_effect=probe),
                  patch.object(policy, 'CLI_SHA256', hashlib.sha256(cli.read_bytes()).hexdigest()),
                  patch.object(policy, '_restricted_catalog', return_value=policy_dir / 'catalog') as catalog):
                args = policy.arguments(cli, project, env, lambda: False, policy_dir=policy_dir)
            self.assertEqual(set(seen), {(policy_dir.resolve(), str(policy_dir.resolve() / 'metadata'))})
            self.assertEqual(catalog.call_args.args[2]['CODEX_HOME'], str(policy_dir.resolve() / 'metadata'))
            self.assertEqual(env['CODEX_HOME'], str(home))
            self.assertIn('new_tool', args)
            self.assertIn('notify=[]', args)
            self.assertIn('skills.include_instructions=false', args)
            self.assertIn('project_doc_max_bytes=0', args)
            self.assertIn('model_provider="openai"', args)
            self.assertTrue(any(a.startswith('model_catalog_json=') for a in args))

    def test_event_order_and_unknown_tool(self):
        item = dict(type='mcp_tool_call', id='1', server=policy.SERVER, tool=policy.TOOL, arguments={})
        start = dict(type='item.started', item=item)
        done = dict(type='item.completed', item=dict(item, status='completed', result={'receipt': 'expected'}))
        extra = dict(type='item.completed', item={'type': 'unexpected_tool'})
        end = dict(type='turn.completed')
        for events in ([done, start, end], [start, end, done], [start, extra, done, end],
                       [start, done, end, extra], [start, done, done, end]):
            with self.subTest(events=events):
                self.assertFalse(policy.verified('\n'.join(map(json.dumps, events)), 'expected'))

    @unittest.skipUnless(os.name == 'nt', 'live Windows Job and local pipe')
    def test_live_job_peer_and_stop_before_pipe_reply(self):
        client = """
import sys
with open(sys.argv[1], 'r+b', buffering=0) as pipe:
    pipe.write(b'snapshot-v1')
    try:
        reply = pipe.read(4096)
    except OSError:
        reply = b''
    if reply:
        pipe.write(b'ok')
        print('received')
"""
        member = channel._member
        for foreign, stop in ((False, False), (True, False), (False, True)):
            with self.subTest(foreign=foreign, stop=stop):
                observed, reads = [], []
                owner = ManagedProcess()
                self.g.execution.process = owner

                def check(process, handle):
                    self.assertIs(process, owner)
                    self.assertTrue(owner.job_handle and owner._poll() is None)
                    result = member(process, handle)
                    observed.append(result)
                    return result

                def query(present):
                    reads.append(present())
                    if stop:
                        self.stop()
                    return {'receipt': 'fixture'}

                def connect_from_parent(stage, process):
                    if stage == 'after_resume':
                        # The test runner is alive outside this child's private Job.
                        with open(name, 'r+b', buffering=0) as pipe:
                            try:
                                pipe.write(channel.REQUEST)
                                pipe.read(1)
                            except OSError:
                                pass
                        process.cancel()

                with patch.object(channel, '_member', check), channel.serve(
                        self.g.execution, query, self.g.guard) as locator:
                    name = locator[channel.ADDRESS]
                    code = 'import time; time.sleep(10)' if foreign else client
                    result = owner.run([sys.executable, '-I', '-B', '-c', code, name],
                                       env=policy.environment(), timeout=5,
                                       on_stage=connect_from_parent if foreign else None)
                self.assertEqual(result.exit_evidence, 'confirmed')
                self.assertTrue(observed)
                self.assertEqual(set(observed), {not foreign})
                self.assertEqual(reads, [] if foreign else [True])
                if not foreign:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(result.stdout.strip(), b'' if stop else b'received')
