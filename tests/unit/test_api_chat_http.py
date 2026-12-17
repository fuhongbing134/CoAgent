"""Exercise real localhost routing against only temporary databases and a fake provider."""
from contextlib import ExitStack, closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

import web_chat as web
from workbench.api_chat.policy import ChatError
from workbench.web.text_chat_http import start_text_chat
from tests.integration.text_chat_server import DemoVault


class Offline:
    def __init__(self):
        self.catalogs = self.generations = 0

    def catalog(self, key):
        self.catalogs += 1
        return {'deepseek-flash': {'levels': ['off'], 'max_tokens': 1024}}

    def generate(self, key, model, effort, messages, max_tokens, emit, cancel):
        self.generations += 1
        emit('answer', '合成答案')
        return {'model': model, 'usage': None}


class LocalChatHTTP(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(temp).resolve()
        self.database = self.root / 'example.db'
        self.enterContext(patch.dict(os.environ, AGENT_TEXT_CHAT='1',
            AGENT_TEXT_CHAT_ROOT=str(self.root/'api'), AGENT_MODEL_SETTINGS_DIR=str(self.root/'settings'),
            AGENT_R6_READONLY_PARALLEL='0', AGENT_EXECUTION_RECOVERY='0', AGENT_R3_SAFE_RETRY='0'))
        self.enterContext(patch.multiple(web, DB_PATH=self.database, COLLAB_SERVICE=None,
            DOCS_SERVICE=None, SERVICE_DATABASE_IDENTITY=None, SERVICE_INSTANCE_ID=None))
        for agent in ('codex', 'dsh', 'grok'):
            self.enterContext(patch.object(web.ChatHandler, 'resolve_'+agent+'_command', staticmethod(lambda: None)))
        self.enterContext(patch.object(web.ChatHandler, 'log_message', lambda *_: None))
        self.fake = Offline()
        self.vaults = {}
        self.enterContext(patch('workbench.web.text_chat_http.WindowsVault',
                                side_effect=lambda scope: self.vaults.setdefault(scope, DemoVault())))
        self.enterContext(patch('workbench.api_chat.service.DeepSeek', return_value=self.fake))
        self.start_fixture()

    def start_fixture(self):
        self.lifetime = self.enterContext(ExitStack())
        self.server = self.lifetime.enter_context(web.startup_server(0))
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)
        self.headers = {'Content-Type': 'application/json', 'Origin': self.url,
                        'X-Capability-Token': web.CAPABILITY_TOKEN}
        thread = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.lifetime.callback(self.server.shutdown)

    def post(self, path, data, status=200, **headers):
        target = path if path.startswith('/') else '/api/text-chat/' + path
        body = data if isinstance(data, bytes) else json.dumps(data).encode()
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=6)) as conn:
            conn.request('POST', target, body, {**self.headers, **headers})
            response = conn.getresponse()
            obj = json.loads(response.read())
            self.assertEqual(response.status, status, obj)
            return obj

    def test_origin_token_shape_and_disabled(self):
        for headers in ({'Origin': 'http://else.invalid'}, {'X-Capability-Token': 'no'},
                        {'Host':'else.invalid'}, {'Content-Type':'text/plain'}):
            self.post('connect', {'key':'not-a-key'}, 400 if 'Content-Type' in headers else 403, **headers)
        self.post('connect', b'{"key":"first-value","key":"second-value"}', 400)
        self.post('connect', {'key':'not-a-key', 'url':'never'}, 400)
        self.post('connect?extra=1', {'key':'not-a-key'}, 404)
        self.post('history', {'id':'default'}, 400)
        self.post('send', {'messages':[]}, 400)
        with patch.object(self.server, 'text_chat', None):
            self.post('connect', {'key':'not-a-key'}, 404)
        self.assertEqual((self.fake.catalogs, self.fake.generations), (0,0))

    def test_cli_and_api_isolation(self):
        with closing(web.connect_workbench()) as db:
            schema = db.execute('SELECT sql FROM sqlite_schema ORDER BY name').fetchall()
            cid = self.post('create', {'title':'default'})['chat']['id']
            with patch.object(web.ChatHandler, 'resolve_working_directory') as resolve:
                self.post('/api/capabilities/probe', {'conversation_id': cid}, 400)
                resolve.assert_not_called()
            for text in ('hi', '@all hi', '@Codex hi', '@DeepSeek hi'):
                self.post('/api/messages', {'conversation_id':cid,'content':text}, 403)
            for _ in range(2):
                self.post('/api/messages', {'conversation_id':'default','content':'@Codex hello'}, 503)
            self.assertEqual(self.fake.catalogs, 0)
            self.headers['X-Chat-Connection'] = self.post('connect', {'key':'offline-local'})['connection']
            body = {'id':cid, 'revision':0, 'draft':1, 'question':'@Codex agent-collaboration',
                    'model':'deepseek-flash','effort':'off'}
            view = self.post('preview', body)
            data = {'id':cid,'request_id':view['request_id']}
            self.post('send', dict(body, request_id=data['request_id'], token=view['token'], confirmed=False))
            for _ in range(100):
                info = self.post('status', data)
                if info['status'] == 'completed':
                    break
                time.sleep(.01)
            self.assertEqual(info['answer'], '合成答案')
            self.post('disconnect', {})
            self.assertEqual(self.post('history', {'id':cid})['turns'][0]['answer'], '合成答案')
            self.assertEqual((self.fake.catalogs,self.fake.generations), (1,1))
            self.assertEqual(db.execute('SELECT sql FROM sqlite_schema ORDER BY name').fetchall(),schema)
            for table in ('workbench_messages','messages','execution_domains','collab_bindings'):
                self.assertEqual(db.execute(f'SELECT count(*) FROM {table}').fetchone()[0],0)

    def test_two_turn_l1_rehearsal_and_offline_workbench_restart(self):
        from tests.integration.text_chat_server import FIRST, SECOND, LimitedLive
        synthetic_key = 'offline-unique-no-persistence'
        with patch('workbench.api_chat.provider.DeepSeek', return_value=self.fake):
            guard = LimitedLive()
        self.server.text_chat.provider = guard
        token = self.post('connect', {'key': synthetic_key})['connection']
        self.headers['X-Chat-Connection'] = token
        cid = self.post('create', {'title':'demo'})['chat']['id']
        for draft, question in enumerate((FIRST, SECOND), start=1):
            chat = self.post('history', {'id':cid})['chat']
            data = dict(id=cid, revision=chat['revision'], draft=draft, question=question,
                        model='deepseek-flash', effort='off')
            view = self.post('preview', data)
            self.assertEqual(view['max_tokens'], 512)
            self.assertEqual(view['rounds'], draft - 1)
            rid = view['request_id']
            self.post('send', dict(data, request_id=rid, token=view['token'], confirmed=False))
            for _ in range(100):
                status = self.post('status', dict(id=cid, request_id=rid))
                if status['status'] == 'completed':
                    break
                time.sleep(.01)
            self.assertEqual(status['status'], 'completed')
        self.lifetime.close()
        for item in self.root.rglob('*'):
            if item.is_file():
                contents = item.read_bytes()
                for marker in (synthetic_key, token):
                    self.assertNotIn(marker.encode(), contents, item.name)
                if item.name != 'history.sqlite3':
                    self.assertNotIn(FIRST.encode(), contents, item.name)
        web.COLLAB_SERVICE = None
        self.start_fixture()
        self.headers['X-Chat-Connection'] = token
        turns = self.post('history', {'id':cid})['turns']
        self.assertEqual([t['question'] for t in turns], [FIRST, SECOND])
        self.assertEqual([t['answer'] for t in turns], ['合成答案'] * 2)
        self.post('models', {}, 401)
        self.assertEqual((self.fake.catalogs, self.fake.generations), (1, 2))

    def test_saved_key_http_is_local_only_and_isolated_across_restarts(self):
        secret = 'offline-http-key-marker'
        other = 'offline-http-replacement'
        for action, data in [('credentials', {}), ('remember', {'key': secret, 'version': ''}),
                             ('reuse', {'version': 'a'*32}), ('forget', {'version': 'a'*32})]:
            self.post(action, data, 403, Origin='https://else.invalid')
            self.post(action, data, 403, **{'X-Capability-Token': 'invalid'})
            self.post(action, dict(data, scope='foreign'), 400)
        self.post('forget', {'version': ''}, 400)
        self.post('remember', {'key': secret}, 400)
        self.post('reuse', {'version': True}, 400)
        self.post('connect', {'key': secret, 'remember': True}, 400)
        self.assertEqual(self.fake.catalogs, 0)
        temporary = self.post('connect', {'key': secret})
        self.assertEqual(self.post('credentials', {}), {'version': ''})
        self.post('disconnect', {}, **{'X-Chat-Connection': temporary['connection']})
        first = self.post('remember', {'key': secret, 'version': ''})
        v1 = first['version']
        self.assertRegex(v1, '^[a-f0-9]{32}$')
        state = self.post('credentials', {})
        self.assertEqual(state, {'version': v1})
        self.lifetime.close()
        for path in self.root.rglob('*'):
            if path.is_file():
                content = path.read_bytes()
                for value in (secret, v1, first['connection']):
                    self.assertNotIn(value.encode(), content)
        web.COLLAB_SERVICE = None
        self.start_fixture()
        self.assertEqual(len(self.vaults), 1)
        self.post('models', {}, 401, **{'X-Chat-Connection': first['connection']})
        self.assertEqual(self.post('credentials', {}), state)
        self.assertEqual(self.fake.catalogs, 2)
        with patch.object(self.fake, 'catalog', wraps=self.fake.catalog) as lookup:
            reused = self.post('reuse', state)
            lookup.assert_called_once_with(secret)
        changed = self.post('remember', dict(state, key=other))
        self.post('models', {}, 401, **{'X-Chat-Connection': reused['connection']})
        self.post('forget', state, 409)
        self.post('forget', {'version': changed['version']})
        self.assertEqual(self.post('credentials', {}), {'version': ''})
        self.assertEqual((self.fake.catalogs, self.fake.generations), (4, 0))
        for result in (state, first, reused, changed):
            self.assertNotIn(secret, json.dumps(result))
            self.assertNotIn(other, json.dumps(result))

    def test_saved_scope_is_bound_to_db_identity_and_history_directory(self):
        identity = web.SERVICE_DATABASE_IDENTITY
        self.post('remember', {'key':'offline-scope-key', 'version':''})
        other = start_text_chat(self.database, identity, self.root/'project', self.root/'separate')
        self.addCleanup(other.close)
        self.assertEqual(other.handle('credentials', {}), {'version': ''})
        self.assertEqual(len(self.vaults), 2)
        self.assertTrue(all(len(name) == 64 for name in self.vaults))
        with patch.object(self.server.text_chat, 'check', return_value=False):
            self.post('credentials', {}, 503)

    def test_path_identity_and_mandatory_storage(self):
        identity = web.SERVICE_DATABASE_IDENTITY
        for root in (None, 'relative', str(self.root/'project'/'sub')):
            with self.assertRaises(ChatError):
                start_text_chat(self.database, identity, self.root/'project', root)
        with self.assertRaises(ChatError):
            start_text_chat(self.database, (1, 2), self.root/'project', self.root/'test')
        with patch.object(self.server.text_chat, 'check', return_value=False):
            self.post('list', {}, 503)
