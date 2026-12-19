"""Bounded host reads. No user prompts, paths from the chat, or command callbacks."""
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import quote

from workbench.execution.local_directory import local_scope
from workbench.execution.managed_process import ManagedProcess

LOGIN = r'[a-zA-Z0-9][a-zA-Z0-9-]{0,38}'
SHA = r'[a-f0-9]{40}'
BRANCH = r'[a-zA-Z0-9_][a-zA-Z0-9_./-]{0,159}'
LIMIT_SECONDS = 40
CAPTURE_BYTES = 1024 * 1024


class Unavailable(Exception):
    """Only fixed reason codes cross the boundary."""


def require(condition, reason='unknown'):
    if not condition:
        raise Unavailable(reason)


def _identity(root):
    directory = local_scope(root)
    metadata = Path(root) / '.git'
    git = local_scope(str(metadata)) if directory else None
    require(git and not (metadata / 'commondir').exists() and (metadata / 'HEAD').is_file()
            and (metadata / 'objects').is_dir() and (metadata / 'refs').is_dir(), 'root')
    return directory, git


@dataclass(frozen=True)
class Registration:
    root: str
    repo: str
    account: str
    identity: tuple

    @classmethod
    def create(cls, root, repo, account):
        if not any(x is not None for x in (root, repo, account)):
            return None
        require(all(isinstance(x, str) and x for x in (root, repo, account)), 'registration')
        require(re.fullmatch(LOGIN, account) and re.fullmatch(LOGIN + r'/[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,99}', repo),
                'registration')
        return cls(root, repo, account, _identity(root))

    def check(self, directory):
        require(Path(self.root) == Path(directory) and _identity(self.root) == self.identity, 'root')


def _environment(program):
    keys = {'SYSTEMROOT', 'WINDIR', 'TEMP', 'TMP', 'PROGRAMDATA', 'USERPROFILE',
            'APPDATA', 'LOCALAPPDATA', 'HOMEDRIVE', 'HOMEPATH'}
    env = {k: v for k, v in os.environ.items() if k.upper() in keys}
    env.update(PATH=str(program.parent) + os.pathsep + str(Path(os.environ['SYSTEMROOT']) / 'System32'),
               GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=os.devnull, GIT_OPTIONAL_LOCKS='0',
               GIT_NO_LAZY_FETCH='1', GIT_NO_REPLACE_OBJECTS='1', GIT_TERMINAL_PROMPT='0',
               GH_HOST='github.com', GH_NO_UPDATE_NOTIFIER='1', GH_NO_EXTENSION_UPDATE_NOTIFIER='1',
               GH_PROMPT_DISABLED='1', GH_NO_PAGER='1')
    return env


def _counts(raw):
    require(not raw or raw.endswith(b'\0'))
    counts = dict(staged=0, unstaged=0, untracked=0, conflicts=0)
    for entry in raw.split(b'\0')[:-1]:
        require(len(entry) > 3 and entry[2:3] == b' ')
        xy = entry[:2]
        if xy == b'??':
            counts['untracked'] += 1
        elif b'U' in xy or xy in (b'AA', b'DD'):
            counts['conflicts'] += 1
        else:
            require(all(ch in b' MADT' for ch in xy))
            counts['staged'] += xy[0:1] != b' '
            counts['unstaged'] += xy[1:2] != b' '
    return counts


class Reader:
    def __init__(self, registration, current, *, resume_guard=None):
        self.target = registration
        self.current = current
        self.resume_guard = resume_guard
        self.deadline = time.monotonic() + LIMIT_SECONDS

    def valid(self):
        return self.current() and time.monotonic() < self.deadline

    def _run(self, kind, args):
        self.target.check(self.target.root)
        base = Path(os.environ['ProgramFiles'])
        git = kind == 'git'
        exe = base / ('Git/cmd/git.exe' if git else 'GitHub CLI/gh.exe')
        require(exe.is_file(), 'git_missing' if git else 'gh_missing')
        require(self.valid(), 'expired')
        result = ManagedProcess().run(
            [str(exe), *args], cwd=self.target.root if git else exe.parent, env=_environment(exe),
            timeout=max(0, min(12, self.deadline - time.monotonic())), cleanup_timeout=3,
            stop_requested=lambda: not self.valid(), on_running=lambda _: require(self.valid(), 'expired'),
            resume_guard=self.resume_guard, capture_limit=CAPTURE_BYTES)
        require(result.exit_evidence != 'not_started', 'not_started')
        require(result.exit_evidence == 'confirmed', 'exit_unknown')
        if result.outcome != 'completed' or result.returncode != 0:
            raise Unavailable(self._read_error(kind, result))
        return result.stdout

    def _read_error(self, kind, result):
        if result.outcome == 'timeout':
            return 'timeout'
        if kind == 'auth' or b'HTTP 401' in result.stderr:
            return 'login'
        if kind != 'git' and any(status in result.stderr for status in (b'HTTP 403', b'HTTP 404')):
            return 'access'
        return 'git_failed' if kind == 'git' else 'network'

    def _git(self, *args):
        # cwd alone allows Git to discover a parent repository if this .git becomes invalid.
        root = Path(self.target.root)
        return self._run('git', ['--no-optional-locks', '-c', 'core.fsmonitor=false',
                                 '--git-dir=' + str(root / '.git'), '--work-tree=' + str(root), *args])

    def _head(self):
        root = Path(self.target.root)
        lines = self._git('rev-parse', '--path-format=absolute', '--show-toplevel', '--absolute-git-dir',
                          '--git-common-dir', '--verify', 'HEAD^{commit}').decode().splitlines()
        require([Path(value) for value in lines[:-1]] == [root, root / '.git', root / '.git'], 'root')
        sha = lines[-1]
        ref = self._git('symbolic-ref', '--quiet', 'HEAD').decode().rstrip('\n')
        branch = ref.removeprefix('refs/heads/')
        require(ref.startswith('refs/heads/') and re.fullmatch(BRANCH, branch)
                and re.fullmatch(SHA, sha), 'branch')
        return branch, sha

    def _registered_head(self):
        names = self._git('config', '--local', '--no-includes', '--name-only', '--list').decode().splitlines()
        require(all(re.fullmatch(
            r'core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|autocrlf)'
            r'|remote\.origin\.(url|fetch)|branch\..+\.(remote|merge|vscode-merge-base|github-pr-base-branch|github-pr-owner-number)'
            r'|user\.(name|email)|http\.https://github\.com/\.extraheader', name) for name in names), 'config')
        return self._head()

    def _local(self):
        branch, head = self._registered_head()
        raw = self._git('status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all',
                        '--ignore-submodules=all')
        return dict(branch=branch, head=head, **_counts(raw))

    def _origin(self):
        urls = self._git('config', '--local', '--no-includes', '--get-all', 'remote.origin.url').decode().splitlines()
        expected = 'https://github.com/' + self.target.repo
        require(len(urls) == 1 and urls[0] in (expected, expected + '.git'), 'origin')

    def _api(self, endpoint, select):
        return json.loads(self._run('github', ['api', '--hostname', 'github.com', '--method', 'GET',
                                               endpoint, '--jq', select]))

    def _check_login(self):
        auth = json.loads(self._run('auth', [
            'auth', 'status', '--hostname', 'github.com', '--active', '--no-refresh', '--json', 'hosts',
            '--jq', '[.hosts["github.com"][]? | {state,source:.tokenSource,login,refreshable:(.refreshable // false)}]']))
        if isinstance(auth, list) and len(auth) == 1 and isinstance(auth[0], dict):
            require(auth[0].get('state') != 'timeout', 'timeout')
        require(auth == [dict(state='success', source='keyring', login=self.target.account, refreshable=False)], 'login')
        require(self._api('user', '{login}') == {'login': self.target.account}, 'login')

    def _remote(self, local, result):
        self._check_login()
        repo = self.target.repo
        prefix = 'repos/' + repo
        identity = self._api(prefix, '{id,full_name}')
        require(identity['full_name'] == repo and type(identity['id']) is int and identity['id'] > 0, 'origin')
        result['repo_verified'] = True
        query = quote(repo.split('/')[0] + ':' + local['branch'], safe='')
        prs = self._api(prefix + '/pulls?state=open&base=main&per_page=2&head=' + query,
                         'if type == "array" then map({number,state,draft,head:.head.ref,base:.base.ref,'
                         'sha:.head.sha,head_id:.head.repo.id,base_id:.base.repo.id,base_sha:.base.sha}) '
                         'else false end')
        if prs == []:
            result.update(remote='no_pr')
            return
        require(isinstance(prs, list) and len(prs) == 1, 'pr_unknown')
        pr = prs[0]
        require(pr['head_id'] == pr['base_id'] == identity['id'] and pr['head'] == local['branch']
                and pr['base'] == 'main' and pr['state'] == 'open' and type(pr['draft']) is bool
                and type(pr['number']) is int and pr['number'] > 0
                and all(re.fullmatch(SHA, pr[key]) for key in ('sha', 'base_sha')), 'pr_unknown')
        result.update(remote='open', pr=pr['number'], draft=pr['draft'], matches=pr['sha'] == local['head'],
                      ci='unknown')
        if result['matches']:
            try:
                self._checks(prefix, pr, result)
            except Unavailable as exc:
                if str(exc) != 'ci_unknown':
                    raise
                # Uncertain CI may preserve the PR only after the final identity checks.
                result.update(ci='unknown', error='ci_unknown')

    def _checks(self, prefix, pr, result):
        # Informational only. Never infer merge readiness from a successful job.
        data = self._api(prefix + '/actions/workflows/offline-ci.yml/runs?event=pull_request&per_page=20'
                         '&head_sha=' + pr['sha'],
                         '[.workflow_runs[] | {id,run_attempt,head_sha,head_branch,event,pull_requests}]')
        require(isinstance(data, list), 'ci_unknown')
        run = next((r for r in data if r['event'] == 'pull_request' and r['head_sha'] == pr['sha']
                    and r['head_branch'] == pr['head'] and any(
                        p['number'] == pr['number'] and p['base']['sha'] == pr['base_sha']
                        and p['head']['sha'] == pr['sha'] for p in r['pull_requests'])), None)
        if run is None:
            return
        require(all(type(run[k]) is int and run[k] > 0 for k in ('id', 'run_attempt')), 'ci_unknown')
        jobs = self._api(prefix + f"/actions/runs/{run['id']}/attempts/{run['run_attempt']}/jobs?per_page=100",
                         '[.jobs[] | select(.name=="offline-windows") | {status,conclusion,head_sha}]')
        require(isinstance(jobs, list) and len(jobs) == 1 and jobs[0]['head_sha'] == pr['sha'], 'ci_unknown')
        job = jobs[0]
        if job['status'] in ('queued', 'in_progress', 'waiting', 'pending'):
            result['ci'] = 'pending'
        elif job['status'] == 'completed' and job['conclusion'] in ('success', 'failure', 'cancelled', 'skipped'):
            result['ci'] = job['conclusion']

    def snapshot(self):
        result = dict(local=None, remote='unknown', repo_verified=False)
        try:
            local = result['local'] = self._local()
            self._origin()
            self._remote(local, result)
            self._check_login()
            self._origin()
            require(self._head() == (local['branch'], local['head']), 'changed')
        except (Unavailable, ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
            reason = str(exc) if isinstance(exc, Unavailable) else 'unknown'
            result = dict(local=None if reason == 'root' else result['local'],
                          remote='unknown', error=reason, repo_verified=False)
        return result
