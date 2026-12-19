"""B1 host-only readings. No logs, remote text, approvals or write authority."""
import hashlib
import json
import re
import time
from urllib.parse import quote

from .local_guard import check_text
from .merge_check import CONCLUSIONS, PENDING, REVIEWS, MergeCheck, _id, _sha
from .reader import LIMIT_SECONDS, Unavailable, require

# Project only a fixed test identifier. Never return step text to a repair task.
WATCH_JOBS = (
    '{total_count,jobs:(.jobs | if type == "array" then '
    'map({id,name,run_id,run_attempt,head_sha,status,conclusion,steps:(.steps | '
    'if type == "array" then map({number,status,conclusion,check:('
    'if .name == "Run fixed offline checks and build the synthetic demo" then "offline" '
    'elif .name == "Run document QA offline contracts" then "docs" else null end)}) '
    'else false end)}) else false end)}')
# REST does not establish absence from the merge queue. Bind both live refs
# and the PR to this same, fixed GraphQL query. All arguments are variables.
RISKS = """query Watch($owner:String!, $name:String!, $number:Int!, $source:String!) {
  viewer { databaseId }
  repository(owner:$owner, name:$name) {
    databaseId
    main:ref(qualifiedName:"refs/heads/main") { target { oid } }
    source:ref(qualifiedName:$source) { target { oid } }
    pullRequest(number:$number) {
      number state headRefOid baseRefOid isInMergeQueue
      autoMergeRequest { __typename }
      mergeQueueEntry { __typename }
    }
  }
}"""
REFS = 'if type == "array" then map({ref,sha:.object.sha,type:.object.type}) else false end'
COMPARE = '{base:.base_commit.sha,common:.merge_base_commit.sha,status,behind_by,ahead_by}'


def _reviews(items):
    require(isinstance(items, list) and len(items) < 100, 'incomplete')
    latest = {}
    evidence = []
    for item in items:
        state, who = item['state'], _id(item['reviewer'])
        require(state in ('COMMENTED', 'PENDING', 'APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'),
                'check_unknown')
        evidence.append((_id(item['id']), state, who, _sha(item['commit_id'])))
        if state not in ('COMMENTED', 'PENDING'):
            latest[who] = state
    require(len({row[0] for row in evidence}) == len(items), 'check_unknown')
    fingerprint = hashlib.sha256(json.dumps(evidence).encode()).hexdigest()
    return fingerprint, any(value in ('CHANGES_REQUESTED', 'DISMISSED') for value in latest.values())


def _failure_step(steps):
    require(isinstance(steps, list) and len({_id(s['number']) for s in steps}) == len(steps),
            'check_unknown')
    failed = [s['check'] for s in steps if s['conclusion'] == 'failure']
    if (len(failed) == 1 and failed[0] in ('offline', 'docs')
            and sum(s['check'] == failed[0] for s in steps) == 1
            and all(s['status'] == 'completed' and s['conclusion'] in ('success', 'failure', 'skipped')
                    for s in steps)):
        return failed[0]
    return None


class WatchReader(MergeCheck):
    """Read the current branch once for discovery, then only the original PR number."""

    def _read_error(self, kind, result):
        # Only positively identified temporary remote failures may be retried.
        if kind == 'git':
            return 'git_failed'
        if result.outcome == 'timeout':
            return 'timeout'
        error = result.stderr.lower()
        if b'http 401' in error:
            return 'login'
        if b'http 429' in error or b'rate limit' in error:
            return 'rate_limit'
        if b'http 403' in error or b'http 404' in error:
            return 'access'
        status = re.search(rb'\bhttp (\d{3})\b', error)
        if status:
            return 'network' if status[1] in (b'408', b'500', b'502', b'503', b'504') else 'check_unknown'
        if b'x509:' in error:
            return 'check_unknown'
        if any(text in error for text in (
                b'dial tcp', b'no such host', b'error connecting to api.github.com',
                b'connection reset', b'connection refused', b'i/o timeout', b'tls handshake timeout')):
            return 'network'
        return 'login' if kind == 'auth' else 'check_unknown'

    def _unscheduled(self, result):
        owner, repo = self.target.repo.split('/')
        value = json.loads(self._run('github', [
            'api', '--hostname', 'github.com', 'graphql', '-f', 'query=' + RISKS,
            '-f', 'owner=' + owner, '-f', 'name=' + repo, '-F', 'number=' + str(result['number']),
            '-f', 'source=refs/heads/' + result['branch']]))
        require('errors' not in value, 'check_unknown')
        data = value['data']
        target = data['repository']
        pr = target['pullRequest']
        require(_id(data['viewer']['databaseId']) == result['account_id']
                and _id(target['databaseId']) == result['repo_id']
                and _id(pr['number']) == result['number'] and pr['state'] == 'OPEN'
                and target['main']['target']['oid'] == pr['baseRefOid'] == result['base']
                and target['source']['target']['oid'] == pr['headRefOid'] == result['source'],
                'check_changed')
        return (pr['isInMergeQueue'] is False and pr['mergeQueueEntry'] is None
                and pr['autoMergeRequest'] is None)

    def _ci(self, pr, runs, result):
        if not runs:
            return 'wait', '未见当前版本的 Windows 检查，等待新运行。'
        run = runs[0]
        rid, attempt, base = self._latest(pr, runs)
        if not base:
            return 'unknown', '缺少原 PR 关联，请核对最新运行。'
        if base != pr['base_sha']:
            return 'wait', '最新运行对应其他目标，等待当前组合的新检查。'
        result.update(run_id=rid, attempt=attempt)
        if run['status'] in PENDING:
            require(run['conclusion'] is None, 'check_unknown')
            return 'wait', 'Windows 检查' + PENDING[run['status']] + '。'
        conclusion = run['conclusion']
        require(run['status'] == 'completed', 'check_unknown')
        if conclusion not in ('success', 'failure'):
            require(conclusion in CONCLUSIONS, 'check_unknown')
            return 'blocked', '本次运行' + CONCLUSIONS[conclusion] + '，请核对 Actions。'
        job = self._windows_job(pr, rid, attempt, WATCH_JOBS)
        require(job['status'] == 'completed' and job['conclusion'] == conclusion, 'check_unknown')
        result['job_id'] = _id(job['id'])
        if conclusion == 'success':
            return 'passed', 'Windows 作业成功。实际检出版本与独立检视仍需核对。'
        step = _failure_step(job['steps'])
        if not step:
            return 'blocked', '无法定位到唯一允许复现的失败检查，请查看 Windows 作业。'
        result['failure_step'] = step
        return 'failed', '已定位 Windows 检查失败。实际检出版本未知，需要在当前试合版本复现。'

    def _open(self, pr, result):
        if pr['draft'] or pr['mergeable'] is False or pr['mergeable_state'] in ('dirty', 'behind', 'draft'):
            result.update(ci='blocked', reason='原 PR 仍为草稿、存在冲突或分支落后，请在 GitHub 核对。')
            return
        if pr['mergeable'] is None or not pr['merge_commit_sha']:
            result.update(ci='wait', computing=True, reason='GitHub 尚未提供可核实的试合版本。')
            return
        parents, tree = self._read_commit(pr['merge_commit_sha'])
        if parents != [pr['base_sha'], pr['sha']]:
            result.update(ci='blocked', reason='试合提交的双亲与当前目标、源版本不一致。')
            return
        result.update(candidate=pr['merge_commit_sha'], tree=tree)
        state, detail = self._definition(pr)
        if state != 'ok':
            result.update(ci='blocked', reason=detail)
            return
        workflow_id = self._workflow_id()
        runs = self._run_list(pr, workflow_id)
        result['ci'], result['reason'] = self._ci(pr, runs, result)
        if result['ci'] in ('blocked', 'unknown'):
            return
        if self._run_list(pr, workflow_id) != runs:
            result.update(ci='wait', reason='运行或重跑批次变化，请重新核对。',
                          run_id=None, attempt=None, job_id=None, failure_step=None)
        items = self._get(f"/pulls/{pr['number']}/reviews?per_page=100", REVIEWS)
        result['review'], objection = _reviews(items)
        if objection:
            result['reason'] = '评审要求修改或已撤销，请先核对。'
        elif pr['mergeable_state'] not in ('clean', 'unstable', 'has_hooks'):
            result['reason'] = 'GitHub 平台限制尚不明确，请先核对原 PR。'
        elif not self._unscheduled(result):
            result['reason'] = '可能已安排自动合入或进入合入队列，请先核对原 PR。'
        else:
            result['safe'] = True

    def _ref(self, branch):
        items = self._get('/git/matching-refs/heads/' + quote(branch, safe='/'), REFS)
        name = 'refs/heads/' + branch
        require(isinstance(items, list) and len(items) < 100
                and all(item['ref'].startswith(name) for item in items), 'check_unknown')
        refs = [item for item in items if item['ref'] == name]
        if not refs:
            return None
        require(len(refs) == 1 and refs[0]['type'] == 'commit', 'check_unknown')
        return _sha(refs[0]['sha'])

    def _match(self, merge, pin, result):
        if not pin or not pin['candidate'] or not pin['tree']:
            return 'unknown', '缺少合入前的试合快照。'
        if not merge:
            return 'unknown', '缺少实际合并提交。'
        parents, tree = self._read_commit(merge)
        if len(parents) != 2:
            return 'unknown', '合并提交缺少普通合并的两个父版本，需补查压缩或变基等情况。'
        if parents[0] != pin['base']:
            return 'different', '合入时 main 的版本与原快照不同。'
        if result['source'] != pin['source'] or parents[1] != pin['source']:
            return 'different', '合入时源分支的版本与原快照不同。'
        if tree != pin['tree']:
            return 'different', '合并后的文件树与原试合版本不同。'
        main = self._ref('main')
        require(main, 'check_unknown')
        if main != merge:
            history = self._get('/compare/' + merge + '...' + main + '?per_page=1', COMPARE)
            require(history['base'] == merge and history['common'] == merge and history['status'] == 'ahead'
                    and type(history['behind_by']) is int and history['behind_by'] == 0
                    and type(history['ahead_by']) is int and history['ahead_by'] > 0, 'check_unknown')
            return 'same', '双亲与文件树一致。main 包含该合并提交且已继续推进。'
        return 'same', '双亲与文件树一致。该合并提交为当前 main。'

    def _merged(self, pr, pin, result):
        result['reason'] = '已合入。'
        try:
            result['match'], detail = self._match(pr['merge_commit_sha'], pin, result)
            result['reason'] += detail
            source = self._ref(result['branch'])
            if not source:
                result['reason'] += '未找到原开发分支，可能已删除。'
            elif source != result['source']:
                result['reason'] += '源分支已另有变化。'
        except (Unavailable, KeyError, TypeError, ValueError, AttributeError) as exc:
            if isinstance(exc, Unavailable) and str(exc) in ('login', 'root', 'expired', 'exit_unknown', 'not_started', 'rate_limit'):
                raise
            # A missing secondary fact must not erase the observed PR outcome.
            result['reason'] += ('合并历史或版本无法核实，请按原编号补查。' if result['match'] == 'unknown'
                                 else '当前源分支状态无法核实。')

    def observe(self, pin=None):
        try:
            branch, head = self._registered_head()
            require(branch.lower() != 'main' and '..' not in branch, 'branch')
            check_text('\n'.join([self.target.account, self.target.repo, branch]).encode())
            self._origin()
            identity = self._identity()
            account_id, repo_id, visibility = identity
            require(visibility in ('public', 'private', 'internal'), 'check_unknown')
            if pin is not None:
                require(pin['branch'] == branch and identity == (
                    _id(pin['account_id']), _id(pin['repo_id']), pin['visibility']), 'check_changed')
                number = _id(pin['number'])
            else:
                selection = self._find(branch)
                require(selection is not None, 'no_pr')
                require(selection != 'ambiguous', 'ambiguous')
                number, listed = selection
            pr = self._pull(number, branch, repo_id)
            require(pin is not None or pr['state'] == listed, 'check_changed')
            result = dict(account_id=account_id, repo_id=repo_id, visibility=visibility,
                          number=number, branch=branch, head=head, source=pr['sha'], base=pr['base_sha'],
                          candidate=None, tree=None, state='merged' if pr['merged'] else pr['state'],
                          ci='unknown', run_id=None, attempt=None, job_id=None, failure_step=None,
                          reason='原 PR 已关闭，未合入。', safe=False, review='', match='unknown')
            self.deadline = time.monotonic() + LIMIT_SECONDS
            if pr['merged']:
                self._merged(pr, pin, result)
            elif pr['state'] == 'open':
                self._open(pr, result)
            self.deadline = time.monotonic() + LIMIT_SECONDS
            require(self._pull(number, branch, repo_id) == pr, 'check_changed')
            if pin is None:
                require(self._find(branch) == selection, 'check_changed')
            require(self._identity() == identity, 'check_changed')
            self._origin()
            require(self._registered_head() == (branch, head) and self.valid(), 'check_changed')
            return result
        except (KeyError, TypeError, ValueError, AttributeError):
            raise Unavailable('check_unknown') from None
