"""Exercise real message admission and retained identity without running any CLI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
from io import BytesIO
import itertools
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

import web_chat as web
from workbench.collaboration import member_scope, send_intent
from workbench.collaboration.collaboration_entry import route_message
from workbench.prompts.context import build_agent_prompt
from workbench.storage import send_facts, web_store
from workbench.storage.database_schema import ensure_schema
from workbench.web import routes
from workbench.workers import dispatch

C, D, G = TEAM = ['codex', 'deepseek-harness', 'grok']


def roster(ids):
    return dict(revision='test', members=ids, collaboration=ids, project_files='read',
                files={a: 'read' for a in ids}, generations={a: 'test-account' for a in ids})


def request(text, ids, *, room=None, managed=False, intent='plain', scope=None, **fields):
    value = dict(content=text, conversation_id=room or uuid4().hex, request_id=uuid4().hex,
                 routing_version=1, intent=intent, recipients=ids, literal_marks=[])
    if managed:
        value.update(member_revision='test', room_title='', room_mode='read', room_revision=1)
    if intent == 'collaboration':
        value.update(collaboration_scope=TEAM if scope is None else scope)
    return {**value, **fields}


class Fixture(unittest.TestCase):
    def setUp(self):
        self.stack = self.enterContext(ExitStack())
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.tmp / 'empty.db'
        ensure_schema(self.path)
        self.db = self.enterContext(closing(self.connect()))
        self.db.execute("INSERT INTO agents VALUES (?,?,?,?,?,?,?)", (D, 'demo', '', '', '', '', ''))
        self.db.commit()
        self.calls = []
        self.stack.enter_context(patch.object(routes, 'threading', SimpleNamespace(
            Thread=lambda **call: SimpleNamespace(start=lambda: self.calls.append(call)))))
        self.h = self.handler()

    def connect(self, timeout=10):
        db = sqlite3.connect(self.path, timeout=timeout)
        db.row_factory = sqlite3.Row
        return db

    def handler(self):
        handler = object.__new__(web.ChatHandler)
        handler.ACTIVE_RUNS = {}
        handler.ACTIVE_RUNS_LOCK = threading.RLock()
        handler.server = SimpleNamespace()
        handler.desktop_members = lambda: None
        handler.check_desktop_scope = lambda scope: None
        handler.connect_workbench = self.connect
        handler.model_database = lambda: self.path
        handler.fetch_agents = lambda: [dict(agent_id=D)]
        handler.resolve_dsh_command = handler.resolve_codex_command = handler.resolve_grok_command = lambda: 'fixture'
        handler.recovery_coordinator = lambda: None
        handler.register_active_run = lambda mid, room, agent: handler.ACTIVE_RUNS.update({
            mid: dict(message_id=mid, agent_id=agent, conversation_id=room, claimed=False,
                      state_lock=threading.RLock(), execution=None, process=None, cancel_requested=False)})
        return handler

    def send(self, payload, expected=202, handler=None):
        handler = handler or self.h
        replies = []
        handler.send_json = lambda status, body: replies.append((status, body))
        with ExitStack() as grants:
            handler.submit_message(payload, grants)
        self.assertEqual([status for status, _ in replies], [expected], replies)
        return replies[0][1]

    def history(self, room, reader=None, limit=500):
        return [m for m in web_store.fetch_messages(room, limit, open_database=self.connect, reader=reader)
                if m['source'] == 'workbench' and m['sender_id'] == 'user']

    def prompt(self, room, **options):
        return build_agent_prompt(room, C, 1000000, 'new', self.tmp, open_database=self.connect,
                                  max_messages=40, max_message_chars=1000, **options)

    def table(self, name):
        return [tuple(row) for row in self.db.execute('SELECT * FROM ' + name)]

    def accept(self, payload, ids):
        count = len(self.calls)
        ack = self.send(payload)
        self.assertEqual(ack['recipients'], ids)
        self.assertEqual(list(ack['assistant_message_ids']), ids)
        room = payload['conversation_id']
        uid = ack['user_message_id']
        text = payload['content'].strip()
        self.assertEqual([c['args'] for c in self.calls[count:]],
                         [(who, room, text, ack['assistant_message_ids'][who], uid) for who in ids])
        row = self.history(room)[-1]
        self.assertEqual((row['initial_recipients'], row['recipient_state'], row['content'], row['id']),
                         (ids, 'known', text, uid))
        for who, mid in ack['assistant_message_ids'].items():
            run = self.h.ACTIVE_RUNS[mid]
            self.assertEqual(run['single_stop'][0], 'entry' if row['intent'] == 'collaboration' else 'answer')
            self.assertEqual(run['initial_send'], (uid, row['intent']))
            send_facts.verify_start(self.db, room, who, uid, mid, text, row['intent'])
        return ack


class Routing(Fixture):
    def test_web_legacy_mapping_and_new_admission_are_separate(self):
        cases = json.loads((Path(__file__).parents[1] / 'fixtures/shared_recipients.json').read_text('utf8'))
        self.assertEqual((len(cases['acceptance']), len(cases['boundaries'])), (14, 12))
        for text, ids in cases['acceptance'] + cases['boundaries']:
            with self.subTest(text=text):
                self.assertEqual(route_message(text), (ids, len(ids) == 1))
                kind = 'collaboration' if len(ids) == 1 else 'plain' if text == '请@all 说明' else 'all'
                payload = request(text, ids, intent=kind)
                if text in ('@all.com @Codex', '_@all @@所有 @xai', '@all2 @openai'):
                    count = len(self.calls)
                    self.send(payload, 400)
                    self.send(dict(content=text), 400)
                    self.assertEqual(len(self.calls), count)
                    if text.startswith('@all.com'):
                        mark = [dict(ordinal=1, token='@all.com')]
                        self.accept(request(text, [C], intent='collaboration', literal_marks=mark), [C])
                        payload['broadcast_marks'] = mark
                    else:
                        payload['literal_marks'] = [dict(ordinal=2, token='@@所有') if text.startswith('_')
                                                    else dict(ordinal=1, token='@all2')]
                self.accept(payload, ids)

    def test_web_explicit_subsets_with_and_without_grok(self):
        for available in [TEAM, [C, D]]:
            self.h.resolve_grok_command = lambda: 'fixture' if G in available else None
            for count in range(1, len(available)+1):
                for ids in itertools.combinations(available, count):
                    self.accept(request('请核对结果', list(ids)), list(ids))
            self.accept(request('@all 请核对结果', available, intent='all'), available)

    def test_old_web_default_cannot_drop_a_named_member(self):
        self.h.resolve_grok_command = lambda: None
        for tag in ('@all', '@everyone', '@所有', '@全部'):
            for name in ('@Grok', '@xai', '＠GROK-build'):
                with self.subTest(tag=tag, name=name):
                    text = f'{tag} @Codex {name} 看看'
                    self.send(dict(content=text, conversation_id=uuid4().hex), 503)
                    self.send(dict(content=text, recipients=[C, D]), 503)
                    self.send(request(text, [C, D], intent='all'), 503)
        self.assertEqual(self.table('workbench_messages'), [])
        self.assertFalse(self.calls)
        for text in ('普通问题', '@all 看看', '@all @Codex 看看', '@all `@Grok`', r'@all \@Grok'):
            self.accept(dict(content=text, conversation_id=uuid4().hex), [C, D])

    def test_web_broadcast_subset_must_include_every_named_member(self):
        aliases = {C:'@OpenAI', D:'@DeepSeek', G:'@xai'}
        choices = [list(ids) for size in range(4) for ids in itertools.combinations(TEAM, size)]
        for named in choices:
            text = ' '.join(['@all', *(aliases[a] for a in named), '请核对'])
            for ids in choices[1:]:
                with self.subTest(named=named, ids=ids):
                    old = dict(content=text, conversation_id=uuid4().hex, recipients=ids)
                    new = request(text, ids, intent='all')
                    for payload, valid in [(old, set(named) <= set(ids)), (new, ids == TEAM)]:
                        if valid:
                            self.accept(payload, ids)
                        else:
                            before = self.table('workbench_messages'), len(self.calls)
                            self.send(payload, 409)
                            self.assertEqual((self.table('workbench_messages'), len(self.calls)), before)

    def test_each_roster_and_nonempty_subset_and_every_order(self):
        self.h.desktop_members = lambda: roster([])
        self.send(request('hello', [C], managed=True), 409)
        for n in range(1, 4):
            for ids in itertools.combinations(TEAM, n):
                self.h.desktop_members = lambda: roster(list(ids))
                for size in range(1, n+1):
                    for subset in itertools.combinations(ids, size):
                        self.accept(request('hello', list(subset), managed=True), list(subset))
        self.assertEqual((len(self.table('shared_requests')), len(self.calls)), (19, 27))
        for managed in (True, False):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            for size in range(1, 4):
                for order in itertools.permutations(TEAM, size):
                    labels = {C: 'OpenAI', D: 'DeepSeek Harness', G: 'xAi'}
                    for sign in ('@', '＠'):
                        text = ' '.join(sign + labels[who] for who in (*order, order[0])) + ' 请核对说明'
                        self.accept(request(text, [order[0]], managed=managed,
                                            intent='collaboration'), [order[0]])
        self.assertEqual(len(self.table('collab_attempts')), 60)
        self.assertEqual(len(self.calls), 87)

    def test_protected_text_literal_choices_and_actual_names(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            for word in ['test@company.com', 'https://host/@Grok', '`@Grok`', '```\n@Grok\n```',
                         r'\@Grok', '如何使用 @types/node？', 'npm install @types/node@20']:
                self.accept(request(word, TEAM, managed=managed), TEAM)
                self.accept(request(word + ' ＠Codex', [C], managed=managed, intent='collaboration'), [C])
            for sep in ['\ufeff', '\x1c', '\x85']:
                self.accept(request('https://host/@Grok' + sep + '＠Codex', [C], managed=managed,
                                    intent='collaboration'), [C])
            self.accept(request('```未闭合 @Grok', TEAM, managed=managed), TEAM)
            self.accept(request('`未闭合 @Grok', [G], managed=managed, intent='collaboration'), [G])
            text = '🙂 `@Grok` ＠Codex 看 @小王 的 @property 和 @property'
            choices = [dict(ordinal=i, token=t) for i, t in enumerate(('@小王', '@property', '@property'), 3)]
            body = request(text, [C], managed=managed, intent='collaboration', literal_marks=choices)
            for bad in [None, {}, choices[:2], [*choices, choices[-1]], choices[::-1],
                        [dict(ordinal=1, token='@Grok'), *choices], [dict(ordinal=2, token='＠Codex'), *choices],
                        [dict(ordinal=3, token='@小'), *choices[1:]], [dict(ordinal=True, token='@小王')],
                        [dict(choices[0], extra=1), *choices[1:]]]:
                self.send(dict(body, literal_marks=bad), 400)
            self.accept(body, [C])
            self.accept(request('请查看 @小王 的反馈', TEAM, managed=managed,
                                literal_marks=[dict(ordinal=1, token='@小王')]), TEAM)
            self.accept(request('@Codex 请看 @property 和 @types/node', [C], managed=managed,
                                intent='collaboration', literal_marks=[dict(ordinal=2, token='@property')]), [C])

    def test_embedded_word_boundaries_do_not_hide_an_unfinished_mark(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            before = self.table('workbench_messages'), len(self.calls)
            for text in ['只让 Codex@', '给我 v2＠', 'id_@', 'ID@ Co', 'name＠！', 'text@Co', 'x@Codxe',
                         '@Grok 请只让 Codex@']:
                with self.subTest(managed=managed, text=text):
                    self.send(request(text, TEAM, managed=managed), 400)
                    if not managed:
                        self.send({'content':text}, 400)
            self.assertEqual((self.table('workbench_messages'), len(self.calls)), before)
            for word in ['mail@codex.com', 'a@Codex', '_@all', r'foo\@', 'https://host/abc@']:
                self.accept(request(word, TEAM, managed=managed), TEAM)
            self.accept(request('text @Codex', [C], managed=managed, intent='collaboration'), [C])

    def test_no_implicit_send_or_escalation(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            for text in ['@', '＠', '核对说明 @', '@Co', '@codxe 请核对', '@ Co', '@Codex 再问 @Xxx',
                         '@Codex/工具', '@codex-cli 安装', '＠all', '@@Grok', '@@', '@types/@Codex',
                         '@all2', '@所有.com', '@Grok @', '@Co/tools', '@demo/grok']:
                self.send(request(text, TEAM, managed=managed), 400)
            plain = request('hello', [C], managed=managed)
            for changes in (dict(routing_version=True), dict(intent='all'), dict(routing_version=42)):
                self.send(dict(plain, **changes), 409)
            for changes in (dict(request_id=''), dict(recipients=[C, C]), dict(recipients=[]),
                            dict(literal_marks=[dict(ordinal=1, token='@Co')])):
                self.send(dict(plain, **changes), 400)
            entry = request('＠Codex @Grok', [C], intent='collaboration', managed=managed)
            self.send(dict(entry, recipients=[G]), 400)
            self.send(dict(entry, collaboration_scope=[C]), 409)
            self.send(dict(entry, broadcast_marks=[dict(ordinal=1, token='＠Codex')]), 400)
            self.send(request('hello', [C], managed=managed, out_of_scope='test'), 409 if managed else 400)
        for text in ('请@all @Codex 说明', '请 @all @Codex 说明', '@Codex @所有'):
            self.send(request(text, TEAM, managed=True, intent='all'), 409)
        self.send(request('@all', [C], managed=True, intent='all'), 409)
        self.assertEqual(self.table('workbench_messages'), [])
        self.assertFalse(self.calls)

    def test_downgrade_protection_and_old_desktop_fingerprint(self):
        for payload in (dict(content='@Codxe'), dict(content='＠Codex'), dict(content='@Co')):
            self.send(payload, 400 if payload['content'] != '＠Codex' else 409)
        self.h.desktop_members = lambda: roster(TEAM)
        old = dict(content='old', conversation_id='old', request_id=uuid4().hex, recipients=[G],
                   member_revision='test', room_mode='none', room_revision=0)
        self.send(old, 409)
        with self.db as db:
            current = self.h.desktop_members()
            scope = member_scope.request_scope(current, old)
            db.execute('BEGIN IMMEDIATE')
            self.assertIsNone(member_scope.prepare(db, 'old', old, scope, current))
            db.execute("""INSERT INTO workbench_messages
                (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (78,'old','user','grok','old','2026','completed'),
                       (79,'old','grok','user','old answer','2026','completed')""")
            member_scope.record(db, 'old', old, scope, 78, {G: 79}, False)
        self.assertEqual(self.send(old)['assistant_message_ids'], {G: 79})
        self.h.desktop_members = lambda: None
        self.accept(dict(content='normal', conversation_id='legacy', recipients=[G]), [G])
        self.accept(dict(content='@Codex msg', conversation_id='legacy'), [C])
        self.h.desktop_members = lambda: roster(TEAM)
        self.assertEqual(self.send(old)['assistant_message_ids'], {G: 79})
        self.send(dict(old, content='changed'), 409)
        with self.db as db:
            db.execute('DELETE FROM workbench_messages WHERE id=79')
        self.send(old, 409)
        self.assertEqual(len(self.calls), 2)

    def test_raw_body_validation(self):
        from email.message import Message
        self.h.path = '/api/messages'
        self.h.server.server_port = 8765
        self.h.client_address = ('127.0.0.1', 1234)
        self.h.CAPABILITY_TOKEN = 'proof'
        for data, code in [
            (b'{"content":"@Codex","content":"x"}', 400),
            (b'{"content":"x","literal_marks":[{"ordinal":1,"ordinal":2}]}', 400),
            (b'{"content":"\\ud800"}', 400),
            (b'{"content":"x","intent":NaN}', 400),
            (b'{"content":"x","routing_version":1}', 403),
            (b'{"content":"' + b'x'*19999 + b' @Codex"}', 400),
            (b'{"content":"x","literal_marks":["' + b'x'*100000 + b'"]}', 413)]:
            self.h.headers = Message()
            self.h.headers['Host'] = '127.0.0.1:8765'
            self.h.headers['Content-Length'] = str(len(data))
            self.h.headers['Content-Type'] = 'application/json'
            self.h.rfile = BytesIO(data)
            self.h.send_json = Mock()
            self.h.do_POST()
            self.assertEqual(self.h.send_json.call_args.args[0], code, data[:120])
        self.assertFalse(self.calls)
        self.accept(request('x'*20000, [C]), [C])

    def test_stale_availability_does_not_shrink_explicit_list(self):
        self.h.resolve_grok_command = lambda: None
        self.send(request('hello', TEAM), 503)
        self.send(request('@Codex @Grok hi', [C], intent='collaboration'), 503)
        self.accept(request('@Codex hi', [C], intent='collaboration'), [C])
        self.accept(request('@all', [C, D], intent='all'), [C, D])
        self.h.resolve_grok_command = lambda: 'fixture'
        self.send(request('@all', [C, D], intent='all'), 409)
        self.send(request('@Codex hi', [C], intent='collaboration', scope=[C, G]), 409)
        self.h.desktop_members = lambda: dict(roster(TEAM), collaboration=[C, G])
        denied = request('@Codex @DeepSeek', [C], intent='collaboration', managed=True)
        self.send(denied, 409)
        self.send(dict(denied, collaboration_scope=[C, G]), 409)

    def test_worker_claim_uses_the_accepted_branch_or_fails_closed(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            for body, kind in [('＠Codex hi', 'collaboration'), ('@Codex/参考', 'plain')]:
                fields = {} if kind == 'collaboration' else dict(literal_marks=[dict(ordinal=1, token=body)])
                for damaged in ('', 'text', 'receipt', 'entry'):
                    with self.subTest(kind=kind, managed=managed, damaged=damaged):
                        ack = self.accept(request(body, [C], managed=managed, intent=kind, **fields), [C])
                        mid = ack['assistant_message_ids'][C]
                        uid = ack['user_message_id']
                        if damaged == 'text':
                            self.db.execute("UPDATE workbench_messages SET content='changed' WHERE id=?", (uid,))
                        if damaged == 'receipt':
                            self.db.execute("DELETE FROM workbench_send_facts WHERE user_message_id=?", (uid,))
                        if damaged == 'entry':
                            self.h.ACTIVE_RUNS[mid]['initial_send'] = (uid, 'all')
                        self.db.commit()
                        begin = Mock(side_effect=ValueError('end before model'))
                        release = Mock()
                        fail = Mock()
                        dispatch.run_agent_task(C, ack['conversation_id'], body, mid, uid,
                            COLLAB_CONTEXT=threading.local(), active_run=self.h.ACTIVE_RUNS.get,
                            agent_worker=Mock(side_effect=AssertionError('model')), begin_execution=begin,
                            collaboration_service=Mock(), connect_workbench=self.connect, fail_entry_message=fail,
                            finish_execution=Mock(), is_run_cancelled=Mock(), unregister_active_run=release)
                        if damaged:
                            begin.assert_not_called()
                        else:
                            self.assertEqual(begin.call_args.kwargs['planning_entry'], kind == 'collaboration')
                        release.assert_called_once_with(mid)
                        fail.assert_called_once()

    def test_committed_but_not_launched_revocations(self):
        for managed, kind, who in itertools.product((False, True), ('plain', 'collaboration'), (C, D)):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            text = 'plain' if kind == 'plain' else '@' + who + ' @Grok check'
            ack = self.accept(request(text, [who], managed=managed, intent=kind), [who])
            mid = ack['assistant_message_ids'][who]
            entry = kind == 'collaboration'
            start = dict(source_kind=kind if entry else 'workbench', planning_entry=entry,
                         job_id='entry-' + str(mid) if entry else None)
            with self.subTest(who=who, kind=kind, managed=managed), ExitStack() as mocks:
                for name, value in dict(active_run=self.h.ACTIVE_RUNS.get, connect_workbench=self.connect,
                                        _members=self.h.desktop_members, DESKTOP_ACCESS=None,
                                        resolve_codex_command=lambda: 'demo',
                                        resolve_grok_command=lambda: 'demo',
                                        resolve_dsh_command=lambda: 'demo').items():
                    mocks.enter_context(patch.object(web, name, value))
                begin = mocks.enter_context(patch.object(web.web_runs, 'begin_execution'))
                web.begin_execution(mid, **start)
                begin.assert_called_once()
                begin.reset_mock()
                with patch.object(web, '_members', return_value=None if managed else roster(TEAM)):
                    with self.assertRaisesRegex(ValueError, '发送入口'):
                        web.begin_execution(mid, **start)
                if managed:
                    with patch.object(web, '_members', return_value=dict(roster(TEAM), revision='expired')):
                        with self.assertRaises(ValueError):
                            web.begin_execution(mid, **start)
                    if entry:
                        narrow = member_scope.scope(roster(TEAM), [who], 'test', room_mode='read', room_revision=1)
                        with patch.object(web, '_job_scope', return_value=narrow):
                            with self.assertRaisesRegex(ValueError, '原协作范围'):
                                web.begin_execution(mid, **start)
                if who == D:
                    with self.db as db:
                        db.execute('DELETE FROM agents WHERE agent_id=?', (D,))
                    with self.assertRaisesRegex(ValueError, '尚未登记'):
                        web.begin_execution(mid, **start)
                    with self.db as db:
                        db.execute("INSERT INTO agents VALUES (?,?,?,?,?,?,?)", (D, 'demo', '', '', '', '', ''))
                else:
                    name = 'resolve_grok_command' if entry else 'resolve_codex_command'
                    with patch.object(web, name, return_value=None):
                        with self.assertRaisesRegex(ValueError, '程序不可用'):
                            web.begin_execution(mid, **start)
                begin.assert_not_called()
            self.assertEqual(self.history(ack['conversation_id'])[0]['initial_recipients'], [who])

    def test_prelaunch_failure_at_thread_start_does_not_requeue(self):
        for kind in ('plain', 'collaboration'):
            text = '@Codex check' if kind == 'collaboration' else 'plain'
            payload = request(text, [C], intent=kind)
            thread = Mock()
            thread.return_value.start.side_effect = RuntimeError('worker unavailable')
            with patch.object(routes.threading, 'Thread', thread):
                ack = self.send(payload)
                mid = ack['assistant_message_ids'][C]
                self.assertNotIn(mid, self.h.ACTIVE_RUNS)
                self.assertEqual(self.db.execute(
                    "SELECT status FROM workbench_messages WHERE id=?", (mid,)).fetchone()[0], 'failed')
                self.assertEqual(self.send(payload)['assistant_message_ids'], {C: mid})
                thread.assert_called_once()
                self.assertEqual(self.history(payload['conversation_id'])[0]['initial_recipients'], [C])


class Atomic(Fixture):
    def test_replay_lost_ack_new_request_and_rollback(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            payload = request('same', [C, G], managed=managed)
            self.h.send_json = Mock(side_effect=BrokenPipeError('lost'))
            before = len(self.calls)
            with self.assertRaises(BrokenPipeError), ExitStack() as stack:
                self.h.submit_message(payload, stack)
            first = self.send(payload)
            self.assertEqual(len(self.calls), before+2)
            self.assertEqual(self.send(payload), first)
            self.send(dict(payload, content='changed'), 409)
            self.send(dict(payload, recipients=[C]), 409)
            self.assertEqual(len(self.calls), before+2)
            self.db.execute("UPDATE workbench_messages SET status='completed'")
            self.db.commit()
            self.h.ACTIVE_RUNS.clear()
            again = dict(payload, request_id=uuid4().hex)
            again.pop('room_title', None)
            second = self.accept(again, [C, G])
            self.assertNotEqual(second['user_message_id'], first['user_message_id'])
            self.assertEqual(len(self.history(payload['conversation_id'])), 2)

    def test_same_id_concurrent(self):
        for managed in (True, False):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            payload = request('＠Grok hello', [G], managed=managed, intent='collaboration')
            wait = threading.Barrier(2, timeout=8)
            def submit(_):
                h = self.handler()
                h.desktop_members = self.h.desktop_members
                h.ACTIVE_RUNS = self.h.ACTIVE_RUNS
                wait.wait()
                return self.send(payload, handler=h)
            with ThreadPoolExecutor(max_workers=2) as pool:
                left, right = pool.map(submit, (1, 2))
            self.assertEqual(left['assistant_message_ids'], right['assistant_message_ids'])
        self.assertEqual(len(self.table('workbench_messages')), 4)
        self.assertEqual(len(self.calls), 2)

    def test_faults_on_first_send_roll_back_structure_and_rows(self):
        self.h.desktop_members = lambda: roster(TEAM)
        for stage in ("user", "codex", "grok", "attempt", "receipt", "fact"):
            with self.subTest(stage=stage), ExitStack() as stack:
                if stage in ("user", "codex", "grok"):
                    self.db.execute(f"""CREATE TRIGGER fail_insert AFTER INSERT ON workbench_messages
                        WHEN NEW.sender_id='{stage}' BEGIN SELECT RAISE(ABORT,'fault'); END""")
                    self.db.commit()
                    stack.callback(self.db.execute, 'DROP TRIGGER fail_insert')
                else:
                    target, name = {'attempt': (routes, 'register_entry_attempt'),
                                    'receipt': (member_scope, 'record'), 'fact': (send_facts, 'record')}[stage]
                    original = getattr(target, name)
                    def fault(*args):
                        original(*args)
                        raise sqlite3.IntegrityError(stage)
                    stack.enter_context(patch.object(target, name, side_effect=fault))
                body = (request('@codex', [C], managed=True, intent='collaboration') if stage == 'attempt'
                        else request('hello', [C, G], managed=True))
                self.send(body, 503)
                self.assertEqual(self.table('workbench_messages'), [])
                self.assertEqual(self.table('collab_attempts'), [])
                self.assertFalse(self.db.execute("""SELECT 1 FROM sqlite_master WHERE name IN
                     ('workbench_send_boundary','workbench_send_facts','shared_requests','shared_room_settings')""").fetchall())
                self.assertFalse(self.calls)
