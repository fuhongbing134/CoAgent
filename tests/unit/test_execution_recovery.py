"""REQ-005 isolated SQL/HTTP tests. Scripted exits are not OS/backend evidence."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import json
import sqlite3
import tempfile
import threading
import unittest

from workbench.storage import database_schema as schema
from workbench.storage.schema_definition import SCHEMA_SQL, EXECUTION_SCHEMA_SQL, ATTEMPT_SCHEMA_SQL, DEADLINE_SCHEMA_SQL
from workbench.execution.execution_tracking import ExecutionTracker, StaleRun, SessionValidation
from workbench.execution.recovery import RecoveryCoordinator, RecoveryConflict, REGISTRY, require_source_authority, quarantined
from workbench.storage import web_store


class RecoveryFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'isolated.db'
        schema.ensure_schema(self.path)
        self.tracker = ExecutionTracker(self.path)
        self.coordinator = RecoveryCoordinator(self.path, 'current', enabled=True)

    def db(self, timeout=10):
        return sqlite3.connect(self.path)

    def query(self, sql, args=()):
        with closing(self.db()) as db:
            return db.execute(sql, args).fetchall()

    def message(self, number, *, agent='codex', room='room', content='', status='pending'):
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_messages VALUES (?,?,?,'user',?,'created',?)",
                       (number, room, agent, content, status))

    def begin(self, number, *, instance='old', agent='codex', room='room'):
        return self.tracker.begin_run(agent_id=agent, conversation_id=room, instance_id=instance,
            source_kind='workbench', source_message_id=number, config_snapshot={})

    def retained(self, *, agent='codex'):
        self.message(1, agent=agent, content='partial result')
        token = self.begin(1, agent=agent)
        key = None if agent == 'codex' else 'deepseek-harness-headless' if agent == 'deepseek-harness' else 'grok-headless'
        with closing(self.db()) as db, db:
            if agent == 'codex':
                db.execute("INSERT INTO workbench_sessions VALUES ('room','old-session','stamp')")
            else:
                db.execute("INSERT INTO workbench_agent_sessions VALUES ('room',?,'old-session','stamp')", (key,))
        self.tracker.select_legacy_session(token, agent, key)
        self.tracker.mark_running(token)
        self.tracker.finish_run(token, outcome='failed', exit_evidence='unknown')
        self.message(2, agent=agent)
        return token

    def snapshot(self):
        with closing(self.db()) as db:
            return list(db.iterdump())



class RecoveryTests(RecoveryFixture):
    def test_codex_recovered_error_turn_can_finish_fresh_atomically(self):
        from workbench.execution.execution_runtime import Execution
        from workbench.execution.managed_process import ProcessResult
        self.retained()
        self.coordinator.close_for_request('codex','room',2)
        execution = Execution(self.path,instance_id='current',agent_id='codex',conversation_id='room',
            working_directory=self.temp.name,source_kind='workbench',message_id=2)
        execution.select_legacy_session('codex')
        execution.tracker.mark_running(execution.token)
        events = [{'type':'thread.started','thread_id':'fresh-codex'}, {'type':'turn.started'},
                  *[{'type':'error','message':'intermediate notification'}] * 4,
                  {'type':'item.completed','item':{'id':'i','type':'agent_message','text':'READY'}},
                  {'type':'turn.completed','usage':{'input_tokens':1,'cached_input_tokens':0,'output_tokens':1,'reasoning_output_tokens':0}}]
        output='\n'.join(json.dumps(item) for item in events)
        execution.result = ProcessResult('completed',0,output.encode(),b'','confirmed')
        validation=execution.observe_session('codex',output,normal_completion=True)
        self.assertTrue(validation.normal_completion)
        web_store.update_workbench_message(2,'READY','pending',token=execution.token,
            COLLAB_CONTEXT=SimpleNamespace(),connect_workbench=self.db)
        self.assertTrue(execution.finish('completed'))
        self.assertEqual(self.query('SELECT state FROM execution_runs WHERE run_id=?',(execution.token.run_id,)), [('completed',)])
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=2'), [('completed',)])
        self.assertEqual(self.query('SELECT state,fresh_required FROM execution_domains'), [('idle',0)])
        self.assertEqual(self.query('SELECT codex_thread_id FROM workbench_sessions'), [('fresh-codex',)])
        self.assertEqual(self.query('SELECT exit_confirmed FROM execution_runs WHERE source_message_id=1'), [(0,)])

    def test_post_begin_initialization_failure_can_detach_and_close_without_restart(self):
        from workbench.execution.execution_runtime import Execution
        self.message(1)
        with patch.object(ExecutionTracker, 'is_fresh', side_effect=sqlite3.OperationalError('one init read fault')):
            with self.assertRaises(sqlite3.OperationalError):
                Execution(self.path, instance_id='current', agent_id='codex', conversation_id='room',
                    working_directory=self.temp.name, source_kind='workbench', message_id=1)
        self.assertFalse(self.coordinator.eligible('codex', 'room'), 'outer tail still protects the failed initialization')
        REGISTRY.detach_message(self.path, 1)
        self.assertTrue(self.coordinator.eligible('codex', 'room'), 'original tail handoff requires no service restart')
        self.message(2)
        self.coordinator.close_for_request('codex', 'room', 2)
        self.assertEqual(self.query('SELECT state,exit_confirmed FROM execution_runs'), [('recovery_closed',0)])

    def test_startup_only_interrupts_unadmitted_messages_and_preserves_original_text(self):
        self.message(1, room='unstarted', content='partial unstarted text')
        self.message(2, content='retained running text')
        self.begin(2)
        before = self.query('SELECT * FROM execution_domains')
        web_store.initialize_workbench_tables(DB_PATH=self.path, connect_workbench=self.db)
        content, status = self.query('SELECT content,status FROM workbench_messages WHERE id=1')[0]
        self.assertEqual(status,'cancelled')
        self.assertTrue(content.startswith('partial unstarted text'))
        self.assertEqual(self.query('SELECT content,status FROM workbench_messages WHERE id=2'), [('retained running text','pending')])
        self.assertEqual(self.query('SELECT * FROM execution_domains'), before)
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(0,)])

    def test_target_legacy_version_change_is_rejected_without_deleting_binding(self):
        self.retained()
        target = self.coordinator.target
        first = True
        def observe(db, agent, room):
            nonlocal first
            result = target(db, agent, room)
            if first:
                first = False
                with closing(self.db()) as other, other:
                    other.execute("UPDATE workbench_sessions SET updated_at='changed' WHERE conversation_id='room'")
            return result
        with patch.object(self.coordinator, 'target', observe), self.assertRaisesRegex(RecoveryConflict,'已变化'):
            self.coordinator.close_for_request('codex','room',2)
        self.assertEqual(self.query('SELECT codex_thread_id,updated_at FROM workbench_sessions'), [('old-session','changed')])
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(0,)])

    def test_original_recorded_selection_isolated_even_after_visible_binding_changed(self):
        self.retained()
        with closing(self.db()) as db, db:
            db.execute("UPDATE workbench_sessions SET codex_thread_id='later-visible-id',updated_at='later' WHERE conversation_id='room'")
        self.coordinator.close_for_request('codex','room',2)
        with closing(self.db()) as db:
            self.assertTrue(quarantined(db,'codex','old-session'))
            self.assertTrue(quarantined(db,'codex','later-visible-id'))
            before = json.loads(db.execute('SELECT before_json FROM execution_recovery_operations').fetchone()[0])
        self.assertTrue(any(item['source']=='original_selection' and item['sid']=='old-session' for item in before['inventory']))

    def test_physical_identity_change_between_snapshot_and_write_refuses(self):
        from workbench.collaboration.attempt_identity import database_identity
        self.retained()
        before = self.snapshot()
        calls = 0
        def identity(db):
            nonlocal calls
            calls += 1
            return database_identity(db) if calls <= 2 else (-1,-1)
        with patch('workbench.collaboration.attempt_identity.database_identity', identity), self.assertRaisesRegex(RecoveryConflict,'physical identity'):
            self.coordinator.close_for_request('codex','room',2)
        self.assertEqual(self.snapshot(),before)

    def test_abandoned_prejob_entry_cannot_register_after_source_cancellation(self):
        from contextlib import contextmanager
        from workbench.collaboration.attempt_identity import register_entry_attempt
        from workbench.collaboration.collaboration_service import CollaborationService
        from workbench.execution.stop_start_arbitration import JobArbitration
        from tests.unit.test_collaboration_foundation import payload
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_messages VALUES (1,'room','codex','user','','created','pending')")
            register_entry_attempt(db,1,'codex','room','request')
        old = self.tracker.begin_run(agent_id='codex',conversation_id='room',instance_id='old',
            source_kind='collaboration',source_job_id='entry-1',source_call_id='entry',source_message_id=1,
            planning_entry=True,config_snapshot={})
        self.tracker.mark_running(old)
        self.tracker.finish_run(old,outcome='failed',exit_evidence='unknown')
        self.message(2)
        @contextmanager
        def abandoned(gate):
            yield True
        with patch.object(JobArbitration,'hold',abandoned), self.assertRaises(RecoveryConflict):
            self.coordinator.close_for_request('codex','room',2)
        self.assertEqual(self.query('SELECT cancel_requested FROM execution_runs'),[(1,)])
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=1'),[('failed',)])
        service = CollaborationService(self.path,lambda *a,**k: self.fail('no model invocation'),lambda *a: None)
        with self.assertRaisesRegex(ValueError,'failed or was cancelled'):
            service.register_entry('entry-1','room','codex','request',payload(),'raw',entry_message_id=1)
        self.assertEqual(self.query('SELECT * FROM collab_jobs'),[])
        self.assertEqual(self.query('SELECT * FROM execution_recovery_operations'),[])

    def test_same_room_other_adapter_can_save_without_invalidating_selection(self):
        self.message(1)
        self.message(2, agent='grok')
        codex = self.begin(1, instance='current')
        grok = self.begin(2, instance='current', agent='grok')
        self.tracker.select_legacy_session(codex, 'codex')
        self.tracker.select_legacy_session(grok, 'grok')
        for token, sid in ((codex,'codex-new'), (grok,'grok-new')):
            self.tracker.mark_running(token)
            self.tracker.finish_run(token, outcome='completed', exit_evidence='confirmed', legacy_session=True,
                session_validation=SessionValidation('verified',sid,True,(sid,)))
        self.assertEqual(self.query('SELECT codex_thread_id FROM workbench_sessions'), [('codex-new',)])
        self.assertEqual(self.query('SELECT session_id FROM workbench_agent_sessions'), [('grok-new',)])
        self.assertEqual(self.query("SELECT count(*) FROM execution_domains WHERE state='idle'"), [(2,)])

    def test_legacy_extension_column_preserved_on_first_binding_and_resume(self):
        # Model the supported old table shape, without copying a real database.
        with closing(self.db()) as db, db:
            db.execute("ALTER TABLE workbench_agent_sessions ADD COLUMN "
                       "permission_policy_version TEXT NOT NULL DEFAULT 'legacy'")
            db.execute("ALTER TABLE workbench_sessions ADD COLUMN "
                       "legacy_extension TEXT NOT NULL DEFAULT 'legacy'")
        for index, (agent, existing) in enumerate(
                (agent, existing) for agent in ('codex', 'deepseek-harness', 'grok')
                for existing in (False, True)):
            with self.subTest(agent=agent, existing=existing):
                room = f'legacy-{index}'
                number = 10 + index * 2
                table, column, extension = (
                    ('workbench_sessions', 'codex_thread_id', 'legacy_extension')
                    if agent == 'codex' else
                    ('workbench_agent_sessions', 'session_id', 'permission_policy_version'))
                key = {'deepseek-harness': 'deepseek-harness-headless', 'grok': 'grok-headless'}.get(agent)
                sid = f'session-{index}'
                if existing:
                    with closing(self.db()) as db, db:
                        if agent == 'codex':
                            db.execute('INSERT INTO workbench_sessions '
                                '(conversation_id,codex_thread_id,updated_at,legacy_extension) VALUES (?,?,?,?)',
                                (room, sid, 'old', 'custom-policy'))
                        else:
                            db.execute('INSERT INTO workbench_agent_sessions '
                                '(conversation_id,agent_id,session_id,updated_at,permission_policy_version) VALUES (?,?,?,?,?)',
                                (room, key, sid, 'old', 'custom-policy'))
                self.message(number, agent=agent, room=room)
                token = self.begin(number, instance='current', agent=agent, room=room)
                self.assertEqual(self.tracker.select_legacy_session(token, agent), sid if existing else None)
                self.tracker.mark_running(token)
                self.tracker.finish_run(token, outcome='completed', exit_evidence='confirmed', legacy_session=True,
                    session_validation=SessionValidation('verified', sid, True, (sid,)))
                self.assertEqual(self.query('SELECT state,exit_confirmed FROM execution_runs WHERE run_id=?',
                    (token.run_id,)), [('completed', 1)])
                self.assertEqual(self.query('SELECT state,owner_run_id FROM execution_domains '
                    'WHERE agent_id=? AND conversation_id=?', (agent, room)), [('idle', None)])
                binding = self.query(f'SELECT {column},updated_at,{extension} FROM {table} '
                    'WHERE conversation_id=?', (room,))[0]
                self.assertEqual((binding[0], binding[2]), (sid, 'custom-policy' if existing else 'legacy'))
                self.assertNotEqual(binding[1], 'old')
                self.message(number + 1, agent=agent, room=room)
                following = self.begin(number + 1, instance='current', agent=agent, room=room)
                self.assertEqual(self.tracker.select_legacy_session(following, agent), sid)
                self.tracker.finish_run(following, outcome='failed', exit_evidence='not_started')

    def test_ephemeral_selection_cannot_replace_ordinary_thread(self):
        self.message(1)
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_sessions VALUES ('room','ordinary-thread','stamp')")
        token = self.begin(1, instance='current')
        self.assertIsNone(self.tracker.select_legacy_session(token, 'codex', fresh=True))
        self.tracker.mark_running(token)
        self.tracker.finish_run(token, outcome='completed', exit_evidence='confirmed', legacy_session=True,
            session_validation=SessionValidation('verified','ephemeral-thread',True,('ephemeral-thread',)))
        self.assertEqual(self.query('SELECT codex_thread_id FROM workbench_sessions'), [('ordinary-thread',)])

    def test_unified_authority_fresh_uses_claim_and_never_legacy_binding(self):
        from workbench.execution.execution_tracking import SessionIdentity
        self.retained()
        self.coordinator.close_for_request('codex', 'room', 2)
        token = self.begin(2, instance='current')
        claim = self.tracker.claim_session(token, SessionIdentity('codex','fixture-scope','config','workspace'))
        self.assertIsNone(claim.expected_id)
        self.tracker.mark_running(token)
        self.tracker.finish_run(token, outcome='completed', exit_evidence='confirmed', session_claim=claim,
            session_validation=SessionValidation('verified','new-session',True,('new-session',)))
        self.assertEqual(self.query('SELECT session_id,state FROM execution_sessions'), [('new-session','ready')])
        self.assertEqual(self.query('SELECT fresh_required FROM execution_domains'), [(0,)])
        self.assertEqual(self.query('SELECT * FROM workbench_sessions'), [])

    def test_fresh_collaboration_rejection_survives_startup_update_and_blocks_stage_accept(self):
        from tests.unit.test_attempt_identity import AttemptIdentityTests
        from workbench.collaboration.attempt_identity import bind_message
        from workbench.execution.recovery import terminal_source
        case = AttemptIdentityTests('runTest')
        case.setUp()
        try:
            case.create()
            case.reserve()
            old_message = case.message()
            tracker, old = case.begin(old_message)
            tracker.mark_running(old)
            tracker.finish_run(old, outcome='failed', exit_evidence='unknown')
            with case.store.transaction() as db:
                trigger = db.execute("INSERT INTO workbench_messages VALUES (NULL,'room','codex','user','','new','pending')").lastrowid
            RecoveryCoordinator(case.path,'current',enabled=True).close_for_request('codex','room',trigger)
            case.create(job='new-job')
            case.store.reserve_attempt('new-job','new-call','codex','collaborator','work',task_id='t')
            with case.store.job_transaction('new-job') as db:
                message = db.execute("INSERT INTO workbench_messages VALUES (NULL,'room','codex','user','staged partial','','pending')").lastrowid
                bind_message(db,'new-job','new-call',message)
            new = tracker.begin_run(agent_id='codex',conversation_id='room',instance_id='current', source_kind='collaboration',
                source_job_id='new-job',source_call_id='new-call',source_message_id=message,config_snapshot={})
            tracker.select_legacy_session(new,'codex')
            tracker.mark_running(new)
            tracker.finish_run(new,outcome='completed',exit_evidence='confirmed',legacy_session=True,
                session_validation=SessionValidation())
            row = next(r for r in case.rows('execution_runs') if r['run_id'] == new.run_id)
            snapshot = json.loads(row['config_snapshot'])
            self.assertEqual((row['state'],row['exit_confirmed']), ('failed',1))
            self.assertIs(snapshot['recovery_result']['dispatch_allowed'],False)
            self.assertTrue(snapshot['recovery_result']['identity_rejected'])
            self.assertEqual(snapshot['collaboration_startup']['outcome'],'failed')
            with case.store.transaction() as db:
                with self.assertRaises(RecoveryConflict):
                    terminal_source(db,'new-job','new-call',message)
            self.assertEqual(next(r for r in case.rows('workbench_messages') if r['id']==message)['content'],'staged partial')
            self.assertEqual(case.rows('execution_domains')[0]['fresh_required'],1)
        finally:
            case.doCleanups()

    def test_repeat_rejects_changed_source_and_content_before_owner_lookup(self):
        self.retained()
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_messages VALUES (3,'room','user','codex','new request','user-created','completed')")
        original = self.coordinator.close_for_request('codex', 'room', 2, user_message_id=3)
        new = self.begin(2, instance='current')
        self.assertEqual(self.coordinator.close_for_request('codex', 'room', 2, user_message_id=3), original)
        with self.assertRaises(RecoveryConflict):
            self.coordinator.close_for_request('grok', 'room', 2, user_message_id=3)
        with self.assertRaises(RecoveryConflict):
            self.coordinator.close_for_request('codex', 'other', 2, user_message_id=3)
        with closing(self.db()) as db, db:
            db.execute("UPDATE workbench_messages SET content='changed request' WHERE id=3")
        with self.assertRaisesRegex(RecoveryConflict, 'content changed'):
            self.coordinator.close_for_request('codex', 'room', 2, user_message_id=3)
        self.assertEqual(self.query('SELECT owner_run_id FROM execution_domains'), [(new.run_id,)])
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(1,)])

    def test_unrelated_session_change_does_not_invalidate_target_snapshot(self):
        self.retained()
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_sessions VALUES ('other','different-session','before')")
        target = self.coordinator.target
        first = True
        def observe(db, agent, room):
            nonlocal first
            result = target(db, agent, room)
            if first:
                first = False
                with closing(self.db()) as other, other:
                    other.execute("UPDATE workbench_sessions SET codex_thread_id='another-session',updated_at='after' WHERE conversation_id='other'")
            return result
        with patch.object(self.coordinator, 'target', observe):
            self.coordinator.close_for_request('codex', 'room', 2)
        self.assertEqual(self.query('SELECT conversation_id,codex_thread_id FROM workbench_sessions'), [('other','another-session')])

    def test_closed_collaboration_keeps_history_and_blocks_old_accept_and_restart_writes(self):
        from tests.unit.test_attempt_identity import AttemptIdentityTests, reply
        case = AttemptIdentityTests('runTest')
        case.setUp()
        try:
            case.create()
            case.reserve()
            old_message = case.message()
            tracker, old = case.begin(old_message)
            tracker.mark_running(old)
            tracker.finish_run(old, outcome='failed', exit_evidence='unknown')
            with case.store.transaction() as db:
                new_message = db.execute("INSERT INTO workbench_messages VALUES (NULL,'room','codex','user','','new','pending')").lastrowid
            coordinator = RecoveryCoordinator(case.path, 'current', event_lock=threading.Lock(), enabled=True)
            coordinator.close_for_request('codex', 'room', new_message)
            before = {name: case.rows(name) for name in ('collab_lifecycle','collab_calls','collab_tasks','collab_attempts')}
            with self.assertRaises(RecoveryConflict):
                case.store.accept_result('job', 'call', 'late', reply(), message_id=old_message)
            with self.assertRaises(RecoveryConflict):
                case.store.reserve_attempt('job','later','codex','collaborator','work',task_id='t')
            case.store.interrupt_running()
            for name, original in before.items():
                self.assertEqual(case.rows(name), original, name)
            view = case.store.view('job', 'room')
            self.assertTrue(view['management_closed'])
            self.assertEqual(view['state']['used'], 2)
            self.assertEqual(case.rows('execution_runs')[0]['exit_confirmed'], 0)
        finally:
            case.doCleanups()

    def test_read_only_and_disabled_never_close_or_create_run(self):
        self.retained()
        before = self.snapshot()
        self.assertTrue(self.coordinator.eligible('codex', 'room'))
        self.assertEqual(self.coordinator.pending_source('codex', 'room'), 1)
        disabled = RecoveryCoordinator(self.path, 'current')
        self.assertIsNone(disabled.close_for_request('codex', 'room', 2))
        self.assertEqual(self.snapshot(), before)

    def test_unknown_closure_fences_old_writer_and_new_request_starts_once(self):
        old = self.retained()
        result = self.coordinator.close_for_request('codex', 'room', 2)
        self.assertFalse(result['exit_confirmed'])
        self.assertEqual(self.query('SELECT state,exit_confirmed FROM execution_runs'), [('recovery_closed', 0)])
        self.assertEqual(self.query('SELECT content,status FROM workbench_messages WHERE id=1'), [('partial result', 'failed')])
        self.assertEqual(self.query('SELECT state,fence,fresh_required FROM execution_domains'), [('idle', 2, 1)])
        self.assertEqual(self.query('SELECT * FROM workbench_sessions'), [])
        with closing(self.db()) as db:
            self.assertTrue(quarantined(db, 'codex', 'old-session', 'any-scope'))
        with self.assertRaises(StaleRun):
            self.tracker.finish_run(old, outcome='completed', exit_evidence='confirmed')
        repeated = self.coordinator.close_for_request('codex', 'room', 2)
        self.assertEqual(result, repeated)
        new = self.begin(2, instance='current')
        with self.assertRaises(ValueError):
            self.begin(2, instance='current')
        self.assertEqual(self.query('SELECT count(*) FROM execution_runs'), [(2,)])
        self.assertEqual(self.query('SELECT owner_run_id FROM execution_domains'), [(new.run_id,)])

    def test_close_failure_rolls_back_every_write_boundary(self):
        self.retained()
        before = self.snapshot()
        for point in ('job', 'domain', 'session'):
            with self.subTest(point=point), self.assertRaisesRegex(RuntimeError, 'injected'):
                self.coordinator.close_for_request('codex', 'room', 2, fail_at=point)
            self.assertEqual(self.snapshot(), before)

    def test_cross_target_shared_session_is_not_deleted(self):
        self.retained()
        with closing(self.db()) as db, db:
            db.execute("INSERT INTO workbench_sessions VALUES ('other','old-session','other-stamp')")
        before = self.snapshot()
        with self.assertRaisesRegex(RecoveryConflict, '共享'):
            self.coordinator.close_for_request('codex', 'room', 2)
        self.assertEqual(self.snapshot(), before)

    def test_active_finalizing_and_unrelated_source_lifecycle(self):
        self.message(1)
        token = self.begin(1, instance='current')
        REGISTRY.register(self.path, token, None, 1)
        self.message(2)
        self.assertFalse(self.coordinator.eligible('codex', 'room'))
        REGISTRY.finalizing(self.path, token)
        self.assertFalse(self.coordinator.eligible('codex', 'room'))
        self.message(3, room='other')
        other = self.begin(3, instance='current', room='other')
        REGISTRY.register(self.path, other, None, 3)
        REGISTRY.detach_message(self.path, 1)
        self.assertTrue(self.coordinator.eligible('codex', 'room'))
        self.coordinator.close_for_request('codex', 'room', 2)
        self.assertEqual(self.query("SELECT owner_run_id FROM execution_domains WHERE conversation_id='other'"), [(other.run_id,)])

    def test_two_competing_closures_commit_at_most_once(self):
        self.retained()
        self.message(3)
        barrier = threading.Barrier(2)
        def close(number):
            barrier.wait(5)
            try:
                return self.coordinator.close_for_request('codex', 'room', number)
            except RecoveryConflict:
                return None
        with ThreadPoolExecutor(2) as pool:
            outcomes = list(pool.map(close, (2, 3)))
        self.assertEqual(sum(bool(r) for r in outcomes), 1)
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(1,)])
        self.assertEqual(self.query('SELECT fence FROM execution_domains'), [(2,)])

    def test_old_reply_stage_and_admission_failure_cannot_write(self):
        old = self.retained()
        self.coordinator.close_for_request('codex', 'room', 2)
        for action in (
            lambda: web_store.update_workbench_message(1, 'late', 'completed', token=old,
                COLLAB_CONTEXT=SimpleNamespace(), connect_workbench=self.db),
            lambda: web_store.stage_collaboration_reply(1, 'old-job', 'old-call', 'late', token=old, connect_workbench=self.db),
        ):
            with self.assertRaises(RecoveryConflict):
                action()
        with closing(self.db()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            with self.assertRaises(RecoveryConflict):
                require_source_authority(db, 1, mode='admission_failure', source=('room','codex','user','created'))
        self.assertEqual(self.query('SELECT content FROM workbench_messages WHERE id=1'), [('partial result',)])

    def test_three_legacy_adapters_fresh_identity_and_atomic_binding(self):
        for agent in ('codex', 'deepseek-harness', 'grok'):
            with self.subTest(agent=agent):
                # Each adapter gets an independent temporary database.
                case = RecoveryTests('runTest')
                case.setUp()
                try:
                    case.retained(agent=agent)
                    case.coordinator.close_for_request(agent, 'room', 2)
                    new = case.begin(2, instance='current', agent=agent)
                    self.assertIsNone(case.tracker.select_legacy_session(new, agent))
                    case.tracker.mark_running(new)
                    case.tracker.finish_run(new, outcome='completed', exit_evidence='confirmed', legacy_session=True,
                        session_validation=SessionValidation('verified', 'new-session', True, ('new-session',)))
                    self.assertEqual(case.query('SELECT fresh_required FROM execution_domains'), [(0,)])
                    table, column = ('workbench_sessions','codex_thread_id') if agent == 'codex' else ('workbench_agent_sessions','session_id')
                    self.assertEqual(case.query('SELECT '+column+' FROM '+table), [('new-session',)])
                finally:
                    case.doCleanups()

    def test_rejected_fresh_id_releases_real_exit_but_never_dispatches(self):
        self.retained()
        self.coordinator.close_for_request('codex', 'room', 2)
        new = self.begin(2, instance='current')
        self.tracker.select_legacy_session(new, 'codex')
        self.tracker.mark_running(new)
        self.tracker.finish_run(new, outcome='completed', exit_evidence='confirmed', legacy_session=True,
            session_validation=SessionValidation('verified', 'old-session', True, ('old-session',)))
        run = self.query('SELECT state,exit_confirmed,config_snapshot FROM execution_runs WHERE run_id=?', (new.run_id,))[0]
        self.assertEqual(run[:2], ('failed', 1))
        self.assertIs(json.loads(run[2])['recovery_result']['dispatch_allowed'], False)
        self.assertEqual(self.query('SELECT fresh_required,state FROM execution_domains'), [(1, 'idle')])
        self.assertEqual(self.query('SELECT * FROM workbench_sessions'), [])


class RecoveryMigrationTests(unittest.TestCase):
    def test_v5_missing_target_unique_key_is_not_certified_current(self):
        from workbench.storage.schema_definition import RECOVERY_SCHEMA_SQL
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'malformed.db'
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA_SQL+EXECUTION_SCHEMA_SQL+ATTEMPT_SCHEMA_SQL+DEADLINE_SCHEMA_SQL+
                    RECOVERY_SCHEMA_SQL.replace('target_run_id TEXT NOT NULL UNIQUE','target_run_id TEXT NOT NULL'))
                schema._legacy_sessions(db)
                db.execute('PRAGMA user_version=5')
                db.commit()
            with self.assertRaisesRegex(RuntimeError,'index/unique'):
                schema.ensure_schema(path)

    def test_v4_upgrade_acknowledgement_and_each_atomic_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'v4.db'
            with closing(sqlite3.connect(path)) as db:
                db.executescript(SCHEMA_SQL + EXECUTION_SCHEMA_SQL + ATTEMPT_SCHEMA_SQL + DEADLINE_SCHEMA_SQL)
                schema._legacy_sessions(db)
                db.execute("INSERT INTO workbench_sessions VALUES ('room','old','stamp')")
                db.execute('PRAGMA user_version=4')
                db.commit()
                before = list(db.iterdump())
            with self.assertRaisesRegex(RuntimeError, 'Legacy upgrade'):
                schema.ensure_schema(path)
            for point in ('ddl','data','version'):
                with self.subTest(point=point), self.assertRaisesRegex(RuntimeError, 'injected'):
                    schema.ensure_schema(path, allow_legacy=True, fail_at=point)
                with closing(sqlite3.connect(path)) as db:
                    self.assertEqual(list(db.iterdump()), before)
            backup = schema.ensure_schema(path, allow_legacy=True)
            self.assertTrue(backup.is_file())
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 5)
                self.assertEqual(db.execute('SELECT * FROM workbench_sessions').fetchall(), [('room','old','stamp')])
                schema._check_tables(db)


class RecoveryHttpTests(RecoveryFixture):
    """Real HTTP parsing -> closure -> dispatch -> finish; backend result scripted."""
    def post(self, *, lost_ack=False, admission_failure=False, invalid_identity=False, collaboration=False, thread_failure=False, registration_failure=False, backend_error=False, initialization_failure=False):
        with closing(self.db()) as db, db:
            db.execute('DELETE FROM workbench_messages WHERE id=2')
        from tests.unit.test_http_disconnect import handler_fixture
        from workbench.execution.managed_process import ProcessResult
        from workbench.execution.execution_tracking import DomainBusy
        import web_chat as web
        handler, sink = handler_fixture('body' if lost_ack else None,
            ConnectionResetError(10054, 'fixture ACK lost') if lost_ack else None,
            post={'conversation_id': 'room', 'content': '@Codex new task' if collaboration else 'new task', 'recipients': ['codex']})
        raw = handler.rfile.getvalue().replace(b'Content-Type:', b'Origin: http://127.0.0.1:8765\r\nX-Capability-Token: fixture\r\nContent-Type:', 1)
        handler.rfile.seek(0)
        handler.rfile.truncate()
        handler.rfile.write(raw)
        handler.rfile.seek(0)
        handler.CAPABILITY_TOKEN = 'fixture'
        handler.ACTIVE_RUNS = web.ACTIVE_RUNS
        handler.ACTIVE_RUNS_LOCK = web.ACTIVE_RUNS_LOCK
        handler.AGENT_LABELS = web.AGENT_LABELS
        handler.MAX_MESSAGE_LENGTH = 20000
        handler.resolve_message_recipients = lambda content: (['codex'], {'codex': content})
        handler.resolve_codex_command = lambda: 'scripted-backend'
        handler.resolve_grok_command = lambda: None
        handler.connect_workbench = web.connect_workbench
        handler.utc_now = web.utc_now
        handler.register_active_run = web.register_active_run
        if registration_failure:
            from unittest.mock import Mock
            handler.register_active_run = Mock(side_effect=OSError('fixture active registration failed'))
        handler.run_agent_task = web.run_agent_task
        handler.recovery_coordinator = lambda: self.coordinator
        starts = []
        self.pre_finish_status = None
        class ImmediateThread:
            def __init__(self, *, target, args, daemon):
                self.target, self.args = target, args
            def start(self):
                if thread_failure:
                    raise RuntimeError('fixture thread did not start')
                starts.append(self.args[3])
                self.target(*self.args)
        def backend(room, prompt, message_id, user_id):
            execution = web.active_run(message_id)['execution']
            execution.select_legacy_session('codex')
            execution.tracker.mark_running(execution.token)
            execution.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
            sid = 'old-session' if invalid_identity else 'new-session'
            execution.session_validation = SessionValidation('verified', sid, True, (sid,))
            if backend_error:
                observed = execution.observe_session('codex', '{"type":"thread.started","thread_id":"new-session"}\n{"type":"turn.failed"}',
                    normal_completion=True)
                self.assertEqual((observed.status,observed.actual_id,observed.normal_completion),('verified','new-session',False))
            text = 'new request answer'
            if collaboration:
                from tests.unit.test_collaboration_foundation import payload
                item = payload()
                item['status'] = 'continue_work'
                text = 'entry result\n```agent-collaboration\n'+json.dumps(item)+'\n```'
            result = web.worker_reply(message_id, text, 'completed')
            self.pre_finish_status = self.query('SELECT status FROM workbench_messages WHERE id=?',(message_id,))[0][0]
            return result
        original_begin = ExecutionTracker.begin_run
        original_fresh = ExecutionTracker.is_fresh
        def is_fresh(tracker, token):
            if initialization_failure:
                raise sqlite3.OperationalError('fixture post-begin initialization failed')
            return original_fresh(tracker, token)
        def begin(tracker, **request):
            if admission_failure and request['source_message_id'] != 1:
                raise DomainBusy('fixture new request admission failed')
            return original_begin(tracker, **request)
        try:
            service = None
            if collaboration:
                from workbench.collaboration.collaboration_service import CollaborationService
                from unittest.mock import Mock
                service = CollaborationService(self.path,lambda *a,**k: self.fail('no model calls'),lambda *a: None)
                service.kick = Mock()
            with patch.object(web, 'DB_PATH', self.path), patch.object(web, 'SERVICE_INSTANCE_ID', 'current'), \
                    patch.object(web, 'resolve_working_directory', return_value=Path(self.temp.name)), \
                    patch.object(web, 'agent_worker', return_value=backend), \
                    patch('workbench.web.routes.threading.Thread', ImmediateThread), \
                    patch.object(ExecutionTracker, 'begin_run', begin), \
                    patch.object(ExecutionTracker, 'is_fresh', is_fresh), \
                    patch.object(web, 'collaboration_service', return_value=service):
                handler.handle_one_request()
            self.assertEqual(handler.statuses, [202])
            if (invalid_identity or backend_error) and collaboration:
                service.kick.assert_not_called()
            if collaboration and not invalid_identity and not backend_error:
                service.kick.assert_called_once()
            if thread_failure or registration_failure:
                self.assertEqual(web.ACTIVE_RUNS, {})
            return starts, sink
        finally:
            handler.finish()
            with web.ACTIVE_RUNS_LOCK:
                web.ACTIVE_RUNS.clear()
                web.COLLAB_MESSAGES.clear()

    def test_post_reaches_closure_and_dispatch_despite_old_pending(self):
        self.retained()
        starts, _ = self.post()
        self.assertEqual(len(starts), 1)
        self.assertEqual(self.pre_finish_status,'pending', 'fresh text is staged until identity acceptance')
        self.assertEqual(self.query("SELECT count(*) FROM execution_runs WHERE instance_id='current'"), [(1,)])
        self.assertEqual(self.query('SELECT state FROM execution_runs WHERE source_message_id=?', (starts[0],)), [('completed',)])
        self.assertEqual(self.query('SELECT content,status FROM workbench_messages WHERE id=?', (starts[0],)), [('new request answer','completed')])
        self.assertEqual(self.query('SELECT state FROM execution_runs WHERE source_message_id=1'), [('recovery_closed',)])

    def test_invalid_fresh_ordinary_reply_is_never_observed_completed(self):
        self.retained()
        starts, _ = self.post(invalid_identity=True)
        self.assertEqual(self.pre_finish_status,'pending')
        self.assertEqual(self.query('SELECT status,content FROM workbench_messages WHERE id=?',(starts[0],)), [('failed','new request answer')])
        self.assertEqual(self.query("SELECT state,exit_confirmed FROM execution_runs WHERE instance_id='current'"), [('failed',1)])
        self.assertEqual(self.query('SELECT fresh_required FROM execution_domains'), [(1,)])

    def test_invalid_fresh_entry_cannot_register_or_kick_and_keeps_raw_stage(self):
        self.retained()
        starts, _ = self.post(invalid_identity=True,collaboration=True)
        self.assertEqual(self.pre_finish_status,'pending')
        self.assertEqual(self.query('SELECT * FROM collab_jobs'), [])
        self.assertEqual(self.query('SELECT * FROM collaboration_entry_results'), [])
        status, content = self.query('SELECT status,content FROM workbench_messages WHERE id=?',(starts[0],))[0]
        self.assertEqual(status,'failed')
        self.assertIn('entry result',content)
        snapshot = json.loads(self.query("SELECT config_snapshot FROM execution_runs WHERE instance_id='current'")[0][0])
        self.assertIs(snapshot['recovery_result']['dispatch_allowed'],False)

    def test_valid_fresh_entry_publishes_only_after_finish_and_registers_once(self):
        self.retained()
        starts, _ = self.post(collaboration=True)
        self.assertEqual(self.pre_finish_status,'pending')
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?',(starts[0],)), [('completed',)])
        self.assertEqual(self.query('SELECT count(*) FROM collaboration_entry_results'), [(1,)])
        self.assertEqual(self.query('SELECT count(*) FROM collab_jobs'), [(1,)])
        self.assertEqual(self.query('SELECT state,fresh_required FROM execution_domains'), [('idle',0)])

    def test_lost_ack_does_not_strand_or_double_start_committed_request(self):
        self.retained()
        starts, sink = self.post(lost_ack=True)
        self.assertEqual(sink.failures, 1)
        self.assertEqual(len(starts), 1)
        before = self.snapshot()
        with closing(self.db()) as db:
            result = db.execute('SELECT result_json FROM execution_recovery_operations').fetchone()[0]
        original = json.loads(result)
        self.assertEqual(self.coordinator.close_for_request('codex', 'room', original['trigger_message_id']), original)
        self.assertEqual(self.snapshot(), before)

    def test_new_admission_failure_preserves_old_closure_and_never_replays(self):
        self.retained()
        starts, _ = self.post(admission_failure=True)
        self.assertEqual(len(starts), 1, 'one dispatch attempt, zero admitted backend runs')
        self.assertEqual(self.query('SELECT count(*) FROM execution_runs'), [(1,)])
        self.assertEqual(self.query('SELECT state FROM execution_runs'), [('recovery_closed',)])
        self.assertEqual(self.query('SELECT state,owner_run_id FROM execution_domains'), [('idle',None)])
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?', (starts[0],)), [('failed',)])

    def test_thread_start_failure_keeps_old_closed_and_new_request_failed(self):
        self.retained()
        starts, _ = self.post(thread_failure=True)
        self.assertEqual(starts, [])
        self.assertEqual(self.query('SELECT state FROM execution_runs'), [('recovery_closed',)])
        self.assertEqual(self.query("SELECT count(*) FROM workbench_messages WHERE status='pending'"), [(0,)])
        self.assertEqual(self.query('SELECT state,owner_run_id FROM execution_domains'), [('idle',None)])
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(1,)])

    def test_registration_failure_keeps_old_closed_and_new_request_failed(self):
        self.retained()
        starts, _ = self.post(registration_failure=True)
        self.assertEqual(starts, [])
        self.assertEqual(self.query('SELECT state FROM execution_runs'), [('recovery_closed',)])
        self.assertEqual(self.query("SELECT count(*) FROM workbench_messages WHERE status='pending'"), [(0,)])
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(1,)])

    def test_handler_initialization_failure_reaches_original_tail_handoff(self):
        self.retained()
        starts, _ = self.post(initialization_failure=True)
        self.assertEqual(len(starts),1)
        self.assertIsNone(self.pre_finish_status, 'worker backend never entered')
        self.assertEqual(self.coordinator.pending_source('codex','room'), starts[0])
        self.message(10)
        self.coordinator.close_for_request('codex','room',10)
        self.assertEqual(self.query('SELECT state FROM execution_runs'), [('recovery_closed',),('recovery_closed',)])

    def test_restarted_unstarted_message_does_not_block_next_post(self):
        self.message(1,content='original unstarted content')
        web_store.initialize_workbench_tables(DB_PATH=self.path, connect_workbench=self.db)
        starts, _ = self.post()
        self.assertEqual(len(starts),1)
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=1'), [('cancelled',)])
        self.assertEqual(self.query('SELECT count(*) FROM execution_recovery_operations'), [(0,)])

    def test_fresh_backend_failure_cannot_leave_successful_run_and_pending_message(self):
        self.retained()
        starts, _ = self.post(backend_error=True)
        self.assertEqual(self.pre_finish_status,'pending')
        self.assertEqual(self.query('SELECT status,content FROM workbench_messages WHERE id=?',(starts[0],)), [('failed','new request answer')])
        self.assertEqual(self.query("SELECT state,exit_confirmed FROM execution_runs WHERE instance_id='current'"), [('failed',1)])
        self.assertEqual(self.query('SELECT fresh_required,state FROM execution_domains'), [(1,'idle')])
        snapshot=json.loads(self.query("SELECT config_snapshot FROM execution_runs WHERE instance_id='current'")[0][0])
        self.assertIs(snapshot['recovery_result']['dispatch_allowed'],False)

    def test_fresh_entry_backend_failure_cannot_register_or_kick(self):
        self.retained()
        starts, _ = self.post(backend_error=True,collaboration=True)
        self.assertEqual(self.pre_finish_status,'pending')
        self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?',(starts[0],)), [('failed',)])
        self.assertEqual(self.query('SELECT * FROM collab_jobs'), [])
        self.assertEqual(self.query('SELECT * FROM collaboration_entry_results'), [])


if __name__ == '__main__':
    unittest.main()
