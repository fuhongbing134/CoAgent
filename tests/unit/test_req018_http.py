"""Exercise real HTTP, real Git and a disposable working tree with no network remote."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.delivery.actions import Actions
from workbench.delivery.reader import Registration, _environment
from workbench.delivery.service import DeliveryService
from workbench.web import delivery_http, routes


GIT = Path(os.environ.get('ProgramFiles', '')) / 'Git/cmd/git.exe'


@unittest.skipUnless(os.name == 'nt' and GIT.is_file(), 'Requires installed Git for Windows')
class DeliveryHttpTest(unittest.TestCase):
    def test_real_commit_with_no_chat_or_gh(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(base)))
        repo = base / 'working tree'
        repo.mkdir()

        def git(*args):
            return subprocess.run([GIT, *args], cwd=repo, env=_environment(GIT), capture_output=True,
                                  check=True, timeout=10).stdout

        git('init', '-b', 'feature/panel')
        git('config', 'user.name', 'Fixture')
        git('config', 'user.email', 'fixture@example.org')
        git('remote', 'add', 'origin', 'https://github.com/fixture/offline.git')
        (repo / 'one.txt').write_bytes(b'before\n')
        git('add', 'one.txt')
        git('commit', '-m', 'base')
        (repo / 'one.txt').write_bytes(b'after\n')
        (repo / 'two.txt').write_bytes(b'not selected\n')
        target = Registration.create(str(repo), 'fixture/offline', 'fixture')

        class Handler(routes.ChatHandler):
            CAPABILITY_TOKEN = 'fixture'
            MAX_MESSAGES = 100
            resolve_working_directory = staticmethod(lambda room: repo)
            fetch_messages = staticmethod(lambda room, limit: [])

            def log_message(self, *args):
                pass

        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), Handler))
        server.delivery = DeliveryService(target, 'fixture', (1, 2))
        server.delivery_actions = Actions(server.delivery, allowed=('commit',), directory=base / 'journal')
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        self.addCleanup(worker.join, 5)
        self.addCleanup(server.shutdown)

        def request(path, data=None, *, status=200):
            conn = HTTPConnection(*server.server_address, timeout=60)
            try:
                headers = {'X-Capability-Token': 'fixture', 'Origin': f'http://127.0.0.1:{server.server_port}',
                           'Content-Type': 'application/json'}
                if data is None:
                    conn.request('GET', path, headers=headers)
                else:
                    conn.request('POST', delivery_http.PREFIX + path, json.dumps(data).encode(), headers=headers)
                response = conn.getresponse()
                raw = response.read()
                self.assertEqual(response.status, status, raw[:240])
                self.assertEqual(response.getheader('Cache-Control'), 'no-store')
                if path in ('/', '/?panel=1', '/;panel'):
                    self.assertEqual(response.getheader('X-Frame-Options'), 'DENY')
                    self.assertIn("frame-ancestors 'none'", response.getheader('Content-Security-Policy'))
                    self.assertIn(b'delivery-confirm', raw)
                else:
                    return json.loads(raw)
            finally:
                conn.close()

        for path in ('/', '/?panel=1', '/;panel'):
            request(path)
        card = request('/api/messages')['delivery']
        self.assertEqual(card['allowed_actions'], ['commit'])
        base_fields = dict(panel_id='d' * 32, conversation_id='default', delivery_version=card['version'])
        state = request('inspect', base_fields)
        self.assertEqual({f['path'] for f in state['files']}, {'one.txt', 'two.txt'})
        preview = request('preview', dict(base_fields, action='commit', paths=['one.txt'], message='本地提交'))
        self.assertIn('+after', preview['summary'])
        self.assertNotIn('not selected', preview['summary'])
        self.assertEqual(git('rev-parse', 'HEAD').decode().strip(), state['head'])
        ticket = dict(base_fields, preview_id=preview['preview_id'])
        result = request('confirm', ticket)
        self.assertIn(git('rev-parse', 'HEAD').decode().strip(), result['message'])
        request('confirm', ticket, status=409)
        self.assertEqual(git('rev-list', '--count', 'HEAD').strip(), b'2')
        self.assertEqual(git('show', 'HEAD:one.txt'), b'after\n')
        self.assertEqual(git('status', '--porcelain'), b'?? two.txt\n')
        self.assertEqual(request('inspect', base_fields)['last_result'], result['message'])
        self.assertEqual(request('/api/messages')['delivery'], card)

        # Staged work stays private. The already committed history can be reviewed independently.
        git('add', 'two.txt')
        server.delivery_actions = Actions(server.delivery, allowed=('commit', 'push', 'pr'), directory=base / 'journal')
        state = request('inspect', base_fields)
        self.assertEqual(state['files'], [])
        self.assertIn('暂存', state['blocked'])
        self.assertEqual(state['last_status'], 'verified')
        request('preview', dict(base_fields, action='commit', paths=['two.txt'], message='blocked'), status=409)
        main = git('rev-parse', 'HEAD~1').decode().strip()
        observed = dict(account_id=1, repo_id=2, visibility='private', can_push=True, old=main, main=main, pr=None)
        with patch('workbench.delivery.remote._observe', return_value=observed):
            summary = request('preview', dict(base_fields, action='push'))['summary']
            self.assertIn(state['head'], summary)
            self.assertNotIn('two.txt', summary)
            observed['old'] = state['head']
            pr = request('preview', dict(base_fields, action='pr', title='Fixture PR', body=''))
            self.assertNotIn('two.txt', pr['summary'])
        self.assertEqual(git('status', '--porcelain'), b'A  two.txt\n')
