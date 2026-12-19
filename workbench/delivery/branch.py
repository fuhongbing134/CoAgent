"""Create one local branch at the current main tip. Keep edits unless a backup was requested."""
from contextlib import ExitStack
import ntpath
import os
import re
import sqlite3

from workbench.execution.local_directory import local_scope
from . import branch_backup, local, local_txn
from .local_guard import Git, _other_worktrees, check_text, regular
from .reader import BRANCH, Unavailable, require


def _name(name):
    require(re.fullmatch(BRANCH, name) and name.lower() not in ('main', 'head')
            and '..' not in name and all(part and not part.startswith('.')
                and not part.lower().endswith(('.', '.lock')) and not ntpath.isreserved(part)
                for part in name.split('/')), 'branch_name')
    check_text(name.encode())
    return 'refs/heads/' + name


def _destination(git, name):
    ref = _name(name)
    _other_worktrees(git.meta, ref)
    for base in (git.meta, git.meta / 'logs'):
        path = base / ref
        for directory in reversed(path.parents):
            if git.meta in directory.parents and os.path.lexists(directory):
                require(local_scope(str(directory)), 'branch_exists')
        require(not os.path.lexists(path), 'branch_exists')
        require(not os.path.lexists(str(path) + '.lock'), 'busy')
    # Packed refs and case-only aliases need not be visible as loose files.
    names = git.run('for-each-ref', '--format=%(refname:strip=2)', 'refs/heads').decode().splitlines()
    key = name.casefold()
    for other in names:
        old = other.casefold()
        require(key != old and not key.startswith(old + '/') and not old.startswith(key + '/'), 'branch_exists')
    return ref


def _changes(git, files, stack):
    # No diff or working file contents are sent to the panel or the journal.
    stamps = []
    for item in files:
        path = git.root / item['path']
        require(local_scope(str(path.parent)), 'unsafe_path')
        if item['status'] == 'deleted':
            require(not os.path.lexists(path), 'changed')
            stamps.append(None)
            continue
        require(item['status'] in ('new', 'modified'), 'unsafe_path')
        if stack is not None:
            local_txn.protect(stack, path)
        info = regular(path)
        stamps.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns))
    return stamps


def _plan(git, name, head, stack, mode):
    require(mode in ('keep', 'backup'), 'branch_backup')
    state, tree, index = local._inspect(git, listing=True)
    require((state['branch'], state['head']) == ('main', head), 'branch_source')
    require(not state.get('blocked'), 'staged')
    _destination(git, name)
    files = state['files']
    stamps = _changes(git, files, stack)
    git.check()
    summary = [f'仓库  {git.target.repo}', str(git.root), f'本地 main → {name}', f'起点  {head}',
               '不暂存、不提交、不推送，main 保持不变。']
    material = None
    plan = dict(branch=name, head=head, files=files, stamps=stamps, index=index, mode=mode)
    if mode == 'backup':
        material = branch_backup.prepare(git, files, head, tree)
        plan['signature'] = material.signature()
        labels = {'modified': '还原内容', 'new': '移出工作区', 'deleted': '还原已删除文件'}
        summary.extend([f'放弃下列 {len(files)} 个文件的当前改动。先在本机保存未加密的备份，'
                        '再创建并切换到新分支，按起点还原。忽略的文件不受影响。',
                        r'备份保存在 %LOCALAPPDATA%\CoAgent-Delivery\branch-backups，不自动删除。',
                        *(f"{labels[f['status']]}  {f['path']}" for f in files)])
    else:
        summary.append(f'保留工作区改动（{len(files)} 个文件）。')
    plan['summary'] = '\n'.join(summary)
    return plan, material


def preview_branch(target, current, name, head, mode='keep'):
    with local._boundary(), ExitStack() as stack:
        git = Git(target, current)
        require(not os.path.lexists(git.meta / 'index.lock'), 'busy')
        return _plan(git, name, head, stack, mode)[0]


def _verify(git, plan, branch):
    git.recheck()
    local._idle(git)
    require(git.head(allow_main=True) == (branch, plan['head'])
            and local._digest(git.meta / 'index') == plan['index'], 'changed')
    files = local._files(git)
    require(files == plan['files'] and _changes(git, files, None) == plan['stamps'], 'changed')


def execute_branch(target, current, plan, started, journal):
    name, head = plan['branch'], plan['head']
    with local._boundary(), ExitStack() as stack:
        git = Git(target, current)
        stack.enter_context(local_txn.index_lock(git.meta))
        for config in git.sources:
            if config.exists():
                local_txn.protect(stack, config)
        locks = stack.enter_context(ExitStack())
        updated, material = _plan(git, name, head, locks, plan['mode'])
        require(updated == plan, 'changed')
        # Git for Windows 2.35 cannot create a ref and retarget a symref in
        # one transaction. Keep both tips fixed, never reset an existing ref.
        stack.enter_context(local_txn.exclusive_lock(git.meta / 'refs/heads/main.lock'))
        author = git.author()
        identity = dict(GIT_COMMITTER_NAME=author['name'], GIT_COMMITTER_EMAIL=author['email'])
        with ExitStack() as source:
            local_txn.protect(source, git.meta / 'HEAD')
            _verify(git, plan, 'main')
            ref = _destination(git, name)
            result = dict(branch=name, head=head)
            if material:
                try:
                    result.update(branch_backup.save(stack, journal, plan, material))
                    started(result)
                except (OSError, Unavailable, ValueError, sqlite3.Error):
                    raise Unavailable('backup_failed') from None
            else:
                started(result)
            git.run('update-ref', '--no-deref', '-m', 'branch: Created from main',
                    ref, head, '0' * 40, env=identity)
        stack.enter_context(local_txn.exclusive_lock(git.meta / (ref + '.lock')))
        local_txn.protect(stack, git.meta / ref)
        require((git.meta / ref).read_bytes() == (head + '\n').encode(), 'changed')
        _verify(git, plan, 'main')
        _other_worktrees(git.meta, ref)
        git.run('symbolic-ref', '-m', 'checkout: moving from main to ' + name, 'HEAD', ref, env=identity)
        _verify(git, plan, name)
        if material:
            locks.close()
            local_txn.protect(stack, git.meta / 'HEAD')
            local_txn.protect(stack, git.meta / 'index')
            _verify(git, plan, name)
            manifest = branch_backup.available(journal, result)
            require(manifest, 'storage')
            branch_backup.clean(git, plan, material)
            require(branch_backup.matches_clean(git, manifest), 'changed')
            _verify(git, dict(plan, files=[], stamps=[]), name)
        return result


def reconcile_branch(target, current, evidence, journal):
    """Only observe. A lost response between the two Git calls must not trigger the second."""
    git = Git(target, current)
    name, head = evidence['branch'], evidence['head']
    ref = _name(name)
    local._idle(git)
    require(not any(os.path.lexists(git.meta / path) for path in (
        'index.lock', 'refs/heads/main.lock', ref + '.lock')), 'busy')
    branch, actual = git.head(allow_main=True)
    require(actual == head and branch in ('main', name), 'pending')
    if branch == name:
        if 'backup_id' in evidence:
            manifest = branch_backup.available(journal, evidence)
            if not manifest or not branch_backup.matches_clean(git, manifest) or local._inspect(git)[0]['files']:
                return dict(incomplete='已切换到新分支，备份或工作区清理未核实。请核对备份和当前文件，未再次清理。')
            return dict(branch=name, head=head, backup_id=evidence['backup_id'])
        return dict(branch=name, head=head)
    result = git.run('for-each-ref', '--format=%(refname) %(objectname)', ref)
    if result == (ref + ' ' + head + '\n').encode():
        return dict(incomplete=f'本地分支 {name} 已存在，当前仍在 main。请核对后手动切换，勿重复创建。')
    require(not result, 'pending')
    return dict(incomplete=f'当前仍在 main，未查到本地分支 {name}。未重新执行。')
