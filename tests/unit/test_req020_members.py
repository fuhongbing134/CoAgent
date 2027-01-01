"""REQ-020 shared membership. Only temporary databases and scripted recipients."""
import itertools
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, ExitStack
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import web_chat as web
from workbench.collaboration import member_scope as members
from workbench.collaboration.collaboration_entry import parse_entry_response, entry_prompt
from workbench.collaboration.collaboration_protocol import HANDOFF_FIELDS
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.structured_entry import compatible_receipt, entry_schema
from workbench.storage.database_schema import ensure_schema

C, D, G = web.AGENT_IDS
GROUPS = [list(group) for n in range(1, 4) for group in itertools.combinations((C, D, G), n)]


def enrollment(team):
    return dict(members=team, collaboration=team, revision='project-1', generations={a: 'one' for a in team})


def request(team, text='check', **more):
    return dict(content=text, conversation_id='room', request_id=uuid4().hex,
                member_revision='project-1', recipients=team, routing_version=1,
                intent='collaboration' if 'collaboration_scope' in more else 'plain', **more)


def reply(team):
    return dict(reply='test', protocol_version=1, status='request_collaboration' if len(team)>1 else 'continue_work',
                questions=[], handoff={k:'ok' for k in HANDOFF_FIELDS}, blocked_reason=None,
                independent_task_ids=None, invitations=team[1:],
                plan=dict(owner_id=team[0], final_responder_id=team[-1], tasks=[
                    dict(task_id='job-'+a, agent_id=a, instruction='read', depends_on=[]) for a in team]))


def valid_receipt(team):
    return compatible_receipt(reply(team))


class MembershipTests(unittest.TestCase):
    def test_each_enabled_set_and_subset(self):
        for group in GROUPS:
            current = enrollment(group)
            for sub in GROUPS:
                payload = request(sub)
                if set(sub) <= set(group):
                    self.assertEqual(members.request_scope(current, payload).members, tuple(sub))
                else:
                    self.assertRaises(ValueError, members.request_scope, current, payload)
            self.assertEqual(members.request_scope(current, request(group, '@all hello')).members, tuple(group))
            for missing in set(web.AGENT_IDS) - set(group):
                self.assertRaises(ValueError, members.request_scope, current, request(group,'@'+missing))
        self.assertRaises(ValueError, members.request_scope, enrollment([]), request([]))

    def test_all_tokens_before_routing(self):
        current = enrollment([C, G])
        targeted = request([C], '@OpenAI 请邀请\n@xAI', collaboration_scope=[C, G])
        self.assertEqual(members.request_scope(current, targeted).members, (C, G))
        for content in ['@all @Codex', '@Codex @DEEPSEEK Harness', '@Codex @missing', '@陌生人', '@Grok @Codex']:
            with self.assertRaises(ValueError):
                members.request_scope(current, dict(targeted, content=content))
        self.assertRaises(ValueError, members.request_scope, current, dict(targeted, collaboration_scope=[C]))
        self.assertRaises(ValueError, members.request_scope, current, request([G], '@everyone'))
        self.assertRaises(ValueError, members.request_scope, current, dict(targeted, recipients=[C, G]))
        self.assertRaises(ValueError, members.request_scope, dict(current, collaboration=[C]), targeted)
        self.assertRaises(ValueError, members.request_scope, dict(current, revision='two'), targeted)
        for text in [r'\@missing', 'mail@example.com', '``` @other ```', '`@all`', 'https://test.invalid/@grok']:
            self.assertEqual(members.request_scope(current, request([C], text)).members, (C,))

    def test_unsupported_and_insufficient_file_permissions_are_rejected(self):
        current = dict(enrollment([C, G]), files={C: 'write', G: 'read'})
        self.assertEqual(members.request_scope(current, request([C, G], files_mode='read')).files_mode, 'read')
        self.assertRaises(ValueError, members.request_scope, current, request([C], files_mode='delete'))
        self.assertRaises(ValueError, members.request_scope, current,
                          request([C], '@Codex check', files_mode='write', collaboration_scope=[C, G]))
        accepted = members.request_scope(current,
            request([C], '@Codex check', files_mode='write', collaboration_scope=[C]))
        registry = accepted.registry()
        self.assertIn('每项实际任务', entry_prompt('test', registry))
        direct = reply([C])
        direct.update(status='completed')
        direct['plan']['tasks'] = []
        self.assertRaises(ValueError, parse_entry_response, compatible_receipt(direct), registry)

    def test_structured_and_text_scopes(self):
        for team in GROUPS:
            reg = members.scope(enrollment(team), tuple(team), 'project-1').registry()
            self.assertEqual(entry_schema(reg)['properties']['invitations']['items']['enum'], team)
            valid = compatible_receipt(reply(team), reg)
            self.assertEqual(parse_entry_response(valid, reg)[1]['plan'], reply(team)['plan'])
            for excluded in set(web.AGENT_IDS) - set(team):
                extra = team + [excluded]
                self.assertNotIn('"'+excluded+'"', entry_prompt('test', reg))
                self.assertRaises(ValueError, compatible_receipt, reply(extra), reg)
                self.assertRaises(ValueError, parse_entry_response, valid_receipt(extra), reg)
                self.assertRaises(ValueError, parse_entry_response, valid_receipt(extra), reg, role='owner')


class SharedTests(unittest.TestCase):
    def setUp(self, *, register_dsh=True):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'test.db'
        self.stack = self.enterContext(ExitStack())
        self.stack.enter_context(patch.object(web, 'DB_PATH', self.path))
        self.current = enrollment([C,D,G])
        self.stack.enter_context(patch.object(web, 'DESKTOP_MEMBERS', self.current, create=True))
        ensure_schema(self.path)
        web.initialize_workbench_tables()
        if register_dsh:
            with closing(web.connect_workbench()) as db, db:
                db.execute("INSERT INTO agents VALUES (?, 'DeepSeek Harness', 'DeepSeek', '', '', '', '')", (D,))
        self.h = object.__new__(web.ChatHandler)
        self.h.ACTIVE_RUNS = {}
        self.h.recovery_coordinator = lambda: None
        self.h.resolve_grok_command = self.h.resolve_codex_command = self.h.resolve_dsh_command = lambda:'fake'
        self.h.register_active_run = self.register
        self.h.fetch_agents = lambda:[dict(agent_id=D)]
        self.thread = self.stack.enter_context(patch('workbench.web.routes.threading.Thread'))

    def register(self, mid, room, agent):
        self.h.ACTIVE_RUNS[mid] = dict(conversation_id=room, agent_id=agent)

    def submit(self, body):
        sent = []
        self.h.send_json = lambda code, obj: sent.append((code,obj))
        with ExitStack() as stack:
            self.h.submit_message(body, stack)
        self.assertEqual(len(sent), 1)
        return sent[0]

    def test_idempotent_even_pending_and_scope_stored(self):
        req = request([C], '@Codex 请检查', collaboration_scope=[C, D])
        first = self.submit(req)
        self.assertEqual(first[0], 202)
        self.assertEqual(self.submit(req)[1]['assistant_message_ids'],first[1]['assistant_message_ids'])
        self.assertEqual(self.submit(dict(req, collaboration_scope=[C]))[0],409)
        self.assertEqual(self.thread.call_count,1)
        job = 'entry-' + str(first[1]['assistant_message_ids'][C])
        with closing(web.connect_workbench()) as db:
            self.assertEqual(members.for_job(db, self.current, job).members,(C,D))
            self.current['generations'][D] = 'changed'
            self.assertRaises(ValueError, members.for_job, db, self.current, job)

    def test_failed_scope_precedes_every_write(self):
        self.h.fetch_agents = lambda:[]
        self.assertEqual(self.submit(request([C],'@Codex check',collaboration_scope=[C,D]))[0],409)
        self.h.resolve_grok_command = lambda:None
        self.assertEqual(self.submit(request([C,G]))[0],503)
        self.assertEqual(self.submit(request([C], '@Codex @Y',collaboration_scope=[C]))[0],400)
        self.assertFalse(self.thread.called)
        with closing(web.connect_workbench()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workbench_messages').fetchone()[0], 0)

    def test_history_consent_on_new_agent_and_new_account(self):
        self.assertEqual(self.submit(request([C]))[0],202)
        req = request([G])
        status, challenge = self.submit(req)
        self.assertEqual(status,409)
        self.assertEqual(challenge['added'],[G])
        self.assertEqual(self.thread.call_count,1)
        self.assertEqual(self.submit(dict(req,history_confirmation=challenge['history_confirmation']))[0],202)
        self.assertEqual(self.submit(dict(request([D]),conversation_id='new'))[0],202)
        self.current['generations'][C] = 'account2'
        self.assertEqual(self.submit(request([C]))[1]['added'],[C])

    def test_legacy_broadcast_only_checks_members_that_will_receive_it(self):
        self.h.resolve_grok_command = lambda: None
        with patch.object(web, 'DESKTOP_MEMBERS', None):
            for room in ('active', 'pending'):
                with self.subTest(room=room):
                    if room == 'active':
                        self.h.ACTIVE_RUNS[99] = dict(conversation_id=room, agent_id=G)
                    else:
                        with closing(web.connect_workbench()) as db, db:
                            db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,"
                                       "recipient_id,content,created_at,status) "
                                       "VALUES (?,?,'user','','','pending')", (room, G))
                    code, response = self.submit(dict(content='hello', conversation_id=room))
                    self.assertEqual(code, 202)
                    self.assertEqual(set(response['assistant_message_ids']), {C, D})
            self.assertEqual(self.thread.call_count, 4)
            explicit = dict(content='hello', conversation_id='named', recipients=[C, G])
            self.assertEqual(self.submit(explicit)[0], 503)
            self.assertEqual(self.thread.call_count, 4)

    def test_managed_scope_keeps_selected_collaborator_busy(self):
        self.h.ACTIVE_RUNS[99] = dict(conversation_id='room', agent_id=G)
        self.assertEqual(self.submit(request([C], '@Codex check', collaboration_scope=[C, G]))[0], 409)
        self.assertFalse(self.thread.called)
        self.assertEqual(self.submit(request([C]))[0], 202)
        self.assertEqual(self.thread.call_count, 1)

    def test_multi_recipient_write_is_rejected_or_limited_by_request_type(self):
        from workbench.desktop.project_access import task_access

        self.current['files'] = {C: 'write', G: 'write'}
        code, notice = self.submit(request([C, G], files_mode='write'))
        self.assertEqual(code, 409)
        self.assertIn('单选', notice['error'])
        self.assertFalse(self.thread.called)
        with closing(web.connect_workbench()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workbench_messages').fetchone()[0], 0)

        self.current['project_files'] = 'write'
        scope = members.request_scope(self.current, request([C, G], room_mode='project', room_revision=1))
        self.assertEqual(scope.files_mode, 'write')
        for agent in (C, G):
            self.assertEqual(task_access(scope, agent, 'ordinary', None), ('read', (), ()))

    def test_managed_message_rejects_unknown_fields_without_dispatch(self):
        self.assertEqual(self.submit(request([C], unknown=True))[0], 409)
        self.assertFalse(self.thread.called)

    def test_delivery_unavailable_and_stale_member_before_dispatch(self):
        self.assertEqual(self.submit(request([C], delivery_version='demo'))[0], 409)
        unavailable = dict(command=str(self.path.parent / 'missing.exe'))
        with patch.object(web, 'DESKTOP_ACCESS') as access:
            access.current.return_value = unavailable
            self.assertEqual(self.submit(request([C]))[0], 409)
        def changed():
            self.current['generations'][C] = 'different'
        self.h.resolve_codex_command = lambda: changed() or 'fake'
        self.assertEqual(self.submit(request([C]))[0], 409)
        self.assertFalse(self.thread.called)

    def test_no_implicit_history_and_no_project_side_reads(self):
        self.assertEqual(self.submit(request([C], 'first'))[0], 202)
        with closing(web.connect_workbench()) as db:
            audience = members.scope(self.current, (C,), 'project-1')
            self.assertFalse(members.history_confirmed(db, 'room', C, audience))
        self.current['generations'][C] = 'new-account'
        self.h.ACTIVE_RUNS.clear()
        with closing(web.connect_workbench()) as db, db:
            db.execute("UPDATE workbench_messages SET status='completed', content='old-code' WHERE sender_id=?", (C,))
        ask = request([C])
        challenge = self.submit(ask)[1]['history_confirmation']
        ack = dict(ask, history_confirmation=challenge)
        self.assertEqual(self.submit(dict(ack, content='different'))[0], 409)
        self.assertEqual(self.submit(ack)[0], 202)
        self.assertEqual(self.submit(ask)[0], 202)
        self.assertEqual(self.thread.call_count, 2)
        with closing(web.connect_workbench()) as db:
            current = members.scope(self.current, (C,), 'project-1')
            self.assertTrue(members.history_confirmed(db, 'room', C, current))
            self.assertFalse(members.history_confirmed(db, 'other', C, current))
        other = self.path.parent / 'not-a-project'
        self.assertIn('old-code', web.build_agent_prompt('room', C, 3, 'next', other))
        self.assertNotIn('old-code', web.build_agent_prompt('other', C, 3, 'next', other))

    def test_file_grant_is_bound_to_job_and_rechecked(self):
        self.current['files'] = {C: 'write', G: 'read'}
        req = request([C], '@Codex check', collaboration_scope=[C, G], files_mode='read')
        code, ack = self.submit(req)
        self.assertEqual(code, 202)
        job = 'entry-' + str(ack['assistant_message_ids'][C])
        with closing(web.connect_workbench()) as db:
            self.assertEqual(members.for_job(db, self.current, job).files_mode, 'read')
            self.current['files'][G] = 'none'
            self.assertRaises(ValueError, members.for_job, db, self.current, job)

    def test_all_fifteen_role_orders_and_no_replay(self):
        calls = []
        def answer(job, agent, role, prompt, **kwargs):
            calls.append((agent,role))
            obj = dict(protocol_version=1, status='completed', questions=[], handoff={k:'fixed' for k in HANDOFF_FIELDS})
            return 'completed','result\n```agent-collaboration\n'+json.dumps(obj)+'\n```'

        service = CollaborationService(self.path, answer, lambda job:True)
        for group in GROUPS:
            registry = members.scope(self.current, tuple(group), 'project-1').registry()
            service.registry_for_job = lambda job: registry
            for order in itertools.permutations(group):
                team = list(order)
                calls.clear()
                job = 'unit-'+'-'.join(team)
                raw = valid_receipt(team)
                plan = parse_entry_response(raw,registry)[1]
                service.register_entry(job, 'room', team[0], 'task', plan, raw)
                service.drive(job)
                service.drive(job)
                view, tasks, _ = service.material(job)
                self.assertEqual(view['state']['phase'], 'completed')
                self.assertEqual(len(tasks),len(team))
                self.assertEqual(calls,[(a,'collaborator') for a in team]+[(team[0],'owner')]+(
                    [(team[-1],'final')] if len(team)>1 else []))
