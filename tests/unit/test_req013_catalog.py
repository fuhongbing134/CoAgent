"""Only local fixture catalogs. No user account metadata or calls."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench.adapters import model_catalog as catalog, model_selection
from workbench.adapters.model_selection import client_menu, dsh_model_patch, selection
from workbench.adapters import parallel_policy as policy
from workbench.agents import model_settings


def codex(name, *levels, visibility='list'):
    return dict(slug=name, visibility=visibility, supported_reasoning_levels=[
        dict(effort=value, description='do not publish') for value in levels])


def grok(name, *levels, supported=True, hidden=False):
    return dict(info=dict(id=name, model=name, hidden=hidden, supports_reasoning_effort=supported,
                         reasoning_efforts=[dict(value=value) for value in levels]),
                api_key='not-a-real-key')


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.env = {'USERPROFILE': str(self.root), 'AGENT_MODEL_SETTINGS_DIR': str(self.root)}
        for name in ('codex', 'grok'):
            folder = self.root / ('.' + name)
            folder.mkdir()
            self.env[name.upper() + '_HOME'] = str(folder)
        self.enterContext(patch.dict(os.environ, self.env))

    def publish(self, agent, rows):
        path = self.root / ('.' + agent) / 'models_cache.json'
        field = 'client_version' if agent == 'codex' else 'grok_version'
        path.write_text(json.dumps({field: 'fixture', 'identity': 'do not publish', 'models': rows}), 'utf8')
        return path

    def test_codex_filtered_per_model_and_refresh_without_login(self):
        self.publish('codex', [codex('gpt-6.3-astra', 'ultra', 'xhigh', 'max', 'persistent', 'low'),
                               codex('gpt-6-luna', 'low', 'max'), codex('gpt-6-x', 'high', visibility='hide'),
                               codex('--config', 'high'), codex('gpt-7\n--model', 'high')])
        menu = catalog.discover('codex', 'fixture')
        self.assertEqual(menu.levels, {'default': ('low',), 'gpt-6.3-astra': ('low', 'xhigh', 'max', 'ultra'),
                                      'gpt-6-luna': ('low', 'max')})
        self.assertNotIn('do not publish', json.dumps(menu.public()))
        self.publish('codex', [codex('gpt-8-sample', 'medium', 'high')])
        self.assertEqual(catalog.discover('codex', 'fixture').public()['models'], ['gpt-8-sample'])
        self.assertEqual(catalog.discover('codex', 'changed').public()['models'], [])
        self.assertEqual(client_menu('codex', 'not-a-cli', 'unknown', False).public()['models'], [])

    def test_grok_per_model_restrictions_and_explicit_empty(self):
        self.publish('grok', {
            'grok-4.7': grok('grok-4.7', 'xhigh', 'medium', 'ultra'),
            'grok-4.5': grok('grok-4.5', 'low', 'medium', 'high'),
            'grok-4.6': grok('grok-4.6', 'high', supported=False),
            'grok-4.8': grok('grok-4.8', 'high', hidden=True),
            'grok-4.7-build-fast': grok('grok-4.7-build-fast'),
            'grok-4.9': grok('grok-4.5', 'high'),
        })
        menu = catalog.discover('grok', 'fixture')
        self.assertNotIn('not-a-real-key', json.dumps(menu.public()))
        self.assertEqual(menu.levels, {'default': (), 'grok-4.7': ('medium', 'xhigh'),
                          'grok-4.5': ('low', 'medium', 'high'), 'grok-4.6': (), 'grok-4.7-build-fast': ()})
        self.publish('grok', {})
        self.assertEqual(catalog.discover('grok', 'fixture').public()['models'], [])

    def test_absent_and_unreadable_catalog_are_distinct(self):
        fallback = lambda: {'gpt-6.3-astra': ('max',)}
        self.assertEqual(catalog.discover('codex', 'fixture', bundled=fallback).source, '客户端内置目录')
        self.assertEqual(catalog.discover('grok', 'fixture').source, '版本兼容清单')
        path = self.publish('codex', [codex('gpt-6', 'low'), codex('gpt-6', 'high')])
        self.assertEqual(catalog.discover('codex', 'fixture', bundled=fallback).public()['models'], [])
        for raw in (b'[]', b'{"models":[],"models":[]}', b'{', b'\xff', b' ' * (catalog._MAX_BYTES + 1)):
            path.write_bytes(raw)
            self.assertEqual(catalog.discover('codex', 'fixture', bundled=fallback).public()['models'], [])

    def test_old_job_and_preferences_survive_withdrawal_without_launch_or_downgrade(self):
        db = self.root / 'test.db'
        def save(data):
            return model_settings.save(db, data, catalog_for=lambda a: catalog.discover(a, 'fixture'))
        self.publish('codex', [codex('gpt-7-preview', 'ultra', 'max')])
        value = model_settings.defaults()
        value['agents']['codex'].update(model='gpt-7-preview', effort='ultra')
        saved = save(value)
        self.model_settings = saved
        with patch('workbench.adapters.model_selection.capability', return_value=('fixture', True)):
            self.assertEqual(selection(self, 'codex', sys.executable)['effort'], 'ultra')
            self.publish('codex', [])
            with self.assertRaisesRegex(RuntimeError, '未启动'):
                selection(self, 'codex', sys.executable)
        self.assertEqual(model_settings.load(db), saved)
        draft = model_settings.load(db)
        draft['agents']['codex']['effort'] = 'max'
        with self.assertRaisesRegex(ValueError, '目录'):
            save(draft)
        self.assertEqual(model_settings.load(db), saved)
        other = model_settings.load(db)
        other['agents']['deepseek-harness'].update(model='deepseek-flash', effort='off')
        moved = save(other)
        self.assertEqual(moved['agents']['codex'], saved['agents']['codex'])
        moved['agents']['codex'] = model_settings.DEFAULT.copy()
        self.assertEqual(save(moved)['agents']['codex']['model'], 'default')

    def test_dsh_four_levels_and_default_omission(self):
        menu = catalog.discover('deepseek-harness', '0.2.2-rc.1')
        self.assertFalse(menu.allows('default', 'off'))
        self.assertFalse(menu.allows('deepseek-v4-pro', 'medium'))
        for model in menu.public()['models']:
            self.assertEqual(menu.levels[model], ('off', 'low', 'high', 'max'))
            for level in ('default', *menu.levels[model]):
                with dsh_model_patch(model, level) as patch_file:
                    config = json.loads(Path(patch_file).read_text('utf8'))[0]['config']
                    self.assertEqual(config['provider'], 'deepseek-account')
                    self.assertEqual(config.get('reasoningEffort', 'default'), level)
                self.assertFalse(Path(patch_file).exists())
        with dsh_model_patch('default') as patch_file:
            self.assertIsNone(patch_file)

    def test_dsh_only_accepts_the_checked_archive_and_resolved_shell(self):
        exe = self.root / 'DeepSeek Harness.exe'
        entry = 'app.asar/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'
        good = self.root / 'resources' / entry
        other = self.root / 'other' / entry
        with patch.object(model_selection, 'resolve_dsh_desktop_runtime') as runtime, \
                patch.object(model_selection, '_digest',
                             side_effect=lambda p: model_selection.DSH_SHELL if p == exe else model_selection.DSH_ASAR):
            runtime.return_value = (str(exe), str(other))
            self.assertFalse(model_selection.capability('deepseek-harness', 'dsh.cmd')[1])
            runtime.return_value = (str(exe), str(good))
            self.assertTrue(model_selection.capability('deepseek-harness', 'dsh.cmd')[1])
            runtime.return_value = None
            self.assertFalse(model_selection.capability('deepseek-harness', str(exe))[1])
            self.assertFalse(model_selection.capability('deepseek-harness', str(exe), launch_entry=other)[1])
            self.assertTrue(model_selection.capability('deepseek-harness', str(exe), launch_entry=good)[1])

    def test_dsh_builds_cannot_mix_electron_and_plugins(self):
        exe = self.root / 'DeepSeek Harness.exe'
        entry = exe.parent / 'resources/app.asar/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'
        pairs = {v:k for k,v in model_selection.DSH_BUILDS.items()}
        old, new = pairs['0.2.2-rc.1'], pairs['0.3.0-rc.3']
        for shell, archive, expected in (
            (*old, '0.2.2-rc.1'), (*new, '0.3.0-rc.3'),
            (old[0], new[1], None), (new[0], old[1], None), (new[0], 'unknown', None)
        ):
            with self.subTest(expected=expected), patch.object(
                    model_selection, '_digest', side_effect=[shell, archive]):
                version, ok = model_selection.capability('deepseek-harness', str(exe), launch_entry=entry)
                self.assertEqual((version, ok), (expected or '未知', bool(expected)))
                menu = client_menu('deepseek-harness', str(exe), version, ok)
                if expected:
                    self.assertEqual(menu.public()['models'], ['deepseek-v4-pro', 'deepseek-flash'])
                    self.assertTrue(menu.allows('deepseek-flash', 'max'))
                else:
                    self.assertFalse(menu.public()['models'])
                    self.assertIn('配套版本', menu.notice)
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root)):
            missing = client_menu('deepseek-harness', None, '未检测到', False)
        self.assertIn('未找到 dsh', missing.notice)
        self.assertEqual(missing.source, '客户端不可用')

    @unittest.skipUnless(os.name == 'nt', 'Windows desktop installation layout')
    def test_dsh_standard_install_fallback_honors_operator_and_requires_verified_build(self):
        from workbench.adapters import deepseek_command, web_backends
        shim = self.root / 'Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd'
        shim.parent.mkdir(parents=True)
        with patch.dict(os.environ, {'LOCALAPPDATA': str(self.root)}, clear=True), \
             patch.object(web_backends.shutil, 'which', return_value=None), \
             patch.object(web_backends, 'capability', return_value=('未知', False)) as check:
            self.assertIsNone(web_backends.resolve_dsh_command())
            check.assert_not_called()
            shim.touch()
            self.assertIsNone(web_backends.resolve_dsh_command())
            self.assertIn('标准目录', client_menu('deepseek-harness', None, '未检测到', False).notice)
            with self.assertRaisesRegex(RuntimeError, '安装不完整'):
                deepseek_command.build_dsh_command(str(shim), ['--json'])
            shell = shim.parents[4] / 'DeepSeek Harness.exe'
            entry = shim.parents[3] / 'app.asar/dsh/node_modules/@deepseek-ai/dsh/lib/bin.js'
            with self.assertRaisesRegex(RuntimeError, '安装已变化'):
                selection(None, 'deepseek-harness', str(shell), launch_entry=entry)
            check.return_value = ('0.3.0-rc.3', True)
            self.assertEqual(web_backends.resolve_dsh_command(), str(shim))
            os.environ['DSH_CLI'] = str(self.root / 'missing.cmd')
            self.assertIsNone(web_backends.resolve_dsh_command())

    def test_r6_ultra_stops_before_probe_ordinary_keeps_explicit_value(self):
        self.assertEqual(policy.model_arguments('codex', 'gpt-6.3-astra', 'ultra'),
                         ('--model', 'gpt-6.3-astra', '-c', 'model_reasoning_effort="ultra"'))
        with patch.object(policy, '_verified_digest', return_value=policy.CODEX_01773_SHA256), \
                patch.object(policy, '_probe') as probe:
            with self.assertRaisesRegex(RuntimeError, 'Ultra'):
                policy.prepare_text_policy('codex', sys.executable, self.root, self.env,
                                           model='gpt-6.3-astra', effort='ultra', policy_dir=self.root)
            probe.assert_not_called()
        with patch.object(policy, '_bundled', return_value={'models': [codex('gpt-6.3-astra', 'high')]}):
            for model in ('gpt-6.3-astra', 'gpt-8-preview'):
                with self.assertRaisesRegex(RuntimeError, '内置目录'):
                    policy._restricted_catalog(sys.executable, self.root, self.env, lambda: False,
                                               self.root, model, 'max')
