"""Host-only PR state checks with deterministic, projected GitHub responses."""
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery.merge_check import MergeCheck, WORKFLOW, WORKFLOW_BLOB
from workbench.delivery.reader import Unavailable

H, B, M = 'a' * 40, 'b' * 40, 'c' * 40
BRANCH = 'feature/read-check'
REPO = 'owner/project'


class Probe(MergeCheck):
    def __init__(self):
        super().__init__(SimpleNamespace(repo=REPO, account='owner'), lambda: True)
        self._registered_head = Mock(return_value=(BRANCH, H))
        self._origin = Mock()
        self._check_login = Mock()
        self.calls = []
        self.identity = dict(id=55, login='owner')
        self.entries = [dict(number=12, state='open')]
        self.pr = dict(number=12, state='open', draft=False, merged=False, mergeable=True,
                       mergeable_state='clean', merge_commit_sha=M, author=55, head=BRANCH,
                       base='main', sha=H, base_sha=B, source=100, target=100)
        self.parents = [B, H]
        self.workflow = dict(id=36, path=WORKFLOW, state='active')
        self.definition = WORKFLOW_BLOB
        self.run = dict(id=111, run_number=77, run_attempt=2, path=WORKFLOW, workflow_id=36,
                        event='pull_request', head_sha=H, head_branch=BRANCH, repo=100, source=100,
                        status='completed', conclusion='success', prs=[dict(number=12, head=H, base=B)])
        self.job = dict(name='offline-windows', run_id=111, run_attempt=2, head_sha=H,
                        status='completed', conclusion='success')
        self.runs = dict(total_count=1, runs=[self.run])
        self.jobs = dict(total_count=1, jobs=[self.job])
        self.reviews = [dict(id=1, state='APPROVED', commit_id=H, reviewer=77)]
        self.hook = None

    def _api(self, endpoint, select):
        self.calls.append(endpoint)
        if self.hook:
            self.hook(endpoint)
        if endpoint == 'user':
            return deepcopy(self.identity)
        prefix = 'repos/' + REPO
        assert endpoint.startswith(prefix)
        path = endpoint[len(prefix):]
        return deepcopy({
            '': dict(id=100, full_name=REPO),
            '/pulls?state=all&base=main&per_page=100&head=owner%3Afeature%2Fread-check': self.entries,
            '/pulls/12': self.pr,
            '/git/commits/' + M: dict(sha=M, parents=self.parents, tree='d' * 40),
            '/pulls/12/reviews?per_page=100': self.reviews,
            '/actions/workflows/offline-ci.yml': self.workflow,
            '/actions/workflows/offline-ci.yml/runs?event=pull_request&per_page=100&head_sha=' + H: self.runs,
            '/actions/runs/111/attempts/2/jobs?per_page=100': self.jobs,
            **{'/contents/' + WORKFLOW + '?ref=' + ref: dict(path=WORKFLOW, type='file', sha=self.definition)
               for ref in (M, B)}
        }[path])


def row(result, label):
    return next(item for item in result['rows'] if item['label'].startswith(label))


class CheckTests(unittest.TestCase):
    def test_facts_are_separate_from_proof_and_never_a_write_ticket(self):
        p = Probe()
        p.pr['body'] = p.job['title'] = p.reviews[0]['body'] = 'private-marker'
        result = p.inspect()
        self.assertEqual(result['run_id'], 111)
        self.assertEqual(result['candidate'], M)
        self.assertEqual(row(result, '工作流定义')['state'], 'ok')
        self.assertEqual(row(result, 'Windows')['state'], 'ok')
        for name in ('实测版本', '独立检视', '合入限制'):
            self.assertEqual(row(result, name)['state'], 'unknown')
        self.assertNotIn('private-marker', json.dumps(result))
        self.assertFalse({'preview_id', 'merge', 'approved', 'can_merge'} & result.keys())
        self.assertEqual(p._check_login.call_count, 2)
        self.assertEqual(p._origin.call_count, 2)

    def test_empty_ambiguous_closed_and_merged(self):
        for n, state in ((0, 'none'), (2, 'ambiguous')):
            p = Probe()
            p.entries *= n
            self.assertEqual(p.inspect()['state'], state)
        for merged in (False, True):
            p = Probe()
            p.entries[0]['state'] = 'closed'
            p.pr.update(state='closed', merged=merged)
            self.assertEqual(p.inspect()['state'], 'merged' if merged else 'closed')
            self.assertFalse(any('/actions' in endpoint for endpoint in p.calls))

    def test_reject_cross_repository_base_or_unsafe_inputs(self):
        for field, bad in (('source', 9), ('target', 8), ('sha', 'bad'), ('base', 'other'),
                           ('number', True), ('draft', 'false'), ('head', 'wrong')):
            p = Probe()
            p.pr[field] = bad
            with self.assertRaises(Unavailable):
                p.inspect()
        p = Probe()
        p.entries *= 100
        with self.assertRaises(Unavailable):
            p.inspect()

    def test_head_login_or_pr_changes_invalidate_all_results(self):
        for obj, key, value in (('pr', 'base_sha', M), ('pr', 'draft', True), ('identity', 'id', 88)):
            p = Probe()
            p.hook = lambda path: getattr(p, obj).update({key: value}) if '/reviews?' in path else None
            with self.assertRaisesRegex(Unavailable, 'check_changed'):
                p.inspect()
        p = Probe()
        p._registered_head.side_effect = [(BRANCH, H), ('other', B)]
        with self.assertRaisesRegex(Unavailable, 'check_changed'):
            p.inspect()

    def test_draft_local_mismatch_and_platform_block_are_visible_together(self):
        p = Probe()
        p.pr.update(draft=True, mergeable_state='blocked')
        p._registered_head.return_value = (BRANCH, B)
        p.parents.reverse()
        result = p.inspect()
        for name in ('本地分支', 'PR 状态', '冲突与版本', '平台状态'):
            self.assertEqual(row(result, name)['state'], 'block')

    def test_mergeability_unknown_is_distinct_from_conflict(self):
        for flag, status in ((None, 'wait'), (False, 'block')):
            p = Probe()
            p.pr.update(mergeable=flag, merge_commit_sha=None)
            self.assertEqual(row(p.inspect(), '冲突')['state'], status)

    def test_run_or_job_failure_missing_and_other_attempt(self):
        for obj in ('run', 'job'):
            for value in ('failure', 'cancelled', 'neutral', 'skipped', 'timed_out', 'action_required'):
                p = Probe()
                getattr(p, obj)['conclusion'] = value
                self.assertEqual(row(p.inspect(), 'Windows')['state'], 'block')
        for field, bad in (('name', 'other'), ('run_id', 11), ('run_attempt', 1), ('head_sha', B)):
            p = Probe()
            p.job[field] = bad
            self.assertEqual(row(p.inspect(), 'Windows')['state'], 'unknown')

    def test_no_fallback_to_obsolete_success(self):
        p = Probe()
        p.runs = dict(total_count=2, runs=[p.run, dict(p.run, run_number=78, id=112, status='queued')])
        result = p.inspect()
        self.assertEqual(result['run_id'], 112)
        self.assertEqual(row(result, 'Windows')['state'], 'wait')
        p = Probe()
        p.hook = lambda path: p.run.update(run_attempt=3) if '/jobs?' in path else None
        self.assertEqual(row(p.inspect(), 'Windows')['state'], 'wait')

    def test_unbound_or_untrusted_run_never_counts_as_current_success(self):
        for field, bad in (('prs', []), ('prs', [dict(number=12, head=H, base=H)]),
                           ('workflow_id', 88), ('path', 'other'), ('event', 'push'),
                           ('repo', 99), ('head_sha', M)):
            p = Probe()
            p.run[field] = bad
            self.assertNotEqual(row(p.inspect(), 'Windows')['state'], 'ok')
        p = Probe()
        p.definition = H
        self.assertEqual(row(p.inspect(), '工作流定义')['state'], 'block')

    def test_pagination_incomplete_and_duplicate_jobs(self):
        for target in ('runs', 'jobs'):
            p = Probe()
            getattr(p, target)['total_count'] = 101
            self.assertEqual(row(p.inspect(), 'Windows')['state'], 'unknown')
        p = Probe()
        p.jobs = dict(total_count=2, jobs=[p.job] * 2)
        self.assertEqual(row(p.inspect(), 'Windows')['state'], 'unknown')

    def test_review_changes_and_coverage(self):
        for entry in (dict(state='DISMISSED'), dict(state='CHANGES_REQUESTED'), dict(commit_id=B)):
            p = Probe()
            p.reviews.append(dict(p.reviews[0], id=2, **entry))
            self.assertEqual(row(p.inspect(), '独立检视')['state'], 'block')
        p = Probe()
        p.reviews[0]['reviewer'] = 55
        self.assertEqual(row(p.inspect(), '独立检视')['state'], 'block')
        p.reviews *= 100
        self.assertEqual(row(p.inspect(), '独立检视')['state'], 'unknown')

    def test_partial_outage_retains_unrelated_facts_and_no_secrets(self):
        def outage(path):
            if '/reviews?' in path:
                raise Unavailable('private-marker')
        p = Probe()
        p.hook = outage
        result = p.inspect()
        self.assertNotIn('private-marker', str(result))
        self.assertEqual(row(result, '独立检视')['state'], 'unknown')
        self.assertEqual(row(result, 'Windows')['state'], 'ok')

    def test_sensitive_names_never_reach_remote_or_panel(self):
        marker = 'ghp_' + 'z' * 28
        for field in ('repo', 'account', 'branch'):
            p = Probe()
            if field == 'branch':
                p._registered_head.return_value = ('feature/' + marker, H)
            else:
                setattr(p.target, field, marker)
            with self.assertRaisesRegex(Unavailable, '^sensitive$'):
                p.inspect()
            self.assertEqual(p.calls, [])
            p._check_login.assert_not_called()

    def test_shared_commit_is_not_shared_ci(self):
        p = Probe()
        other = dict(p.run, id=112, run_number=78, prs=[dict(number=22, head=H, base=B)])
        p.runs = dict(total_count=2, runs=[p.run, other])
        self.assertEqual(p.inspect()['run_id'], 111)
        other['prs'] = []
        other['status'] = 'queued'
        result = p.inspect()
        self.assertIsNone(result['run_id'])
        self.assertEqual(row(result, 'Windows')['state'], 'unknown')
        other['prs'] = [dict(number=12, head=H, base=H)]
        self.assertEqual(row(p.inspect(), 'Windows')['state'], 'block')

    def test_run_cancelled_before_jobs_exist(self):
        p = Probe()
        p.run.update(conclusion='cancelled')
        p.jobs = dict(total_count=0, jobs=[])
        self.assertIn('取消', row(p.inspect(), 'Windows')['detail'])
        self.assertFalse(any('/jobs?' in path for path in p.calls))

    def test_latest_withdrawal_during_ci(self):
        p = Probe()
        p.hook = lambda path: p.reviews[0].update(state='DISMISSED') if '/jobs?' in path else None
        self.assertIn('撤销', row(p.inspect(), '独立检视')['detail'])

    def test_pr_list_must_agree_with_details_at_both_reads(self):
        for initial, final in (('open', 'closed'), ('closed', 'open')):
            for when in (1, 2):
                p = Probe()
                p.entries[0]['state'] = p.pr['state'] = initial

                def flip(path):
                    if '/pulls?' in path and p.calls.count(path) == when:
                        p.entries[0]['state'] = final

                p.hook = flip
                with self.assertRaisesRegex(Unavailable, 'check_changed'):
                    p.inspect()

    def test_local_ref_is_not_a_disambiguated_short_name(self):
        p = Probe()
        p.target.root = 'repo'
        head = ('repo\nrepo/.git\nrepo/.git\n' + H + '\n').encode()

        def git(*args):
            if args[0] == 'rev-parse':
                return head
            self.assertEqual(args, ('symbolic-ref', '--quiet', 'HEAD'))
            return ref

        p._git = git
        for branch in ('topic', 'heads/topic'):
            ref = ('refs/heads/' + branch + '\n').encode()
            self.assertEqual(p._head(), (branch, H))
        for ref in (b'refs/tags/topic\n', b'refs/remotes/origin/topic\n'):
            with self.assertRaisesRegex(Unavailable, 'branch'):
                p._head()
        for cause in (('main', H), Unavailable('git_failed')):
            p._registered_head.side_effect = [cause]
            with self.assertRaises(Unavailable):
                p.inspect()
            self.assertEqual(p.calls, [])

    def test_newer_run_with_conflicting_source_cannot_restore_old_green(self):
        for change in (dict(head_branch=None), dict(head_branch='other'), dict(source=999),
                       dict(head_branch=None, prs=[]), dict(head_branch=' ', prs=[]),
                       dict(prs=[dict(number=12, head=H, base=None)])):
            p = Probe()
            new = dict(p.run, id=112, run_number=78, status='queued', conclusion=None, **change)
            p.runs = dict(total_count=2, runs=[p.run, new])
            result = p.inspect()
            self.assertEqual(row(result, 'Windows')['state'], 'unknown')
            self.assertIsNone(result['run_id'])
            self.assertFalse(any('/runs/111/' in call for call in p.calls))

    def test_unlinked_run_with_a_definitely_different_source_is_unrelated(self):
        for change in (dict(head_branch='feature/other'), dict(source=999)):
            p = Probe()
            new = dict(p.run, id=112, run_number=78, prs=[], **change)
            p.runs = dict(total_count=2, runs=[new, p.run])
            self.assertEqual(p.inspect()['run_id'], 111)

    def test_run_and_job_progress_are_distinct(self):
        for field in ('run', 'job'):
            for status, expected in (('queued', '排队'), ('in_progress', '执行中'), ('waiting', '等待')):
                p = Probe()
                getattr(p, field).update(status=status, conclusion=None)
                fact = row(p.inspect(), 'Windows')
                self.assertEqual(fact['state'], 'wait')
                self.assertIn(expected, fact['detail'])
                self.assertIn('运行' if field == 'run' else '作业', fact['detail'])

    def test_previous_target_has_its_own_progress_not_current_success(self):
        for status, conclusion, expected in (('queued', None, '排队'), ('in_progress', None, '执行中'),
                                              ('completed', 'success', '运行成功'), ('completed', 'failure', '失败')):
            p = Probe()
            old = 'f' * 40
            p.run.update(status=status, conclusion=conclusion, prs=[dict(number=12, head=H, base=old)])
            result = p.inspect()
            fact = row(result, 'Windows')
            self.assertEqual(fact['state'], 'block')
            self.assertEqual(result['base'], B)
            self.assertIn('运行 77 · 第 2 次', fact['label'])
            for word in (old, expected, '不能沿用'):
                self.assertIn(word, fact['detail'])
            self.assertNotIn('作业均成功', fact['detail'])
            self.assertIsNone(result['run_id'])
        p = Probe()
        p.run['prs'].append(dict(number=13, head=H, base=B))
        fact = row(p.inspect(), 'Windows')
        self.assertEqual(fact['state'], 'unknown')
        self.assertIn('多份 PR', fact['detail'])

    def test_guard_arrays_before_projecting_github_records(self):
        p = MergeCheck(SimpleNamespace(repo=REPO), lambda: True)
        with patch.object(p, '_run', return_value=json.dumps(dict(sha=M, tree=B, parents=False))) as run:
            with self.assertRaisesRegex(Unavailable, 'check_unknown'):
                p._read_commit(M)
            self.assertIn('.parents | if type == "array" then map(.sha)', run.call_args.args[1][-1])
        with patch.object(p, '_run', return_value=b'false') as run:
            with self.assertRaisesRegex(Unavailable, 'check_unknown'):
                p._find(BRANCH)
            self.assertIn('if type == "array" then map(', run.call_args.args[1][-1])
        p = Probe()
        p.entries = []
        self.assertEqual(p.inspect()['state'], 'none')
        for value in (None, False, {}):
            p = Probe()
            p.entries = value
            with self.assertRaises(Unavailable):
                p.inspect()
            p = Probe()
            p.run['prs'] = p.reviews = value
            result = p.inspect()
            for label in ('Windows', '独立检视'):
                self.assertEqual(row(result, label)['state'], 'unknown')

    def test_command_transport_uses_get_only_and_projects_fields(self):
        p = MergeCheck(SimpleNamespace(repo=REPO), lambda: True)
        with patch.object(p, '_run', return_value=b'[]') as run:
            p._get('/pulls', 'map({number})')
        run.assert_called_once_with('github', ['api', '--hostname', 'github.com', '--method', 'GET',
                                               'repos/' + REPO + '/pulls', '--jq', 'map({number})'])
