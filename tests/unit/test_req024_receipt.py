"""A03–04. Exercise receipt reads without running the registered workers."""
from email.message import Message
from hashlib import sha256
from io import BytesIO
import json
import sqlite3
from unittest.mock import Mock, patch

from tests.unit.test_req023_send import C, G, TEAM, Fixture, request, roster


def query(payload):
    channel = 'desktop' if 'member_revision' in payload else 'web'
    return dict(receipt_version=1, channel=channel,
                **{k: v for k, v in payload.items() if k not in ('content', 'history_confirmation')})


class Receipts(Fixture):
    def post(self, body, expected=200, *, token='proof', origin='http://127.0.0.1:8765'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        h = self.h
        h.path = '/api/shared-receipt'
        h.server.server_port = 8765
        h.client_address = ('127.0.0.1', 9001)
        h.CAPABILITY_TOKEN = 'proof'
        h.headers = Message()
        h.headers['Host'] = '127.0.0.1:8765'
        h.headers['Origin'] = origin
        h.headers['X-Capability-Token'] = token
        h.headers['Content-Length'] = str(len(data))
        h.headers['Content-Type'] = 'application/json'
        h.rfile = BytesIO(data)
        h.send_json = Mock()
        h.do_POST()
        h.send_json.assert_called_once()
        code, result = h.send_json.call_args.args
        self.assertEqual(expected, code, (body, result))
        return result

    def test_read_only_before_first_write_and_compatibility(self):
        before = list(self.db.iterdump())
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            q = query(request('new', [C], managed=managed))
            old = {k: q[k] for k in ('conversation_id', 'request_id')}
            self.assertEqual(self.post(q), dict(old, channel=q['channel'], receipt_version=1, accepted=False))
            if managed:
                self.assertEqual(self.post(old), {'accepted': False})
            else:
                self.post(old, 403)
        self.assertEqual(list(self.db.iterdump()), before)
        self.assertFalse(self.calls)

    def test_tag_matches_original_dispatch_replay_and_receipt(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            payload = request('🪴核对\n＠Codex 看 @小王 的反馈', [C], managed=managed,
                              intent='collaboration', literal_marks=[dict(ordinal=2, token='@小王')])
            ack = self.accept(payload, [C])
            original = {k: v for k, v in ack.items() if k != 'recovery'}
            fields = payload.copy()
            text = fields.pop('content')
            value = json.dumps([ack['channel'], text, fields], ensure_ascii=False, separators=(',', ':'))
            self.assertEqual(ack['request_tag'], sha256(value.encode()).hexdigest())
            self.assertEqual(self.send(payload), original)
            self.send(dict(payload, content=payload['content']+'！'), 409)
            if managed:
                self.h.desktop_members = lambda: dict(roster([G]), revision='changed')
                old = {k: payload[k] for k in ('conversation_id', 'request_id')}
                self.assertEqual(self.post(old), {'accepted': True})
            before = list(self.db.iterdump())
            result = self.post(query(payload))
            self.assertEqual(result['receipt'], original)
            self.assertTrue(result['accepted'])
            self.assertNotIn(text, str(result))
            self.assertNotIn('test-account', str(result))
            self.assertEqual(list(self.db.iterdump()), before)
        self.assertEqual(len(self.calls), 2)

    def test_limits_scope_and_channel(self):
        q = query(request('one', [C]))
        self.post(q, 403, token='wrong')
        self.post(q, 403, origin='http://127.0.0.1:8764')
        self.post(b'{"request_id":1,"request_id":2}', 400)
        self.post(b'0'*100001, 413)
        for room in ('docs:private', 'api:'+'a'*32):
            self.post(dict(q, conversation_id=room), 403)
        for bad in (dict(receipt_version=True), dict(channel='desktop'), dict(content='secret'),
                    dict(request_id='.'*20), dict(conversation_id='x'*201), dict(conversation_id='\n'),
                    dict(recipients=[G, G]), dict(recipients=[[G]]), dict(literal_marks=[{}]),
                    dict(history_confirmation='token'), dict(routing_version=True), dict(intent='broken'),
                    dict(collaboration_scope=TEAM), dict(broadcast_marks=None)):
            self.post(dict(q, **bad), 409)
        self.h.desktop_members = lambda: roster(TEAM)
        self.post(q, 409)
        desktop = query(request('one', [G], managed=True))
        for bad in (dict(room_revision=True), dict(room_mode='write'), dict(room_title='x'*81),
                    dict(member_revision=''), dict(broadcast_marks=[])):
            self.post(dict(desktop, **bad), 409)
        with patch.object(self.h, 'connect_workbench', side_effect=sqlite3.OperationalError('private')):
            self.assertNotIn('private', str(self.post(desktop, 503)))
        self.assertFalse(self.calls)

    def test_same_identifier_and_different_metadata(self):
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            payload = request('private', [C], managed=managed)
            self.accept(payload, [C])
            q = query(payload)
            for change in (dict(recipients=[G]), dict(conversation_id='different'),
                           dict(literal_marks=[dict(ordinal=1, token='@x')])):
                self.post(dict(q, **change), 409)
        self.assertEqual(len(self.calls), 2)

    def test_bad_links_do_not_become_misses(self):
        faults = [
            "UPDATE workbench_messages SET sender_id='user' WHERE sender_id='codex'",
            "UPDATE workbench_messages SET content='corrupt' WHERE sender_id='user'",
            "UPDATE workbench_send_facts SET seal='corrupt'",
            "DELETE FROM workbench_send_facts",
        ]
        for managed in (False, True):
            self.h.desktop_members = lambda: roster(TEAM) if managed else None
            for sql in faults + (["UPDATE shared_requests SET audience='{}'"] if managed else []):
                with self.subTest(managed=managed, sql=sql):
                    payload = request('private', [C], managed=managed)
                    self.accept(payload, [C])
                    with self.db:
                        self.db.execute(sql)
                    self.assertNotIn('private', str(self.post(query(payload), 409)))
        self.assertEqual(len(self.calls), 9)

    def test_missing_user_link_prevents_an_unsafe_retry_in_that_room_only(self):
        payload = request('first', [C])
        self.accept(payload, [C])
        self.db.execute('DELETE FROM workbench_send_facts')
        self.db.commit()
        self.post(query(payload), 409)
        other = query(request('new', [C]))
        self.assertFalse(self.post(other)['accepted'])
        self.assertEqual(len(self.calls), 1)

    def test_lost_request_identity_after_a_clean_miss(self):
        # Original is allowed to arrive AFTER the query, before the user's retry.
        faults = ["UPDATE workbench_send_facts SET " + field for field in (
            "request_id='other_wrong_identifier'", "channel='other'", "request_id=NULL", "channel='desktop'")]
        faults.append('DELETE FROM workbench_send_facts')
        for i, fault in enumerate(faults):
            with self.subTest(fault=fault):
                payload = request('late', [C], room='fault-' + str(i))
                self.assertFalse(self.post(query(payload))['accepted'])
                ack = self.accept(payload, [C])
                self.h.ACTIVE_RUNS.clear()
                with self.db:
                    self.db.execute("""UPDATE workbench_messages SET status='completed', content='ok'
                                       WHERE id=?""", (ack['assistant_message_ids'][C],))
                    self.db.execute(fault + " WHERE user_message_id=?",
                                    (ack['user_message_id'],))
                before = list(self.db.iterdump())
                self.post(query(payload), 409)
                self.send(payload, 409)
                self.assertEqual(list(self.db.iterdump()), before)
                self.assertFalse(self.post(query(request('other', [C])))['accepted'])
        self.assertEqual(len(self.calls), len(faults))

    def test_unrelated_identical_text_is_not_a_duplicate(self):
        first = request('again', [C])
        ack = self.accept(first, [C])
        self.h.ACTIVE_RUNS.clear()
        with self.db:
            self.db.execute("""UPDATE workbench_messages SET status='completed', content='ok'
                               WHERE id=?""", (ack['assistant_message_ids'][C],))
        second = request('again', [C], room=first['conversation_id'])
        self.assertFalse(self.post(query(second))['accepted'])
        next_ack = self.accept(second, [C])
        self.assertNotEqual(next_ack['user_message_id'], ack['user_message_id'])
        self.assertTrue(self.post(query(first))['accepted'])
        self.assertEqual(len(self.calls), 2)
