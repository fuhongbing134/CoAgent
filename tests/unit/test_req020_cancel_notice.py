"""Stopping an ordinary reply never hides or reverses a confirmed file change."""
from contextlib import closing
from dataclasses import replace
from functools import partial
import json
import os
import threading
import unittest

from tests.unit import test_req020_tool_activity as fixture
from workbench.execution import web_runs
from workbench.prompts.context import build_agent_prompt
from workbench.storage import web_store


@unittest.skipUnless(os.name == 'nt', 'Windows desktop only')
class CancelNoticeTests(unittest.TestCase):
    def setUp(self):
        self.sample = fixture.ActivityLedgerTests()
        self.addCleanup(self.sample.doCleanups)
        self.sample.setUp()
        self.connect = partial(web_store.connect_workbench, DB_PATH=self.sample.ledger)
        self.open = partial(web_store.open_database, DB_PATH=self.sample.ledger)
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO workbench_messages VALUES
                (1,'room','codex','user','','now','pending')""")

    def fetch(self):
        message, = web_store.fetch_messages('room', 10, open_database=self.open)
        self.assertEqual(message['status'], 'cancelled')
        return message['content']

    def request_stop(self, ex, connect=None):
        run = dict(execution=ex, agent_id='codex', conversation_id='room', state_lock=threading.RLock())
        self.assertTrue(web_runs.stop_active_run(1, DB_PATH=self.sample.ledger, active_run=lambda mid: run,
            connect_workbench=connect or self.connect, utc_now=web_store.utc_now))

    def stop(self, ex):
        # The tool process has returned. Its journal is still pending verification.
        self.request_stop(ex)
        self.assertFalse(web_store.update_workbench_message(1, 'late answer', 'completed',
            token=ex.token, COLLAB_CONTEXT=None, connect_workbench=self.connect))
        self.before_finish = self.fetch()

    def next_prompt(self):
        return build_agent_prompt('room', 'codex', 2, 'next', self.sample.fx.project,
            open_database=self.open, max_messages=10, max_message_chars=500,
            include_project=False, include_bridge=False)

    def check_stop_before_reply(self, status):
        def interrupt(ex):
            def before_message_transaction():
                # The real cancel transaction committed, but the stop handler has
                # not acquired its second write lock yet. Let the worker go first.
                with closing(self.open()) as db:
                    row = db.execute("""SELECT r.cancel_requested,m.status FROM execution_runs r
                        JOIN workbench_messages m ON m.id=r.source_message_id""").fetchone()
                    self.assertEqual(tuple(row), (1, 'pending'))
                self.late_result = web_store.update_workbench_message(1, 'late payload', status,
                    token=ex.token, COLLAB_CONTEXT=None, connect_workbench=self.connect)
                self.during_stop = self.next_prompt()
                return self.connect()
            self.request_stop(ex, before_message_transaction)

        self.sample.exercise([('read_file', {}), ('edit_file', dict(text='replacement'))], interrupt)
        self.assertEqual(self.sample.fx.file.read_bytes(), b'replacement')
        with closing(self.open()) as db:
            row = db.execute("""SELECT r.state,m.status,m.content FROM execution_runs r
                JOIN workbench_messages m ON m.id=r.source_message_id""").fetchone()
        self.assertEqual((tuple(row), 'late payload' in self.during_stop, 'late payload' in self.next_prompt()),
                         (('cancelled', 'cancelled', '已停止。'), False, False))
        self.assertIs(self.late_result, False)
        self.assertIn('实际改动未自动回退', self.fetch())

    def test_stop_intent_before_late_completed_reply(self):
        self.check_stop_before_reply('completed')

    def test_stop_intent_before_late_error(self):
        self.check_stop_before_reply('failed')

    def check_cancel_with_release_error(self, fail_release, *, unknown=False):
        def finish(ex):
            def delayed_stop():
                with closing(self.connect()) as db, db:
                    self.assertEqual(db.execute("SELECT cancel_requested FROM execution_runs").fetchone()[0], 1)
                    if unknown:
                        ex.result = replace(ex.result, exit_evidence='unknown')
                    elif fail_release:
                        db.execute("CREATE TRIGGER reject_release BEFORE UPDATE OF state ON execution_domains "
                                   "WHEN NEW.state='idle' BEGIN SELECT RAISE(ABORT,'release fault'); END")

                first_read = True

                def status_read():
                    nonlocal first_read
                    if first_read and not fail_release:
                        first_read = False
                        raise OSError('status read fault')
                    return self.connect()

                with self.assertLogs(level='ERROR'):
                    self.assertFalse(web_runs.finish_execution(1, active_run=lambda mid: dict(execution=ex),
                                                             connect_workbench=status_read))
                return self.connect()
            self.request_stop(ex, delayed_stop)

        self.sample.exercise([('read_file', {}), ('edit_file', dict(text='replacement'))], finish=finish)
        self.assertEqual(self.sample.fx.file.read_bytes(), b'replacement')
        shown = self.fetch()
        self.assertIn('已停止。', shown)
        self.assertIn('请核对运行状态', shown)
        self.assertIn('文件操作结果待核对' if fail_release else '实际改动未自动回退', shown)
        self.assertNotIn('请核对运行状态', self.next_prompt())
        web_store.initialize_workbench_tables(DB_PATH=self.sample.ledger,
            connect_workbench=self.connect, existing_only=True)
        self.assertEqual(shown, self.fetch())

    def test_unknown_exit_during_stop_preserves_uncertain_file_notice(self):
        self.check_cancel_with_release_error(True, unknown=True)

    def test_release_fault_during_stop_preserves_uncertain_file_notice(self):
        self.check_cancel_with_release_error(True)

    def test_status_read_error_during_stop_preserves_verified_file_notice(self):
        self.check_cancel_with_release_error(False)

    def test_normal_reply_remains_in_shared_context(self):
        def reply(ex):
            web_store.update_workbench_message(1, 'accepted', 'completed',
                token=ex.token, COLLAB_CONTEXT=None, connect_workbench=self.connect)

        self.sample.exercise([], reply)
        message, = web_store.fetch_messages('room', 10, open_database=self.open)
        self.assertEqual(message['file_observation'], '未调用文件工具')
        self.assertNotIn('未调用文件工具', self.next_prompt())
        self.assertEqual((message['status'], message['content']), ('completed', 'accepted'))
        self.assertIn('accepted', self.next_prompt())

    def test_reply_committed_first_is_not_retracted_by_a_later_stop(self):
        def reply_first(ex):
            web_store.update_workbench_message(1, 'accepted', 'completed',
                token=ex.token, COLLAB_CONTEXT=None, connect_workbench=self.connect)
            self.assertIn('accepted', self.next_prompt())
            self.request_stop(ex)

        self.sample.exercise([], reply_first)
        message, = web_store.fetch_messages('room', 10, open_database=self.open)
        self.assertEqual((message['status'], message['content']), ('completed', 'accepted'))
        self.assertIn('accepted', self.next_prompt())

    def test_real_edit_then_stop_and_reopen_preserve_only_the_host_notice(self):
        self.sample.exercise([('read_file', {}), ('edit_file', dict(text='replacement'))], self.stop)
        self.assertEqual(self.sample.fx.file.read_bytes(), b'replacement')
        self.assertIn('待核对', self.before_finish)
        shown = self.fetch()
        self.assertIn('已停止。', shown)
        self.assertIn('已修改', shown)
        self.assertIn('实际改动未自动回退', shown)
        for secret in ('a.txt', 'original', 'replacement', 'late answer'):
            self.assertNotIn(secret, shown)
        web_store.initialize_workbench_tables(DB_PATH=self.sample.ledger,
            connect_workbench=self.connect, existing_only=True)
        self.assertEqual(self.fetch(), shown)
        with closing(self.open()) as db:
            stored = dict(db.execute('SELECT * FROM workbench_messages WHERE id=1').fetchone())
            self.assertEqual((stored['status'], stored['content']), ('cancelled', '已停止。'))
            web_store.protect_history(db, [stored])
            self.assertEqual(stored['content'], '已停止。')

    def test_incomplete_journal_after_real_write_is_not_a_zero_or_a_confirmed_change(self):
        def lose_receipt(ex):
            self.stop(ex)
            (ex.member_grant.temp / 'receipts' / '000002.json').unlink()

        self.sample.exercise([('read_file', {}), ('edit_file', dict(text='changed'))], lose_receipt)
        self.assertEqual(self.sample.fx.file.read_bytes(), b'changed')
        shown = self.fetch()
        self.assertIn('待核对', shown)
        self.assertNotIn('已修改', shown)
        self.assertNotIn('未写入', shown)
        self.assertNotIn('a.txt', shown)

    def test_only_the_unique_original_ordinary_source_can_confirm_creation(self):
        self.sample.exercise([('create_file', dict(path='new.txt', text='secret'))], self.stop)
        shown = self.fetch()
        self.assertIn('已创建', shown)
        self.assertIn('实际改动未自动回退', shown)
        self.assertNotIn('new.txt', shown)
        snapshot = self.sample.snapshot(self.sample.fx.run_info['execution'])
        with closing(self.open()) as db:
            original = db.execute('SELECT * FROM execution_runs').fetchone()
        for key, value in (('agent_id', 'grok'), ('conversation_id', 'other'), ('source_message_id', 2),
                           ('source_job_id', 'job'), ('source_call_id', 'call'), ('source_kind', 'other')):
            with self.subTest(key=key), closing(self.connect()) as db, db:
                db.execute(f'UPDATE execution_runs SET {key}=?', (value,))
                db.commit()
                self.assertEqual(self.fetch(), '已停止。')
                db.execute(f'UPDATE execution_runs SET {key}=?', (original[key],))
        for key, value in (('member_role', 'entry'), ('member_files_mode', 'none')):
            with self.subTest(key=key), closing(self.connect()) as db, db:
                db.execute('UPDATE execution_runs SET config_snapshot=?', (json.dumps({**snapshot, key: value}),))
                db.commit()
                self.assertEqual(self.fetch(), '已停止。')
        with closing(self.connect()) as db, db:
            db.execute('UPDATE execution_runs SET config_snapshot=?', (json.dumps(snapshot),))
            db.execute("""INSERT INTO execution_runs
                (run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state)
                SELECT 'duplicate',agent_id,conversation_id,source_kind,source_message_id,instance_id,
                       config_snapshot,state FROM execution_runs""")
        shown = self.fetch()
        self.assertIn('待核对', shown)
        self.assertNotIn('已创建', shown)

    def test_no_extra_notice_for_verified_empty_activity_or_other_statuses(self):
        self.sample.exercise([], self.stop)
        self.assertEqual(self.fetch(), '已停止。')
        for status in ('completed', 'failed', 'pending'):
            with self.subTest(status=status):
                with closing(self.connect()) as db, db:
                    db.execute("UPDATE execution_runs SET exit_confirmed=0")
                    db.execute("UPDATE workbench_messages SET status=?,content='untouched'", (status,))
                message, = web_store.fetch_messages('room', 10, open_database=self.open)
                self.assertEqual((message['status'], message['content']), (status, 'untouched'))

    def test_missing_or_invalid_counts_and_unconfirmed_exit_never_establish_success(self):
        self.sample.exercise([('create_file', dict(path='new.txt', text='secret'))], self.stop)
        snapshot = self.sample.snapshot(self.sample.fx.run_info['execution'])
        activity = snapshot.pop('member_tool_activity')
        for confirmed, report in [(0, activity), (1, None), (1, dict(activity, version=2)),
                                  (1, dict(activity, calls=0)), (1, dict(activity, requests=None)),
                                  (1, dict(activity, results=dict(activity['results'], created=True)))]:
            with self.subTest(confirmed=confirmed, report=report):
                data = dict(snapshot, member_tool_activity=report) if report else snapshot
                with closing(self.connect()) as db, db:
                    db.execute('UPDATE execution_runs SET exit_confirmed=?,config_snapshot=?',
                               (confirmed, json.dumps(data)))
                self.assertIn('待核对', self.fetch())

    def test_verified_unchanged_is_not_a_write(self):
        self.sample.exercise([('read_file', {}), ('edit_file', dict(text='original'))], self.stop)
        shown = self.fetch()
        self.assertIn('已读取', shown)
        self.assertIn('未写入', shown)
        self.assertNotIn('未自动回退', shown)

    def test_invalid_resume_time_cannot_verify_a_cancelled_write(self):
        self.sample.exercise([('create_file', dict(path='new.txt', text='secret'))], self.stop)
        snapshot = self.sample.snapshot(self.sample.fx.run_info['execution'])
        for value in (None, -1, True, '1'):
            with self.subTest(value=value):
                snapshot['r6_timing']['resumed_after_ns'] = value
                with closing(self.connect()) as db, db:
                    db.execute('UPDATE execution_runs SET config_snapshot=?', (json.dumps(snapshot),))
                shown = self.fetch()
                self.assertIn('待核对', shown)
                self.assertNotIn('已创建', shown)
