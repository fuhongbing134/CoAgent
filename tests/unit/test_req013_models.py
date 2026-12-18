"""Isolated HTTP + native command boundary. No external requests or credentials."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import web_chat as web
from workbench.agents import model_settings as settings
from workbench.adapters import model_catalog
from workbench.adapters.model_selection import capability, check_session, selection
from workbench.execution.managed_process import ManagedProcess, ProcessResult

API = '/api/model-settings'
RESET = '/api/model-session-reset'


class ModelSettingsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database = self.root / 'fixture.db'
        self.enterContext(patch.dict(os.environ, AGENT_MODEL_SETTINGS_DIR=str(self.root)))

        self.file = settings.settings_path(self.database)

    def save(self, value):
        return settings.save(self.database, value, catalog_for=lambda agent:
                             model_catalog.discover(agent, 'fixture', env={'USERPROFILE': str(self.root)}))

    def test_revision_and_write_failure(self):
        old = settings.defaults()
        def write(_):
            try:
                return self.save(old)['revision']
            except settings.SettingsConflict:
                return 'stale'
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(write, range(2)), [1, 'stale'])
        snapshot = settings.load(self.database)
        self.assertEqual(old['revision'], 0)
        self.assertEqual(settings.load(self.root / 'another.db'), settings.defaults())
        with patch('os.replace', side_effect=OSError):
            with self.assertRaises(OSError):
                self.save(snapshot)
        self.assertEqual(settings.load(self.database), snapshot)
        self.file.write_text('{"version":1,"version":2}', encoding='utf-8')
        with self.assertRaises(ValueError):
            settings.load(self.database)

    def test_reject_extra_or_cross_agent_flags(self):
        for key, value in [('version', True), ('revision', False), ('revision', -1), ('args', ['-c'])]:
            with self.assertRaises(ValueError):
                self.save({**settings.defaults(), key: value})
        for agent, field, val in [('codex', 'model', 'grok-4.6'), ('grok', 'effort', '--allow'),
                                  ('deepseek-harness', 'effort', 'high'), ('codex', 'provider', 'bad')]:
            data = settings.defaults()
            data['agents'][agent][field] = val
            with self.assertRaises(ValueError):
                self.save(data)
        self.assertFalse(self.file.exists())

    def test_new_and_resumed_id_must_be_unique_and_reusable(self):
        for event_type, field in [('thread.started', 'thread_id'), ('session', 'sessionId')]:
            for ids in ([], [''], ['-bad'], ['a b'], ['a', 'b'], ['a', None]):
                output = '\n'.join(json.dumps({'type': event_type, field: sid}) for sid in ids)
                with self.assertRaises(RuntimeError):
                    check_session(output, None, event_type, field)

    def test_unrecognized_client_cannot_silently_downgrade(self):
        self.assertFalse(capability('codex', sys.executable)[1])
        data = settings.defaults()
        data['agents']['codex']['model'] = 'gpt-6-sol'
        with self.assertRaises(ValueError):
            settings.save(self.database, data, catalog_for=lambda _: model_catalog.unavailable())
        self.model_settings = data
        with self.assertRaises(RuntimeError):
            selection(self, 'codex', sys.executable)


class ModelHTTPTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (self.root / 'specs').mkdir()
        for f in ('AGENTS.md', 'specs/README.md', 'auth.yml'):
            (self.root / f).write_text('fixture', encoding='utf-8')
        self.enterContext(patch.dict(os.environ, AGENT_MODEL_SETTINGS_DIR=str(self.root),
                          CODEX_HOME=str(self.root / 'codex'), GROK_HOME=str(self.root / 'grok'),
                          AGENT_R6_READONLY_PARALLEL='0', AGENT_R3_SAFE_RETRY='0', AGENT_EXECUTION_RECOVERY='0'))
        self.enterContext(patch.multiple(web, DB_PATH=self.root / 'fixture.db', PROJECT_DIR=self.root,
                          DSH_AUTH_PATCH=self.root / 'auth.yml', COLLAB_SERVICE=None, DOCS_SERVICE=None,
                          SERVICE_DATABASE_IDENTITY=None, SERVICE_INSTANCE_ID=None))
        self.file = settings.settings_path(web.DB_PATH)
        for agent in ('grok', 'dsh', 'codex'):
            name = 'resolve_' + agent + '_command'
            self.enterContext(patch.object(web, name, return_value=sys.executable))
            self.enterContext(patch.object(web.ChatHandler, name, staticmethod(lambda: sys.executable)))
        self.enterContext(patch('workbench.web.model_http.capability', return_value=('fixture', True)))
        self.enterContext(patch('workbench.adapters.model_selection.capability', return_value=('fixture', True)))
        self.enterContext(patch('workbench.adapters.codex_diagnostics.cli_version', return_value='fixture'))
        self.enterContext(patch.object(web.ChatHandler, 'log_message', lambda *_: None))
        self.server = self.enterContext(web.startup_server(0))
        self.db = self.enterContext(closing(web.connect_workbench()))
        with self.db:
            for name in settings.MODELS:
                self.db.execute('INSERT OR IGNORE INTO agents VALUES (?,?,?,?,?,?,?)',
                                (name, name, 'fixture', 'default', 'test', web.utc_now(), web.utc_now()))
        loop = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        loop.start()
        self.addCleanup(loop.join, 5)
        self.addCleanup(self.server.shutdown)
        self.headers = {'Content-Type': 'application/json', 'X-Capability-Token': web.CAPABILITY_TOKEN,
                        'Origin': 'http://127.0.0.1:' + str(self.server.server_port)}
        self.commands, self.switched = [], False

    def call(self, path=API, data=None, expected=200, **headers):
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)) as connection:
            connection.request('POST' if data is not None else 'GET', path,
                               json.dumps(data) if data is not None else None, {**self.headers, **headers})
            response = connection.getresponse()
            body = json.loads(response.read())
            self.assertEqual(response.status, expected, body)
            return body

    def test_orphan_run_and_unknown_job_fail_closed(self):
        with self.db:
            self.db.execute("""INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,
                               instance_id,config_snapshot,state) VALUES
                               ('lost','codex','default','workbench','old','{}','running')""")
        self.assertFalse(self.call()['reset_allowed'])
        with self.assertRaisesRegex(web.ExecutionAdmissionError, '模型设置'):
            web.begin_execution(0, source_kind='collaboration', job_id='unverified', call_id='owner')

    def test_auth_stale_bad_json_and_busy_reset(self):
        self.call(expected=403, **{'X-Capability-Token': 'wrong'})
        self.call(API, settings.defaults(), 403, Origin='http://elsewhere')
        self.call(API, settings.defaults(), 403, Host='wrong')
        self.call(API, settings.defaults(), 200)
        self.call(API, settings.defaults(), 409)
        reset = dict(agent_id='grok', conversation_id='default', revision=1,
                     binding_token=self.call()['options']['grok']['binding_token'])
        with self.db:
            self.db.execute("INSERT INTO collab_bindings VALUES ('a','default')")
            self.db.execute("INSERT INTO collab_jobs VALUES ('a','test','{}',0)")
            self.db.execute("INSERT INTO collab_lifecycle(job_id,phase) VALUES ('a','waiting_user')")
        self.assertFalse(self.call()['reset_allowed'])
        self.call(RESET, reset, 409)
        self.file.write_text('invalid', encoding='utf-8')
        self.call('/api/messages', dict(content='test', recipients=['codex']), 503)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM workbench_messages').fetchone()[0], 0)

    def native(self, owner, args, **kwargs):
        kwargs['on_running'](owner)
        sid = 'unexpected' if self.switched else 'remembered'
        if 'exec' in args:
            agent = 'codex'
            Path(args[args.index('--output-last-message') + 1]).write_text('ok', encoding='utf-8')
            events = [dict(type='thread.started', thread_id=sid), dict(type='turn.completed')]
        elif '--profile' in args:
            agent = 'deepseek-harness'
            path = Path(args[args.index('--json') - 1])
            self.patch_path = path
            self.dsh = json.loads(path.read_text(encoding='utf-8'))
            events = [dict(type='session', sessionId=sid), dict(type='final', text='ok')]
        else:
            agent = 'grok'
            events = [dict(type='text', data='ok'), dict(type='end', sessionId=sid,
                      stopReason='end_turn', modelUsage={args[args.index('--model') + 1] + '-build': {}})]
        self.commands.append((agent, args))
        output = '\n'.join(json.dumps(event) for event in events)
        return ProcessResult('completed', 0, output.encode(), b'', 'confirmed')

    def send(self, agents, expected='completed'):
        body = self.call('/api/messages', dict(content='test', conversation_id='default', recipients=agents), 202)
        for message in body['assistant_message_ids'].values():
            for _ in range(250):
                if not web.active_run(message):
                    break
                time.sleep(.02)
            self.assertIsNone(web.active_run(message))
            status, content = self.db.execute(
                'SELECT status,content FROM workbench_messages WHERE id=?', (message,)).fetchone()
            self.assertEqual(status, expected, content)

    @unittest.skipUnless(os.name == 'nt', 'Windows fixed local volume')
    def test_codex_context_reset_preserves_history_and_rechecks_git_root(self):
        self.enterContext(patch.object(ManagedProcess, 'run', lambda owner, args, **kw: self.native(owner, args, **kw)))
        self.send(['codex'])
        self.assertIn('--sandbox', self.commands[0][1])
        history = list(self.db.execute('SELECT * FROM workbench_messages ORDER BY id'))
        with self.db:
            self.db.execute('INSERT INTO workbench_sessions(conversation_id,codex_thread_id,updated_at) '
                            'VALUES (?,?,?)', ('other', 'separate', web.utc_now()))
            self.db.execute('INSERT INTO workbench_agent_sessions(conversation_id,agent_id,session_id,updated_at) '
                            'VALUES (?,?,?,?)', ('default', web.GROK_SESSION_KEY, 'independent', web.utc_now()))
        state = self.call()
        self.call(RESET, dict(agent_id='codex', conversation_id='default', revision=state['revision'],
                              binding_token=state['options']['codex']['binding_token']))
        sessions = 'SELECT conversation_id,codex_thread_id FROM workbench_sessions ORDER BY conversation_id'
        self.assertEqual([tuple(r) for r in self.db.execute(sessions)], [('other', 'separate')])
        self.assertEqual(self.db.execute('SELECT session_id FROM workbench_agent_sessions').fetchone()[0],
                         'independent')
        self.assertEqual(list(self.db.execute('SELECT * FROM workbench_messages ORDER BY id')), history)
        root = web.CodexGitRoot.capture(web.SERVICE_INSTANCE_ID, str(self.root.resolve()))
        self.switched = True
        with patch.object(web, 'CODEX_GIT_ROOT', root):
            self.send(['codex'])
        self.assertEqual(len(self.commands), 2)
        self.assertNotIn('resume', self.commands[1][1])
        self.assertIn('default_permissions="step1-git"', self.commands[1][1])
        self.assertEqual([tuple(r) for r in self.db.execute(sessions)],
                         [('default', 'unexpected'), ('other', 'separate')])

    def test_save_between_broadcast_registrations_only_changes_next_send(self):
        self.enterContext(patch.object(ManagedProcess, 'run', lambda owner, args, **kw: self.native(owner, args, **kw)))
        agents = ['codex', 'grok']
        state = settings.defaults()
        for agent in agents:
            state['agents'][agent]['model'] = settings.MODELS[agent][0]
        next_state = self.call(API, state)
        for agent in agents:
            next_state['agents'][agent]['model'] = settings.MODELS[agent][1]
        registrations = []

        def register(message, room, agent):
            web.register_active_run(message, room, agent)
            registrations.append(agent)
            if len(registrations) == 1:
                self.call(API, next_state)

        with patch.object(web.ChatHandler, 'register_active_run', staticmethod(register)):
            self.send(agents)
        self.assertCountEqual(registrations, agents)
        self.send(agents)
        self.assertEqual(len(self.commands), 4)
        for index in range(2):
            captured = {a: cmd[cmd.index('--model') + 1] for a, cmd in self.commands[2*index:2*index+2]}
            self.assertEqual(captured, {a: settings.MODELS[a][index] for a in agents})

    def test_desktop_chat_menu_save_resume_and_withdrawal(self):
        from workbench.adapters import chat_runtime, codex_desktop
        # Use a synthetic desktop identity and intercept every actual launch.
        exe = Path(sys.executable).resolve()
        desktop = codex_desktop.Desktop(codex_desktop._identity(exe), '0.178.0-alpha.5', '0.178.0', {})
        self.enterContext(patch.object(chat_runtime, '_desktop', desktop))
        self.enterContext(patch('workbench.web.model_http.capability', capability))
        self.enterContext(patch('workbench.adapters.model_selection.capability', capability))
        self.enterContext(patch.object(ManagedProcess, 'run', lambda owner, args, **kw: self.native(owner, args, **kw)))
        cache = self.root / 'codex/models_cache.json'
        cache.parent.mkdir(exist_ok=True)
        model = 'gpt-6.3-astra'
        item = dict(slug=model, visibility='list', supported_reasoning_levels=['max', 'ultra'])
        cache.write_text(json.dumps(dict(client_version='0.178.0', models=[item])), encoding='utf8')
        option = self.call()['options']['codex']
        self.assertEqual(option['version'], desktop.version)
        self.assertEqual(option['efforts_by_model'][model], ['max', 'ultra'])
        state = settings.defaults()
        for index, effort in enumerate(('ultra', 'max')):
            state['agents']['codex'] = dict(model=model, effort=effort)
            state = self.call(API, state)
            self.send(['codex'])
            args = self.commands[-1][1]
            self.assertEqual('resume' in args, bool(index))
            self.assertEqual(args[args.index('--model') + 1], model)
            self.assertIn('model_reasoning_effort="' + effort + '"', args)
        cache.write_text('{"client_version":"0.178.0","models":[]}', encoding='utf8')
        self.assertFalse(self.call()['options']['codex']['models'])
        self.send(['codex'], 'failed')
        self.assertEqual(len(self.commands), 2)
        self.assertEqual(settings.load(web.DB_PATH), state)
        self.assertEqual(self.db.execute('SELECT codex_thread_id FROM workbench_sessions').fetchone()[0], 'remembered')

    @unittest.skipUnless(os.name == 'nt', 'Windows desktop installation layout')
    def test_dsh_reinstall_preserves_choice_and_rechecks_actual_plugin_at_launch(self):
        from workbench.adapters import model_selection
        from workbench.adapters.deepseek_command import build_dsh_command
        agent = 'deepseek-harness'
        resources = self.root / 'desktop/resources'
        shim = resources / 'runtime/cli/bin/dsh.cmd'
        shim.parent.mkdir(parents=True)
        shell = resources.parent / 'DeepSeek Harness.exe'
        archive = resources / 'app.asar'
        for path in (shim, shell, archive):
            path.touch()
        pair = next(key for key, value in model_selection.DSH_BUILDS.items() if value == '0.3.0-rc.3')
        self.enterContext(patch.object(web, 'resolve_dsh_command', return_value=str(shim)))
        self.enterContext(patch.object(web.ChatHandler, 'resolve_dsh_command',
                                       staticmethod(lambda: str(shim) if shim.exists() else None)))
        self.enterContext(patch('workbench.web.model_http.capability', capability))
        self.enterContext(patch.object(model_selection, 'capability', capability))
        self.enterContext(patch.object(ManagedProcess, 'run', lambda owner, args, **kw: self.native(owner, args, **kw)))
        swapped = False

        def digest(path):
            if path == shell:
                return pair[0]
            if path == archive:
                return 'mismatch' if swapped else pair[1]
            return 'unknown'

        self.enterContext(patch.object(model_selection, '_digest', side_effect=digest))
        state = settings.defaults()
        state['agents'][agent] = dict(model='deepseek-v4-pro', effort='max')
        state = self.call(API, state)
        self.send([agent])
        self.assertEqual(self.dsh[0]['config']['reasoningEffort'], 'max')
        shim.unlink()
        self.assertEqual(self.call()['options'][agent]['version'], '未检测到')
        shim.touch()
        self.assertEqual(self.call()['options'][agent]['version'], '0.3.0-rc.3')
        self.send([agent])
        self.assertIn('--session-id', self.commands[-1][1])
        self.assertIn('remembered', self.commands[-1][1])

        def replace_after_selection(command, arguments):
            nonlocal swapped
            swapped = True
            return build_dsh_command(command, arguments)

        with patch('workbench.adapters.web_backends.build_dsh_command', replace_after_selection):
            self.send([agent], 'failed')
        self.assertEqual(len(self.commands), 2)
        self.assertEqual(settings.load(web.DB_PATH), state)
        self.assertFalse(self.call()['options'][agent]['available'])
        self.assertEqual(self.db.execute('SELECT session_id FROM workbench_agent_sessions').fetchone()[0],
                         'remembered')

    def test_broadcast_resume_rejection_and_explicit_targeted_reset(self):
        self.enterContext(patch.object(ManagedProcess, 'run', lambda owner, args, **kw: self.native(owner, args, **kw)))
        state = settings.defaults()
        self.assertTrue(self.call()['reset_allowed'])
        for index in range(2):
            for agent in settings.MODELS:
                choice = state['agents'][agent]
                choice['model'] = settings.MODELS[agent][index]
                if agent != 'deepseek-harness':
                    choice['effort'] = 'low'
            state = self.call(API, state)
            self.send(list(settings.MODELS))
            options = self.call()['options']
            self.assertEqual(len(self.commands), (index + 1) * 3)
            for agent, args in self.commands[-3:]:
                self.assertEqual('remembered' in args, bool(index))
                model = state['agents'][agent]['model']
                self.assertEqual(options[agent]['last']['model'], model)
                if agent == 'deepseek-harness':
                    self.assertEqual(args.count('--patch'), 3)
                    self.assertEqual(self.dsh[0]['config']['model'], model)
                    self.assertFalse(self.patch_path.exists())
                else:
                    self.assertEqual(args[args.index('--model') + 1], model)
                    if agent == 'grok':
                        self.assertEqual(options[agent]['last']['observed'], model + '-build')
                        self.assertEqual(args[args.index('--reasoning-effort') + 1], 'low')
                    else:
                        self.assertIn('model_reasoning_effort="low"', args)
        self.switched = True
        self.send(['codex'], 'failed')
        self.assertEqual(len(self.commands), 7)
        self.assertEqual(self.db.execute('SELECT codex_thread_id FROM workbench_sessions').fetchone()[0], 'remembered')
        reset = dict(agent_id='deepseek-harness', conversation_id='default', revision=2,
                     binding_token=options['deepseek-harness']['binding_token'])
        self.call(RESET, reset)
        with self.db:
            self.db.execute('INSERT INTO workbench_agent_sessions(conversation_id,agent_id,session_id,updated_at) '
                            'VALUES (?,?,?,?)', ('default', web.DSH_SESSION_KEY, 'fresh', web.utc_now()))
        self.call(RESET, reset, 409)
        reset['binding_token'] = self.call()['options']['deepseek-harness']['binding_token']
        self.call(RESET, reset)
        self.assertEqual([r[0] for r in self.db.execute('SELECT agent_id FROM workbench_agent_sessions')],
                         [web.GROK_SESSION_KEY])
        self.assertEqual(self.db.execute('SELECT count(*) FROM workbench_messages').fetchone()[0], 10)
        self.assertEqual(self.call(API, dict(settings.defaults(), revision=2))['revision'], 3)
