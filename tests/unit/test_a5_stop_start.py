"""A5 production wiring: real SQLite/stores/Execution, no live Agent services.

Controlled tests keep ManagedProcess.run but replace native OS operations; their
exit evidence is synthetic. Windows tests separately use real suspended children,
Job handles and another Python process submitting a real production stop.
"""
from contextlib import closing, contextmanager, ExitStack
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.attempt_identity import bind_message, register_entry_attempt
from workbench.collaboration.collaboration_service import CollaborationService, DispatchHalted
from workbench.execution.execution_runtime import Execution
from workbench.execution.execution_tracking import ExecutionTracker
from workbench.execution.managed_process import ManagedProcess, _WinAPI
from workbench.execution.stop_start_arbitration import (
    STARTUP_KEY, CollaborationStopped, JobArbitration)
from workbench.storage.database_schema import ensure_schema
import web_chat as web


@contextmanager
def abandoned_once(_self):
    """Fault injection, not a real Windows abandoned mutex."""
    yield True


class Fixture:
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'a5.db'
        ensure_schema(self.path)
        self.store = ActionStore(self.path)
        self.command = [sys.executable, '-B', '-c', 'import time; time.sleep(20)']

    def query(self, sql, args=()):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql, args)]

    def write(self, sql, args=()):
        with closing(sqlite3.connect(self.path)) as db, db:
            return db.execute(sql, args).lastrowid

    def message(self, room, agent='codex'):
        return self.write("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES (?,?,'user','','','pending')""", (room, agent))

    def job(self, job='job', *, role='collaborator', agent='codex', message=True, next_agent=None, reserve=True):
        plan = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='task', agent_id=agent, instruction='work', depends_on=[])])
        if next_agent:
            plan['tasks'].append(dict(task_id='next', agent_id=next_agent, instruction='follow up', depends_on=[]))
        self.store.create(job, 'A5 controlled test', plan)
        self.store.initialize(job, round_limit=20, entry_rounds=1)
        self.store.bind(job, job)
        if role == 'final':
            self.store.prepare_final(job, 'deliver existing results')
        with self.store.transaction() as db:
            db.execute('INSERT INTO collab_authorizations VALUES (?,?)',
                       (job, json.dumps([target for target in (agent,next_agent) if target and target != 'codex'])))
        if not reserve:
            return None
        self.store.reserve_attempt(job, 'call', agent, role, 'work', task_id='task' if role == 'collaborator' else None)
        if message:
            with self.store.job_transaction(job) as db:
                number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,?,'user','','','pending')", (job,agent)).lastrowid
                bind_message(db,job,'call',number)
                return number
        return None

    def entry_message(self, room, agent='codex'):
        with self.store.transaction() as db:
            number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,?,'user','','','pending')", (room,agent)).lastrowid
            register_entry_attempt(db,number,agent,room,'Entry fixture')
            return number

    def execution(self, job='job', *, message=None, agent='codex', **kwargs):
        if message is None:
            message = self.job(job, agent=agent)
        return Execution(self.path, instance_id='fixture', agent_id=agent,
            conversation_id=job, working_directory=self.directory,
            source_kind='collaboration', message_id=message, job_id=job,
            call_id='call', **kwargs)

    def record(self, execution):
        row = self.query('SELECT * FROM execution_runs WHERE run_id=?', (execution.token.run_id,))[0]
        return row, json.loads(row['config_snapshot'])[STARTUP_KEY]

    def stop_external(self, job='job', method='action'):
        code = ("import sys; from workbench.collaboration.collaboration_actions import ActionStore; "
                "s=ActionStore(sys.argv[1]); j=sys.argv[2]; "
                "s.operate(j,j,'external-stop','stop') if sys.argv[3]=='action' else s.stop(j)")
        result = subprocess.run([sys.executable, '-B', '-c', code, str(self.path), job, method],
            cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    @contextmanager
    def web_context(self):
        with ExitStack() as stack:
            for name, value in (('DB_PATH', self.path), ('SERVICE_INSTANCE_ID', 'fixture'),
                                ('resolve_working_directory', lambda room: self.directory)):
                stack.enter_context(patch.object(web, name, value))
            try:
                yield
            finally:
                with web.ACTIVE_RUNS_LOCK:
                    web.ACTIVE_RUNS.clear()
                    web.COLLAB_MESSAGES.clear()

    @contextmanager
    def controlled_native(self, execution, *, completes=False, cleanup=True):
        """Run real ManagedProcess control flow with explicitly synthetic OS data."""
        process = ManagedProcess()
        state = SimpleNamespace(resumes=0, terminations=0, wait_without_lock=0)

        def create(*_args):
            process.info.dwProcessId = 12345
            process.info.hProcess, process.info.hThread, process.job_handle = 101, 102, 103

        def resume(_handle):
            # The intent must already be committed and visible to another connection.
            self.assertEqual(self.record(execution)[1]['resume'], 'intent')
            state.resumes += 1
            return 1

        def terminate(_handle, _code):
            execution.arbitration.require_held()
            state.terminations += 1
            return 1

        def poll():
            if state.terminations:
                # A second acquisition in the same thread would fail if the
                # cleanup wait accidentally retained the job guard.
                with execution.arbitration.hold():
                    state.wait_without_lock += 1
                return 1
            return 0 if completes and state.resumes else None

        api = SimpleNamespace(k=SimpleNamespace(ResumeThread=resume,
            TerminateJobObject=terminate, CloseHandle=lambda handle: 1), check=lambda value: value)
        with ExitStack() as stack:
            stack.enter_context(patch('workbench.execution.execution_runtime.ManagedProcess', return_value=process))
            stack.enter_context(patch('workbench.execution.managed_process._WinAPI', return_value=api))
            stack.enter_context(patch.object(process, '_create', side_effect=create))
            stack.enter_context(patch.object(process, 'creation_filetime', return_value=987654321))
            stack.enter_context(patch.object(process, '_poll', side_effect=poll))
            stack.enter_context(patch.object(process, '_active', side_effect=lambda: 0 if
                (state.terminations and cleanup) or (state.resumes and completes) else 1))
            yield state


class StopStartTests(Fixture, unittest.TestCase):
    def test_both_stop_apis_block_reserve_claim_dispatch_and_admission(self):
        for method in ('action', 'batch'):
            with self.subTest(method=method):
                message = self.job(method)
                queued_job = method + '-queued'
                self.job(queued_job, message=False, reserve=False)
                self.store.open_batch(queued_job, 'batch', ['task'], [], 'codex')
                self.stop_external(method, method)
                self.stop_external(queued_job, method)
                used = self.store.snapshot(method)['used']
                with self.assertRaises(ValueError):
                    self.store.reserve(method, [('new', 'codex', 'collaborator')])
                self.assertIsNone(self.store.claim(queued_job, 'task'))
                with self.assertRaises(CollaborationStopped):
                    self.execution(method, message=message)
                service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
                before = len(self.query('SELECT * FROM workbench_messages'))
                with self.web_context(), patch.object(web, 'collaboration_service', return_value=service), \
                        patch.object(web, 'run_codex') as worker:
                    reply = web.invoke_collaboration(method, 'codex', 'collaborator', 'work', call_id='call')
                self.assertEqual(reply.state, 'cancelled')
                worker.assert_not_called()
                self.assertEqual(len(self.query('SELECT * FROM workbench_messages')), before)
                self.assertEqual(self.query('SELECT * FROM execution_runs'), [])
                self.assertEqual(self.store.snapshot(method)['used'], used)
                self.assertEqual(used, 2)

    def test_stop_in_message_to_run_gap_cancels_message_without_admission(self):
        self.job(message=False)
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        original = web.register_active_run

        def register(*args, **kwargs):
            original(*args, **kwargs)
            self.stop_external()

        with self.web_context(), patch.object(web, 'collaboration_service', return_value=service), \
                patch.object(web, 'register_active_run', register), patch.object(web, 'run_codex') as worker:
            reply = web.invoke_collaboration('job', 'codex', 'collaborator', 'work', call_id='call')
        self.assertEqual(reply.state, 'cancelled')
        self.assertEqual(self.query('SELECT status FROM workbench_messages'), [{'status': 'cancelled'}])
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])
        worker.assert_not_called()
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_message_stop_at_registry_publication_closes_original_call_without_run(self):
        self.job(message=False)
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        original = web.register_active_run
        observed = []
        def register(*args, **kwargs):
            original(*args, **kwargs)
            run = web.active_run(args[0])
            observed.append(run['collaboration'])
            self.assertIsNone(run['execution'])
            self.assertTrue(web.stop_active_run(args[0]))
            self.assertEqual(self.query("SELECT state FROM collab_calls WHERE call_id='call'")[0]['state'], 'cancelled')
        with self.web_context(), patch.object(web, 'collaboration_service', return_value=service), \
                patch.object(web, 'register_active_run', register), patch.object(web, 'run_codex') as worker:
            first = web.invoke_collaboration('job', 'codex', 'collaborator', 'work', call_id='call')
            self.assertEqual(first.state, 'cancelled')
            # A separate caller has no original execution_run to discover, yet
            # the cancelled call now stops it before a replacement message.
            duplicate = web.invoke_collaboration('job', 'codex', 'collaborator', 'work', call_id='call')
        self.assertEqual(observed, [('job', 'call')])
        self.assertEqual(duplicate.state, 'cancelled')
        worker.assert_not_called()
        self.assertEqual(self.query('SELECT status FROM workbench_messages'), [{'status': 'cancelled'}])
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])
        self.assertEqual(self.store.snapshot('job')['phase'], 'working')
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_message_stop_never_authorizes_followup_before_original_release(self):
        for cleanup in (True, False):
            job = 'confirmed' if cleanup else 'unknown'
            with self.subTest(exit=job), self.web_context():
                message = self.job(job, next_agent='grok')
                service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration,
                                               finalize_message=web.finalize_message)
                web.register_active_run(message, job, 'codex', collaboration=(job, 'call'))
                execution = web.begin_execution(message, source_kind='collaboration', job_id=job, call_id='call')
                resumed, release = threading.Event(), threading.Event()
                results, errors = [], []
                def stage(name, process):
                    if name == 'after_resume':
                        resumed.set()
                        if not release.wait(5):
                            raise TimeoutError('test release missing')
                def launch():
                    try:
                        results.append(execution.launch(self.command, snapshot={}, on_stage=stage, cleanup_timeout=.02))
                    except Exception as error:
                        errors.append(error)
                with self.controlled_native(execution, cleanup=cleanup) as native, \
                        patch.object(web, 'collaboration_service', return_value=service):
                    worker = threading.Thread(target=launch)
                    worker.start()
                    try:
                        self.assertTrue(resumed.wait(5))
                        self.assertTrue(web.stop_active_run(message))
                        original, _ = self.record(execution)
                        self.assertEqual((original['state'], original['exit_confirmed'], native.resumes, native.terminations),
                                         ('running', 0, 1, 0))
                        duplicate = web.invoke_collaboration(job, 'codex', 'collaborator', 'repeat', call_id='call')
                        self.assertFalse(duplicate.dispatch_allowed)
                        self.assertEqual(self.query('SELECT state FROM collab_calls WHERE job_id=?', (job,)),
                                         [{'state': 'reserved'}])
                        with self.assertRaises(ValueError):
                            service.store.reserve_attempt(job, 'next', 'grok', 'collaborator', 'follow up', task_id='next')
                        # A late cancellation receipt (or a pre-fix persisted call)
                        # may already be terminal while the original run still lives.
                        receipt = service.store.accept_result(job, 'call', 'late cancelled result',
                                                              error='cancelled', message_id=message)
                        self.assertEqual(receipt.disposition, 'cancelled')
                        duplicate = web.invoke_collaboration(job, 'codex', 'collaborator', 'repeat', call_id='call')
                        self.assertEqual((duplicate.state, duplicate.message_id), ('cancelled', message))
                        self.assertFalse(duplicate.dispatch_allowed)
                        with self.assertRaisesRegex(ValueError, 'execution.*released'):
                            service.store.reserve_attempt(job, 'next', 'grok', 'collaborator', 'follow up', task_id='next')
                        self.assertEqual(self.store.snapshot(job)['used'], 2)
                        self.assertEqual(self.store.snapshot(job)['phase'], 'working')
                    finally:
                        release.set()
                        worker.join(7)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(errors, [])
                    self.assertEqual((native.resumes, native.terminations), (1, 1))
                    self.assertEqual(results[0].exit_evidence, 'confirmed' if cleanup else 'unknown')
                    self.assertEqual(execution.finish('cancelled'), cleanup)
                    duplicate = web.invoke_collaboration(job, 'codex', 'collaborator', 'repeat', call_id='call')
                    self.assertEqual(duplicate.dispatch_allowed, cleanup)
                    if cleanup:
                        self.assertTrue(service.store.reserve_attempt(job, 'next', 'grok', 'collaborator', 'follow up', task_id='next'))
                        with self.store.job_transaction(job) as db:
                            next_message = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,'grok','user','','','pending')", (job,)).lastrowid
                            bind_message(db,job,'next',next_message)
                        followup = Execution(self.path, instance_id='followup', agent_id='grok',
                            conversation_id=job, working_directory=self.directory, source_kind='collaboration',
                            message_id=next_message, job_id=job, call_id='next')
                        self.assertTrue(followup.finish('failed'))  # No second native process was created.
                        self.assertEqual(self.store.snapshot(job)['used'], 3)
                    else:
                        self.assertEqual(self.record(execution)[0]['state'], 'quiescing')
                        with self.assertRaisesRegex(ValueError, 'execution.*released'):
                            service.store.reserve_attempt(job, 'next', 'grok', 'collaborator', 'follow up', task_id='next')
                        self.assertEqual(self.store.snapshot(job)['used'], 2)
                    self.assertEqual(len(self.query('SELECT * FROM execution_runs WHERE source_job_id=?', (job,))),
                                     2 if cleanup else 1)

    def test_message_stop_without_local_execution_cancels_original_persisted_run(self):
        message = self.job(next_agent='grok')
        execution = self.execution(message=message)
        # Another process has admitted the original call, while this local caller
        # only published a second message and has no local Execution to cancel.
        local_message = self.message('job')
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        with self.web_context(), patch.object(web, 'collaboration_service', return_value=service):
            web.register_active_run(local_message, 'job', 'codex', collaboration=('job', 'call'))
            self.assertIsNone(web.active_run(local_message)['execution'])
            self.assertTrue(web.stop_active_run(local_message))
            self.assertEqual(self.record(execution)[0]['cancel_requested'], 1)
            self.assertTrue(execution.tracker.stop_requested(execution.token))
            self.assertEqual(self.query('SELECT state FROM collab_calls'), [{'state': 'reserved'}])
            self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?', (message,)),
                             [{'status': 'pending'}])
            self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?', (local_message,)),
                             [{'status': 'cancelled'}])
            duplicate = web.invoke_collaboration('job', 'codex', 'collaborator', 'repeat', call_id='call')
            self.assertFalse(duplicate.dispatch_allowed)
            with self.assertRaises(ValueError):
                service.store.reserve('job', [('next', 'grok', 'collaborator')])
            self.assertTrue(execution.finish('cancelled'))
            # The explicit protected not_started evidence also permits reception
            # after release, despite exit_confirmed remaining zero.
            duplicate = web.invoke_collaboration('job', 'codex', 'collaborator', 'repeat', call_id='call')
            self.assertTrue(duplicate.dispatch_allowed)
            self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 1)
            self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_release_evidence_survives_new_domain_owner_but_is_not_inferred_for_legacy(self):
        message = self.job(next_agent='grok')
        execution = self.execution(message=message)
        self.assertTrue(execution.finish('failed'))
        original, startup = self.record(execution)
        self.assertEqual((original['exit_confirmed'], startup['exit_evidence']), (0, 'not_started'))
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        with self.web_context(), patch.object(web, 'collaboration_service', return_value=service):
            # Reception of an independently released original run is still valid
            # when its domain now belongs to an unrelated later workbench run.
            later = Execution(self.path, instance_id='later', agent_id='codex',
                conversation_id='job', working_directory=self.directory, source_kind='workbench',
                message_id=self.message('job'))
            try:
                self.assertEqual(self.query("SELECT owner_run_id FROM execution_domains WHERE agent_id='codex'")[0]['owner_run_id'],
                                 later.token.run_id)
                duplicate = web.invoke_collaboration('job', 'codex', 'collaborator', 'repeat', call_id='call')
                self.assertTrue(duplicate.dispatch_allowed)
                self.assertEqual(duplicate.message_id, message)
            finally:
                self.assertTrue(later.finish('failed'))
            # Model a retained pre-A5 terminal record with no explicit no-start
            # evidence: cancellation plus an idle domain must not infer release.
            self.write("UPDATE execution_runs SET config_snapshot='{}' WHERE run_id=?", (execution.token.run_id,))
            self.write("UPDATE collab_calls SET state='cancelled' WHERE job_id='job' AND call_id='call'")
            duplicate = web.invoke_collaboration('job', 'codex', 'collaborator', 'repeat', call_id='call')
            self.assertFalse(duplicate.dispatch_allowed)
            with self.assertRaisesRegex(ValueError, 'execution.*released'):
                service.store.reserve('job', [('next', 'grok', 'collaborator')])
            self.assertEqual(self.query('SELECT state FROM execution_domains'), [{'state': 'idle'}])
            self.assertEqual(self.store.snapshot('job')['used'], 2)
            self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 2)

    def test_cross_process_stop_before_resume_discards_stale_permission(self):
        for method in ('action', 'batch'):
            with self.subTest(method=method):
                execution = self.execution(method)
                observed = []

                def stage(name, process):
                    if name == 'before_resume':
                        self.assertFalse(execution.tracker.stop_requested(execution.token))
                        self.assertEqual(self.record(execution)[0]['state'], 'running')
                        observed.append((process.pid, process.creation_filetime()))
                        self.stop_external(method, method)

                with self.controlled_native(execution) as native:
                    result = execution.launch(self.command, snapshot={}, on_stage=stage, cleanup_timeout=.1)
                self.assertEqual((native.resumes, native.terminations), (0, 1))
                self.assertGreater(native.wait_without_lock, 0)
                self.assertEqual((result.outcome, result.exit_evidence), ('cancelled', 'confirmed'))
                self.assertTrue(execution.finish('completed'))
                run, record = self.record(execution)
                self.assertEqual(run['state'], 'cancelled')
                self.assertEqual(record['resume'], 'blocked')
                self.assertEqual(observed, [(record['pid'], record['created_filetime'])])
                self.assertEqual(self.store.snapshot(method)['used'], 2)

    def test_resume_first_remote_stop_cleans_original_and_late_result_stays_cancelled(self):
        execution = self.execution()

        def stage(name, _process):
            if name == 'after_resume':
                self.assertEqual(self.record(execution)[1]['resume'], 'succeeded')
                self.stop_external()

        with self.controlled_native(execution) as native:
            result = execution.launch(self.command, snapshot={}, on_stage=stage, cleanup_timeout=.1)
        self.assertEqual((native.resumes, native.terminations), (1, 1))
        self.assertEqual((result.outcome, result.exit_evidence), ('cancelled', 'confirmed'))
        self.assertTrue(execution.finish('completed'))
        self.assertEqual(self.record(execution)[0]['state'], 'cancelled')
        receipt = self.store.accept_result('job', 'call', 'late success', {})
        self.assertEqual(receipt.disposition, 'cancelled')
        self.assertFalse(execution.tracker.finish_run(execution.token, outcome='completed', exit_evidence='confirmed'))
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        with self.assertRaises(ValueError):
            self.store.reserve('job', [('another', 'codex', 'collaborator')])

    def test_remote_stop_before_snapshot_or_running_is_cancelled_in_real_worker(self):
        (self.directory / 'AGENTS.md').write_text('fixture entry', encoding='utf-8')
        (self.directory / 'specs').mkdir()
        (self.directory / 'specs' / 'README.md').write_text('fixture index', encoding='utf-8')
        for boundary in ('snapshot', 'running'):
            with self.subTest(boundary=boundary), self.web_context():
                message = self.job(boundary)
                web.register_active_run(message, boundary, 'codex')
                web.active_run(message)['collaboration'] = (boundary, 'call')
                execution = web.begin_execution(message, source_kind='collaboration', job_id=boundary, call_id='call')
                if boundary == 'snapshot':
                    self.stop_external(boundary)
                def stage(name, _process):
                    if name == 'after_create':
                        self.stop_external(boundary)
                with self.controlled_native(execution) as native, \
                        patch.object(web, 'resolve_codex_command', return_value=sys.executable):
                    # Exercise the actual adapter's AgentRunCancelled handler.
                    original_launch = execution.launch
                    def launch(command, **kwargs):
                        if boundary == 'running':
                            kwargs['on_stage'] = stage
                        return original_launch(command, **kwargs)
                    with patch.object(execution, 'launch', side_effect=launch):
                        reply = web.run_codex(boundary, 'work', message, message)
                self.assertEqual(reply.status, 'cancelled', reply.text)
                self.assertEqual(native.resumes, 0)
                self.assertTrue(web.finish_execution(message, outcome=reply.status))
                self.assertEqual(self.query('SELECT status FROM workbench_messages WHERE id=?', (message,))[0]['status'], 'cancelled')
                self.assertEqual(self.record(execution)[0]['state'], 'cancelled')

    def test_repeated_call_or_message_is_refused_even_after_domain_release(self):
        message = self.job()
        execution = self.execution(message=message)
        self.assertTrue(execution.finish('failed'))
        with self.assertRaisesRegex(ValueError, 'already admitted'):
            self.execution(message=message)
        # A new call ID cannot re-label the original message.
        self.write("INSERT INTO collab_calls(job_id,call_id,agent_id,role) VALUES ('job','other','codex','collaborator')")
        with self.assertRaisesRegex(ValueError, 'Original attempt identity required'):
            ExecutionTracker(self.path).begin_run(agent_id='codex', conversation_id='job',
                instance_id='other', source_kind='collaboration', source_job_id='job',
                source_call_id='other', source_message_id=message, config_snapshot={})
        self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 1)
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_source_identity_and_prejob_entry_are_explicit(self):
        message = self.job()
        tracker = ExecutionTracker(self.path)
        args = dict(agent_id='codex', conversation_id='job', instance_id='fixture',
            source_kind='collaboration', source_job_id='job', source_call_id='call',
            source_message_id=message, config_snapshot={})
        for changes in ({'source_job_id': 'missing'}, {'source_call_id': 'other'},
                        {'agent_id': 'grok'}, {'conversation_id': 'another'},
                        {'planning_entry': True}, {'source_message_id': True}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                tracker.begin_run(**{**args, **changes})
        self.write("UPDATE collab_lifecycle SET phase='final_ready' WHERE job_id='job'")
        with self.assertRaisesRegex(ValueError, 'phase'):
            tracker.begin_run(**args)
        entry_message = self.entry_message('entry-room')
        entry = dict(agent_id='codex', conversation_id='entry-room', instance_id='fixture',
            source_kind='collaboration', source_job_id=f'entry-{entry_message}', source_call_id='entry',
            source_message_id=entry_message, config_snapshot={})
        with self.assertRaises(ValueError):
            tracker.begin_run(**entry)  # Missing job is never an automatic exemption.
        token = tracker.begin_run(**entry, planning_entry=True)
        tracker.finish_run(token, outcome='failed', exit_evidence='not_started')
        with self.assertRaises(ValueError):
            tracker.begin_run(**entry, planning_entry=True)
        self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 1)

    def test_entry_stop_before_execution_commits_canonical_cancellation(self):
        with self.web_context():
            message = self.entry_message('entry-room')
            web.register_active_run(message, 'entry-room', 'codex')
            self.assertTrue(web.stop_active_run(message))
            with self.assertRaises(CollaborationStopped):
                ExecutionTracker(self.path).begin_run(agent_id='codex', conversation_id='entry-room',
                    instance_id='fixture', source_kind='collaboration',
                    source_job_id=f'entry-{message}', source_call_id='entry',
                    source_message_id=message, config_snapshot={}, planning_entry=True)
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])

    def test_snapshot_and_diagnostics_preserve_protected_startup_identity(self):
        for agent in ('codex', 'grok'):
            with self.subTest(agent=agent):
                execution = self.execution(agent, agent=agent)
                execution.before_adapter()
                original = self.record(execution)[1]
                self.assertEqual(original['adapter_boundary']['state'], 'entered')
                with self.assertRaises(ValueError):
                    execution.tracker.set_launch_snapshot(execution.token, {STARTUP_KEY: {'resume': 'succeeded'}})
                execution.tracker.set_launch_snapshot(execution.token, {'executable': sys.executable})
                if agent == 'grok':
                    execution.tracker.record_grok_diagnostic(execution.token, {'kind': 'collaboration', 'exit_code': None})
                else:
                    execution.tracker.record_codex_backend(execution.token, 'unknown', 'fixture', process_evidence={})
                self.assertEqual(self.record(execution)[1], original)
                with self.assertRaises(ValueError):
                    execution.tracker.begin_run(agent_id='codex', conversation_id='other',
                        instance_id='fixture', source_kind='workbench', config_snapshot={STARTUP_KEY: {}})
                execution.finish('failed')

    def test_unresolved_intent_never_replays_and_unknown_exit_retains_domain(self):
        execution = self.execution()
        tracker = execution.tracker
        tracker.record_process(execution.token, 12345, 987654321)
        tracker.mark_running(execution.token)
        with self.assertRaisesRegex(RuntimeError, 'between intent'):
            with tracker.resume_guard(execution.token) as permitted:
                self.assertTrue(permitted)
                self.assertEqual(self.record(execution)[1]['resume'], 'intent')
                raise RuntimeError('injected between intent and native receipt')
        self.assertEqual(self.record(execution)[1]['resume'], 'unknown')
        with self.assertRaisesRegex(ValueError, 'replay forbidden'):
            with tracker.resume_guard(execution.token):
                self.fail('Unknown intent cannot grant a new wake')
        tracker.finish_run(execution.token, outcome='failed', exit_evidence='unknown')
        self.assertEqual(self.query('SELECT state FROM execution_domains')[0]['state'], 'quiescing')
        self.assertEqual(self.record(execution)[0]['exit_confirmed'], 0)
        with self.assertRaises(ValueError):
            self.execution(message=self.record(execution)[0]['source_message_id'])
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_abandoned_before_admission_is_durable_and_late_final_cannot_thaw(self):
        for role in ('owner', 'final'):
            with self.subTest(role=role):
                message = self.job(role, role=role)
                with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaisesRegex(ValueError, 'Abandoned'):
                    self.execution(role, message=message)
                # The next ordinary acquisition receives no abandoned flag.
                with self.assertRaises(CollaborationStopped):
                    self.execution(role, message=message)
                with self.assertRaises(ValueError):
                    self.store.open_batch(role, 'late', ['task'], [], 'codex')
                self.assertIsNone(self.store.claim(role, 'task'))
                self.assertEqual(self.store.accept_result(role, 'call', 'late success', {}).disposition, 'cancelled')
                self.assertEqual(self.store.snapshot(role)['phase'], 'stopped')
                self.assertEqual(self.store.snapshot(role)['used'], 2)
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])

    def test_abandoned_finalize_cannot_lose_quarantine_on_failure_or_success(self):
        for role in ('final', 'collaborator'):
            job = 'finalize-' + role
            with self.subTest(role=role):
                message = self.job(job, role=role)
                with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaises(ValueError):
                    self.store.operate(job, job, 'abandoned-finalize', 'finalize')
                self.assertEqual(self.query('SELECT stopped FROM collab_jobs WHERE job_id=?', (job,)),
                                 [{'stopped': 1}])
                with self.assertRaises(CollaborationStopped):
                    self.execution(job, message=message)  # The next acquisition is ordinary.
                service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
                with self.web_context():
                    service.events(job)
                with self.assertRaises(ValueError):
                    self.store.reserve(job, [('new-final', 'codex', 'final')])
                self.assertEqual(self.store.snapshot(job)['phase'], 'stopped')
                self.assertEqual(self.store.snapshot(job)['used'], 2)
                self.assertEqual(self.query('SELECT * FROM collab_events WHERE job_id=?', (job,)), [])
                self.assertEqual(self.query('SELECT * FROM execution_runs WHERE source_job_id=?', (job,)), [])

    def test_abandoned_stop_validation_errors_cannot_roll_back_quarantine(self):
        for failure in ('authorization', 'operation_conflict', 'business_write'):
            with self.subTest(failure=failure):
                message = self.job(failure)
                conversation = 'wrong-room' if failure == 'authorization' else failure
                error_type = ValueError
                if failure == 'operation_conflict':
                    self.store.operate(failure, failure, 'operation', 'append', 'retained update')
                if failure == 'business_write':
                    self.write("""CREATE TRIGGER fail_stop_operation BEFORE INSERT ON collab_operations
                        WHEN NEW.job_id='business_write' BEGIN SELECT RAISE(ABORT,'stop business fault'); END""")
                    error_type = sqlite3.IntegrityError
                with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaises(error_type):
                    self.store.operate(failure, conversation, 'operation', 'stop')
                # Authorization/idempotency/storage errors belong to the action;
                # they cannot erase the earlier, independently committed freeze.
                self.assertEqual(self.query('SELECT stopped FROM collab_jobs WHERE job_id=?', (failure,)),
                                 [{'stopped': 1}])
                life = self.query('SELECT phase,reason FROM collab_lifecycle WHERE job_id=?', (failure,))[0]
                self.assertEqual(life['phase'], 'failed')
                self.assertIn('Abandoned', life['reason'])
                with self.assertRaises(CollaborationStopped):
                    self.execution(failure, message=message)
                self.assertEqual(self.store.snapshot(failure)['used'], 2)
                self.assertEqual(self.query('SELECT * FROM execution_runs WHERE source_job_id=?', (failure,)), [])
                if failure == 'operation_conflict':
                    self.assertEqual(self.query('SELECT content FROM collab_user_updates WHERE job_id=?', (failure,)),
                                     [{'content': 'retained update'}])

    def test_abandoned_stop_cleanup_and_prior_finalize_event_never_reopen(self):
        # Match the running server's independent database binding during release verification.
        from workbench.collaboration.attempt_identity import database_identity
        with closing(sqlite3.connect(self.path)) as db:
            self.enterContext(patch.object(web, 'SERVICE_DATABASE_IDENTITY', database_identity(db)))
        for method in ('action', 'batch'):
            job = 'stop-' + method
            with self.subTest(cleanup=method):
                message = self.job(job)
                execution = self.execution(job, message=message)
                with patch.object(JobArbitration, '_native', abandoned_once):
                    if method == 'action':
                        self.assertTrue(self.store.operate(job, job, 'stop', 'stop'))
                    else:
                        self.store.stop(job)
                life = self.query('SELECT phase,reason FROM collab_lifecycle WHERE job_id=?', (job,))[0]
                self.assertEqual(life['phase'], 'failed')
                self.assertIn('Abandoned', life['reason'])
                self.assertEqual(self.query('SELECT state FROM collab_tasks WHERE job_id=?', (job,)),
                                 [{'state': 'cancelled'}])
                self.assertEqual(self.query('SELECT state FROM collab_calls WHERE job_id=?', (job,)),
                                 [{'state': 'cancelled'}])
                run, _ = self.record(execution)
                self.assertEqual((run['state'], run['cancel_requested'], run['exit_confirmed']), ('pending', 1, 0))
                service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
                if method == 'action':
                    with self.web_context(), self.assertRaises(DispatchHalted):
                        service.events(job)  # Stop intent did not itself release the original execution.
                self.assertTrue(execution.finish('cancelled'))
                with self.web_context():
                    service.events(job)
                self.assertEqual(self.query('SELECT phase,reason FROM collab_lifecycle WHERE job_id=?', (job,))[0], life)
                with self.assertRaises(ValueError):
                    self.store.operate(job, job, 'finalize-after-stop', 'finalize')
                self.assertEqual(self.store.snapshot(job)['used'], 2)
                self.assertEqual(self.store.snapshot(job)['phase'], 'stopped')
        # A finalize event created legitimately BEFORE the abandoned acquisition
        # must also remain unable to reopen final_ready after quiescent handling.
        job = 'prior-finalize'
        message = self.job(job)
        self.store.operate(job, job, 'finalize', 'finalize')
        with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaises(ValueError):
            self.store.operate(job, 'wrong-room', 'stop', 'stop')
        service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
        with self.web_context():
            service.events(job)
        self.assertEqual(self.store.snapshot(job)['phase'], 'stopped')
        self.assertEqual(self.query('SELECT state FROM collab_events WHERE job_id=?', (job,)), [{'state': 'done'}])
        with self.assertRaises(ValueError):
            self.store.reserve(job, [('new-final', 'codex', 'final')])
        with self.assertRaises(CollaborationStopped):
            self.execution(job, message=message)
        self.assertEqual(self.store.snapshot(job)['used'], 2)
        # Stopping cleanup cannot overwrite already-established final results.
        from tests.unit.test_collaboration_foundation import payload
        for method in ('action', 'batch'):
            job = 'completed-' + method
            with self.subTest(completed=method):
                self.job(job, role='owner')
                self.store.open_batch(job, 'batch', ['task'], [], 'codex')
                self.store.claim(job, 'task')
                self.store.finish(job, 'task', 'completed', 'retained task result')
                result = payload()
                result.pop('plan')
                self.assertTrue(self.store.accept(job, 'call', 'retained final result', result))
                before = self.query('SELECT phase,reason,final_text,used FROM collab_lifecycle WHERE job_id=?', (job,))[0]
                self.assertEqual(before['phase'], 'completed')
                with patch.object(JobArbitration, '_native', abandoned_once):
                    if method == 'action':
                        self.store.operate(job, job, 'stop', 'stop')
                    else:
                        self.store.stop(job)
                service = CollaborationService(self.path, web.invoke_collaboration, web.cancel_collaboration)
                with self.web_context():
                    service.events(job)
                self.assertEqual(self.query('SELECT phase,reason,final_text,used FROM collab_lifecycle WHERE job_id=?', (job,))[0], before)
                self.assertEqual(self.query('SELECT stopped FROM collab_jobs WHERE job_id=?', (job,)), [{'stopped': 0}])
                self.assertEqual(self.query('SELECT state,result FROM collab_tasks WHERE job_id=?', (job,)),
                                 [{'state': 'completed', 'result': 'retained task result'}])
                self.assertEqual(self.query('SELECT state,text FROM collab_calls WHERE job_id=?', (job,)),
                                 [{'state': 'completed', 'text': 'retained final result'}])

    def test_abandoned_prejob_entry_remains_failed_after_normal_reopen(self):
        message = self.entry_message('entry-room')
        args = dict(agent_id='codex', conversation_id='entry-room', instance_id='fixture',
            source_kind='collaboration', source_job_id=f'entry-{message}', source_call_id='entry',
            source_message_id=message, config_snapshot={}, planning_entry=True)
        with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaises(ValueError):
            ExecutionTracker(self.path).begin_run(**args)
        self.assertEqual(self.query('SELECT status FROM workbench_messages')[0]['status'], 'failed')
        with self.assertRaises(CollaborationStopped):
            ExecutionTracker(self.path).begin_run(**args)
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])

    def test_cleanup_uncertainty_never_releases_or_refunds(self):
        for failure in ('job_not_empty', 'guard_error'):
            with self.subTest(failure=failure):
                execution = self.execution(failure)
                with self.controlled_native(execution, cleanup=False) as native, ExitStack() as stack:
                    if failure == 'guard_error':
                        stack.enter_context(patch.object(execution.tracker, 'termination_guard',
                            side_effect=sqlite3.OperationalError('cleanup persistence unavailable')))
                    result = execution.launch(self.command, snapshot={}, cleanup_timeout=.02,
                        on_stage=lambda name, process: self.stop_external(failure) if name == 'before_resume' else None)
                self.assertEqual((native.resumes, result.exit_evidence), (0, 'unknown'))
                self.assertFalse(execution.finish('cancelled'))
                self.assertEqual(self.record(execution)[0]['state'], 'quiescing')
                self.assertEqual(self.store.snapshot(failure)['used'], 2)

    def test_resume_receipt_failure_retains_unknown_without_second_wake(self):
        execution = self.execution()
        with self.controlled_native(execution) as native, \
                patch.object(execution.tracker, 'record_resume_result', side_effect=sqlite3.OperationalError('receipt fault')):
            result = execution.launch(self.command, snapshot={}, cleanup_timeout=.1)
        self.assertEqual((native.resumes, native.terminations), (1, 1))
        self.assertEqual((result.outcome, result.exit_evidence), ('failed', 'confirmed'))
        self.assertEqual(self.record(execution)[1]['resume'], 'unknown')
        self.assertTrue(execution.finish('failed'))  # Independent cleanup is known.
        with self.assertRaises(ValueError):
            self.execution(message=self.record(execution)[0]['source_message_id'])
        self.assertEqual(len(self.query('SELECT * FROM execution_runs')), 1)
        self.assertEqual(self.store.snapshot('job')['used'], 2)

    def test_cancel_and_resume_waiting_for_same_lock_do_not_deadlock(self):
        execution = self.execution()
        before_resume, continue_resume = threading.Event(), threading.Event()
        results, errors = [], []
        def stage(name, process):
            if name == 'before_resume':
                before_resume.set()
                if not continue_resume.wait(5):
                    raise TimeoutError('test release missing')
        def launch():
            try:
                results.append(execution.launch(self.command, snapshot={}, on_stage=stage, cleanup_timeout=.1))
            except Exception as error:
                errors.append(error)
        def cancel():
            try:
                execution.cancel()
            except Exception as error:
                errors.append(error)
        with self.controlled_native(execution) as native:
            worker = threading.Thread(target=launch)
            worker.start()
            try:
                self.assertTrue(before_resume.wait(5))
                with execution.arbitration.hold():
                    stopper = threading.Thread(target=cancel)
                    stopper.start()
                    self.assertTrue(execution.cancelled.wait(2))
                    continue_resume.set()
                stopper.join(7)
                worker.join(7)
                self.assertFalse(stopper.is_alive())
                self.assertFalse(worker.is_alive())
            finally:
                continue_resume.set()
                worker.join(10)
        self.assertEqual(errors, [])
        self.assertEqual(native.resumes, 0)
        self.assertEqual((results[0].outcome, results[0].exit_evidence), ('cancelled', 'confirmed'))
        self.assertTrue(execution.finish('completed'))

    def test_store_and_cleanup_abandoned_notifications_are_durable(self):
        self.job('store')
        with patch.object(JobArbitration, '_native', abandoned_once), self.assertRaisesRegex(ValueError, 'Abandoned'):
            self.store.open_batch('store', 'batch', ['task'], [], 'codex')
        self.assertEqual(self.store.snapshot('store')['phase'], 'stopped')
        self.assertIsNone(self.store.claim('store', 'task'))
        execution = self.execution('cleanup')
        original = execution.tracker.termination_guard
        @contextmanager
        def abandoned_cleanup(token):
            with patch.object(JobArbitration, '_native', abandoned_once), original(token):
                yield
        with self.controlled_native(execution) as native, \
                patch.object(execution.tracker, 'termination_guard', abandoned_cleanup):
            result = execution.launch(self.command, snapshot={}, cleanup_timeout=.1,
                on_stage=lambda name, process: process.cancel() if name == 'before_resume' else None)
        self.assertEqual((native.resumes, native.terminations), (0, 1))
        self.assertEqual(result.exit_evidence, 'confirmed')
        self.assertEqual(self.store.snapshot('cleanup')['phase'], 'stopped')
        self.assertEqual(self.query("SELECT state FROM collab_calls WHERE job_id='cleanup'")[0]['state'], 'cancelled')
        self.assertTrue(execution.finish('cancelled'))

    def test_replacement_after_outer_lock_is_rejected_under_migration_barrier(self):
        execution = self.execution()
        original = self.path.read_bytes()
        with execution.arbitration.hold():
            self.path.rename(self.directory / 'original.db')
            self.path.write_bytes(original)
            with execution.tracker._transaction() as db, self.assertRaisesRegex(RuntimeError, 'identity changed'):
                execution.tracker._owned(db, execution.token)
        self.assertEqual(self.record(execution)[0]['state'], 'pending')
        self.assertIsNone(self.record(execution)[1]['pid'])

    def test_same_database_alias_uses_same_key_and_other_database_is_distinct(self):
        alias = self.directory / 'alias.db'
        try:
            alias.symlink_to(self.path)
        except OSError as error:
            self.skipTest('Creating a filesystem symlink is unavailable: ' + str(error))
        other = self.directory / 'other.db'
        ensure_schema(other)
        first = JobArbitration(self.path, 'job')
        self.assertEqual(first.key, JobArbitration(alias, 'job').key)
        self.assertNotEqual(first.key, JobArbitration(other, 'job').key)
        with first.hold(), self.assertRaisesRegex(RuntimeError, 'recursively'):
            with JobArbitration(alias, 'job').hold():
                pass


@unittest.skipUnless(os.name == 'nt', 'Windows production Job/ResumeThread and named mutex integration')
class WindowsStopStartTests(Fixture, unittest.TestCase):
    def test_real_stop_at_both_sides_of_native_resume(self):
        for boundary, expected in (('before_resume', 0), ('after_resume', 1)):
            with self.subTest(boundary=boundary):
                execution = self.execution(boundary)
                api = _WinAPI()
                api.k.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
                api.k.OpenProcess.restype = W.HANDLE
                handles, identities, wakes = [], [], []
                def created(process):
                    handles.append(api.check(api.k.OpenProcess(0x100000, False, process.pid)))
                    self.addCleanup(api.k.CloseHandle, handles[-1])
                    identities.append((process.pid, process.creation_filetime()))
                def stage(name, process):
                    if name == 'resume_succeeded':
                        wakes.append(process.pid)
                    if name == boundary:
                        self.stop_external(boundary)
                result = execution.launch(self.command, snapshot={}, timeout=10,
                    on_created=created, on_stage=stage, cleanup_timeout=3)
                self.assertEqual((result.outcome, result.exit_evidence), ('cancelled', 'confirmed'))
                self.assertEqual(len(wakes), expected)
                self.assertTrue(execution.finish('completed'))
                run, record = self.record(execution)
                self.assertEqual(identities, [(record['pid'], record['created_filetime'])])
                self.assertEqual((run['state'], run['exit_confirmed']), ('cancelled', 1))
                self.assertEqual(record['resume'], 'succeeded' if expected else 'blocked')
                self.assertEqual(api.k.WaitForSingleObject(handles[0], 0), 0)
                self.assertEqual(self.store.snapshot(boundary)['used'], 2)

    def test_real_abandoned_mutex_before_run_stays_closed_after_normal_acquisition(self):
        message = self.job()
        gate = JobArbitration(self.path, 'job')
        kernel = C.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [W.LPVOID, W.BOOL, W.LPCWSTR]
        kernel.CreateMutexW.restype = W.HANDLE
        kernel.CloseHandle.argtypes = [W.HANDLE]
        anchor = kernel.CreateMutexW(None, False, gate.name)
        self.assertTrue(anchor)
        self.addCleanup(kernel.CloseHandle, anchor)
        # Keep the named object alive while the holder exits without ReleaseMutex.
        code = ('import os,sys; from workbench.execution.stop_start_arbitration import JobArbitration\n'
                'with JobArbitration(sys.argv[1], "job").hold(): os._exit(0)')
        subprocess.run([sys.executable, '-B', '-c', code, str(self.path)],
            cwd=Path(__file__).resolve().parents[2], check=True, timeout=8)
        with self.assertRaisesRegex(ValueError, 'Abandoned'):
            self.execution(message=message)
        with self.assertRaises(CollaborationStopped):
            self.execution(message=message)
        self.assertEqual(self.query('SELECT * FROM execution_runs'), [])
        self.assertEqual(self.store.snapshot('job')['used'], 2)


if __name__ == '__main__':
    unittest.main()
