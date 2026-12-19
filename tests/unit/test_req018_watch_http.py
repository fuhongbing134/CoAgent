"""Drive the local B1 HTTP boundary in memory. No socket, Git, model or database."""
from http.client import HTTPMessage
from io import BytesIO
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery.actions import Actions
from workbench.delivery.reader import Unavailable
from workbench.delivery.service import DeliveryService
from workbench.delivery.watch import Task, Watch
from workbench.web import delivery_http, routes


BASE = dict(conversation_id='ordinary', delivery_version='a' * 32, panel_id='b' * 32)
START = dict(plan_id='c' * 32, paths=['workbench/one.py'], reviewer='human', writeback=False)
TASK = dict(task_id='d' * 32, revision=3)
COMMANDS = {'watch-status': {}, 'watch-plan': {'number': 24}, 'watch-pin': {'number': 24},
            'watch-start': START, 'watch-stop': TASK, 'watch-apply': TASK,
            'watch-approve': TASK, 'watch-reject': TASK, 'watch-result': TASK}


class WatchHttpTests(unittest.TestCase):
    def setUp(self):
        self.dispatch = Mock(return_value={'message': '仅本机可见'})
        self.actions = SimpleNamespace(allowed=('commit', 'push'), merge_check=True,
                                       watch=object(), handle=self.dispatch)
        self.resolve = Mock()

    def handler(self):
        request = routes.ChatHandler.__new__(routes.ChatHandler)
        request.server = SimpleNamespace(delivery_actions=self.actions, server_port=8765)
        request.client_address = ('127.0.0.1', 1234)
        request.CAPABILITY_TOKEN = 'fixture'
        request.resolve_working_directory = self.resolve
        request.send_json = Mock()
        request.headers = HTTPMessage()
        request.headers['Host'] = '127.0.0.1:8765'
        return request

    def post(self, command, fields, *, headers=None, raw=None):
        request = self.handler()
        request.path = delivery_http.PREFIX + command
        body = raw if raw is not None else json.dumps({**BASE, **fields}).encode()
        request.rfile = BytesIO(body)
        defaults = {'Origin': 'http://127.0.0.1:8765', 'Content-Length': str(len(body)),
                    'Content-Type': 'application/json', 'X-Capability-Token': 'fixture'}
        for name, value in {**defaults, **(headers or {})}.items():
            request.headers[name] = value
        request.do_POST()
        request.send_json.assert_called_once()
        return request.send_json.call_args.args

    def test_chat_poll_advertises_only_the_flag_never_task_details(self):
        for enabled in (True, False):
            self.actions.watch = SimpleNamespace(diff='private') if enabled else None
            request = self.handler()
            request.headers['X-Capability-Token'] = 'fixture'
            request.server.delivery = SimpleNamespace(view=lambda room: {'repo': 'owner/example'})
            request.MAX_MESSAGES = 50
            request.fetch_messages = lambda room, limit: []
            request.path = '/api/messages'
            request.do_GET()
            card = dict(repo='owner/example', actions=True, allowed_actions=self.actions.allowed, merge_check=True)
            if enabled:
                card['b1'] = True
            request.send_json.assert_called_once_with(200, dict(conversation_id='default', messages=[], delivery=card))
        self.dispatch.assert_not_called()

    def test_real_control_binds_decision_to_the_visible_revision_and_consumes_the_notice_once(self):
        service = DeliveryService(SimpleNamespace(check=Mock()), 'fixture', (1, 2))
        service.cards['ordinary'] = dict(version=BASE['delivery_version'])
        with patch('workbench.delivery.actions.Journal'):
            self.actions = Actions(service, allowed=('commit', 'push'), merge_check=True)
        self.actions.watch = Watch(self.actions, agent=Mock())
        task = self.actions.watch.task = Task(
            room='ordinary', version=BASE['delivery_version'], pin={'number': 24}, paths=('workbench/a.py',),
            review_files=('workbench/a.py',), reviewer='human', writeback=False, snapshot=None, lease=None,
            id=TASK['task_id'], revision=TASK['revision'], phase='review', diff='+ example', notice=True)
        status, record = self.post('watch-status', {})
        self.assertEqual(status, 200)
        self.assertTrue(record['notice'])
        self.assertEqual(record['diff'], task.diff)
        self.assertFalse(self.post('watch-status', {'panel_id': 'e' * 32})[1]['notice'])
        self.assertEqual(self.post('watch-apply', TASK)[0], 409)
        self.assertEqual(self.post('watch-approve', dict(TASK, revision=2))[0], 409)
        self.assertFalse(task.wake.is_set())
        self.assertEqual(self.post('watch-approve', TASK)[0], 200)
        self.assertTrue(task.wake.is_set())
        self.assertEqual(self.post('watch-approve', TASK)[0], 409)
        self.assertEqual(self.post('watch-stop', TASK)[0], 200)
        self.assertTrue(task.stop.is_set())

    def test_shared_path_validation_keeps_the_manual_preview_contract(self):
        fields = dict(action='commit', message='本地预览', paths=['one.py'])
        self.assertEqual(self.post('preview', fields), (200, self.dispatch.return_value))
        self.dispatch.assert_called_once_with('preview', {**BASE, **fields}, self.resolve)
        for paths in ([], ['one.py', 'one.py'], [None]):
            self.assertEqual(self.post('preview', dict(fields, paths=paths))[0], 400)
        self.assertEqual(self.dispatch.call_count, 1)

    def test_original_capabilities_do_not_enable_b1_or_any_automatic_publication(self):
        for name in ('watch-commit', 'watch-push', 'watch-publish', 'watch-merge', 'watch-start?mode=auto'):
            self.assertEqual(self.post(name, START)[0], 404)
        del self.actions.watch
        for command, fields in COMMANDS.items():
            self.assertEqual(self.post(command, fields)[0], 404)
        self.actions.watch = None
        self.assertEqual(self.post('watch-status', {})[0], 404)
        self.dispatch.assert_not_called()

    def test_only_exact_commands_and_user_choices_are_forwarded(self):
        for command, fields in [*COMMANDS.items(), ('watch-start', dict(START, reviewer='grok', writeback=True))]:
            with self.subTest(command=command, fields=fields):
                self.assertEqual(self.post(command, fields), (200, self.dispatch.return_value))
                self.dispatch.assert_called_once_with(command, {**BASE, **fields}, self.resolve)
                self.dispatch.reset_mock()
                for name in fields:
                    incomplete = {k: v for k, v in fields.items() if k != name}
                    self.assertEqual(self.post(command, incomplete)[0], 400)
                for extra in ('publish', 'url', 'diff', 'preview_id', 'auto_merge'):
                    self.assertEqual(self.post(command, {**fields, extra: 'untrusted'})[0], 400)
                self.dispatch.assert_not_called()

    def test_untrusted_numbers_revisions_and_permission_types_never_reach_the_host(self):
        for value in (True, False, -1, 2**53, 2.0, '24', None, {}):
            self.assertEqual(self.post('watch-plan', {'number': value})[0], 400)
            self.assertEqual(self.post('watch-approve', dict(TASK, revision=value))[0], 400)
        self.assertEqual(self.post('watch-pin', {'number': 0})[0], 400)
        for bad in ('', 'A' * 32, '1' * 31, '1' * 33, None):
            self.assertEqual(self.post('watch-start', dict(START, plan_id=bad))[0], 400)
            self.assertEqual(self.post('watch-apply', dict(TASK, task_id=bad))[0], 400)
        for field, invalid in {
            'paths': [[], 'one.py', ['a', 'a'], [''], ['\0'], [5], ['a' * 1025], list(map(str, range(101)))],
            'reviewer': ['codex', 'self', '', True, ['grok']],
            'writeback': ['true', 1, None, {}],
        }.items():
            for value in invalid:
                with self.subTest(field=field, value=value):
                    self.assertEqual(self.post('watch-start', {**START, field: value})[0], 400)
        self.dispatch.assert_not_called()

    def test_only_the_local_shared_panel_may_start_or_read(self):
        for command in ('watch-start', 'watch-status'):
            fields = COMMANDS[command]
            for headers in ({'Origin': 'null'}, {'X-Capability-Token': 'wrong'}, {'Sec-Fetch-Site': 'cross-site'}):
                self.assertEqual(self.post(command, fields, headers=headers)[0], 403)
            for room in ('docs:private', 'api:' + '0' * 32):
                self.assertEqual(self.post(command, dict(fields, conversation_id=room))[0], 403)
        duplicate = json.dumps({**BASE, **START})[:-1] + ', "writeback":true}'
        self.assertEqual(self.post('watch-start', {}, raw=duplicate.encode())[0], 400)
        self.dispatch.assert_not_called()

    def test_safe_messages_for_stale_blocked_unknown_and_limited_reads(self):
        for code, expected in [('watch_changed', '已变化'), ('watch_blocked', '不允许'),
                               ('watch_unknown', '勿重复'), ('rate_limit', '限额')]:
            self.dispatch.side_effect = Unavailable(code)
            status, response = self.post('watch-result', TASK)
            self.assertEqual(status, 409)
            self.assertIn(expected, response['error'])
        self.dispatch.side_effect = RuntimeError('private details')
        status, response = self.post('watch-apply', TASK)
        self.assertEqual(status, 503)
        self.assertNotIn('private details', str(response))
