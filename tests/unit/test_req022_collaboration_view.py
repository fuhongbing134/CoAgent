"""File outcomes through managed stdio, controlled dispatch and both persisted views."""
from contextlib import contextmanager
import json
from unittest.mock import patch

from tests.unit import test_a8_reception_boundaries as reception
from tests.unit import test_req022_managed_edits as channel
from workbench.adapters import member_files
from workbench.collaboration import correction, task_files
from workbench.collaboration.collaboration_http import read_public_task


@contextmanager
def delivered(execution, *, tracked=False):
    """Use only the actual file result from the managed peer. Script model and job exit."""
    case = reception.ReceptionBoundaryTests()
    scope = reception.Scope('rev', ('codex',), ('codex',), 'write', 'project', 1, True)
    receive = reception.web.worker_reply

    def reply(mid, text, status):
        active = reception.web.active_run(mid)['execution']
        if active.member_role != 'collaborator':
            return receive(mid, text, status)
        if tracked:
            # Real tracker with synthetic launch metadata. No vendor client is started.
            tracker, token = active.tracker, active.token
            tracker.set_launch_snapshot(token, dict(member_role='collaborator', member_files_mode='write'))
            tracker.mark_running(token)
            tracker.record_process(token, 1234, 5678)
            with tracker.resume_guard(token) as permitted:
                case.assertTrue(permitted)
                tracker.record_resume_result(token, 'succeeded')
        active.member_audience = scope
        active.project_spec_fact = dict(version=1, allowed=True, rules={}, provided={})
        for key in ('member_files_mode', 'member_file_targets', 'member_read_targets',
                    'member_files', 'member_write_uncertain', 'member_channel_ready'):
            setattr(active, key, getattr(execution, key))
        with patch.object(reception.web, 'DESKTOP_ACCESS', object()):
            return receive(mid, text, status)

    def respond(job, agent, role, prompt):
        if role == 'owner':
            return reception.envelope(reception.reply('blocked', blocked_reason='no work'))
        return 'CLAIM-OF-SUCCESS a.txt\n' + reception.envelope(reception.reply())

    with patch.object(reception, 'Scope', return_value=scope), case.case(respond, managed=True), \
            patch.object(reception.web, 'worker_reply', reply):
        plan = reception.plan(extra=[dict(task_id='other', agent_id='codex', instruction='WAIT',
                                          depends_on=['old'])])
        if execution.member_file_targets:
            plan['tasks'][0]['instruction'] = '改文件\n本次写入：' + json.dumps(execution.member_file_targets)
        else:
            plan['tasks'][0]['instruction'] = '核对文件'
        if execution.member_read_targets:
            plan['tasks'][0]['instruction'] += '\n本次读取：' + json.dumps(execution.member_read_targets)
        case.register(plan)
        case.service.drive('job')
        case.service.drive('job')
        yield case
        case.assertEqual(case.invoked, [('codex', 'collaborator'), ('codex', 'owner')])
        case.assertEqual([t['state'] for t in case.rows('collab_tasks')], ['failed', 'pending'])


def notices(case):
    history, = case.failed_messages()
    task = read_public_task(case.service.store, 'job', 'a8-chat')
    case.assertEqual(task['state']['phase'], 'blocked')
    return history, task['file_notice']


class CollaborationViews(channel.fixtures.ProjectFixture):
    def setUp(self):
        super().setUp()
        channel.fixtures.LiveToolTests.prepare_review(self, writing=True)

    def refuse(self):
        with patch.object(channel.native, '_apis', side_effect=OSError):
            self.assertEqual(channel.exercise(self), ['read', 'refused'])
        self.assertFalse(self.execution.member_write_uncertain)
        self.assertEqual(self.file.read_bytes(), b'original')

    def check_visible(self, case, expected):
        for _ in range(2):  # Re-open the persisted views without invoking the client again.
            history, card = notices(case)
            self.assertEqual(history, card)
            self.assertIn(expected, history)
            self.assertNotIn('a.txt', history)
            self.assertNotIn('CLAIM-OF-SUCCESS', history)
            self.assertNotIn(correction.WORKER_FILES, history)

    def test_denial_is_actionable_after_reception(self):
        self.refuse()
        with delivered(self.execution) as case:
            before = case.snapshot()
            self.check_visible(case, '拒绝')
            self.assertIn(member_files.EDIT_CONDITION, notices(case)[0])
            self.assertEqual(before, case.snapshot())
            raw = [row['reason'] for row in case.rows('collab_attempt_evidence') if row['stage'] == 'files']
            self.assertEqual(raw, [correction.WORKER_FILES])

    def test_unknown_after_real_commit_does_not_claim_refusal(self):
        def lost(commit, handle):
            self.assertTrue(commit(handle))
            return 0

        with channel.hook_commit(lost):
            self.assertEqual(channel.exercise(self), ['read', 'unknown'])
        self.assertTrue(self.execution.member_write_uncertain)
        self.assertEqual(self.file.read_bytes(), b'converted')
        with delivered(self.execution) as case:
            self.check_visible(case, '请核对原文件和成员退出状态，勿重复发送')
            self.assertNotIn('拒绝', notices(case)[0])

    def test_missing_journal_after_commit_remains_unconfirmed(self):
        def lose_receipt(execution):
            (execution.member_grant.temp / 'receipts' / '000002.json').unlink()

        self.assertEqual(channel.exercise(self, before_close=lose_receipt), ['unknown'])
        self.assertEqual(self.file.read_bytes(), b'converted')
        with delivered(self.execution) as case:
            self.check_visible(case, '勿重复发送')

    def test_previous_change_and_subsequent_refusal_both_remain_visible(self):
        self.execution.member_file_targets = ('b.txt', 'a.txt')
        with patch.object(channel.native, '_apis', side_effect=OSError):
            events = channel.fixtures.LiveToolTests.exercise(self, [
                ('create_file', 'b.txt', 'first'), ('read_file', 'a.txt', None), ('edit_file', 'a.txt', 'later')])
        self.assertEqual(events, ['created', 'read', 'refused'])
        with delivered(self.execution) as case:
            history, card = notices(case)
            self.assertIn('拒绝', history)
            self.assertIn(history, card)
            self.assertIn('实际改动未自动回退', card)
            self.assertNotIn('已全部', card)
            self.assertEqual((self.project / 'b.txt').read_bytes(), b'first')
            self.assertEqual(self.file.read_bytes(), b'original')

    def test_no_write_attempt_does_not_invent_a_denial(self):
        events = channel.fixtures.LiveToolTests.exercise(self, [('read_file', 'a.txt', None)])
        self.assertEqual(events, ['read'])
        with delivered(self.execution) as case:
            self.assertEqual(notices(case), (correction.WORKER_FILES, ''))

    def check_damaged(self, case, statements, *, prior_change=False):
        baseline = case.snapshot()
        for sql in statements:
            with self.subTest(sql=sql), case.service.store.transaction() as db:
                db.execute('SAVEPOINT fault')
                self.assertEqual(db.execute(sql).rowcount, 1)
                messages = [dict(r) for r in db.execute(
                    "SELECT * FROM workbench_messages WHERE status='failed'")]
                reception.protect_history(db, messages)
                card = task_files.notice(db, 'job')
                if prior_change:
                    self.assertIn('实际改动未自动回退', card)
                for hint in (messages[0]['content'], card):
                    self.assertNotIn('拒绝', hint)
                    self.assertIn('待核对', hint)
                    self.assertIn(member_files.WRITE_CHECK, hint)
                    self.assertNotIn('wrong', hint)
                db.execute('ROLLBACK TO fault')
                db.execute('RELEASE fault')
        self.assertEqual(case.snapshot(), baseline)

    def test_published_target_lost_only_in_history_is_not_no_write(self):
        self.execution.member_file_targets = ('a.txt', 'b.txt')
        self.assertEqual(channel.exercise(self), ['read', 'edited'])
        with delivered(self.execution) as case:
            original = notices(case)
            self.assertIn('实际改动未自动回退', original[1])
            self.check_damaged(case, [
                "UPDATE collab_project_specs SET fact=json_remove(fact,'$.files[1]')"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].before',lower(hex(zeroblob(32))))"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].path','b.txt')"
                " WHERE json_array_length(fact,'$.files')=2",
            ])
            self.assertEqual(notices(case), original)
            self.assertEqual(self.file.read_bytes(), b'converted')

    def test_order_assignment_and_missing_refusal_before_explaining_failure(self):
        self.refuse()
        with delivered(self.execution) as case:
            self.check_damaged(case, [
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files',json_array("
                "json_extract(fact,'$.files[1]'),json_extract(fact,'$.files[0]')))"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[0].path','wrong.txt')"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_project_specs SET fact=json_remove(fact,'$.files[1]')"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files',json_array())"
                " WHERE json_array_length(fact,'$.files')=2",
                "UPDATE collab_attempt_evidence SET reason=json_set(reason,'$.writes',1)"
                " WHERE stage='receipt_check'",
            ])
            self.check_visible(case, '拒绝')

    def test_failed_operation_before_path_and_subsequent_denial(self):
        events = channel.fixtures.LiveToolTests.exercise(self, [
            ('edit_file', 'a.txt', 'first'), ('read_file', 'a.txt', None)])
        self.assertEqual(events, ['refused', 'refused'])
        self.assertEqual([r['path'] for r in self.execution.member_files], ['', ''])
        with delivered(self.execution) as case:
            self.check_visible(case, '拒绝')
            self.check_damaged(case, [
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].path','a.txt')"
                " WHERE json_array_length(fact,'$.files')=2"])
        self.assertEqual(self.file.read_bytes(), b'original')

    def test_earlier_read_refusal_is_not_diagnosed_by_later_edit(self):
        events = channel.fixtures.LiveToolTests.exercise(self, [
            ('read_file', 'bad.txt', None), ('edit_file', 'a.txt', 'ignored')])
        self.assertEqual(events, ['refused', 'refused'])
        with delivered(self.execution) as case:
            self.assertEqual(notices(case), (correction.WORKER_FILES, ''))

    def test_no_calls_before_channel_connect_preserves_original_notice(self):
        self.assertEqual(channel.fixtures.LiveToolTests.exercise(self, []), [])
        self.execution.member_channel_ready = False
        with delivered(self.execution) as case:
            self.assertEqual(notices(case), (correction.WORKER_FILES, ''))
            self.check_damaged(case, [
                "UPDATE collab_attempt_evidence SET reason=json_set(reason,'$.refused',1)"
                " WHERE stage='receipt_check'"])

    def test_conflicting_process_or_exit_at_either_stage_never_proves_denial(self):
        self.refuse()
        with delivered(self.execution) as case:
            self.check_damaged(case, [
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.pid',111)"
                " WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.created_filetime',2)"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.resume','unknown')"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.exit_evidence','unknown')"
                " WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET details_json=json_remove(details_json,'$.process.pid')"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.evidence_source','wrong')"
                " WHERE stage='files'",
                "UPDATE execution_runs SET config_snapshot=replace(config_snapshot,"
                " '\"exit_evidence\":','\"exit_evidence\":\"unknown\",\"exit_evidence\":') WHERE state='failed'",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,"
                " '$.execution_identity.outcome','cancelled') WHERE state='failed'",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,"
                " '$.collaboration_startup.target_attempt',json('true')) WHERE state='failed'",
            ])
            self.check_visible(case, '拒绝')

    def test_tracked_process_and_explicit_read_target(self):
        self.execution.member_read_targets = ('more.txt',)
        (self.project / 'more.txt').write_bytes(b'reference')
        with patch.object(channel.native, '_apis', side_effect=OSError):
            events = channel.fixtures.LiveToolTests.exercise(self, [
                ('read_file', 'more.txt', None), ('read_file', 'a.txt', None),
                ('edit_file', 'a.txt', 'later')])
        self.assertEqual(events, ['read', 'read', 'refused'])
        with delivered(self.execution, tracked=True) as case:
            self.check_visible(case, '拒绝')
            for row in case.rows('collab_attempt_evidence'):
                if row['stage'] in ('files', 'receipt_check'):
                    process = json.loads(row['details_json'])['process']
                    self.assertEqual((process['pid'], process['created_filetime'], process['resume']),
                                     (1234, 5678, 'succeeded'))
            self.check_damaged(case, [
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,"
                " '$.member_files_mode','read') WHERE state='failed'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.pid',null)"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.resume','unknown')"
                " WHERE stage='files'",
                "UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,"
                " '$.collaboration_startup.created_filetime',8765) WHERE state='failed'",
                "UPDATE collab_tasks SET instruction='wrong' WHERE task_id='old'",
            ])
            self.check_visible(case, '拒绝')

    def test_gaps_in_provenance_never_display_a_definite_refusal(self):
        self.refuse()
        with delivered(self.execution) as case:
            self.check_visible(case, '拒绝')
            self.check_damaged(case, [
                "UPDATE collab_attempt_evidence SET reason=json_set(reason,'$.refused',json('true'))"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.call_id','wrong')"
                " WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET source='wrong' WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',100)"
                " WHERE stage='receipt_check'",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].path','wrong.txt')"
                " WHERE call_id IN (SELECT call_id FROM collab_attempts WHERE role='collaborator')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files_unknown',json('true'))"
                " WHERE call_id IN (SELECT call_id FROM collab_attempts WHERE role='collaborator')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].after','bogus')"
                " WHERE call_id IN (SELECT call_id FROM collab_attempts WHERE role='collaborator')",
                "UPDATE collab_project_specs SET fact='{}'"
                " WHERE call_id IN (SELECT call_id FROM collab_attempts WHERE role='collaborator')",
                "UPDATE collab_project_specs SET fact=CAST(x'FF' AS TEXT)"
                " WHERE call_id IN (SELECT call_id FROM collab_attempts WHERE role='collaborator')",
                "DELETE FROM collab_project_specs WHERE call_id IN (SELECT call_id FROM collab_attempts"
                " WHERE role='collaborator')",
                "UPDATE execution_runs SET exit_confirmed=0 WHERE state='failed'",
            ])

    def test_either_assignment_missing_after_partial_write(self):
        self.execution.member_file_targets = ('a.txt', 'b.txt')
        self.assertEqual(channel.exercise(self), ['read', 'edited'])
        with delivered(self.execution, tracked=True) as case:
            self.assertIn('实际改动未自动回退', notices(case)[1])
            self.check_damaged(case, [
                "UPDATE collab_attempts SET instruction='改文件' WHERE role='collaborator'",
                """UPDATE collab_attempts SET instruction='本次读取：["a.txt"]' WHERE role='collaborator'""",
                "UPDATE collab_tasks SET instruction='改文件' WHERE task_id='old'",
                "DELETE FROM collab_tasks WHERE task_id='old'",
            ], prior_change=True)
            self.check_damaged(case, [
                "UPDATE collab_attempts SET instruction=CAST(x'FF' AS TEXT) WHERE role='collaborator'",
            ])
            self.assertIn('实际改动未自动回退', notices(case)[1])
        self.assertEqual(self.file.read_bytes(), b'converted')

    def test_lost_assignment_cannot_hide_unknown_commit(self):
        def lost(commit, handle):
            self.assertTrue(commit(handle))
            return 0

        with channel.hook_commit(lost):
            self.assertEqual(channel.exercise(self), ['read', 'unknown'])
        with delivered(self.execution, tracked=True) as case:
            self.check_visible(case, '勿重复发送')
            self.check_damaged(case, [
                "UPDATE collab_attempts SET instruction='仅剩说明' WHERE role='collaborator'",
                "UPDATE collab_tasks SET instruction='仅剩说明' WHERE task_id='old'",
            ])
        self.assertEqual(self.file.read_bytes(), b'converted')

    def test_files_and_receipt_stages_must_agree_before_explaining_denial(self):
        self.refuse()
        with delivered(self.execution, tracked=True) as case:
            self.check_visible(case, '拒绝')
            self.check_damaged(case, [
                "DELETE FROM collab_attempt_evidence WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET source='wrong' WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET reason='wrong' WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET stage='wrong' WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET reason=CAST(x'FF' AS TEXT) WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET reason=CAST(x'FF' AS TEXT) WHERE stage='receipt_check'",
            ])
            self.check_visible(case, '拒绝')

    def test_failed_read_does_not_imply_a_write(self):
        channel.fixtures.LiveToolTests.prepare_review(self)
        self.assertEqual(self.execution.member_files_mode, 'read')
        self.assertEqual(channel.fixtures.LiveToolTests.exercise(self, [('read_file', 'bad.txt', None)]),
                         ['refused'])
        with delivered(self.execution) as case:
            self.assertEqual(notices(case), (correction.WORKER_FILES, ''))
        self.assertEqual(self.file.read_bytes(), b'original')
