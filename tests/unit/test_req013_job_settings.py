"""REQ-013 D2. Private databases and synthetic completion, no model or network."""
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.unit.test_collaboration_foundation import payload
from workbench.agents.model_settings import defaults
from workbench.collaboration.attempt_identity import bind_message, register_entry_attempt, validate_attempt
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.collaboration.retry_coordinator import ControlledRetryCoordinator
from workbench.execution.execution_runtime import ExecutionAdmissionError
from workbench.execution.preflight_evidence import ControlledPreflight, ControlledPreflightFailure
from workbench.execution.recovery import REGISTRY
from workbench.execution.web_runs import begin_execution
from workbench.storage.web_store import finalize_message, stage_collaboration_reply


def wire(item):
    return 'Controlled fixture\n```agent-collaboration\n' + json.dumps(item) + '\n```'


class JobModelSettingsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='req013-job-')))
        self.control = ControlledPreflight.create(self.root / 'scope')
        self.path = self.control.database
        self.calls = []
        self.settings = defaults()
        self.settings['revision'] = 7
        self.settings['agents']['codex'].update(model='gpt-6-sol', effort='high')
        self.settings['agents']['grok'].update(model='grok-4.7', effort='low')
        self.settings['agents']['deepseek-harness'].update(model='deepseek-flash')
        self.restart('first')

    def restart(self, instance):
        self.instance = instance
        self.service = CollaborationService(self.path, self.invoke, lambda job: True,
                                            finalize_message=finalize_message)

    @staticmethod
    def message(db, agent):
        return db.execute("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES ('room',?,'user','','fixture','pending')""", (agent,)).lastrowid

    def begin(self, number, agent, job=None, call=None, **fields):
        run = dict(agent_id=agent, conversation_id='room', state_lock=threading.RLock(),
                   claimed=False, cancel_requested=False, **fields)
        execution = begin_execution(number, source_kind='collaboration' if job else 'workbench',
            job_id=job, call_id=call, planning_entry=call == 'entry', DB_PATH=self.path,
            SERVICE_INSTANCE_ID=self.instance, active_run=lambda _: run,
            resolve_working_directory=lambda _: self.control.workspace)
        self.addCleanup(REGISTRY.detach_message, self.path, number)
        return execution

    def finish(self, execution, outcome='completed', reply=None):
        tracker, token = execution.tracker, execution.token
        tracker.set_launch_snapshot(token, {'backend': 'fixture'})
        tracker.mark_running(token)
        execution.result = SimpleNamespace(exit_evidence='confirmed')
        if reply is not None:
            stage_collaboration_reply(*reply, token=token, connect_workbench=lambda: sqlite3.connect(self.path))
        self.assertTrue(execution.finish(outcome))
        with self.service.store.transaction() as db:
            return json.loads(db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?',
                                         (token.run_id,)).fetchone()[0])

    def entry(self, settings, waiting=True):
        with self.service.store.transaction() as db:
            number = self.message(db, 'codex')
            register_entry_attempt(db, number, 'codex', 'room', 'Read')
        job = f'entry-{number}'
        execution = self.begin(number, 'codex', job, 'entry',
                               model_settings_required=True, model_settings=settings)
        execution.before_adapter()
        execution.model_settings['agents'].clear()
        snapshot = self.finish(execution)
        self.assertEqual(snapshot['collaboration_startup']['model_settings'], settings)
        self.assertEqual(snapshot['model_requested'], settings['agents']['codex']['model'])
        self.assertEqual(snapshot['effort_requested'], settings['agents']['codex']['effort'])
        item = payload()
        item['plan']['tasks'] = [dict(task_id='task', agent_id='grok', instruction='Read', depends_on=[])]
        item.update(status='waiting_user' if waiting else 'request_collaboration',
                    questions=['Proceed?'] if waiting else [])
        raw = wire(item) + ('' if waiting else '\n@Grok')
        with self.service.store.transaction() as db:
            db.execute("UPDATE workbench_messages SET content=?,status='completed' WHERE id=?", (raw, number))
        self.service.register_entry(job, 'room', 'codex', 'Read', item, raw, entry_message_id=number)
        return job

    def bind(self, job, call, agent, role, permit=None):
        with self.service.store.job_transaction(job) as db:
            validate_attempt(db, job_id=job, call_id=call, agent_id=agent, conversation_id='room',
                             role=role, retry_permit=permit)
            number = self.message(db, agent)
            bind_message(db, job, call, number)
        return number

    def invoke(self, job, agent, role, prompt, *, call_id, retry_permit=None, **kwargs):
        number = self.bind(job, call_id, agent, role, retry_permit)
        execution = self.begin(number, agent, job, call_id)
        self.calls.append((job, role, agent, execution.model_settings))
        if getattr(self, 'fail_before_adapter', False):
            with self.assertRaises(ControlledPreflightFailure):
                execution.before_adapter(self.control)
            execution.finish('failed')
            with self.service.store.transaction() as db:
                db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (number,))
            return InvocationResult('failed', 'Controlled failure', True, number)
        execution.before_adapter()
        reply = payload()
        reply.pop('plan')
        review = role == 'owner' and sum(j == job and r == role for j, r, _, _ in self.calls) == 1
        if review:
            reply['status'] = 'request_collaboration'
        text = wire(reply) + ('\n@Grok' if review else '')
        snapshot = self.finish(execution, reply=(number, job, call_id, text))
        self.assertEqual(snapshot['model_requested'], execution.model_settings['agents'][agent]['model'])
        return InvocationResult('completed', text, True, number)

    def test_resume_after_restart_and_reverse_order_answers_in_one_conversation(self):
        old = deepcopy(self.settings)
        first = self.entry(self.settings)
        self.settings['revision'] += 1
        self.settings['agents']['codex'].update(model='gpt-6.1-sol', effort='medium')
        self.settings['agents']['grok']['model'] = 'grok-4.6'
        self.settings['agents']['deepseek-harness']['model'] = 'deepseek-v4-pro'
        second = self.entry(self.settings)
        self.restart('second')
        with patch('workbench.agents.model_settings.load', side_effect=AssertionError('No global fallback')):
            for job, settings in ((second, self.settings), (first, old)):
                self.service.store.operate(job, 'room', job + '-answer', 'answer', 'Proceed')
                self.service.drive(job)
                life = self.service.store.snapshot(job)
                self.assertEqual(life['phase'], 'completed', life['reason'])
                self.assertEqual([row for row in self.calls if row[0] == job], [
                    (job, 'owner', 'codex', settings), (job, 'collaborator', 'grok', settings),
                    (job, 'owner', 'codex', settings), (job, 'final', 'deepseek-harness', settings)])

    def test_only_authorized_retry_inherits_original_selection(self):
        job = self.entry(self.settings, waiting=False)
        self.fail_before_adapter = True
        self.service.call(job, 'grok', 'collaborator', 'Read', task_id='task')
        with self.service.store.transaction() as db:
            original = db.execute("SELECT call_id FROM collab_attempts WHERE role='collaborator'").fetchone()[0]
        clock = 10000
        retry = ControlledRetryCoordinator(self.service.store, clock_ms=lambda: clock)
        clock = retry.schedule(job, original)['due_ms']
        claim = retry.claim(job, 'task')
        self.assertEqual(claim['target_attempt'], 2)
        call = claim['call_id']
        with self.assertRaises(ValueError):
            self.bind(job, call, 'grok', 'collaborator')
        permit = retry.authorize_dispatch_start(job, call)
        self.fail_before_adapter = False
        self.invoke(job, 'grok', 'collaborator', 'Read', call_id=call, retry_permit=permit)
        self.assertEqual(self.calls, [(job, 'collaborator', 'grok', self.settings)] * 2)

    def test_missing_or_damaged_entry_cannot_fall_back_to_current_settings(self):
        job = self.entry(self.settings, waiting=False)
        self.service.store.reserve_attempt(job, 'route', 'grok', 'collaborator', 'Read', task_id='task')
        number = self.bind(job, 'route', 'grok', 'collaborator')
        with self.service.store.transaction() as db:
            original = db.execute('SELECT config_snapshot FROM execution_runs').fetchone()[0]
        for tamper in (lambda s: s.pop('model_settings'), lambda s: s.pop('model_settings_digest'),
                       lambda s: s['model_settings'].update(version=99),
                       lambda s: s['model_settings']['agents'].pop('deepseek-harness'),
                       lambda s: s['model_settings'].update(revision=8),
                       lambda s: s.update(job_id='wrong-job')):
            snapshot = json.loads(original)
            tamper(snapshot['collaboration_startup'])
            with self.service.store.transaction() as db:
                db.execute('UPDATE execution_runs SET config_snapshot=?', (json.dumps(snapshot),))
            with self.assertRaisesRegex(ExecutionAdmissionError, '模型设置'):
                self.begin(number, 'grok', job, 'route', model_settings=defaults())
        with self.service.store.transaction() as db:
            db.execute('UPDATE execution_runs SET config_snapshot=?', (original,))
            db.execute("UPDATE workbench_messages SET sender_id='grok' WHERE sender_id='codex'")
        with self.assertRaisesRegex(ExecutionAdmissionError, '模型设置'):
            self.begin(number, 'grok', job, 'route')
        with self.service.store.transaction() as db:
            db.execute("DELETE FROM collab_attempts WHERE role='entry'")
        with self.assertRaisesRegex(ExecutionAdmissionError, '模型设置'):
            self.begin(number, 'grok', job, 'route')
        with self.service.store.transaction() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM execution_runs').fetchone()[0], 1)
            self.assertFalse(db.execute("SELECT 1 FROM execution_domains WHERE state!='idle'").fetchone())

    def test_required_settings_cannot_be_lost_or_overwritten_on_launch(self):
        with self.service.store.transaction() as db:
            number = self.message(db, 'codex')
        for value in (None, {}, dict(self.settings, version=2)):
            with self.assertRaisesRegex(ExecutionAdmissionError, '模型设置'):
                self.begin(number, 'codex', model_settings_required=True, model_settings=value)
        execution = self.begin(number, 'codex', model_settings_required=True, model_settings=self.settings)
        self.settings['agents'].clear()
        for key in ('model_requested', 'effort_requested', 'model_observed'):
            with self.assertRaises(ValueError):
                execution.tracker.set_launch_snapshot(execution.token, {key: 'injected'})
        snapshot = self.finish(execution)
        self.assertEqual((snapshot['model_requested'], snapshot['effort_requested']), ('gpt-6-sol', 'high'))
        self.assertNotIn('model_observed', snapshot)

    def test_only_unambiguous_successful_grok_end_can_identify_the_effective_model(self):
        for usage, sid, outcome, expected in (
                ({'grok-4.6-build': {}}, 'same', 'completed', 'grok-4.6-build'),
                ({'grok-4.7': {}}, 'same', 'completed', 'grok-4.7'),
                ({'grok-4.7': {}, 'grok-4.6': {}}, 'same', 'completed', None),
                ({'invalid id': {}}, 'same', 'completed', None),
                ({'grok-4.7': {}}, 'changed', 'completed', None),
                ({'grok-4.7': {}}, 'same', 'cancelled', None),
                (None, 'same', 'completed', None)):
            with self.subTest(usage=usage, sid=sid, outcome=outcome):
                with self.service.store.transaction() as db:
                    number = self.message(db, 'grok')
                execution = self.begin(number, 'grok', model_settings=self.settings)
                execution.select_legacy_session('grok')
                output = json.dumps(dict(type='end', sessionId=sid, stopReason='end_turn', modelUsage=usage))
                execution.observe_session('grok', output, normal_completion=True)
                snapshot = self.finish(execution, outcome)
                self.assertEqual(snapshot.get('model_observed'), expected)
