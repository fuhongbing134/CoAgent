"""Whole-file local delivery for a registered, ordinary Windows working tree."""
from contextlib import ExitStack, contextmanager
from hashlib import sha1, sha256
import os
from pathlib import Path
import re
import tempfile

from workbench.execution.local_directory import local_scope
from . import local_txn
from .local_guard import Git, check_path, check_text, regular
from .reader import CAPTURE_BYTES, SHA, Unavailable, require

ERRORS = {
    'unsafe_path': '路径含歧义、链接、敏感文件或仓库自动化配置。请检查选择。',
    'sensitive': '检测到疑似敏感内容。请在本地检查后重新选择。',
    'binary': '只支持可完整预览的 UTF-8 普通文本文件。',
    'too_large': '无法完整预览。最多列出 500 个变更，所选文件合计和完整差异各限 1 MiB。',
    'selection': '请从当前变更中选择完整文件，不可重复或混入其他路径。',
    'deletion': '暂时无法锁定被删除的文件，整批提交已停止。请取消选择删除项。',
    'message': '请填写有效的提交说明。',
    'author': '无法核实 Git 作者。请检查本机 Git 的姓名和邮箱。',
    'hooks': '仓库有自定义钩子。工作台无法安全执行，已停止。',
    'staged': '已有暂存内容、待添加标记、索引冲突或特殊索引项。请先在本地处理。',
    'in_progress': '仓库正在执行其他 Git 操作。请先在本地完成。',
    'worktree': '其他工作树正在使用当前分支，或无法核实占用状态。',
    'local_denied': '未更新本地分支。请检查当前仓库状态并重新预览。',
    'not_started': '本地 Git 未启动，请检查安装和访问权限。',
    'index_pending': '提交已生成，索引待核对。请勿重复提交或重置索引。',
    'attributes': '所选路径被忽略或有不支持的 Git 文件转换规则。',
    'git_failed': '本地 Git 操作失败，无法确认当前状态。',
    'config': '仓库或本机 Git 配置不在支持范围，无法确认操作安全。',
    'branch': '请在当前仓库的普通开发分支上操作。不能使用 main 或分离的 HEAD。',
    'changed': '预览后仓库状态或所选内容已改变。请重新预览。',
}
_INDEX_LIMIT = 8 * CAPTURE_BYTES
_STATUS = {' M': 'modified', '??': 'new', ' D': 'deleted', ' T': 'unsupported'}
_LABEL = dict(modified='修改', new='新增', deleted='删除（不支持）', unsupported='不支持的变更')


@contextmanager
def _boundary():
    try:
        yield
    except (OSError, ValueError, KeyError, TypeError):
        raise Unavailable('git_failed') from None


def _idle(git):
    require(not any(os.path.lexists(git.meta / name) for name in (
        'MERGE_HEAD', 'REBASE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'BISECT_START', 'rebase-merge',
        'rebase-apply', 'sequencer', 'HEAD.lock', 'packed-refs.lock')), 'in_progress')


def _digest(path):
    require(regular(path).st_size <= _INDEX_LIMIT, 'too_large')
    return sha256(path.read_bytes()).hexdigest()


def _entries(raw, *, index):
    entries = {}
    for record in raw.decode().split('\0')[:-1]:
        header, path = record.split('\t', 1)
        if index:
            tag, mode, oid, stage = header.split()
            require(tag == 'H' and stage == '0', 'staged')
        else:
            mode, kind, oid = header.split()
            require(kind == 'blob', 'unsafe_path')
        require(mode in ('100644', '100755') and path not in entries, 'unsafe_path')
        entries[path] = [mode, oid]
    return entries


def _index_state(git, head, *, allow_staged=False):
    tree = _entries(git.run('ls-tree', '-rz', head, limit=_INDEX_LIMIT), index=False)
    index = _entries(git.run('ls-files', '--stage', '-v', '-z', limit=_INDEX_LIMIT), index=True)
    staged = index != tree
    require(allow_staged or not staged, 'staged')
    # An intent-to-add entry and a genuinely staged empty file can have the
    # same object ID. In Git's visible view it may even equal the parent.
    def changes(option):
        return git.run('diff', '--cached', '--no-renames', '--name-status', '-z',
                       '--no-ext-diff', '--no-textconv', option, head, '--', limit=_INDEX_LIMIT)
    visible = changes('--ita-visible-in-index') if staged else b''
    require(visible == changes('--ita-invisible-in-index'), 'staged')
    return tree, index


def check_index(git, head):
    """Remote delivery may use an existing commit despite ordinary staging."""
    _idle(git)
    require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
    # Unlike commit execution these checks do not hold the index lock. Never
    # combine observations from two indexes or mistake a missing one for a
    # legitimate staged deletion of every file.
    before = _digest(git.meta / 'index')
    tree, entries = _index_state(git, head, allow_staged=True)
    _check_names(tree, entries, [])
    require(not os.path.lexists(git.meta / 'index.lock') and _digest(git.meta / 'index') == before, 'changed')


def _files(git):
    raw = git.run('status', '--porcelain=v1', '-z', '--no-renames', '--untracked-files=all',
                  '--ignore-submodules=all')
    files = []
    for row in raw.decode().split('\0')[:-1]:
        require(row[:2] in _STATUS and row[2:3] == ' ', 'staged')
        path = check_text(row[3:].encode())
        require(path.isprintable(), 'unsafe_path')
        files.append(dict(path=path, status=_STATUS[row[:2]]))
    require(len(files) <= 500, 'too_large')
    return files


def _check_names(tree, entries, files):
    # Match case exactly, including the casing of intermediate directories.
    names = {}
    for path in [*tree, *(entries.keys() - tree.keys()), *(item['path'] for item in files)]:
        parts = path.split('/')
        require(len(path) <= 4096 and len(parts) <= 128, 'too_large')
        for i in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:i])
            require(names.setdefault(prefix.casefold(), prefix) == prefix, 'unsafe_path')


def _inspect(git, *, listing=False):
    _idle(git)
    branch, head = git.head(allow_main=True) if listing else git.head()
    require(not os.path.lexists(git.meta / 'refs/heads' / (branch + '.lock')), 'busy')
    index = _digest(git.meta / 'index')
    tree, entries = _index_state(git, head, allow_staged=listing)
    staged = entries != tree
    files = [] if staged else _files(git)
    _check_names(tree, entries, files)
    state = dict(branch=branch, head=head, files=files)
    if staged:
        state['blocked'] = '已有暂存内容，暂不能提交。推送和创建 PR 只使用已有提交，不包含暂存内容。'
    return state, tree, index


def list_changes(target, current):
    with _boundary():
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        state = _inspect(git, listing=True)[0]
        if state['branch'] == 'main' and state.get('blocked'):
            state['blocked'] = '已有暂存内容，请先核对并处理暂存区，再创建开发分支。'
        return state


def _inputs(paths, message):
    require(isinstance(message, str) and message.strip() and len(message) <= 2000 and '\r' not in message, 'message')
    check_text(message.encode())
    require(isinstance(paths, list) and 0 < len(paths) <= 100 and all(isinstance(p, str) for p in paths)
            and len(set(paths)) == len(paths), 'selection')
    for path in paths:
        check_path(path)


def _attributes(git, paths):
    names = b''.join(p.encode() + b'\0' for p in paths)
    require(not git.run('check-ignore', '--no-index', '-z', '--stdin', input=names, codes=(0, 1)), 'attributes')
    attributes = git.run('check-attr', '-z', '--stdin', '--all', input=names).split(b'\0')[:-1]
    require(len(attributes) % 3 == 0 and all(k in (b'text', b'eol') for k in attributes[1::3]), 'attributes')
    return names


def _read_selected(git, stack, files, paths):
    status = {f['path']: f['status'] for f in files}
    selected = {}
    size = 0
    for path in paths:
        require(status.get(path) != 'deleted', 'deletion')
        require(status.get(path) in ('modified', 'new'), 'selection')
        item = git.root / path
        require(local_scope(str(item.parent)), 'unsafe_path')
        file = local_txn.protect(stack, item)
        info = os.fstat(file.fileno())
        size += info.st_size
        require(size <= CAPTURE_BYTES, 'too_large')
        data = file.read(info.st_size + 1)
        require(len(data) == info.st_size, 'changed')
        check_text(data)
        selected[path] = (file, data, info)
    return selected


def _signature(git, selected):
    result = {}
    for path, (file, data, info) in selected.items():
        actual = regular(git.root / path)
        require(os.path.samestat(actual, info) and actual.st_mtime_ns == info.st_mtime_ns, 'changed')
        file.seek(0)
        require(file.read(len(data) + 1) == data, 'changed')
        result[path] = dict(device=info.st_dev, file=info.st_ino, digest=sha256(data).hexdigest())
    return result


def _blob(data):
    return sha1(b'blob %d\0' % len(data) + data).hexdigest()


def _overlay(git, env, head, parent, selected):
    names = _attributes(git, selected)
    git.run('read-tree', head, env=env)
    git.run('--literal-pathspecs', 'add', '--pathspec-from-file=-', '--pathspec-file-nul', input=names, env=env)
    result = _entries(git.run('ls-files', '--stage', '-v', '-z', env=env, limit=_INDEX_LIMIT), index=True)
    # Compare the entire tree, including every unselected entry. Only native
    # CRLF-to-LF normalization may change a selected file's bytes.
    require(set(result) == set(parent) | set(selected), 'changed')
    for path, entry in result.items():
        if path not in selected:
            require(entry == parent[path], 'changed')
            continue
        data = selected[path][1]
        mode, oid = entry
        require(mode == (parent[path][0] if path in parent else '100644')
                and oid in (_blob(data), _blob(data.replace(b'\r\n', b'\n'))), 'attributes')
        require(entry != parent.get(path), 'changed')
    old = [parent[path][1] for path in selected if path in parent]
    if old:
        ids = ''.join(oid + '\n' for oid in old).encode()
        sizes = git.run('cat-file', '--batch-check=%(objectsize)', input=ids).splitlines()
        require(len(sizes) == len(old) and sum(map(int, sizes)) <= CAPTURE_BYTES, 'too_large')
        check_text(git.run('cat-file', '--batch', input=ids))
    tree = git.run('write-tree', env=env).decode().strip()
    require(re.fullmatch(SHA, tree), 'git_failed')
    diff = check_text(git.run('diff', '--cached', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames',
                              '--full-index', '--text', head, '--', env=env))
    return tree, diff, {path: result[path] for path in selected}


def _summary(git, plan, diff):
    author = plan['author']
    lines = [f"仅提交到本机 · {git.target.repo} · 不推送", str(git.root), f"分支  {plan['branch']}",
             f"父提交  {plan['head']}", f"结果树  {plan['tree']}", f"作者  {author['name']} <{author['email']}>",
             '核对限 40 秒。最多列出 500 个变更，选择 100 个文件，原文和差异各限 1 MiB。',
             '', '提交说明', plan['message'], '', '选中的完整文件']
    remaining = []
    for item in plan['files']:
        path = item['path']
        group = lines if path in plan['paths'] else remaining
        group.append(f"  {_LABEL[item['status']]}  {path}")
    lines.extend(['', '未选，保留在工作区', *(remaining or ['  无']), '', '完整差异', diff])
    return '\n'.join(lines)


def _candidate(git, stack, paths, message):
    _inputs(paths, message)
    plan, parent, index = _inspect(git)
    author = git.author()
    selected = _read_selected(git, stack, plan['files'], paths)
    scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='delivery-'))).resolve()
    require(not scratch.is_relative_to(git.root) and local_scope(str(scratch)), 'root')
    objects = scratch / 'objects'
    objects.mkdir()
    env = dict(GIT_INDEX_FILE=str(scratch / 'index'), GIT_OBJECT_DIRECTORY=str(objects),
               GIT_ALTERNATE_OBJECT_DIRECTORIES=str(git.meta / 'objects'))
    tree, diff, entries = _overlay(git, env, plan['head'], parent, selected)
    plan.update(paths=list(paths), message=message, author=author, index=index, tree=tree, entries=entries,
                signatures=_signature(git, selected))
    plan['summary'] = _summary(git, plan, diff)
    return plan, env, selected


def preview_commit(target, current, paths, message):
    with _boundary(), ExitStack() as stack:
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        return _candidate(git, stack, paths, message)[0]


def _prepare(git, env, plan):
    author = plan['author']
    identity = dict(GIT_AUTHOR_NAME=author['name'], GIT_AUTHOR_EMAIL=author['email'],
                    GIT_COMMITTER_NAME=author['name'], GIT_COMMITTER_EMAIL=author['email'])
    message = plan['message']
    data = (message if message.endswith('\n') else message + '\n').encode()
    commit = git.run('commit-tree', plan['tree'], '-p', plan['head'], input=data,
                     env={**env, **identity}).decode().strip()
    require(re.fullmatch(SHA, commit), 'git_failed')
    # commit-tree can sanitize identities. Check its actual object, including
    # the complete message, before the journal sees a possible side effect.
    headers, _, body = git.run('cat-file', 'commit', commit, env=env).partition(b'\n\n')
    person = f"{author['name']} <{author['email']}>".encode()
    expected = [b'tree ' + plan['tree'].encode(), b'parent ' + plan['head'].encode(),
                b'author ' + person, b'committer ' + person]
    rows = headers.split(b'\n')
    require(rows[:2] + [row.rsplit(b' ', 2)[0] for row in rows[2:]] == expected and body == data, 'changed')
    evidence = dict(branch=plan['branch'], head=plan['head'], tree=plan['tree'], index=plan['index'], commit=commit)
    pack = git.run('pack-objects', '--revs', '--stdout', env=env, limit=_INDEX_LIMIT,
                   input=f"{commit}\n^{plan['head']}\n".encode())
    return evidence, pack, identity


def _verify(git, evidence):
    branch, head = git.head()
    require(branch == evidence['branch'] and head == evidence['commit'], 'changed')
    actual = git.run('log', '-1', '--format=%P %T', 'HEAD').decode().strip()
    require(actual == evidence['head'] + ' ' + evidence['tree'], 'changed')
    index = _digest(git.meta / 'index')
    _index_state(git, head)
    require(git.head() == (branch, head), 'changed')
    require(not os.path.lexists(git.meta / 'index.lock') and _digest(git.meta / 'index') == index, 'changed')


def _unpack(git, pack):
    try:
        git.run('unpack-objects', '--strict', input=pack)
    except Unavailable as error:
        # A confirmed exit or a pre-launch refusal can leave only unreachable
        # objects. Preserve uncertain exits and post-launch cleanup errors.
        if str(error) in ('expired', 'changed', 'root', 'unsafe_path', 'not_started',
                          'git_failed', 'timeout', 'too_large'):
            raise Unavailable('local_denied') from None
        raise
    try:
        git.check()
    except (Unavailable, OSError):
        # The unpack job is known to have exited. No ref command has run yet.
        raise Unavailable('local_denied') from None


def execute_commit(target, current, plan, started):
    with _boundary(), ExitStack() as stack:
        git = Git(target, current)
        lock = stack.enter_context(local_txn.index_lock(git.meta))
        for source in git.sources:
            if source.exists():
                local_txn.protect(stack, source)
        actual, env, selected = _candidate(git, stack, plan['paths'], plan['message'])
        require(actual == plan, 'changed')
        evidence, pack, identity = _prepare(git, env, actual)
        index = Path(env['GIT_INDEX_FILE']).read_bytes()

        def verify():
            git.recheck()
            require(_digest(git.meta / 'index') == actual['index']
                    and _signature(git, selected) == actual['signatures'], 'changed')

        _idle(git)
        require(git.head() == (actual['branch'], actual['head']) and _files(git) == actual['files'], 'changed')
        verify()
        started(dict(evidence))
        _unpack(git, pack)
        local_txn.update(git, evidence, identity, verify)
        try:
            local_txn.install(lock, index, git.meta)
        except OSError:
            raise Unavailable('index_pending') from None
        _verify(git, evidence)
        require(_files(git) == [f for f in actual['files'] if f['path'] not in selected], 'changed')
        return dict(commit=evidence['commit'], branch=evidence['branch'])


def reconcile_commit(target, current, evidence):
    try:
        git = Git(target, current)
        _idle(git)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        _verify(git, evidence)
        return True
    except (Unavailable, OSError, KeyError, ValueError, TypeError):
        return False
