"""R7. Read selected GitHub facts for the local panel, never an approval or a write plan."""
from datetime import datetime
import re
import time
from urllib.parse import quote

from workbench.delivery.local_guard import check_text
from workbench.delivery.reader import BRANCH, LIMIT_SECONDS, SHA, Reader, Unavailable, require

WORKFLOW = '.github/workflows/offline-ci.yml'
# Git object of the reviewed definition at 803c9e6. A new definition needs review.
WORKFLOW_BLOB = '4ac7de190c4306eb30dc98b2099dff342966071d'
PR = ('{number,state,draft,merged,mergeable,mergeable_state,merge_commit_sha,author:.user.id,'
      'head:.head.ref,base:.base.ref,sha:.head.sha,base_sha:.base.sha,'
      'source:.head.repo.id,target:.base.repo.id}')
# jq map also iterates objects. A malformed object must not become an empty list.
PULLS = 'if type == "array" then map({number,state}) else false end'
COMMIT = ('{sha,parents:(.parents | if type == "array" then map(.sha) else false end),'
          'tree:.tree.sha}')
RUNS = ('{total_count,runs:(.workflow_runs | if type == "array" then map('
        '{id,run_number,run_attempt,workflow_id,path,event,status,conclusion,head_sha,head_branch,'
        'repo:.repository.id,source:.head_repository.id,prs:(.pull_requests | if type == "array" '
        'then map({number,head:.head.sha,base:.base.sha}) else false end)}) else false end)}')
JOBS = ('{total_count,jobs:(.jobs | if type == "array" then '
        'map({name,run_id,run_attempt,head_sha,status,conclusion}) else false end)}')
REVIEWS = 'if type == "array" then map({id,state,commit_id,reviewer:.user.id}) else false end'
PENDING = {'queued': '排队中', 'in_progress': '执行中', 'pending': '等待调度',
           'requested': '已请求，等待开始', 'waiting': '等待中'}
CONCLUSIONS = {'failure': '失败', 'cancelled': '已取消', 'skipped': '已跳过', 'neutral': '中立',
               'timed_out': '超时', 'action_required': '需人工处理', 'stale': '已过期',
               'startup_failure': '启动失败'}


def _id(value):
    require(type(value) is int and 0 < value < 2**53, 'check_unknown')
    return value


def _sha(value):
    require(isinstance(value, str) and re.fullmatch(SHA, value), 'check_unknown')
    return value


def _row(label, state, detail):
    return dict(label=label, state=state, detail=detail)


def _complete(data, key):
    items = data[key]
    require(type(items) is list and type(data['total_count']) is int
            and len(items) == data['total_count'] <= 100, 'incomplete')
    return items


def _conclusion(value, subject='运行'):
    if value['status'] in PENDING:
        return 'wait', subject + PENDING[value['status']] + '，请稍后重新核对。'
    if value['status'] != 'completed':
        return 'unknown', '状态无法识别。'
    result = value['conclusion']
    if result in CONCLUSIONS:
        return 'block', subject + CONCLUSIONS[result] + '。请查看本次运行。'
    if result != 'success':
        return 'unknown', '结论无法识别。'
    return 'ok', subject + '成功。'


def _review_facts(pr, reviews):
    # The API orders reviews chronologically. Comments do not revoke an approval.
    require(isinstance(reviews, list) and len(reviews) < 100, 'incomplete')
    latest = {}
    dismissed = False
    for review in reviews:
        state = review['state']
        if state in ('COMMENTED', 'PENDING'):
            continue
        require(state in ('APPROVED', 'CHANGES_REQUESTED', 'DISMISSED'), 'check_unknown')
        dismissed |= state == 'DISMISSED'
        latest[_id(review['reviewer'])] = (state, _sha(review['commit_id']))
    if any(state == 'CHANGES_REQUESTED' for state, _ in latest.values()):
        return 'block', '存在要求修改的评审，请先处理并重新检视。'
    if any(who != pr['author'] and value == ('APPROVED', pr['sha']) for who, value in latest.items()):
        return 'unknown', '当前源版本有其他账号批准。尚不能核实实际作者、目标基线和完整检视范围。'
    if dismissed:
        return 'block', '有评审已撤销，未找到当前源版本的其他账号批准。'
    if latest:
        return 'block', '批准仅来自 PR 作者或对应旧版本，请重新检视。'
    return 'unknown', '未见 GitHub 有效批准记录。请核对项目的独立检视证据。'


class MergeCheck(Reader):
    """Server-selected branch and endpoints only. Do not publish to the conversation card."""

    def _get(self, suffix, fields):
        return self._api('repos/' + self.target.repo + suffix, fields)

    def _identity(self):
        self._check_login()
        account = self._api('user', '{id,login}')
        repo = self._get('', '{id,full_name,visibility}')
        require(account['login'] == self.target.account and repo['full_name'] == self.target.repo, 'origin')
        return _id(account['id']), _id(repo['id']), repo.get('visibility')

    def _find(self, branch):
        head = quote(self.target.repo.split('/')[0] + ':' + branch, safe='')
        query = '/pulls?state=all&base=main&per_page=100&head=' + head
        entries = self._get(query, PULLS)
        require(isinstance(entries, list) and len(entries) < 100, 'check_unknown')
        require(all(item['state'] in ('open', 'closed') for item in entries), 'check_unknown')
        opened = [item for item in entries if item['state'] == 'open']
        choices = opened or entries
        if not choices:
            return None
        if len(choices) > 1:
            return 'ambiguous'
        return _id(choices[0]['number']), choices[0]['state']

    def _pull(self, number, branch, repo_id):
        pr = self._get(f'/pulls/{number}', PR)
        require(_id(pr['number']) == number and _id(pr['source']) == _id(pr['target']) == repo_id
                and pr['head'] == branch and pr['base'] == 'main'
                and pr['state'] in ('open', 'closed') and type(pr['draft']) is bool
                and type(pr['merged']) is bool and (not pr['merged'] or pr['state'] == 'closed')
                and (pr['mergeable'] is None or type(pr['mergeable']) is bool), 'check_unknown')
        _sha(pr['sha'])
        _sha(pr['base_sha'])
        _id(pr['author'])
        if pr['merge_commit_sha'] is not None:
            _sha(pr['merge_commit_sha'])
        return pr

    def _read_commit(self, sha):
        commit = self._get('/git/commits/' + sha, COMMIT)
        parents = commit['parents']
        require(commit['sha'] == sha and isinstance(parents, list), 'check_unknown')
        return [_sha(parent) for parent in parents], _sha(commit['tree'])

    def _candidate(self, pr):
        if pr['mergeable'] is False:
            return 'block', 'GitHub 报告合并冲突，请先处理。'
        if pr['mergeable'] is None or not pr['merge_commit_sha']:
            return 'wait', 'GitHub 正在计算或尚未提供预合并版本，请稍后重新核对。'
        parents, tree = self._read_commit(pr['merge_commit_sha'])
        if parents != [pr['base_sha'], pr['sha']]:
            return 'block', '预合并提交的父版本与当前 main、源版本不一致。'
        self._candidate_tree = tree
        return 'ok', '未见冲突，预合并提交的两个父版本与当前组合一致。'

    def _run_list(self, pr, workflow_id):
        query = ('/actions/workflows/offline-ci.yml/runs?event=pull_request&per_page=100&head_sha='
                 + pr['sha'])
        candidates = []
        for run in _complete(self._get(query, RUNS), 'runs'):
            require(_id(run['workflow_id']) == workflow_id and run['path'] == WORKFLOW
                    and run['event'] == 'pull_request' and run['head_sha'] == pr['sha']
                    and _id(run['repo']) == pr['target'], 'check_unknown')
            # One SHA may appear in several PRs. Ignore only definite non-matches.
            # Missing association and older bases must not resurrect an older success.
            peers = run['prs']
            require(isinstance(peers, list), 'check_unknown')
            if peers and pr['number'] not in {_id(p['number']) for p in peers}:
                continue
            if not peers:
                branch = run['head_branch']
                other_branch = isinstance(branch, str) and re.fullmatch(BRANCH, branch) and branch != pr['head']
                if _id(run['source']) != pr['source'] or other_branch:
                    continue
            candidates.append(run)
        return sorted(candidates, key=lambda r: _id(r['run_number']), reverse=True)

    def _workflow_id(self):
        workflow = self._get('/actions/workflows/offline-ci.yml', '{id,path,state}')
        require(workflow['path'] == WORKFLOW and workflow['state'] == 'active', 'check_unknown')
        return _id(workflow['id'])

    def _latest(self, pr, runs):
        require(len({r['run_number'] for r in runs}) == len({_id(r['id']) for r in runs}) == len(runs),
                'check_unknown')
        run = runs[0]
        require(_id(run['source']) == pr['source'] and run['head_branch'] == pr['head'], 'check_unknown')
        peers = run['prs']
        require(len(peers) <= 1, 'multiple_prs')
        require(not peers or peers[0]['head'] == pr['sha'], 'check_unknown')
        return run['id'], _id(run['run_attempt']), _sha(peers[0]['base']) if peers else None

    def _windows_job(self, pr, rid, attempt, fields=JOBS):
        path = f'/actions/runs/{rid}/attempts/{attempt}/jobs?per_page=100'
        jobs = _complete(self._get(path, fields), 'jobs')
        matches = [job for job in jobs if job['name'] == 'offline-windows']
        require(len(matches) == 1, 'check_unknown')
        job = matches[0]
        require(_id(job['run_id']) == rid and _id(job['run_attempt']) == attempt
                and job['head_sha'] == pr['sha'], 'check_unknown')
        return job

    def _windows(self, pr):
        workflow_id = self._workflow_id()
        runs = self._run_list(pr, workflow_id)
        if not runs:
            return [_row('Windows CI', 'wait', '未查到当前源版本的 PR 运行，请查看 Actions。')], None
        run = runs[0]
        rid, attempt, base = self._latest(pr, runs)
        label = f"Windows CI · 运行 {run['run_number']} · 第 {attempt} 次"
        state, detail = _conclusion(run)
        bound = base == pr['base_sha']
        if base and not bound:
            # An older target identifies the run, not a test of the current combination.
            detail = (f'该次运行关联的 main 为 {base}，当前为 {pr["base_sha"]}。'
                      + detail + '目标不同，不能沿用。请核对当前组合的新运行。')
            state = 'block'
        elif state == 'ok':
            # A cancelled run may never have created a job.
            job = self._windows_job(pr, rid, attempt)
            state, task = _conclusion(job, 'offline-windows 作业')
            detail += task
        if not base:
            detail = '同源提交的候选运行，缺少 PR 关联。' + detail
            state = 'unknown'
        rows = [_row(label, state, detail)]
        if bound and state == 'ok':
            rows.append(self._read_facts('工作流定义', self._definition, pr))
        if self._run_list(pr, workflow_id) != runs:
            return [_row('Windows CI', 'wait', '运行或重跑批次已变化，请重新核对。')], None
        return rows, rid if bound else None

    def _definition(self, pr):
        if not pr['merge_commit_sha'] or pr['mergeable'] is not True:
            return 'unknown', '预合并版本尚不确定。'
        for ref in (pr['base_sha'], pr['merge_commit_sha']):
            meta = self._get('/contents/' + WORKFLOW + '?ref=' + ref, '{sha,path,type}')
            if meta != dict(sha=WORKFLOW_BLOB, path=WORKFLOW, type='file'):
                return 'block', '工作流与已审定义不同，请先检视变更。'
        return 'ok', '目标和预合并版本的工作流文件均匹配已审定义。'

    def _reviews(self, pr):
        return _review_facts(pr, self._get(f"/pulls/{pr['number']}/reviews?per_page=100", REVIEWS))

    def _read_facts(self, label, observe, pr, *, multi=False):
        try:
            value = observe(pr)
            return value if multi else _row(label, *value)
        except Unavailable as exc:
            if str(exc) in ('exit_unknown', 'not_started', 'expired', 'root', 'login'):
                raise
            reason = {'access': '无权访问或资源不存在。', 'incomplete': '分页或数量不完整。',
                      'multiple_prs': '运行关联多份 PR，无法唯一对应。',
                      'network': '读取失败。', 'timeout': '读取超时。'}.get(str(exc), '证据不完整。')
        except (ValueError, TypeError, KeyError, AttributeError):
            reason = '记录格式无法核实。'
        row = _row(label, 'unknown', reason + '请在 GitHub 核对。')
        return ([row], None) if multi else row

    def _open_rows(self, pr, result):
        rows = result['rows']
        if pr['draft']:
            rows.append(_row('PR 状态', 'block', '仍为草稿，请先完成准备。'))
        rows.append(self._read_facts('冲突与版本', self._candidate, pr))
        if pr['mergeable_state'] in ('blocked', 'behind', 'dirty', 'unstable', 'draft'):
            rows.append(_row('平台状态', 'block', '分支落后、检查异常或平台有限制，请查看 PR。'))
        facts, result['run_id'] = self._read_facts('Windows CI', self._windows, pr, multi=True)
        rows.extend(facts)
        rows.append(_row('实测版本', 'unknown', '作业元数据不能独立证明实际检出了当前预合并版本。'))
        # Read reviews after the longer CI queries, including withdrawals during that time.
        rows.append(self._read_facts('独立检视', self._reviews, pr))
        rows.append(_row('合入限制', 'unknown', '无法保证写入时目标和批准仍有效。工作台仅检查，不执行合入。'))

    def inspect(self):
        # Retain a separate host-only reference for eventual follow-up by number.
        # Clear both first, even if a later inspection fails before reading the PR.
        self.watch_pin = self._candidate_tree = None
        try:
            branch, head = self._registered_head()
            require(branch.lower() != 'main', 'branch')
            check_text('\n'.join([self.target.account, self.target.repo, branch]).encode())
            self._origin()
            identity = self._identity()
            selection = self._find(branch)
            result = dict(repo=self.target.repo, branch=branch, head=head, rows=[], state='none')
            if selection == 'ambiguous':
                result['state'] = 'ambiguous'
            elif selection:
                number, listed_state = selection
                pr = self._pull(number, branch, identity[1])
                require(pr['state'] == listed_state, 'check_changed')
                result.update(number=number, source=pr['sha'], base=pr['base_sha'],
                              state='merged' if pr['merged'] else pr['state'])
                if head != pr['sha']:
                    result['rows'].append(_row('本地分支', 'block', '本地 HEAD 与 PR 源版本不同，仅展示远端事实。'))
                if pr['state'] == 'open':
                    result['candidate'] = pr['merge_commit_sha']
                    self.deadline = time.monotonic() + LIMIT_SECONDS
                    self._open_rows(pr, result)
            self.deadline = time.monotonic() + LIMIT_SECONDS
            if result.get('number'):
                require(self._pull(number, branch, identity[1]) == pr, 'check_changed')
            require(self._find(branch) == selection and self._identity() == identity, 'check_changed')
            self._origin()
            require(self._registered_head() == (branch, head) and self.valid(), 'check_changed')
            result['checked_at'] = datetime.now().astimezone().isoformat(timespec='seconds')
            if result.get('number') and identity[2] in ('public', 'private', 'internal'):
                self.watch_pin = dict(account_id=identity[0], repo_id=identity[1], visibility=identity[2],
                                      number=number, branch=branch, head=head, source=pr['sha'],
                                      base=pr['base_sha'], candidate=result.get('candidate'),
                                      tree=self._candidate_tree)
            return result
        except (ValueError, KeyError, TypeError, AttributeError):
            raise Unavailable('check_unknown') from None
