"""Offline REQ-015 state, billing, recovery and consent boundaries."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from workbench.api_chat.history import History
from workbench.api_chat.policy import ChatError, context
from workbench.api_chat.provider import ProviderError
from workbench.api_chat.service import TextChat
from workbench.api_chat.vault import SavedKey, VaultError
from tests.integration.text_chat_server import DemoVault


MODEL = 'deepseek-flash'
SYNTHETIC = 'local-not-a-real-credential'


class FakeProvider:
    def __init__(self):
        self.calls = []
        self.catalogs = 0
        self.error = None
        self.catalog_error = None
        self.pending = threading.Event()
        self.release = threading.Event()
        self.release.set()

    def catalog(self, key):
        self.catalogs += 1
        if self.catalog_error:
            raise ProviderError(self.catalog_error)
        return {MODEL: {'levels': ['off', 'low'], 'max_tokens': 800}}

    def generate(self, key, model, effort, messages, max_tokens, emit, cancel):
        self.calls.append((model, effort, messages, max_tokens))
        emit('process', 'nonpersistent')
        self.pending.set()
        self.release.wait(4)
        if self.error:
            raise ProviderError(self.error)
        emit('answer', 'reply-' + messages[-1]['content'])
        return {'model': model, 'usage': None}


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.fake = FakeProvider()
        self.now = 0
        self.restart()
        self.addCleanup(self.fake.release.set)
        self.owner = self.connect()
        self.cid = self.call('create', title='')['chat']['id']

    def restart(self):
        if hasattr(self, 'app'):
            self.app.close()
        self.app = TextChat(History(self.root, (45, 67)), str(self.root), provider=self.fake,
                            clock=lambda: self.now)
        self.addCleanup(self.app.close)

    def connect(self):
        return self.app.handle('connect', {'key': SYNTHETIC})['connection']

    def call(self, action, **data):
        return self.app.handle(action, data, self.owner)

    def history(self):
        return self.call('history', id=self.cid)

    def prepare(self, question='a', *, owner=None, draft=1, effort='low'):
        args = dict(id=self.cid, question=question, draft=draft, model=MODEL, effort=effort,
                    revision=self.history()['chat']['revision'])
        info = self.app.handle('preview', args, owner or self.owner)
        return info, dict(args, request_id=info['request_id'], token=info['token'], confirmed=True)

    def settle(self, rid):
        deadline = time.monotonic() + 4
        while self.app.active and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertIsNone(self.app.active)
        return self.call('status', id=self.cid, request_id=rid)

    def send(self, text):
        info, body = self.prepare(text)
        self.call('send', **body)
        return self.settle(info['request_id'])

    def test_seven_turns_restart_and_explicit_reconsent(self):
        for n in range(1, 8):
            response = self.send(str(n))
            self.assertEqual(response['status'], 'completed')
            self.assertIsNone(response['usage'])
        model, effort, messages, maximum = self.fake.calls[-1]
        self.assertEqual((model, effort, maximum), (MODEL, 'low', 800))
        self.assertEqual([m['content'] for m in messages[::2]], list('234567'))
        self.assertNotIn('nonpersistent', repr(messages))
        self.restart()
        self.assertEqual(len(self.history()['turns']), 7)
        self.assertEqual(self.fake.catalogs, 1)
        self.assertRaises(ChatError, self.prepare, 'next')
        self.owner = self.connect()
        info, body = self.prepare('next')
        self.assertTrue(info['confirm'])
        self.assertEqual(info['omitted'], 2)
        self.assertRaises(ChatError, self.call, 'send', **dict(body, confirmed=False))
        self.call('send', **body)
        self.assertEqual(self.settle(body['request_id'])['status'], 'completed')
        self.assertEqual(len(self.fake.calls), 8)
        self.app.close()  # Release the Windows ownership lock before scanning the test directory.
        for path in self.root.iterdir():
            if path.is_file():
                binary = path.read_bytes()
                for text in (SYNTHETIC, 'nonpersistent', self.owner, body['token']):
                    self.assertNotIn(text.encode(), binary)

    def test_failed_turn_skipped_and_other_chat_never_included(self):
        for n in range(1, 7):
            self.fake.error = 'balance' if n == 4 else None
            self.send(str(n))
        info, _ = self.prepare('7')
        self.assertEqual([m['content'] for m in info['messages'][::2]], list('123567'))
        self.assertFalse(info['confirm'])
        self.cid = self.call('create', title='other')['chat']['id']
        self.assertEqual(self.prepare('new')[0]['rounds'], 0)

    def test_same_request_deduplicated_even_after_lost_response(self):
        _, data = self.prepare()
        with ThreadPoolExecutor(max_workers=4) as executor:
            received = list(executor.map(lambda _: self.call('send', **data), range(8)))
        self.assertEqual({r['request_id'] for r in received}, {data['request_id']})
        self.settle(data['request_id'])
        self.call('send', **data)
        self.assertEqual(len(self.fake.calls), 1)
        self.assertRaises(ChatError, self.call, 'send', **dict(data, question='changed'))

    def test_other_page_revision_and_scope(self):
        self.send('first')
        second = self.connect()
        a, first_data = self.prepare('second')
        b, other_data = self.prepare('private', owner=second)
        self.assertFalse(a['confirm'])
        self.assertTrue(b['confirm'])
        self.assertRaises(ChatError, self.call, 'send', **other_data)
        self.app.handle('send', other_data, second)
        self.settle(b['request_id'])
        self.assertRaises(ChatError, self.call, 'send', **first_data)
        reloaded, _ = self.prepare('third')
        self.assertTrue(reloaded['confirm'])
        self.assertEqual(len(self.fake.calls), 2)

    def test_exact_context_limits_and_empty_preview(self):
        self.prepare('界🥝' * 2000)
        self.assertRaises(ChatError, self.prepare, '界🥝' * 2000 + 'x')
        pairs = [dict(question='y', answer='x'*7999, request_id='k')]
        self.assertEqual(len(context(pairs, '题'*4000)[0]), 3)
        pairs[0]['answer'] += 'x'
        self.assertEqual(len(context(pairs, '题'*4000)[0]), 1)
        self.assertRaises(ChatError, self.prepare, ' ')

    def test_background_preview_never_renews_key(self):
        for second in range(115, 1800, 115):
            self.now = second
            self.prepare(draft=second)
        self.now = 1800
        with self.assertRaises(ChatError) as raised:
            self.prepare(draft=1800)
        self.assertEqual(raised.exception.code, 'connection')
        self.assertNotIn(self.owner, self.app.connections)

    def test_recovery_advice_distinguishes_catalog_lookup_from_generation(self):
        for failure in ('network', 'timeout'):
            with self.subTest(catalog=failure):
                self.fake.catalog_error = failure
                with self.assertRaises(ChatError) as raised:
                    self.connect()
                self.assertEqual(raised.exception.code, failure)
                self.assertIn('检查网络连接后重新查询模型目录', str(raised.exception))
                self.assertNotIn('再次计费', str(raised.exception))
        self.assertEqual(self.fake.calls, [])
        self.fake.catalog_error = None
        for count, failure in enumerate(('network', 'timeout', 'incomplete'), 1):
            with self.subTest(generation=failure):
                self.fake.error = failure
                result = self.send(failure)
                self.assertEqual(len(self.fake.calls), count)
                self.assertIn('未自动重', result['reason'])
                self.assertIn('对话历史和平台用量', result['reason'])
                self.assertIn('可能再次计费', result['reason'])
                self.assertNotIn('查询模型目录', result['reason'])

    def test_stale_preview_catalog_and_connection_expiry(self):
        _, old = self.prepare('old')
        _, new = self.prepare('new', draft=2)
        self.assertRaises(ChatError, self.call, 'send', **old)
        self.assertRaises(ChatError, self.prepare, 'older')
        self.now += 120
        self.assertRaises(ChatError, self.call, 'send', **new)
        _, body = self.prepare('frozen')
        self.fake.catalog_error = 'network'
        self.assertRaises(ChatError, self.call, 'models')
        self.assertRaises(ChatError, self.call, 'send', **body)
        self.assertRaises(ChatError, self.prepare, 'refresh')
        self.fake.catalog_error = None
        self.call('models')
        self.assertRaises(ChatError, self.prepare, 'bad effort', effort='max')
        self.now += 1800
        self.assertRaises(ChatError, self.prepare)
        self.assertEqual(self.fake.calls, [])

    def test_auth_rejection_revokes_all_previews_and_frees_one_slot(self):
        self.send('kept')
        original = self.cid
        _, stale = self.prepare('not sent')
        others = [self.connect() for _ in range(3)]
        self.assertRaises(ChatError, self.connect)
        self.cid = self.call('create', title='another')['chat']['id']
        self.fake.error = 'auth'
        failure = self.send('rejected')
        self.assertEqual((failure['status'], failure['code'], failure['process']), ('failed', 'auth', ''))
        self.assertIn('凭据', self.history()['turns'][0]['reason'])
        self.assertEqual(set(self.app.connections), set(others))
        self.assertFalse(any(run.owner == self.owner for run in self.app.finished.values()))
        self.cid = original
        with self.assertRaises(ChatError) as refused:
            self.call('send', **stale)
        self.assertEqual(refused.exception.code, 'connection')
        self.assertRaises(ChatError, self.prepare)
        self.assertRaises(ChatError, self.call, 'models')
        self.assertEqual(len(self.fake.calls), 2)
        self.assertEqual(self.fake.catalogs, 4)
        self.fake.error = None
        self.assertTrue(self.prepare(owner=others[0])[0]['confirm'])
        self.owner = self.connect()
        self.assertTrue(self.prepare()[0]['confirm'])
        self.assertEqual(self.send('next')['status'], 'completed')

    def test_auth_rejection_during_directory_refresh_requires_reconnect(self):
        _, stale = self.prepare('not sent')
        self.fake.catalog_error = 'auth'
        with self.assertRaises(ChatError) as refused:
            self.call('models')
        self.assertEqual((refused.exception.code, refused.exception.status), ('connection', 401))
        self.assertNotIn(self.owner, self.app.connections)
        self.fake.catalog_error = None
        self.assertRaises(ChatError, self.call, 'send', **stale)
        self.assertRaises(ChatError, self.call, 'models')
        self.owner = self.connect()
        self.assertEqual(self.prepare()[0]['rounds'], 0)
        self.assertFalse(self.fake.calls)

    def test_saved_key_replacement_deletion_and_history(self):
        self.app.vault = store = DemoVault()
        op = self.app.handle
        other = self.owner
        first = op('remember', dict(key='synthetic-one', version=''))
        v1 = first['version']
        self.owner = first['connection']
        self.send('first turn')
        _, old = self.prepare()
        second = op('reuse', dict(version=v1))['connection']
        self.assertTrue(self.prepare(owner=second)[0]['confirm'])
        # Fill the fourth slot with the same key, entered manually.
        manual = op('connect', dict(key='synthetic-one'))['connection']
        self.assertRaises(ChatError, op, 'remember', dict(key='new-unknown', version=''))
        self.fake.catalog_error = 'auth'
        self.assertRaises(ChatError, op, 'remember', dict(key='new-unknown', version=v1))
        self.fake.catalog_error = None
        with patch.object(self.fake, 'catalog', return_value={}):
            self.assertRaises(ChatError, op, 'remember', dict(key='no-model', version=v1))
        self.assertEqual(store.record.version, v1)
        self.assertEqual(set(self.app.connections), {self.owner, second, manual, other})
        new = op('remember', dict(key='synthetic-two', version=v1))
        v2 = new['version']
        self.assertNotEqual(v1, v2)
        self.assertEqual(set(self.app.connections), {new['connection'], other})
        self.assertRaises(ChatError, self.call, 'send', **old)
        self.owner = new['connection']
        preview, pending = self.prepare()
        self.assertTrue(preview['confirm'])
        catalogs = self.fake.catalogs
        for action in ('forget', 'reuse', 'remember'):
            data = {'version': v1}
            if action == 'remember':
                data['key'] = 'obsolete-key'
            with self.assertRaises(ChatError) as exc:
                op(action, data)
            self.assertEqual(exc.exception.code, 'stale')
        self.assertEqual(op('forget', dict(version=v2)), {'version': ''})
        self.assertRaises(ChatError, self.call, 'send', **pending)
        self.assertEqual(set(self.app.connections), {other})
        self.assertIsNone(store.read())
        self.assertEqual(self.history()['turns'][0]['answer'], 'reply-first turn')
        self.assertEqual((self.fake.catalogs, len(self.fake.calls)), (catalogs, 1))
        created = op('remember', dict(key='synthetic-two', version=''))
        self.assertNotEqual(v2, created['version'])
        self.assertRaises(ChatError, op, 'forget', dict(version=v2))

    def test_storage_failure_never_downgrades_or_reveals_a_secret(self):
        op = self.app.handle
        self.assertRaises(ChatError, op, 'remember', dict(key=SYNTHETIC, version=''))
        self.app.vault = store = DemoVault()
        old = op('remember', dict(key='first-demo', version=''))
        version = old['version']
        for method, action, data in (
            ('write', 'remember', dict(key='other-key', version=version)),
            ('read', 'credentials', {}),
            ('read', 'reuse', dict(version=version)),
            ('delete', 'forget', dict(version=version)),
        ):
            with patch.object(store, method, side_effect=VaultError('secret-marker')):
                with self.assertRaises(ChatError) as error:
                    op(action, data)
                self.assertEqual(error.exception.code, 'vault')
                self.assertNotIn('secret-marker', str(error.exception))
                self.assertEqual(store.record.version, version)
                self.assertEqual(len(self.app.connections), 2)
        with patch.object(store, 'read', side_effect=VaultError()):
            self.connect()
        self.assertEqual(self.fake.catalogs, 4)
        self.owner = old['connection']
        _, args = self.prepare()
        store.delete()  # deleted directly in the OS, outside this server
        self.assertRaises(ChatError, self.call, 'send', **args)
        self.assertFalse(self.fake.calls)

    def test_generation_prevents_key_changes_even_after_lookup(self):
        op = self.app.handle
        self.app.vault = store = DemoVault()
        old = op('remember', dict(key='original-demo', version=''))
        change = dict(version=old['version'], key='replace-demo')
        self.fake.release.clear()
        view, message = self.prepare()

        def during_catalog(key):
            self.call('send', **message)
            self.assertTrue(self.fake.pending.wait(2))
            self.assertRaises(ChatError, op, 'forget', dict(version=old['version']))
            return {MODEL: {'levels': ['low'], 'max_tokens': 800}}

        with patch.object(self.fake, 'catalog', side_effect=during_catalog):
            self.assertRaises(ChatError, op, 'remember', change)
        self.assertRaises(ChatError, op, 'forget', dict(version=old['version']))
        self.assertRaises(ChatError, op, 'remember', change)
        self.assertEqual(store.record.version, old['version'])
        self.fake.release.set()
        self.assertEqual(self.settle(view['request_id'])['status'], 'completed')

    def test_external_edit_during_lookup_rejects_late_result(self):
        self.app.vault = store = DemoVault()
        newer = SavedKey('b'*32, 'newer-demo')

        def changed(key):
            store.write(newer)
            return {MODEL: {'levels': ['low'], 'max_tokens': 800}}

        with patch.object(self.fake, 'catalog', side_effect=changed):
            self.assertRaises(ChatError, self.app.handle, 'remember', dict(key=SYNTHETIC, version=''))
        self.assertEqual(store.record, newer)
        self.assertEqual(len(self.app.connections), 1)

    def test_stop_does_not_allow_late_success_or_next_history(self):
        self.fake.release.clear()
        info, data = self.prepare()
        self.call('send', **data)
        self.assertTrue(self.fake.pending.wait(2))
        args = dict(id=self.cid, request_id=info['request_id'])
        self.assertEqual(self.call('status', **args)['process'], 'nonpersistent')
        self.assertEqual(self.app.handle('status', args)['process'], '')
        self.assertRaises(ChatError, self.call, 'delete', id=self.cid, revision=1)
        self.assertEqual(self.call('stop', **args)['status'], 'stopped')
        self.fake.release.set()
        self.assertEqual(self.settle(info['request_id'])['status'], 'stopped')
        self.assertEqual(self.prepare()[0]['rounds'], 0)
        self.assertEqual(self.history()['turns'][0]['answer'], '')
        done = self.send('later')
        self.assertEqual(done['status'], 'completed')
        last = self.history()['turns'][-1]
        self.assertEqual(self.call('stop', id=self.cid, request_id=last['request_id'])['status'], 'completed')

    def test_early_stop_and_watchdog(self):
        _, data = self.prepare()
        with self.app.lock:
            self.call('send', **data)
            self.call('stop', id=self.cid, request_id=data['request_id'])
        self.assertEqual(self.settle(data['request_id'])['status'], 'stopped')
        self.assertEqual(self.fake.calls, [])
        self.fake.release.clear()
        _, body = self.prepare('timeout')
        self.call('send', **body)
        self.assertTrue(self.fake.pending.wait(2))
        self.now += 181
        result = self.call('status', id=self.cid, request_id=body['request_id'])
        self.assertEqual(result['status'], 'incomplete')
        self.assertIn('可能再次计费', result['reason'])
        self.fake.release.set()
        self.assertEqual(self.settle(body['request_id'])['status'], 'incomplete')

    def test_close_tab_revokes_stream_without_cancelling(self):
        self.fake.release.clear()
        _, data = self.prepare()
        self.call('send', **data)
        self.assertTrue(self.fake.pending.wait(2))
        self.assertRaises(ChatError, self.call, 'disconnect')
        self.call('detach')
        self.assertEqual(self.call('status', id=self.cid, request_id=data['request_id'])['process'], '')
        self.fake.release.set()
        self.assertEqual(self.settle(data['request_id'])['status'], 'completed')
        self.assertEqual(len(self.fake.calls), 1)

    def test_write_failure_no_generate_and_no_unsaved_success(self):
        _, body = self.prepare()
        with patch.object(self.app.history, 'begin', side_effect=sqlite3.Error('internal')):
            self.assertRaises(ChatError, self.call, 'send', **body)
        self.assertEqual(self.fake.calls, [])
        with patch.object(self.app.history, 'finish', side_effect=sqlite3.Error('internal')):
            result = self.send('question')
            self.assertEqual(result['status'], 'interrupted')
            self.assertIn('未能保存', result['reason'])
        self.assertRaises(ChatError, self.prepare)
        self.call('disconnect')
        self.assertEqual(self.history()['turns'][0]['status'], 'interrupted')
        rid = self.history()['turns'][0]['request_id']
        self.assertEqual(self.call('status', id=self.cid, request_id=rid)['status'], 'interrupted')
        self.restart()
        self.assertEqual(self.history()['turns'][0]['status'], 'interrupted')
        self.assertEqual(len(self.fake.calls), 1)

    def test_delete_revokes_preview_and_cache_only_for_target(self):
        self.send('a')
        _, old = self.prepare()
        other = self.call('create', title='other')['chat']
        self.call('delete', id=self.cid, revision=old['revision'])
        self.assertRaises(ChatError, self.call, 'send', **old)
        self.assertRaises(ChatError, self.history)
        self.assertFalse(self.app.finished)
        self.assertEqual(self.call('list')['chats'], [other])

    def test_limits_and_input_validation(self):
        for _ in range(3):
            self.connect()
        self.assertRaises(ChatError, self.connect)
        self.assertEqual(self.fake.catalogs, 4)
        self.assertRaises(ChatError, self.call, 'create', title='a'*81)
        self.assertRaises(ChatError, self.call, 'history', id='default')
        self.assertRaises(ChatError, self.call, 'history', id=self.cid, before=True)
        self.assertRaises(ChatError, self.call, 'connect', key=SYNTHETIC, target='other')
        self.assertRaises(ChatError, self.call, 'list', messages=[])
        self.assertRaises(ChatError, self.call, 'other')

    def test_catalog_cleanup_error_blocks_new_generation(self):
        _, body = self.prepare()
        with patch.object(self.fake, 'catalog', side_effect=ProviderError('cleanup')):
            self.assertRaises(ChatError, self.connect)
        self.assertRaises(ChatError, self.call, 'send', **body)
        self.assertFalse(self.fake.calls)
        self.assertEqual(self.history()['turns'], [])
