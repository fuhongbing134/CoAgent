"""First-stage delivery contracts. No real GitHub, credentials, model, or user DB."""
from contextlib import closing
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import policy, reader
from workbench.delivery.reader import Reader, Registration, Unavailable
from workbench.delivery.service import DeliveryService, Grant
from workbench.execution.managed_process import ManagedProcess

HEAD = 'a' * 40
BASE = 'b' * 40
FAKE = 'PRIVATE-FIXTURE-DO-NOT-PUBLISH'
LOCAL = dict(head=HEAD, branch='feature/test', staged=1, unstaged=1, untracked=2, conflicts=0)


class ReaderTests(unittest.TestCase):
    def setUp(self):
        self.target = SimpleNamespace(repo='owner/example', account='owner', root='.', check=Mock())
        self.reader = Reader(self.target, lambda: True)
        self.reader._local = Mock(return_value=LOCAL)
        self.reader._origin = Mock()
        self.auth = dict(login='owner', state='success', source='keyring', refreshable=False)
        self.pr = dict(number=17, state='open', draft=False, head='feature/test', base='main',
                       head_id=7, base_id=7, sha=HEAD, base_sha=BASE, title=FAKE)
        self.run = dict(id=123, run_attempt=2, head_sha=HEAD, head_branch='feature/test', event='pull_request',
                        pull_requests=[dict(number=17, base=dict(sha=BASE), head=dict(sha=HEAD))])
        self.jobs = [dict(status='completed', conclusion='success', head_sha=HEAD)]
        self.reader._head = Mock(return_value=(LOCAL['branch'], HEAD))
        self.reader._run = Mock(side_effect=self.read)
        self.prs = [self.pr]

    def read(self, kind, args):
        if kind == 'auth':
            self.assertIn('--no-refresh', args)
            return json.dumps([self.auth])
        self.assertEqual(args[:5], ['api', '--hostname', 'github.com', '--method', 'GET'])
        endpoint = args[5]
        if endpoint == 'user':
            return '{"login":"owner"}'
        if endpoint == 'repos/owner/example':
            return '{"id":7,"full_name":"owner/example"}'
        if '/pulls?' in endpoint:
            self.assertIn('base=main&per_page=2&head=owner%3Afeature%2Ftest', endpoint)
            # The CLI receives the raw response. An unguarded [.[] | ...] turns {} into [].
            self.assertTrue(args[-1].startswith('if type == "array" then map('))
            self.assertTrue(args[-1].endswith('else false end'))
            return json.dumps(self.prs)
        if 'offline-ci.yml/runs' in endpoint:
            self.assertIn('head_sha=' + HEAD, endpoint)
            return json.dumps([self.run])
        self.assertIn('/runs/123/attempts/2/jobs', endpoint)
        return json.dumps(self.jobs)

    def test_only_matching_job_and_head(self):
        self.assertEqual(self.reader.snapshot()['ci'], 'success')
        for status in ('failure', 'skipped', 'cancelled'):
            self.jobs[0]['conclusion'] = status
            self.assertEqual(self.reader.snapshot()['ci'], status)
        self.jobs[0]['status'] = 'queued'
        self.assertEqual(self.reader.snapshot()['ci'], 'pending')
        self.jobs[0]['head_sha'] = BASE
        self.assertEqual(self.reader.snapshot()['ci'], 'unknown')
        self.run['pull_requests'][0]['number'] = 18
        self.assertEqual(self.reader.snapshot()['ci'], 'unknown')
        self.pr['sha'] = BASE
        self.assertFalse(self.reader.snapshot()['matches'])

    def test_ambiguous_checks_never_bypass_identity_recheck(self):
        self.jobs = []
        self.assertEqual(self.reader.snapshot()['error'], 'ci_unknown')
        with patch.object(self.reader, '_check_login', side_effect=[None, Unavailable('login')]):
            result = self.reader.snapshot()
            self.assertNotIn('pr', result)
            self.assertEqual(result['error'], 'login')
        self.reader._head.return_value = (LOCAL['branch'], BASE)
        self.assertEqual(self.reader.snapshot()['error'], 'changed')
        self.auth['state'] = 'timeout'
        self.assertEqual(self.reader.snapshot()['error'], 'timeout')

    def test_no_pr_only_on_success(self):
        self.prs = []
        self.assertEqual(self.reader.snapshot()['remote'], 'no_pr')
        for bad in (False, None, {}, [self.pr, self.pr], [dict(self.pr, head_id=55)], [dict(self.pr, base='release')]):
            self.prs = bad
            result = self.reader.snapshot()
            self.assertEqual((result['remote'], result['error']), ('unknown', 'pr_unknown'))

    def test_identity_and_network_failures_keep_local(self):
        for reason in ('network', 'timeout', 'login', 'access', 'gh_missing'):
            self.reader._run.side_effect = Unavailable(reason)
            result = self.reader.snapshot()
            self.assertEqual((result['local'], result['remote'], result['error']), (LOCAL, 'unknown', reason))

    def test_credential_source_and_no_renewal(self):
        for change in (dict(source='env'), dict(login='other'), dict(refreshable=True)):
            with patch.dict(self.auth, change):
                self.reader._run.reset_mock()
                self.assertEqual(self.reader.snapshot()['error'], 'login')
                self.reader._run.assert_called_once()
        self.reader._run.side_effect = [json.dumps([self.auth]), '{"login":"wrong"}']
        self.assertEqual(self.reader.snapshot()['error'], 'login')

    def test_changed_mapping_or_head(self):
        self.reader._origin.side_effect = Unavailable('origin')
        self.assertEqual(self.reader.snapshot()['error'], 'origin')
        self.reader._run.assert_not_called()
        self.reader._origin.side_effect = None
        self.reader._head.return_value = (LOCAL['branch'], BASE)
        self.assertEqual(self.reader.snapshot()['error'], 'changed')

    def test_git_identity_before_status_and_after_remote(self):
        self.target.root = 'repo'
        r = Reader(self.target, lambda: True)
        for index in range(3):
            paths = ['repo', 'repo/.git', 'repo/.git']
            paths[index] = 'other'
            r._git = Mock(side_effect=[b'', '\n'.join([*paths, HEAD]).encode()])
            self.assertEqual(r.snapshot(), dict(local=None, remote='unknown', error='root', repo_verified=False))
            self.assertEqual(r._git.call_count, 2)
        self.reader._head.side_effect = Unavailable('root')
        self.assertEqual(self.reader.snapshot(), dict(local=None, remote='unknown', error='root', repo_verified=False))

    @unittest.skipUnless(os.name == 'nt', 'requires Windows Git')
    def test_invalid_nested_metadata_never_reads_parent(self):
        import hashlib
        import zlib

        def repository(root, branch):
            # Synthetic loose objects only. No init, index, hooks, credentials, or real remotes.
            metadata = root / '.git'
            (metadata / 'refs/heads').mkdir(parents=True)
            (metadata / 'HEAD').write_text(f'ref: refs/heads/{branch}\n', encoding='ascii')
            (metadata / 'config').write_text('[remote "origin"]\nurl = fixture.invalid\n', encoding='ascii')

            def store(kind, data):
                raw = f'{kind} {len(data)}\0{data}'.encode('ascii')
                oid = hashlib.sha1(raw).hexdigest()
                path = metadata / 'objects' / oid[:2] / oid[2:]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(zlib.compress(raw))
                return oid

            tree = store('tree', '')
            head = store('commit', f'tree {tree}\n\n{branch}\n')
            (metadata / 'refs/heads' / branch).write_text(head + '\n', encoding='ascii')
            return head

        parent = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        child = parent / 'nested dir'
        repository(parent, 'private')
        (parent / FAKE).touch()
        (child / '.git').mkdir(parents=True)
        with self.assertRaisesRegex(Unavailable, 'root'):
            Registration.create(str(child), 'owner/example', 'owner')
        head = repository(child, 'feature')
        (child / 'sample').touch()
        target = Registration.create(str(child), 'owner/example', 'owner')
        r = Reader(target, lambda: True)
        r._remote = Mock(side_effect=AssertionError('remote should not run'))
        with patch.object(r, '_run', wraps=r._run) as run:
            result = r.snapshot()
            self.assertEqual(result['local'], dict(branch='feature', head=head, staged=0, unstaged=0,
                                                   conflicts=0, untracked=1))
            self.assertEqual(result['error'], 'origin')
            for call in run.call_args_list:
                self.assertIn('--git-dir=' + str(child / '.git'), call.args[1])
                self.assertIn('--work-tree=' + str(child), call.args[1])

        (child / '.git/HEAD').write_text('broken', encoding='ascii')
        self.assertEqual(r.snapshot(), dict(local=None, remote='unknown', error='git_failed', repo_verified=False))
        r._remote.assert_not_called()

    def test_all_reader_processes_receive_resume_guard(self):
        guard = Mock()
        r = Reader(self.target, lambda: True, resume_guard=guard)
        completed = SimpleNamespace(outcome='completed', returncode=0, exit_evidence='confirmed', stdout=b'')
        with patch.dict(os.environ, ProgramFiles='.', SYSTEMROOT='.'), patch.object(Path, 'is_file', return_value=True), \
                patch.object(ManagedProcess, 'run', return_value=completed) as run:
            for kind in ('git', 'github', 'auth'):
                r._run(kind, [])
                self.assertIs(run.call_args.kwargs['resume_guard'], guard)

    def test_counts_only_and_malformed(self):
        raw = b'MM name\0?? file\0UU conflict\0?? ' + FAKE.encode() + b'\0'
        self.assertEqual(reader._counts(raw), dict(staged=1, unstaged=1, conflicts=1, untracked=2))
        with self.assertRaises(Unavailable):
            reader._counts(raw[:-1])

    def test_origin_and_config_fail_closed(self):
        r = Reader(self.target, lambda: True)
        r._git = Mock(return_value=b'filter.lfs.clean\n')
        self.assertEqual(r.snapshot()['error'], 'config')
        for bad in ('https://github.com/owner/other', 'git@github.com:owner/example.git',
                    'https://github.com/owner/example.git\nsecond', 'https://user@github.com/owner/example'):
            r._git.return_value = bad.encode()
            with self.assertRaises(Unavailable):
                r._origin()

    def test_missing_executable_before_launch(self):
        with patch.dict(os.environ, ProgramFiles='.'), patch.object(Path, 'is_file', return_value=False):
            for kind, code in [('auth', 'gh_missing'), ('github', 'gh_missing'), ('git', 'git_missing')]:
                with self.assertRaisesRegex(Unavailable, code):
                    Reader(self.target, lambda: True)._run(kind, [])

    def test_no_credentials_in_child_environment(self):
        with patch.dict(os.environ, SYSTEMROOT='.', GH_TOKEN=FAKE, GITHUB_TOKEN=FAKE, GH_CONFIG_DIR=FAKE,
                        GIT_CONFIG_COUNT=FAKE, GIT_ASKPASS=FAKE, AGENT_BRIDGE_DB=FAKE, SSH_AUTH_SOCK=FAKE):
            for env in (policy.environment(), reader._environment(Path('git'))):
                self.assertNotIn(FAKE, str(env))

    def test_registration_disabled_or_exact(self):
        self.assertIsNone(Registration.create(None, None, None))
        for repo in ('bad', 'owner/../other', 'owner/project?other', 'org/repo --help', None):
            with self.assertRaises(Unavailable):
                Registration.create('.', repo, 'user')


class GrantTests(unittest.TestCase):
    def setUp(self):
        self.service = DeliveryService(Mock(), 'instance', (1, 2))
        self.old = self.service.view('room')['version']
        self.key = self.service.consume('room', self.old)
        self.grant = Grant(self.service, self.key, 'room', 1, 2)

    def test_no_competing_click_refresh_or_replay(self):
        for version in (self.old, self.key):
            with self.assertRaises(Unavailable):
                self.service.consume('room', version)
        self.service.publish('room', self.key, dict(remote='unknown'), 2)
        with self.assertRaises(Unavailable):
            self.service.refresh('room', self.key, '.')
        self.assertEqual(self.service.view('room')['message_id'], 2)
        self.grant.close()
        with self.assertRaises(Unavailable):
            self.service.consume('room', self.old)
        with patch.object(Reader, 'snapshot', return_value=dict(remote='no_pr')) as read:
            self.service.refresh('room', self.key, '.')
            read.assert_called_once()
        self.assertIsNone(self.service.view('room')['message_id'])
        self.assertFalse(self.service.current('room', self.key))

    def test_source_and_running_fence_matrix(self):
        token = SimpleNamespace(instance_id='instance')
        x = SimpleNamespace(token=token, agent_id='codex', planning_entry=False, parallel_launch_gate=None,
                            tracker=Mock(path=Path('fixture').absolute()), working_directory='.',
                            cancelled=threading.Event(), done=threading.Event(), released=False)
        active = dict(execution=x, agent_id='codex', message_id=2, conversation_id='room', delivery=self.grant)
        row = dict(agent_id='codex', conversation_id='room', state='running', source_kind='workbench',
                   source_call_id=None, source_job_id=None, source_message_id=2, cancel_requested=0)
        domain = dict(state='running')
        x.tracker._owned.return_value = row, domain
        g = self.grant
        g.token, g.execution, g.active_run = token, x, lambda mid: active
        db = Mock()
        db.execute.return_value.fetchall.return_value = [(1, 'user', 'codex', 'completed'), (2, 'codex', 'user', 'pending')]
        with patch('workbench.delivery.service.sqlite3.connect', return_value=db), patch(
                'workbench.delivery.service.database_identity', return_value=(1, 2)) as identity:
            self.assertTrue(g.valid())
            for table, changes in [
                (active, dict(agent_id='other', conversation_id='cross', message_id=3, collaboration=('job',),
                              cancel_requested=True, delivery=None, execution=None)),
                (row, dict(source_kind='collaboration', source_call_id='final', source_job_id='child',
                           source_message_id=42, state='quiescing', cancel_requested=1)),
                (domain, dict(state='reserved')),
                (vars(x), dict(token=object(), parallel_launch_gate=object(), released=True, planning_entry=True,
                               fresh_after_recovery=True)),
            ]:
                for key, bad in changes.items():
                    with self.subTest(key=key), patch.dict(table, {key: bad}):
                        self.assertFalse(g.valid())
            with patch.object(g, 'end', 0):
                self.assertFalse(g.valid())
            identity.return_value = (1, 3)
            self.assertFalse(g.valid())
            identity.return_value = (1, 2)
            x.cancelled.set()
            self.assertFalse(g.valid())

    def test_opaque_failure_does_not_emit_marker(self):
        with patch.object(Reader, '_local', side_effect=OSError(FAKE)):
            value = Reader(Mock(), lambda: True).snapshot()
        self.assertNotIn(FAKE, json.dumps(value))
        self.assertEqual(value['error'], 'unknown')

    def test_reject_other_paths(self):
        for options in (dict(final=True), dict(parallel=True), dict(effort='ultra')):
            with self.assertRaises(Unavailable):
                self.grant.bind(Mock(), Mock(), 'room', 1, 2, **dict(
                    dict(final=False, parallel=False, effort='default'), **options))

    def test_no_stale_or_foreign_peer(self):
        self.grant.thread_seen.set()
        with patch.object(Reader, 'snapshot') as read:
            for peer, valid in ((True, False), (False, True)):
                self.grant.valid = Mock(return_value=valid)
                with self.assertRaises(Unavailable):
                    self.grant.query(lambda: peer)
            read.assert_not_called()

    def test_one_consume_and_reduced_reply(self):
        self.grant.thread_seen.set()
        self.grant.valid = lambda: True
        snapshot = dict(local=dict(LOCAL, branch=FAKE), remote='open', ci='pending',
                        private_preview={'diff': FAKE}, account=FAKE)
        with patch.object(Reader, 'snapshot', return_value=snapshot) as read:
            reply = self.grant.query(lambda: True)
            self.assertNotIn(FAKE, str(reply))
            self.assertNotIn(HEAD, str(reply))
            self.assertEqual(set(reply), {'local', 'remote', 'ci', 'receipt'})
            self.assertEqual(reply['ci'], 'pending')
            with self.assertRaises(Unavailable):
                self.grant.query(lambda: True)
            read.assert_called_once()

    def test_late_stop_discards_result(self):
        self.grant.thread_seen.set()
        self.grant.valid = Mock(side_effect=[True, False])
        with patch.object(Reader, 'snapshot', return_value=dict(local=LOCAL)):
            with self.assertRaises(Unavailable):
                self.grant.query(lambda: True)
        self.assertIsNone(self.grant.receipt)
        self.assertNotIn('snapshot', self.service.view('room'))

    def test_bad_thread_disables_grant(self):
        self.grant.execution = SimpleNamespace(selected_session_id='expected')
        self.grant.observe('stdout', b'{"type":"thread.started",')
        self.grant.observe('stdout', b'"thread_id":"other"}\n')
        self.assertTrue(self.grant.closed.is_set())
        self.assertFalse(self.grant.thread_seen.is_set())

    def test_only_paired_empty_call_and_turn_accepted(self):
        item = dict(type='mcp_tool_call', id='t', server=policy.SERVER, tool=policy.TOOL, arguments={})
        def events():
            return '\n'.join(json.dumps(e) for e in [
                dict(type='item.started', item=item),
                dict(type='item.completed', item=dict(item, status='completed', result={'receipt': 'this-turn'})),
                dict(type='turn.completed')])
        self.assertTrue(policy.verified(events(), 'this-turn'))
        self.assertFalse(policy.verified(events(), 'previous'))
        self.assertFalse(policy.verified(events() + '\n' + events(), 'this-turn'))
        for bad in (dict(arguments={'repo': FAKE}), dict(tool='write'), dict(server='agent_bridge')):
            with patch.dict(item, bad):
                self.assertFalse(policy.verified(events(), 'this-turn'))

    @unittest.skipUnless(os.name == 'nt', 'requires Windows')
    def test_tool_rejects_extra_fields_before_access(self):
        import asyncio
        from workbench.delivery import stdio_tool
        with patch.object(stdio_tool, 'read_once') as read:
            with self.assertRaises(ValueError):
                asyncio.run(stdio_tool.mcp.call_tool(policy.TOOL, {'cmd': 'git'}))
            read.assert_not_called()


class DeliveryHTTPTests(unittest.TestCase):
    def setUp(self):
        import web_chat as web
        self.web = web
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, AGENT_MODEL_SETTINGS_DIR=str(self.root),
                                    AGENT_R6_READONLY_PARALLEL='0', AGENT_TEXT_CHAT='0',
                                    AGENT_R3_SAFE_RETRY='0', AGENT_EXECUTION_RECOVERY='0'))
        self.enterContext(patch.multiple(web, DB_PATH=self.root / 'empty.db', PROJECT_DIR=self.root,
                                        COLLAB_SERVICE=None, DOCS_SERVICE=None, SERVICE_INSTANCE_ID=None,
                                        SERVICE_DATABASE_IDENTITY=None))
        self.enterContext(patch.object(web.ChatHandler, 'log_message', lambda *_: None))
        self.enterContext(patch.object(web.ChatHandler, 'resolve_codex_command', staticmethod(lambda: sys.executable)))
        self.started = threading.Event()
        self.hold = threading.Event()
        self.grants = []

        def capture(agent, room, prompt, mid, user):
            self.grants.append(web.active_run(mid).get('delivery'))
            self.started.set()
            self.hold.wait(5)
            web.unregister_active_run(mid)

        self.enterContext(patch.object(web.ChatHandler, 'run_agent_task', staticmethod(capture)))
        self.server = self.enterContext(web.startup_server(0, delivery=SimpleNamespace(
            repo='owner/example', check=Mock()), docs_enabled=False))
        loop = threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True)
        loop.start()
        self.addCleanup(loop.join, 5)
        self.addCleanup(self.server.shutdown)
        self.addCleanup(self.hold.set)
        self.headers = {'Content-Type': 'application/json', 'X-Capability-Token': web.CAPABILITY_TOKEN,
                        'Origin': 'http://127.0.0.1:' + str(self.server.server_port)}
        self.payload = dict(conversation_id='default', recipients=['codex'], content='status',
                            delivery_version=self.call(200)['delivery']['version'])

    def call(self, status, payload=None, path='/api/messages', **headers):
        with closing(HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)) as con:
            con.request('POST' if payload is not None else 'GET', path,
                        json.dumps(payload) if payload is not None else None, {**self.headers, **headers})
            r = con.getresponse()
            value = json.loads(r.read())
            self.assertEqual(r.status, status, value)
            return value

    def test_origin_token_and_target(self):
        self.assertNotIn('delivery', self.call(200, **{'X-Capability-Token': 'invalid'}))
        self.call(403, self.payload, Origin='http://other.invalid')
        self.call(403, self.payload, **{'X-Capability-Token': 'invalid'})
        self.call(403, dict(self.payload, command='git'))
        self.call(400, dict(self.payload, conversation_id='api:' + 'a' * 32))
        self.call(409, dict(self.payload, delivery_version='old'))
        for bad in ('@Codex test', '@all test', '@所有 test'):
            self.call(400, dict(self.payload, content=bad))
        self.call(400, dict(self.payload, recipients=['codex', 'deepseek-harness']))
        self.assertEqual(self.grants, [])

    def test_grant_bound_before_dispatch_and_competing_tab(self):
        data = self.call(202, self.payload)
        self.assertTrue(self.started.wait(3))
        grant, = self.grants
        self.assertEqual((grant.mid, grant.user_id), (data['assistant_message_ids']['codex'], data['user_message_id']))
        self.call(409, dict(self.payload, delivery_version=grant.version))
        self.assertTrue(self.server.delivery.current('default', grant.version))

    def test_ordinary_text_has_no_grant(self):
        del self.payload['delivery_version']
        self.call(202, self.payload)
        self.assertTrue(self.started.wait(3))
        self.assertEqual(self.grants, [None])

    def test_not_registered(self):
        self.server.delivery = None
        self.assertNotIn('delivery', self.call(200))
        self.call(403, self.payload)
        self.assertEqual(self.grants, [])

    def test_refuse_recovery_before_message_creation(self):
        with closing(self.web.connect_workbench()) as db, db:
            db.execute("INSERT OR REPLACE INTO execution_domains(agent_id,conversation_id,state,fresh_required) "
                       "VALUES ('codex','default','idle',1)")
        self.call(409, self.payload)
        self.assertFalse(self.call(200)['messages'])
        self.assertEqual(self.grants, [])
