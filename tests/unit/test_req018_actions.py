"""REQ-018. Browser action authorization and crash recovery. No live account or app data."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from http.client import HTTPMessage
from io import BytesIO, StringIO
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import remote
from workbench.delivery.actions import Actions, GitActions
from workbench.delivery.reader import Unavailable, require
from workbench.delivery.service import DeliveryService
from workbench.web import delivery_http, routes


class Adapter:
    """An effect with a separately controllable acknowledgment and independent lookup."""
    calls = 0
    fail = False
    observed = False
    existing = False
    url = 'https://github.com/owner/project/pull/17'

    def inspect(self, target, current):
        return dict(branch='feature/example', head='0' * 40, files=[])

    def preview(self, target, current, data):
        return dict(summary='private preview', existing_url=self.url if self.existing else None)

    def execute(self, target, current, preview, started):
        remember_pr = started(dict(branch='feature/example', head='1' * 40))
        self.calls += 1
        if self.fail:
            raise RuntimeError('private credential')
        if preview.action == 'pr':
            remember_pr(17)
        return self.reconcile(target, current, preview.action, {}, success=True)

    def reconcile(self, target, current, action, evidence, *, success=False):
        if self.observed or success:
            return dict(branch='feature/example', head='1' * 40, commit='2' * 40, url=self.url)


class PanelTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / 'repo'
        self.root.mkdir()
        self.directory = base / 'journal'
        self.target = SimpleNamespace(root=str(self.root), repo='owner/project', account='owner',
                                      identity=('dir', 'meta'), check=lambda p: require(p == self.root, 'root'))
        self.adapter = Adapter()
        self.boot()

    def boot(self, *allowed):
        self.service = DeliveryService(self.target, 'fixture', (1, 2))
        self.actions = Actions(self.service, allowed=allowed or ('commit', 'push', 'pr'), directory=self.directory)
        self.actions.backend = self.adapter
        self.base = self.room('ordinary')

    def room(self, room):
        return dict(conversation_id=room, delivery_version=self.service.view(room)['version'], panel_id='c' * 32)

    def test_branch_actions_require_explicit_opt_in_and_strict_fields(self):
        payload = dict(self.base, action='branch', name='feat/custom', head='1' * 40)
        for mode in ({}, {'mode': 'backup'}):
            self.assertEqual(self.post('preview', payload | mode)[0], 409)
        for extra in ({'mode': 'discard'}, {'mode': True}, {'mode': 'backup', 'backup_id': 'a' * 32},
                      {'head': 'main'}, {'paths': ['any']}, {'force': True}):
            self.assertEqual(self.post('preview', payload | extra)[0], 400)
        for extra in ({'mode': 'backup'}, {'name': 'other'}, {'paths': []}):
            self.assertEqual(self.post('confirm', dict(self.base, preview_id='1' * 64) | extra)[0], 400)
        self.assertFalse(self.adapter.calls)

    def post(self, command, data, *, headers=None, duplicate='', raw=None, active=True, directory=None):
        h = routes.ChatHandler.__new__(routes.ChatHandler)
        h.path = delivery_http.PREFIX + command
        h.server = SimpleNamespace(server_port=8765, delivery=self.service,
                                   delivery_actions=self.actions if active else None)
        h.CAPABILITY_TOKEN = 'fixture'
        h.client_address = ('127.0.0.1', 1234)
        h.resolve_working_directory = lambda room: directory or self.root
        h.send_json = Mock()
        body = raw if raw is not None else json.dumps(data).encode()
        h.headers = HTTPMessage()
        defaults = {'Host': '127.0.0.1:8765', 'Origin': 'http://127.0.0.1:8765',
                    'X-Capability-Token': 'fixture', 'Content-Type': 'application/json',
                    'Content-Length': str(len(body))}
        for name, value in {**defaults, **(headers or {})}.items():
            h.headers[name] = value
        if duplicate:
            h.headers[duplicate] = defaults[duplicate]
        h.rfile = BytesIO(body)
        h.do_POST()
        h.send_json.assert_called_once()
        return h.send_json.call_args.args

    def preview(self, action='commit', **more):
        kwargs = dict(paths=['one.txt'], message='private title') if action == 'commit' else {}
        if action == 'pr':
            kwargs.update(title='private title', body='private body')
        code, result = self.post('preview', {**self.base, 'action': action, **kwargs, **more})
        self.assertEqual(code, 200, result)
        return dict(self.base, preview_id=result['preview_id'])

    def test_check_only_has_no_journal_grant_or_action(self):
        self.assertEqual(self.post('check', self.base)[0], 404)
        with patch('workbench.delivery.actions.Journal') as journal:
            self.actions = Actions(self.service, allowed=(), merge_check=True)
            journal.assert_not_called()
        for name in ('merge', 'inspect', 'preview', 'confirm', 'reconcile', 'cancel'):
            self.assertEqual(self.post(name, self.base)[0], 404)
        with self.assertRaisesRegex(Unavailable, 'disabled'):
            self.actions.handle('inspect', self.base, lambda room: self.root)
        with patch('workbench.delivery.merge_check.MergeCheck.inspect', return_value={'state': 'none'}) as check:
            self.assertEqual(self.post('check', self.base, headers={'Origin': 'null'})[0], 403)
            self.assertEqual(self.post('check', self.base, duplicate='X-Capability-Token')[0], 403)
            self.assertEqual(self.post('check', dict(self.base, conversation_id='api:' + 'a' * 32))[0], 403)
            for key in ('action', 'url', 'number', 'preview_id', 'branch'):
                self.assertEqual(self.post('check', dict(self.base, **{key: 'merge'}))[0], 400)
            self.assertEqual(self.post('check', self.base, directory=self.directory)[0], 409)
            self.assertEqual(self.post('check', dict(self.base, delivery_version='0' * 32))[0], 409)
            check.assert_not_called()
            before = self.service.view('ordinary')
            self.assertEqual(self.post('check', self.base), (200, {'state': 'none'}))
            self.assertEqual(self.service.view('ordinary'), before)
            self.assertFalse(self.service.busy)
            check.assert_called_once_with()

    def test_check_and_writes_have_separate_contracts(self):
        self.actions = Actions(self.service, allowed=('pr',), merge_check=True, directory=self.directory)
        self.actions.backend = self.adapter
        ticket = self.preview('pr')
        with patch('workbench.delivery.merge_check.MergeCheck.inspect', side_effect=RuntimeError('secret')):
            code, data = self.post('check', self.base)
        self.assertEqual(code, 503)
        self.assertNotIn('secret', str(data))
        self.assertEqual(self.adapter.calls, 0)
        self.assertEqual(self.post('preview', dict(self.base, action='merge'))[0], 400)
        self.assertEqual(self.post('cancel', ticket)[0], 200)

    def test_default_closed_same_origin_only(self):
        self.assertEqual(self.post('inspect', self.base, active=False)[0], 404)
        self.assertEqual(self.post('merge', self.base)[0], 404)
        for headers in [{'Origin': 'null'}, {'Host': 'other.test'}, {'X-Capability-Token': 'wrong'},
                        {'Sec-Fetch-Site': 'same-site'}, {'Content-Type': 'text/plain'},
                        {'Transfer-Encoding': 'chunked'}]:
            self.assertEqual(self.post('inspect', self.base, headers=headers)[0], 403)
        for field in ['Host', 'Origin', 'X-Capability-Token', 'Content-Length', 'Content-Type']:
            self.assertEqual(self.post('inspect', self.base, duplicate=field)[0], 403)
        for name in ['api-channel', 'docs_channel']:
            with patch.object(delivery_http, 'api_id' if name.startswith('api') else 'reserved', return_value=True):
                self.assertEqual(self.post('inspect', self.room(name))[0], 403)

    def test_no_freeform_command_or_mixed_fields(self):
        for extra in [dict(action='merge'), dict(action='push', title='other'), dict(action='pr', body='', title=' '),
                      dict(action='commit', paths=['a', 'a'], message='m'), dict(action='push', cmd='git'),
                      dict(action='commit', paths=['a'], message='x\x00'), dict(action='pr', body=[], title='x')]:
            self.assertEqual(self.post('preview', dict(self.base, **extra))[0], 400)
        raw = json.dumps(self.base)[:-1] + ', "action":"push","action":"push"}'
        self.assertEqual(self.post('preview', {}, raw=raw.encode())[0], 400)
        self.boot('commit')
        self.assertEqual(self.post('preview', dict(self.base, action='push'))[0], 409)
        self.assertEqual(self.adapter.calls, 0)

    def test_binding_replay_and_privacy(self):
        ticket = self.preview()
        self.assertEqual(self.adapter.calls, 0)
        for changes in [dict(panel_id='a' * 32), dict(delivery_version='d' * 32), self.room('other')]:
            self.assertEqual(self.post('confirm', dict(ticket, **changes))[0], 409)
        self.assertEqual(self.post('confirm', dict(ticket, message='replaced'))[0], 400)
        self.assertEqual(self.adapter.calls, 0)
        code, result = self.post('confirm', ticket)
        self.assertEqual(code, 200)
        self.assertIn('2' * 40, result['message'])
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        self.assertEqual(self.adapter.calls, 1)
        self.assertEqual(set(self.service.view('ordinary')), {'repo', 'version'})
        self.assertFalse(self.actions.previews)
        self.boot()
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        self.assertEqual(self.post('inspect', self.base)[1]['last_result'], result['message'])
        self.assertTrue(self.post('reconcile', self.base)[1]['historical'])
        for private in ('private', ticket['preview_id'], str(self.root)):
            self.assertNotIn(private.encode(), self.actions.journal.path.read_bytes())

    def test_change_cancel_expiry_and_read_card_replacement(self):
        ticket = self.preview()
        self.assertEqual(self.post('cancel', ticket), (200, {'ok': True}))
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        ticket = self.preview()
        next(iter(self.actions.previews.values())).expires = 0
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        ticket = self.preview()
        self.assertTrue(self.actions.change_directory('ordinary', lambda: True))
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        self.assertEqual(self.post('confirm', self.preview(), directory=self.root.parent)[0], 409)
        ticket = self.preview()
        version = self.service.consume('ordinary', self.base['delivery_version'])
        self.service.release('ordinary', version)
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        self.assertEqual(self.adapter.calls, 0)

    def test_pr_inspection_and_url_constraints(self):
        self.adapter.existing = True
        data = dict(self.base, action='pr', title='PR', body='')
        code, result = self.post('preview', data)
        self.assertEqual(code, 200)
        self.assertNotIn('preview_id', result)
        self.assertEqual(result['existing_url'], self.adapter.url)
        self.adapter.url = 'https://github.com/other/project/pull/42'
        self.assertEqual(self.post('preview', data)[0], 409)
        self.assertEqual(self.adapter.calls, 0)

    def test_unknown_effect_survives_restart_until_positive_evidence(self):
        self.adapter.fail = True
        ticket = self.preview('pr')
        code, result = self.post('confirm', ticket)
        self.assertEqual(code, 409)
        self.assertTrue(result['pending'])
        self.assertNotIn('credential', repr(result))
        self.boot()
        pending = self.post('inspect', self.base)[1]['pending']
        self.assertIn('PR', pending)
        self.assertIn('feature/example', pending)
        self.assertIn('1' * 40, pending)
        self.assertTrue(self.post('preview', dict(self.base, action='push'))[1]['pending'])
        self.assertTrue(self.post('reconcile', self.base)[1]['pending'])
        self.target.account = 'another'
        self.boot()
        self.adapter.observed = True
        self.assertEqual(self.post('reconcile', self.base)[0], 409)
        self.target.account = 'owner'
        self.boot()
        code, result = self.post('reconcile', self.base)
        self.assertEqual(code, 200)
        self.assertEqual(result['url'], self.adapter.url)
        self.assertIn('#17', result['message'])
        self.assertEqual(result['status'], 'observed')
        self.assertIn('无法确认', result['message'])
        self.boot()
        self.assertEqual(self.post('inspect', self.base)[1]['last_status'], 'observed')
        self.assertEqual(self.post('reconcile', self.base)[1], dict(result, historical=True))
        self.assertNotIn('pending', self.post('inspect', self.base)[1])
        self.assertEqual(self.adapter.calls, 1)

    def test_create_ack_is_durable_and_cannot_be_replaced_by_another_pr(self):
        # Use the real remote planner, dispatcher, matcher, journal and HTTP layer.
        # Only the repository and the network boundary are synthetic here.
        git = Mock(target=self.target, settings={})
        git.head.return_value = ('feature/example', '1' * 40)
        self.enterContext(patch.object(remote, 'Git', return_value=git))
        self.enterContext(patch.object(remote, 'check_index'))
        self.enterContext(patch.object(remote.remote_history, 'review', return_value='summary'))
        state = dict(account_id=1, repo_id=2, visibility='private', can_push=True, old='1' * 40,
                     main='0' * 40, pr=None)
        pr = dict(number=17, draft=False, text_hash=remote.remote_auth.digest(['private title', 'private body']))
        other = dict(state, pr=dict(pr, number=18))
        get = self.enterContext(patch.object(remote, '_observe', side_effect=[
            state, state, other, other, dict(state, pr=pr)]))
        create = self.enterContext(patch.object(remote, '_request', return_value=pr))
        self.actions.backend = GitActions()
        code, pending = self.post('confirm', self.preview('pr'))
        self.assertEqual(code, 409)
        self.assertTrue(pending['pending'])
        self.boot()
        self.assertIn('PR #17', self.post('inspect', self.base)[1]['pending'])
        self.actions.backend = GitActions()
        self.assertTrue(self.post('reconcile', self.base)[1]['pending'])
        self.assertTrue(self.post('preview', dict(self.base, action='push'))[1]['pending'])
        code, result = self.post('reconcile', self.base)
        self.assertEqual(code, 200)
        self.assertEqual((result['status'], result['url']), ('verified', self.adapter.url))
        self.boot()
        history = self.post('inspect', self.base)[1]
        self.assertEqual((history['last_url'], history['last_status']), (self.adapter.url, 'verified'))
        self.assertEqual(self.post('reconcile', self.base)[1], dict(result, historical=True))
        self.assertEqual(get.call_count, 5)
        create.assert_called_once()
        self.assertNotIn(b'private title', self.actions.journal.path.read_bytes())

    def test_lost_push_ack_can_only_confirm_target_state(self):
        self.adapter.fail = True
        self.assertTrue(self.post('confirm', self.preview('push'))[1]['pending'])
        self.boot()
        self.adapter.observed = True
        record = self.post('reconcile', self.base)[1]
        self.assertEqual(record['status'], 'observed')
        self.assertNotIn('url', record)
        self.assertEqual(self.adapter.calls, 1)

    def test_legacy_receipts_have_no_implicit_success_or_url(self):
        journal = self.actions.journal
        with journal.acquire() as db, db:
            op = journal.start(db, 'pr', dict(branch='feature/example'))
            db.execute('UPDATE operations SET verified=1,result=? WHERE id=?', (self.adapter.url, op))
        history = self.post('inspect', self.base)[1]
        self.assertEqual(history['last_status'], 'legacy')
        self.assertNotIn('last_url', history)
        self.assertNotIn('url', self.post('reconcile', self.base)[1])

    def test_only_an_unambiguous_matching_denial_allows_a_new_preview(self):
        for action, denial in [('commit', 'local_denied'), ('pr', 'remote_denied'),
                               ('push', 'push_denied'), ('push', 'remote_denied')]:
            def deny(target, current, preview, started):
                started(dict(head='a' * 40))
                raise Unavailable(denial)

            self.adapter.execute = deny
            code, result = self.post('confirm', self.preview(action))
            self.assertEqual(code, 409)
            mismatch = action == 'push' and denial == 'remote_denied'
            self.assertEqual(result['pending'], mismatch)
            self.boot()
            if not mismatch:
                self.assertEqual(self.post('inspect', self.base)[1]['last_status'], 'denied')
                self.assertEqual(self.post('reconcile', self.base)[1]['status'], 'denied')
        self.assertTrue(self.post('inspect', self.base)[1]['pending'])

    def test_double_click_and_stop(self):
        entered, resume = threading.Event(), threading.Event()

        def wait(target, current, preview, started):
            started(dict(head='a' * 40))
            self.adapter.calls += 1
            entered.set()
            resume.wait(5)
            require(current(), 'expired')

        self.adapter.execute = wait
        ticket = self.preview('push')
        with ThreadPoolExecutor(max_workers=1) as pool:
            other = pool.submit(self.post, 'confirm', ticket)
            try:
                self.assertTrue(entered.wait(5))
                self.assertEqual(self.post('confirm', ticket)[0], 409)
                with self.assertRaises(Unavailable):
                    self.actions.change_directory('ordinary', lambda: True)
                self.assertTrue(self.post('cancel', ticket)[1]['stopping'])
            finally:
                resume.set()
            self.assertTrue(other.result()[1]['pending'])
        self.assertEqual(self.adapter.calls, 1)

    def test_stop_before_intent_or_storage_failure_has_no_effect(self):
        ticket = self.preview()
        with patch.object(self.actions.journal, 'start', side_effect=OSError('private credential')):
            self.assertEqual(self.post('confirm', ticket)[0], 503)
        ticket = self.preview()
        self.service.closed.set()
        self.assertEqual(self.post('confirm', ticket)[0], 409)
        self.assertEqual(self.adapter.calls, 0)

    def test_other_service_conflict_invalidates_preview(self):
        ticket = self.preview()
        old = self.actions
        self.boot()
        with old.journal.acquire():
            self.assertEqual(self.post('inspect', self.base)[0], 409)
        code, result = self.post('confirm', self.preview('push'))
        self.assertEqual(code, 200)
        self.assertIn('1' * 40, result['message'])
        with self.assertRaises(Unavailable):
            old.handle('confirm', ticket, lambda room: self.root)
        self.assertEqual(self.adapter.calls, 1)


class RegistrationTests(unittest.TestCase):
    def test_default_is_still_read_only_and_action_sets_are_explicit(self):
        import web_chat as web
        self.enterContext(patch.object(web.chat_runtime, 'pin_chat_cli'))
        self.enterContext(patch.object(web, 'serve'))
        self.enterContext(redirect_stdout(StringIO()))
        self.enterContext(redirect_stderr(StringIO()))
        start = self.enterContext(patch.object(web, 'startup_server'))
        for opts, expected in [((), []), (('--merge-check',), []), (('--delivery-actions',), ['commit', 'push', 'pr']),
                               (('--delivery-actions=branch,commit,push,pr',), ['branch', 'commit', 'push', 'pr']),
                               (('--delivery-actions=commit',), ['commit'])]:
            with patch('sys.argv', ['web_chat.py', *opts]), patch(
                    'workbench.delivery.reader.Registration.create', return_value=SimpleNamespace(repo='owner/repo')):
                web.main()
                self.assertEqual(start.call_args.kwargs['delivery_actions'], expected)
                self.assertEqual(start.call_args.kwargs['merge_check'], '--merge-check' in opts)
        with patch('sys.argv', ['web_chat.py', '--merge-check']), self.assertRaises(SystemExit):
            web.main()
        for choice in ['branch', 'branch,push', 'branch,commit,branch']:
            with patch('sys.argv', ['web_chat.py', '--delivery-actions=' + choice]), patch(
                    'workbench.delivery.reader.Registration.create', return_value=SimpleNamespace(repo='owner/repo')
                    ), self.assertRaises(SystemExit):
                web.main()
        for choice in ['commit', 'push,pr', 'merge', 'commit,commit', '']:
            with patch('sys.argv', ['web_chat.py', '--delivery-actions=' + choice]), self.assertRaises(SystemExit):
                web.main()
