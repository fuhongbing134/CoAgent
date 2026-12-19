"""Offline only. Git reads synthetic loose objects. All writes and credentials are fakes."""
import hashlib
import io
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zlib

from workbench.delivery import remote, remote_auth as auth, remote_history as history
from workbench.delivery.local_guard import Git
from workbench.delivery.reader import Registration, Unavailable

ACCOUNT, REPO, BRANCH = 'alice', 'owner/example', 'feature/item'
HEAD, OLD, MAIN = 'a' * 40, 'b' * 40, 'c' * 40
TITLE, BODY = 'Review $(echo title)', 'Local only\n**content** @x --delete'
TOKEN = 'ghp_' + 'X' * 36
PR = dict(number=17, draft=False, text_hash=auth.digest([TITLE, BODY]))
STATE = dict(account_id=3, repo_id=9, can_push=True, visibility='private', main=MAIN, old=OLD, pr=None)
URL = 'https://github.com/owner/example/pull/17'


class RemoteTests(unittest.TestCase):
    def setUp(self):
        self.current = Mock(return_value=True)
        self.target = SimpleNamespace(account=ACCOUNT, repo=REPO)
        self.git = self.enterContext(patch.object(remote, 'Git')).return_value
        self.git.target = self.target
        self.git.current = self.current
        self.git.head.return_value = (BRANCH, HEAD)
        self.git.deadline = float('inf')
        self.review = history.review
        self.history = self.enterContext(patch.object(history, 'review', return_value='complete diff'))
        self.index = self.enterContext(patch.object(remote, 'check_index'))
        self.login = self.enterContext(patch.object(remote.Reader, '_check_login'))
        self.enterContext(patch.object(Path, 'is_file', return_value=True))
        self.enterContext(patch.dict(os.environ, ProgramFiles='Program Files', SYSTEMROOT='Windows',
                                    GH_TOKEN=TOKEN, GIT_TRACE=TOKEN, HTTP_PROXY=TOKEN))
        self.state = dict(STATE)
        self.calls, self.writes = [], []
        self.git.meta = Path('fixture/.git')
        self.git._invoke.side_effect = self.push
        self.enterContext(patch.object(remote.ManagedProcess, 'run', self.child))
        self.saved = Mock()
        self.started = Mock(return_value=self.saved)

    def child(self, command, **kw):
        self.calls.append((command, kw))
        self.assertNotIn(TOKEN, str((command, kw['env'])))
        self.assertNotIn(BODY, str(command))
        self.assertEqual(command[1:4], ['-I', '-S', '-B'])
        self.assertEqual(command[6:9], [ACCOUNT, REPO, BRANCH])
        if command[-1] == 'observe':
            self.assertEqual(kw['input'], b'')
            if self.writes == ['pr']:
                self.saved.assert_called_once_with(PR['number'])
            output = self.state
        else:
            self.assertEqual(command[-1], 'pr')
            self.assertEqual(command[-2], auth.digest(self.state))
            self.assertEqual(json.loads(kw['input']), [TITLE, BODY])
            self.assertEqual(self.started.call_count, 1)
            self.writes.append('pr')
            self.state['pr'] = output = dict(PR)
        return SimpleNamespace(returncode=0, exit_evidence='confirmed', outcome='completed',
                               stdout=json.dumps(output).encode())

    def push(self, args, meta, **kw):
        self.assertEqual(self.started.call_count, 1)
        self.assertNotEqual(meta, self.git.meta)
        self.assertIn('--git-dir=' + str(meta), args)
        self.assertEqual((meta / 'HEAD').read_bytes(), (HEAD + '\n').encode())
        self.assertEqual((meta / 'objects/info/alternates').read_bytes(), b'fixture/.git/objects\n')
        self.assertNotIn(TOKEN, str((args, kw)))
        self.assertIn('http.followRedirects=false', args)
        self.assertIn('credential.useHttpPath=true', args)
        self.assertIn('credential.helper=', args)
        self.assertIn('push.followTags=false', args)
        self.assertEqual(kw['env']['HOME'], kw['env']['USERPROFILE'])
        helper, = [item for item in args if item.startswith('credential.helper=!')]
        self.assertIn(auth.digest(self.state), helper)
        self.assertIn('-I -S -B', helper)
        self.assertIn('remote_auth.py', helper)
        ref = 'refs/heads/' + BRANCH
        old = self.state['old']
        self.assertEqual(args[args.index('push'):], [
            'push', '--porcelain', '--no-recurse-submodules', '--force-with-lease=' + ref + ':' + (old or ''),
            'https://github.com/' + REPO + '.git', HEAD + '^{commit}:' + ref])
        self.writes.append('push')
        self.state['old'] = HEAD
        return ((' ' if old else '*') + '\t' + HEAD + '^{commit}:' + ref + '\tupdated\n').encode()

    def preview(self, action='push', title=TITLE, body=BODY):
        return json.loads(json.dumps(remote.preview_remote(self.target, self.current, action, title, body)))

    def execute(self, plan):
        return remote.execute_remote(self.target, self.current, plan, self.started)

    def test_push_to_only_existing_branch_includes_affected_pr_and_exact_old(self):
        self.state['pr'] = PR
        plan = self.preview()
        self.history.assert_called_once_with(self.git, HEAD, OLD, MAIN)
        for item in (URL, HEAD, OLD, MAIN, REPO, ACCOUNT, '私有', 'complete diff', 'refs/heads/' + BRANCH):
            self.assertIn(item, plan['summary'])
        self.assertNotIn('existing_url', plan)
        self.assertNotIn(BODY, str(plan))
        self.assertEqual(self.writes, [])
        self.assertEqual(self.execute(plan), dict(branch=BRANCH, head=HEAD))
        with self.assertRaisesRegex(Unavailable, 'up_to_date'):
            self.preview()
        self.assertEqual(self.writes, ['push'])

    def test_new_branch_requires_absence_and_uses_main(self):
        self.state['old'] = None
        plan = self.preview()
        self.history.assert_called_once_with(self.git, HEAD, None, MAIN)
        self.assertIn('不存在', plan['summary'])
        self.execute(plan)
        self.assertEqual(self.writes, ['push'])

    def test_pr_no_push_body_only_on_stdin_existing_is_view_only(self):
        self.state['old'] = HEAD
        plan = self.preview('pr')
        self.assertIn(BODY, plan['summary'])
        self.history.assert_called_once_with(self.git, HEAD, None, MAIN)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.execute(plan), dict(branch=BRANCH, head=HEAD, url=URL))
        evidence, = self.started.call_args.args
        self.assertLess(len(json.dumps(evidence)), 4096)
        for text in (TITLE, BODY, TOKEN, 'complete diff'):
            self.assertNotIn(text, str(evidence))
        existing = self.preview('pr', title='new title')
        self.assertEqual(existing['existing_url'], URL)
        with self.assertRaisesRegex(Unavailable, 'pr_exists'):
            self.execute(existing)
        self.assertEqual(self.writes, ['pr'])
        self.git._invoke.assert_not_called()

    def test_drift_and_unavailable_transport_do_not_consume_write(self):
        plan = self.preview()
        for patch_state in (dict(old=MAIN), dict(repo_id=10), dict(account_id=11),
                            dict(visibility='public'), dict(main=OLD), dict(pr=PR), dict(can_push=False)):
            with self.subTest(change=patch_state), patch.dict(self.state, patch_state):
                with self.assertRaises(Unavailable):
                    self.execute(plan)
        self.login.side_effect = Unavailable('login')
        with self.assertRaisesRegex(Unavailable, 'login'):
            self.execute(plan)
        self.login.side_effect = None
        self.git.head.return_value = ('main', HEAD)
        with self.assertRaisesRegex(Unavailable, 'branch'):
            self.execute(plan)
        self.started.assert_not_called()
        self.assertEqual(self.writes, [])

    def test_pr_must_be_same_sha_valid_text_and_absent_before_dispatch(self):
        with self.assertRaisesRegex(Unavailable, 'remote_branch'):
            self.preview('pr')
        self.state['old'] = HEAD
        for title, body in (('a\nb', BODY), ('x' * 181, ''), ('', ''), (TITLE, 'x' * 8001),
                            (TITLE, TOKEN), (TOKEN, BODY)):
            with self.assertRaises(Unavailable):
                self.preview('pr', title, body)
        plan = self.preview('pr')
        self.state['pr'] = PR
        with self.assertRaises(Unavailable):
            self.execute(plan)
        self.started.assert_not_called()
        self.assertEqual(self.writes, [])

    def test_registration_must_succeed_before_any_dispatch(self):
        self.started.side_effect = Unavailable('storage')
        with self.assertRaisesRegex(Unavailable, 'storage'):
            self.execute(self.preview())
        self.assertEqual(self.writes, [])
        self.started.assert_called_once()

    def test_direct_remote_calls_check_index_before_network_and_dispatch_except_recovery(self):
        for action, old in (('pr', HEAD), ('push', OLD)):
            self.state['old'] = old
            self.index.side_effect = Unavailable('staged')
            before = len(self.calls)
            with self.assertRaisesRegex(Unavailable, 'staged'):
                self.preview(action)
            self.assertEqual(len(self.calls), before)
            self.index.side_effect = None
            plan = self.preview(action)
            self.index.side_effect = [None, Unavailable('in_progress')]
            with self.assertRaisesRegex(Unavailable, 'in_progress'):
                self.execute(plan)
        self.started.assert_not_called()
        self.state['old'] = HEAD
        self.index.side_effect = Unavailable('staged')
        evidence = remote._evidence(plan)
        self.assertEqual(remote.reconcile_remote(self.target, self.current, 'push', evidence)['head'], HEAD)

    def test_preparation_failure_after_registration_does_not_send(self):
        with patch.object(remote, '_transport', side_effect=OSError()):
            with self.assertRaisesRegex(Unavailable, 'push_denied'):
                self.execute(self.preview())
        self.state['old'] = HEAD
        self.started.reset_mock()
        self.started.return_value = None
        with self.assertRaisesRegex(Unavailable, 'remote_denied'):
            self.execute(self.preview('pr'))
        self.assertFalse(self.writes)

    def test_push_requires_confirmed_early_stop_or_exact_single_ref_refusal(self):
        url = 'https://github.com/' + REPO + '.git'
        spec = HEAD + '^{commit}:refs/heads/' + BRANCH
        row = f'!\t{spec}\t[rejected] (stale info)'
        raw = f'To {url}\n{row}\nDone\n'.encode()
        git = Git.__new__(Git)
        git.target, git.meta = self.target, self.git.meta
        git.exe, git.env, git.deadline = Path('git.exe'), {}, float('inf')
        git.check, git.current = Mock(), self.current
        result = dict(exit_evidence='confirmed', outcome='failed', returncode=1, error_type=None, stdout=raw)
        for change, code in (({}, 'push_denied'),
                             (dict(exit_evidence='not_started', stdout=b''), 'push_denied'),
                             (dict(stdout=raw.replace(b'[rejected] (stale info)',
                                                      b'[remote rejected] (protected branch hook declined)')), 'push_denied'),
                             (dict(exit_evidence='unknown'), 'exit_unknown'),
                             (dict(outcome='timeout'), 'timeout'),
                             (dict(error_type='OutputLimitExceeded'), 'too_large'),
                             (dict(stdout=raw.replace(b'stale info', b'unknown')), 'git_failed'),
                             (dict(stdout=raw.replace(b'[rejected]', b'[remote failure]')), 'git_failed'),
                             (dict(stdout=raw.replace(BRANCH.encode(), b'main')), 'git_failed'),
                             (dict(stdout=raw.replace(HEAD.encode(), OLD.encode())), 'git_failed'),
                             (dict(stdout=raw + raw), 'git_failed')):
            with self.subTest(change=change), patch.object(remote.ManagedProcess, 'run',
                    return_value=SimpleNamespace(**{**result, **change})):
                with self.assertRaisesRegex(Unavailable, code):
                    remote._push(git, BRANCH, HEAD, self.state)

    def test_abort_before_dispatch_for_sensitive_branch_overflow_or_partial_history(self):
        for branch in ('MAIN', 'dev/../main', 'dev/' + TOKEN, 'dev/.git', 'dev/+test', 'dev:test'):
            self.git.head.return_value = (branch, HEAD)
            with self.assertRaises(Unavailable):
                self.preview()
        self.assertFalse(self.calls)
        self.git.head.return_value = (BRANCH, HEAD)
        self.history.return_value = 'z' * 1048576
        with self.assertRaisesRegex(Unavailable, 'too_large'):
            self.preview()
        self.git.run.return_value = (HEAD + '\n').encode() * (history.MAX_COMMITS + 1)
        with self.assertRaisesRegex(Unavailable, 'too_large'):
            self.review(self.git, HEAD, OLD, MAIN)
        self.git._invoke.assert_not_called()

    def test_only_one_fast_forward_report_is_acceptable(self):
        ref = 'refs/heads/' + BRANCH
        for output in ('+\tsha:' + ref + '\tforced', ' \tsha:refs/heads/main\tupdated',
                       ' \tsha:' + ref + '\tupdated\n*\tsha:refs/tags/t\tcreated', '=\tsha:' + ref + '\talready'):
            self.git._invoke.side_effect = None
            self.git._invoke.return_value = output.encode()
            with self.assertRaisesRegex(Unavailable, 'remote_pending'):
                remote._push(self.git, BRANCH, HEAD, self.state)

    def test_push_disconnect_only_readback_can_resolve(self):
        plan = self.preview()
        self.git._invoke.side_effect = Unavailable('timeout')
        with self.assertRaisesRegex(Unavailable, 'timeout'):
            self.execute(plan)
        evidence, = self.started.call_args.args
        self.assertIsNone(remote.reconcile_remote(self.target, self.current, 'push', evidence))
        self.state['old'] = HEAD
        self.assertEqual(remote.reconcile_remote(self.target, self.current, 'push', evidence)['head'], HEAD)
        self.git._invoke.assert_called_once()

    def test_pr_ack_mismatch_and_reconciliation_never_resend(self):
        self.state['old'] = HEAD
        plan = self.preview('pr')
        # An identical PR replaced the created one before the first readback.
        def save(number):
            self.assertEqual(number, 17)
            self.state['pr'] = dict(PR, number=18)

        self.saved.side_effect = save
        with self.assertRaisesRegex(Unavailable, 'remote_pending'):
            self.execute(plan)
        self.saved.assert_called_once_with(17)
        initial, = self.started.call_args.args
        evidence = dict(initial, pr_number=17)
        self.assertIsNone(remote.reconcile_remote(self.target, self.current, 'pr', evidence))
        self.state['pr'] = dict(PR)
        for change in (dict(pr=None), dict(pr=dict(PR, draft=True)), dict(pr=dict(PR, text_hash='other')),
                       dict(old=MAIN), dict(main=HEAD), dict(visibility='internal')):
            with self.subTest(change=change), patch.dict(self.state, change):
                self.assertIsNone(remote.reconcile_remote(self.target, self.current, 'pr', evidence))
        for recorded in (initial, evidence):
            self.assertEqual(remote.reconcile_remote(self.target, self.current, 'pr', recorded)['url'], URL)
        self.assertEqual(self.writes, ['pr'])

    def test_save_immediate_post_conflict_or_stop_if_record_cannot_be_written(self):
        self.state['old'] = HEAD
        plan = self.preview('pr')
        with patch.object(remote, '_request', side_effect=[self.state, dict(number=17)]) as request:
            with self.assertRaisesRegex(Unavailable, 'remote_pending'):
                self.execute(plan)
        self.saved.assert_called_once_with(17)
        self.assertEqual(request.call_count, 2)
        self.saved.side_effect = Unavailable('storage')
        with patch.object(remote, '_request', side_effect=[self.state, PR]) as request:
            with self.assertRaisesRegex(Unavailable, 'storage'):
                self.execute(plan)
        self.assertEqual(request.call_count, 2)

    def test_only_matching_confirmed_pr_write_receipt_proves_refusal(self):
        refused = dict(exit_evidence='confirmed', outcome='failed', error_type=None,
                       returncode=auth.DENIED_EXIT, stdout=auth.DENIED_RECEIPT)
        for change, code in (({}, 'remote_denied'), (dict(exit_evidence='unknown'), 'exit_unknown'),
                             (dict(exit_evidence='not_started', stdout=b'', returncode=None), 'remote_denied'),
                             (dict(outcome='timeout'), 'timeout'), (dict(returncode=1), 'remote'),
                             (dict(stdout=b''), 'remote'), (dict(error_type='OutputLimitExceeded'), 'remote')):
            result = SimpleNamespace(**{**refused, **change})
            with self.subTest(change=change), patch.object(remote.ManagedProcess, 'run', return_value=result):
                with self.assertRaisesRegex(Unavailable, '^' + code + '$'):
                    remote._request(self.git, BRANCH, state=STATE, text=[TITLE, BODY])
        with patch.object(remote.ManagedProcess, 'run', return_value=SimpleNamespace(**refused)):
            with self.assertRaisesRegex(Unavailable, '^remote$'):
                remote._request(self.git, BRANCH)

    def test_pr_stopped_during_creation_only_denied_before_resume_with_confirmed_exit(self):
        def process(command, **kwargs):
            kwargs['on_stage'](stage, None)
            return SimpleNamespace(exit_evidence=exit_evidence, outcome='cancelled', returncode=1, stdout=b'')
        for stage, exit_evidence, code in (('resume_failed', 'confirmed', 'remote_denied'),
                                           ('resume_skipped', 'confirmed', 'remote_denied'),
                                           ('resume_failed', 'unknown', 'exit_unknown'),
                                           ('after_resume', 'confirmed', 'remote')):
            with patch.object(remote.ManagedProcess, 'run', side_effect=process), self.assertRaisesRegex(Unavailable, code):
                remote._request(self.git, BRANCH, state=STATE, text=[TITLE, BODY])

    def test_failed_read_after_pr_post_remains_unresolved(self):
        self.state['old'] = HEAD
        plan = self.preview('pr')
        self.login.side_effect = [None, Unavailable('access')]
        with self.assertRaisesRegex(Unavailable, 'remote_pending'):
            self.execute(plan)
        self.assertEqual(self.writes, ['pr'])


class CredentialBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.login = dict(login=ACCOUNT, id=3)
        self.repo = dict(full_name=REPO, id=9, permissions=dict(push=True), visibility='private')
        self.pr = dict(number=17, title=TITLE, body=BODY, state='open', draft=False,
                       head=dict(ref=BRANCH, sha=HEAD, repo=dict(id=9)),
                       base=dict(ref='main', sha=MAIN, repo=dict(id=9)))
        self.items = []
        self.requests = []
        self.source = dict(state='success', source='keyring', login=ACCOUNT, refreshable=False)
        self.credential = SimpleNamespace(stdout=f'username=alice\npassword={TOKEN}\n'.encode())
        self.gh = self.enterContext(patch.object(auth.subprocess, 'run', side_effect=self.gh_command))
        self.connection = self.enterContext(patch.object(auth.http.client, 'HTTPSConnection'))
        self.client = self.connection.return_value
        self.client.request.side_effect = self.request
        self.client.getresponse.return_value.getheader.return_value = None
        self.output = self.enterContext(patch.object(auth.sys, 'stdout', new=io.StringIO()))
        self.output.buffer = io.BytesIO()
        self.data = self.enterContext(patch.object(auth.sys, 'stdin'))
        self.before = dict(STATE, old=HEAD)

    def gh_command(self, args, **kwargs):
        if args[2] == 'status':
            self.assertIn('--no-refresh', args)
            self.assertIn('--active', args)
            return SimpleNamespace(stdout=json.dumps([self.source]).encode())
        return self.credential

    def request(self, method, path, headers, body=None):
        self.requests.append((method, path))
        self.assertEqual(headers['Authorization'], 'Bearer ' + TOKEN)
        if method == 'POST':
            self.assertEqual(path, '/repos/' + REPO + '/pulls')
            self.assertEqual(json.loads(body), dict(head=BRANCH, base='main', title=TITLE, body=BODY))
            reply = self.pr
        elif path == '/user':
            reply = self.login
        elif path == '/repos/' + REPO:
            reply = self.repo
        elif '/git/matching-refs/heads/' in path:
            name = path.split('/heads/')[1]
            reply = [dict(ref='refs/heads/' + name, object=dict(type='commit', sha=MAIN if name == 'main' else HEAD))]
        else:
            self.assertEqual(path, '/repos/owner/example/pulls?state=open&per_page=2&head=owner%3Afeature%2Fitem')
            reply = self.items
        response = self.client.getresponse.return_value
        response.status = 201 if method == 'POST' else 200
        response.read.return_value = json.dumps(reply).encode()

    def invoke(self, mode='pr', operation=None, request=None):
        data = request if request is not None else json.dumps([TITLE, BODY]).encode()
        self.data.buffer = io.BytesIO(data)
        auth._run('gh.exe', ACCOUNT, REPO, BRANCH, auth.digest(self.before), mode, operation)

    def test_same_credential_for_identity_and_exactly_one_rest_post(self):
        self.invoke()
        self.connection.assert_called_once_with('api.github.com', timeout=5)
        self.assertEqual(self.gh.call_count, 2)
        self.assertEqual(self.gh.call_args.args[0], ['gh.exe', 'auth', 'git-credential', 'get'])
        self.assertEqual([m for m, _ in self.requests].count('POST'), 1)
        self.assertEqual(json.loads(self.output.getvalue()), PR)
        self.assertNotIn(TOKEN, self.output.getvalue())

    def test_no_cross_repo_duplicate_base_or_sha_conflict(self):
        for items in ([self.pr, self.pr], {}, [dict(self.pr, base=dict(self.pr['base'], ref='dev'))],
                      [dict(self.pr, head=dict(self.pr['head'], repo=dict(id=42)))],
                      [dict(self.pr, head=dict(self.pr['head'], sha=MAIN))], [self.pr]):
            self.items = items
            with self.assertRaises(ValueError):
                self.invoke()
        self.assertNotIn('POST', [m for m, _ in self.requests])

    def test_credential_and_repo_identity_must_match_in_final_process(self):
        for source, change in ((self.login, dict(login='other')), (self.login, dict(id=99)),
                               (self.repo, dict(full_name='other/repo')), (self.repo, dict(id=2)),
                               (self.repo, dict(visibility='public')), (self.repo, dict(permissions=dict(push=False)))):
            with patch.dict(source, change), self.assertRaises(ValueError):
                self.invoke()
        self.assertNotIn('POST', [m for m, _ in self.requests])
        self.assertEqual(self.output.getvalue(), '')

    def test_transport_rechecks_keyring_account_and_never_refreshes(self):
        for change in (dict(source='env'), dict(login='other'), dict(refreshable=True)):
            with patch.dict(self.source, change), self.assertRaises(ValueError):
                self.invoke('git', 'get', b'protocol=https\nhost=github.com\npath=owner/example.git\n\n')
        self.assertEqual(self.gh.call_count, 3)
        self.assertTrue(all(call.args[0][2] == 'status' for call in self.gh.call_args_list))
        self.connection.assert_not_called()

    def test_git_credential_helper_scoped_and_never_stores_or_erases(self):
        git = b'protocol=https\nhost=github.com\npath=owner/example.git\n\n'
        for verb in ('store', 'erase'):
            self.invoke('git', verb, git)
        for changed in (git.replace(b'github.com', b'other.invalid'), git.replace(b'owner', b'other'),
                        git.replace(b'https', b'http')):
            with self.assertRaises(ValueError):
                self.invoke('git', 'get', changed)
        self.gh.assert_not_called()
        self.invoke('git', 'get', git)
        self.assertIn(TOKEN.encode(), self.output.buffer.getvalue())
        self.assertEqual(self.output.getvalue(), '')
        self.assertNotIn('POST', [m for m, _ in self.requests])

    def test_no_follow_or_retry_on_post_redirect(self):
        self.client.request.side_effect = None
        self.client.getresponse.return_value.status = 307
        with self.assertRaises(ValueError):
            auth._request(self.client, TOKEN, '/repos/owner/example/pulls', {})
        self.client.request.assert_called_once()

    def test_malformed_credential_or_partial_list_is_not_an_empty_result(self):
        with patch.object(self.credential, 'stdout', b'username=alice\n'):
            with self.assertRaises(ValueError):
                self.invoke()
        self.connection.assert_not_called()
        self.client.getresponse.return_value.getheader.return_value = '<other>; rel="next"'
        with self.assertRaises(ValueError):
            self.invoke()
        self.assertNotIn('POST', [m for m, _ in self.requests])

    def test_actual_pr_mismatch_after_post_never_retries(self):
        self.pr['head']['sha'] = OLD
        self.invoke()
        self.assertEqual([m for m, _ in self.requests].count('POST'), 1)
        self.assertEqual(json.loads(self.output.getvalue()), dict(number=17))

    def test_known_pr_refusal_only_before_send_or_specific_http_status(self):
        def run():
            self.data.buffer = io.BytesIO(json.dumps([TITLE, BODY]).encode())
            self.output.buffer = io.BytesIO()
            code = auth._main(['gh.exe', ACCOUNT, REPO, BRANCH, auth.digest(self.before), 'pr'])
            return code, self.output.buffer.getvalue()

        denied = (auth.DENIED_EXIT, auth.DENIED_RECEIPT)
        with patch.dict(self.login, login='other'):
            self.assertEqual(run(), denied)
        self.assertNotIn('POST', [m for m, _ in self.requests])
        for status in (401, 403, 422, 500, 307, None):
            def reply(method, path, **kw):
                self.request(method, path, **kw)
                if method == 'POST':
                    if status is None:
                        raise ConnectionError()
                    self.client.getresponse.return_value.status = status
            self.client.request.side_effect = reply
            self.requests.clear()
            self.assertEqual(run(), denied if status in (401, 403, 422) else (1, b''))
            self.assertEqual([m for m, _ in self.requests].count('POST'), 1)


@unittest.skipUnless(os.name == 'nt', 'Windows Git for read-only history replay')
class HistoryTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(root)))
        self.meta = root / 'repo/.git'
        (self.meta / 'refs/heads/feature').mkdir(parents=True)
        (self.meta / 'HEAD').write_text('ref: refs/heads/feature/item\n', encoding='ascii', newline='\n')
        (self.meta / 'config').write_text('[core]\nrepositoryformatversion = 0\n'
            '[remote "origin"]\nurl = https://github.com/owner/example.git\n', encoding='ascii')
        self.base = self.commit(b'', 'main')
        self.target = Registration.create(str(self.meta.parent), REPO, ACCOUNT)

    def store(self, kind, value):
        raw = f'{kind} {len(value)}\0'.encode() + value
        oid = hashlib.sha1(raw).hexdigest()
        path = self.meta / 'objects' / oid[:2] / oid[2:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(zlib.compress(raw))
        return oid

    def commit(self, data, title, path='safe.txt', parents=()):
        entry = (b'100644 ' + path.encode() + b'\0' + bytes.fromhex(self.store('blob', data))) if data else b''
        tree = self.store('tree', entry)
        lines = ['tree ' + tree, *['parent ' + p for p in parents],
                 'author A <a@example.org> 10000 +0000', 'committer A <a@example.org> 10000 +0000', '', title, '']
        oid = self.store('commit', '\n'.join(lines).encode())
        (self.meta / 'refs/heads/feature/item').write_text(oid + '\n', encoding='ascii', newline='\n')
        return oid

    def test_complete_linear_history_with_file_added_and_deleted(self):
        added = self.commit(b'temporary text\n', 'add temporary', parents=[self.base])
        head = self.commit(b'', 'remove temporary', parents=[added])
        git = Git(self.target, lambda: True)
        self.assertEqual(git.head(), (BRANCH, head))
        summary = history.review(git, head, None, self.base)
        for item in (added, head, self.base, 'add temporary', 'remove temporary', 'safe.txt',
                     '+temporary text', '-temporary text', '无文件差异'):
            self.assertIn(item, summary)

    def test_transport_can_only_see_objects_without_repository_config_or_refs(self):
        git = Git(self.target, lambda: True)
        with remote._transport(git, self.base) as (meta, env):
            opts = ['--no-optional-locks', '--git-dir=' + str(meta), '-c', 'core.bare=true']
            def read(*args):
                return git._invoke([*opts, *args], meta, env=env)
            self.assertEqual(read('rev-parse', '--verify', self.base + '^{commit}').decode().strip(), self.base)
            self.assertEqual(read('for-each-ref'), b'')
            self.assertEqual(read('remote'), b'')
            self.assertFalse((meta / 'config').exists())
        self.assertFalse(meta.exists())

    def test_real_index_allows_ordinary_staging_and_blocks_conflicts_and_intent(self):
        # Hand-built index. Real Git reads only this temporary fixture.
        def index(flags=0, extended=None):
            path = b'safe.txt' if extended is None else b'added.txt'
            oid = self.store('blob', b'unrelated staged text' if extended is None else b'')
            entry = struct.pack('>10I20sH', *([0] * 6), 0o100644, 0, 0, 0,
                                bytes.fromhex(oid), flags | len(path))
            if extended is not None:
                entry += struct.pack('>H', extended)
            entry += path + b'\0'
            data = struct.pack('>4sII', b'DIRC', 3, 1) + entry + bytes(-len(entry) % 8)
            (self.meta / 'index').write_bytes(data + hashlib.sha1(data).digest())

        head = self.commit(b'published text\n', 'branch work', parents=[self.base])
        current, started = lambda: True, Mock()
        with patch.object(remote, '_observe') as observe, patch.object(remote, '_push') as push, \
                patch.object(remote, '_request') as post:
            for action in ('push', 'pr'):
                index()
                observe.return_value = dict(STATE, main=self.base, old=head if action == 'pr' else self.base)
                plan = remote.preview_remote(self.target, current, action, TITLE, BODY)
                self.assertIn('published text', plan['summary'])
                self.assertNotIn('unrelated staged text', plan['summary'])
                observe.reset_mock()
                index(2 << 12)
                with self.assertRaisesRegex(Unavailable, 'staged'):
                    remote.execute_remote(self.target, current, plan, started)
                index(0x4000, 0x2000)
                with self.assertRaisesRegex(Unavailable, 'staged'):
                    remote.preview_remote(self.target, current, action, TITLE, BODY)
                observe.assert_not_called()
            started.assert_not_called()
            push.assert_not_called()
            post.assert_not_called()

    def test_reject_removed_secret_unsafe_path_and_merge(self):
        git = Git(self.target, lambda: True)
        for contents, name, title, reason in ((TOKEN.encode(), 'safe.txt', 'add', 'sensitive'),
                                               (b'ordinary', '.env', 'add', 'unsafe_path'),
                                               (b'ordinary', 'safe.txt', TOKEN, 'sensitive'),
                                               (b'\0', 'binary', 'add', 'binary')):
            added = self.commit(contents, title, name, [self.base])
            head = self.commit(b'', 'delete', parents=[added])
            with self.assertRaisesRegex(Unavailable, reason):
                history.review(git, head, self.base, self.base)
        added = self.commit(b'ordinary', 'side branch', parents=[self.base])
        merged = self.commit(b'', 'merge', parents=[self.base, added])
        with self.assertRaisesRegex(Unavailable, 'history'):
            history.review(git, merged, self.base, self.base)
        other = self.commit(b'text', 'divergent', parents=[self.base])
        with self.assertRaisesRegex(Unavailable, 'history'):
            history.review(git, other, added, self.base)

    def test_push_options_or_signing_must_not_be_silently_ignored(self):
        for key in ('gpgsign', 'pushoption'):
            (self.meta.parent.parent / '.gitconfig').write_text(f'[push]\n{key}=true\n', encoding='ascii')
            with self.assertRaisesRegex(Unavailable, 'config'):
                Git(self.target, lambda: True)

    def test_oversized_blob_is_rejected_before_read_or_patch(self):
        head = self.commit(b'x' * 1048577, 'large', parents=[self.base])
        git = Git(self.target, lambda: True)
        with patch.object(git, 'run', wraps=git.run) as run:
            with self.assertRaisesRegex(Unavailable, 'too_large'):
                history.review(git, head, self.base, self.base)
        self.assertEqual(run.call_args.args, ('cat-file', '--batch-check'))
        self.assertNotIn('diff', [call.args[0] for call in run.call_args_list])
