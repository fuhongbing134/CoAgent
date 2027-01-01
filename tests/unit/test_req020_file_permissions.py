"""D16: real Windows broker and synthetic project, roster, room and CLI requests."""
from contextlib import ExitStack, closing, contextmanager, nullcontext
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3
import sys
import threading
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

from workbench.adapters import member_files
from workbench.collaboration import member_scope
from workbench.desktop import project_access as access
from workbench.execution.execution_runtime import Execution
from workbench.execution.managed_process import ManagedProcess
from workbench.storage import shared_rooms


class TaskFileTests(unittest.TestCase):
    def test_writable_scope_reminds_agent_to_clarify_ambiguous_changes(self):
        execution = NS(member_files_mode='write', member_role='ordinary', member_scope=('codex',),
                       member_audience=NS(on_demand=True))
        prompt = access.file_instruction(execution)
        self.assertIn('替换范围或新内容有歧义', prompt)
        self.assertIn('不能猜测后写入', prompt)
        execution.member_files_mode = 'read'
        self.assertNotIn('edit_file', access.file_instruction(execution))

    def test_intersect_role_assignment_and_ceiling(self):
        team = member_scope.Scope('v', ('codex', 'grok'), ('a', 'b'), 'write', 'project', 1)
        single = member_scope.Scope('v', ('codex',), ('a',), 'write', 'project', 1)
        readonly = member_scope.Scope('v', ('codex',), ('a',), 'read', 'read', 1)
        self.assertEqual(access.task_access(team, 'codex', 'ordinary', NS())[0], 'read')
        self.assertEqual(access.task_access(single, 'codex', 'ordinary', NS())[0], 'write')
        self.assertEqual(access.task_access(team, 'codex', 'collaborator', NS())[0], 'read')
        ctx = NS(member_file_targets=(r'docs\a.md',), member_read_targets=('b.txt',))
        for role in ('entry', 'owner', 'final'):
            self.assertEqual(access.task_access(team, 'codex', role, ctx), ('none', (), ()))
        self.assertEqual(access.task_access(team, 'codex', 'collaborator', ctx),
                         ('write', ('docs/a.md',), ('b.txt',)))
        with self.assertRaises(access.MemberError):
            access.task_access(readonly, 'codex', 'collaborator', ctx)
        for paths in (['a.txt', 'A.txt'], ['../a.txt'], ['/bad'], 'bad'):
            with self.assertRaises(ValueError):
                member_files.checked_targets(paths)

    def test_optional_tools_and_missing_planned_results(self):
        execution = NS(member_role='ordinary', member_files_mode='write',
                       member_audience=NS(on_demand=True), member_files=[],
                       member_file_targets=(), member_read_targets=())

        def result():
            return access.file_outcome(execution, 'answer', 'completed')

        self.assertEqual(result(), ('answer', 'completed'))
        execution.member_files = None
        self.assertEqual(result()[1], 'failed')
        execution.member_files = [dict(status='read', path='a')]
        self.assertEqual(result()[1], 'completed')
        self.assertNotIn('回退', result()[0])
        execution.member_role = 'collaborator'
        execution.member_file_targets = ('a',)
        self.assertEqual(result()[1], 'failed')
        execution.member_files.append(dict(status='edited', path='b'))
        self.assertEqual(result()[1], 'failed')
        execution.member_files[-1].update(status='unchanged', path='a')
        self.assertEqual(result(), ('answer', 'completed'))
        self.assertIn('未写入', execution.member_file_note)
        execution.member_read_targets = ('missing',)
        self.assertEqual(result()[1], 'failed')


@unittest.skipUnless(os.name == 'nt', 'Windows desktop only')
class ProjectFixture(unittest.TestCase):
    agent = 'codex'
    mode = 'project'

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        base = Path(stack.enter_context(TemporaryDirectory())).resolve()
        self.project = base / 'project'
        self.project.mkdir()
        self.file = self.project / 'a.txt'
        self.file.write_bytes(b'original')
        db_path = base / 'sample.db'
        self.connect = lambda timeout=1: sqlite3.connect(db_path, timeout=timeout)
        with closing(self.connect()) as db, db:
            db.execute('CREATE TABLE messages(conversation_id TEXT)')
            db.execute('CREATE TABLE workbench_messages(conversation_id TEXT)')
            db.execute("INSERT INTO messages VALUES ('room')")
        profile = NS(project=self.project, project_id=access.identity(self.project),
                     database=db_path, database_id=access.identity(db_path))
        self.host = host = access.ProjectAccess(base / 'settings', profile, NS(connect_workbench=self.connect))
        host.store.begin_run()
        stack.callback(host.store.end_run)
        stack.enter_context(patch.object(shared_rooms, '_binding', host.store.binding))
        self.set_room(self.mode, 0)
        host.store._account('c'*32).mkdir(parents=True)
        host.store._store(self.agent, dict(command=sys.executable, stamp='a'*64, generation=None,
                          verified=True, account='c'*32, files='none', collaboration=False, managed=False),
                          host.store._run, expected=host.store.policy().revision)
        host.store.publish_approved(
            agent=self.agent, files='write', collaboration=True, approval=host.store.approval(self.agent),
            expected=host.store.policy().revision, before_grant=host._suspend_dispatch)
        snapshot = host.store.snapshot()
        host.rows = snapshot['members']
        host.w.DESKTOP_MEMBERS = dict(revision=host._version(snapshot), files={self.agent: 'write'},
            generations={self.agent: host.rows[self.agent]['generation']}, members=[self.agent],
            project_files='write', project_specs=True)
        audience = member_scope.scope(host.w.DESKTOP_MEMBERS, (self.agent,), host._version(snapshot),
                                      room_mode=self.mode, room_revision=1)
        grant = access.Grant(host, self.agent, audience.revision, host.rows[self.agent], base, 1)
        grant.working_folder.mkdir(parents=True)
        grant.expected = {}
        self.execution = NS(process=ManagedProcess(), member_grant=grant, session_configuration=grant,
            member_role='ordinary', member_audience=audience, member_files_mode='write',
            working_directory=self.project, member_file_targets=(), member_read_targets=(),
            _stop_requested=lambda: False, effect_gate=threading.Lock(), result=None, token=NS(run_id='synthetic'),
            tracker=NS(collaboration_file_guard=lambda token: nullcontext()))
        self.run_info = dict(agent_id=self.agent, execution=self.execution, conversation_id='room')

    def set_room(self, mode, revision):
        shared_rooms.save(self.connect, dict(conversation_id='room', room_mode=mode, room_revision=revision))


class LiveToolTests(ProjectFixture):
    def exercise(self, actions, after_read=None):
        execution = self.execution
        requests = [dict(jsonrpc='2.0', id=i, method='tools/call',
                         params=dict(name=op, arguments=dict(path=path, **({'text': text} if text else {}))))
                    for i, (op, path, text) in enumerate(actions)]
        save = member_files._save

        def record(path, row):
            save(path, row)
            if after_read and row.get('status') == 'read':
                after_read()

        # Substitute only the vendor command, leaving process ownership, pipe,
        # broker, receipt verification, locking and on-disk room state intact.
        with patch('workbench.desktop.member_command.restrict',
                   side_effect=lambda agent, cmd, env, project, mode, broker: broker), \
                patch.object(member_files, '_save', record), \
                self.host.command(self.run_info, [], {'env': {}}) as command:
            execution.result = execution.process.run(command, cwd=self.project,
                input=''.join(json.dumps(req) + '\n' for req in requests), timeout=10)
        self.assertEqual(execution.result.outcome, 'completed', execution.result.stderr)
        self.assertEqual(execution.result.exit_evidence, 'confirmed')
        self.assertEqual(len(execution.result.stdout.splitlines()), len(actions))
        return [row['status'] for row in execution.member_files]

    def test_read_then_modify_then_repeat(self):
        statuses = self.exercise([('read_file','a.txt',None), ('edit_file','a.txt','changed'),
                                  ('read_file','a.txt',None), ('edit_file','a.txt','second')])
        self.assertEqual(statuses, ['read', 'edited', 'read', 'refused'])
        self.assertEqual(self.file.read_bytes(), b'changed')
        text, status = access.file_outcome(self.execution, 'done', 'completed')
        self.assertIn('已修改并复读', text)
        self.assertIn('未自动回退', text)
        self.assertEqual(status, 'failed')

    def test_room_tightened_then_relaxed_during_same_process(self):
        def change():
            self.set_room('read', 1)
            self.set_room('project', 2)
        self.assertEqual(self.exercise([('read_file','a.txt',None), ('edit_file','a.txt','bad')], change),
                         ['read','refused'])
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_project_revoke_during_same_process(self):
        def change():
            self.host.store.set_policy('none', False, expected=self.host.store.policy().revision)
        self.assertEqual(self.exercise([('read_file','a.txt',None), ('read_file','a.txt',None)], change),
                         ['read','refused'])

    def test_disable_while_pinned_stops_next_read_and_write_but_retains_receipt(self):
        ui = access.MemberStore(self.project.parent / 'settings', self.host.profile)

        def disable():
            ui.disable('codex', busy=lambda _: True)

        with self.host.store._lock('codex'):
            statuses = self.exercise([('read_file', 'a.txt', None), ('edit_file', 'a.txt', 'bad'),
                                      ('read_file', 'a.txt', None)], disable)
        self.assertEqual(statuses, ['read', 'refused', 'refused'])
        self.assertEqual(self.file.read_bytes(), b'original')
        self.assertEqual(self.host.store.snapshot()['members'], {})
        self.assertEqual(access.file_outcome(self.execution, 'ok', 'completed')[1], 'failed')

    def launch_suspended(self, *, before=None, arbitrate=None):
        # Exercise the real suspended process and project/room grants. Isolate
        # the vendor, job database and tracker behind this synthetic invocation.
        tracker = MagicMock()
        tracker.resume_guard.return_value = nullcontext(arbitrate)
        tracker.stop_requested.return_value = False
        tracker.termination_guard.return_value = nullcontext()
        run = Execution.__new__(Execution)
        run.__dict__.update(vars(self.execution))
        run.__dict__.update(agent_id='codex', member_files_mode='none', tracker=tracker,
            member_role='collaborator' if arbitrate is not None else 'ordinary',
            lock=threading.RLock(), process=None, cancelled=threading.Event(), session_claim=None,
            arbitration=arbitrate is not None, parallel_launch_gate=None, adapter_blocked=False,
            dispatch_error=None, planning_entry=False, entry_output=None, c02_hide_preview=False)
        self.run_info['execution'] = run
        command = [sys.executable, '-I', '-B', '-c', "print('executed')"]
        stages = []

        def observe(stage, process):
            stages.append(stage)
            if stage == 'before_resume' and before:
                before()
                stages.append('change_applied')

        opts = {'env': {}}
        with (self.host.store._lock('codex'),
              patch('workbench.desktop.member_command.restrict', return_value=command),
              self.host.command(self.run_info, [], opts) as cmd):
            result = run.launch(cmd, snapshot={}, timeout=10, on_stage=observe, **opts)
        self.assertIn('before_resume', stages)
        if before:
            self.assertIn('change_applied', stages)
        self.assertEqual(result.exit_evidence, 'confirmed')
        self.assertIsNone(run.member_resume_gate)
        return result, tracker, stages

    def test_native_resume_checks_membership_after_creation(self):
        result, _, stages = self.launch_suspended(before=lambda: self.host.store.disable('codex'))
        self.assertEqual((result.outcome, result.stdout), ('failed', b''))
        self.assertNotIn('after_resume', stages)
        self.assertEqual(self.host.store.snapshot()['members'], {})

    def test_collaboration_resume_checks_room_before_arbitrating(self):
        result, tracker, stages = self.launch_suspended(before=lambda: self.set_room('none', 1), arbitrate=True)
        self.assertEqual((result.outcome, result.stdout), ('failed', b''))
        self.assertNotIn('after_resume', stages)
        tracker.resume_guard.assert_not_called()
        tracker.termination_guard.assert_called_once()

    def test_collaboration_resume_preserves_job_stop(self):
        result, tracker, stages = self.launch_suspended(arbitrate=False)
        tracker.resume_guard.assert_called_once()
        self.assertNotIn('after_resume', stages)
        self.assertEqual((result.outcome, result.stdout), ('cancelled', b''))

    def test_current_collaboration_can_resume_once(self):
        result, tracker, stages = self.launch_suspended(arbitrate=True)
        tracker.resume_guard.assert_called_once()
        self.assertEqual(stages.count('after_resume'), 1)
        self.assertEqual((result.outcome, result.stdout.strip()), ('completed', b'executed'))

    def test_missing_launch_permission_or_external_guard_is_rejected(self):
        run = Execution.__new__(Execution)
        run.member_grant = self.execution.member_grant
        self.assertRaisesRegex(ValueError, 'current launch approval', run.launch, [], snapshot={})
        run.member_resume_gate = nullcontext
        self.assertRaisesRegex(ValueError, 'current launch approval', run.launch, [], snapshot={},
                               resume_guard=nullcontext)

    def test_stop_before_first_write_does_not_claim_the_project(self):
        stopped = threading.Event()
        self.execution._stop_requested = stopped.is_set
        with patch.object(access, 'installation_gate', wraps=access.installation_gate) as gate:
            statuses = self.exercise([('read_file', 'a.txt', None),
                                      ('edit_file', 'a.txt', 'late')], stopped.set)
            gate.assert_not_called()
        self.assertEqual(statuses, ['read', 'refused'])
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_stop_during_project_claim_is_rechecked_before_edit(self):
        stopped = threading.Event()
        self.execution._stop_requested = stopped.is_set
        gate = access.installation_gate

        @contextmanager
        def cancel_after_claim(project):
            with gate(project):
                stopped.set()
                yield

        with patch.object(access, 'installation_gate', cancel_after_claim):
            statuses = self.exercise([('read_file', 'a.txt', None),
                                      ('edit_file', 'a.txt', 'late')])
        self.assertTrue(stopped.is_set())
        self.assertEqual(statuses, ['read', 'refused'])
        self.assertEqual(self.file.read_bytes(), b'original')
        # The client exited with confirmed evidence. A later run can claim.
        locks = self.host.store.root.parents[1] / 'writers'
        with self.host.writer(NS(token=NS(run_id='next'), process=None)):
            self.assertEqual([p.read_text('ascii') for p in locks.iterdir()], ['next'])
        self.assertEqual(list(locks.iterdir()), [])

    def test_write_marker_with_unknown_exit_survives_reopen(self):
        self.execution.result = NS(exit_evidence='unknown')
        with self.host.writer(self.execution):
            self.file.write_bytes(b'uncertain')
        self.host.store.end_run()
        self.host.store.begin_run()
        reopened = access.ProjectAccess(self.project.parent / 'settings', self.host.profile, self.host.w)
        with self.assertRaises(access.MemberError), reopened.writer(NS(token=NS(run_id='later'), process=None)):
            self.fail('unknown exit cannot release a previous writer')
        self.assertEqual(self.file.read_bytes(), b'uncertain')
        self.assertEqual(reopened.store.snapshot()['members'], {})

    def prepare_review(self, role='collaborator', *, writing=False):
        ex = self.execution
        ex.member_role = role
        ex.spec_invocation = ('job', 'call', 'task', 'scope')
        ex.receipt_trace = dict(finals=None)
        ex.receipt_marker = 'current'
        ex.project_spec_fact = {}
        context = NS(member_file_targets=('a.txt',) if writing else (),
                     member_read_targets=() if writing else ('a.txt',))
        ex.member_files_mode, ex.member_file_targets, ex.member_read_targets = access.task_access(
            ex.member_audience, self.agent, role, context)
        return ex

    def test_read_worker_can_offer_a_draft_after_file_checks(self):
        from workbench.collaboration import review_results
        ex = self.prepare_review()
        self.assertEqual(ex.member_files_mode, 'read')
        self.assertEqual(self.exercise([('read_file', 'a.txt', None)]), ['read'])
        self.assertEqual(ex.review_authority.role, 'collaborator')
        ex.receipt_trace['finals'] = 1
        text, status = access.file_outcome(ex, 'original', 'completed')
        self.assertEqual(status, 'completed')
        self.assertEqual(review_results.adapt(ex, text), review_results.WAIT)
        self.assertEqual(ex.review_claim.body, 'original')
        self.assertIs(ex.review_claim.authority, ex.review_authority)

    def test_successful_write_still_requires_the_original_handoff(self):
        from workbench.collaboration import review_results
        ex = self.prepare_review(writing=True)
        self.assertEqual(ex.member_files_mode, 'write')
        self.assertEqual(self.exercise([('read_file', 'a.txt', None),
                                        ('edit_file', 'a.txt', 'different')]), ['read', 'edited'])
        self.assertEqual(self.file.read_bytes(), b'different')
        self.assertEqual(ex.review_authority.role, 'collaborator')
        ex.receipt_trace['finals'] = 1
        text, status = access.file_outcome(ex, 'different', 'completed')
        self.assertEqual(status, 'completed')
        self.assertEqual(review_results.adapt(ex, text), 'different')
        self.assertFalse(hasattr(ex, 'review_claim'))

    def test_missing_receipt_stops_before_draft_adaptation(self):
        import web_chat as web
        ex = self.prepare_review()
        with patch.object(member_files, 'receipts', side_effect=ValueError('missing journal')):
            self.assertEqual(self.exercise([('read_file', 'a.txt', None)]), ['unknown'])
        self.assertTrue(ex.member_write_uncertain)
        ex.receipt_trace['finals'] = 1
        with patch.object(web, 'DESKTOP_ACCESS', self.host), patch.object(
                web, 'active_run', return_value=self.run_info), patch.object(
                web.dispatch, 'worker_reply') as deliver, patch(
                'workbench.collaboration.review_results.adapt') as adapt:
            web.worker_reply(1, 'original', 'completed')
        adapt.assert_not_called()
        self.assertEqual(deliver.call_count, 1)
        self.assertEqual(deliver.call_args.args[2], 'failed')
        self.assertFalse(hasattr(ex, 'review_claim'))

    def test_review_owner_has_no_worker_grant(self):
        from workbench.collaboration import review_results
        ex = self.prepare_review('owner')
        ex.review_items = (dict(task_id='task'),)
        with patch('workbench.desktop.member_command.restrict', return_value=[sys.executable, '-B', '-c', 'pass']), \
                self.host.command(self.run_info, [], {'env': {}}):
            self.assertEqual(ex.review_claim.authority.role, 'owner')
            self.assertEqual(ex.review_claim.ids, ('task',))
            self.assertFalse(hasattr(ex, 'review_authority'))
            self.assertEqual(review_results.adapt(ex, 'summary'), 'summary')
            self.assertEqual(ex.review_claim.kind, 'owner')

    def test_wrong_write_target(self):
        self.execution.member_role = 'collaborator'
        self.execution.member_file_targets = ('wanted.txt',)
        self.execution.member_read_targets = ('wrong.txt',)
        self.assertEqual(self.exercise([('create_file','wrong.txt','no')]), ['refused'])
        self.assertFalse((self.project / 'wrong.txt').exists())

    def test_explicit_file_assignment_limits_read_including_baseline(self):
        self.execution.member_role = 'collaborator'
        self.execution.member_file_targets = ('a.txt',)
        (self.project / 'other.txt').write_bytes(b'other')
        self.assertEqual(self.exercise([('read_file', 'a.txt', None), ('read_file', 'other.txt', None)]),
                         ['read', 'refused'])

    def test_planner_reads_only_authorized_specs_and_not_as_business_evidence(self):
        rule = self.project / 'specs' / 'contract.md'
        rule.parent.mkdir()
        rule.write_bytes(b'rule')
        self.execution.member_role = 'owner'
        self.execution.project_spec_paths = ('specs/contract.md',)
        self.assertEqual(self.exercise([('read_file','specs/contract.md',None),
                                        ('read_file','a.txt',None)]), ['refused'])
        self.assertEqual(self.execution.project_spec_reads, (('specs/contract.md', sha256(b'rule').hexdigest()),))

    def test_no_write_lock_for_chat(self):
        with self.host.writer(NS(token=NS(run_id='other'), process=None)):
            self.assertEqual(self.exercise([]), [])

    def test_concurrent_room_writer_blocks_only_writes(self):
        with self.host.writer(NS(token=NS(run_id='other'), process=None)):
            self.assertEqual(self.exercise([('read_file', 'a.txt', None), ('edit_file', 'a.txt', 'bad')]),
                             ['read', 'refused'])
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_lazy_client_never_starts_file_frontend(self):
        execution = self.execution
        with patch('workbench.desktop.member_command.restrict', return_value=[sys.executable, '-B', '-c', 'pass']), \
                self.host.command(self.run_info, [], {'env': {}}) as command:
            execution.result = execution.process.run(command, cwd=self.project, timeout=10)
        self.assertEqual(execution.result.exit_evidence, 'confirmed')
        self.assertEqual(execution.member_files, [])
        self.assertEqual(access.file_outcome(execution, 'answer', 'completed'), ('answer', 'completed'))

    def test_missing_receipts_after_write_never_confirms_completion_or_releases_writer(self):
        with patch.object(member_files, 'receipts', side_effect=ValueError):
            self.assertEqual(self.exercise([('create_file', 'new.txt', 'saved')]), ['unknown'])
        self.assertEqual((self.project / 'new.txt').read_bytes(), b'saved')
        self.assertEqual(access.file_outcome(self.execution, 'answer', 'completed')[1], 'failed')
        with self.assertRaises(access.MemberError), self.host.writer(NS(token=NS(run_id='other'), process=None)):
            self.fail('unknown write must hold the project marker')

    def test_idle_client_close_after_handshake_has_known_zero_receipts(self):
        from multiprocessing.connection import PipeConnection
        with patch.object(PipeConnection, 'poll', side_effect=BrokenPipeError):
            self.assertEqual(self.exercise([]), [])


class ResultToolTests(ProjectFixture):
    agent = 'deepseek-harness'
    mode = 'read'

    def test_single_reader_plan_rejects_another_member_in_each_position(self):
        from workbench.collaboration import result_slot

        contract = result_slot.Contract(self.agent, 'entry', 'a.txt')
        ex = self.execution
        ex.member_role = 'entry'
        ex.member_registry = ex.member_audience.registry()
        ex.spec_invocation = ('job', 'entry', None, 'plan')
        ex.member_read_targets = ex.member_file_targets = ()
        ex.cancelled = threading.Event()
        for field in (None, 'owner_id', 'final_responder_id', 'agent_id'):
            with self.subTest(field=field):
                task = dict(agent_id=self.agent, task_id='t1', depends_on=[],
                            instruction='读取全文\n本次读取：["a.txt"]')
                plan = dict(owner_id=self.agent, final_responder_id=self.agent, tasks=[task])
                data = dict(reply='分工', protocol_version=1, questions=[], status='continue_work',
                            handoff=dict.fromkeys(result_slot.HANDOFF_FIELDS, '核对'), plan=plan)
                if field is not None:
                    target = task if field == 'agent_id' else plan
                    target[field] = 'codex'
                slot = result_slot.Slot(ex, contract, None)
                slot.authorize = nullcontext
                source = dict(raw=json.dumps(data), session='s', call='c')
                response = slot.call(dict(name=result_slot.TOOL, arguments=data, source=source))
                self.assertEqual(response['isError'], field is not None)
                if field is None:
                    self.assertIn('读取全文', slot.stage)
                else:
                    self.assertIsNone(slot.stage)
                    self.assertNotIn('workbench_ack', response)

    def test_selection_checks_current_audience_and_persisted_owner_review(self):
        from dataclasses import replace
        from workbench.desktop import result_trial

        scope = self.execution.member_audience
        ex = NS(member_role='entry', member_audience=scope, project_spec_fact={'rules': {}})
        self.assertTrue(result_trial.eligible(ex, self.agent))
        for change in (dict(members=(self.agent, 'codex'), generations=('a', 'b')),
                       dict(room_mode='project'), dict(files_mode='none')):
            with self.subTest(change=change):
                ex.member_audience = replace(scope, **change)
                self.assertFalse(result_trial.eligible(ex, self.agent))
        ex.member_audience = scope
        for fact in ({'rules': {'r': {'path': 'a.md'}}}, {'rules': {}, 'precheck': True}):
            with self.subTest(fact=fact):
                ex.project_spec_fact = fact
                self.assertFalse(result_trial.eligible(ex, self.agent))

    def submit(self, *, bad_seal=False, conflict=None):
        from dataclasses import replace
        from workbench.adapters.web_backends import run_deepseek_harness
        from workbench.execution.execution_tracking import SessionValidation
        from workbench.collaboration import result_slot
        from workbench.desktop import result_trial

        ex = self.execution
        ex.member_role = 'collaborator'
        ex.member_files_mode = 'read'
        ex.member_read_targets = ('a.txt',)
        ex.member_scope = (self.agent,)
        ex.member_registry = ex.member_audience.registry()
        ex.spec_invocation = ('job', 'call', 'task', 'read')
        ex.project_spec_fact = {'rules': {}}
        ex.cancelled = threading.Event()
        self.assertTrue(result_trial.eligible(ex, self.agent))
        contract = result_slot.Contract(self.agent, ex.member_role, 'a.txt')
        prompt = 'work\n完整材料：{}'
        result_trial.attach(ex, contract, prompt, prompt, 'request')
        calls = [('read_file', dict(path='a.txt')), (result_slot.TOOL, dict(
            reply='original，8 个字符', protocol_version=1, status='completed',
            questions=[], handoff=dict.fromkeys(result_slot.HANDOFF_FIELDS, 'checked')))]
        requests = [dict(jsonrpc='2.0', id=0, method='tools/list')]
        for i, (name, arguments) in enumerate(calls, 1):
            source = dict(session='s', call=str(i), raw=json.dumps(arguments))
            requests.append(dict(jsonrpc='2.0', id=i, method='tools/call',
                                 params=dict(name=name, arguments=arguments, source=source)))

        # Only the vendor is simulated. Obtain real acknowledgements from our stdio broker.
        opts = {'env': {}}
        with patch('workbench.desktop.member_command.restrict',
                   side_effect=lambda agent, cmd, env, project, mode, broker, **kw: broker), \
                self.host.command(self.run_info, [], opts) as command:
            self.assertTrue(opts['private_output'])
            ex.result = ex.process.run(command, cwd=opts['cwd'],
                input=''.join(json.dumps(req) + '\n' for req in requests), timeout=10)
        self.assertEqual(ex.result.exit_evidence, 'confirmed')
        self.assertEqual(ex.result.returncode, 0, ex.result.stderr)
        body = [json.loads(line)['result'] for line in ex.result.stdout.splitlines()]
        self.assertEqual(len(body), 3)
        self.assertEqual([tool['name'] for tool in body[0]['tools']], ['read_file', result_slot.TOOL])
        self.assertTrue(body[1]['content'][0]['text'].endswith('\noriginal'))
        self.assertEqual([row['status'] for row in ex.member_files], ['read'])
        self.assertEqual(self.file.read_bytes(), b'original')
        self.assertIsNone(ex.c_slot.failure)
        events = [dict(type='session', sessionId='s')]
        for i, (name, _) in enumerate(calls, 1):
            events.extend([dict(type='tool_call', callId=str(i), tool=name),
                           dict(type='coagent.ack', callId=str(i), ack=body[i]['workbench_ack']),
                           dict(type='tool_result', callId=str(i), status='completed')])
        seal = body[1 if bad_seal else 2]['workbench_ack']
        events.extend([dict(type='coagent.seal', sessionId='s', ack=seal),
                       dict(type='final', sessionId='s', reason=dict(kind='completed'))])
        if conflict == 'turn':
            events.insert(-1, dict(type='status', phase='turn_end', reason=dict(kind='failed')))
        elif conflict == 'turn_number':
            events.insert(1, dict(type='status', phase='turn_start', turn=1))
            events.insert(-1, dict(type='status', phase='turn_end', turn=2, reason=dict(kind='completed')))
        elif conflict == 'session':
            events[-1]['session_id'] = 'different'
        elif conflict == 'error':
            events[-1]['isError'] = True
        else:
            events.insert(-1, dict(type='status', phase='turn_end', reason=dict(kind='completed')))
        events[-1]['text'] = 'PRIVATE_POSTSCRIPT'
        stdout = '\n'.join(json.dumps(event) for event in events)
        ex.result = replace(ex.result, stdout=stdout.encode())
        ex.session_claim = object()
        Execution._remember_session(ex, SessionValidation('verified', 's', True, ('s',)))
        runner = MagicMock(return_value=NS(returncode=0, stderr='', stdout=stdout))
        text, status = run_deepseek_harness(
            'room', prompt, 1, 2, AGENT_DEEPSEEK_TIMEOUT_SECONDS=5,
            DSH_AUTH_PATCH=Path(__file__), DSH_PROFILE='headless', DSH_SESSION_KEY='fixture',
            active_run=lambda _: self.run_info, build_agent_prompt=lambda *a: prompt,
            is_run_cancelled=lambda _: False, prepare_execution_session=lambda *a: None,
            resolve_dsh_command=lambda: 'fixture-dsh.exe', run_managed_process=runner,
            save_agent_session_id=lambda *a: None, touch_agent_last_seen=lambda *a: None,
            worker_reply=lambda message, body, state: (body, state))
        runner.assert_called_once()
        self.assertNotIn('PRIVATE_POSTSCRIPT', text)
        self.assertEqual(status, 'failed' if conflict else 'completed', text)
        self.assertEqual(ex.session_validation.normal_completion, not conflict)
        self.assertEqual(ex.receipt_trace['finals'], -1 if conflict else 1)
        return ex

    def check_withheld(self, fault):
        ex = self.submit(conflict=fault)
        self.assertFalse(ex.c_slot.order.confirmed)
        self.assertIsNone(ex.c_slot.consume())
        self.assertNotIn('read_summary', ex.project_spec_fact)
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_failed_turn_before_terminal_with_valid_ack(self):
        self.check_withheld('turn')

    def test_conflicting_turn_number_after_valid_seal(self):
        self.check_withheld('turn_number')

    def test_conflicting_identity_after_valid_seal(self):
        self.check_withheld('session')

    def test_explicit_failure_after_valid_seal(self):
        self.check_withheld('error')

    def reply(self):
        import web_chat

        with patch.object(web_chat, 'DESKTOP_ACCESS', self.host), \
                patch.object(web_chat, 'active_run', return_value=self.run_info), \
                patch.object(web_chat.dispatch, 'worker_reply') as received:
            web_chat.worker_reply(1, 'not the result', 'completed')
        received.assert_called_once()
        return received.call_args.args[1]

    def test_real_broker_binds_one_read_to_one_worker_handoff(self):
        ex = self.submit()
        self.assertTrue(self.reply().startswith('original，8 个字符\n'))
        self.assertEqual(ex.project_spec_fact['read_summary'], dict(
            characters=8, ending='无', digest=sha256(b'original').hexdigest()))
        self.assertIsNone(ex.c_slot.consume())

    def test_room_change_before_release_withholds_staged_result(self):
        ex = self.submit()
        self.assertTrue(ex.c_slot.order.confirmed)
        self.set_room('none', 1)
        self.assertEqual(self.reply(), '本轮结果未被接收。')
        self.assertNotIn('read_summary', ex.project_spec_fact)

    def test_wrong_ack_on_last_event_withholds_staged_result(self):
        ex = self.submit(bad_seal=True)
        self.assertEqual(ex.c_slot.failure, 'terminal_order')
        self.assertEqual(self.reply(), '本轮结果未被接收。')
        self.assertNotIn('read_summary', ex.project_spec_fact)
