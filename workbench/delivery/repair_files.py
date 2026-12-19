"""B1 host-only materials, guarded write-back and binding to the R3 preview."""
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
import os
import re
import unicodedata

from workbench.execution.local_directory import local_scope
from . import local, local_txn
from .local_guard import Git, check_path, check_text, regular
from .reader import Registration, SHA, Unavailable, require

_FILE_LIMIT = 48 * 1024
_DIFF_LIMIT = 128 * 1024
# These paths cannot be made repairable by selecting them in the panel.
_RESTRICTED = re.compile(
    r'(^|[/_.-])(auth\w*|credentials?|cookies?|certificates?|keys?|secrets?|tokens?|vault|passwords?|'
    r'permissions?|polic(?:y|ies)|security|guards?|hooks?|workflows?|config\w*|settings|dependencies|'
    r'private|passwd|oauth\d*|acl|requirements|setup|tests?|conftest|pytest|ci|delivery|migrations?|schema)'
    r'($|[/_.-])', re.I)
_CODING = re.compile(r'^[ \t]*#.*?coding[:=][ \t]*([-\w.]+)')
# Do not infer secrecy from assignment syntax. Complete sources include
# annotations, unpacking, broken code, prose, and environment-variable defaults.
_CREDENTIAL_FIELD = re.compile(
    # URLs, named secrets, passwords and keys.
    r'://[^\s/@]*@|pass[ _-]?(?:word|phrase|code)|passwd|pwd|secret|credential|token|'
    r'(?:api|access|private|signing|auth|client|account|subscription|encryption|shared)[ _-]?key|'
    r'(?<![a-z])(?:db|database|ssh|user|smtp|redis|mysql|postgres)[ _-]?pass(?![a-z])|'
    r'密码|口令|令牌|私钥|密钥|授权码|验证码|凭据|'
    # HTTP and session material, including paired credentials and headers.
    r'cookie|authorization|bearer|session[ _-]?(?:id|key|data|auth)|'
    r'eyJ[\w-]+\.eyJ[\w-]+\.[\w-]+|'
    r'(?<![a-z])(?:auth|oauth|sid|jwt|pat|otp)(?![a-z])|'
    r'(?<![a-z])basic[ \t]+[a-z0-9+/]{8,}|'
    # Delivery fields and standalone values in the formats accepted by the panel.
    r'(?:preview|plan|panel)[ _-]?id|delivery[ _-]?version|'
    r'(?<![a-f0-9])(?:[a-f0-9]{32}|[a-f0-9]{64})(?![a-f0-9])', re.I)


@dataclass(frozen=True)
class _Source:
    identity: tuple
    mtime: int
    mode: str
    checkout_eol: str
    blob_eol: str


@dataclass(frozen=True, repr=False)
class Snapshot:
    # Never serialize to the browser, journal or worker. Only the explicitly
    # authorized subset of files goes to the repair worker.
    target: Registration
    branch: str
    head: str
    tree: str
    base_sha: str
    index: str
    files: dict
    base: dict
    eligible: list
    changes: str
    sources: dict


class WriteInterrupted(Unavailable):
    """Paths are classified by what the host observed, never by a retry."""

    def __init__(self, written, pending, paths):
        super().__init__('write_interrupted')
        self.written = list(written)
        self.unknown = [pending] if pending else []
        self.unwritten = [p for p in paths if p not in written and p != pending]


def _eligible(path):
    check_path(path)
    if re.fullmatch(r'workbench/(?:[a-zA-Z0-9_]+/)*[a-zA-Z0-9_]+\.py', path):
        require(not _RESTRICTED.search(path), 'unsafe_path')
        return True
    require((path.startswith('tests/') and path.endswith('.py'))
            or (path.startswith('docs/') and path.endswith('.md')), 'unsafe_path')
    return False


def _material_text(data):
    text = check_text(data)
    require(not _CREDENTIAL_FIELD.search(unicodedata.normalize('NFKC', text)), 'sensitive')
    return text


def check_material(*items):
    """Preflight the exact source maps (including paths), hint and diff sent to a worker."""
    for item in items:
        values = (*item.keys(), *item.values()) if type(item) is dict else (item,)
        for value in values:
            require(type(value) is str, 'sensitive')
            _material_text(value.encode())


def _text(path, data):
    require(len(data) <= _FILE_LIMIT, 'too_large')
    text = _material_text(data)
    lf = text.replace('\r\n', '\n')
    require(not text.startswith('\ufeff') and ('\r' not in text or '\n' not in text.replace('\r\n', '')), 'binary')
    if path.endswith('.py'):
        # The compile check and reviewer see UTF-8. Never let a coding cookie
        # cause the installed file to be interpreted as different source.
        for line in lf.split('\n', 2)[:2]:
            match = _CODING.match(line)
            require(not match or match[1].lower() in ('utf-8', 'utf8', 'utf_8'), 'binary')
    return lf, '\r\n' if '\r' in text else '\n'


def _encode(text, eol):
    return text.replace('\n', eol).encode()


def _entry_table(git, sha):
    return local._entries(git.run('ls-tree', '-rz', sha, limit=local._INDEX_LIMIT), index=False)


def _blob_text(git, path, oid):
    raw = git.run('cat-file', 'blob', oid, limit=_FILE_LIMIT)
    require(local._blob(raw) == oid, 'changed')
    return _text(path, raw)


def _identity(file):
    info = os.fstat(file.fileno())
    return (info.st_dev, info.st_ino), info.st_mtime_ns


def _read(file):
    file.seek(0)
    data = file.read(_FILE_LIMIT + 1)
    require(len(data) <= _FILE_LIMIT, 'too_large')
    return data


def _read_only(git, stack, path):
    item = git.root / path
    require(local_scope(str(item.parent)), 'unsafe_path')
    return local_txn.protect(stack, item)


def _stable(git, state, index):
    git.recheck()
    local._idle(git)
    require(git.head() == (state['branch'], state['head']) and local._files(git) == state['files']
            and local._digest(git.meta / 'index') == index, 'changed')
    git.check()


def capture(target, current, pin):
    """The caller has checked M's actual parents (B,H) and provided its tree."""
    with local._boundary(), ExitStack() as stack:
        require(all(re.fullmatch(SHA, pin[k]) for k in ('source', 'base', 'candidate', 'tree'))
                and pin['source'] == pin['head'] and len({pin['source'], pin['base'], pin['candidate']}) == 3,
                'check_unknown')
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        state, head_entries, index = local._inspect(git)
        head, base, tree = pin['head'], pin['base'], pin['tree']
        require(state == dict(branch=pin['branch'], head=head, files=[]), 'changed')
        # Both write-back and recovery guard the loose branch file. A packed
        # ref alone can resolve HEAD but cannot supply that protection.
        try:
            local_txn.protect(stack, git.meta / 'refs/heads' / state['branch'])
        except FileNotFoundError:
            raise Unavailable('loose_ref') from None
        require(git.run('rev-parse', '--verify', head + '^{tree}').strip() == tree.encode()
                and git.run('merge-base', base, head).strip() == base.encode(), 'check_unknown')
        old = _entry_table(git, base)
        require(old.keys() == head_entries.keys(), 'selection')
        paths = [p for p in head_entries if head_entries[p] != old[p]]
        require(0 < len(paths) <= 8, 'selection')
        eligible = [p for p in paths if _eligible(p)]
        require(eligible and all(old[p][0] == head_entries[p][0] for p in paths), 'selection')
        local._attributes(git, paths)
        before, files, sources = {}, {}, {}
        for path in paths:
            mode, oid = head_entries[path]
            before[path], old_eol = _blob_text(git, path, old[path][1])
            files[path], blob_eol = _blob_text(git, path, oid)
            # The review uses LF text. Never hide a Git-level EOL change.
            require(old_eol == blob_eol or '\n' not in before[path] or '\n' not in files[path], 'binary')
            file = _read_only(git, stack, path)
            text, eol = _text(path, _read(file))
            require(text == files[path], 'changed')
            sources[path] = _Source(*_identity(file), mode, eol, blob_eol)
        changes = _material_text(git.run('diff', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames',
                                         '--full-index', '--text', base, head, '--', limit=_DIFF_LIMIT))
        require(changes and not os.path.lexists(git.meta / 'index.lock'), 'changed')
        _stable(git, state, index)
        return Snapshot(target, state['branch'], head, tree, base, index, files, before, eligible, changes, sources)


def _candidate(snapshot, edits):
    require(type(edits) is dict and edits and edits.keys() <= set(snapshot.eligible), 'selection')
    candidate = {}
    for path, text in edits.items():
        require(type(text) is str and text.strip() and text != snapshot.files[path] and '\r' not in text, 'selection')
        source = snapshot.sources[path]
        data = _encode(text, source.checkout_eol)
        _text(path, data)
        blob = _encode(text, source.blob_eol)
        require(len(blob) <= _FILE_LIMIT, 'too_large')
        candidate[path] = (data, [source.mode, local._blob(blob)])
    return candidate


def _check_file(file, item, source, expected, *, original):
    identity, mtime = _identity(file)
    require(identity == source.identity and (not original or mtime == source.mtime)
            and os.path.samestat(regular(item), os.fstat(file.fileno())) and _read(file) == expected, 'changed')


def _writer(stack, root, path):
    """Hold each parent and the original file without sharing delete or write."""
    import ctypes
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    parent = win.kernel.CreateFileW(str(root), win.READ_ATTRIBUTES | 0x20, win.SHARE_READ | win.SHARE_WRITE,
                                    None, 3, 0x02000000 | win.OPEN_REPARSE_POINT, None)
    if parent == ctypes.c_void_p(-1).value:
        raise Unavailable('busy')
    stack.callback(win.kernel.CloseHandle, parent)
    require(win.check_handle(parent, directory=True) == root, 'root')
    parts = path.split('/')
    for part in parts[:-1]:
        parent = stack.enter_context(win.open_child(
            parent, part, win.READ_ATTRIBUTES | 0x20, win.SHARE_READ | win.SHARE_WRITE, win.FILE_OPEN,
            win.DIRECTORY_FILE))
        win.check_handle(parent, directory=True)
    try:
        handle = stack.enter_context(win.open_child(
            parent, parts[-1], 0x80000000 | win.GENERIC_WRITE, win.SHARE_READ, win.FILE_OPEN,
            win.NON_DIRECTORY_FILE))
    except OSError as exc:
        if getattr(exc, 'winerror', None) in (32, 33):  # Sharing or lock violation before first write.
            raise Unavailable('busy') from None
        raise
    require(win.check_handle(handle) == root / path, 'unsafe_path')
    process, duplicate = win.W.HANDLE(-1), win.W.HANDLE()
    if not win.kernel.DuplicateHandle(process, handle, process, ctypes.byref(duplicate), 0, 0, 2):
        raise Unavailable('busy')
    try:
        fd = msvcrt.open_osfhandle(duplicate.value, os.O_RDWR | os.O_BINARY)
    except OSError:
        win.kernel.CloseHandle(duplicate)
        raise
    stack.callback(os.close, fd)
    return stack.enter_context(os.fdopen(fd, 'r+b', buffering=0, closefd=False))


def _verify(git, snapshot, candidate, *, writing=False, commit=None):
    state, entries, index = local._inspect(git)
    expected = {} if writing or commit else dict.fromkeys(candidate, 'modified')
    require(state['branch'] == snapshot.branch and state['head'] == (commit or snapshot.head)
            and {f['path']: f['status'] for f in state['files']} == expected, 'changed')
    if commit:
        require(git.run('log', '-1', '--format=%P', commit).strip() == snapshot.head.encode(), 'changed')
        tree = _entry_table(git, snapshot.head)
        tree.update({p: entry for p, (_, entry) in candidate.items()})
        require(entries == tree, 'changed')
    else:
        require(index == snapshot.index, 'changed')
    local._attributes(git, snapshot.files)
    return state, index


def _open_files(git, stack, snapshot, candidate, *, writing=False):
    writers = {}
    for path, source in snapshot.sources.items():
        if writing and path in candidate:
            file = writers[path] = _writer(stack, git.root, path)
        else:
            file = _read_only(git, stack, path)
        original = writing or path not in candidate
        expected = _encode(snapshot.files[path], source.checkout_eol) if original else candidate[path][0]
        _check_file(file, git.root / path, source, expected, original=original)
    return writers


def _install(file, data):
    # No truncate-on-open, pathname replacement, or attempted rollback.
    file.seek(0)
    require(file.write(data) == len(data), 'git_failed')
    file.truncate()
    os.fsync(file.fileno())


def apply_files(target, current, snapshot, edits):
    """The host passes exactly the independently approved and selected edits."""
    written, pending = [], None
    try:
        with local._boundary(), ExitStack() as stack:
            require(target == snapshot.target, 'root')
            candidate = _candidate(snapshot, edits)
            git = Git(target, current)
            stack.enter_context(local_txn.index_lock(git.meta))
            state, index = _verify(git, snapshot, candidate, writing=True)
            for source in [git.meta / 'HEAD', git.meta / 'index', git.meta / 'refs/heads' / snapshot.branch,
                           *(s for s in git.sources if s.exists())]:
                local_txn.protect(stack, source)
            with ExitStack() as locks:
                writers = _open_files(git, locks, snapshot, candidate, writing=True)
                _stable(git, state, index)
                for path, file in writers.items():
                    data = candidate[path][0]
                    if written:
                        # A writer's mtime may be pending until its handle closes.
                        # New changes outside the completed subset must still stop us.
                        require(all(f['path'] in written and f['status'] == 'modified'
                                    for f in local._files(git)), 'changed')
                    git.recheck()
                    git.verify_ref(snapshot.branch, snapshot.head)
                    require(os.fstat(file.fileno()).st_nlink == 1, 'unsafe_path')
                    git.check()
                    pending = path
                    _install(file, data)
                    _check_file(file, git.root / path, snapshot.sources[path], data, original=False)
                    written.append(path)
                    pending = None
            # Git must see the final timestamps after closing the writer handles.
            _verify_installed(git, snapshot, candidate)
    except Exception:
        if written or pending:
            raise WriteInterrupted(written, pending, candidate) from None
        raise


def _verify_installed(git, snapshot, candidate, commit=None):
    with ExitStack() as stack:
        _open_files(git, stack, snapshot, candidate)
        state, index = _verify(git, snapshot, candidate, commit=commit)
        _stable(git, state, index)


def verify_files(target, current, snapshot, edits):
    with local._boundary():
        require(target == snapshot.target, 'root')
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        _verify_installed(git, snapshot, _candidate(snapshot, edits))


def verify_plan(snapshot, edits, plan):
    """Bind the R3 preview to the approved raw bytes and their staged blobs."""
    with local._boundary():
        candidate = _candidate(snapshot, edits)
        signatures = {p: dict(device=snapshot.sources[p].identity[0], file=snapshot.sources[p].identity[1],
                              digest=sha256(data).hexdigest()) for p, (data, _) in candidate.items()}
        require(plan['head'] == snapshot.head and plan['branch'] == snapshot.branch
                and len(plan['paths']) == len(candidate) and set(plan['paths']) == candidate.keys()
                and plan['index'] == snapshot.index and plan['signatures'] == signatures
                and plan['entries'] == {p: entry for p, (_, entry) in candidate.items()}
                and {f['path']: f['status'] for f in plan['files']} == dict.fromkeys(candidate, 'modified'), 'changed')


def verify_commit(target, current, snapshot, edits, commit):
    with local._boundary():
        require(target == snapshot.target and re.fullmatch(SHA, commit), 'changed')
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        _verify_installed(git, snapshot, _candidate(snapshot, edits), commit)
