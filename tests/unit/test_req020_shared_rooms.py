"""Shared room admission and updates. The HTTP fixture uses an isolated temporary database."""
from contextlib import closing
import sqlite3
import unittest
from unittest.mock import patch

from tests.unit import test_req020_members as fixture
from workbench.storage import shared_rooms as rooms


class RoomTests(unittest.TestCase):
    setUp = fixture.SharedTests.setUp
    register = fixture.SharedTests.register
    submit = fixture.SharedTests.submit

    def first(self, room="first", title="讨论", mode="project"):
        return dict(fixture.request([fixture.C]), conversation_id=room,
                    room_title=title, room_mode=mode, room_revision=1)

    def save(self, room='first', **changes):
        return rooms.save(fixture.web.connect_workbench, dict(conversation_id=room, **changes))

    def finish(self):
        self.h.ACTIVE_RUNS.clear()
        with closing(fixture.web.connect_workbench()) as db, db:
            db.execute("UPDATE workbench_messages SET status='completed' WHERE status='pending'")

    def listing(self):
        return {item['conversation_id']: item for item in fixture.web.fetch_conversations()}

    def test_first_send_atomic_and_replay_preserves_updates(self):
        req = self.first(title=' 名称 ')
        with patch.object(fixture.members, 'record', side_effect=sqlite3.OperationalError):
            self.assertEqual(self.submit(req)[0], 503)
        self.assertEqual(self.listing(), {})
        with closing(fixture.web.connect_workbench()) as db:
            self.assertEqual(rooms.permission(db, "first"), ("none", 0))
        check = dict(conversation_id='first', request_id=req['request_id'])
        self.assertFalse(rooms.receipt(fixture.web.connect_workbench, check)['accepted'])
        status, ack = self.submit(req)
        self.assertTrue(rooms.receipt(fixture.web.connect_workbench, check)['accepted'])
        other = dict(check, conversation_id='other')
        self.assertFalse(rooms.receipt(fixture.web.connect_workbench, other)['accepted'])
        self.assertEqual(status, 202)
        original = self.listing()['first']
        self.assertEqual(original['room_title'], '名称')
        self.save(room_mode='read', room_revision=1)
        self.save(room_title='重命名', title_revision=1)
        self.assertEqual(self.submit(req)[1]['user_message_id'], ack['user_message_id'])
        self.assertEqual(self.thread.call_count, 1)
        self.assertEqual(self.listing()['first'], dict(original, room_title='重命名', title_revision=2,
                                                       room_mode='read', room_revision=2))
        self.assertRaises(ValueError, self.save, room_title='迟到', title_revision=1)
        self.assertRaises(ValueError, self.save, room_mode='none', room_revision=1)
        self.assertRaises(ValueError, self.save, room_title='混写', title_revision=2, room_mode='project')
        self.assertEqual(self.listing()['first']['room_mode'], 'read')

    def test_three_distinct_limits_no_identity_transfer(self):
        modes = ('project', 'read', 'none')
        for room in modes:
            self.assertEqual(self.submit(self.first(room, '同名', room))[0], 202)
        saved = self.listing()
        self.assertEqual({key: item['room_mode'] for key, item in saved.items()}, {key: key for key in modes})
        self.save('project', room_mode='none', room_revision=1)
        self.save('project', room_mode='project', room_revision=2)
        with closing(fixture.web.connect_workbench()) as db:
            self.assertEqual(rooms.permission(db, 'project'), ('project', 3))
            self.assertEqual(rooms.permission(db, 'none'), ('none', 1))
            self.assertEqual(rooms.permission(db, 'read'), ('read', 1))
            with patch.object(rooms, '_binding', 'other-project'):
                self.assertEqual(rooms.permission(db, 'project'), ('none', 0))
                self.assertNotIn('room_title', self.listing()['project'])
        self.finish()
        stale = self.first('project')
        del stale['room_title']
        status, message = self.submit(stale)
        self.assertEqual(status, 409)
        self.assertIn("对话设置", message['error'])
        self.assertEqual(self.thread.call_count, 3)

    def test_old_room_no_implicit_upgrade_or_legacy_write(self):
        self.current['files'] = {fixture.C:'write'}
        self.assertEqual(self.submit(fixture.request([fixture.C]))[0], 202)
        self.finish()
        self.assertEqual(self.submit(self.first("room"))[0], 409)
        self.assertEqual(self.submit(fixture.request([fixture.C], files_mode='write'))[0], 409)
        saved = self.save('room', room_title='旧记录', title_revision=0)
        self.assertEqual((saved['room_mode'], saved['room_revision']), ('none', 0))
        self.save('room', room_mode='read', room_revision=0)
        self.assertEqual(self.submit(fixture.request([fixture.C],files_mode='write'))[0],409)
        self.assertEqual(self.submit(fixture.request([fixture.C],room_mode='read',room_revision=1))[0],202)

    def test_unified_policy_requires_room_even_on_first_legacy_request(self):
        self.current.update(files={fixture.C: 'write', fixture.G: 'write'}, project_files='write')
        for mode in ('none', 'read', 'write'):
            for body in (fixture.request([fixture.C], files_mode=mode),
                         fixture.request([fixture.C], '@Codex test', files_mode=mode,
                                         collaboration_scope=[fixture.C, fixture.G])):
                status, message = self.submit(body)
                self.assertEqual(status, 409)
                self.assertIn('刷新页面', message['error'])
                self.assertNotIn('history_confirmation', message)
        self.assertFalse(self.thread.called)
        with closing(fixture.web.connect_workbench()) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM workbench_messages').fetchone()[0], 0)
        self.assertEqual(self.submit(self.first('room'))[0], 202)

    def test_old_receipt_replay_does_not_resume_pre_upgrade_grant(self):
        self.current.update(files={fixture.C: 'write', fixture.G: 'write'})
        old = fixture.request([fixture.C], '@Codex test', files_mode='write',
                              collaboration_scope=[fixture.C, fixture.G])
        status, receipt = self.submit(old)
        self.assertEqual(status, 202)
        job = 'entry-' + str(receipt['assistant_message_ids'][fixture.C])
        with closing(fixture.web.connect_workbench()) as db:
            previous = fixture.members.for_job(db, self.current, job)
            self.assertRaises(ValueError, fixture.members.recheck, db, 'room', None, previous)
            self.current['project_files'] = 'write'
            self.assertRaises(ValueError, fixture.members.recheck, db, 'room', self.current, previous)
            self.assertRaises(ValueError, fixture.members.for_job, db, self.current, job)
        self.assertEqual(self.submit(old)[1]['assistant_message_ids'], receipt['assistant_message_ids'])
        self.assertEqual(self.thread.call_count, 1)

    def test_narrowing_stops_new_calls_before_prior_action_finishes(self):
        self.assertEqual(self.submit(self.first())[0], 202)
        with closing(fixture.web.connect_workbench()) as db:
            self.assertEqual(rooms.permission(db, 'first'), ('project', 1))
            with patch.object(rooms, 'permission_lock') as gate:
                # Inspect the instant a settings writer would wait on a running tool.
                gate.__enter__.side_effect = lambda: self.assertRaises(ValueError, rooms.permission, db, 'first')
                self.save(room_mode='none', room_revision=1)
                gate.__enter__.assert_called_once()
            self.assertEqual(rooms.permission(db, 'first'), ('none', 2))

    def test_interrupted_permission_save_survives_restart_only_in_that_room(self):
        for room in ('first', 'other'):
            self.assertEqual(self.submit(self.first(room))[0], 202)
        self.save(room_mode='read', room_revision=1)
        self.assertRaises(ValueError, self.save, room_mode='none', room_revision=1)
        self.assertNotIn('room_unconfirmed', self.listing()['first'])
        # Abort after the new setting has been written but before the hold clears.
        with closing(fixture.web.connect_workbench()) as db, db:
            db.execute("""CREATE TRIGGER lost_save BEFORE DELETE ON shared_room_pending
                          BEGIN SELECT RAISE(ABORT, 'interrupted'); END""")
        with patch.object(rooms, '_unconfirmed', set()):
            self.assertRaises(sqlite3.Error, self.save, room_mode='none', room_revision=2)

        # Reopen the database without any process-local holds.
        with patch.object(rooms, '_unconfirmed', set()), closing(fixture.web.connect_workbench()) as db:
            self.assertRaises(ValueError, rooms.permission, db, 'first')
            self.assertEqual(rooms.permission(db, 'other'), ('project', 1))
            with db:
                db.execute('DROP TRIGGER lost_save')
            self.save(room_title='重命名', title_revision=1)
            self.assertRaises(ValueError, self.save, room_mode='project', room_revision=1)
            listed = self.listing()
            self.assertTrue(listed['first']['room_unconfirmed'])
            self.assertEqual(listed['first']['room_mode'], 'none')
            self.assertNotIn('room_unconfirmed', listed['other'])
            self.assertRaises(ValueError, rooms.permission, db, 'first')
            # Explicitly retaining the prior mode still invalidates old requests.
            self.save(room_mode='read', room_revision=2)
        with closing(fixture.web.connect_workbench()) as db:
            self.assertEqual(rooms.permission(db, 'first'), ('read', 3))
            self.assertNotIn('room_unconfirmed', self.listing()['first'])

    def test_no_durable_hold_reports_unchanged_setting_and_blocks_locally(self):
        self.assertEqual(self.submit(self.first())[0], 202)
        with patch.object(rooms, '_unconfirmed', set()), closing(fixture.web.connect_workbench()) as db:
            with patch.object(rooms, '_mark_pending', side_effect=sqlite3.OperationalError):
                with self.assertRaisesRegex(ValueError, '未修改原权限'):
                    self.save(room_mode='none', room_revision=1)
            self.assertRaises(ValueError, rooms.permission, db, 'first')
            self.assertTrue(self.listing()['first']['room_unconfirmed'])
            self.assertEqual(db.execute("SELECT mode FROM shared_room_settings").fetchone()[0], 'project')
            self.save(room_mode='none', room_revision=1)
            self.assertEqual(rooms.permission(db, 'first'), ('none', 2))

    def test_full_width_space_in_room_title(self):
        self.assertEqual(self.submit(self.first(title=" 文件　核对 "))[0], 202)
        self.assertEqual(self.listing()['first']['room_title'], "文件　核对")

    def test_invalid_settings_and_unknown_update_hold_tools(self):
        for invalid in ('字'*81, "x\ny", "x\u2028y", "x\u200by", 42):
            self.assertEqual(self.submit(self.first(title=invalid))[0], 409)
        for change in (dict(room_revision=True), dict(room_mode='write'), dict(files_mode='write')):
            self.assertEqual(self.submit(dict(self.first(), **change))[0], 409)
        self.assertEqual(self.listing(), {})
        self.assertRaises(ValueError, self.save, room_mode='read', room_revision=0)
        self.assertEqual(self.submit(self.first(title='字'*80))[0], 202)
        with patch.object(rooms, '_unconfirmed', set()):
            with patch.object(rooms, '_create', side_effect=sqlite3.OperationalError):
                self.assertRaises(sqlite3.Error, self.save, room_mode='none', room_revision=1)
            with closing(fixture.web.connect_workbench()) as db:
                self.assertRaises(ValueError, rooms.permission, db, "first")
                self.assertTrue(self.listing()['first']['room_unconfirmed'])
                self.save(room_mode='none',room_revision=1)
                self.assertEqual(rooms.permission(db, "first"), ('none', 2))
                with db:
                    db.execute("UPDATE shared_room_settings SET mode='invalid'")
                self.assertRaises(ValueError, rooms.permission, db, "first")
                self.assertTrue(self.listing()['first']['room_invalid'])
