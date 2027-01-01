"""D22. Desktop controls, native grants, temporary ledger and HTTP admission.

No listener, vendor program or credentials. Only the control stream and
the final message thread are replaced, retaining real service decisions.
"""
from contextlib import closing
import io
import json
import os
from queue import Queue
import sys
from threading import Event, Lock, Thread
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from uuid import uuid4

from tests.unit import test_req020_members as fixture
from workbench.desktop import child, member_auth, member_ui
from workbench.desktop.controller import Controller
from workbench.desktop.existing import identity
from workbench.desktop.members import MemberStore, MemberError
from workbench.desktop.project_access import ProjectAccess
from workbench.desktop.workspace import Workspace
from workbench.execution.execution_tracking import ExecutionTracker
from workbench.storage import shared_rooms


web = fixture.web


@unittest.skipUnless(os.name == 'nt', 'Desktop publication uses Windows file mappings')
class MemberControlTests(unittest.TestCase):
    register = fixture.SharedTests.register
    submit = fixture.SharedTests.submit

    def setUp(self):
        fixture.SharedTests.setUp(self, register_dsh=False)
        project = self.path.parent / 'project'
        project.mkdir()
        self.profile = NS(project=project, project_id=identity(project), database=self.path,
                          database_id=identity(self.path), origin='managed')
        self.directory = project.parent / 'settings'
        for name, value in (('DESKTOP_ACCESS', None), ('SESSION_CONFIGURATION_RESOLVER', None),
                            ('SERVICE_DATABASE_IDENTITY', self.profile.database_id),
                            ('SERVICE_INSTANCE_ID', 'instance-1'), ('ACTIVE_RUNS', self.h.ACTIVE_RUNS),
                            ('DOCS_SERVICE', None)):
            self.stack.enter_context(patch.object(web, name, value))
        self.stack.enter_context(patch.object(shared_rooms, '_binding', ''))
        self.host = ProjectAccess(self.directory, self.profile, web)
        self.host.begin()
        self.stack.callback(lambda: self.host.end())
        self.ui = MemberStore(self.directory, self.profile)
        for agent in ('codex', 'grok'):
            self.logged_in(agent)
            self.host.store.publish_approved(
                agent=agent, files='write', collaboration=True, approval=self.ui.approval(agent),
                expected=self.ui.policy().revision, before_grant=self.host._suspend_dispatch)
        self.host.refresh()

    def control(self):
        """Connect the original control loop using an in-memory stream."""
        requests = Queue()
        owner = Controller(self.profile)
        owner.process = NS(pid=5, stdin=NS(write=requests.put, flush=lambda: None))
        owner.instance = web.SERVICE_INSTANCE_ID
        owner.open_requested = True
        desktop = child.Desktop()
        desktop.access = self.host
        server = NS(socket=NS(share=lambda pid: b''), server_port=1,
                    serve_forever=lambda **_: None, shutdown=lambda: None)

        def send(kind, **values):
            packet = dict(kind=kind, version=1, token=owner.token, pid=5, **values)
            owner.events.put(json.dumps(packet).encode())

        self.stack.enter_context(patch('sys.stdin', iter(requests.get, None)))
        self.stack.enter_context(patch('workbench.desktop.events.EventSource', return_value=None))
        self.stack.enter_context(patch('workbench.desktop.diagnostics.service_candidates', return_value={}))
        self.stack.enter_context(patch.object(web, 'stop_all_active_runs'))
        worker = Thread(target=child.control, args=(web, server, desktop, send, owner.token, 1), daemon=True)
        worker.start()

        def finish():
            requests.put(None)
            worker.join(5)
            self.assertFalse(worker.is_alive())

        self.stack.callback(finish)
        owner._receive('ready', timeout=5)
        self.thread.reset_mock()
        return owner

    def member_menu(self, owner):
        # Use the native menu's actual store, busy and notification callbacks.
        form = NS(IsDisposed=False, Enabled=True, Visible=True)
        session = NS(owner=owner, directory=self.directory, done=Event(), closing=Lock(),
                     window=NS(native=form), navigation=NS(origin='fixture'))
        with patch.object(member_ui, 'show_members') as dialog, patch.object(Workspace, 'message'):
            Workspace(session).handle('members')
        dialog.assert_called_once()
        self.ui = dialog.call_args.args[1]
        return dialog.call_args.kwargs['busy'], dialog.call_args.kwargs['changed']

    def retain(self, agent='codex'):
        tracker = ExecutionTracker(self.path)
        token = tracker.begin_run(agent_id=agent, conversation_id='other-room', source_kind='workbench',
                                  instance_id=web.SERVICE_INSTANCE_ID, config_snapshot={})
        tracker.mark_running(token)
        tracker.finish_run(token, outcome='failed', exit_evidence='unknown')
        self.assert_retained(agent)

    def assert_retained(self, agent):
        with closing(web.connect_workbench()) as db:
            row = db.execute("SELECT state,owner_run_id FROM execution_domains WHERE agent_id=?",
                             (agent,)).fetchone()
        self.assertEqual(row[0], 'quiescing')
        self.assertIsNotNone(row[1])

    def logged_in(self, agent):
        row = dict(command=sys.executable, stamp='f'*64, managed=False, verified=True,
                   generation=None, account=uuid4().hex, files='none', collaboration=False)
        self.ui._account(row['account']).mkdir(parents=True)
        self.ui._store(agent, row, self.host.store._run, expected=self.ui.policy().revision)

    def legacy(self):
        self.host.end()
        self.profile.origin = 'existing'
        self.directory = self.path.parent / 'legacy'
        web.DESKTOP_ACCESS = web.DESKTOP_MEMBERS = web.SESSION_CONFIGURATION_RESOLVER = None
        self.host = ProjectAccess(self.directory, self.profile, web)
        self.host.begin()
        self.ui = MemberStore(self.directory, self.profile)
        self.logged_in('grok')
        self.assertTrue(self.ui.preset_only())
        self.assertIsNone(web.DESKTOP_MEMBERS)

    def activate(self, agent, check, stop=lambda: False):
        policy = self.ui.policy()
        with patch.object(self.ui, '_program'):
            self.ui.enable(agent, files=policy.files, collaboration=policy.collaboration, busy=check,
                           expected=policy.revision, approval=self.ui.approval(agent), stop=stop)

    def test_legacy_busy_first_enable_does_not_change_authority(self):
        self.legacy()
        self.retain()
        owner = self.control()
        check, _ = self.member_menu(owner)
        before = self.ui.state.read_bytes()
        with self.assertRaises(MemberError):
            self.activate('grok', check)
        self.assertEqual(self.ui.state.read_bytes(), before)
        self.assertTrue(self.ui.preset_only())
        self.assertIsNone(web.DESKTOP_MEMBERS)
        self.assert_retained('codex')

    def test_legacy_became_busy_after_identity_check(self):
        self.legacy()
        check, _ = self.member_menu(self.control())

        def work_arrived():
            self.h.ACTIVE_RUNS[55] = dict(agent_id='codex', conversation_id='other-room')
            return False

        with self.assertRaises(MemberError):
            self.activate('grok', check, work_arrived)
        self.assertTrue(self.ui.preset_only())
        self.assertIsNone(web.DESKTOP_MEMBERS)

    def test_legacy_first_enable_blocks_old_request_before_publication_and_after_revoke(self):
        self.legacy()
        check, changed = self.member_menu(self.control())
        legacy = dict(content='old request', conversation_id='old-room', recipients=['codex'])
        statuses = []
        save = MemberStore._save

        def observe(store, state, run, **options):
            statuses.append(self.submit(legacy)[0])
            return save(store, state, run, **options)

        with patch.object(MemberStore, '_save', observe):
            self.activate('grok', check)
        self.assertEqual(statuses, [409])
        self.assertEqual(web.DESKTOP_MEMBERS['members'], ['grok'])
        self.assertEqual(self.submit(legacy)[0], 409)
        self.ui.disable('grok', busy=check)
        self.assertTrue(changed())
        self.assertEqual(web.DESKTOP_MEMBERS['members'], [])
        self.assertEqual(self.submit(legacy)[0], 409)
        self.thread.assert_not_called()

    def test_managed_busy_addition_preserves_live_revision_and_other_recipients(self):
        self.logged_in('deepseek-harness')
        self.retain()
        check, changed = self.member_menu(self.control())
        before = self.ui.snapshot()
        with self.assertRaises(MemberError):
            self.activate('deepseek-harness', check)
        self.assertEqual(self.ui.snapshot(), before)
        self.assertTrue(changed())
        rev = web.DESKTOP_MEMBERS['revision']
        req = dict(fixture.request(['grok']), member_revision=rev,
                   conversation_id='other', room_title='other', room_mode='project', room_revision=1)
        self.assertEqual(self.submit(dict(req, recipients=['deepseek-harness']))[0], 409)
        self.assertEqual(self.submit(req)[0], 202)
        self.thread.assert_called_once()
        self.assert_retained('codex')

    def test_managed_busy_restriction_works_but_widening_is_rejected_before_save(self):
        self.retain()
        check, changed = self.member_menu(self.control())
        self.ui.set_policy('read', False, expected=self.ui.policy().revision)
        self.assertTrue(changed())
        before = self.ui.snapshot()
        with self.assertRaises(MemberError):
            self.ui.set_policy('write', True, expected=self.ui.policy().revision)
        self.assertEqual(self.ui.snapshot(), before)
        self.ui.disable('codex', busy=check)
        self.assertTrue(changed())
        self.assertEqual(web.DESKTOP_MEMBERS['members'], ['grok'])
        self.assertEqual(web.DESKTOP_MEMBERS['project_files'], 'read')
        self.assert_retained('codex')

    def test_first_refresh_failure_cannot_restore_legacy_dispatch(self):
        self.legacy()
        check, changed = self.member_menu(self.control())
        old = dict(content='retired', recipients=['codex'], conversation_id='legacy-room')
        with patch.object(self.host, 'refresh', side_effect=OSError('private')):
            with self.assertRaisesRegex(MemberError, '未确认授权'):
                self.activate('grok', check)
        self.assertEqual(web.DESKTOP_MEMBERS['members'], [])
        self.assertEqual(self.submit(old)[0], 409)
        self.assertTrue(changed())
        self.assertEqual(web.DESKTOP_MEMBERS['members'], ['grok'])
        self.assertEqual(self.submit(old)[0], 409)
        self.thread.assert_not_called()

    def test_service_rejects_replaced_approval_then_publishes_addition_and_expansion(self):
        agent = 'deepseek-harness'
        self.logged_in(agent)
        owner = self.control()
        check, changed = self.member_menu(owner)
        before = self.ui.snapshot()
        approval = self.ui.approval(agent)
        self.logged_in(agent)
        with self.assertRaises(MemberError):
            owner.publish_member(agent=agent, expected=before['revision'], approval=approval,
                                 files='write', collaboration=True)
        self.assertEqual(self.ui.snapshot(), before)
        self.activate(agent, check)
        self.assertIn(agent, web.DESKTOP_MEMBERS['members'])
        self.ui.set_policy('none', False, expected=self.ui.policy().revision)
        self.assertTrue(changed())
        old = web.DESKTOP_MEMBERS
        self.assertTrue(self.ui.set_policy('write', True, expected=self.ui.policy().revision))
        self.assertEqual(web.DESKTOP_MEMBERS['project_files'], 'write')
        self.assertNotEqual(web.DESKTOP_MEMBERS['revision'], old['revision'])
        self.assertRaises(MemberError, self.host.current, agent, old['revision'])

    def test_no_local_fallback_on_unconfirmed_service_or_pipe_loss(self):
        self.legacy()
        owner = self.control()
        self.member_menu(owner)
        before = self.ui.state.read_bytes()
        for response in (dict(result='unknown'), TimeoutError('private')):
            with self.subTest(response=type(response).__name__), patch.object(
                    owner, '_request', side_effect=[response]) as request:
                with self.assertRaisesRegex(MemberError, '未确认授权'):
                    self.activate('grok', lambda _: False)
                request.assert_called_once()
                self.assertEqual(self.ui.state.read_bytes(), before)
                self.assertIsNone(web.DESKTOP_MEMBERS)

    def test_old_control_protocol_refused_before_opening_project(self):
        owner = Controller(self.profile)
        owner.process = NS()
        with patch.object(owner, '_receive', return_value={}), patch.object(owner, '_send') as send:
            self.assertRaises(RuntimeError, owner.start)
            send.assert_not_called()
        hello = json.dumps(dict(version=1, parent=os.getppid(), token='1'*32, profile={}))
        with (patch('sys.stdin', io.StringIO(hello)), patch('sys.stdout', io.StringIO()),
              patch.object(child.Profile, 'parse') as parse):
            self.assertEqual(child.main(), 1)
            parse.assert_not_called()

    def restart(self):
        self.host.end()
        web.SERVICE_INSTANCE_ID = 'instance-2'
        web.DESKTOP_ACCESS = web.DESKTOP_MEMBERS = web.SESSION_CONFIGURATION_RESOLVER = None
        self.host = ProjectAccess(self.directory, self.profile, web)
        self.host.begin()
        owner = self.control()
        check_member, _ = self.member_menu(owner)
        return owner, check_member

    def login_again(self, agent, check):
        request = member_auth.Login()
        with patch.object(self.ui, '_program'), patch.object(request, 'authorize', return_value=True):
            self.ui.login(agent, request, busy=check, approval=self.ui.approval(agent))

    def test_prior_owner_retained_allows_new_other_member_and_new_room_after_restart(self):
        self.retain()
        prior = web.DESKTOP_MEMBERS
        with closing(web.connect_workbench()) as db:
            before = tuple(db.execute("SELECT * FROM execution_domains WHERE agent_id='codex'").fetchone())
        owner, check = self.restart()
        self.assertEqual(web.DESKTOP_MEMBERS['members'], [])
        self.assertFalse(self.ui.details('grok')['verified'])
        self.login_again('grok', check)
        self.activate('grok', check)
        current = web.DESKTOP_MEMBERS
        self.assertEqual(current['members'], ['grok'])
        self.assertNotEqual(current['generations']['grok'], prior['generations']['grok'])
        self.assertTrue(check('codex'))
        with self.assertRaisesRegex(MemberError, '退出未确认'):
            self.activate('codex', check)
        self.assertFalse(owner.check()[0])
        req = dict(fixture.request(['grok']), member_revision=current['revision'],
                   conversation_id='fresh', room_title='fresh', room_mode='project', room_revision=1)
        self.assertEqual(self.submit(dict(req, member_revision=prior['revision']))[0], 409)
        self.assertEqual(self.submit(dict(req, recipients=['codex']))[0], 409)
        status, payload = self.submit(req)
        self.assertEqual(status, 202, payload)
        self.assertEqual(list(payload['assistant_message_ids']), ['grok'])
        self.thread.assert_called_once()
        with closing(web.connect_workbench()) as db:
            after = tuple(db.execute("SELECT * FROM execution_domains WHERE agent_id='codex'").fetchone())
        self.assertEqual(after, before)
        self.assert_retained('codex')

    def test_service_rechecks_same_retained_owner_even_if_ui_misses_it(self):
        self.retain()
        owner, _ = self.restart()
        # Simulate a stale client with a valid inactive login and fresh approval.
        self.logged_in('codex')
        before = self.ui.state.read_bytes()
        policy = self.ui.policy()
        with self.assertRaisesRegex(MemberError, '授权未更改'):
            owner.publish_member(agent='codex', files=policy.files, collaboration=policy.collaboration,
                                 expected=policy.revision, approval=self.ui.approval('codex'))
        self.assertEqual(self.ui.state.read_bytes(), before)
        self.assertEqual(web.DESKTOP_MEMBERS['members'], [])
        self.assert_retained('codex')

    def test_prior_owner_still_blocks_first_enrollment_even_with_policy(self):
        self.legacy()
        self.ui.set_policy('write', True, expected=self.ui.policy().revision)
        self.retain()
        _, check = self.restart()
        self.login_again('grok', check)
        before = self.ui.state.read_bytes()
        with self.assertRaisesRegex(MemberError, '授权未更改'):
            self.activate('grok', check)
        self.assertEqual(self.ui.state.read_bytes(), before)
        self.assertIsNone(web.DESKTOP_MEMBERS)
        self.assert_retained('codex')

    def test_prior_owner_still_blocks_widening_and_unreliable_records_block_activation(self):
        self.ui.set_policy('read', False, expected=self.ui.policy().revision)
        self.retain()
        _, check = self.restart()
        self.login_again('grok', check)
        before = self.ui.state.read_bytes()
        with self.assertRaisesRegex(MemberError, '授权未更改'):
            self.ui.set_policy('write', True, expected=self.ui.policy().revision)
        with closing(web.connect_workbench()) as db, db:
            db.execute("UPDATE execution_domains SET instance_id='other' WHERE agent_id='codex'")
        with self.assertRaisesRegex(MemberError, '授权未更改'):
            self.activate('grok', lambda _: False)
        self.assertEqual(self.ui.state.read_bytes(), before)
        self.assertEqual(web.DESKTOP_MEMBERS['members'], [])

    def test_prior_owner_is_exit_notice_but_blocks_all_identity_changes_after_restart(self):
        self.retain()
        owner, check_member = self.restart()
        busy, notices = owner.check()
        self.assertFalse(busy)
        self.assertIn('旧实例遗留占用', str(notices))
        self.assertTrue(check_member('codex'))
        self.assertFalse(check_member('grok'))
        self.assertTrue(check_member('unsupported'))
        row = self.ui.details('codex')
        request = member_auth.Login()
        with patch.object(request, 'authorize') as authorize, patch.object(member_auth, 'logout') as logout:
            for fn, args in ((self.ui.login, (request,)), (self.ui.select, (sys.executable,))):
                with self.subTest(fn=fn.__name__), self.assertRaisesRegex(MemberError, '退出未确认'):
                    fn('codex', *args, busy=check_member)
            policy = self.ui.policy()
            with self.assertRaisesRegex(MemberError, '退出未确认'):
                self.ui.enable('codex', files=policy.files, collaboration=policy.collaboration,
                               expected=policy.revision, approval=self.ui.approval('codex'), busy=check_member)
            with self.assertRaisesRegex(MemberError, '未解除关联'):
                self.ui.disable('codex', forget=True, busy=check_member)
            with self.assertRaisesRegex(MemberError, '未退出登录'):
                self.ui.logout('codex', busy=check_member)
            authorize.assert_not_called()
            logout.assert_not_called()
        self.assertEqual(self.ui.details('codex'), row)
        self.assertEqual(owner.check(), (busy, notices))
        self.assert_retained('codex')

    def test_revoke_while_exit_unknown_lets_only_new_requests_reach_other_member(self):
        self.retain()
        owner = self.control()
        check_member, changed = self.member_menu(owner)
        original = web.DESKTOP_MEMBERS
        old = dict(fixture.request(['grok']), member_revision=original['revision'],
                   conversation_id='new-room', room_title='new', room_mode='project', room_revision=1)
        self.assertTrue(owner.check()[0])
        self.assertTrue(owner.member_busy('codex'))
        self.assertFalse(owner.member_busy('grok'))
        self.ui.disable('codex', busy=check_member, approval=self.ui.approval('codex'))
        self.assertEqual(self.submit(old)[0], 409)
        result = member_ui._refresh_after_change(self.ui, changed, True, '停用')
        self.assertTrue(result[0], result)
        self.assertTrue(owner.check()[0])
        current = web.DESKTOP_MEMBERS
        self.assertEqual(current['members'], ['grok'])
        self.assertEqual(current['generations']['grok'], original['generations']['grok'])
        self.assertNotEqual(current['revision'], original['revision'])
        self.assertEqual(self.submit(old)[0], 409)
        rejected = dict(old, recipients=['codex'], member_revision=current['revision'])
        self.assertEqual(self.submit(rejected)[0], 409)
        self.thread.assert_not_called()
        accepted = dict(old, request_id=uuid4().hex, member_revision=current['revision'])
        status, payload = self.submit(accepted)
        self.assertEqual(status, 202, payload)
        self.assertEqual(list(payload['assistant_message_ids']), ['grok'])
        self.thread.assert_called_once()
        self.assertTrue(owner.member_busy('grok'))
        self.assert_retained('codex')

    def test_pinned_revoke_never_registers_a_missing_member_while_busy(self):
        owner = self.control()
        self.h.ACTIVE_RUNS[77] = dict(agent_id='codex', conversation_id='other-room')
        before = web.DESKTOP_MEMBERS
        with self.host.store._lock('codex'):
            self.ui.disable('codex', busy=owner.member_busy)
            with closing(web.connect_workbench()) as db, db:
                db.execute("DELETE FROM agents WHERE agent_id='grok'")
            self.assertTrue(owner.refresh_members())
            self.assertIs(web.DESKTOP_MEMBERS, before)
            self.assertRaises(MemberError, self.host.current, 'codex', before['revision'])
            with closing(web.connect_workbench()) as db:
                self.assertIsNone(db.execute("SELECT 1 FROM agents WHERE agent_id='grok'").fetchone())

    def test_busy_roster_cannot_replace_identity_or_widen_permissions(self):
        self.retain()
        owner = self.control()
        self.ui.set_policy('read', False, expected=self.ui.policy().revision)
        self.assertFalse(owner.refresh_members())
        previous = web.DESKTOP_MEMBERS
        self.assertEqual(previous['project_files'], 'read')
        self.ui.set_policy('write', True, expected=self.ui.policy().revision)
        self.assertTrue(owner.refresh_members())
        self.assertIs(web.DESKTOP_MEMBERS, previous)
        self.ui.set_policy('read', False, expected=self.ui.policy().revision)
        # Inject a seemingly identical replacement under a new generation.
        row = dict(self.ui.details('grok'), generation='a'*32)
        self.ui._store('grok', row, self.host.store._run, expected=self.ui.policy().revision,
                       before_grant=lambda: None)
        self.assertTrue(owner.refresh_members())
        self.assertIs(web.DESKTOP_MEMBERS, previous)
        self.assertRaises(MemberError, self.host.current, 'grok', previous['revision'])
        self.assert_retained('codex')

    def test_unavailable_observation_cannot_authorize_replacement(self):
        owner = self.control()
        with patch.object(web, 'connect_workbench', side_effect=OSError('unreadable')):
            self.assertTrue(owner.member_busy('grok'))
        self.h.ACTIVE_RUNS[77] = dict(agent_id='dsh', conversation_id='elsewhere')
        self.assertTrue(owner.member_busy('deepseek-harness'))
        self.assertFalse(owner.member_busy('grok'))
        with patch.object(owner, '_request', return_value=dict(agent='codex', busy=False)):
            self.assertTrue(owner.member_busy('grok'))
        with patch.object(owner, '_request', return_value=dict(agent='grok', busy=0)):
            self.assertTrue(owner.member_busy('grok'))
