"""Capture the real adapter arguments at the process boundary, without launching clients."""
from pathlib import Path
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from workbench.adapters import parallel_policy, web_backends
from workbench.adapters.codex_git_root import CodexGitRoot


class PermissionTests(TestCase):
    def capture(self, agent, mode, *, root=None, directory=None, session=None, failure=False):
        execution = SimpleNamespace(working_directory=directory or Path.cwd(), cancelled=Mock(),
                                    token=SimpleNamespace(instance_id='test'))
        context = SimpleNamespace(final_delivery=mode == 'final',
                                  execution_policy='readonly_parallel_v1' if mode == 'parallel' else None)
        # A rejected profile must never trigger a retry under another permission mode.
        process = Mock(return_value=SimpleNamespace(returncode=1))

        def session_for(*args, fresh=False):
            return None if fresh else session

        common = dict(COLLAB_CONTEXT=context, active_run=lambda _: {'execution': execution},
                      build_agent_prompt=lambda *_: 'test', is_run_cancelled=lambda _: False,
                      prepare_execution_session=session_for, run_managed_process=process,
                      touch_agent_last_seen=Mock(), worker_reply=Mock())
        policy = SimpleNamespace(args=(), environment={})
        with patch.object(parallel_policy, 'prepare_text_policy', return_value=policy) as prepare:
            if agent == 'codex':
                web_backends.run_codex('chat', 'test', 1, 0, **common, AGENT_CODEX_TIMEOUT_SECONDS=1,
                                       CODEX_SANDBOX='workspace-write', resolve_codex_command=lambda: 'codex',
                                       codex_git_root=root)
                common['worker_reply'].assert_called_once()
                self.assertEqual(common['worker_reply'].call_args.args[-1], 'failed')
                if failure:
                    process.assert_not_called()
                    return common['worker_reply'].call_args.args[1]
            else:
                with patch.object(web_backends, 'grok_test_git_allowed', return_value=True) as git:
                    web_backends.run_grok('chat', 'test', 1, 0, **common, AGENT_GROK_TIMEOUT_SECONDS=1,
                                         GROK_SESSION_KEY='grok', resolve_grok_command=lambda: 'grok',
                                         build_grok_command=web_backends.build_grok_command,
                                         parse_grok_output=Mock(), save_agent_session_id=Mock())
                    self.assertEqual(git.called, mode == 'ordinary')
        self.assertEqual(prepare.called, mode == 'parallel')
        process.assert_called_once()
        return process.call_args.args[1], process.call_args.kwargs['diagnostic_metadata']

    def test_codex_mode_and_session_precedence(self):
        for mode in ('ordinary', 'final', 'parallel'):
            for session in (None, 'old'):
                with self.subTest(mode=mode, session=session):
                    root = Mock()
                    root.decision.return_value = 'matched'
                    command, metadata = self.capture('codex', mode, root=root, session=session)
                    if mode == 'ordinary':
                        root.decision.assert_called_once_with(Path.cwd(), 'test')
                        expected = ['-c', 'default_permissions="step1-git"']
                    else:
                        root.decision.assert_not_called()
                        expected = ['--sandbox', 'read-only']
                    self.assertEqual(command[2:command.index('--cd')], expected)
                    self.assertEqual(metadata['permission_profile_requested'],
                                     'step1-git' if mode == 'ordinary' else None)
                    self.assertEqual('--ephemeral' in command, mode == 'parallel')
                    self.assertEqual('resume' in command, bool(session) and mode != 'parallel')
                    if 'resume' in command:
                        self.assertLess(command.index('--cd'), command.index('resume'))

    @unittest.skipUnless(os.name == 'nt', 'Windows fixed local volume')
    def test_root_binding_and_replacement(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        target = base / '中文 project'
        copy = base / 'copy' / target.name
        child = target / 'child'
        child.mkdir(parents=True)
        copy.mkdir(parents=True)
        other = base / 'other'
        other.mkdir()
        root = CodexGitRoot.capture('test', str(target))
        self.assertEqual(root.status, 'registered')
        self.assertEqual(root.decision(target, 'foreign'), 'unverified')
        for policy, cwd, reason in (
            (CodexGitRoot.capture('test', None), target, 'unset'), (root, target, 'matched'),
            (root, child, 'other'), (root, copy, 'other'), (root, other, 'other'),
        ):
            for session in (None, 'old'):
                with self.subTest(reason=reason, cwd=cwd, session=session):
                    command, meta = self.capture('codex', 'ordinary', root=policy, directory=cwd, session=session)
                    expected = (['-c', 'default_permissions="step1-git"'] if reason == 'matched'
                                else ['--sandbox', 'workspace-write'])
                    self.assertEqual(command[2:command.index('--cd')], expected)
                    self.assertEqual(command[command.index('--cd') + 1], str(cwd))
                    self.assertEqual(meta['codex_git_root_decision'], reason)
                    self.assertNotIn(str(target), str(meta))
        with patch.object(Path, 'lstat', return_value=SimpleNamespace(
                st_mode=0o040755, st_file_attributes=0x400, st_dev=1, st_ino=10)):
            self.assertEqual(CodexGitRoot.capture('test', str(target)).status, 'invalid')
            self.assertEqual(root.decision(target, 'test'), 'unverified')
        target.rename(base / 'previous')
        self.capture('codex', 'ordinary', root=root, directory=target, failure=True)
        target.mkdir()
        with self.assertLogs(level='WARNING') as logs:
            command, meta = self.capture('codex', 'ordinary', root=root, directory=target)
        self.assertNotIn(str(target), str(logs.output))
        self.assertEqual(meta['codex_git_root_decision'], 'unverified')
        self.assertEqual(command[2:4], ['--sandbox', 'workspace-write'])

    @unittest.skipUnless(os.name == 'nt', 'Windows fixed local volume')
    def test_drive_separators_never_drop_directory_levels(self):
        target = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        relative = target.relative_to(target.anchor).as_posix()
        for separators in ('//', '\\\\', '/\\', '\\/'):
            with self.subTest(separators=separators):
                prefix = target.drive + separators
                actual = CodexGitRoot.capture('test', prefix + relative)
                self.assertEqual(actual.decision(target, 'test'), 'matched')
                # Parsing only the tail as UNC would consume the first two components.
                missing = prefix + 'missing-parent/absent-child/' + relative
                self.assertFalse(Path(missing).exists())
                self.assertEqual(CodexGitRoot.capture('test', missing).status, 'invalid')

    def test_directory_access_error_stops_before_launch_without_exposing_path(self):
        private = 'private-directory-marker'
        with patch.object(Path, 'is_dir', side_effect=PermissionError(13, 'access denied', private)):
            reply = self.capture('codex', 'ordinary', failure=True)
        self.assertIn('工作目录无法访问，未启动 Codex', reply)
        self.assertNotIn(private, reply)

    def test_no_implicit_git_profile(self):
        command, _ = self.capture('codex', 'ordinary')
        self.assertEqual(command[2:4], ['--sandbox', 'workspace-write'])
        for raw in ('', 'relative', 'C:\\', r'\\host\share', str(Path.cwd() / 'absent-directory'),
                    __file__, str(Path.cwd()) + '\\..', r'C:\*', '--port=9999'):
            with self.subTest(raw=raw):
                root = CodexGitRoot.capture('test', raw)
                self.assertEqual(root.status, 'invalid')
                command, meta = self.capture('codex', 'ordinary', root=root)
                self.assertEqual(command[2:4], ['--sandbox', 'workspace-write'])
                self.assertEqual(meta['codex_git_root_decision'], 'invalid')
        with patch('workbench.adapters.codex_git_root.local_scope', side_effect=OSError('private')):
            self.assertEqual(CodexGitRoot.capture('test', str(Path.cwd())).status, 'invalid')

    def test_grok_final_and_parallel_omit_ordinary_tools(self):
        for mode in ('ordinary', 'final', 'parallel'):
            with self.subTest(mode=mode):
                command, _ = self.capture('grok', mode)
                self.assertEqual(command[command.index('--permission-mode') + 1], 'dontAsk')
                self.assertIn('--no-subagents', command)
                allowed = [command[i + 1] for i, value in enumerate(command) if value == '--allow']
                if mode == 'ordinary':
                    self.assertEqual(allowed, ['Read', 'Grep', 'Bash', 'Write(./**)',
                                               'Bash(git *)', 'MCPTool(workbench_files__*)'])
                    self.assertNotIn('--deny', command)
                else:
                    self.assertEqual(allowed, [])
                    self.assertNotIn('--agent', command)
                    self.assertEqual(command[-3:], ['--deny', '*', '--disable-web-search'])

    def test_git_extra_requires_both_project_root_and_test_branch(self):
        root = Path(web_backends.__file__).resolve().parents[2]
        with patch.object(web_backends.subprocess, 'run') as git:
            git.return_value.stdout = 'feature/GitDiscussion\n'
            self.assertFalse(web_backends.grok_test_git_allowed(root.parent))
            git.assert_not_called()
            self.assertTrue(web_backends.grok_test_git_allowed(root))
            git.return_value.stdout = 'main\n'
            self.assertFalse(web_backends.grok_test_git_allowed(root))
            git.side_effect = OSError()
            self.assertFalse(web_backends.grok_test_git_allowed(root))
