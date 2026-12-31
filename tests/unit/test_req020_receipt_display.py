"""Only the host can populate the ordinary reply's file observation."""
from contextlib import closing
from functools import partial
import json
from pathlib import Path
import tempfile
import unittest

from workbench.desktop.focus import include_reply
from workbench.execution.execution_tracking import _tool_activity
from workbench.prompts.context import build_agent_prompt
from workbench.storage import web_store
from workbench.storage.database_schema import ensure_schema


class ReceiptDisplayTests(unittest.TestCase):
    claim = '工作台 · 已修改 1 次\n\n我已修改并复读 z.txt。'

    def setUp(self):
        self.project = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ledger = self.project / 'fixture.db'
        ensure_schema(ledger)
        self.connect = partial(web_store.connect_workbench, DB_PATH=ledger)
        self.open = partial(web_store.open_database, DB_PATH=ledger)
        with closing(self.connect()) as db, db:
            db.execute("""INSERT INTO workbench_messages VALUES
                (1,'room','codex','user',?,'now','completed')""", (self.claim,))
            db.execute("""INSERT INTO execution_runs
                (run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state,exit_confirmed)
                VALUES ('original','codex','room','workbench',1,'fixture','{}','completed',1)""")

    def execute(self, sql, *params):
        with closing(self.connect()) as db, db:
            db.execute(sql, params)

    @staticmethod
    def snapshot(*events, mode='write', status='completed'):
        snap = dict(member_role='ordinary', member_files_mode=mode, permission_mode='member_' + mode,
                    execution_identity=dict(exit_evidence='confirmed', outcome=status),
                    r6_timing=dict(resumed_after_ns=1))
        snap['member_tool_activity'] = _tool_activity(snap, 'confirmed', None if mode == 'none' else events)
        return snap

    def display(self, snap):
        raw = json.dumps(snap) if isinstance(snap, dict) else snap
        self.execute('UPDATE execution_runs SET config_snapshot=?', raw)
        message, = web_store.fetch_messages('room', 10, open_database=self.open)
        focused = []
        include_reply(focused, self.connect, dict(conversation='room', target=1))
        self.assertEqual(message['content'], self.claim)
        self.assertEqual(focused[0]['content'], self.claim)
        self.assertNotIn('execution_run_id', focused[0])
        self.assertEqual(message.get('file_observation'), focused[0].get('file_observation'))
        with closing(self.open()) as db:
            self.assertEqual(db.execute('SELECT content FROM workbench_messages').fetchone()[0], self.claim)
        return message.get('file_observation')

    def test_empty_disabled_and_read_are_distinct_across_members(self):
        for agent in ('codex', 'deepseek-harness', 'grok'):
            self.execute('UPDATE execution_runs SET agent_id=?', agent)
            self.execute('UPDATE workbench_messages SET sender_id=?', agent)
            with self.subTest(agent=agent):
                self.assertEqual(self.display(self.snapshot()), '未调用文件工具')
                self.assertEqual(self.display(self.snapshot(mode='none')), '未启用文件工具')
                for mode in ('read', 'write'):
                    result = self.display(self.snapshot(('read_file', 'read'), mode=mode))
                    self.assertEqual(result, '已读取 1 次，未记录写入。如需确认修改，请先检查原文件')

    def test_failed_refusal_preserves_confirmed_changes(self):
        self.execute("UPDATE execution_runs SET state='failed'")
        self.execute("UPDATE workbench_messages SET status='failed'")
        refused = ('edit_file', 'refused')
        self.assertEqual(self.display(self.snapshot(refused, status='failed')),
                         '拒绝操作 1 次，未记录写入。如需确认修改，请先检查原文件')
        mixed = self.snapshot(('create_file', 'created'), ('read_file', 'read'),
                              ('edit_file', 'edited'), refused, status='failed')
        self.assertEqual(self.display(mixed),
                         '已读取 1 次、已创建 1 次、已修改 1 次、拒绝操作 1 次。请先核对相关文件，避免重复操作')

    def test_unchanged_does_not_hide_a_separate_refusal(self):
        events = (('read_file', 'read'), ('edit_file', 'unchanged'), ('create_file', 'refused'))
        self.assertEqual(self.display(self.snapshot(*events)),
                         '已读取 1 次、内容相同，未写入 1 次、拒绝操作 1 次。请先核对相关文件，避免重复操作')

    def test_file_guidance_is_not_model_context_or_a_claim_about_the_cause(self):
        snap = self.snapshot(('read_file', 'read'), ('edit_file', 'refused'))
        self.assertEqual(self.display(snap), '已读取 1 次、拒绝操作 1 次，未记录写入。如需确认修改，请先检查原文件')
        prompt = build_agent_prompt('room', 'codex', 2, 'next', self.project, open_database=self.open,
                                    max_messages=10, max_message_chars=500, include_project=False, include_bridge=False)
        self.assertIn(self.claim, prompt)
        self.assertNotIn('请先检查原文件', prompt)

    def test_unchanged_does_not_count_as_modified(self):
        snap = self.snapshot(('read_file', 'read'), ('edit_file', 'unchanged'))
        self.assertEqual(self.display(snap), '已读取 1 次、内容相同，未写入 1 次')

    def test_each_edit_including_unchanged_needs_a_successful_read(self):
        read, edit = ('read_file', 'read'), ('edit_file', 'edited')
        create, same = ('create_file', 'created'), ('edit_file', 'unchanged')
        for events in ((edit,), (same,), (read, edit, same), (read, edit, edit),
                       (('read_file', 'refused'), edit), (create, edit)):
            with self.subTest(events=events):
                self.assertIn('待核对', self.display(self.snapshot(*events)))
        self.assertEqual(self.display(self.snapshot(create)), '已创建 1 次')
        self.assertEqual(self.display(self.snapshot(read, edit, read, edit)), '已读取 2 次、已修改 2 次')

    def test_unknown_is_not_a_measured_zero(self):
        snap = self.snapshot()
        counts = snap['member_tool_activity']
        # Two reads with no edit request cannot yield one edited result.
        mismatched = self.snapshot(('read_file', 'read'), ('read_file', 'read'))
        mismatched['member_tool_activity']['results'].update(read=1, edited=1)
        self.assertIn('待核对', self.display(mismatched))
        for bad in (None, {}, dict(counts, version=True), dict(counts, calls=False),
                    dict(counts, results=dict(counts['results'], read=1)),
                    dict(counts, results=dict(counts['results'], read=False)),
                    dict(counts, calls=1, results=dict(counts['results'], edited=1),
                         requests=dict(counts['requests'], read_file=1))):
            with self.subTest(bad=bad):
                self.assertIn('待核对', self.display(dict(snap, member_tool_activity=bad)))
        for bad in (dict(snap, execution_identity={}), dict(snap, r6_timing={}),
                    dict(snap, permission_mode='member_none'),
                    dict(snap, member_files_mode='none', permission_mode='member_none'),
                    self.snapshot(('read_file', 'read'), ('edit_file', 'edited'), mode='read'),
                    json.dumps(snap).replace('"calls": 0', '"calls": 1, "calls": 0')):
            self.assertIn('待核对', self.display(bad))
        self.execute("UPDATE execution_runs SET exit_confirmed=0")
        self.assertIn('待核对', self.display(snap))

    def test_early_reply_and_conflicting_exit_cannot_confirm_writes(self):
        write = self.snapshot(('read_file', 'read'), ('edit_file', 'edited'))
        self.execute("UPDATE execution_runs SET state='running'")
        self.assertIn('待核对', self.display(write))
        self.execute("UPDATE execution_runs SET state='completed', cancel_requested=1")
        self.assertIn('待核对', self.display(write))
        self.execute("UPDATE execution_runs SET cancel_requested=0")
        self.assertEqual(self.display(write), '已读取 1 次、已修改 1 次')
        self.execute("UPDATE workbench_messages SET status='failed'")
        self.assertIn('待核对', self.display(write))
        self.execute("UPDATE workbench_messages SET status='pending'")
        message, = web_store.fetch_messages('room', 10, open_database=self.open)
        self.assertNotIn('file_observation', message)

    def test_no_attribution_to_unmanaged_unrelated_or_ambiguous_runs(self):
        snap = self.snapshot(('read_file', 'read'), ('edit_file', 'edited'))
        for invalid in ({}, b'\xff', dict(snap, member_role='owner')):
            self.assertIsNone(self.display(invalid))
        for column, value, original in (('agent_id', 'grok', 'codex'), ('conversation_id', 'old', 'room'),
                                       ('source_job_id', 'job', None), ('source_message_id', 99, 1),
                                       ('source_kind', 'collaboration', 'workbench')):
            self.execute(f'UPDATE execution_runs SET {column}=?', value)
            self.assertIsNone(self.display(snap))
            self.execute(f'UPDATE execution_runs SET {column}=?', original)
        self.execute("""INSERT INTO execution_runs
            (run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state)
            VALUES ('other','grok','room','workbench',1,'fixture','{}','failed')""")
        self.assertIn('待核对', self.display(snap))

    def test_conflicting_collaboration_link_prevents_attribution(self):
        self.execute("""INSERT INTO collab_attempts
            (job_id,logical_task_key,target_attempt,call_id,role,agent_id,conversation_id,
             instruction,semantic_version,dispatch_stage,message_id)
            VALUES ('job','entry',1,'entry','entry','codex','room','fixture',1,'dispatched',1)""")
        self.assertIsNone(self.display(self.snapshot(('read_file', 'read'), ('edit_file', 'edited'))))
