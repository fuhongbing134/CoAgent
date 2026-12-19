"""User-confirmed, one-ref fast-forward push or one same-repository PR."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile
import time

from workbench.execution.managed_process import ManagedProcess
from . import remote_auth, remote_history
from .local import check_index
from .local_guard import Git, check_text, run_checked
from .reader import BRANCH, CAPTURE_BYTES, Reader, SHA, Unavailable, _environment, require

ERRORS = {
    'remote': '无法核实 GitHub 身份、仓库、源分支或唯一的同仓 PR。请核对登录、网络和 PR 的目标。',
    'history': '无法完整核对快进历史。请检查远端基线是否已在本地、分支是否分叉或含合并提交。',
    'remote_branch': '创建 PR 前，远端同名开发分支必须与当前提交一致。不会自动推送。',
    'up_to_date': '远端同名开发分支已是这个版本，无需推送。',
    'pr_text': '请填写不超过 180 字的单行标题，正文最多 8000 字。',
    'pr_exists': '已有匹配的开放 PR，请查看原 PR。',
    'remote_access': '当前 GitHub 账号没有向该仓库推送的权限。',
    'remote_denied': '本次未创建 PR。请检查身份、权限和源分支，再重新预览。',
    'push_denied': '本次未推送。请检查远端分支、权限和保护规则，再重新预览。',
    'remote_pending': '远端可能已生效，PR 可能已经公开。请核对实际版本，切勿重发。',
}


def _branch(value):
    require(isinstance(value, str) and re.fullmatch(BRANCH, value) and value.lower() != 'main'
            and '..' not in value and all(p and not p.startswith('.') and not p.endswith(('.', '.lock'))
                                         for p in value.split('/')), 'branch')
    check_text(value.encode())


def _command(target, branch, state, mode):
    gh = Path(os.environ['ProgramFiles']) / 'GitHub CLI/gh.exe'
    require(gh.is_file(), 'gh_missing')
    return [sys.executable, '-I', '-S', '-B', str(Path(remote_auth.__file__).resolve()),
            str(gh), target.account, target.repo, branch, remote_auth.digest(state), mode]


def _request(git, branch, *, state=None, text=None):
    # Only this installed helper sees the real credential, via a private pipe.
    try:
        command = _command(git.target, branch, state, 'observe' if text is None else 'pr')
        env = _environment(Path(sys.executable))
        payload = b'' if text is None else json.dumps(text).encode()
    except (Unavailable, OSError, KeyError, ValueError, TypeError, RuntimeError):
        if text is not None:
            raise Unavailable('remote_denied') from None
        raise
    result = run_checked(
        ManagedProcess(), command, git.check, denied='remote_denied' if text is not None else None,
        cwd=Path(sys.executable).parent, env=env, input=payload,
        timeout=min(12, max(0, git.deadline - time.monotonic())), cleanup_timeout=3,
        stop_requested=lambda: not git.current(), capture_limit=4096)
    require(result.exit_evidence == 'confirmed', 'exit_unknown')
    if (text is not None and result.outcome == 'failed' and result.returncode == remote_auth.DENIED_EXIT
            and result.error_type is None and result.stdout == remote_auth.DENIED_RECEIPT):
        raise Unavailable('remote_denied')
    require(result.outcome != 'timeout', 'timeout')
    require(result.outcome == 'completed' and result.returncode == 0, 'remote')
    return json.loads(result.stdout)


def _observe(git, branch):
    check_text((git.target.account + '\n' + git.target.repo).encode())
    Reader(git.target, git.current)._check_login()
    state = _request(git, branch)
    git.check()
    return state


@contextmanager
def _transport(git, head):
    # A separate bare Git directory avoids reading mutable repository config,
    # tags and hooks during transport. Only the object store is shared for reads.
    with tempfile.TemporaryDirectory() as home:
        meta = Path(home) / 'transport.git'
        (meta / 'objects/info').mkdir(parents=True)
        (meta / 'refs').mkdir()
        (meta / 'HEAD').write_bytes((head + '\n').encode())
        (meta / 'objects/info/alternates').write_bytes(((git.meta / 'objects').as_posix() + '\n').encode())
        yield meta, dict(HOME=home, USERPROFILE=home)


def _push_rejected(output, url, spec):
    # Only a single, explicit porcelain refusal of this exact refspec is proof.
    # In particular, [remote failure] and a missing status are inconclusive.
    rows = output.replace(b'\r\n', b'\n').split(b'\n')
    if rows[-1] == b'':
        rows.pop()
    if len(rows) == 3 and rows[0] == b'To ' + url.encode() and rows[2] == b'Done':
        rows = rows[1:2]
    if len(rows) != 1:
        return False
    fields = rows[0].split(b'\t')
    return (len(fields) == 3 and fields[:2] == [b'!', spec.encode()] and fields[2] in {
        b'[rejected] (stale info)', b'[rejected] (non-fast-forward)', b'[rejected] (fetch first)',
        b'[remote rejected] (protected branch hook declined)', b'[remote rejected] (pre-receive hook declined)',
        b'[remote rejected] (push declined due to repository rule violations)'})


def _push(git, branch, head, state):
    ref = 'refs/heads/' + branch
    spec = head + '^{commit}:' + ref
    url = 'https://github.com/' + git.target.repo + '.git'
    # The explicit old-value lease is only a compare-and-swap. The exact
    # single-parent chain was independently verified before dispatch.
    dispatched = False
    try:
        command = _command(git.target, branch, state, 'git')
        # Git interprets ! as a POSIX shell snippet. Quote every argument,
        # including fixed paths with spaces. Never interpolate PR text.
        helper = '!' + shlex.join([arg.replace('\\', '/') for arg in command])
        with _transport(git, head) as (meta, env):
            args = ['--no-optional-locks', '--git-dir=' + str(meta), '-c', 'core.bare=true',
                    '-c', 'http.sslBackend=schannel', '-c', 'http.followRedirects=false',
                    '-c', 'credential.helper=', '-c', 'credential.helper=' + helper,
                    '-c', 'credential.useHttpPath=true', '-c', 'push.followTags=false',
                    'push', '--porcelain', '--no-recurse-submodules',
                    '--force-with-lease=' + ref + ':' + (state['old'] or ''), url, spec]
            dispatched = True
            output = git._invoke(args, meta, env=env, reject=lambda raw: _push_rejected(raw, url, spec))
    except (Unavailable, OSError, KeyError, TypeError, ValueError, RuntimeError):
        if not dispatched:
            raise Unavailable('push_denied') from None
        raise
    rows = [row for row in output.decode().splitlines() if '\t' in row]
    flag = ' ' if state['old'] else '*'
    require(len(rows) == 1 and rows[0].startswith(flag + '\t' + spec + '\t'), 'remote_pending')


def _url(target, pr):
    return f"https://github.com/{target.repo}/pull/{pr['number']}"


def _preview(git, action, title, body):
    require(action in ('push', 'pr'), 'remote')
    branch, head = git.head()
    _branch(branch)
    check_index(git, head)
    target = git.target
    state = _observe(git, branch)
    old, main, pr = state['old'], state['main'], state['pr']
    visibility = {'private': '私有，仓库获授权者可见', 'public': '公开，所有人可见',
                  'internal': '内部，企业成员可见'}[state['visibility']]
    summary = [f"账号 {target.account}（{state['account_id']}） · github.com/{target.repo}（{state['repo_id']}）",
               f'可见范围　{visibility}', f'源分支 refs/heads/{branch}　{head}', f'目标基线 refs/heads/main　{main}']
    plan = dict(action=action, branch=branch, head=head, state=state, title='', body='')
    if action == 'push':
        require(old != head, 'up_to_date')
        require(state['can_push'], 'remote_access')
        summary += [f"仅推送到 refs/heads/{branch}，远端旧值 {old or '不存在'}。",
                    '将发布下列完整提交历史，可能触发工作流。不会创建 PR 或更新 main。']
        if pr:
            summary.append('这次推送也将更新开放的 PR ' + _url(target, pr))
        summary.append(remote_history.review(git, head, old, main))
    else:
        require(old == head, 'remote_branch')
        if pr:
            plan['existing_url'] = _url(target, pr)
            summary.append('已有匹配的开放 PR，不会重复创建。' + plan['existing_url'])
        else:
            require(state['can_push'], 'remote_access')
            require(isinstance(title, str) and 1 <= len(title) <= 180 and title == title.strip()
                    and title.isprintable() and isinstance(body, str) and len(body) <= 8000, 'pr_text')
            plan.update(title=check_text(title.encode()), body=check_text(body.encode()))
            summary += ['创建同仓 PR 到 main，可能触发工作流。不会推送或合入。',
                        'GitHub 按分支名创建 PR，其他人仍可能同时更新分支。发送后需核对实际公开版本。',
                        f'标题\n{title}\n\n正文\n{body}', remote_history.review(git, head, None, main)]
    summary.append('单次核对限 40 秒，内容上限 1 MiB，无法完整核对时停止。')
    plan['summary'] = '\n\n'.join(summary)
    require(len(plan['summary'].encode()) <= CAPTURE_BYTES, 'too_large')
    require(git.head() == (branch, head), 'changed')
    git.check()
    return plan


def preview_remote(target, current, action, title, body):
    try:
        return _preview(Git(target, current), action, title, body)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        raise Unavailable('remote') from None


def _evidence(plan):
    state = plan['state']
    return dict(branch=plan['branch'], head=plan['head'], account_id=state['account_id'],
                repo_id=state['repo_id'], visibility=state['visibility'], old=state['old'], main=state['main'],
                text_hash=remote_auth.digest([plan['title'], plan['body']]) if plan['action'] == 'pr' else None)


def execute_remote(target, current, plan, started):
    try:
        git = Git(target, current)
        action = plan['action']
        fresh = _preview(git, action, plan['title'], plan['body'])
        require(fresh == plan, 'changed')
        require('existing_url' not in fresh, 'pr_exists')
        branch, head, state = fresh['branch'], fresh['head'], fresh['state']
        # Repeat the local configuration and HEAD checks after remote and history I/O.
        sender = Git(target, current)
        require(sender.head() == (branch, head) and sender.settings == git.settings, 'changed')
        check_index(sender, head)
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        raise Unavailable('remote') from None
    evidence = _evidence(fresh)
    save_number = started(evidence.copy())
    try:
        if action == 'push':
            _push(sender, branch, head, state)
        else:
            require(callable(save_number), 'remote_denied')
            created = _request(sender, branch, state=state, text=[fresh['title'], fresh['body']])
            number = created['number']
            require(type(number) is int and number > 0, 'remote_pending')
            # Persist the POST's identity even when the returned versions
            # conflict. A later read of a different PR must not resolve it.
            save_number(number)
            evidence['pr_number'] = number
            require(created == dict(number=number, draft=False, text_hash=evidence['text_hash']), 'remote_pending')
        result = reconcile_remote(target, current, action, evidence)
        require(result, 'remote_pending')
        return result
    except (OSError, KeyError, TypeError, ValueError, RuntimeError):
        raise Unavailable('remote_pending') from None


def reconcile_remote(target, current, action, evidence):
    """A missing ref/PR or a failed read never proves that a request did not run."""
    try:
        branch, head = evidence['branch'], evidence['head']
        _branch(branch)
        require(action in ('push', 'pr') and re.fullmatch(SHA, head), 'remote')
        state = _observe(Git(target, current), branch)
        if state['old'] != head or any(state[key] != evidence[key] for key in ('account_id', 'repo_id', 'visibility')):
            return None
        result = dict(branch=branch, head=head)
        if action == 'pr':
            pr = state['pr']
            if not pr or pr['draft'] or state['main'] != evidence['main'] or pr['text_hash'] != evidence['text_hash']:
                return None
            if 'pr_number' in evidence and (type(evidence['pr_number']) is not int
                                            or evidence['pr_number'] != pr['number']):
                return None
            result['url'] = _url(target, pr)
        return result
    except (Unavailable, OSError, KeyError, TypeError, ValueError, RuntimeError):
        return None
