"""Offline per-user install. The caller owns the maintenance lock and fixed paths."""
from contextlib import ExitStack, contextmanager, suppress
import ctypes as C
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat

from workbench.execution.local_directory import local_scope
from .existing import _hold as _hold_windows


_RECEIPT = ".coagent-install.json"
_REQUIRED = {"desktop_client.pyw", "workbench/desktop/child.py", "workbench/desktop/coagent.ico"}
_TOP = {"desktop_client.pyw", "agent_bridge.py", "web_chat.py", "dsh-headless-auth.patch.yml"}
_TYPES = {
    "workbench": {".py", ".js", ".mjs", ".html", ".ico", ".json", ""},
    "deps": {".py", ".js", ".json", ".dll", ".pyd", ".h", ".cfg", ".md", ""},
}
_INVALID = "安装包或安装记录损坏，请核对来源后重试。"
_UNSAFE = "无法确认目录或文件归属，已停止。请核对本机安装目录和快捷方式。"
_CHANGED = "原程序文件已更改或混入其他内容，未更新。请先备份新增和修改的文件。"


def _require(test, message=_INVALID):
    if not test:
        raise ValueError(message)


def _version(value):
    _require(type(value) is str and re.fullmatch(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}", value))
    return tuple(map(int, value.split(".")))


def _names(files):
    _require(type(files) is dict and _REQUIRED <= files.keys())
    seen = {}
    for name in files:
        pieces = name.split("/")
        _require(name in _TOP or (len(pieces) > 1 and pieces[0] in _TYPES
                                  and Path(name).suffix.lower() in _TYPES[pieces[0]]))
        if not Path(name).suffix:
            _require(pieces[-1] == "LICENSE" or
                     re.fullmatch(r"deps/[A-Za-z0-9_]+-[0-9.]+\.dist-info/METADATA", name))
        for index, part in enumerate(pieces, 1):
            _require(part and part not in (".", "..", ".git", "__pycache__") and part.isprintable()
                     and not os.path.isreserved(part) and "\\" not in part and "~" not in part)
            prefix = "/".join(pieces[:index])
            entry = prefix, index == len(pieces)
            _require(seen.setdefault(prefix.casefold(), entry) == entry)


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _object(pairs):
    result = dict(pairs)
    _require(len(result) == len(pairs))
    return result


def _read(path):
    with _open(path) as stream:
        identity = _id(os.fstat(stream.fileno()))
        data = stream.read(4 * 1024 * 1024 + 1)
    _require(len(data) <= 4 * 1024 * 1024)
    try:
        value = json.loads(data, object_pairs_hook=_object)
    except (ValueError, RecursionError):
        raise ValueError(_INVALID) from None
    _require(type(value) is dict and type(value.get("format")) is int and value["format"] in (1, 2))
    return value, [*identity, _digest(data)]


def _id(info):
    _require(info.st_ino, _UNSAFE)
    return [info.st_dev, info.st_ino]


def _hold(stack, path, directory):
    try:
        _hold_windows(stack, path, directory)
    except ValueError:
        raise ValueError(_UNSAFE) from None


def _guard(stack, directory, *, create=False):
    _require(directory.is_absolute() and len(directory.drive) == 2 and ".." not in directory.parts
             and not any(os.path.isreserved(p) for p in directory.parts[1:])
             and local_scope(directory.anchor), _UNSAFE)
    for parent in (*reversed(directory.parents), directory):
        if create and not os.path.lexists(parent):
            parent.mkdir()
        _hold(stack, parent, True)


@contextmanager
def _open(path, *, delete=False):
    """Read and, if requested, unlink by the same Windows handle."""
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    access = 0x80000000 | (win.DELETE if delete else 0)  # GENERIC_READ
    handle = win.kernel.CreateFileW(str(path), access, win.SHARE_READ, None, 3, win.OPEN_REPARSE_POINT, None)
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_RDONLY)
    except OSError:
        win.kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "rb") as stream:
        try:
            _require(win.check_handle(handle) == path and os.fstat(fd).st_nlink == 1, _UNSAFE)
        except ValueError:
            raise ValueError(_UNSAFE) from None
        yield stream


def _stamp(stream):
    return [*_id(os.fstat(stream.fileno())), hashlib.file_digest(stream, "sha256").hexdigest()]


def _signature(path):
    with _open(path) as stream:
        return _stamp(stream)


def _signature_or_none(path):
    try:
        return _signature(path)
    except FileNotFoundError:
        return None


def _delete(stream):
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    win.mark_for_deletion(msvcrt.get_osfhandle(stream.fileno()))


def _copy_new(source, target, expected):
    """Discard incomplete writes through the original exclusive creation handle."""
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    access = 0x80000000 | win.GENERIC_WRITE | win.DELETE
    handle = win.kernel.CreateFileW(str(target), access, 0, None, 1, win.OPEN_REPARSE_POINT, None)  # CREATE_NEW
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    try:
        fd = msvcrt.open_osfhandle(handle, os.O_BINARY | os.O_RDWR)
    except OSError:
        try:
            win.mark_for_deletion(handle)
        finally:
            win.kernel.CloseHandle(handle)
        raise
    with os.fdopen(fd, "w+b") as output:
        try:
            shutil.copyfileobj(source, output)
            output.flush()
            output.seek(0)
            stamp = _stamp(output)
            _require(stamp[-1] == expected)
            return stamp
        except BaseException:
            _delete(output)
            raise


def _remove(path, expected):
    with suppress(FileNotFoundError), ExitStack() as locks:
        _guard(locks, path.parent)
        with _open(path, delete=True) as stream:
            if _stamp(stream) == expected:
                _delete(stream)


def _directories(files):
    return sorted({parent for name in files for parent in Path(name).parents if parent != Path(".")},
                  key=lambda p: len(p.parts))


def _check_tree(stack, app, files, *, parents=None, metadata=None):
    directories = _directories(files)
    for child in directories:
        _hold(stack, app / child, True)
        if parents is not None:
            _require(_id((app / child).lstat()) == parents[child.as_posix()], _CHANGED)
    listed = {p.as_posix() for p in directories} | files.keys()
    message = _CHANGED if parents is not None else _INVALID
    for folder in [app, *(app / d for d in directories)]:
        for path in folder.iterdir():
            _require(path.relative_to(app).as_posix() in listed, message)
    for name, expected in files.items():
        with _open(app / name) as stream:
            if metadata is not None:
                _require(os.fstat(stream.fileno()).st_size == metadata[name]["size"], message)
            stamp = _stamp(stream)
        _require((stamp if parents is not None else stamp[-1]) == expected, message)


def _package(stack, package):
    _guard(stack, package)
    source = package / "app"
    _hold(stack, source, True)
    doc, _ = _read(package / "manifest.json")
    _require(doc.keys() == {"format", "version", "files"})
    _version(doc["version"])
    if doc["format"] == 2:
        from .package_layout import validate
        validate(doc["files"])
        doc["metadata"] = doc["files"]
        doc["files"] = {name: meta["sha256"] for name, meta in doc["metadata"].items()}
    else:
        _names(doc["files"])
    _check_tree(stack, source, doc["files"], metadata=doc.get("metadata"))
    return doc


def _layout(stack, root, link, *, create=False):
    _require(root.parts[-2:] == ("Programs", "CoAgentDesktop") and link.suffix.lower() == ".lnk"
             and not os.path.isreserved(link.name) and not link.is_relative_to(root)
             and not root.is_relative_to(link), _UNSAFE)
    _guard(stack, link.parent)
    _guard(stack, root.parent, create=create)


def _encode(record):
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def _existing(stack, root, link, *, upgrade):
    _hold(stack, root, True)
    _require(os.path.lexists(root / _RECEIPT),
             "目录中没有有效安装记录。请确认保留的内容，先备份并移出安装目录，再重新安装。")
    record, original = _read(root / _RECEIPT)
    # Detect accidental local edits. This is not publisher authentication.
    checksum = record.pop("checksum", None)
    _require(checksum == _digest(_encode(record)) and record.keys() == {
        "format", "directory", "link", "shortcut", "builds"})
    _require(record["directory"] == _id(root.lstat()) and record["link"] == str(link), _UNSAFE)
    builds = record["builds"]
    _require(type(builds) is dict and builds)
    for version, build in builds.items():
        _version(version)
        _require(type(build) is dict and type(build.get("files")) is dict)
        fields = {"directory", "files", "parents"}
        if record["format"] == 2 and "metadata" in build:
            from .package_layout import validate
            validate(build["metadata"])
            fields.add("metadata")
            _require(build["files"].keys() == build["metadata"].keys())
            for name, meta in build["metadata"].items():
                stamp = build["files"][name]
                _require(type(stamp) is list and len(stamp) == 3 and stamp[-1] == meta["sha256"])
        else:
            _names(build["files"])
        _require(build.keys() == fields)
        _require(type(build["parents"]) is dict and
                 build["parents"].keys() == {p.as_posix() for p in _directories(build["files"])})
        app = root / version
        _hold(stack, app, True)
        _require(build["directory"] == _id(app.lstat()), _UNSAFE)
        if upgrade:
            _check_tree(stack, app, build["files"], parents=build["parents"], metadata=build.get("metadata"))
    _require(_signature(link) == record["shortcut"], "快捷方式已被更换或修改，未覆盖或移除。")
    return record, original


def _restore(backup, path):
    try:
        backup.rename(path)  # On Windows this never overwrites a new occupant.
    except FileExistsError:
        raise ValueError("原位置已被其他文件占用，已保留该文件和原备份，请先核对。") from None


def _backup(path, expected, rollback, backup=None):
    backup = backup or path.with_name("." + secrets.token_hex(16) + ".bak")
    _require(_signature(path) == expected, _UNSAFE)
    path.rename(backup)
    rollback.callback(_restore, backup, path)
    # Check what actually moved, including a swap between inspection and rename.
    _require(_signature(backup) == expected, _UNSAFE)
    return backup


def _publish(path, data, *, replace, preserved=None, staged=None):
    """Replace only the observed receipt. Return its backup and the new identity."""
    _require(len(data) <= 4 * 1024 * 1024)
    temporary = (preserved.with_name("receipt.pending") if preserved else
                 path.with_name("." + secrets.token_hex(16) + ".tmp"))
    with ExitStack() as rollback:
        stamp = _copy_new(BytesIO(data), temporary, _digest(data))
        rollback.callback(_remove, temporary, stamp)
        if staged:
            staged(stamp)
        backup = _backup(path, replace, rollback, preserved) if replace else None
        temporary.rename(path)
        rollback.pop_all()
        return backup, stamp


def _empty(folder, expected):
    with suppress(OSError, ValueError), ExitStack() as locks:
        _guard(locks, folder.parent)
        if _id(folder.lstat()) == expected:
            folder.rmdir()  # Never recursive. Any added data keeps its directory.


def _owned_file(stack, path, stamp, *, optional=False):
    if optional:
        try:
            if _signature(path) != stamp:
                return None
        except FileNotFoundError:
            return None
    stream = stack.enter_context(_open(path, delete=True))
    _require(_stamp(stream) == stamp and
             not path.lstat().st_file_attributes & stat.FILE_ATTRIBUTE_READONLY, _UNSAFE)
    return stream


def _prepare_removal(stack, app, build, pending, folders):
    # All directory chains stay pinned until all files have passed preflight.
    folders.append((app, build["directory"]))
    held = {Path(".")}
    for child in _directories(build["files"]):
        path = app / child
        expected = build["parents"][child.as_posix()]
        if child.parent not in held or not os.path.lexists(path):
            continue
        _hold(stack, path, True)
        if _id(path.lstat()) == expected:
            held.add(child)
            folders.append((path, expected))
    for name, stamp in build["files"].items():
        if Path(name).parent in held:
            stream = _owned_file(stack, app / name, stamp, optional=True)
            if stream:
                pending.append(stream)


def _commit_removal(pending):
    """Mark all before closing any handle. Revoke outstanding marks on errors."""
    import msvcrt
    from ctypes import wintypes as W
    from workbench.adapters import workspace_files_windows as win

    marked = []
    try:
        for stream in pending:
            _delete(stream)
            marked.append(stream)
    except OSError:
        keep = W.BOOLEAN(False)
        for stream in reversed(marked):
            handle = msvcrt.get_osfhandle(stream.fileno())
            win.kernel.SetFileInformationByHandle(handle, 4, C.byref(keep), C.sizeof(keep))
        raise


@contextmanager
def _maintenance(active):
    try:
        with active():
            yield
    except ValueError:
        raise
    except PermissionError:
        raise ValueError("文件被占用或没有访问权限，请正常关闭相关程序并检查目录权限后重试。") from None
    except Exception:
        raise ValueError("维护未完成。请核对安装文件、访问权限和程序占用后重试。") from None


def install(package: Path, root: Path, link: Path, *, make_link, verify, active, directory=None):
    with _maintenance(active), ExitStack() as locks:
        _require(not any(a.is_relative_to(b) or b.is_relative_to(a)
                         for a, b in ((package, root), (package, link))), _UNSAFE)
        doc = _package(locks, package)
        version = doc["version"]
        _layout(locks, root, link, create=True)
        marker = root / _RECEIPT
        previous = None
        if os.path.lexists(root):
            record, previous = _existing(locks, root, link, upgrade=True)
            _require(doc["format"] >= record["format"])
            _require(_version(version) > max(map(_version, record["builds"])),
                     "请选择比已安装版本更新的安装包。")
        else:
            _require(not os.path.lexists(link), "同名快捷方式已存在，未覆盖。")
            root.mkdir()
            locks.callback(_empty, root, _id(root.lstat()))
            _hold(locks, root, True)
            record = dict(format=1, directory=_id(root.lstat()), link=str(link), builds={})
        change = None
        if doc["format"] == 2:
            from .upgrade import Change
            record["format"] = 2
            change = Change(locks, root, link, directory, version, record, previous)
        app = root / version
        stage = change.stage if change else link.with_name("." + secrets.token_hex(16) + ".lnk")
        copied, parents = {}, {}
        with ExitStack() as rollback, ExitStack() as held:
            if change:
                rollback.callback(change.abort)
            app.mkdir()
            _hold(held, app, True)
            rollback.callback(_empty, app, _id(app.lstat()))
            if change:
                change.created(_id(app.lstat()))
            for folder in _directories(doc["files"]):
                (app / folder).mkdir()
                _hold(held, app / folder, True)
                key = parents[folder.as_posix()] = _id((app / folder).lstat())
                rollback.callback(_empty, app / folder, key)
            for name, expected in doc["files"].items():
                target = app / name
                with _open(package / "app" / name) as source:
                    copied[name] = _copy_new(source, target, expected)
                    rollback.callback(_remove, target, copied[name])
            _check_tree(held, app, copied, parents=parents)
            verify(app)
            _require(not os.path.lexists(stage), _UNSAFE)
            try:
                make_link(stage, app)
            finally:
                if os.path.lexists(stage):
                    shortcut = _signature(stage)
                    rollback.callback(_remove, stage, shortcut)
            _require(os.path.lexists(stage) and stage.stat().st_size, "快捷方式创建失败。")
            _check_tree(held, app, copied, parents=parents)
            old_shortcut = record.get("shortcut")
            if previous:
                _require(_signature(link) == old_shortcut, _UNSAFE)
            record["builds"][version] = dict(directory=_id(app.lstat()), files=copied, parents=parents)
            if change:
                record["builds"][version]["metadata"] = doc["metadata"]
            record["shortcut"] = shortcut
            record["checksum"] = _digest(_encode(record))
            if change:
                change.ready(record, stage)
            saved_marker, published = _publish(marker, _encode(record), replace=previous,
                                                preserved=change.receipt if change else None,
                                                staged=change.staged if change else None)
            if previous:
                rollback.callback(_restore, saved_marker, marker)
            rollback.callback(_remove, marker, published)
            with _open(marker) as receipt:
                _require(_stamp(receipt) == published, _UNSAFE)
                if previous:
                    saved_link = _backup(link, old_shortcut, rollback, change.link if change else None)
                _require(_signature(stage) == shortcut, _UNSAFE)
                stage.rename(link)
                rollback.callback(_remove, link, shortcut)
                _require(_signature(link) == shortcut, _UNSAFE)
                if change:
                    change.published(published)
            rollback.pop_all()
            if previous and not change:
                for backup, stamp in ((saved_marker, previous), (saved_link, old_shortcut)):
                    with suppress(OSError, ValueError):
                        _remove(backup, stamp)
        return version


def uninstall(root: Path, link: Path, *, active):
    with _maintenance(active):
        from .upgrade import pending as upgrade_pending
        _require(not upgrade_pending(root), "存在未核对的版本切换，请先完成更新或恢复。")
        pending, folders = [], []
        with ExitStack() as locks:
            _layout(locks, root, link)
            record, receipt = _existing(locks, root, link, upgrade=False)
            for version, build in record["builds"].items():
                _prepare_removal(locks, root / version, build, pending, folders)
            pending.append(_owned_file(locks, link, record["shortcut"]))
            marker = root / _RECEIPT
            pending.append(_owned_file(locks, marker, receipt))
            _commit_removal(pending)
        for folder, expected in reversed(folders):
            _empty(folder, expected)
        _empty(root, record["directory"])
        return max(record["builds"], key=_version)
