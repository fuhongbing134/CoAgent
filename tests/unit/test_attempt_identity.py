"""A3 production identity boundaries with temporary SQLite and controlled workers.

All process/exit facts injected here are fixtures, not live Agent acceptance.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, ExitStack
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.collaboration.attempt_identity import (
    bind_message, canonical, record_evidence, register_entry_attempt)
from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.collaboration_service import CollaborationService, DispatchHalted
from workbench.execution.execution_inspection import read_attempt_snapshot
from workbench.execution.execution_tracking import ExecutionTracker, StaleRun
from tests.unit.test_collaboration_foundation import payload
import web_chat as web


def reply(status='completed'):
    result = payload()
    result.pop('plan')
    result['status'] = status
    if status == 'waiting_user':
        result['questions'] = ['Which next step?']
    return result


def envelope(item):
    return 'Fixture\n```agent-collaboration\n' + json.dumps(item) + '\n```'


class AttemptIdentityTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.directory / 'attempts.db'
        self.store = ActionStore(self.path, finalize_message=web.finalize_message)
        self.enterContext(patch.object(web, 'DB_PATH', self.path))
        self.enterContext(patch.object(web, 'SERVICE_INSTANCE_ID', 'fixture'))
        self.enterContext(patch.object(web, 'resolve_working_directory', return_value=self.directory))
        self.addCleanup(self.clear_runs)

    @staticmethod
    def clear_runs():
        with web.ACTIVE_RUNS_LOCK:
            web.ACTIVE_RUNS.clear()
            web.COLLAB_MESSAGES.clear()

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(r) for r in db.execute('SELECT * FROM ' + table + ' ORDER BY rowid')]

    def create(self, *, tasks=None, job='job'):
        plan = dict(owner_id='codex', final_responder_id='codex', tasks=tasks or [
            dict(task_id='t', agent_id='codex', instruction='work', depends_on=[]),
            dict(task_id='downstream', agent_id='codex', instruction='next', depends_on=['t'])])
        self.store.create(job, 'Request', plan)
        self.store.initialize(job)
        self.store.bind(job, 'room')
        return plan

    def reserve(self, call='call', *, task='t', instruction='work', role='collaborator'):
        return self.store.reserve_attempt('job', call, 'codex', role, instruction,
                                          task_id=task if role == 'collaborator' else None)

    def message(self, call='call'):
        with self.store.job_transaction('job') as db:
            number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room','codex','user','','','pending')").lastrowid
            bind_message(db, 'job', call, number)
            return number

    def begin(self, number, **overrides):
        args = dict(agent_id='codex', conversation_id='room', instance_id='fixture',
                    source_kind='collaboration', source_job_id='job', source_call_id='call',
                    source_message_id=number, config_snapshot={})
        args.update(overrides)
        tracker = ExecutionTracker(self.path)
        return tracker, tracker.begin_run(**args)

    def test_parallel_same_task_claims_once_and_charges_once(self):
        self.create()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda i: self.reserve('call-' + str(i)), range(16)))
        self.assertEqual(sum(r['created'] for r in results), 1)
        self.assertEqual(len({r['attempt']['call_id'] for r in results}), 1)
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(len(self.rows('collab_calls')), 1)
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'running')

    def test_conflicts_and_reservation_rollback_leave_no_debit(self):
        self.create()
        with self.assertRaisesRegex(ValueError, 'identity/instruction'):
            self.reserve(instruction='different')
        with self.assertRaisesRegex(ValueError, 'dependency-ready'):
            self.reserve(task='downstream', instruction='next')
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_attempt BEFORE INSERT ON collab_attempts BEGIN SELECT RAISE(ABORT,'attempt fault'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError, 'attempt fault'):
            self.reserve()
        self.assertEqual(self.store.snapshot('job')['used'], 1)
        self.assertEqual(self.rows('collab_calls'), [])
        self.assertEqual(self.rows('collab_tasks')[0]['state'], 'pending')

    def test_call_without_attempt_is_not_repaired_by_agent_or_role(self):
        self.create()
        self.store.reserve('job',[('call','codex','collaborator')])
        before = (self.store.snapshot('job'),self.rows('collab_calls'),self.rows('collab_tasks'))
        with self.assertRaisesRegex(ValueError,'no original attempt association'):
            self.reserve()
        self.assertEqual(self.rows('collab_attempts'),[])
        self.assertEqual((self.store.snapshot('job'),self.rows('collab_calls'),self.rows('collab_tasks')),before)

    def test_role_namespace_cannot_collide_with_any_task_text(self):
        names = ['entry', '["entry"]', '["final"]', 'owner', '任务\\"name']
        self.create(tasks=[dict(task_id=name,agent_id='codex',instruction='work',depends_on=[]) for name in names])
        for number, name in enumerate(names):
            claim = self.reserve(str(number), task=name)
            self.assertEqual(claim['attempt']['logical_task_key'], canonical(['task', name]))
            self.store.accept('job', str(number), 'accepted-' + str(number), reply())
        self.store.prepare_final('job', 'Finish')
        self.reserve('final', role='final')
        keys = [r['logical_task_key'] for r in self.rows('collab_attempts')]
        self.assertEqual(len(set(keys)), len(names) + 1)
        self.assertIn(canonical(['final']), keys)

    def test_unauthorized_stop_and_budget_deny_new_attempts(self):
        self.create(tasks=[dict(task_id='t',agent_id='grok',instruction='work',depends_on=[])])
        with self.assertRaisesRegex(ValueError, 'authorized'):
            self.store.reserve_attempt('job','grok','grok','collaborator','work',task_id='t')
        with self.store.transaction() as db:
            db.execute("INSERT INTO collab_authorizations VALUES ('job','[\"grok\"]')")
            db.execute("UPDATE collab_lifecycle SET round_limit=3 WHERE job_id='job'")
        with self.assertRaisesRegex(ValueError, 'budget'):
            self.store.reserve_attempt('job','grok','grok','collaborator','work',task_id='t')
        self.store.operate('job','room','stop','stop')
        with self.assertRaisesRegex(ValueError, 'stopped'):
            self.store.reserve_attempt('job','grok','grok','collaborator','work',task_id='t')
        self.assertEqual(self.rows('collab_attempts'), [])
        self.assertEqual(self.store.snapshot('job')['used'], 1)

    def test_owner_cause_ignores_used_and_own_results_but_tracks_progress(self):
        self.create()
        first = self.reserve('owner-1', role='owner')
        self.store.accept('job', 'owner-1', 'Continue', reply('continue_work'))
        with self.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET used=used+1 WHERE job_id='job'")
        duplicate = self.reserve('owner-new-uuid', role='owner')
        self.assertFalse(duplicate['created'])
        self.assertEqual(duplicate['attempt']['logical_task_key'], first['attempt']['logical_task_key'])
        task = self.reserve('task-call')
        self.store.accept('job', task['attempt']['call_id'], 'Done', reply())
        next_decision = self.reserve('owner-2', role='owner')
        self.assertTrue(next_decision['created'])
        self.assertNotEqual(first['attempt']['logical_task_key'], next_decision['attempt']['logical_task_key'])

    def test_owner_prompt_is_frozen_and_append_supersedes_original_reply(self):
        self.create()
        observed = []
        service = CollaborationService(self.path,
            lambda job, agent, role, prompt, **kw: (observed.append(prompt) or ('completed', envelope(reply('waiting_user')))),
            lambda job: True)
        original = service.store.reserve_attempt
        def reserve_and_append(*args, **kwargs):
            reservation = original(*args, **kwargs)
            service.store.operate('job','room','new-update','append','NEW MATERIAL')
            return reservation
        with patch.object(service.store, 'reserve_attempt', side_effect=reserve_and_append):
            self.assertEqual(service.call('job','codex','owner','review')['status'], 'user_update_received')
        self.assertNotIn('NEW MATERIAL', observed[0])
        self.assertEqual(service.call('job','codex','owner','review')['status'], 'waiting_user')
        self.assertIn('NEW MATERIAL', observed[1])
        self.assertEqual(service.call('job','codex','owner','review')['status'], 'waiting_user')
        self.assertEqual(len(observed), 2)
        self.assertEqual(len(self.rows('collab_attempts')), 2)

    def test_parallel_service_duplicate_never_invokes_again(self):
        self.create()
        entered, release = threading.Event(), threading.Event()
        invoked = []
        def invoke(*args, **kwargs):
            invoked.append(kwargs['call_id'])
            entered.set()
            self.assertTrue(release.wait(5))
            return 'completed', envelope(reply())
        service = CollaborationService(self.path, invoke, lambda job: True)
        with ThreadPoolExecutor(max_workers=2) as pool:
            future = pool.submit(service.call,'job','codex','collaborator','work',task_id='t')
            self.assertTrue(entered.wait(5))
            with self.assertRaises(DispatchHalted):
                service.call('job','codex','collaborator','work',task_id='t')
            release.set()
            self.assertEqual(future.result()['status'], 'completed')
        self.assertEqual(len(invoked), 1)
        self.assertEqual(self.store.snapshot('job')['used'], 2)
        self.assertEqual(service.call('job','codex','collaborator','work',task_id='t')['status'], 'completed')
        self.assertEqual(len(invoked), 1)

    def test_direct_clarify_cannot_claim_ordinary_plan(self):
        self.create()
        with self.assertRaisesRegex(ValueError, 'clarification placeholder'):
            self.store.reserve_attempt('job','clarify','codex','owner','clarify',continuation_kind='clarify')
        self.assertEqual(self.store.snapshot('job')['used'], 1)
        self.assertEqual(self.rows('collab_attempts'), [])

    def test_dispatch_message_without_run_is_not_replayed(self):
        self.create(); self.reserve(); message = self.message()
        service = CollaborationService(self.path,web.invoke_collaboration,web.cancel_collaboration)
        with patch.object(web,'collaboration_service',return_value=service), patch.object(web,'run_codex') as worker:
            for _ in range(2):
                result = web.invoke_collaboration('job','codex','collaborator','work',call_id='call')
                self.assertFalse(result.dispatch_allowed)
                self.assertEqual(result.message_id,message)
        worker.assert_not_called()
        self.assertEqual(len(self.rows('workbench_messages')),1)
        self.assertEqual(self.rows('execution_runs'),[])
        self.assertEqual(len(self.rows('collab_attempt_evidence')),1)

    def test_dispatch_message_and_binding_rollback_together(self):
        self.create(); self.reserve()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_message BEFORE UPDATE OF message_id ON collab_attempts BEGIN SELECT RAISE(ABORT,'message fault'); END")
        service = CollaborationService(self.path,web.invoke_collaboration,web.cancel_collaboration)
        with patch.object(web,'collaboration_service',return_value=service), patch.object(web,'run_codex') as worker:
            with self.assertRaisesRegex(sqlite3.IntegrityError,'message fault'):
                web.invoke_collaboration('job','codex','collaborator','work',call_id='call')
        worker.assert_not_called()
        self.assertEqual(self.rows('workbench_messages'),[])
        self.assertIsNone(self.rows('collab_attempts')[0]['message_id'])

    def test_run_binding_rollback_preserves_original_dispatch(self):
        self.create(); self.reserve(); number = self.message()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_run BEFORE UPDATE OF run_id ON collab_attempts BEGIN SELECT RAISE(ABORT,'run fault'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError,'run fault'):
            self.begin(number)
        self.assertEqual(self.rows('execution_runs'),[])
        self.assertEqual(self.rows('execution_domains'),[])
        self.assertEqual(self.rows('collab_attempts')[0]['dispatch_stage'],'dispatched')
        self.assertEqual(self.rows('collab_attempt_evidence')[0]['stage'],'admission')

    def test_admission_identity_and_source_relabelling_are_rejected(self):
        self.create(); self.reserve(); number = self.message()
        for override in (dict(source_kind='workbench',source_job_id=None,source_call_id=None),
                         dict(source_kind='other'),dict(source_call_id='wrong'),
                         dict(agent_id='grok'),dict(conversation_id='wrong'),dict(planning_entry=True)):
            with self.subTest(override=override), self.assertRaises(ValueError):
                self.begin(number,**override)
        self.assertEqual(self.rows('execution_runs'),[])
        self.assertEqual(self.rows('execution_domains'),[])
        _, unrelated = self.begin(999,source_kind='workbench',source_job_id=None,source_call_id=None)
        self.assertTrue(unrelated.run_id)

    def test_full_chain_keeps_failure_stages_and_unknown_side_effects(self):
        self.create(); self.reserve(); number = self.message()
        tracker, token = self.begin(number)
        tracker.mark_running(token)
        tracker.finish_run(token,outcome='completed',exit_evidence='confirmed')  # Synthetic execution evidence.
        receipt = self.store.accept_result('job','call','invalid protocol',error='Missing protocol',message_id=number)
        self.assertEqual(receipt.disposition,'rejected')
        snapshot = read_attempt_snapshot(self.path,'job')
        attempt = snapshot['attempts'][0]
        self.assertEqual((attempt['original_task_id'],attempt['message_id'],attempt['run_id']),('t',number,token.run_id))
        self.assertEqual(self.rows('collab_tasks')[0]['state'],'failed')
        self.assertEqual({e['stage'] for e in snapshot['evidence']},{'exit:confirmed','protocol'})
        for item in snapshot['evidence']:
            details = item['details']
            self.assertFalse(details['retry_allowed'])
            self.assertFalse(details['rollback'])
            self.assertEqual((details['file_changes'],details['external_effects']),('unknown','unknown'))
            self.assertTrue(details['process']['identity_verified'])
            self.assertEqual(details['process']['exit_evidence'],'confirmed')
        self.assertEqual(self.rows('collab_tasks')[1]['state'],'pending')

    def test_result_and_task_commit_once_with_downstream_unique_claim(self):
        self.create(); self.reserve()
        with self.store.transaction() as db:
            db.execute("CREATE TRIGGER fail_settle BEFORE UPDATE OF state ON collab_tasks WHEN NEW.state='completed' BEGIN SELECT RAISE(ABORT,'settle fault'); END")
        with self.assertRaisesRegex(sqlite3.IntegrityError,'settle fault'):
            self.store.accept('job','call','done',reply())
        self.assertEqual(self.rows('collab_calls')[0]['state'],'reserved')
        self.assertEqual(self.rows('collab_tasks')[0]['state'],'running')
        with self.store.transaction() as db:
            db.execute('DROP TRIGGER fail_settle')
        self.assertTrue(self.store.accept('job','call','done',reply()))
        self.assertFalse(self.store.accept('job','call','done',reply()))
        self.assertTrue(self.reserve('downstream',task='downstream',instruction='next')['created'])
        self.assertFalse(self.reserve('duplicate',task='downstream',instruction='next')['created'])
        self.assertEqual(self.store.snapshot('job')['used'],3)

    def test_single_message_cancel_settles_task_after_original_exit(self):
        self.create(); self.reserve(); number = self.message()
        tracker, token = self.begin(number)
        web.register_active_run(number,'room','codex',collaboration=('job','call'))
        self.assertTrue(web.stop_active_run(number))
        tracker.finish_run(token,outcome='cancelled',exit_evidence='not_started')
        receipt = self.store.accept_result('job','call','late',reply(),message_id=number)
        self.assertEqual(receipt.disposition,'cancelled')
        self.assertEqual(self.rows('collab_tasks')[0]['state'],'cancelled')
        self.assertEqual(self.rows('collab_calls')[0]['state'],'cancelled')
        self.assertEqual(self.store.snapshot('job')['used'],2)
        self.assertTrue(self.reserve('owner',role='owner')['created'])

    def test_single_message_cancel_before_admission_uses_plain_web_connection(self):
        self.create(); self.reserve(); number = self.message()
        web.register_active_run(number,'room','codex',collaboration=('job','call'))
        self.assertTrue(web.stop_active_run(number))
        self.assertEqual(self.rows('collab_tasks')[0]['state'],'cancelled')
        with self.assertRaises(ValueError):
            self.begin(number)
        self.assertEqual(self.rows('execution_runs'),[])

    def test_bound_run_conflict_prevents_resume_but_old_exit_can_reconcile(self):
        self.create(); self.reserve(); number = self.message()
        tracker, token = self.begin(number)
        tracker.record_process(token,123,456)  # Controlled identity only; no native process.
        with self.store.transaction() as db:
            db.execute("UPDATE collab_attempts SET run_id='conflict' WHERE job_id='job'")
        with self.assertRaisesRegex(StaleRun,'attempt/run binding'):
            with tracker.resume_guard(token):
                self.fail('Conflicting identity must never reach resume')
        self.assertEqual(json.loads(self.rows('execution_runs')[0]['config_snapshot'])['collaboration_startup']['resume'],'not_requested')
        with self.store.transaction() as db:
            db.execute("DELETE FROM collab_attempts WHERE job_id='job'")
            db.execute("DELETE FROM collab_job_identity WHERE job_id='job'")
        self.assertTrue(tracker.finish_run(token,outcome='failed',exit_evidence='confirmed'))
        self.assertEqual(self.rows('execution_domains')[0]['state'],'idle')

    def test_entry_cannot_replace_registered_prompt_before_first_worker(self):
        with closing(web.connect_workbench()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room','codex','user','','','pending')").lastrowid
            register_entry_attempt(db,number,'codex','room','@Codex original')
        web.register_active_run(number,'room','codex')
        with patch.object(web,'run_codex') as worker:
            web.run_agent_task('codex','room','@Codex replacement',number,0)
        worker.assert_not_called()
        self.assertEqual(self.rows('execution_runs'),[])
        self.assertEqual(self.rows('workbench_messages')[0]['status'],'failed')
        self.assertEqual(self.rows('collab_attempts')[0]['instruction'],'@Codex original')
        self.assertEqual(self.rows('collab_attempt_evidence')[0]['stage'],'admission')

    def test_entry_identity_and_evidence_work_on_plain_web_connection(self):
        with closing(web.connect_workbench()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            number = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES ('room','codex','user','','','pending')").lastrowid
            register_entry_attempt(db,number,'codex','room','Plan')
            self.assertTrue(record_evidence(db,f'entry-{number}','entry',stage='admission',
                source='controlled_fixture',classification='rejected',reason='Before process creation'))
        tracker, token = self.begin(number,source_job_id=f'entry-{number}',source_call_id='entry',planning_entry=True)
        tracker.finish_run(token,outcome='failed',exit_evidence='not_started')
        snapshot = read_attempt_snapshot(self.path,f'entry-{number}')
        self.assertEqual(snapshot['attempts'][0]['run_id'],token.run_id)
        self.assertEqual(len(snapshot['evidence']),2)
        self.assertEqual(self.rows('collab_jobs'),[])


if __name__ == '__main__':
    unittest.main()
