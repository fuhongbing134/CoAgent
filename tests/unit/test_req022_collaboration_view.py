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
def delivered(execution):
    """Use only the actual file result from the managed peer. Script model and job exit."""
    case = reception.ReceptionBoundaryTests()
    scope = reception.Scope('rev', ('codex',), ('codex',), 'write', 'project', 1, True)
    receive = reception.web.worker_reply

    def reply(mid, text, status):
        active = reception.web.active_run(mid)['execution']
        if active.member_role != 'collaborator':
            return receive(mid, text, status)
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
        plan['tasks'][0]['instruction'] = '改文件\n本次写入：' + json.dumps(execution.member_file_targets)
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

    def test_gaps_in_provenance_never_display_a_definite_refusal(self):
        self.refuse()
        with delivered(self.execution) as case:
            self.check_visible(case, '拒绝')
            for sql in (
                "UPDATE collab_attempt_evidence SET reason=json_set(reason,'$.refused',json('true'))"
                " WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.call_id','wrong')"
                " WHERE stage='files'",
                "UPDATE collab_attempt_evidence SET source='wrong' WHERE stage='receipt_check'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',100)"
                " WHERE stage='receipt_check'",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].path','wrong.txt')",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files_unknown',json('true'))",
                "UPDATE collab_project_specs SET fact=json_set(fact,'$.files[1].after','bogus')",
                "UPDATE collab_project_specs SET fact='{}'",
                "DELETE FROM collab_project_specs WHERE call_id IN (SELECT call_id FROM collab_attempts"
                " WHERE role='collaborator')",
                "UPDATE execution_runs SET exit_confirmed=0 WHERE state='failed'",
            ):
                with self.subTest(sql=sql), case.service.store.transaction() as db:
                    db.execute('SAVEPOINT fault')
                    self.assertGreater(db.execute(sql).rowcount, 0)
                    messages = [dict(r) for r in db.execute(
                        "SELECT * FROM workbench_messages WHERE status='failed'")]
                    reception.protect_history(db, messages)
                    for hint in (messages[0]['content'], task_files.notice(db, 'job')):
                        self.assertNotIn('拒绝', hint)
                        self.assertIn('待核对', hint)
                        self.assertNotIn('wrong', hint)
                    db.execute('ROLLBACK TO fault')
                    db.execute('RELEASE fault')
