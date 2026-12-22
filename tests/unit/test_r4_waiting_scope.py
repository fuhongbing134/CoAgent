"""R4 limited waiting-work tests: SQLite + real service gates, no external CLI."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from workbench.collaboration.collaboration_protocol import validate_payload
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED, decode_questions, permitted
from workbench.execution.stop_start_arbitration import validate_call
from tests.unit.test_collaboration_foundation import payload


class WaitingScopeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / 'scope.db'
        self.invocations = []
        self.replies = []
        self.service = CollaborationService(self.path, self.invoke, lambda job: True)

    def invoke(self, job, agent, role, prompt, **kwargs):
        self.invocations.append((role, agent, kwargs.get('call_id'), prompt))
        item = self.replies.pop(0) if self.replies else self.reply('completed')
        return 'completed', 'Controlled fixture\n```agent-collaboration\n' + json.dumps(item, ensure_ascii=False) + '\n```'

    @staticmethod
    def reply(status, **fields):
        item = payload()
        item.pop('plan')
        item['status'] = status
        item['questions'] = ['Which reviewer?'] if status == 'waiting_user' else []
        item.update(fields)
        return item

    @staticmethod
    def entry(*, independent=None, task_agent='codex'):
        item = WaitingScopeTests.reply('waiting_user')
        item['plan'] = dict(owner_id='codex', final_responder_id='codex', tasks=[
            dict(task_id='independent', agent_id=task_agent, instruction='Read known material', depends_on=[]),
            dict(task_id='affected', agent_id='codex', instruction='Wait for reviewer decision', depends_on=[]),
        ])
        if independent is not None:
            item['independent_task_ids'] = independent
        return item

    def register(self, item=None, job='job'):
        item = self.entry() if item is None else item
        self.service.register_entry(job, 'conversation', 'codex', 'Original', item, 'Controlled entry')
        return item

    def tasks(self):
        view, tasks, calls = self.service.material('job')
        return view, {t['task_id']: t['state'] for t in tasks}, calls

    def test_legacy_question_list_stays_global_wait(self):
        self.register()
        self.service.drive('job')
        view, tasks, calls = self.tasks()
        self.assertEqual(view['state']['questions'], '["Which reviewer?"]')
        self.assertEqual((view['state']['phase'], tasks['independent'], len(self.invocations)),
                         ('waiting_user', 'pending', 0))
        with self.service.store.transaction() as db:
            self.assertFalse(permitted(db, 'job', 'independent'))

    def test_scoped_owner_task_executes_only_once_with_original_attempt(self):
        self.register(self.entry(independent=['independent']))
        self.service.drive('job')
        self.service.drive('job')
        view, tasks, calls = self.tasks()
        self.assertEqual([x[0] for x in self.invocations], ['collaborator'])
        self.assertEqual((view['state']['phase'], view['state']['used']), ('waiting_user', 2))
        self.assertEqual(tasks, {'independent': 'completed', 'affected': 'pending'})
        self.assertEqual(len([c for c in calls if c['role'] == 'collaborator']), 1)
        shown, scope = decode_questions(view['state']['questions'])
        self.assertEqual(shown, ['Which reviewer?'])
        self.assertEqual((scope['source_call_id'], scope['independent_task_ids']), ('entry', ['independent']))

    def test_unlisted_task_cannot_reserve_or_start(self):
        self.register(self.entry(independent=['independent']))
        used = self.service.store.snapshot('job')['used']
        with self.assertRaisesRegex(ValueError, 'Waiting question'):
            self.service.store.reserve_attempt('job', 'illegal', 'codex', 'collaborator',
                                               'Wait for reviewer decision', task_id='affected')
        with self.assertRaisesRegex(ValueError, 'invalid phase'):
            self.service.store.reserve('job', [('direct', 'codex', 'collaborator')])
        self.assertEqual(self.service.store.snapshot('job')['used'], used)

    def test_real_protected_launch_gate_allows_only_original_scoped_attempt(self):
        self.register(self.entry(independent=['independent']))
        attempt = self.service.store.reserve_attempt('job', 'safe', 'codex', 'collaborator',
                                                    'Read known material', task_id='independent')
        self.assertTrue(attempt['created'])
        with self.service.store.job_transaction('job') as db:
            validate_call(db, 'job', 'safe', 'codex', 'conversation', role='collaborator')
            self.assertFalse(permitted(db, 'job', 'affected'))
        with self.service.store.transaction() as db:
            db.execute('UPDATE collab_lifecycle SET questions=? WHERE job_id=?',
                       ('["Which reviewer?"]', 'job'))
        with self.service.store.job_transaction('job') as db, self.assertRaisesRegex(ValueError, 'cannot start'):
            validate_call(db, 'job', 'safe', 'codex', 'conversation', role='collaborator')

    def test_scope_requires_exact_existing_names(self):
        for ids in (['missing'], ['__clarify_entry__']):
            with self.subTest(ids=ids):
                with self.assertRaises(ValueError):
                    self.register(self.entry(independent=ids))
                with self.service.store.transaction() as db:
                    self.assertIsNone(db.execute('SELECT 1 FROM collab_jobs WHERE job_id=?', ('job',)).fetchone())

    def test_invalid_scope_types_duplicates_and_role_are_protocol_errors(self):
        for ids in ('independent', ['independent', 'independent'], [''], [3], None):
            item = self.entry(independent=ids)
            if ids is None:
                item['independent_task_ids'] = None
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                validate_payload(item, role='entry')
        item = self.reply('completed', independent_task_ids=['independent'])
        with self.assertRaisesRegex(ValueError, 'only allowed'):
            validate_payload(item, role='owner')
        with self.assertRaisesRegex(ValueError, 'only allowed'):
            validate_payload(self.reply('waiting_user', independent_task_ids=['independent']), role='collaborator')

    def test_real_web_dispatch_finishes_scoped_work_without_fake_cli(self):
        import web_chat as web
        from workbench.execution.managed_process import ProcessResult
        service = CollaborationService(self.path, web.invoke_collaboration, lambda job: True,
                                       finalize_message=web.finalize_message)
        observed = []

        def worker(conversation, prompt, message_id, _user_message_id):
            current = web.active_run(message_id)['execution']
            current.result = ProcessResult('completed', 0, b'', b'', 'confirmed')
            observed.append((conversation, current.token.run_id))
            answer = self.reply('completed')
            text = 'Fixture result\n```agent-collaboration\n' + json.dumps(answer) + '\n```'
            return web.worker_reply(message_id, text, 'completed')

        with patch.object(web, 'DB_PATH', self.path), \
             patch.object(web, 'SERVICE_INSTANCE_ID', 'r4-controlled-instance'), \
             patch.object(web, 'collaboration_service', return_value=service), \
             patch.object(web, 'run_codex', worker):
            web.initialize_workbench_tables()
            service.register_entry('job', 'conversation', 'codex', 'Original',
                                   self.entry(independent=['independent']), 'Controlled entry')
            service.drive('job')
            self.assertEqual(len(observed), 1)
            self.assertEqual(service.store.snapshot('job')['phase'], 'waiting_user')
            with service.store.transaction() as db:
                self.assertEqual(db.execute("SELECT state FROM collab_tasks WHERE job_id=? AND task_id=?",
                                            ('job', 'independent')).fetchone()[0], 'completed')
                self.assertEqual(db.execute("SELECT state FROM collab_tasks WHERE job_id=? AND task_id=?",
                                            ('job', 'affected')).fetchone()[0], 'pending')
                runs = list(db.execute("SELECT run_id,source_call_id,state,exit_confirmed "
                                       "FROM execution_runs WHERE source_job_id=?", ('job',)))
                self.assertEqual(len(runs), 1)
                self.assertEqual((runs[0]['run_id'], runs[0]['state'], runs[0]['exit_confirmed']),
                                 (observed[0][1], 'completed', 1))
        with web.ACTIVE_RUNS_LOCK:
            web.ACTIVE_RUNS.clear()
            web.COLLAB_MESSAGES.clear()

    def test_user_update_during_reserved_scoped_call_is_refused_without_partial_write(self):
        self.register(self.entry(independent=['independent']))
        self.service.store.reserve_attempt('job', 'inflight', 'codex', 'collaborator',
                                           'Read known material', task_id='independent')
        for action in ('answer', 'append'):
            with self.subTest(action=action), self.assertRaisesRegex(ValueError, 'still active'):
                self.service.store.operate('job', 'conversation', action, action, 'New input')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')
        with self.service.store.transaction() as db:
            self.assertTrue(permitted(db, 'job', 'independent'))
            self.assertEqual(db.execute('SELECT count(*) FROM collab_user_updates WHERE job_id=?',
                                        ('job',)).fetchone()[0], 0)
            self.assertEqual(db.execute('SELECT state FROM collab_calls WHERE job_id=? AND call_id=?',
                                        ('job', 'inflight')).fetchone()[0], 'reserved')

    def test_owner_waiting_scope_is_bound_to_accepted_owner_result(self):
        item = self.entry(independent=['independent'])
        item['status'] = 'continue_work'
        item['questions'] = []
        item.pop('independent_task_ids')
        self.register(item)
        owner = self.service.store.reserve_attempt('job', 'owner-one', 'codex', 'owner',
                          'Confirm which tasks are independent')
        self.assertTrue(owner['created'])
        accepted = self.service.store.accept_result('job', 'owner-one', 'Owner reply',
                            self.reply('waiting_user', independent_task_ids=['independent']))
        self.assertTrue(accepted)
        with self.service.store.transaction() as db:
            self.assertTrue(permitted(db, 'job', 'independent'))
            self.assertFalse(permitted(db, 'job', 'affected'))
        self.service.drive('job')
        self.assertEqual([x[0] for x in self.invocations], ['collaborator'])

    def test_owner_waiting_new_task_cannot_self_authorize_in_same_reply(self):
        # RED regression for the reviewed scope defect: owner is allowed to add
        # work, but cannot grant that work a waiting-period execution permit.
        item = self.entry()
        item['status'] = 'continue_work'
        item['questions'] = []
        self.register(item)
        owner = self.service.store.reserve_attempt('job', 'owner-new', 'codex', 'owner',
                                                   'Plan more work')
        self.assertTrue(owner['created'])
        new_task = dict(task_id='new-while-question', agent_id='codex',
                        instruction='Do new work', depends_on=[])
        reply = self.reply('waiting_user', independent_task_ids=['new-while-question'],
                           plan=dict(owner_id='codex', final_responder_id='codex',
                                     tasks=[new_task]))
        used_before = self.service.store.snapshot('job')['used']
        receipt = self.service.store.accept_result('job', 'owner-new', 'Reply with new scope', reply)
        self.assertEqual(receipt.disposition, 'rejected')
        self.assertIn('independent', receipt.reason)
        with self.service.store.transaction() as db:
            self.assertIsNone(db.execute('SELECT 1 FROM collab_tasks WHERE job_id=? AND task_id=?',
                                         ('job', 'new-while-question')).fetchone())
            self.assertFalse(permitted(db, 'job', 'new-while-question'))
            self.assertEqual(db.execute('SELECT state FROM collab_calls WHERE job_id=? AND call_id=?',
                                        ('job', 'owner-new')).fetchone()[0], 'failed')
        self.service.drive('job')
        self.assertFalse(self.invocations)
        self.assertEqual(self.service.store.snapshot('job')['used'], used_before)

    def test_owner_can_append_new_task_but_scope_only_prior_persisted_task(self):
        # Positive companion: no loss of legitimate incremental planning.
        item = self.entry()
        item['status'] = 'continue_work'
        item['questions'] = []
        self.register(item)
        owner = self.service.store.reserve_attempt('job', 'owner-append', 'codex', 'owner',
                                                   'Append and clarify')
        self.assertTrue(owner['created'])
        new_task = dict(task_id='new-while-question', agent_id='codex',
                        instruction='Do newly appended work', depends_on=[])
        reply = self.reply('waiting_user', independent_task_ids=['independent'],
                           plan=dict(owner_id='codex', final_responder_id='codex',
                                     tasks=[new_task]))
        receipt = self.service.store.accept_result('job', 'owner-append', 'Valid mixed reply', reply)
        self.assertEqual(receipt.disposition, 'accepted')
        with self.service.store.transaction() as db:
            self.assertTrue(permitted(db, 'job', 'independent'))
            self.assertFalse(permitted(db, 'job', 'new-while-question'))
            self.assertEqual(db.execute('SELECT state FROM collab_tasks WHERE job_id=? AND task_id=?',
                                        ('job', 'new-while-question')).fetchone()[0], 'pending')
        self.service.drive('job')
        self.assertEqual(self.tasks()[1]['independent'], 'completed')
        self.assertEqual(self.tasks()[1]['new-while-question'], 'pending')
        self.assertEqual([x[0] for x in self.invocations], ['collaborator'])

    def test_owner_unlisted_new_task_can_be_added_without_scoped_permission(self):
        item = self.entry()
        item['status'] = 'continue_work'
        item['questions'] = []
        self.register(item)
        self.service.store.reserve_attempt('job', 'owner-no-scope', 'codex', 'owner',
                                           'Append while waiting')
        new_task = dict(task_id='new-while-question', agent_id='codex',
                        instruction='Needs later review', depends_on=[])
        reply = self.reply('waiting_user', plan=dict(owner_id='codex', final_responder_id='codex',
                                                    tasks=[new_task]))
        receipt = self.service.store.accept_result('job', 'owner-no-scope', 'Waiting reply', reply)
        self.assertEqual(receipt.disposition, 'accepted')
        with self.service.store.transaction() as db:
            self.assertFalse(permitted(db, 'job', 'new-while-question'))
        self.service.drive('job')
        self.assertEqual(self.tasks()[1]['new-while-question'], 'pending')
        self.assertEqual(self.invocations, [])

    def test_legacy_question_answer_requires_owner_before_affected_tasks(self):
        # A pre-scope question must not immediately release its saved tasks on answer.
        self.register(self.entry())
        self.service.store.operate('job', 'conversation', 'legacy-answer', 'answer',
                                   'Reviewer choice received')
        self.assertEqual(self.service.store.snapshot('job')['reason'], ANSWER_REVIEW_REQUIRED)
        self.replies = [self.reply('continue_work'), self.reply('completed'),
                        self.reply('completed'), self.reply('completed')]
        self.service.drive('job')
        self.assertEqual([c[0] for c in self.invocations],
                         ['owner', 'collaborator', 'collaborator', 'owner'])
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'completed')

    def blocked_entry(self):
        item = self.entry()
        item.update(status='blocked', questions=[], blocked_reason='Awaiting a decision')
        item['plan']['tasks'] = [item['plan']['tasks'][1]]
        return item

    def test_failed_wakeup_cannot_replace_block_reason_or_skip_review(self):
        def fail_drive(target):
            if target.__name__ == 'drive':
                raise RuntimeError('cannot start drive')
            target()

        item = self.blocked_entry()
        self.register(item)
        store = self.service.store
        with patch.object(self.service, '_start_background', side_effect=fail_drive):
            store.operate('job', 'conversation', 'raise', 'set_limit', round_limit=24)
            self.service.action_changed('job')
            self.assertEqual(store.snapshot('job')['reason'], item['blocked_reason'])
            store.operate('job', 'conversation', 'answer', 'answer', 'Cancel old work')
            self.service.action_changed('job')
            view, tasks, _ = self.tasks()
            self.assertEqual(view['events'][-1]['state'], 'pending')
            self.assertEqual(view['state']['reason'], ANSWER_REVIEW_REQUIRED)
            # A different drive may acknowledge the event before this notice fails.
            self.service.events('job')
            self.service.action_changed('job')
            self.assertEqual(self.tasks()[0]['events'][-1]['state'], 'done')
            self.assertEqual(store.snapshot('job')['reason'], ANSWER_REVIEW_REQUIRED)
            self.assertEqual((tasks, self.invocations), ({'affected': 'pending'}, []))
        self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Declined'))]
        store.operate('job', 'conversation', 'retry', 'set_limit', round_limit=25)
        with patch.object(self.service, '_start_background', side_effect=lambda target: target()):
            self.service.action_changed('job')
        self.assertEqual([c[0] for c in self.invocations], ['owner', 'final'])
        self.assertEqual(self.tasks()[1], {'affected': 'cancelled'})

    def test_answer_between_waiting_selection_and_reservation_restarts_review(self):
        for deadline in (False, True):
            with self.subTest(deadline=deadline):
                self.invocations.clear()
                self.service = CollaborationService(self.path, self.invoke, lambda job: True,
                    deadline_enabled=deadline, deadline_clock=lambda: 1000)
                job = 'race-' + str(deadline)
                self.register(self.entry(independent=['independent']), job=job)
                store = self.service.store
                reserve = store.reserve_attempt
                pending_answer = [True]

                def interleave(job_id, call_id, agent_id, role, *args, **kwargs):
                    if role == 'collaborator' and pending_answer:
                        pending_answer.pop()
                        store.operate(job_id, 'conversation', 'answer', 'answer', 'Proceed',
                                      question_generation='entry' if deadline else None)
                        self.service.action_changed(job_id)
                    return reserve(job_id, call_id, agent_id, role, *args, **kwargs)

                self.replies = [self.reply('continue_work')]
                with patch.object(store, 'reserve_attempt', side_effect=interleave), \
                        patch.object(self.service, '_start_background', side_effect=lambda target: target()):
                    self.service.kick(job)
                view, tasks, _ = self.service.material(job)
                self.assertEqual([c[0] for c in self.invocations],
                                 ['owner', 'collaborator', 'collaborator', 'owner'])
                self.assertEqual((view['state']['phase'], view['state']['used']), ('completed', 5))
                self.assertEqual([t['state'] for t in tasks], ['completed', 'completed'])

    def test_broken_answer_or_entry_roles_cannot_close_pending_work(self):
        for fault in ('changed-final', 'missing-answer', 'changed-content', 'wrong-kind'):
            with self.subTest(fault=fault):
                item = self.blocked_entry()
                self.register(item, job=fault)
                store = self.service.store
                store.operate(fault, 'conversation', 'decision', 'answer', 'Cancel')
                with store.transaction() as db:
                    if fault == 'changed-final':
                        item['plan']['final_responder_id'] = 'grok'
                        db.execute("UPDATE collab_calls SET payload=? WHERE job_id=? AND role='entry'",
                                   (json.dumps(item), fault))
                    elif fault == 'missing-answer':
                        db.execute("DELETE FROM collab_operations WHERE job_id=? AND operation_id='decision'", (fault,))
                    elif fault == 'changed-content':
                        db.execute("UPDATE collab_user_updates SET content='Proceed' WHERE job_id=?", (fault,))
                    else:
                        db.execute("""UPDATE collab_operations SET body=json_set(body,'$.kind','other')
                                      WHERE job_id=? AND operation_id='__r5_answer__:decision'""", (fault,))
                self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Declined'))]
                self.service.drive(fault)
                view, tasks, _ = self.service.material(fault)
                self.assertIn('R5 targets', view['state']['reason'])
                self.assertEqual(tasks[0]['state'], 'pending')

    def test_blocked_answer_review_precedes_single_dispatch_after_continue(self):
        self.register(self.blocked_entry())
        store = self.service.store
        self.assertTrue(store.operate('job', 'conversation', 'decision', 'answer', 'Continue old work'))
        self.assertFalse(store.operate('job', 'conversation', 'decision', 'answer', 'Continue old work'))
        with self.assertRaisesRegex(ValueError, 'owner answer review'):
            store.operate('job', 'conversation', 'lower', 'set_limit', round_limit=2)
        with self.assertRaisesRegex(ValueError, 'owner answer review'):
            store.reserve_attempt('job', 'premature', 'codex', 'collaborator',
                                  'Wait for reviewer decision', task_id='affected')
        self.assertEqual(store.snapshot('job')['used'], 1)
        self.replies = [self.reply('continue_work'), self.reply('completed'), self.reply('completed')]
        self.service.drive('job')
        self.service.drive('job')
        view, tasks, _ = self.tasks()
        self.assertEqual([c[0] for c in self.invocations], ['owner', 'collaborator', 'owner'])
        self.assertIn('Continue old work', self.invocations[0][3])
        self.assertEqual(tasks, {'affected': 'completed'})
        self.assertEqual((view['state']['phase'], view['state']['used']), ('completed', 4))

    def test_blocked_answer_budget_and_original_owner_close_after_reopen(self):
        item = self.blocked_entry()
        item['plan'].update(owner_id='grok', final_responder_id='grok')
        item['plan']['tasks'][0]['agent_id'] = 'grok'
        self.register(item)
        store = self.service.store
        store.operate('job', 'conversation', 'lower', 'set_limit', round_limit=2)
        with self.assertRaisesRegex(ValueError, 'insufficient continuation budget'):
            store.operate('job', 'conversation', 'decision', 'answer', 'Decline old work')
        view, tasks, _ = self.tasks()
        self.assertEqual((view['updates'], view['events'], view['state']['phase']), ([], [], 'blocked'))
        self.assertEqual(tasks, {'affected': 'pending'})
        store.operate('job', 'conversation', 'raise', 'set_limit', round_limit=3)
        store.operate('job', 'conversation', 'decision', 'answer', 'Decline old work')
        self.service = CollaborationService(self.path, self.invoke, lambda job: True)
        self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Declined'))]
        with patch.object(self.service, 'retry') as retry:
            self.service.drive('job')
            retry.advance.assert_not_called()
        view, tasks, _ = self.tasks()
        self.assertEqual([c[:2] for c in self.invocations], [('owner', 'grok'), ('final', 'grok')])
        self.assertIn('Decline old work', self.invocations[0][3])
        self.assertEqual(tasks, {'affected': 'cancelled'})
        self.assertEqual((view['state']['phase'], view['state']['used']), ('completed', 3))

    def test_blocked_after_deadline_question_uses_new_answer_and_owner_source(self):
        self.service = CollaborationService(self.path, self.invoke, lambda job: True,
                                            deadline_enabled=True, deadline_clock=lambda: 1000)
        item = self.entry(independent=['affected'])
        item['plan']['tasks'] = [item['plan']['tasks'][1]]
        self.register(item)
        store = self.service.store
        store.operate('job', 'conversation', 'first', 'answer', 'Review', question_generation='entry')
        self.replies = [self.reply('blocked', blocked_reason='New issue')]
        self.service.drive('job')
        store.operate('job', 'conversation', 'old', 'answer', 'Stale', question_generation='entry')
        self.service.drive('job')
        self.assertEqual(store.snapshot('job')['phase'], 'blocked')
        self.assertEqual(len(self.invocations), 1)
        store.operate('job', 'conversation', 'new', 'answer', 'Decline new issue')
        store.operate('job', 'conversation', 'older', 'answer', 'Proceed as before', question_generation='entry')
        store.operate('job', 'conversation', 'note', 'append', 'Keep the new decision')
        self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Declined'))]
        self.service.drive('job')
        view, tasks, _ = self.tasks()
        self.assertEqual([c[0] for c in self.invocations], ['owner', 'owner', 'final'])
        self.assertIn('Decline new issue', self.invocations[1][3])
        self.assertEqual(tasks, {'affected': 'cancelled'})
        frozen = json.loads(self.invocations[1][3].split('完整材料：', 1)[1])['view']
        self.assertEqual(frozen['unapplied_answer_ids'], ['old', 'older'])
        self.assertEqual(frozen['updates'], view['updates'])
        self.assertEqual([r['operation_id'] for r in view['deadline']['receipts']], ['first', 'old', 'older'])
        self.assertEqual([e['operation_id'] for e in view['events'] if e['kind'] == 'resume_owner'],
                         ['first', 'new'])

    def test_synthetic_block_cannot_reuse_previous_question_for_closure(self):
        self.register()
        store = self.service.store
        store.operate('job', 'conversation', 'first', 'answer', 'Review')
        self.service.drive('job')  # completed, but original tasks remain pending
        self.assertEqual(store.snapshot('job')['phase'], 'blocked')
        store.operate('job', 'conversation', 'second', 'answer', 'Review again')
        self.replies = [self.reply('completed', close_tasks=dict(
            task_ids=['independent', 'affected'], reason='Old question'))]
        self.service.drive('job')
        view, tasks, _ = self.tasks()
        self.assertEqual([c[0] for c in self.invocations], ['owner', 'owner'])
        self.assertEqual(view['state']['phase'], 'failed')
        self.assertIn('R5 targets', view['state']['reason'])
        self.assertEqual(tasks, {'independent': 'pending', 'affected': 'pending'})

    def test_blocked_superseded_owner_cannot_dispatch_but_updated_owner_can_close(self):
        self.register(self.blocked_entry())
        store = self.service.store
        store.operate('job', 'conversation', 'decision', 'answer', 'Proceed')
        store.reserve_attempt('job', 'stale', 'codex', 'owner', 'Review')
        store.operate('job', 'conversation', 'append', 'append', 'Cancel that work')
        result = store.accept_result('job', 'stale', 'Continue', self.reply('continue_work'), expected_updates=1)
        self.assertEqual(result.disposition, 'superseded')
        self.assertEqual(store.snapshot('job')['reason'], ANSWER_REVIEW_REQUIRED)
        self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Cancelled'))]
        self.service.drive('job')
        self.assertEqual([c[0] for c in self.invocations], ['owner', 'final'])
        self.assertIn('Cancel that work', self.invocations[0][3])
        self.assertEqual(self.tasks()[1], {'affected': 'cancelled'})

    def test_repeated_block_cannot_borrow_missing_or_conflicting_source(self):
        for fault in ('missing', 'missing-after-owner', 'conflict', 'missing-link'):
            with self.subTest(fault=fault):
                self.register(self.blocked_entry(), job=fault)
                store = self.service.store
                store.operate(fault, 'conversation', 'first', 'answer', 'Review')
                self.replies = [self.reply('blocked', blocked_reason='Awaiting a decision')]
                self.service.drive(fault)
                if fault == 'missing-after-owner':
                    store.operate(fault, 'conversation', 'intermediate', 'answer', 'Review again')
                    self.replies = [self.reply('blocked', blocked_reason='Awaiting a decision')]
                    self.service.drive(fault)
                if fault in ('missing', 'missing-after-owner'):
                    with store.transaction() as db:
                        db.execute("DELETE FROM collab_calls WHERE job_id=? AND call_id=?",
                                   (fault, self.invocations[-1][2]))
                store.operate(fault, 'conversation', 'second', 'answer', 'Review again')
                with store.transaction() as db:
                    if fault == 'missing-link':
                        db.execute("DELETE FROM collab_operations WHERE job_id=? AND operation_id=?",
                                   (fault, '__r5_answer__:second'))
                    if fault == 'conflict':
                        changed = self.reply('blocked', blocked_reason='Different decision')
                        db.execute("UPDATE collab_calls SET payload=? WHERE job_id=? AND role='owner'",
                                   (json.dumps(changed), fault))
                self.replies = [self.reply('completed', close_tasks=dict(task_ids=['affected'], reason='Declined'))]
                self.service.drive(fault)
                view, tasks, _ = self.service.material(fault)
                self.assertIn('R5 targets', view['state']['reason'])
                self.assertEqual(tasks[0]['state'], 'pending')

    def test_blocked_no_plan_still_replans_and_stops_before_any_work(self):
        entry = self.reply('blocked', blocked_reason='Need owner')
        raw = 'Question\n```agent-collaboration\n' + json.dumps(entry) + '\n```'
        self.service.register_entry('job', 'conversation', 'codex', 'Original', entry, raw)
        self.service.store.operate('job', 'conversation', 'decision', 'answer', 'Choose Codex')
        self.assertEqual(self.service.store.snapshot('job')['reason'], '')
        self.replies = [self.blocked_entry()]
        self.service.drive('job')
        self.assertEqual(self.tasks()[1], {'affected': 'pending'})
        self.service.store.operate('job', 'conversation', 'answer', 'answer', 'Review')
        self.service.store.operate('job', 'conversation', 'stop', 'stop')
        self.service.drive('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'stopped')
        self.assertEqual([c[0] for c in self.invocations], ['owner'])

    def test_legacy_empty_plan_answer_keeps_clarify_placeholder_path(self):
        # No original ordinary task exists; this path uses __clarify_entry__.
        self.register(self.reply('waiting_user'))
        self.service.store.operate('job', 'conversation', 'placeholder-answer', 'answer',
                                   'Owner chosen')
        view, tasks, _ = self.service.material('job')
        self.assertEqual(view['state']['reason'], '')
        self.assertEqual([t['task_id'] for t in tasks], ['__clarify_entry__'])
        self.assertEqual(tasks[0]['state'], 'pending')

    def test_answered_owner_completed_can_reach_terminal_state(self):
        item = self.entry(independent=['independent'])
        item['plan']['tasks'] = [item['plan']['tasks'][0]]
        self.register(item)
        self.service.drive('job')
        self.service.store.operate('job', 'conversation', 'answer-1', 'answer', 'Confirmed')
        self.replies = [self.reply('completed')]
        self.service.drive('job')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'completed')
        self.assertEqual([r[0] for r in self.invocations], ['collaborator', 'owner'])

    def test_previously_invited_other_agent_can_do_scoped_work(self):
        item = self.entry(task_agent='grok')
        item['status'] = 'request_collaboration'
        item['questions'] = []
        self.service.register_entry('job', 'conversation', 'codex', 'Original',
                                    item, 'Controlled invite\n@Grok')
        owner = self.service.store.reserve_attempt('job', 'decision', 'codex', 'owner', 'Decide waiting scope')
        self.assertTrue(owner['created'])
        accepted = self.service.store.accept_result('job', 'decision', 'Owner decision',
                           self.reply('waiting_user', independent_task_ids=['independent']))
        self.assertTrue(accepted)
        self.service.drive('job')
        self.assertEqual([(r[0], r[1]) for r in self.invocations], [('collaborator', 'grok')])
        self.assertEqual(self.tasks()[1]['independent'], 'completed')
        self.assertEqual(self.tasks()[1]['affected'], 'pending')

    def test_other_agent_stays_blocked_without_persisted_invitation(self):
        self.register(self.entry(independent=['independent'], task_agent='grok'))
        self.service.drive('job')
        self.assertEqual(self.invocations, [])
        self.assertEqual(self.tasks()[1]['independent'], 'pending')

    def test_user_append_revokes_only_scoped_permission(self):
        self.register(self.entry(independent=['independent']))
        self.service.store.operate('job', 'conversation', 'update', 'append', 'Scope has changed')
        self.service.drive('job')
        self.assertEqual(self.invocations, [])
        with self.service.store.transaction() as db:
            self.assertFalse(permitted(db, 'job', 'independent'))
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'waiting_user')

    def test_answer_requires_owner_review_before_releasing_old_affected_task(self):
        self.register(self.entry(independent=['independent']))
        self.service.drive('job')
        self.service.store.operate('job', 'conversation', 'answer', 'answer', 'Grok')
        self.assertEqual(self.service.store.snapshot('job')['reason'], ANSWER_REVIEW_REQUIRED)
        self.replies = [self.reply('continue_work'), self.reply('completed'), self.reply('completed')]
        self.service.drive('job')
        self.assertEqual([x[0] for x in self.invocations],
                         ['collaborator', 'owner', 'collaborator', 'owner'])
        self.assertEqual(self.tasks()[1]['affected'], 'completed')
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'completed')

    def test_stop_revokes_scope_and_no_new_dispatch(self):
        self.register(self.entry(independent=['independent']))
        self.service.store.operate('job', 'conversation', 'stop', 'stop')
        self.service.events('job')
        self.service.drive('job')
        self.assertEqual(self.invocations, [])
        self.assertEqual(self.service.store.snapshot('job')['phase'], 'stopped')

    def test_persisted_origin_changed_to_invalid_content_revokes_scope(self):
        self.register(self.entry(independent=['independent']))
        with self.service.store.transaction() as db:
            db.execute('UPDATE collab_calls SET payload=? WHERE job_id=? AND call_id=?',
                       ('{}', 'job', 'entry'))
        self.service.drive('job')
        self.assertEqual(self.invocations, [])

    def test_reopening_service_preserves_valid_scoped_waiting_without_guessing(self):
        self.register(self.entry(independent=['independent']))
        recovered = CollaborationService(self.path, self.invoke, lambda job: True)
        recovered.drive('job')
        self.assertEqual([x[0] for x in self.invocations], ['collaborator'])
        self.assertEqual(recovered.store.snapshot('job')['phase'], 'waiting_user')

    def test_uncertain_scope_json_fails_closed(self):
        self.register(self.entry(independent=['independent']))
        with self.service.store.transaction() as db:
            db.execute('UPDATE collab_lifecycle SET questions=? WHERE job_id=?',
                       ('{"version":1,"questions":["Q"],"independent_task_ids":["independent"]}', 'job'))
        self.service.drive('job')
        self.assertEqual(self.invocations, [])


if __name__ == '__main__':
    unittest.main()
