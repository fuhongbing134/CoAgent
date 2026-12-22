"""C02 state-machine tests. Scripted model and launch attestations, real job DB."""
import json
import tempfile
import unittest
from pathlib import Path

from workbench.collaboration import correction as c
from workbench.collaboration.collaboration_protocol import HANDOFF_FIELDS
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult


def task(key, agent, instruction, *deps):
    return dict(task_id=key, agent_id=agent, instruction=instruction, depends_on=list(deps))


def plan(tasks):
    return dict(owner_id=c.OWNER, final_responder_id=c.FINAL, tasks=tasks)


OLD = task('old', c.OWNER, '登记两个数字 4 和 9')
NEXT = task('calc', c.OWNER, '依据登记结果计算两数之和', 'old')
CHECK = task('verify', c.REVIEWER, '独立复核结果', 'calc')
J, CONV = 'demo', 'default'


def answer(status, tasks=None, mark='ok', invitation='@Grok'):
    payload = dict(protocol_version=1, status=status, questions=['相加还是相减？'] if status == 'waiting_user' else [],
                   handoff={k: mark for k in HANDOFF_FIELDS})
    if tasks is not None:
        payload['plan'] = plan(tasks)
    suffix = '\n' + invitation if status == 'request_collaboration' else ''
    return payload, mark + '\n\x60\x60\x60agent-collaboration\n' + json.dumps(payload) + '\n\x60\x60\x60' + suffix


class CorrectionTests(unittest.TestCase):
    timed = False

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / 'temporary.db'
        self.now = 1800000000000
        self.calls, self.grants, self.policy = [], None, 'verified'
        self.tasks = [NEXT, CHECK]
        self.original = answer('request_collaboration', mark='BAD_ORIGINAL')
        self.isolated = True
        self.restart()
        self.s.register_entry(J, CONV, c.OWNER, '先登记，再由你计算，Grok 复核，Codex 汇总。',
                              *answer('continue_work', [OLD]))
        self.s.drive(J)
        self.assertEqual('waiting_user', self.view()['state']['phase'])

    def restart(self, enabled=True):
        self.s = CollaborationService(self.path, self.invoke, lambda job: True,
            correction_guard=(lambda db, job, attempt: self.policy) if enabled else None,
            approved_work=lambda db, job, basis: (None if self.grants is None else
                dict(basis=basis, tasks=self.grants, effects='text_only')),
            deadline_enabled=self.timed, deadline_clock=lambda: self.now)
        self.store = self.s.store

    def view(self):
        return self.store.view(J, CONV)

    def invoke(self, job, agent, role, prompt, **kwargs):
        policy = kwargs.get('execution_policy')
        self.calls.append((agent, role, policy, prompt))
        if policy == c.REPAIR:
            reply = answer('request_collaboration', self.tasks, mark='CANDIDATE_SECRET')
        elif policy == c.PLAN:
            reply = self.original
        elif role == 'owner' and not policy:
            reply = answer('waiting_user')
        else:
            reply = answer('completed')
        return InvocationResult('completed', reply[1], True, isolated=self.isolated and bool(policy))

    def begin(self, limit=20):
        self.store.operate(J, CONV, 'limit', 'set_limit', round_limit=limit)
        gen = self.view().get('deadline', {}).get('generation') if self.timed else None
        self.store.operate(J, CONV, 'answer', 'answer', '相加，按上述要求安排。', question_generation=gen)
        self.s.drive(J)
        self.card = self.view().get('correction', {})

    def choose(self, op='click', action='confirm_correction'):
        return self.store.operate(J, CONV, op, action, question_generation=self.card['generation'],
                                  candidate_version=self.card['candidate_version'])

    def test_only_new_dag_executes_once_and_prompt_is_clean(self):
        self.begin(9)
        self.assertEqual('pending', self.card.get('status'), self.view())
        self.assertEqual([OLD], self.view()['plan']['tasks'])
        self.assertEqual([NEXT, CHECK], self.card['tasks'])
        self.assertNotIn('BAD_ORIGINAL', self.calls[-1][-1])
        self.assertEqual(5, self.view()['state']['used'])
        self.restart()
        self.assertTrue(self.choose())
        self.assertFalse(self.choose())
        with self.assertRaises(ValueError):
            self.choose('other', 'reject_correction')
        self.s.drive(J)
        self.s.drive(J)
        self.assertEqual('completed', self.view()['state']['phase'], self.view())
        self.assertEqual([c.OWNER, c.OWNER, c.OWNER, c.OWNER, c.OWNER, c.REVIEWER, c.OWNER, c.FINAL],
                         [call[0] for call in self.calls])
        for _, _, policy, prompt in self.calls[4:]:
            self.assertEqual(c.EXECUTE, policy)
            self.assertNotIn('BAD_ORIGINAL', prompt)
            self.assertNotIn('CANDIDATE_SECRET', prompt)
        self.assertEqual(['old', 'calc', 'verify'], self.view()['completed_task_ids'])

    def test_trusted_scope_uses_exact_work_only(self):
        self.grants = [NEXT, CHECK]
        self.begin()
        self.assertEqual('approved_auto', self.card['status'])
        self.assertEqual(8, len(self.calls))

    def test_wrong_grant_or_duplicate_work_stops(self):
        self.grants = [dict(NEXT, instruction='其他'), CHECK]
        self.begin()
        self.assertEqual('failed', self.card['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_decline_retains_old(self):
        self.begin()
        self.choose(action='reject_correction')
        self.s.drive(J)
        self.assertEqual('rejected', self.view()['correction']['status'])
        self.assertEqual(['old'], self.view()['completed_task_ids'])
        self.assertEqual(4, len(self.calls))

    def test_new_text_or_stale_version_is_not_consent(self):
        self.begin()
        with self.assertRaises(ValueError):
            self.store.operate(J, CONV, 'yes', 'answer', '好', question_generation=self.card['generation'])
        with self.assertRaises(ValueError):
            self.store.operate(J, CONV, 'stale', 'confirm_correction', question_generation=self.card['generation'],
                               candidate_version='stale')
        self.store.operate(J, CONV, 'change', 'append', '用户改口')
        with self.assertRaises(ValueError):
            self.choose()
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_insufficient_click_never_revives(self):
        self.begin()
        self.store.operate(J, CONV, 'down', 'set_limit', round_limit=6)
        with self.assertRaises(c.BudgetError):
            self.choose()
        self.store.operate(J, CONV, 'up', 'set_limit', round_limit=10)
        self.assertFalse(self.choose())
        self.assertEqual([OLD], self.view()['plan']['tasks'])
        self.assertTrue(self.choose('fresh-click'))

    def test_disable_and_revoke(self):
        self.begin()
        self.restart(False)
        self.assertEqual('frozen', self.view()['correction']['status'])
        with self.assertRaises(ValueError):
            self.choose()
        self.restart()
        self.policy = 'changed'
        with self.assertRaises(ValueError):
            self.choose()

    def test_four_spare_calls_not_enough(self):
        self.begin(8)
        self.assertFalse(self.card)
        self.assertEqual(3, len(self.calls))

    def test_echo_and_second_attempt_are_rejected(self):
        self.tasks = [dict(NEXT, instruction=OLD['instruction']), CHECK]
        self.begin()
        self.restart()
        self.s.drive(J)
        self.assertEqual('failed', self.card['status'])
        self.assertEqual(4, len(self.calls))

    def test_alias_repeat_not_eligible(self):
        self.original = answer('request_collaboration', invitation='@Grok @grok')
        self.begin()
        self.assertFalse(self.card)
        self.assertEqual('failed', self.view()['state']['phase'])

    def test_unverified_original_never_repairs(self):
        self.isolated = False
        self.begin()
        self.assertFalse(self.card)
        self.assertEqual(3, len(self.calls))



    def test_confirmed_unclaimed_steps_resume_without_reasking(self):
        self.begin()
        self.choose()
        self.restart()
        self.store.interrupt_running()
        self.assertEqual((J,), self.store.correction_resume)
        self.s.kick = self.s.drive
        self.s._scan_once()
        self.s._scan_once()
        self.assertEqual('completed', self.view()['state']['phase'])
        self.assertEqual(8, len(self.calls))
        self.assertEqual(1, sum(call[2] == c.REPAIR for call in self.calls))

    def test_uncertain_startup_cannot_retry(self):
        self.begin()
        self.choose()
        self.store.reserve_attempt(J, 'stale', c.OWNER, 'collaborator', NEXT['instruction'], task_id='calc')
        self.restart()
        self.store.interrupt_running()
        self.s.drive(J)
        self.assertEqual('interrupted', self.view()['state']['phase'])
        self.assertFalse(self.store.correction_resume)
        self.assertEqual(4, len(self.calls))

    def test_negative_or_unrequested_invitation_does_not_repair(self):
        view, tasks, _ = self.s.material(J)
        view['state'].update(phase='working', reason=c.ANSWER_REVIEW_REQUIRED)
        view.update(events=[dict(kind='resume_owner', operation_id='a')], request='先登记')
        for text in ['本次不用 Grok', '别邀请 Grok', 'Grok 不得参与', 'Grok must not participate',
                     '由你计算，再由 Grok 复核。这次排除 xAI。',
                     'Grok 仅供举例', '不需要让 Grok 复核', '不要邀请 Grok']:
            view['updates'] = [dict(content=text, operation_id='a')]
            self.assertFalse(c._eligible(view, tasks), text)

    def test_reviewer_error_is_not_a_completed_delivery(self):
        self.begin()
        self.choose()
        invoke = self.s.invoke
        def fail(j, agent, role, prompt, **kw):
            if agent == c.REVIEWER:
                return InvocationResult('failed', 'FAILURE_SECRET', True)
            self.assertNotIn('FAILURE_SECRET', prompt)
            return invoke(j, agent, role, prompt, **kw)
        self.s.invoke = fail
        self.s.drive(J)
        self.assertEqual('failed', self.view()['state']['phase'])
        self.assertEqual(5, len(self.calls))
        self.assertNotIn('FAILURE_SECRET', str(self.view()))

    def test_invalidated_confirmation_does_not_revive(self):
        self.begin()
        self.policy = 'changed'
        with self.assertRaises(ValueError):
            self.choose()
        self.policy = 'verified'
        self.assertFalse(self.choose())
        self.assertEqual('invalidated', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_cancel_before_confirmation_never_grants(self):
        self.begin()
        self.store.operate(J, CONV, 'stop', 'stop')
        self.s.events(J)
        with self.assertRaises(ValueError):
            self.choose()
        self.assertEqual('stopped', self.view()['state']['phase'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_correction_protocol_failure_is_final(self):
        self.tasks = [dict(CHECK, depends_on=['old'])]
        self.begin()
        self.assertEqual('failed', self.view()['state']['phase'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])
        self.assertEqual(4, len(self.calls))

    def test_reordered_duplicate_confirmation_consumed_once(self):
        import concurrent.futures
        self.begin()
        def act(pair):
            try:
                return self.choose(*pair)
            except ValueError:
                return False
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(act, [('yes', 'confirm_correction'), ('no', 'reject_correction')]))
        self.assertEqual(1, sum(results))
        self.assertIn(self.view()['correction']['status'], {'applied', 'rejected'})

    def test_two_receipts_after_original_rejection_cannot_reserve_again(self):
        self.begin()
        with self.store.transaction() as db:
            original = c.read(db, J)['source']
        for _ in range(2):
            result = self.store.accept_result(J, original, self.original[1], self.original[0],
                                               invitation_ids=(c.REVIEWER,), isolated=True)
            self.assertEqual('duplicate', result.disposition)
        self.assertEqual(5, self.view()['state']['used'])
        self.assertEqual(4, len(self.calls))

    def test_new_exclusion_and_private_material_prevent_correction(self):
        view, tasks, _ = self.s.material(J)
        view['state'].update(phase='working', reason=c.ANSWER_REVIEW_REQUIRED)
        view.update(events=[dict(kind='resume_owner', operation_id='a')])
        for content in ('本轮 Grok 无须参与。', 'Cancel the review by Grok', '不邀请 xAI',
                        'token=FAKE', 'refresh_token=FAKE', 'client_secret=FAKE', '/opt/reports/file'):
            view['updates'] = [dict(content=content, operation_id='a')]
            self.assertFalse(c._eligible(view, tasks), content)
        view['updates'] = [dict(content='按原要求计算', operation_id='a')]
        tasks[0]['result'] = json.dumps({'token': 'FAKE'})
        self.assertFalse(c._eligible(view, tasks))

    def test_native_inspection_denial_blocks_the_current_approval(self):
        self.begin()
        self.store.correction_probe = lambda *args: False
        with self.assertRaises(ValueError):
            self.choose()
        self.assertEqual('invalidated', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_control_changed_after_approval_stops_before_launch(self):
        self.begin()
        self.choose()
        self.store.correction_probe = lambda *args: False
        self.s.drive(J)
        self.assertEqual('failed', self.view()['state']['phase'])
        self.assertEqual(4, len(self.calls))
        self.assertFalse(self.view()['cleanup_pending'])

    def test_accepted_owner_handoff_only_reaches_final(self):
        self.begin()
        self.choose()
        invoke = self.s.invoke
        def reviewer(j, agent, role, prompt, **kw):
            if role == 'owner':
                return InvocationResult('completed', answer('completed', mark='REVIEW_OK_UNIQUE')[1],
                                        True, isolated=True)
            if role == 'final':
                self.assertIn('REVIEW_OK_UNIQUE', prompt)
                self.assertNotIn('CANDIDATE_SECRET', prompt)
                self.assertNotIn('BAD_ORIGINAL', prompt)
            return invoke(j, agent, role, prompt, **kw)
        self.s.invoke = reviewer
        self.s.drive(J)
        self.assertEqual('completed', self.view()['state']['phase'])

    def test_sensitive_owner_handoff_is_not_sent_to_final(self):
        self.begin()
        self.choose()
        invoke = self.s.invoke
        def reviewer(j, agent, role, prompt, **kw):
            if role == 'owner':
                return InvocationResult('completed', answer('completed', mark='client_secret=FAKE')[1],
                                        True, isolated=True)
            self.assertNotEqual('final', role)
            return invoke(j, agent, role, prompt, **kw)
        self.s.invoke = reviewer
        self.s.drive(J)
        self.assertEqual('failed', self.view()['state']['phase'])
        self.assertNotIn('client_secret=FAKE', str(self.calls))

    def test_reservation_is_not_an_observed_process(self):
        self.begin()
        self.choose()
        self.store.reserve_attempt(J, 'not-started', c.OWNER, 'collaborator', NEXT['instruction'], task_id='calc')
        self.assertIn('等待启动', self.view()['correction']['message'])

    def test_no_implied_registration_or_missing_calculation(self):
        view = self.view()
        for request in ['负责人计算，Grok复核', '计算完毕后交给Grok复核']:
            view['request'] = request
            with self.assertRaises(ValueError):
                c._verify_tasks(view['plan'], [dict(CHECK, depends_on=['old'])], view)

    def test_no_turns_spent_when_stopped_during_correction(self):
        invoke = self.s.invoke
        def stopped(*args, **kwargs):
            reply = invoke(*args, **kwargs)
            if kwargs.get('execution_policy') == c.REPAIR:
                self.store.operate(J, CONV, 'stop', 'stop')
            return reply
        self.s.invoke = stopped
        self.begin()
        self.assertEqual('stopped', self.view()['state']['phase'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])
        self.assertEqual(4, len(self.calls))

class TimedTests(CorrectionTests):
    timed = True

    def test_exact_boundary_after_commit_is_too_late(self):
        self.begin()
        end = self.view()['deadline']['deadline_ms']
        times = iter([end - 1, end])
        self.store.deadline_clock = lambda: next(times, end)
        self.choose()
        self.assertEqual('expired', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_receipt_for_original_question_is_archived_only(self):
        self.begin()
        first = self.view()['deadline']['receipts'][0]['generation']
        self.store.operate(J, CONV, 'late', 'answer', 'STALE_ONLY', question_generation=first)
        self.assertNotIn('STALE_ONLY', self.view()['correction']['basis'])
        self.assertTrue(self.choose())
        self.s.drive(J)
        self.assertEqual('completed', self.view()['state']['phase'])
        self.assertNotIn('STALE_ONLY', str(self.calls))

    def test_unobserved_choice_deadline_after_restart(self):
        self.begin()
        end = self.view()['deadline']['deadline_ms']
        self.store.process_deadline = lambda job: None
        self.now = end - 1
        self.choose()
        self.assertEqual('received', self.view()['correction']['status'])
        self.restart()
        self.store.interrupt_running()
        self.now = end
        self.assertEqual('expired', self.store.process_deadline(J))
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_clock_regression_cannot_grant_permission(self):
        self.begin()
        self.now -= 10000
        self.choose()
        self.assertEqual('frozen', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_scan_at_cutoff_then_rollback_never_grants(self):
        self.begin()
        self.now = self.view()['deadline']['deadline_ms']
        self.assertIn(J, self.store.due_deadline_jobs())
        self.now -= 60000
        self.choose()
        self.assertEqual('expired', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_proven_timely_receipt_survives_concurrent_scanner_and_slow_probe(self):
        self.begin()
        end = self.view()['deadline']['deadline_ms']
        original = self.store.process_deadline
        self.store.process_deadline = lambda job: None
        self.now = end - 2
        self.choose()
        # A scanner read before the click, then observed the committed receipt.
        with self.store.job_transaction(J) as db:
            self.assertIsNone(c.deadline.arbitrate(db, J, end - 1, store=self.store))
        self.now = end
        self.assertEqual('answered', original(J))
        self.assertEqual('applied', self.view()['correction']['status'])
        self.assertEqual([OLD, NEXT, CHECK], self.view()['plan']['tasks'])

    def test_pending_receipt_rechecks_control_on_restart(self):
        self.begin()
        self.store.process_deadline = lambda job: None
        self.choose()
        self.restart()
        self.store.interrupt_running()
        self.store.correction_probe = lambda *args: False
        self.assertEqual('stopped', self.store.process_deadline(J))
        self.assertEqual('invalidated', self.view()['correction']['status'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_predeadline_rollback_after_view_is_not_consent(self):
        self.begin()
        self.now += 120000
        self.store.presentation_clock()
        self.restart()
        self.now -= 60000
        self.choose()
        self.assertTrue(self.view()['deadline']['clock_untrusted'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_predeadline_rollback_after_scan_is_irreversible(self):
        self.begin()
        self.now += 120000
        self.store.due_deadline_jobs()
        self.now -= 60000
        self.store.due_deadline_jobs()
        self.now += 70000
        self.choose()
        self.assertTrue(self.view()['deadline']['clock_untrusted'])
        self.assertEqual([OLD], self.view()['plan']['tasks'])

    def test_deadline_survives_restart(self):
        self.begin()
        end = self.view()['deadline']['deadline_ms']
        self.restart()
        self.now = end
        self.assertEqual('expired', self.store.process_deadline(J))
        with self.assertRaises(ValueError):
            self.choose()
        self.assertEqual(4, len(self.calls))
