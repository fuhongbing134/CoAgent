"""REQ-022. Managed process, pipe, permission, durable receipt and writer lifecycle."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import os
import threading
from types import SimpleNamespace as NS
from unittest.mock import patch

from tests.unit import test_req020_file_permissions as fixtures
from tests.unit.test_req022_interruption import hook_commit
from workbench.adapters import member_files
from workbench.desktop import member_channel, project_access

if os.name == 'nt':
    from workbench.adapters import member_commit_windows as native


def exercise(case, text='converted', *, readback=False, before_close=None):
    ex = case.execution
    actions = [('read_file', None), ('edit_file', text)]
    if readback:
        actions.append(('read_file', None))
    requests = []
    for i, (op, value) in enumerate(actions):
        args = {'path': 'a.txt'}
        if value is not None:
            args['text'] = value
        requests.append(json.dumps(dict(jsonrpc='2.0', id=i, method='tools/call',
                                        params=dict(name=op, arguments=args))) + '\n')

    def instead_of_vendor(agent, cmd, env, root, mode, broker):
        case.assertEqual((agent, root, mode), (case.agent, case.project, 'write'))
        # Keep Grok's launch directory check. Only the file client is actually run.
        return [*broker, '--cwd', str(root)] if agent == 'grok' else broker

    with patch('workbench.desktop.member_command.restrict', instead_of_vendor), \
            case.host.command(case.run_info, [], {'env': {}}) as command:
        if case.agent == 'grok':
            case.assertEqual(command[-1], str(ex.member_grant.working_folder))
            command = command[:-2]
        ex.result = ex.process.run(command, cwd=ex.member_grant.working_folder,
                                   input=''.join(requests), timeout=15)
        if before_close:
            before_close(ex)
    return [r['status'] for r in ex.member_files]


class ChannelTests(fixtures.ProjectFixture):
    def assert_held(self):
        self.assertTrue(self.execution.member_write_uncertain)
        self.host.store.end_run()
        self.host.store.begin_run()
        reopened = project_access.ProjectAccess(self.project.parent / 'settings', self.host.profile, self.host.w)
        with self.assertRaises(project_access.MemberError), \
                reopened.writer(NS(token=NS(run_id='second'), process=None)):
            self.fail('unknown write admitted a second writer')

    def test_refusal_states_the_edit_condition_and_preserves_original(self):
        with patch.object(native, '_apis', side_effect=OSError('unavailable')):
            self.assertEqual(exercise(self), ['read', 'refused'])
        answer, status = project_access.file_outcome(self.execution, 'model says success', 'completed')
        self.assertEqual(status, 'failed')
        self.assertIn('NTFS', answer)
        self.assertIn('不能确认任务完成', answer)
        self.assertNotIn('。、', answer)
        self.assertEqual(self.file.read_bytes(), b'original')
        self.assertFalse(self.execution.member_write_uncertain)

    def test_forged_valid_collaboration_receipt_does_not_release_project(self):
        ex = fixtures.LiveToolTests.prepare_review(self, writing=True)

        def change_last(ex):
            path = ex.member_grant.temp / 'receipts' / '000002.json'
            row = json.loads(path.read_text())
            row['after'] = 'f' * 64
            path.write_text(json.dumps(row), encoding='utf-8')

        self.assertEqual(exercise(self, before_close=change_last), ['unknown'])
        self.assertEqual(project_access.file_outcome(ex, 'claimed success', 'completed')[1], 'failed')
        self.assertTrue(ex.member_file_evidence_missing)
        self.assert_held()
        self.assertEqual(self.file.read_bytes(), b'converted')

    def test_missing_last_row_is_not_success_even_if_bytes_match(self):
        def drop_last(ex):
            (ex.member_grant.temp / 'receipts' / '000002.json').unlink()

        self.assertEqual(exercise(self, before_close=drop_last), ['unknown'])
        note, status = project_access.file_outcome(self.execution, 'claimed success', 'completed')
        self.assertEqual(status, 'failed')
        self.assertIn('请核对原文件和成员退出状态，勿重复发送', note)
        self.assertIn('不能确认任务完成', note)
        self.assertFalse(hasattr(self.execution, 'member_verified_events'))
        self.assert_held()
        self.assertEqual(self.file.read_bytes(), b'converted')

    def test_tightening_waits_for_commit_and_applies_to_next_call(self):
        started = threading.Event()
        original = member_files._save
        waiting = []

        def tighten():
            started.set()
            self.set_room('read', 1)

        def publish(commit, handle):
            waiting.append(pool.submit(tighten))
            if not started.wait(5) or waiting[0].done() or self.file.read_bytes() != b'original':
                raise OSError('room change did not wait for the file action')
            return commit(handle)

        def record(path, row):
            original(path, row)
            if row.get('status') == 'edited':
                waiting[0].result(5)

        with ThreadPoolExecutor(1) as pool, hook_commit(publish), patch.object(member_files, '_save', record):
            self.assertEqual(exercise(self, readback=True), ['read', 'edited', 'refused'])
        self.assertEqual(len(waiting), 1)
        self.assertEqual(self.file.read_bytes(), b'converted')

    def test_unknown_exit_holds_the_writer(self):
        def missing_exit(ex):
            ex.result = NS(exit_evidence='unknown')

        self.assertEqual(exercise(self, before_close=missing_exit), ['read', 'edited', 'unknown'])
        self.assertEqual(project_access.file_outcome(self.execution, 'done', 'completed')[1], 'failed')
        self.assert_held()

    def test_interrupted_shutdown_holds_the_writer(self):
        serve = member_channel.serve

        @contextmanager
        def interrupted(*args):
            with serve(*args) as address:
                yield address
            raise OSError('close not confirmed')

        with patch.object(member_channel, 'serve', interrupted), self.assertRaisesRegex(OSError, 'close'):
            exercise(self)
        self.assertEqual(self.file.read_bytes(), b'converted')
        self.assert_held()

    def test_reader_cannot_accept_duplicate_keys_or_boolean_manifest(self):
        self.assertEqual(exercise(self), ['read', 'edited'])
        root = self.execution.member_grant.temp / 'receipts'
        row = root / '000002.json'
        original = row.read_text()
        row.write_text('{"status":"unknown",' + original[1:])
        self.assertRaises(ValueError, member_files.receipts, root)
        row.write_text(original)
        (root / '000000.json').write_text('{"version":true,"count":2}')
        self.assertRaises(ValueError, member_files.receipts, root)

    def test_same_name_in_an_independent_project_does_not_share_write_state(self):
        other = fixtures.ProjectFixture()
        self.addCleanup(other.doCleanups)
        with self.host.writer(NS(token=NS(run_id='first'), process=None)):
            other.setUp()
            self.assertNotEqual(other.host.profile.project_id, self.host.profile.project_id)
            self.assertEqual(exercise(other), ['read', 'edited'])
            self.assertEqual(other.file.read_bytes(), b'converted')
            self.assertEqual(self.file.read_bytes(), b'original')
        self.assertEqual(list(self.project.iterdir()), [self.file])

    def test_two_rooms_cannot_publish_twice_from_one_version(self):
        from contextlib import ExitStack, closing
        from workbench.storage import shared_rooms
        from tests.unit.test_req022_file_commit import request

        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO messages VALUES ('second')")
        shared_rooms.save(self.connect, dict(conversation_id='second', room_mode='project', room_revision=0))

        def room(name, stack):
            ex = NS(**vars(self.execution))
            ex.token, ex.process, ex.member_spec_targets = NS(run_id=name), None, ()
            run = dict(self.run_info, conversation_id=name, execution=ex)
            folder = self.project.parent / ('journal-' + name)
            folder.mkdir()
            call = stack.enter_context(member_files.journal(
                self.project, folder, 'write', self.host._authorize(run, stack)))
            self.assertEqual(request(call, 'read_file')['content'][0]['text'], 'original')
            return call, folder

        with ExitStack() as later:
            with ExitStack() as first:
                a, log_a = room('room', first)
                b, log_b = room('second', later)
                self.assertFalse(request(a, 'edit_file', text='first')['isError'])
            self.assertTrue(request(b, 'edit_file', text='stale')['isError'])
        self.assertEqual(member_files.receipts(log_a)[-1]['status'], 'edited')
        last = member_files.receipts(log_b)[-1]
        self.assertEqual((last['path'], last['status']), ('a.txt', 'refused'))
        self.assertEqual(self.file.read_bytes(), b'first')


class ManagedEdits(fixtures.ProjectFixture):
    def check_role(self, role, new):
        ex = self.execution
        if role == 'collaborator':
            fixtures.LiveToolTests.prepare_review(self, writing=True)
        self.assertEqual(exercise(self, new, readback=True), ['read', 'edited', 'read'])
        self.assertEqual((ex.result.outcome, ex.result.exit_evidence), ('completed', 'confirmed'))
        self.assertEqual(len(ex.result.stdout.splitlines()), 3)
        self.assertEqual(self.file.read_bytes(), new.encode())
        self.assertEqual(ex.member_files[1]['after'], sha256(new.encode()).hexdigest())
        self.assertEqual(ex.member_files[1]['after'], ex.member_files[2]['before'])
        self.assertEqual(list(self.project.iterdir()), [self.file])
        message, state = project_access.file_outcome(ex, 'result', 'completed')
        self.assertEqual(state, 'completed')
        self.assertIn('已修改并复读', ex.member_file_note if role == 'collaborator' else message)

    def test_ordinary(self):
        self.check_role('ordinary', '更新 ' + self.agent + '\r\n')

    def test_assigned_worker(self):
        self.check_role('collaborator', '')


class DeepSeekEdits(ManagedEdits):
    agent = 'deepseek-harness'


class GrokEdits(ManagedEdits):
    agent = 'grok'
