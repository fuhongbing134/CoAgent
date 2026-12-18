"""Capture the real adapter arguments at the process boundary, without launching clients."""
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from workbench.adapters import parallel_policy, web_backends


class PermissionTests(TestCase):
    def capture(self, agent, mode, *, profile=False):
        execution = SimpleNamespace(working_directory=Path.cwd(), cancelled=Mock())
        context = SimpleNamespace(final_delivery=mode == 'final',
                                  execution_policy='readonly_parallel_v1' if mode == 'parallel' else None)
        process = Mock(side_effect=TimeoutError('stop at process boundary'))
        common = dict(COLLAB_CONTEXT=context, active_run=lambda _: {'execution': execution},
                      build_agent_prompt=lambda *_: 'test', is_run_cancelled=lambda _: False,
                      prepare_execution_session=Mock(return_value=None), run_managed_process=process,
                      touch_agent_last_seen=Mock(), worker_reply=Mock())
        policy = SimpleNamespace(args=(), environment={})
        with patch.object(parallel_policy, 'prepare_text_policy', return_value=policy) as prepare:
            if agent == 'codex':
                # Simulate the resolved directory comparison without requiring a personal path.
                execution.working_directory = Mock()
                execution.working_directory.resolve.return_value = Path('project' if profile else 'copy')
                with patch.object(Path, 'resolve', return_value=Path('project')):
                    web_backends.run_codex('chat', 'test', 1, 0, **common, AGENT_CODEX_TIMEOUT_SECONDS=1,
                                           CODEX_SANDBOX='workspace-write', resolve_codex_command=lambda: 'codex',
                                           save_codex_thread_id=Mock())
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

    def test_codex_profile_and_read_only_precedence(self):
        for mode in ('ordinary', 'final', 'parallel'):
            for profile in (True, False):
                with self.subTest(mode=mode, profile=profile):
                    command, metadata = self.capture('codex', mode, profile=profile)
                    expected = ['--sandbox', 'read-only']
                    if mode == 'ordinary':
                        expected = (['-c', 'default_permissions="step1-git"'] if profile
                                    else ['--sandbox', 'workspace-write'])
                    self.assertEqual(command[2:command.index('--cd')], expected)
                    self.assertEqual(metadata['permission_profile_requested'],
                                     'step1-git' if mode == 'ordinary' and profile else None)
                    self.assertEqual('--ephemeral' in command, mode == 'parallel')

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
