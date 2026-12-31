"""REQ-018 A5/A6/A12/A13. Only synthetic local repos and a private fixture home."""
from contextlib import ExitStack
import io
import json
import mmap
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import local, local_guard, local_txn
from workbench.delivery.reader import Registration, Unavailable, _environment
from workbench.execution.managed_process import ManagedProcess, ProcessResult


class TextScreeningTests(unittest.TestCase):
    def test_source_expressions_and_literal_credentials(self):
        for text in ('task-execution-spec', 'token = os.fstat(file)', 'token = _credential(gh)',
                     'token=execution.token', '"X-Capability-Token":capabilityToken',
                     'const capabilityToken = "__CAPABILITY_TOKEN__"', 'TOKEN = CAPABILITY_TOKEN'):
            self.assertEqual(local_guard.check_text(text.encode()), text)
        for text in ('token = ' + 'example-value', 'password: ' + '"example123"', 'api_key=' + 'a' * 24,
                     'token = callback(' + 'sk-' + 'a' * 30 + ')', 'token = ' + "'stringToken'"):
            with self.assertRaisesRegex(Unavailable, 'sensitive'):
                local_guard.check_text(text.encode())


def current():
    return True


class DispatchSetupTests(unittest.TestCase):
    """No repository, Git process, credential helper or network needed."""
    evidence = dict(branch='feature/one', head='b' * 40, commit='a' * 40)

    def test_pipe_initialization_failure_closes_both_descriptors_before_git(self):
        git = Mock()
        with patch.object(os, 'pipe', side_effect=OSError()), self.assertRaisesRegex(Unavailable, 'local_denied'):
            local_txn.update(git, self.evidence, {}, current)

        wrap = os.fdopen
        for failure in ('rb', 'wb', 'write', 'partial'):
            class BrokenSink(io.BytesIO):
                def write(self, data):
                    if failure == 'partial':
                        return len(data) - 1
                    raise OSError()

            def open_end(fd, mode, **options):
                if mode == failure:
                    raise OSError()
                if mode == 'wb':
                    return BrokenSink()
                return wrap(fd, mode, **options)

            ends = os.pipe()
            with self.subTest(failure=failure), patch.object(os, 'pipe', return_value=ends), \
                    patch.object(os, 'fdopen', side_effect=open_end):
                with self.assertRaisesRegex(Unavailable, 'local_denied'):
                    local_txn.update(git, self.evidence, {}, current)
                for fd in ends:
                    with self.assertRaises(OSError):
                        os.fstat(fd)
        git.run.assert_not_called()

    def test_pipe_sends_one_decision_and_eof(self):
        git = Mock(meta=Path('synthetic'))

        def receive(*args, process, on_output, **kwargs):
            os.set_blocking(process.pipe.fileno(), False)
            self.assertTrue(process.pipe.read().endswith(b'\nprepare\n'))
            on_output('stdout', b'start: ok\nprepare: ok\n')
            self.assertEqual(process.pipe.read(), b'commit\n')
            self.assertEqual(process.pipe.read(), b'')
            return b'start: ok\nprepare: ok\ncommit: ok\n'

        git.run.side_effect = receive
        with patch.object(local_txn, 'regular'):
            local_txn.update(git, self.evidence, {}, current)
        git.run.assert_called_once()

    def test_capture_setup_failure_before_creation_for_ref_push_pr_and_unpack(self):
        # stdin is temporary. stdout and stderr are separate named files.
        # Fail each allocation independently, including the second named file.
        def start(denied, resource):
            with ExitStack() as stack:
                if resource == 'stdin':
                    stack.enter_context(patch.object(tempfile, 'TemporaryFile', side_effect=OSError()))
                else:
                    files = []
                    if resource == 'stderr':
                        files.append(stack.enter_context(tempfile.NamedTemporaryFile()))
                    stack.enter_context(patch.object(tempfile, 'NamedTemporaryFile',
                                                     side_effect=[*files, OSError()]))
                local_guard.run_checked(ManagedProcess(), [sys.executable, '-V'], current, denied=denied, timeout=1)

        for resource in ('stdin', 'stdout', 'stderr'):
            with self.subTest(resource=resource), patch.object(ManagedProcess, '_create') as create:
                for reason in ('local_denied', 'push_denied', 'remote_denied'):
                    with self.assertRaisesRegex(Unavailable, reason):
                        start(reason, resource)
                git = Mock()
                git.run.side_effect = lambda *args, **kwargs: start(None, resource)
                with self.assertRaisesRegex(Unavailable, 'local_denied'):
                    local._unpack(git, b'fixture')
                create.assert_not_called()

    def test_cleanup_error_or_uncertain_exit_does_not_prove_non_dispatch(self):
        process = Mock()

        def cleanup(*args, on_stage, **kwargs):
            on_stage('before_create', process)
            on_stage('after_resume', process)
            raise OSError()

        process.run.side_effect = cleanup
        for reason in ('local_denied', 'push_denied', 'remote_denied', None):
            with self.subTest(reason=reason), self.assertRaises(OSError):
                local_guard.run_checked(process, [], current, denied=reason)
        process.run.side_effect = None
        process.run.return_value = ProcessResult('failed', None, b'', b'', 'unknown')
        result = local_guard.run_checked(process, [], current, denied='push_denied')
        self.assertEqual(result.exit_evidence, 'unknown')
        git = Mock()
        git.run.side_effect = Unavailable('exit_unknown')
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            local._unpack(git, b'fixture')
        git.run.side_effect = OSError()
        with self.assertRaises(OSError):
            local._unpack(git, b'fixture')
        git.run.side_effect = None
        git.check.side_effect = OSError()
        with self.assertRaisesRegex(Unavailable, 'local_denied'):
            local._unpack(git, b'fixture')

    def test_duplicate_local_origin_stops_after_names_only(self):
        git = Mock(exe=Path('synthetic/git.exe'))
        git._invoke.return_value = b'remote.origin.url\0remote.origin.fetch\0remote.origin.url\0'
        with self.assertRaisesRegex(Unavailable, 'config'):
            local_guard.Git._config(git, Path('synthetic/config'), True)
        git._invoke.assert_called_once()
        self.assertIn('--name-only', git._invoke.call_args.args[0])


GIT = Path(os.environ.get('ProgramFiles', '')) / 'Git/cmd/git.exe'


@unittest.skipUnless(os.name == 'nt' and GIT.is_file(), 'Requires installed Git for Windows')
class LocalGitTests(unittest.TestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, USERPROFILE=str(base)))
        self.root = base / 'repo'
        self.root.mkdir()
        self.meta = self.root / '.git'
        self.git('init', '-b', 'feature/one')
        self.git('config', 'user.name', 'Fixture User')
        self.git('config', 'user.email', 'fixture@example.org')
        self.git('config', 'core.autocrlf', 'true')
        self.git('remote', 'add', 'origin', 'https://github.com/owner/project.git')
        self.one = self.root / 'one.txt'
        self.two = self.root / 'two.txt'
        self.extra = self.root / '-新增 [1].txt'
        self.one.write_bytes(b'base\n')
        self.two.write_bytes(b'keep\n')
        self.git('add', '--all')
        self.git('commit', '-m', 'base')
        self.head = self.git('rev-parse', 'HEAD').decode().strip()
        self.target = Registration.create(str(self.root), 'owner/project', 'owner')
        self.one.write_bytes(b'changed\r\n')
        self.two.write_bytes(b'private unselected body\n')
        self.extra.write_bytes(b'added\r\n')
        self.selected = [self.one.name, self.extra.name]
        self.events = []

    def git(self, *args, data=b''):
        return subprocess.run([str(GIT), *args], input=data, cwd=self.root, env=_environment(GIT),
                              capture_output=True, check=True, timeout=8).stdout

    def preview(self, paths=None):
        return local.preview_commit(self.target, current, paths or self.selected, '一份整文件提交')

    def state(self):
        return ((self.meta / 'index').read_bytes(), (self.meta / 'HEAD').read_bytes(),
                self.git('rev-parse', 'HEAD'), sorted((self.meta / 'objects').rglob('*')))

    def execute(self, plan):
        return local.execute_commit(self.target, current, plan, self.events.append)

    def test_preview_commit_and_reconcile_exact_tree_and_unselected_files(self):
        other = self.root / 'other.txt'
        other.write_bytes(b'untracked private body\n')
        before = self.state()
        files = local.list_changes(self.target, current)['files']
        self.assertEqual({x['path'] for x in files}, set(self.selected) | {self.two.name, other.name})
        plan = self.preview()
        self.assertEqual(plan, json.loads(json.dumps(plan)))
        self.assertEqual(self.state(), before)
        for text in ['+changed', '-base', '+added', 'two.txt', 'other.txt', self.head, 'Fixture User',
                     'fixture@example.org', '一份整文件提交', 'feature/one', str(self.root), self.extra.name]:
            self.assertIn(text, plan['summary'])
        self.assertNotIn('private', plan['summary'])

        def dispatch(evidence):
            self.events.append(evidence)
            self.assertEqual(self.state(), before)
            self.assertTrue((self.meta / 'index.lock').exists())
            with self.assertRaises(PermissionError):
                self.one.write_bytes(b'concurrent change')
            with self.assertRaises(PermissionError):
                self.extra.rename(self.root / 'elsewhere.txt')
            with self.assertRaises(subprocess.CalledProcessError):
                self.git('add', '--', self.two.name)

        result = local.execute_commit(self.target, current, plan, dispatch)
        evidence, = self.events
        self.assertEqual(set(evidence), {'branch', 'head', 'tree', 'index', 'commit'})
        self.assertEqual(result, dict(branch='feature/one', commit=evidence['commit']))
        self.assertEqual(self.git('log', '-1', '--format=%P %T').decode().strip(), self.head + ' ' + plan['tree'])
        self.assertEqual(self.git('log', '-1', '--format=%B').decode().strip(), plan['message'])
        self.assertEqual(self.git('log', '-1', '--format=%an %ae %cn %ce').decode().strip(),
                         'Fixture User fixture@example.org Fixture User fixture@example.org')
        self.assertEqual(self.git('show', 'HEAD:one.txt'), b'changed\n')
        self.assertEqual(self.git('show', 'HEAD:' + self.extra.name), b'added\n')
        self.assertEqual(self.git('show', 'HEAD:two.txt'), b'keep\n')
        self.assertEqual(self.git('diff', '--cached'), b'')
        self.assertEqual(self.one.read_bytes(), b'changed\r\n')
        self.assertEqual(self.extra.read_bytes(), b'added\r\n')
        self.assertEqual(self.two.read_bytes(), b'private unselected body\n')
        self.assertEqual(other.read_bytes(), b'untracked private body\n')
        self.assertTrue(local.reconcile_commit(self.target, current, evidence))
        self.assertFalse(local.reconcile_commit(self.target, current, dict(evidence, tree=self.head)))
        self.git('add', '--', self.two.name)
        self.assertFalse(local.reconcile_commit(self.target, current, evidence))

    def test_drift_same_normalized_bytes_same_head_and_changed_author(self):
        plan = self.preview()
        self.one.write_bytes(b'changed\n')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.execute(plan)
        self.one.write_bytes(b'changed\r\n')
        self.git('branch', 'other')
        self.git('symbolic-ref', 'HEAD', 'refs/heads/other')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.execute(plan)
        self.git('symbolic-ref', 'HEAD', 'refs/heads/feature/one')
        self.git('config', 'user.name', 'Other User')
        with self.assertRaisesRegex(Unavailable, 'changed'):
            self.execute(plan)
        self.assertFalse(self.events)
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), self.head)
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_stop_during_object_preparation_does_not_leave_a_permanent_pending_commit(self):
        plan = self.preview()
        with patch.object(local_txn, 'update') as update, self.assertRaisesRegex(Unavailable, 'local_denied'):
            local.execute_commit(self.target, lambda: not self.events, plan, self.events.append)
        self.assertTrue(self.events)
        update.assert_not_called()
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), self.head)
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_branch_switch_after_dispatch_does_not_advance_either_ref(self):
        self.git('branch', 'other')
        plan = self.preview()
        before = self.git('show-ref')
        index = (self.meta / 'index').read_bytes()

        def switched(evidence):
            self.events.append(evidence)
            self.git('symbolic-ref', 'HEAD', 'refs/heads/other')

        with self.assertRaisesRegex(Unavailable, 'local_denied'):
            local.execute_commit(self.target, current, plan, switched)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(self.git('show-ref'), before)
        self.assertEqual((self.meta / 'index').read_bytes(), index)
        self.assertFalse(list(self.meta.rglob('*.lock')))
        self.assertFalse(local.reconcile_commit(self.target, current, self.events[0]))

    def test_prepare_lock_contention_proves_no_commit_after_registration(self):
        plan = self.preview()
        foreign = self.meta / 'refs/heads/feature/one.lock'
        before = self.state()[:3]

        def compete(evidence):
            self.events.append(evidence)
            foreign.write_bytes(b'held by other writer')

        with self.assertRaisesRegex(Unavailable, 'local_denied'):
            local.execute_commit(self.target, current, plan, compete)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(before, self.state()[:3])
        self.assertEqual(foreign.read_bytes(), b'held by other writer')
        self.assertFalse((self.meta / 'index.lock').exists())
        foreign.unlink()
        self.assertEqual(self.preview(), plan)

    def test_local_update_not_started_and_unknown_exit_stay_distinct(self):
        git = local_guard.Git(self.target, current)
        evidence = dict(branch='feature/one', head=self.head, commit='a' * 40)
        for exit_state, reason in [('not_started', 'local_denied'), ('unknown', 'exit_unknown')]:
            outcome = ProcessResult('failed', None, b'', b'', exit_state)
            with self.subTest(exit_state=exit_state), patch.object(ManagedProcess, 'run', return_value=outcome):
                with self.assertRaisesRegex(Unavailable, reason):
                    local_txn.update(git, evidence, {}, lambda: None)
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), self.head)

    def test_lost_ack_after_actual_commit_does_not_report_denial(self):
        plan = self.preview()
        original = ManagedProcess.run

        def lose_ack(process, *args, **kwargs):
            result = original(process, *args, **kwargs)
            if isinstance(process, local_txn._Transaction):
                self.assertTrue(process.commit_requested)
                return ProcessResult('failed', 1, b'', b'', 'confirmed')
            return result

        with patch.object(ManagedProcess, 'run', lose_ack), self.assertRaisesRegex(Unavailable, 'git_failed'):
            self.execute(plan)
        evidence, = self.events
        self.assertEqual(evidence['commit'], self.git('rev-parse', 'HEAD').decode().strip())
        self.assertFalse(local.reconcile_commit(self.target, current, evidence))

    def test_push_requires_positive_non_dispatch_or_complete_rejection_evidence(self):
        git = local_guard.Git(self.target, current)
        for outcome, code, exited, error, accepted, expected, calls in [
                ('failed', None, 'not_started', 'OSError', False, 'push_denied', 0),
                ('failed', 1, 'confirmed', None, True, 'push_denied', 1),
                ('failed', 1, 'confirmed', None, False, 'git_failed', 1),
                ('failed', 1, 'unknown', None, True, 'exit_unknown', 0),
                ('failed', None, 'confirmed', None, True, 'git_failed', 0),
                ('failed', 0, 'confirmed', None, True, 'git_failed', 0),
                ('failed', 1, 'confirmed', 'OutputLimitExceeded', True, 'too_large', 0),
                ('failed', 1, 'confirmed', 'OSError', True, 'git_failed', 0),
                ('timeout', 1, 'confirmed', None, True, 'timeout', 0),
                ('cancelled', 1, 'confirmed', None, True, 'git_failed', 0)]:
            result = ProcessResult(outcome, code, b'fixture', b'', exited, error)
            reject = Mock(return_value=accepted)
            with self.subTest(result=result), patch.object(ManagedProcess, 'run', return_value=result):
                with self.assertRaisesRegex(Unavailable, expected):
                    git._invoke(['version'], self.root, reject=reject)
                self.assertEqual(reject.call_count, calls)
                if calls:
                    reject.assert_called_once_with(b'fixture')
        # A real Job is suspended before resume. The command is inert.
        reject = Mock()
        with patch.object(git, 'check', side_effect=[None, Unavailable('expired')]):
            with self.assertRaisesRegex(Unavailable, 'push_denied'):
                git._invoke(['version'], self.root, reject=reject)
        reject.assert_not_called()

    def test_ref_applied_index_interrupted_no_retry_or_repair(self):
        plan = self.preview()
        index = (self.meta / 'index').read_bytes()
        with patch.object(local_txn, 'install', side_effect=PermissionError()):
            with self.assertRaisesRegex(Unavailable, 'index_pending'):
                self.execute(plan)
        evidence, = self.events
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), evidence['commit'])
        self.assertFalse(local.reconcile_commit(self.target, current, evidence))
        self.assertEqual((self.meta / 'index').read_bytes(), index)
        self.assertEqual(self.git('rev-list', '--count', 'HEAD').strip(), b'2')
        # Separate manual action in this synthetic repository, never by reconcile.
        self.git('read-tree', 'HEAD')
        self.assertTrue(local.reconcile_commit(self.target, current, evidence))

    def test_dispatch_registration_failure_never_promotes_objects(self):
        plan = self.preview()
        before = self.state()

        def refuse(evidence):
            self.events.append(evidence)
            raise Unavailable('storage')

        with self.assertRaisesRegex(Unavailable, 'storage'):
            local.execute_commit(self.target, current, plan, refuse)
        self.assertEqual(len(self.events), 1)
        self.assertEqual(before, self.state())
        self.assertFalse((self.meta / 'index.lock').exists())

    def test_staged_intent_conflicts_merge_and_foreign_locks_are_preserved(self):
        lock = self.meta / 'index.lock'
        lock.write_bytes(b'not ours')
        with self.assertRaisesRegex(Unavailable, 'busy'):
            local.execute_commit(self.target, current, {}, self.events.append)
        self.assertEqual(lock.read_bytes(), b'not ours')
        lock.unlink()
        merge = self.meta / 'MERGE_HEAD'
        merge.write_text(self.head)
        with self.assertRaisesRegex(Unavailable, 'in_progress'):
            self.preview()
        merge.unlink()
        self.git('add', '--intent-to-add', '--', self.extra.name)
        for state in ['intent', 'mixed', 'staged', 'skip', 'conflict']:
            with self.subTest(state=state):
                if state == 'mixed':
                    self.git('add', '--', self.two.name)
                if state == 'staged':
                    self.git('read-tree', 'HEAD')
                    self.extra.write_bytes(b'')
                    self.git('add', '--', self.two.name, self.extra.name)
                if state == 'skip':
                    self.git('update-index', '--skip-worktree', '--', self.one.name)
                if state == 'conflict':
                    self.git('read-tree', 'HEAD')
                    blob = self.git('rev-parse', 'HEAD:one.txt').strip()
                    self.git('update-index', '--index-info', data=b'0 ' + b'0' * 40 + b'\tone.txt\n100644 '
                             + blob + b' 2\tone.txt\n100644 ' + blob + b' 3\tone.txt\n')
                before = self.state()
                git = local_guard.Git(self.target, current)
                if state == 'staged':
                    view = local.list_changes(self.target, current)
                    self.assertEqual((view['branch'], view['head'], view['files']), ('feature/one', self.head, []))
                    self.assertIn('暂存', view['blocked'])
                    local.check_index(git, self.head)
                else:
                    with self.assertRaisesRegex(Unavailable, 'staged'):
                        local.list_changes(self.target, current)
                    with self.assertRaisesRegex(Unavailable, 'staged'):
                        local.check_index(git, self.head)
                with self.assertRaisesRegex(Unavailable, 'staged'):
                    self.preview()
                self.assertEqual(before, self.state())

    def test_remote_index_check_rejects_mixed_observations(self):
        git = local_guard.Git(self.target, current)
        read = local._index_state

        def concurrent(*args, **kwargs):
            observed = read(*args, **kwargs)
            self.git('add', '--', self.two.name)
            return observed

        with patch.object(local, '_index_state', concurrent), self.assertRaisesRegex(Unavailable, 'changed'):
            local.check_index(git, self.head)
        self.assertEqual(self.git('diff', '--cached', '--name-only').strip(), b'two.txt')
        local.check_index(git, self.head)

    def test_invalid_selection_deleted_binary_secrets_and_links_reject_entire_batch(self):
        self.two.unlink()
        self.assertIn(dict(path='two.txt', status='deleted'), local.list_changes(self.target, current)['files'])
        with self.assertRaisesRegex(Unavailable, 'deletion'):
            self.preview(self.selected + [self.two.name])
        fake = b'token = "' + b'ghp_' + b'0123' * 4 + b'"'
        for data, reason in [(b'\0binary', 'binary'), (fake, 'sensitive')]:
            self.extra.write_bytes(data)
            with self.assertRaisesRegex(Unavailable, reason):
                self.preview()
        self.extra.unlink()
        os.link(self.one, self.extra)
        with self.assertRaisesRegex(Unavailable, 'unsafe_path'):
            self.preview()
        for path in ['.env', '.github/workflows/push.yml', '.git/config', 'C:/file', 'data.db-wal',
                     'dir/../one.txt', 'dir/.', 'config.pem', 'logs/out.txt', 'con.txt', 'dir\\file']:
            with self.subTest(path=path), self.assertRaises(Unavailable):
                local_guard.check_path(path)
        self.assertEqual(self.git('rev-parse', 'HEAD').decode().strip(), self.head)

    def test_ignored_changed_path_wrong_case_and_expiry(self):
        before = self.state()
        with self.assertRaisesRegex(Unavailable, 'expired'):
            local.preview_commit(self.target, lambda: False, self.selected, 'message')
        with self.assertRaisesRegex(Unavailable, 'selection'):
            self.preview(['ONE.txt'])
        (self.root / '.gitignore').write_text('one.txt\n')
        with self.assertRaisesRegex(Unavailable, 'attributes'):
            self.preview()
        self.assertEqual(before, self.state())

    def test_hook_filter_origin_and_main(self):
        hook = self.meta / 'hooks/pre-commit'
        hook.write_text('#!/bin/sh\ntouch unexpected\n')
        with self.assertRaisesRegex(Unavailable, 'hooks'):
            self.preview()
        self.assertFalse((self.root / 'unexpected').exists())
        hook.unlink()
        (self.root / '.gitattributes').write_text('*.txt filter=other\n')
        with self.assertRaisesRegex(Unavailable, 'attributes'):
            self.preview()
        self.git('config', 'filter.other.clean', 'touch unexpected')
        with self.assertRaisesRegex(Unavailable, 'config'):
            self.preview()
        self.assertFalse((self.root / 'unexpected').exists())
        self.git('config', '--unset', 'filter.other.clean')
        self.git('remote', 'set-url', 'origin', 'https://github.com/owner/other')
        with self.assertRaisesRegex(Unavailable, 'origin'):
            self.preview()
        self.git('remote', 'set-url', 'origin', 'https://github.com/owner/project')
        self.git('branch', '-m', 'main')
        with self.assertRaisesRegex(Unavailable, 'branch'):
            self.preview()

    def test_other_checkout_and_header_names_only(self):
        self.git('worktree', 'add', '-b', 'feature/other', str(self.root.parent / 'peer'), 'HEAD')
        marker = b'PRIVATE-SYNTHETIC-HEADER'
        with (self.meta / 'config').open('ab') as file:
            file.write(b'[http "https://github.com/"]\n\textraHeader = ' + marker + b'\n')
        invoke = local_guard.Git._invoke

        def observed(git, command, *args, **kwargs):
            data = invoke(git, command, *args, **kwargs)
            self.assertNotIn(marker, data)
            if command[0] == 'config':
                self.assertTrue('--name-only' in command or '--get-regexp' in command)
            return data

        with patch.object(local_guard.Git, '_invoke', observed):
            self.assertEqual(self.execute(self.preview())['branch'], 'feature/one')
        (self.meta / 'worktrees/peer/HEAD').write_bytes(b'ref: refs/heads/feature/one\n')
        with self.assertRaisesRegex(Unavailable, 'worktree'):
            local.list_changes(self.target, current)
        with (self.meta / 'config').open('ab') as file:
            file.write(b'[http "https://elsewhere.invalid/"]\n\textraHeader = other\n')
        with self.assertRaisesRegex(Unavailable, 'config'):
            local.list_changes(self.target, current)

    def test_global_author_and_block_writable_mapping(self):
        self.git('config', '--remove-section', 'user')
        config = self.root.parent / '.gitconfig'
        config.write_text('[user]\n  name = Global Tester\n  email = fixture@example.org\n')
        self.assertEqual(self.preview()['author']['name'], 'Global Tester')
        with self.one.open('r+b') as file:
            mapping = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_WRITE)
        with mapping, ExitStack() as stack:
            with self.assertRaisesRegex(Unavailable, 'busy'):
                local_txn.protect(stack, self.one)
        config.write_text('[commit]\n  gpgSign = true\n')
        with self.assertRaisesRegex(Unavailable, 'config'):
            self.preview()

    def test_global_origin_overrides_rejected_by_name_without_reading_values(self):
        config = self.root.parent / '.gitconfig'
        marker = 'never-read-this-synthetic-value'
        invoke = local_guard.Git._invoke
        calls = []

        def observed(git, command, *args, **kwargs):
            if str(config) in command:
                calls.append(command)
            result = invoke(git, command, *args, **kwargs)
            self.assertNotIn(marker.encode(), result)
            return result

        for key in ('[remote "origin"]\nurl', '[remote "origin"]\npushURL', '[remote]\npushDefault',
                    '[branch "feature/one"]\npushRemote', '[url "other"]\npushInsteadOf'):
            config.write_text(key + ' = ' + marker + '\n')
            calls.clear()
            with self.subTest(key=key), patch.object(local_guard.Git, '_invoke', observed):
                with self.assertRaisesRegex(Unavailable, 'config'):
                    local.list_changes(self.target, current)
                self.assertEqual(len(calls), 1)
                self.assertIn('--name-only', calls[0])
