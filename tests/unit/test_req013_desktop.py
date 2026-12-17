"""Codex chat capability fixtures. No installed clients, personal profiles or model calls."""
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workbench.adapters import chat_runtime as rt, model_selection as picker
from workbench.adapters import parallel_policy as parallel
from workbench.agents.model_settings import defaults
from workbench.execution.managed_process import ManagedProcess, ProcessResult


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.exe = self.root / 'codex.exe'
        self.exe.write_bytes(b'not a real CLI')
        self.env = {'CODEX_HOME': str(self.root)}
        self.cache = self.root / 'models_cache.json'
        self.version = '0.178.0-alpha.5'
        flags = '  -m, --model <MODEL>\n  -c, --config <key=value>\n  --json\n  --skip-git-repo-check\n  -o, --output-last-message <FILE>\n'
        self.model = dict(slug='gpt-6.3-astra', visibility='list',
                          supported_reasoning_levels=[{'effort': 'ultra'}, {'effort': 'persistent'}])
        self.output = {
            ('--version',): 'codex-cli ' + self.version,
            ('exec', '--help'): flags + ' -s, --sandbox <MODE>\n -C, --cd <DIR>\n',
            ('exec', 'resume', '--help'): flags,
            ('debug', 'models', '--bundled'): json.dumps({'models': [self.model]}),
        }
        self.enterContext(patch.multiple(rt, _desktop=None, _desktop_issue=''))
        self.enterContext(patch.object(rt, 'desktop_candidate', return_value=str(self.exe)))
        self.run_cli = self.enterContext(patch.object(ManagedProcess, 'run', side_effect=self.offline))
        self.execution = SimpleNamespace(model_settings=defaults())
        self.execution.model_settings['agents']['codex'] = {'model': self.model['slug'], 'effort': 'ultra'}

    def offline(self, command, cwd, env, **kwargs):
        self.assertEqual(command[0], str(self.exe))
        self.assertNotEqual(cwd, str(self.root))
        self.assertEqual(env['CODEX_HOME'], cwd)
        self.assertEqual(env['USERPROFILE'], cwd)
        self.assertNotIn('OPENAI_API_KEY', env)
        self.assertGreater(kwargs['timeout'], 0)
        return ProcessResult('completed', 0, self.output[tuple(command[1:])].encode(), b'', 'confirmed')

    def menu(self):
        return picker.client_menu('codex', self.exe, *picker.capability('codex', self.exe), env=self.env)

    def publish(self, version, models):
        self.cache.write_text(json.dumps(dict(client_version=version, models=models)), encoding='utf8')

    def test_signed_desktop_works_in_chat_but_cannot_enter_r6(self):
        with patch.dict(os.environ, OPENAI_API_KEY='fixture'):
            rt.pin_chat_cli(lambda: 'obsolete.exe', self.env)
        self.assertEqual(self.env['CODEX_CLI'], str(self.exe))
        self.assertEqual(picker.capability('codex', self.exe), (self.version, True))
        self.assertEqual(self.menu().source, '客户端内置目录')
        for v in (self.version, '0.178.0'):
            self.publish(v, [self.model, dict(self.model, slug='gpt-7', visibility='hide')])
            self.assertEqual(self.menu().levels, {'default': (), 'gpt-6.3-astra': ('ultra',)})
            self.assertEqual(picker.selection(self.execution, 'codex', self.exe, env=self.env)['effort'], 'ultra')
        self.assertFalse(rt.parallel_status(True, str(self.exe), str(self.exe))[0])
        self.assertIn('Codex', rt.parallel_status(True, str(self.exe), str(self.exe))[1])
        self.assertFalse(picker.client_menu('codex', self.exe, self.version, True,
                                            restricted_catalog='{}').public()['models'])
        with self.assertRaisesRegex(RuntimeError, 'R6 native CLI'):
            parallel.prepare_text_policy('codex', self.exe, self.root, self.env)
        self.assertEqual(self.run_cli.call_count, 4)

    def test_withdrawal_incompatible_cache_and_replacement_fail_closed(self):
        rt.pin_chat_cli(lambda: None, self.env)
        for v, models in [('0.178.0-alpha.4', [self.model]), ('0.178.1', [self.model]),
                          ('0.178.0', []), ('0.178.0', [self.model, self.model])]:
            self.publish(v, models)
            self.assertFalse(self.menu().public()['models'])
            with self.assertRaisesRegex(RuntimeError, '未启动'):
                picker.selection(self.execution, 'codex', self.exe, env=self.env)
        self.cache.write_text('{', encoding='utf8')
        self.assertFalse(self.menu().public()['models'])
        self.cache.unlink()
        admitted = picker.capability('codex', self.exe)
        self.exe.write_bytes(b'replaced between capability and menu')
        self.assertFalse(picker.client_menu('codex', self.exe, *admitted, env=self.env).public()['models'])
        self.assertIn('重启', self.menu().notice)
        with self.assertRaisesRegex(RuntimeError, '未启动'):
            picker.selection(self.execution, 'codex', self.exe, env=self.env)
        self.assertEqual(self.run_cli.call_count, 4)

    def test_explicit_path_must_match_registered_image_to_be_probed(self):
        other = self.root / 'other' / 'codex.exe'
        other.parent.mkdir()
        other.write_bytes(self.exe.read_bytes())
        env = {'CODEX_CLI': str(other)}
        self.assertEqual(rt.pin_chat_cli(lambda: str(other), env), str(other))
        self.assertFalse(picker.capability('codex', other)[1])
        self.run_cli.assert_not_called()
        env['CODEX_CLI'] = str(self.exe)
        rt.pin_chat_cli(lambda: str(self.exe), env)
        self.assertTrue(picker.capability('codex', self.exe)[1])
        self.assertFalse(picker.capability('codex', other)[1])

    def test_broken_probes_do_not_promote_an_unknown_build(self):
        for args, bad in [(('--version',), 'some app 0.178.0'),
                          (('exec', '--help'), 'Use --model and --json'),
                          (('exec', 'resume', '--help'), self.output['exec', '--help'].replace('-c,', '-x,')),
                          (('debug', 'models', '--bundled'), '{"models":[]}')]:
            with self.subTest(args=args), patch.dict(self.output, {args: bad}):
                env = {}
                rt.pin_chat_cli(lambda: 'fallback.exe', env)
                self.assertEqual(env['CODEX_CLI'], str(Path('fallback.exe').resolve()))
                self.assertFalse(picker.capability('codex', self.exe)[1])
        self.run_cli.side_effect = None
        self.run_cli.return_value = ProcessResult('completed', 0, b'codex-cli 0.179.1', b'', 'unknown')
        self.assertIsNone(rt.pin_chat_cli(lambda: None, {}))
        self.assertIsNone(rt.registered_desktop())
