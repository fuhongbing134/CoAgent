"""Reversible branch cleanup. Never reset a tree, glob files or apply a patch in the registered repo."""
from contextlib import ExitStack
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import tempfile

from workbench.execution.local_directory import local_scope
from . import local, local_txn
from .local_guard import check_path, check_text, regular
from .reader import CAPTURE_BYTES, Unavailable, require


def _digest(data):
    return sha256(data).hexdigest()


def _plain_stream(file):
    """A text copy cannot preserve extra NTFS streams. Query the actual locked handle."""
    import ctypes
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    # FILE_STREAM_INFO: NextEntryOffset, StreamNameLength, two LARGE_INTEGERs, name.
    handle = msvcrt.get_osfhandle(file.fileno())
    info = ctypes.create_string_buffer(4096)
    require(win.kernel.GetFileInformationByHandleEx(handle, 7, info, len(info)), 'branch_stream')
    name = '::$DATA'.encode('utf-16-le')
    require(info.raw[:8] == bytes(4) + len(name).to_bytes(4, 'little')
            and info.raw[24:24 + len(name)] == name, 'branch_stream')


@dataclass
class Material:
    original: dict
    clean: dict
    patch: bytes

    def signature(self):
        return (_digest(self.patch), {p: _digest(data) for p, data in self.original.items()},
                {p: _digest(data) for p, data in self.clean.items()})


def _checkout(git, checkout, env, tracked):
    # If autocrlf changed since checkout, a new CRLF file may differ in size
    # from the original index stat cache despite an empty diff. Preflight
    # against the real read-only index, without rewriting or refreshing it.
    paths = b''.join(p.encode() + b'\0' for p in tracked)
    for options in ([], ['-c', 'core.autocrlf=false', '-c', 'core.eol=lf']):
        git.run(*options, 'checkout-index', '-f', '--prefix=' + checkout.as_posix() + '/', '-z', '--stdin',
                input=paths, env=env)
        status = git._invoke(['--no-optional-locks', '--literal-pathspecs', *git.options,
                              '--git-dir=' + str(git.meta), '--work-tree=' + str(checkout),
                              'status', '--porcelain=v1', '-z', '--no-renames', '-uno', '--', *tracked], checkout)
        if not status:
            return
        changed = {row[3:].decode() for row in status.split(b'\0')[:-1]}
        require(changed and changed.issubset(tracked), 'branch_backup')
        paths = b''.join(p.encode() + b'\0' for p in tracked if p in changed)
    raise Unavailable('branch_backup')


def _round_trip(git, scratch, env, names, head, original, tracked):
    """Generate only temporary objects. Actually restore the patch on a disposable base."""
    checkout = scratch / 'base'
    checkout.mkdir()
    git.run('read-tree', head, env=env)
    if tracked:
        _checkout(git, checkout, env, tracked)
    clean = {}
    size = 0
    for path in tracked:
        item = checkout / path
        size += regular(item).st_size
        require(size <= CAPTURE_BYTES, 'too_large')
        clean[path] = item.read_bytes()
        check_text(clean[path])
    git.run('--literal-pathspecs', 'add', '-A', '--pathspec-from-file=-', '--pathspec-file-nul', input=names, env=env)
    patch = git.run('diff', '--cached', '--no-ext-diff', '--no-textconv', '--no-color', '--no-renames',
                    '--full-index', '--binary', head, '--', env=env)
    require(patch, 'branch_backup')
    check_text(patch)
    git.run('read-tree', head, env=env)
    git._invoke(['--no-optional-locks', *git.options, '--git-dir=' + str(git.meta), '--work-tree=' + str(checkout),
                 'apply', '--whitespace=nowarn', '-'], checkout, input=patch, env=env)
    files = {p.relative_to(checkout).as_posix() for p in checkout.rglob('*') if p.is_file()}
    require(files == original.keys(), 'branch_backup')
    for path, data in original.items():
        restored = (checkout / path).read_bytes()
        require(restored.replace(b'\r\n', b'\n') == data.replace(b'\r\n', b'\n'), 'branch_backup')
    return Material(original, clean, patch)


def prepare(git, files, head, tree):
    require(files, 'backup_empty')
    require(len(files) <= 100, 'branch_backup')
    paths = [item['path'] for item in files]
    for path in paths:
        check_path(path)
        require(Path(path).name.lower() != '.gitignore', 'unsafe_path')
    tracked = [path for path in paths if path in tree]
    names = local._attributes(git, paths)
    if tracked:
        ids = ''.join(tree[p][1] + '\n' for p in tracked).encode()
        sizes = git.run('cat-file', '--batch-check=%(objectsize)', input=ids).splitlines()
        require(len(sizes) == len(tracked) and sum(map(int, sizes)) <= CAPTURE_BYTES, 'too_large')
    with ExitStack() as stack:
        present = [f['path'] for f in files if f['status'] != 'deleted']
        opened = local._read_selected(git, stack, files, present)
        for file, _, _ in opened.values():
            _plain_stream(file)
        original = {path: data for path, (_, data, _) in opened.items()}
        scratch = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='branch-'))).resolve()
        require(not scratch.is_relative_to(git.root) and local_scope(str(scratch)), 'root')
        (scratch / 'objects').mkdir()
        env = dict(GIT_INDEX_FILE=str(scratch / 'index'), GIT_OBJECT_DIRECTORY=str(scratch / 'objects'),
                   GIT_ALTERNATE_OBJECT_DIRECTORIES=str(git.meta / 'objects'))
        material = _round_trip(git, scratch, env, names, head, original, tracked)
        local._signature(git, opened)
        return material


def _instructions(plan, key):
    listing = '\n'.join(f"- {f['status']}  {f['path']}" for f in plan['files'])
    return (f"# 开发分支改动备份 {key}\n\n"
            f"目标分支 {plan['branch']}，本地 main 起点 {plan['head']}。\n\n"
            "此目录保存操作前的文件。创建、切换和清理结果请在原仓库核对。\n"
            "在原仓库根目录打开 PowerShell，先检查当前分支和版本，确认工作区干净。\n"
            "如已继续开发，请单独从上述起点创建恢复分支。切勿覆盖新工作。\n\n"
            "~~~powershell\ngit status --short --branch\ngit rev-parse HEAD\n"
            f'$patch = "$env:LOCALAPPDATA\\CoAgent-Delivery\\branch-backups\\{key}\\changes.patch"\n'
            'git apply --check --whitespace=nowarn "$patch"\n~~~\n\n'
            "仅当检查退出码为 0 且确认要恢复全部改动时，单独执行下列命令。\n\n"
            '~~~powershell\ngit apply --whitespace=nowarn "$patch"\ngit status --short\n~~~\n\n'
            "遇到冲突请停止。补丁可能按 Git 规则转换换行。files 下按相对路径保存原始字节，"
            "deleted 表示当时已删除，只有补丁记录。备份未加密，请妥善保管。\n\n" + listing + '\n').encode()


def _write(stack, base, relative, data):
    item = base / relative
    for parent in reversed(item.parents):
        if base in parent.parents:
            parent.mkdir(exist_ok=True, mode=0o700)
            require(local_scope(str(parent)), 'storage')
    require(local_scope(str(item.parent)), 'storage')
    with item.open('xb') as output:
        require(output.write(data) == len(data), 'storage')
        output.flush()
        os.fsync(output.fileno())
    require(local_txn.protect(stack, item).read(len(data) + 1) == data, 'storage')


def save(stack, journal, plan, material):
    require(local_scope(str(journal.directory)) == journal.scope, 'storage')
    parent = journal.directory / 'branch-backups'
    parent.mkdir(exist_ok=True, mode=0o700)
    require(local_scope(str(parent)), 'storage')
    key = secrets.token_hex(16)
    directory = parent / key
    directory.mkdir(mode=0o700)
    require(local_scope(str(directory)), 'storage')
    contents = {'files/' + path: data for path, data in material.original.items()}
    contents['changes.patch'] = material.patch
    manifest = {path: _digest(material.clean[path]) if path in material.clean else None
                for path in material.original.keys() | material.clean.keys()}
    contents['manifest.json'] = json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode()
    contents['README.md'] = _instructions(plan, key)
    for path, data in contents.items():
        _write(stack, directory, path, data)
    hashes = {path: _digest(data) for path, data in contents.items()}
    return dict(backup_id=key, backup_sha256=_digest(json.dumps(hashes, sort_keys=True).encode()))


def available(journal, evidence):
    """Return expected post-clean contents only after verifying the entire backup."""
    key = evidence['backup_id']
    require(re.fullmatch('[0-9a-f]{32}', key), 'storage')
    folder = journal.directory / 'branch-backups' / key
    if not local_scope(str(folder)):
        return False
    hashes, manifest = {}, None
    pending = [folder]
    count = 0
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            count += 1
            require(count <= 13000, 'storage')
            if path.is_dir():
                require(local_scope(str(path)), 'storage')
                pending.append(path)
            else:
                require(len(hashes) < 103 and regular(path).st_size <= CAPTURE_BYTES, 'storage')
                relative = path.relative_to(folder).as_posix()
                with ExitStack() as lock:
                    content = local_txn.protect(lock, path).read(CAPTURE_BYTES + 1)
                hashes[relative] = _digest(content)
                if relative == 'manifest.json':
                    manifest = content
    if not manifest or _digest(json.dumps(hashes, sort_keys=True).encode()) != evidence['backup_sha256']:
        return False
    return json.loads(manifest)


def matches_clean(git, manifest):
    # A file can disappear from Git status just because the ignore rules changed.
    for path, expected in manifest.items():
        check_path(path)
        item = git.root / path
        if not local_scope(str(item.parent)):
            return False
        if expected is None:
            if os.path.lexists(item):
                return False
        elif not item.is_file() or local._digest(item) != expected:
            return False
    return True


def clean(git, plan, material):
    """Acquire verified file handles before writing. Never delete by pathname."""
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    with ExitStack() as stack:
        stamps = {item['path']: stamp for item, stamp in zip(plan['files'], plan['stamps'], strict=True)}
        writers = {}
        for path, data in material.original.items():
            file = local_txn.locked_writer(stack, git.root, path, remove=path not in material.clean)
            _plain_stream(file)
            info = os.fstat(file.fileno())
            require(stamps[path] == (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
                    and os.path.samestat(info, regular(git.root / path))
                    and file.read(len(data) + 1) == data, 'changed')
            writers[path] = file
        local._attributes(git, stamps)
        for path in material.clean.keys() - writers.keys():
            require(not os.path.lexists(git.root / path), 'changed')
        for item in plan['files']:
            path = item['path']
            git.check()
            git.verify_ref(plan['branch'], plan['head'])
            if path not in writers:
                # Exclusive creation only. Never replace a file that has reappeared.
                win.operate(git.root, path.split('/'), 'create_file', material.clean[path])
                continue
            file = writers[path]
            require(os.path.samestat(os.fstat(file.fileno()), regular(git.root / path)), 'changed')
            if path in material.clean:
                local_txn.install_bytes(file, material.clean[path])
            else:
                _plain_stream(file)
                win.mark_for_deletion(msvcrt.get_osfhandle(file.fileno()))
