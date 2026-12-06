"""Real v2 fixtures, v3 fences and rollback; never open the user's database."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.execution.execution_inspection import read_attempt_snapshot
from workbench.execution.execution_tracking import ExecutionTracker, RunToken
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.storage import database_schema as schema
from workbench.storage.schema_definition import SCHEMA_SQL, EXECUTION_SCHEMA_SQL, ATTEMPT_SCHEMA_SQL
from tests.unit.test_attempt_identity import reply


class AttemptMigrationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / 'v2.db'
        self.plan = dict(owner_id='codex',final_responder_id='codex',tasks=[
            dict(task_id='task',agent_id='codex',instruction='work',depends_on=[])])
        with closing(sqlite3.connect(self.path)) as db, db:
            db.executescript(SCHEMA_SQL + EXECUTION_SCHEMA_SQL)
            db.execute("INSERT INTO workbench_sessions VALUES ('room','legacy-session','old')")
            schema._legacy_sessions(db)
            schema._execution_candidates(db)
            for name, phase in [('waiting','waiting_user'),('blocked','blocked'),('working','working'),('finalizing','quiescing')]:
                db.execute('INSERT INTO collab_jobs(job_id,request,plan) VALUES (?,?,?)',(name,'Request',json.dumps(self.plan,sort_keys=True,ensure_ascii=False)))
                db.execute('INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps) VALUES (?,?,?,?,?)',(name,'task','codex','work','[]'))
                db.execute('INSERT INTO collab_lifecycle(job_id,phase,used) VALUES (?,?,1)',(name,phase))
                db.execute('INSERT INTO collab_bindings VALUES (?,?)',(name,'room'))
            db.execute("INSERT INTO collab_events VALUES ('finalizing','old-finalize','cancel_then_finalize','pending')")
            db.execute("INSERT INTO workbench_messages(id,conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (99,'room','codex','user','','old','pending')")
            for number, state in [(1,'pending'),(2,'quiescing')]:
                run = 'old-run-' + str(number)
                room = 'running-room-' + str(number)
                # Historical source lacks call/message; migration must not guess them.
                db.execute('''INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,
                    source_job_id,instance_id,config_snapshot,state) VALUES (?,'codex',?,'collaboration','working','old','{}',?)''',(run,room,state))
                db.execute('''INSERT INTO execution_domains(agent_id,conversation_id,owner_run_id,instance_id,fence,state)
                    VALUES ('codex',?,?,'old',1,?)''',(room,run,'reserved' if state == 'pending' else state))
            info = self.path.stat()
            old_startup = dict(version=1,planning_entry=False,database_identity=[info.st_dev,info.st_ino],
                job_id='working',call_id='old-call',message_id=100,run_id='old-protected',
                instance_id='old',fence=1,pid=123,created_filetime=456,resume='succeeded',exit_evidence='unknown')
            db.execute("INSERT INTO collab_calls(job_id,call_id,agent_id,role) VALUES ('working','old-call','codex','collaborator')")
            db.execute("INSERT INTO workbench_messages(id,conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (100,'room','codex','user','','old','pending')")
            db.execute('''INSERT INTO execution_runs(run_id,agent_id,conversation_id,source_kind,source_job_id,
                source_call_id,source_message_id,instance_id,config_snapshot,state) VALUES
                ('old-protected','codex','room','collaboration','working','old-call',100,'old',?,'quiescing')''',
                (json.dumps(dict(collaboration_startup=old_startup)),))
            db.execute("UPDATE execution_domains SET owner_run_id='old-protected',instance_id='old',fence=1,state='quiescing' WHERE agent_id='codex' AND conversation_id='room'")
            db.execute('PRAGMA user_version=2')

    def snapshot(self):
        with closing(sqlite3.connect(self.path)) as db:
            names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
            return {name: db.execute('SELECT * FROM ' + name + ' ORDER BY rowid').fetchall() for name in names}

    def version(self):
        with closing(sqlite3.connect(self.path)) as db:
            return db.execute('PRAGMA user_version').fetchone()[0]

    def test_v2_upgrade_preserves_sessions_domains_history_and_does_not_backfill(self):
        before = self.snapshot()
        with patch.object(schema,'_execution_candidates',side_effect=AssertionError('v2 import must not repeat')):
            backup = schema.ensure_schema(self.path,allow_legacy=True)
        self.assertIn('.pre-v'+str(schema.SCHEMA_VERSION)+'-',backup.name)
        after = self.snapshot()
        for name, original in before.items():
            if name == 'execution_domains':
                self.assertEqual([row[:-2] for row in after[name]], original)
                self.assertTrue(all(row[-2:] == (0,None) for row in after[name]))
            else:
                self.assertEqual(after[name], original, name)
        self.assertEqual(after['collab_attempts'],[])
        self.assertEqual(after['collab_job_identity'],[])
        self.assertEqual(after['collab_attempt_evidence'],[])
        self.assertEqual(self.version(),schema.SCHEMA_VERSION)
        self.assertIsNone(schema.ensure_schema(self.path))
        self.assertEqual(self.snapshot(),after)

    def test_v2_upgrade_requires_ack_and_rolls_back_every_injected_stage(self):
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError,'old writers'):
            schema.ensure_schema(self.path)
        for stage in ('ddl','data','version'):
            with self.subTest(stage=stage),self.assertRaisesRegex(RuntimeError,'injected'):
                schema.ensure_schema(self.path,allow_legacy=True,fail_at=stage)
            self.assertEqual(self.version(),2)
            self.assertEqual(self.snapshot(),before)
        schema.ensure_schema(self.path,allow_legacy=True)
        self.assertEqual(self.version(),schema.SCHEMA_VERSION)

    def test_v2_old_waiting_blocked_and_register_cannot_resume_but_stop_works(self):
        schema.ensure_schema(self.path,allow_legacy=True)
        store = ActionStore(self.path)
        service = CollaborationService(self.path,lambda *args,**kw: self.fail('Legacy invocation'),lambda job: True)
        for job in ('waiting','blocked'):
            for action in ('answer','append','finalize','set_limit'):
                with self.subTest(job=job,action=action),self.assertRaisesRegex(ValueError,'Legacy collaboration identity'):
                    store.operate(job,'room',action,action,'new answer' if action in {'answer','append'} else '',
                                  round_limit=21 if action == 'set_limit' else None)
            with self.assertRaisesRegex(ValueError,'Legacy collaboration identity'):
                store.reserve_attempt(job,'new','codex','collaborator','work',task_id='task')
            item = reply('continue_work');item['plan'] = self.plan
            with self.assertRaisesRegex(ValueError,'Legacy collaboration identity'):
                service.register_entry(job,'room','codex','Request',item,'new entry')
            self.assertEqual(store.snapshot(job)['used'],1)
            self.assertTrue(store.operate(job,'room','stop','stop'))
        store.confirm_quiescent('finalizing','old-finalize')
        self.assertEqual(store.snapshot('finalizing')['phase'],'quiescing')
        self.assertEqual(self.snapshot()['collab_attempts'],[])
        store.create('new','Request',self.plan);store.initialize('new');store.bind('new','new-room')
        self.assertTrue(store.reserve_attempt('new','new','codex','collaborator','work',task_id='task')['created'])

    def test_old_pending_entry_missing_association_is_not_upgraded_at_admission(self):
        schema.ensure_schema(self.path,allow_legacy=True)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError,'Original attempt identity'):
            ExecutionTracker(self.path).begin_run(agent_id='codex',conversation_id='room',instance_id='new',
                source_kind='collaboration',source_job_id='entry-99',source_call_id='entry',
                source_message_id=99,planning_entry=True,config_snapshot={})
        self.assertEqual(self.snapshot(),before)

    def test_known_legacy_collaboration_message_cannot_be_relabelled(self):
        schema.ensure_schema(self.path,allow_legacy=True)
        with closing(sqlite3.connect(self.path)) as db,db:
            db.execute("UPDATE execution_runs SET source_message_id=99 WHERE run_id='old-run-1'")
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError,'relabelled'):
            ExecutionTracker(self.path).begin_run(agent_id='codex',conversation_id='unrelated',instance_id='new',
                source_kind='workbench',source_message_id=99,config_snapshot={})
        self.assertEqual(self.snapshot(),before)

    def test_partial_preexisting_v3_structure_rejected_before_version_commit(self):
        malformed = ATTEMPT_SCHEMA_SQL.replace('UNIQUE(message_id), ', '')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executescript(malformed)
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError,'unique-key contract'):
            schema.ensure_schema(self.path,allow_legacy=True)
        self.assertEqual(self.version(),2)
        self.assertEqual(self.snapshot(),before)

    def test_v3_marker_with_wrong_primary_key_is_rejected(self):
        malformed = ATTEMPT_SCHEMA_SQL.replace('PRIMARY KEY(job_id,logical_task_key,target_attempt),',
                                              'UNIQUE(job_id,logical_task_key,target_attempt),')
        with closing(sqlite3.connect(self.path)) as db,db:
            db.executescript(malformed)
            db.execute('PRAGMA user_version=3')
        with self.assertRaisesRegex(RuntimeError,'primary-key contract'):
            schema.ensure_schema(self.path)

    def test_v2_shared_writer_blocks_upgrade_then_old_version_fence_rejects(self):
        code = ('import sys; from workbench.storage.database_schema import ensure_schema; '
                'ensure_schema(sys.argv[1],allow_legacy=True)')
        before = self.snapshot()
        with MigrationBarrier(self.path):
            blocked = subprocess.run([sys.executable,'-X','utf8','-B','-c',code,str(self.path)],
                                     capture_output=True,encoding='utf-8',timeout=10)
        self.assertNotEqual(blocked.returncode,0)
        self.assertIn('Migration barrier unavailable',blocked.stderr)
        self.assertEqual(self.version(),2)
        self.assertEqual(self.snapshot(),before)
        schema.ensure_schema(self.path,allow_legacy=True)
        # Execute the exact managed version check with the previous supported
        # version in a second process; raw SQL writers are outside this fence.
        old = """import sqlite3,sys
from workbench.storage import database_schema as schema
from workbench.execution.migration_barrier import MigrationBarrier
schema.SCHEMA_VERSION=2
with MigrationBarrier(sys.argv[1]), sqlite3.connect(sys.argv[1]) as db:
    schema.require_current(db)
    db.execute("INSERT INTO collab_jobs(job_id,request,plan) VALUES ('old-write','bad','{}')")
"""
        rejected = subprocess.run([sys.executable,'-X','utf8','-B','-c',old,str(self.path)],
                                  capture_output=True,encoding='utf-8',timeout=10)
        self.assertNotEqual(rejected.returncode,0)
        self.assertIn('expected 2',rejected.stderr)
        self.assertFalse(any(row[0]=='old-write' for row in self.snapshot()['collab_jobs']))

    def test_v2_protected_run_without_new_fields_stops_and_finishes_original(self):
        schema.ensure_schema(self.path,allow_legacy=True)
        store = ActionStore(self.path)
        before = self.snapshot()
        with self.assertRaisesRegex(ValueError,'Legacy collaboration identity'):
            store.accept_result('working','old-call','late success',reply())
        self.assertEqual(self.snapshot(),before)
        self.assertTrue(store.operate('working','room','stop-old','stop'))
        tracker = ExecutionTracker(self.path)
        token = RunToken('old-protected','old',1)
        # Synthetic confirmation tests the old evidence contract, not OS exit.
        self.assertTrue(tracker.finish_run(token,outcome='cancelled',exit_evidence='confirmed'))
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("SELECT state FROM execution_domains WHERE conversation_id='room'").fetchone()[0],'idle')
            self.assertEqual(db.execute("SELECT state FROM execution_runs WHERE run_id='old-protected'").fetchone()[0],'cancelled')
            self.assertEqual(db.execute("SELECT count(*) FROM execution_domains WHERE owner_run_id IN ('old-run-1','old-run-2')").fetchone()[0],2)
            self.assertEqual(db.execute('SELECT count(*) FROM collab_attempts').fetchone()[0],0)
            snapshot=json.loads(db.execute("SELECT config_snapshot FROM execution_runs WHERE run_id='old-protected'").fetchone()[0])
            self.assertNotIn('attempt_semantic_version',snapshot['collaboration_startup'])

    def test_readonly_attempt_inspection_rejects_v2_without_migration(self):
        before = self.snapshot()
        with self.assertRaisesRegex(RuntimeError,'Schema version 2'):
            read_attempt_snapshot(self.path,'waiting')
        self.assertEqual(self.version(),2)
        self.assertEqual(self.snapshot(),before)


if __name__ == '__main__':
    unittest.main()
