"""Regression for observed native/session and streaming boundary counterexamples."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from workbench.adapters.parallel_policy import NativeTextPolicy, ParallelLaunchGate, _grok_empty, _grok_environment
from workbench.execution.execution_tracking import ExecutionTracker, DomainBusy
from workbench.execution.progress_stream import AssistantStream
from workbench.storage.database_schema import ensure_schema


class PolicyBoundaryTests(unittest.TestCase):
    def test_native_command_requires_fresh_codex_and_denied_grok_tools(self):
        with tempfile.TemporaryDirectory() as directory:
            cwd = str(Path(directory).resolve())
            exe = str((Path(directory) / 'codex.exe').resolve())
            policy = NativeTextPolicy('codex', exe, (), 'frozen', cwd, {}, lambda:False)
            command = [exe, 'exec', '--sandbox', 'read-only', '--cd', cwd, '--ephemeral',
                       '--json', '--skip-git-repo-check', '--output-last-message', str(Path(cwd)/'answer'), '-']
            self.assertEqual(len(policy.check_command(command)), 64)
            for changed in (command + ['-c','features.multi_agent=true'],
                            [word for word in command if word != '--ephemeral'],
                            ['workspace-write' if word == 'read-only' else word for word in command],
                            command + ['resume','old-thread']):
                with self.assertRaises(RuntimeError):
                    policy.check_command(changed)
            from workbench.adapters.grok_adapter import command as grok_command
            exe = str((Path(directory) / 'grok.exe').resolve())
            policy = NativeTextPolicy('grok', exe, (), 'frozen', cwd, {}, lambda:False)
            command = grok_command(exe, Path(cwd)/'prompt', Path(cwd), 'old-session', True)
            self.assertEqual(len(policy.check_command(command)), 64)
            for changed in (command + ['--allow','Bash'], command + ['--agent','file-profile']):
                with self.assertRaises(RuntimeError):
                    policy.check_command(changed)

    def test_split_credentials_urls_and_quoted_values_never_escape_grok_preview(self):
        shown, sources = [], []
        stream = AssistantStream('grok', shown.append, event_emit=lambda text, source: (shown.append(text), sources.append(source)))
        chunks = ['进度 token=', 'SPLIT_FIXTURE_VALUE', ' Bearer ', 'SECOND_FIXTURE_VALUE',
                  ' password="quoted ', 'private value" https:/', '/private.example/x', ' 继续核对']
        for chunk in chunks:
            line = json.dumps(dict(type='text', data=chunk), ensure_ascii=False).encode()
            previous_count = len(sources)
            stream.feed('stdout', line + b'\n')
            if len(sources) > previous_count:
                self.assertEqual(sources[-1]['source_sha256'], hashlib.sha256(line).hexdigest())
            for text in shown:
                for secret in ('SPLIT_FIXTURE_VALUE', 'SECOND_FIXTURE_VALUE', 'quoted private value', 'private.example'):
                    self.assertNotIn(secret, text)
        self.assertIn('继续核对', shown[-1])
        self.assertIn('[redacted]', shown[-1])
        self.assertTrue(all(s['source_type'] == 'text' for s in sources))

    def test_grok_deltas_form_readable_bounded_replacement_not_token_lines(self):
        shown, sources = [], []
        stream = AssistantStream('grok', shown.append,
            event_emit=lambda text, source: (shown.append(text), sources.append(source)))
        for chunk in ['独立', '任务 ', '正在', '核对']:
            stream.feed('stdout', (json.dumps(dict(type='text', data=chunk), ensure_ascii=False)+'\n').encode())
        self.assertEqual(shown[-1], '独立任务 正在核对')
        for _ in range(12):
            stream.feed('stdout', (json.dumps(dict(type='text', data='核对材料 '*2000), ensure_ascii=False)+'\n').encode())
        self.assertLessEqual(len(shown[-1]), 4000)
        self.assertTrue(sources[-1]['preview_truncated'])
        self.assertEqual((sources[-1]['lane'], sources[-1]['display_mode']), ('answer_preview', 'replace'))
        before = list(shown)
        stream.feed('stdout', b'{"type":"text","data":"AFTER_CAP"}\n')
        self.assertEqual(shown, before)

    def test_unknown_grok_surface_shape_and_external_leader_are_blocked(self):
        env = _grok_environment({'GROK_CONFIG': '{"model":{"name":"preserved"}}'})
        self.assertEqual(json.loads(env['GROK_CONFIG'])['model'], {'name':'preserved'})
        self.assertFalse(json.loads(env['GROK_CONFIG'])['features']['managed_config'])
        self.assertNotIn('GROK_FOLDER_TRUST', env)
        value = dict(hooks=[], plugins=[], mcpServers=[], lspServers=[],
                     permissions=dict(managedSettingsExists=False, managedSettingsActive=False),
                     configSources=dict(layers=[]))
        for field in ('hooks', 'plugins', 'mcpServers', 'lspServers'):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                _grok_empty(json.dumps(dict(value, **{field:{}})), env)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'config.toml'
            path.write_text('[cli]\nuse_leader=true\n', encoding='utf-8')
            value['configSources']['layers'] = [dict(role='user',path=str(path))]
            with self.assertRaises(RuntimeError):
                _grok_empty(json.dumps(value), env)
        with self.assertRaises(RuntimeError):
            _grok_environment({'GROK_CONFIG':'{"features":true}'})

    def test_launch_gate_waits_for_two_and_abort_cannot_release_one_route(self):
        gate, entered = ParallelLaunchGate(), threading.Event()
        def first():
            entered.set()
            gate.wait(lambda:False)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(first)
            self.assertTrue(entered.wait(2))
            self.assertFalse(future.done())
            gate.wait(lambda:False)
            future.result(2)
        gate = ParallelLaunchGate()
        gate.abort()
        with self.assertRaises(RuntimeError):
            gate.wait(lambda:False)
        gate = ParallelLaunchGate()
        with self.assertRaises(RuntimeError):
            gate.wait(lambda:True)

    def test_fresh_codex_selection_preserves_old_thread_and_retained_owner_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'private.db'
            ensure_schema(path)
            tracker = ExecutionTracker(path)
            token = tracker.begin_run(agent_id='codex', conversation_id='room', instance_id='instance',
                                      source_kind='workbench', source_message_id=1, config_snapshot={})
            with closing(sqlite3.connect(path)) as db, db:
                db.execute("INSERT INTO workbench_sessions VALUES ('room','original-thread','time')")
            self.assertIsNone(tracker.select_legacy_session(token, 'codex', fresh=True))
            with closing(sqlite3.connect(path)) as db, db:
                self.assertEqual(db.execute('SELECT codex_thread_id FROM workbench_sessions').fetchone()[0], 'original-thread')
                db.execute("INSERT INTO execution_sessions(agent_id,conversation_id,owner_run_id,instance_id) VALUES ('codex','room','retained-other','old')")
            with self.assertRaises(DomainBusy):
                tracker.select_legacy_session(token, 'codex', fresh=True)
            with self.assertRaises(ValueError):
                tracker.select_legacy_session(token, 'grok', fresh=True)
