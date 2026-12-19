"""B1 observation against local synthetic REST projections and GraphQL responses."""
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tests.unit.test_req018_merge_check import B, BRANCH, H, M, REPO, Probe
from workbench.delivery.reader import Unavailable
from workbench.delivery.watch_reader import WatchReader, WATCH_JOBS
from workbench.execution.managed_process import ManagedProcess

TREE, MERGE, NEXT = 'd' * 40, 'e' * 40, 'f' * 40
REFS = '/git/matching-refs/heads/'


def ref(branch, sha):
    return dict(ref='refs/heads/' + branch, sha=sha, type='commit')


class Fixture(WatchReader, Probe):
    """Reuse R7's projected data, without invoking any external programs."""

    def __init__(self):
        super().__init__()
        self.run['conclusion'] = 'failure'
        self.job.update(id=738, conclusion='failure', steps=[
            dict(number=4, check=None, status='completed', conclusion='success'),
            dict(number=5, check='offline', status='completed', conclusion='failure')])
        self.risk = dict(number=12, state='OPEN', headRefOid=H, baseRefOid=B, isInMergeQueue=False,
                         autoMergeRequest=None, mergeQueueEntry=None)
        self.repository = dict(databaseId=100, main={'target': {'oid': B}},
                               source={'target': {'oid': H}}, pullRequest=self.risk)
        self.graph = {'data': {'viewer': {'databaseId': 55}, 'repository': self.repository}}
        self.repo = dict(id=100, full_name=REPO, visibility='private')
        self.actual = dict(sha=MERGE, parents=[B, H], tree=TREE)
        self.history = dict(base=MERGE, common=MERGE, status='ahead', behind_by=0, ahead_by=2)
        self.extra = {'': self.repo, '/git/commits/' + MERGE: self.actual,
                      REFS + 'main': [ref('main', MERGE)], REFS + BRANCH: [ref(BRANCH, H)],
                      '/compare/' + MERGE + '...' + NEXT + '?per_page=1': self.history}
        self.graph_calls = []

    def _api(self, endpoint, select):
        path = endpoint.removeprefix('repos/' + REPO)
        if path not in self.extra:
            return super()._api(endpoint, select)
        self.calls.append(endpoint)
        result = self.extra[path]
        if isinstance(result, Exception):
            raise result
        return deepcopy(result)

    def _run(self, kind, args):
        self.graph_calls.append((kind, args))
        return json.dumps(self.graph)

    def merged(self):
        pin = self.observe()
        self.entries[0]['state'] = 'closed'
        self.pr.update(merged=True, state='closed', merge_commit_sha=MERGE, base_sha=NEXT)
        self.calls.clear()
        return pin


class WatchTests(unittest.TestCase):
    def test_r7_captures_the_original_pin_off_the_wire_with_no_extra_requests(self):
        p = Fixture()
        result = p.inspect()
        self.assertFalse({'watch_pin', 'tree', 'account_id', 'repo_id', 'visibility'} & result.keys())
        self.assertEqual(p.watch_pin, dict(account_id=55, repo_id=100, visibility='private',
                                           number=12, head=H, branch=BRANCH, source=H, base=B,
                                           candidate=M, tree=TREE))
        self.assertEqual(sum('/git/commits/' in path for path in p.calls), 1)
        self.assertEqual(p.graph_calls, [])
        pin = p.watch_pin
        p.merged()
        self.assertEqual(p.observe(pin)['match'], 'same')
        p.inspect()
        self.assertIsNone(p.watch_pin['tree'])
        self.assertIsNone(p.watch_pin['candidate'])

    def test_r7_cannot_reuse_stale_tree_or_identity_after_a_change(self):
        p = Fixture()
        p.inspect()
        p.parents = {'first': B, 'second': H}
        p.inspect()
        self.assertIsNone(p.watch_pin['tree'])
        p.parents = [H, B]
        p.inspect()
        self.assertIsNone(p.watch_pin['tree'])
        p.identity.update(login='other')
        with self.assertRaisesRegex(Unavailable, 'origin'):
            p.inspect()
        self.assertIsNone(p.watch_pin)
        p.identity.update(login='owner')
        p.entries = []
        p.inspect()
        self.assertIsNone(p.watch_pin)
        p = Probe()
        p.inspect()
        self.assertIsNone(p.watch_pin)

    def test_pinned_read_only_by_number_keeps_local_and_remote_versions_distinct(self):
        p = Fixture()
        pin = p.observe()
        self.assertEqual((pin['number'], pin['account_id'], pin['repo_id'], pin['visibility']),
                         (12, 55, 100, 'private'))
        p.calls.clear()
        p.entries.insert(0, dict(number=13, state='open'))
        p._registered_head.return_value = BRANCH, NEXT
        update = p.observe(pin)
        self.assertEqual((update['head'], update['source'], pin['head']), (NEXT, H, H))
        p.pr.update(state='closed')
        self.assertEqual(p.observe(pin)['state'], 'closed')
        self.assertEqual(sum(path.endswith('/pulls/12') for path in p.calls), 4)
        self.assertFalse(any('/pulls?' in path or '/pulls/13' in path for path in p.calls))

    def test_discovery_rejects_missing_ambiguous_or_changed_records(self):
        for count, code in ((0, 'no_pr'), (2, 'ambiguous')):
            p = Fixture()
            p.entries *= count
            with self.assertRaisesRegex(Unavailable, code):
                p.observe()
        p = Fixture()
        p.entries[0].update(state='closed')
        with self.assertRaisesRegex(Unavailable, 'check_changed'):
            p.observe()
        p = Fixture()
        p.hook = lambda path: p.pr.update(sha=NEXT) if '/jobs?' in path else None
        with self.assertRaisesRegex(Unavailable, 'check_changed'):
            p.observe()
        p = Fixture()
        p.hook = lambda path: p.repo.update(visibility='public') if '/jobs?' in path else None
        with self.assertRaisesRegex(Unavailable, 'check_changed'):
            p.observe()

    def test_never_redirect_pins_or_trust_changed_identities(self):
        for field, value in (('account_id', 77), ('repo_id', 101), ('visibility', 'public'),
                             ('branch', 'feature/other'), ('number', True), ('number', '../13')):
            p = Fixture()
            pin = p.observe()
            p.calls.clear()
            pin[field] = value
            with self.assertRaises(Unavailable):
                p.observe(pin)
            self.assertFalse(any('/pulls' in path for path in p.calls))
        for field, value in (('number', 13), ('source', 90), ('base', 'dev'), ('target', 101)):
            p = Fixture()
            pin = p.observe()
            p.pr[field] = value
            with self.assertRaises(Unavailable):
                p.observe(pin)

    def test_only_a_structured_test_failure_can_reach_reproduction(self):
        for check in ('docs', 'offline'):
            p = Fixture()
            p.reviews = []
            p.job['steps'][1].update(check=check, name='private-marker')
            p.job['log'] = p.pr['body'] = 'private-marker'
            result = p.observe()
            self.assertEqual((result['state'], result['ci'], result['failure_step']), ('open', 'failed', check))
            self.assertEqual((result['candidate'], result['tree'], result['base']), (M, TREE, B))
            self.assertEqual((result['run_id'], result['attempt'], result['job_id']), (111, 2, 738))
            self.assertTrue(result['safe'])
            self.assertIn('复现', result['reason'])
            self.assertNotIn('private-marker', json.dumps(result))
            self.assertFalse(any('/logs' in path for path in p.calls))
            kind, args = p.graph_calls[0]
            self.assertEqual((kind, args[:4]), ('github', ['api', '--hostname', 'github.com', 'graphql']))
            self.assertIn('number=12', args)
            self.assertIn('source=refs/heads/' + BRANCH, args)
            self.assertTrue(args[5].startswith('query=query Watch('))
            self.assertNotIn('mutation', args[5].lower())
            self.assertNotIn(BRANCH, args[5])
        self.assertIn('.steps | if type == "array"', WATCH_JOBS)
        self.assertIn('Run document QA offline contracts', WATCH_JOBS)
        self.assertIn('Run fixed offline checks and build the synthetic demo', WATCH_JOBS)

    def test_no_inference_from_incomplete_or_mismatched_evidence(self):
        for obj, field, bad in (
            ('run', 'head_branch', 'other'), ('run', 'source', 2), ('run', 'workflow_id', 1),
            ('run', 'prs', [dict(number=12, head=H, base=B)] * 2), ('run', 'run_attempt', False),
            ('job', 'id', '3'), ('job', 'name', 'other'), ('job', 'run_attempt', 1),
            ('job', 'run_id', 2), ('job', 'head_sha', NEXT), ('job', 'steps', {}),
            ('job', 'conclusion', 'success'), ('jobs', 'total_count', 2),
            ('workflow', 'state', 'inactive'), ('repo', 'visibility', None),
            ('risk', 'number', 2), ('risk', 'baseRefOid', NEXT), ('risk', 'headRefOid', NEXT),
            ('repository', 'source', None), ('repository', 'databaseId', 99), ('graph', 'errors', [{}])
        ):
            p = Fixture()
            getattr(p, obj)[field] = bad
            with self.subTest(field=field, value=bad), self.assertRaises(Unavailable):
                p.observe()

    def test_untrusted_workflow_or_candidate_and_unbound_runs(self):
        for field, bad in (('definition', H), ('parents', [H, B])):
            p = Fixture()
            setattr(p, field, bad)
            result = p.observe()
            self.assertFalse(result['safe'])
            self.assertEqual(result['ci'], 'blocked')
            self.assertFalse(any('/jobs?' in call for call in p.calls))
        p = Fixture()
        p.run['prs'] = []
        result = p.observe()
        self.assertEqual(result['ci'], 'unknown')
        self.assertFalse(result['safe'])

    def test_other_failures_do_not_trigger_repair(self):
        for change in (dict(check=None), dict(check='other'), dict(status='pending'), dict(conclusion='timed_out')):
            p = Fixture()
            p.job['steps'][1].update(change)
            result = p.observe()
            self.assertEqual((result['ci'], result['safe'], result['failure_step']), ('blocked', False, None))
        p = Fixture()
        p.job['steps'][0].update(conclusion='failure')
        self.assertEqual(p.observe()['ci'], 'blocked')
        p = Fixture()
        p.run['conclusion'] = 'cancelled'
        self.assertEqual(p.observe()['ci'], 'blocked')
        self.assertFalse(any('/jobs?' in path for path in p.calls))

    def test_pending_missing_old_base_and_rerun_carry_no_old_failure(self):
        for setup in ('queued', 'missing', 'old', 'rerun'):
            p = Fixture()
            if setup == 'queued':
                p.run.update(status='queued', conclusion=None)
            elif setup == 'missing':
                p.runs = dict(runs=[], total_count=0)
            elif setup == 'old':
                p.run['prs'][0]['base'] = NEXT
            else:
                p.hook = lambda path: p.run.update(run_attempt=3) if '/jobs?' in path else None
            result = p.observe()
            self.assertEqual((result['ci'], result['safe'], result['failure_step']), ('wait', True, None))
            self.assertIsNone(result['job_id'])
            if setup != 'queued':
                self.assertIsNone(result['run_id'])
        p = Fixture()
        p.pr.update(mergeable=None, merge_commit_sha=None)
        result = p.observe()
        self.assertTrue(result['computing'])
        self.assertFalse(result['safe'])
        self.assertIsNone(result['tree'])

    def test_review_fingerprint_changes_and_risk_gates_close(self):
        p = Fixture()
        old = p.observe()
        self.assertEqual(old['review'], p.observe(old)['review'])
        for state in ('DISMISSED', 'CHANGES_REQUESTED'):
            p.reviews[0].update(state=state)
            result = p.observe(old)
            self.assertFalse(result['safe'])
            self.assertNotEqual(result['review'], old['review'])
        for field, value in (('isInMergeQueue', True), ('autoMergeRequest', {}), ('mergeQueueEntry', {}),
                             ('isInMergeQueue', None)):
            p = Fixture()
            p.risk[field] = value
            self.assertFalse(p.observe()['safe'])
        p = Fixture()
        del p.risk['mergeQueueEntry']
        with self.assertRaisesRegex(Unavailable, 'check_unknown'):
            p.observe()
        for change in (dict(draft=True), dict(mergeable=False), dict(mergeable_state='blocked')):
            p = Fixture()
            p.pr.update(change)
            self.assertFalse(p.observe()['safe'])

    def test_passed_is_only_a_job_fact(self):
        p = Fixture()
        p.job['conclusion'] = p.run['conclusion'] = 'success'
        p.job['steps'][1].update(conclusion='success')
        result = p.observe()
        self.assertEqual(result['ci'], 'passed')
        self.assertIn('仍需核对', result['reason'])
        self.assertFalse({'approved', 'merge', 'can_merge'} & result.keys())

    def test_merged_requires_original_parents_tree_and_main_inclusion(self):
        p = Fixture()
        pin = p.merged()
        self.assertEqual(p.observe(pin)['match'], 'same')
        p.extra[REFS + 'main'] = [ref('main', NEXT)]
        p.extra[REFS + BRANCH] = [ref(BRANCH + '-suffix', NEXT)]
        result = p.observe(pin)
        self.assertEqual((result['state'], result['match'], result['safe']), ('merged', 'same', False))
        self.assertIn('已继续推进', result['reason'])
        self.assertIn('已删除', result['reason'])
        self.assertEqual((pin['candidate'], pin['base'], pin['source']), (M, B, H))
        self.assertFalse(any('/pulls?' in path or '/actions/' in path for path in p.calls))
        p.extra[REFS + BRANCH] = [ref(BRANCH, NEXT)]
        self.assertIn('源分支已另有变化', p.observe(pin)['reason'])
        for field, bad in (('base', NEXT), ('common', B), ('behind_by', False), ('ahead_by', 0), ('status', 'behind')):
            p = Fixture()
            pin = p.merged()
            p.extra[REFS + 'main'] = [ref('main', NEXT)]
            p.history[field] = bad
            self.assertEqual(p.observe(pin)['match'], 'unknown')

    def test_different_merge_squash_and_missing_evidence_are_not_success(self):
        for field, value, expected in (
                ('parents', [NEXT, H], 'different'), ('parents', [H, B], 'different'),
                ('tree', NEXT, 'different'), ('parents', [B], 'unknown'),
                ('parents', {'a': B, 'b': H}, 'unknown'), ('parents', [B, H, NEXT], 'unknown')):
            p = Fixture()
            pin = p.merged()
            p.actual[field] = value
            result = p.observe(pin)
            self.assertEqual((result['state'], result['match']), ('merged', expected))
        p = Fixture()
        pin = p.merged()
        self.assertEqual(p.observe()['match'], 'unknown')
        p.extra['/git/commits/' + MERGE] = Unavailable('network')
        result = p.observe(pin)
        self.assertEqual((result['state'], result['match']), ('merged', 'unknown'))
        self.assertIn('补查', result['reason'])
        p.extra['/git/commits/' + MERGE] = Unavailable('exit_unknown')
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            p.observe(pin)

    def test_unavailable_source_branch_does_not_disprove_history(self):
        p = Fixture()
        pin = p.merged()
        p.extra[REFS + BRANCH] = Unavailable('access')
        result = p.observe(pin)
        self.assertEqual((result['state'], result['match']), ('merged', 'same'))
        self.assertIn('源分支状态无法核实', result['reason'])
        p.actual['parents'] = [B, NEXT]
        self.assertEqual(p.observe(pin)['match'], 'different')
        p.extra[REFS + BRANCH] = Unavailable('rate_limit')
        with self.assertRaisesRegex(Unavailable, 'rate_limit'):
            p.observe(pin)

    def test_auth_local_timeout_and_incomplete_review_page(self):
        p = Fixture()
        for kind, state, reason in (('auth', 'failed', 'login'), ('github', 'timeout', 'timeout'),
                                    ('git', 'timeout', 'git_failed')):
            failure = SimpleNamespace(outcome=state, stderr=b'')
            self.assertEqual(p._read_error(kind, failure), reason)
        p.reviews *= 100
        with self.assertRaisesRegex(Unavailable, 'incomplete'):
            p.observe()

    def test_transport_retries_only_known_transient_reads(self):
        reader = WatchReader(SimpleNamespace(check=lambda _: None, root='.'), lambda: True)
        for err, expected in ((b'dial tcp: no such host', 'network'), (b'HTTP 502', 'network'),
                              (b'HTTP 401', 'login'), (b'HTTP 404', 'access'), (b'HTTP 403', 'access'),
                              (b'HTTP 403 API rate limit', 'rate_limit'), (b'HTTP 429', 'rate_limit'),
                              (b'HTTP 422 dial tcp', 'check_unknown'), (b'bad jq', 'check_unknown'),
                              (b'error connecting to api.github.com: x509: expired', 'check_unknown')):
            failure = SimpleNamespace(exit_evidence='confirmed', outcome='failed', returncode=1, stderr=err)
            with patch.dict(os.environ, ProgramFiles='.', SYSTEMROOT='.'), \
                    patch.object(Path, 'is_file', return_value=True), \
                    patch.object(ManagedProcess, 'run', return_value=failure), \
                    self.assertRaisesRegex(Unavailable, '^' + expected + '$'):
                reader._run('github', [])
