"""History and prompt context must describe only proven initial recipients."""
from contextlib import closing
import json
import sqlite3
from uuid import uuid4

from tests.unit.test_req023_send import C, D, G, TEAM, Fixture, request, roster
from workbench.collaboration import member_scope
from workbench.desktop.focus import include_reply
from workbench.storage import send_facts, web_store
from workbench.storage.database_schema import ensure_schema


class History(Fixture):
    def old_user(self, room, recipient, text='old'):
        return self.db.execute("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES (?,'user',?,?,'2026','completed')""", (room, recipient, text)).lastrowid

    def setUp(self):
        super().setUp()
        self.payload = dict(content='old', request_id='room-old-request', recipients=[C, G],
                            member_revision='test', room_mode='read', room_revision=1)
        self.group = member_scope.request_scope(roster(TEAM), self.payload)

    def old_schema(self):
        member_scope.prepare(self.db, 'old', self.payload, self.group, roster(TEAM))
        self.db.commit()

    def old_pair(self, room):
        uid = self.old_user(room, 'all')
        ids = {sender: self.db.execute("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES (?,?,'user','ok','2026','completed')""", (room, sender)).lastrowid for sender in (C, G)}
        member_scope.record(self.db, room, dict(self.payload, request_id=uuid4().hex),
                            self.group, uid, ids, False)
        return uid, ids

    def unknown(self, room):
        row, = self.history(room)
        self.assertEqual((row['recipient_state'], row['initial_recipients'], row['intent'],
                          row['recipient_name']), ('unknown', None, None, '当时收件人不详'))
        marker = '[user → 收件范围未知]'
        self.assertEqual(marker in self.prompt(room, include_project=False), row['status'] == 'completed')

    def test_old_without_receipt_table_and_first_write_do_not_rewrite_history(self):
        self.old_user('old-single', C, '@Grok')
        self.old_user('old-all', 'all')
        self.old_user('old-alias', 'not-a-member')
        self.db.commit()
        self.unknown('old-all')
        self.unknown('old-alias')
        row, = self.history('old-single')
        self.assertEqual((row['initial_recipients'], row['intent']), ([C], None))
        self.assertNotIn('workbench_send_facts', [r[0] for r in self.db.execute('SELECT name FROM sqlite_master')])
        before = self.table('workbench_messages')
        self.accept(request('new', [G]), [G])
        self.assertEqual(self.history('old-single'), [row])
        self.assertEqual(self.table('workbench_messages')[:3], before)
        self.assertEqual(self.table('workbench_send_boundary')[0][1], 3)
        self.old_user('late-user', C)
        self.db.commit()
        self.unknown('late-user')
        self.unknown('old-all')

    def test_old_pair_and_ambiguous_receipts(self):
        self.old_schema()
        for key in ('good', 'broken', 'foreign', 'status', 'reused', 'duplicate', 'repeat-key',
                    'negative', 'bool', 'one-child', 'recipient', 'unknown', 'job'):
            with self.subTest(key=key), self.db as db:
                uid, ids = self.old_pair(key)
                data, = db.execute('SELECT receipt FROM shared_requests WHERE room=?', (key,)).fetchone()
                ack = json.loads(data)
                if key == 'good':
                    continue
                if key == 'broken':
                    db.execute("DELETE FROM workbench_messages WHERE id=?", (ids[C],))
                if key == 'foreign':
                    db.execute("UPDATE workbench_messages SET conversation_id='other' WHERE id=?", (ids[G],))
                if key == 'recipient':
                    db.execute("UPDATE workbench_messages SET recipient_id='codex' WHERE id=?", (uid,))
                if key == 'status':
                    db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (uid,))
                if key == 'reused':
                    ack['assistant_message_ids'][G] = ids[C]
                if key == 'negative':
                    ack['assistant_message_ids'][G] = -1
                if key == 'bool':
                    ack['assistant_message_ids'][C] = True
                if key == 'unknown':
                    ack['recipients'][0] = 'other'
                if key == 'one-child':
                    del ack['assistant_message_ids'][C]
                if key == 'job':
                    db.execute("UPDATE shared_requests SET job='entry-other' WHERE room=?", (key,))
                if key == 'duplicate':
                    db.execute("""INSERT INTO shared_requests SELECT 'dup',room,fingerprint,job,audience,receipt
                                  FROM shared_requests WHERE room=?""", (key,))
                data = json.dumps(ack)
                if key == 'repeat-key':
                    data = '{"user_message_id":1,' + data[1:]
                db.execute('UPDATE shared_requests SET receipt=? WHERE room=?', (data, key))
                db.commit()
                self.unknown(key)
        self.assertEqual(self.history('good')[0]['initial_recipients'], [C, G])
        self.accept(request('new', [C, G]), [C, G])
        self.assertEqual(self.history('good')[0]['initial_recipients'], [C, G])

    def test_old_receipt_cannot_borrow_a_different_members_reply(self):
        self.old_schema()
        room = 'other-exchange'
        with self.db as db:
            uid, ids = self.old_pair(room)
            later = self.old_user(room, D, 'second question')
            unrelated = db.execute("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (?,?,'user','later reply','2026','completed')""", (room, D)).lastrowid
            original, = db.execute("SELECT receipt FROM shared_requests WHERE room=?", (room,)).fetchone()
        changed = json.loads(original)
        changed.update(recipients=[C, D], assistant_message_ids={C: ids[C], D: unrelated})
        with closing(send_facts.HistoryReader(self.path)) as reader:
            for raw, expected in [(original, [C, G]), (json.dumps(changed), None), (original, [C, G])]:
                with self.db as db:
                    db.execute('UPDATE shared_requests SET receipt=? WHERE room=?', (raw, room))
                before = self.path.read_bytes()
                rows = {r['id']: r for r in self.history(room, reader)}
                self.assertEqual(rows[uid]['initial_recipients'], expected)
                self.assertEqual(rows[later]['initial_recipients'], [D])
                prompt = self.prompt(room, include_project=False)
                label = 'codex, grok' if expected else '收件范围未知'
                self.assertIn(f'[user → {label}]\nold', prompt)
                self.assertNotIn('[user → codex, deepseek-harness]', prompt)
                self.assertEqual(self.path.read_bytes(), before)

    def test_desktop_receipt_must_agree_with_its_original_audience(self):
        self.h.desktop_members = lambda: roster(TEAM)
        self.accept(request('plain', [C, G], managed=True, room='pair'), [C, G])
        self.accept(request('@Grok task', [G], intent='collaboration',
                            managed=True, room='entry'), [G])
        saved = dict(self.db.execute('SELECT room,audience FROM shared_requests'))
        for legacy in (False, True):
            if legacy:
                with self.db as db:
                    db.execute('DROP TABLE workbench_send_facts')
                    db.execute('DROP TABLE workbench_send_boundary')
            for room, expected in [('pair', [C, G]), ('entry', [G])]:
                raw = saved[room]
                self.assertEqual(self.history(room)[0]['initial_recipients'], expected)
                invalid = ['[]', '{}', 'null', '{', '{"members":["grok"],"members":["grok"]}']
                for names in ([C, D], [C, G, G], [C, G, 'other'], [None], [], G):
                    invalid.append(json.dumps(dict(json.loads(raw), members=names)))
                if room == 'pair':
                    invalid.extend(json.dumps(dict(json.loads(raw), members=m)) for m in ([G, C], TEAM))
                for value in invalid:
                    with self.subTest(legacy=legacy, room=room, scope=value), self.db as db:
                        db.execute('UPDATE shared_requests SET audience=? WHERE room=?', (value, room))
                        db.commit()
                        self.unknown(room)
                with self.db as db:
                    db.execute('UPDATE shared_requests SET audience=? WHERE room=?', (raw, room))
                self.assertEqual(self.history(room)[0]['initial_recipients'], expected)

    def test_proven_legacy_collaboration_requires_unchanged_entry(self):
        self.h.desktop_members = lambda: roster(TEAM)
        self.accept(request('@Codex @Grok task', [C], intent='collaboration', room='legacy',
                            managed=True), [C])
        with self.db as db:
            db.execute('DROP TABLE workbench_send_facts')
            db.execute('DROP TABLE workbench_send_boundary')
        row, = self.history('legacy')
        self.assertEqual((row['initial_recipients'], row['intent']), ([C], 'collaboration'))
        with self.db as db:
            db.execute("UPDATE collab_attempts SET instruction='different'")
        self.unknown('legacy')

    def test_accepted_list_survives_change_of_members_and_terminal_state(self):
        for managed in (True, False):
            for state in ('completed', 'failed', 'cancelled'):
                with self.subTest(managed=managed, state=state):
                    self.h.desktop_members = lambda: roster(TEAM) if managed else None
                    room = uuid4().hex
                    payload = request('retained', [C, G], room=room, managed=managed)
                    ack = self.accept(payload, [C, G])
                    self.h.desktop_members = lambda: roster([D])
                    with self.db as db:
                        db.execute("UPDATE workbench_messages SET status=? WHERE id=?",
                                   (state, ack['assistant_message_ids'][G]))
                    ensure_schema(self.path)
                    row, = self.history(room)
                    self.assertEqual(row['recipient_name'], 'Codex、Grok')
                    self.assertIn('[user → codex, grok]\nretained', self.prompt(room, include_project=False))

    def test_reopen_page_window_bridge_and_filtered_prompt(self):
        (self.tmp / 'AGENTS.md').write_text('fixture', encoding='utf-8')
        (self.tmp / 'specs').mkdir()
        (self.tmp / 'specs' / 'README.md').write_text('fixture', encoding='utf-8')
        room = 'thread'
        ack = self.accept(request('subset', [C, G], room=room), [C, G])
        uid = ack['user_message_id']
        with self.db as db:
            db.execute("""INSERT INTO messages (id,conversation_id,sender_id,recipient_id,content,created_at)
                VALUES (?,'thread','user','codex','bridge','2026')""", (uid,))
            db.execute("UPDATE workbench_messages SET status='completed'")
            self.old_user('other', C, 'private-other')
        rows = web_store.fetch_messages(room, 12, open_database=self.connect)
        bridge, = [row for row in rows if row['source'] == 'bridge']
        self.assertNotIn('initial_recipients', bridge)
        self.assertNotIn('subset', self.prompt(room))
        self.assertIn('bridge', self.prompt(room))
        managed = self.prompt(room, include_project=False, include_bridge=False)
        self.assertIn('[user → codex, grok]\nsubset', managed)
        self.assertNotIn('private-other', managed)
        self.assertNotIn('bridge', managed)
        self.h.ACTIVE_RUNS.clear()
        self.accept(request('@Grok work', [G], room=room, intent='collaboration'), [G])
        self.assertIn('[user → grok]\n@Grok work', self.prompt(room))
        with self.db as db:
            db.executemany("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES ('thread','grok','user',?,'2027','completed')""", [(str(i),) for i in range(505)])
        page = web_store.fetch_messages(room, 500, open_database=self.connect)
        self.assertNotIn(uid, [m['id'] for m in page])
        include_reply(page, self.connect, dict(conversation=room, target=uid))
        self.assertEqual((page[0]['id'], page[0]['initial_recipients']), (uid, [C, G]))
        self.assertNotIn('subset', self.prompt(room, include_project=False))
        self.assertNotIn('work', self.prompt(room, include_project=False))

    def test_broken_facts_must_not_fall_back_to_recipient_or_legacy_receipt(self):
        self.h.desktop_members = lambda: roster(TEAM)
        payload = request('exact', [C], room='new', managed=True)
        self.accept(payload, [C])
        for statement in (
                "UPDATE workbench_send_facts SET version=5",
                "UPDATE workbench_send_facts SET channel='other'",
                "UPDATE workbench_send_facts SET intent='collaboration'",
                "UPDATE workbench_send_facts SET conversation_id='other'",
                "UPDATE workbench_send_facts SET seal='x'",
                "UPDATE workbench_send_boundary SET old_max=42",
                "UPDATE shared_requests SET receipt='{}'",
                "UPDATE shared_requests SET room='other'",
                "UPDATE shared_requests SET fingerprint='other'",
                "UPDATE workbench_messages SET content='other' WHERE sender_id='user'",
                "DELETE FROM workbench_send_facts",
                "DROP TABLE workbench_send_facts",
                "DROP TABLE workbench_send_boundary"):
            with self.subTest(statement=statement):
                with self.db as db:
                    db.execute("SAVEPOINT intact")
                    db.execute(statement)
                    row = dict(db.execute("""SELECT *, 'workbench' AS source FROM workbench_messages
                                              WHERE sender_id='user'""").fetchone())
                    send_facts.annotate(db, [row], 'new')
                    self.assertEqual(row['recipient_state'], 'unknown')
                    db.execute('ROLLBACK TO intact')
        with self.db as db:
            db.execute('DELETE FROM workbench_send_facts')
        self.send(payload, 409)
        self.assertEqual(len(self.calls), 1)
        self.unknown('new')

    def test_pure_legacy_polling_one_scan_then_invalidate_on_change(self):
        self.old_schema()
        with self.db:
            for room in ['old'] * 800 + ['other'] * 500:
                self.old_pair(room)
        before = self.path.read_bytes()
        with closing(send_facts.HistoryReader(self.path)) as reader:
            statements = []
            reader.db.set_trace_callback(statements.append)
            def poll(expected, room='old'):
                statements.clear()
                rows = self.history(room, reader)
                self.assertGreater(len(rows), 160)
                self.assertEqual([row['initial_recipients'] for row in rows], [expected] * len(rows))
                self.assertFalse(reader.db.in_transaction)
                self.assertLessEqual(sum('FROM workbench_messages WHERE id IN' in s for s in statements), 1)
                return sum('FROM shared_requests WHERE room=' in s for s in statements)
            self.assertEqual(poll([C, G]), 1)
            self.assertEqual(poll([C, G], 'other'), 1)
            self.assertEqual(poll([C, G]), 0)
            self.assertEqual(poll([C, G], 'other'), 0)
            self.assertTrue(all(len(page) <= 167 for page in reader.cached.values()))
            self.assertEqual(self.path.read_bytes(), before)
            with self.assertRaises(sqlite3.OperationalError):
                reader.db.execute("DELETE FROM shared_requests")
            reader.db.rollback()
            with self.db as db:
                db.execute("UPDATE shared_requests SET receipt='{}' WHERE room='old'")
            self.assertEqual(poll(None), 1)
            self.assertEqual(poll(None), 0)

    def test_new_evidence_and_prompt_use_bounded_lookups(self):
        self.h.desktop_members = lambda: roster(TEAM)
        payload = request('only-one', [C, G], managed=True)
        ack = self.accept(payload, [C, G])
        room = ack['conversation_id']
        with self.db as db:
            db.executemany("""INSERT INTO shared_requests
                SELECT ?, 'other',fingerprint,NULL,audience,receipt FROM shared_requests WHERE request_id=?""",
                           [(str(i), payload['request_id']) for i in range(1200)])
        statements = []
        def traced(**options):
            db = original(**options)
            db.set_trace_callback(statements.append)
            return db
        original = self.connect
        self.connect = traced
        try:
            with closing(send_facts.HistoryReader(self.path)) as reader:
                reader.db.set_trace_callback(statements.append)
                self.assertEqual(self.history(room, reader)[0]['id'], ack['user_message_id'])
            self.assertIn('[user → codex, grok]', self.prompt(room, include_project=False))
        finally:
            self.connect = original
        for table in ('workbench_send_facts', 'shared_requests'):
            queries = [s for s in statements if 'FROM ' + table + ' WHERE' in ' '.join(s.split())]
            self.assertEqual(len(queries), 2)
            for statement in queries:
                plan = self.db.execute('EXPLAIN QUERY PLAN ' + statement).fetchall()
                self.assertTrue(all('SEARCH' in row[-1] for row in plan), plan)
        plan = self.db.execute("""EXPLAIN QUERY PLAN SELECT job,receipt,audience
                                  FROM shared_requests WHERE room=?""", (room,)).fetchall()
        self.assertIn('idx_shared_request_room', plan[0][-1])
