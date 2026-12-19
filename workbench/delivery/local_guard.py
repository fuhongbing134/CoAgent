"""Shared checks for the Windows delivery panel. Never surface Git diagnostics."""
from contextlib import nullcontext
import os
from pathlib import Path
import re
import stat
import time
import unicodedata

from workbench.execution.local_directory import local_scope
from workbench.execution.managed_process import ManagedProcess
from .reader import BRANCH, CAPTURE_BYTES, LIMIT_SECONDS, SHA, Unavailable, _environment, require

_SECRET = re.compile(
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----|(?:github_pat_|gh[pousr]_|(?<![a-z0-9])sk-(?:proj-)?)[\w-]{12,}'
    r'|(?:AKIA|ASIA)[A-Z0-9]{16}|xox[baprs]-[\w-]{10,}|https?://[^:\s/@]+:[^\s/@]+@'
    r'|\b(?:authorization|proxy-authorization)\s*:\s*\S+|\bbearer\s+[A-Za-z0-9._~-]{8,}', re.IGNORECASE)
_ASSIGNMENT = re.compile(
    r'(?:password|passwd|secret|token|api[-_]?key|access[-_]?key)["\']?\s*[:=]\s*'
    r'(?P<quote>["\']?)(?P<value>[\w./+~-]{6,})', re.IGNORECASE)


def _sensitive(text):
    # Always check credential signatures, even within a call or a placeholder.
    if _SECRET.search(text):
        return True
    for match in _ASSIGNMENT.finditer(text):
        value = match['value']
        if re.fullmatch(r'__[A-Z][A-Z_]+__', value):
            continue
        if not match['quote'] and re.fullmatch(r'[a-zA-Z_]\w*(?:\.[a-zA-Z_]\w*)*', value):
            # Function calls and references to token fields are common in source code.
            if text.startswith('(', match.end()) or re.search(r'(?:\.|_)(?:token|TOKEN)$|[a-z]Token$', value):
                continue
        return True
    return False


_PRIVATE = re.compile(
    r'(^|/)(?:\.git(?:hub|modules|attributes)?|\.aws|\.ssh|\.gnupg|\.netrc|\.npmrc|\.pypirc|\.git-credentials'
    r'|\.env(?:\..*)?|id_(?:rsa|ed25519|dsa|ecdsa).*|sessions?|logs?|local-artifacts|test-results|probe_evidence'
    r'|(?:credentials?|secrets?|passwords?|tokens?)(?:[._-].*)?|last_answer\.txt|session\.json)(/|$)'
    r'|\.(?:db\d*|sqlite\d*)(?:-.*)?$|\.(?:pem|key|pfx|p12|jks|kdbx|log|jsonl|bak|tmp)$', re.IGNORECASE)
_LOCAL = re.compile(
    r'core\.(repositoryformatversion|filemode|bare|logallrefupdates|symlinks|ignorecase|autocrlf|safecrlf|eol)'
    r'|remote\.origin\.(url|fetch)|branch\..+\.(remote|merge|vscode-merge-base|github-pr-base-branch|github-pr-owner-number)'
    r'|user\.(name|email)|http\.https://github\.com/\.extraheader')
_EXTERNAL = r'^(user\.(name|email)|core\.(autocrlf|safecrlf|eol))$'
_REPOSITORY = r'^(user\.(name|email)|core\.(bare|repositoryformatversion|autocrlf|safecrlf|eol)|remote\.origin\.url)$'


def check_text(data: bytes) -> str:
    try:
        value = data.decode('utf-8')
    except UnicodeDecodeError:
        raise Unavailable('binary') from None
    require(not re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]|\r(?!\n)', value),
            'binary')
    require(not _sensitive(value), 'sensitive')
    return value


def check_path(path: str):
    require(path and path.isprintable() and path == unicodedata.normalize('NFC', path)
            and not re.search(r'[:\\~%*?"<>|]', path) and not _PRIVATE.search(path)
            and all(part and part == part.strip() and not part.endswith('.') and not os.path.isreserved(part)
                    for part in path.split('/')), 'unsafe_path')
    require(not _sensitive(path), 'sensitive')


def regular(path: Path):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
            and info.st_nlink == 1 and info.st_ino, 'unsafe_path')
    return info


def _metadata(meta):
    for name in ('objects', 'refs', 'refs/heads', 'logs', 'logs/refs', 'logs/refs/heads', 'hooks', 'info'):
        directory = meta / name
        if os.path.lexists(directory):
            require(local_scope(str(directory)), 'root')
    for item in (meta / 'objects').iterdir():
        require(not item.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'root')
    require(not any(os.path.lexists(meta / name) for name in (
        'config.worktree', 'modules', 'objects/info/alternates', 'objects/info/http-alternates',
        'info/grafts', 'info/sparse-checkout', 'refs/replace', 'shallow')), 'config')
    for name in ('config', 'HEAD', 'index', 'logs/HEAD', 'packed-refs', 'info/attributes', 'info/exclude'):
        path = meta / name
        if os.path.lexists(path):
            regular(path)
    hooks = meta / 'hooks'
    require(not hooks.exists() or all(p.name.endswith('.sample') for p in hooks.iterdir()), 'hooks')


def _other_worktrees(meta, ref):
    # Inspect only records in the primary Git directory. Never follow gitdir
    # pointers into other checkouts (which may not even be mounted).
    records = meta / 'worktrees'
    if not os.path.lexists(records):
        return
    require(local_scope(str(records)), 'root')
    for count, record in enumerate(records.iterdir(), 1):
        require(count <= 100 and local_scope(str(record)), 'root')
        require(not any(os.path.lexists(record / name) for name in (
            'HEAD.lock', 'REBASE_HEAD', 'rebase-apply', 'rebase-merge', 'BISECT_START', 'config.worktree')),
            'worktree')
        head = record / 'HEAD'
        require(regular(head).st_size <= 1024, 'worktree')
        value = head.read_text(encoding='utf-8').rstrip('\n')
        require(re.fullmatch(SHA, value) or (value.startswith('ref: refs/heads/')
                and value.casefold() != ('ref: ' + ref).casefold()), 'worktree')


def run_checked(process, command, check, *, denied=None, **kwargs):
    """Separate setup errors from exceptions after entering process creation."""
    stopped_before_resume = False
    entered_create = False

    def running(_):
        nonlocal stopped_before_resume, entered_create
        entered_create = True
        try:
            check()
        except (Unavailable, OSError):
            stopped_before_resume = True
            raise

    def stage(name, _):
        nonlocal stopped_before_resume, entered_create
        # ManagedProcess calls before_create before attempting CreateProcess.
        # Any later signal also rules out treating an exception as setup-only.
        entered_create = True
        if name in ('resume_failed', 'resume_skipped'):
            stopped_before_resume = True

    try:
        check()
    except Unavailable:
        if denied is not None:
            raise Unavailable(denied) from None
        raise
    except OSError:
        raise Unavailable(denied or 'not_started') from None
    try:
        result = process.run(command, on_running=running, on_stage=stage,
                             resume_guard=(lambda: nullcontext(True)) if denied is not None else None, **kwargs)
    except OSError:
        # Capture/temp input creation can fail before a ProcessResult exists.
        # Cleanup errors after launch have no definitive exit evidence.
        if entered_create:
            raise
        raise Unavailable(denied or 'not_started') from None
    if denied is not None and (result.exit_evidence == 'not_started'
                               or (result.exit_evidence == 'confirmed' and stopped_before_resume)):
        raise Unavailable(denied)
    return result


class Git:
    """Fixed installation, no inherited Git options or shell, bounded Windows Job."""
    def __init__(self, target, current):
        self.target, self.current = target, current
        self.deadline = time.monotonic() + LIMIT_SECONDS
        self.root = Path(target.root)
        require(os.pathsep not in str(self.root) and str(self.root).isprintable(), 'root')
        self.meta = self.root / '.git'
        self.exe = Path(os.environ['ProgramFiles']) / 'Git/cmd/git.exe'
        require(self.exe.is_file(), 'git_missing')
        self.target.check(self.target.root)
        _metadata(self.meta)
        self.env = _environment(self.exe)
        self.env.update(GIT_ATTR_NOSYSTEM='1')
        self.options = ['-c', 'core.fsmonitor=false', '-c', 'core.hooksPath=' + os.devnull,
                        '-c', 'core.attributesFile=' + os.devnull, '-c', 'core.excludesFile=' + os.devnull,
                        '-c', 'core.quotepath=false']
        self.settings = {}
        home = Path(os.environ['USERPROFILE'])
        ignore = home / '.config/git/ignore'
        if os.path.lexists(ignore):
            regular(ignore)
            self.options.extend(['-c', 'core.excludesFile=' + str(ignore)])
        require(not os.path.lexists(home / '.config/git/attributes'), 'config')
        self.sources = [self.exe.parents[1] / 'etc/gitconfig', home / '.config/git/config',
                        home / '.gitconfig', self.meta / 'config']
        self._versions = self._versions_now()
        for path in self.sources:
            if os.path.lexists(path):
                self._config(path, path == self.meta / 'config')
        require(self.settings.get('core.bare', 'false').lower() == 'false'
                and self.settings.get('core.repositoryformatversion') == '0', 'config')
        expected = 'https://github.com/' + target.repo
        require(self.settings.get('remote.origin.url') in (expected, expected + '.git'), 'origin')

    def _versions_now(self):
        versions = []
        for path in self.sources:
            if os.path.lexists(path):
                info = regular(path)
                versions.append((path, info.st_ino, info.st_mtime_ns, info.st_size))
        return versions

    def check(self):
        require(self.current() and time.monotonic() < self.deadline, 'expired')
        self.target.check(self.target.root)
        require(self._versions_now() == self._versions, 'changed')

    def recheck(self):
        self.check()
        _metadata(self.meta)

    def _invoke(self, command, cwd, *, env=None, input=b'', limit=CAPTURE_BYTES, codes=(0,), process=None,
                on_output=None, reject=None):
        denied = 'push_denied' if reject is not None else ('local_denied' if process else None)
        result = run_checked(
            process or ManagedProcess(), [str(self.exe), *command], self.check, denied=denied,
            cwd=cwd, env={**self.env, **(env or {})}, input=input,
            timeout=min(12, max(0, self.deadline - time.monotonic())), cleanup_timeout=3,
            # Interactive ref updates check cancellation at prepare and send
            # abort to release Git's locks. Keep the same execution timeout.
            stop_requested=None if process else lambda: not self.current(),
            capture_limit=limit, on_output=on_output)
        require(result.exit_evidence != 'not_started', 'not_started')
        require(result.exit_evidence == 'confirmed', 'exit_unknown')
        require(result.outcome != 'timeout', 'timeout')
        require(result.error_type != 'OutputLimitExceeded', 'too_large')
        failed = result.outcome == 'failed' and type(result.returncode) is int and result.returncode != 0
        require(result.error_type is None and (failed or result.outcome == 'completed'), 'git_failed')
        if failed and reject is not None and reject(result.stdout):
            raise Unavailable('push_denied')
        require(result.returncode in codes, 'git_failed')
        return result.stdout

    def _config(self, path, local):
        # Read config from outside the work tree, without following includes or
        # fetching header values, credential settings or arbitrary config.
        args = ['config', '--no-includes', '--file', str(path), '--null']
        names = self._invoke([*args, '--name-only', '--list'], self.exe.parent).decode().split('\0')[:-1]
        if local:
            require(all(_LOCAL.fullmatch(k) for k in names), 'config')
            require(names.count('remote.origin.url') <= 1, 'config')
        else:
            require(not any(re.match(r'include(if)?\.|core\.(hookspath|attributesfile|excludesfile)'
                                     r'|remote\.|branch\..+\.(remote|pushremote)$'
                                     r'|commit\.gpgsign|push\.(gpgsign|pushoption)|url\..+\.(push)?insteadof', k)
                            for k in names), 'config')
        select = _REPOSITORY if local else _EXTERNAL
        raw = self._invoke([*args, '--get-regexp', select], self.exe.parent, codes=(0, 1))
        seen = set()
        for record in raw.split(b'\0')[:-1]:
            key, _, value = record.decode().partition('\n')
            require(key not in seen, 'config')
            seen.add(key)
            self.settings[key] = value
            if not local and key.startswith('core.'):
                require(value.lower() in ('true', 'false', 'input', 'warn', 'lf', 'crlf', 'native'), 'config')
        if local:
            for key in {'core.autocrlf', 'core.eol', 'core.safecrlf'} - seen:
                if key in self.settings:
                    self.options.extend(['-c', key + '=' + self.settings[key]])

    def run(self, *args, **kwargs):
        return self._invoke(['--no-optional-locks', *self.options, '--git-dir=' + str(self.meta),
                             '--work-tree=' + str(self.root), *args], self.root, **kwargs)

    def head(self, *, allow_main=False):
        ref = self.run('symbolic-ref', '--quiet', 'HEAD', codes=(0, 1)).decode().rstrip('\n')
        branch = ref.removeprefix('refs/heads/')
        require(ref.startswith('refs/heads/') and re.fullmatch(BRANCH, branch)
                and (branch.lower() != 'main' or (allow_main and branch == 'main')) and '..' not in branch
                and all(part and not part.startswith('.') and not part.endswith(('.', '.lock'))
                        and not os.path.isreserved(part) for part in branch.split('/')), 'branch')
        check_text(branch.encode())
        for prefix in ('', 'logs'):
            path = self.meta / prefix / ref
            for directory in path.parents:
                if directory == self.meta:
                    break
                if os.path.lexists(directory):
                    require(local_scope(str(directory)), 'root')
            if prefix and os.path.lexists(path):
                regular(path)
        sha = self.run('rev-parse', '--verify', 'HEAD^{commit}').decode().rstrip('\n')
        require(re.fullmatch(SHA, sha), 'branch')
        self.verify_ref(branch, sha)
        return branch, sha

    def verify_ref(self, branch, sha):
        ref = 'refs/heads/' + branch
        _other_worktrees(self.meta, ref)
        head = self.meta / 'HEAD'
        require(regular(head).st_size < 256 and head.read_bytes() == ('ref: ' + ref + '\n').encode(), 'changed')
        path = self.meta / ref
        if path.exists():
            require(regular(path).st_size == 41 and path.read_bytes() == (sha + '\n').encode(), 'changed')

    def author(self):
        name = self.settings.get('user.name', '')
        email = self.settings.get('user.email', '')
        require(0 < len(name) <= 128 and name.isprintable() and name == name.strip(' .,:;')
                and '<' not in name and '>' not in name and len(email) <= 254
                and re.fullmatch(r'[^@<>\s]+@[^@<>\s]+', email), 'author')
        check_text(f'{name} <{email}>'.encode())
        return dict(name=name, email=email)
