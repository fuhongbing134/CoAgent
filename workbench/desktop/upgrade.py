"""Append-only installation handoff under the same single-instance and installation locks.

Only setup can change installation pointers. The application merely verifies the
handoff and marks the point after which a blind rollback is no longer safe.
"""
from contextlib import ExitStack
from io import BytesIO
import json
import os
from pathlib import Path
import re
import secrets
import stat

from . import install as ins
from .maintenance import read_link

_FAILURE = "无法确认版本切换记录与原入口。请保留现状，退出后重新打开安装程序核对。"
_CHANGED = "原设置或程序已变化，已保留新旧版本。请先核对数据和版本，不能自动恢复。"
_WRITES = "新版可能已写入业务数据，不能自动恢复旧版。请从开始菜单继续核对新版或保留数据后修复。"


def _folder(root):
    return root.parent / ".coagent-switch"


def pending(root):
    return os.path.lexists(_folder(root))


def _archive(folder, operation):
    folder.rename(folder.with_name(".coagent-backup-" + operation))


def _save(folder, name, data):
    raw = ins._encode({"format": 2, "data": data, "checksum": ins._digest(ins._encode(data))})
    ins._publish(folder / name, raw, replace=None)


def _load(folder, name):
    doc, _ = ins._read(folder / name)
    data = doc.get("data")
    ins._require(doc["format"] == 2 and type(data) is dict
                 and doc.get("checksum") == ins._digest(ins._encode(data)), _FAILURE)
    return data


def _profile(directory, *, backup=None):
    path = directory / "startup.json"
    if not os.path.lexists(path):
        return None, None
    with ins._open(path) as stream:
        ins._require(os.fstat(stream.fileno()).st_size <= 65536, _CHANGED)
        stamp = ins._stamp(stream)
        stream.seek(0)
        raw = stream.read(65537)
    ins._require(len(raw) <= 65536, _CHANGED)
    if backup:
        ins._copy_new(BytesIO(raw), backup, stamp[-1])
    data = json.loads(raw, object_pairs_hook=ins._object)
    ins._require(isinstance(data, dict) and type(data.get("python")) is str, _CHANGED)
    return stamp, data["python"]


def _observations(directory):
    """Collect metadata only. Never open a business database or an API conversation."""
    path = directory / "startup.json"
    if not os.path.lexists(path):
        return []
    with ins._open(path) as stream:
        data = json.loads(stream.read(65537), object_pairs_hook=ins._object)
    if not data.get("database"):
        return []
    db = Path(data["database"])
    paths = [db]
    if data.get("history"):
        partition = ins._digest(os.path.normcase(str(db)).encode())
        paths.append(Path(data["history"][0]) / partition / "history.sqlite3")
    observations = []
    for main in paths:
        for suffix in ("", "-wal", "-journal"):
            current = main.with_name(main.name + suffix)
            try:
                info = current.lstat()
                ins._require(not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                             and stat.S_ISREG(info.st_mode) and info.st_nlink == 1, _CHANGED)
                observations.append([*ins._id(info), info.st_size, info.st_mtime_ns])
            except FileNotFoundError:
                ins._require(current != db, _CHANGED)
                observations.append(None)
    return observations


def _check_plan(folder, root, link, directory):
    plan = _load(folder, "plan")
    ins._require(plan["root"] == ins._id(root.lstat()) and plan["link"] == str(link)
                 and plan["directory"] == str(directory)
                 and re.fullmatch("[0-9a-f]{32}", plan["op"]), _FAILURE)
    ins._version(plan["version"])
    if plan["previous"]:
        ins._version(plan["previous"])
    return plan


def _link_path(folder, link, op, phase):
    # A redirected Start menu can reside on another volume. Never copy the
    # original shortcut: rollback depends on the original file number.
    if folder.drive.casefold() == link.drive.casefold():
        return folder / ("shortcut." + phase)
    return link.with_name(".coagent-" + op + "." + phase)


class Change:
    """Create the plan before the candidate, and record each publication prerequisite."""

    def __init__(self, locks, root, link, directory, version, record, previous):
        ins._require(directory is not None and not pending(root), _FAILURE)
        self.folder = _folder(root)
        self.op = secrets.token_hex(16)
        self.receipt = self.folder / "receipt.old"
        self.link = _link_path(self.folder, link, self.op, "old")
        self.stage = _link_path(self.folder, link, self.op, "pending")
        self.root, self.directory = root, directory
        self.before = previous
        self.old_link = record.get("shortcut")
        self.current_link = link
        if os.path.lexists(directory):
            ins._guard(locks, directory)
        old = max(record["builds"], key=ins._version) if previous else None
        previous_python = None
        runtime = None
        if old:
            previous_python = read_link(link, root / old)
            ins._guard(locks, previous_python.parent)
            runtime = [ins._signature(previous_python.with_name(name)) for name in ("python.exe", "pythonw.exe")]
            if "metadata" in record["builds"][old]:
                ins._require(previous_python == root / old / "runtime/python.exe", _CHANGED)
            ins._require(ins._signature(link) == self.old_link, _CHANGED)
        self.folder.mkdir()
        try:
            self.profile, python = _profile(directory, backup=self.folder / "startup.old")
            if self.profile and old:
                ins._require(python == str(previous_python), _CHANGED)
            plan = dict(op=self.op, root=record["directory"], version=version, previous=old,
                        directory=str(directory), link=str(link), shortcut=self.old_link,
                        receipt=previous, profile=self.profile, python=str(previous_python) if old else None,
                        runtime=runtime, observations=_observations(directory))
            _save(self.folder, "plan", plan)
        except BaseException:
            _archive(self.folder, self.op)
            raise

    def created(self, identity):
        _save(self.folder, "created", dict(identity=identity))

    def ready(self, record, stage):
        ins._require(_profile(self.directory)[0] == self.profile, _CHANGED)
        version = max(record["builds"], key=ins._version)
        app = self.root / version
        ins._require(read_link(stage, app) == app / "runtime/python.exe", _FAILURE)
        _save(self.folder, "ready", dict(receipt=ins._digest(ins._encode(record)), shortcut=record["shortcut"]))

    def staged(self, receipt):
        _save(self.folder, "staged", dict(receipt=receipt))

    def published(self, receipt):
        _save(self.folder, "published", dict(receipt=receipt))
        if not self.before:
            _archive(self.folder, self.op)

    def abort(self):
        if (ins._signature_or_none(self.current_link) == self.old_link
                and ins._signature_or_none(self.root / ins._RECEIPT) == self.before):
            _archive(self.folder, self.op)


def _old_binding(folder, root, link, plan):
    old = root / plan["previous"]
    backup = _link_path(folder, link, plan["op"], "old")
    ins._require(ins._signature(folder / "receipt.old") == plan["receipt"]
                 and ins._signature(backup) == plan["shortcut"]
                 and str(read_link(backup, old)) == plan["python"], _CHANGED)
    previous = Path(plan["python"])
    ins._require([ins._signature(previous.with_name(name)) for name in ("python.exe", "pythonw.exe")]
                 == plan["runtime"], _CHANGED)
    return previous


def previous_python(app, directory):
    """Check the installed tree and pointers; never run a previous executable."""
    if not (app / "runtime").is_dir():
        return None
    root = app.parent
    with ExitStack() as locks:
        ins._guard(locks, root)
        marker = root / ins._RECEIPT
        record, _ = ins._read(marker)
        ins._require(record.get("format") == 2 and isinstance(record.get("link"), str), _FAILURE)
        link = Path(record["link"])
        ins._layout(locks, root, link)
        record, stamp = ins._existing(locks, root, link, upgrade=True)
        ins._require(record["format"] == 2 and max(record["builds"], key=ins._version) == app.name
                     and "metadata" in record["builds"][app.name]
                     and read_link(link, app) == app / "runtime/python.exe", _FAILURE)
        if not pending(root):
            return None
        folder = _folder(root)
        ins._guard(locks, folder)
        plan = _check_plan(folder, root, link, directory)
        ins._require(plan["previous"] and plan["version"] == app.name
                     and _load(folder, "published")["receipt"] == _load(folder, "staged")["receipt"] == stamp,
                     _FAILURE)
        old = _old_binding(folder, root, link, plan)
        current, python = _profile(directory)
        if current != plan["profile"]:
            ins._require((folder / "writing").is_file() and python == str(app / "runtime/python.exe"), _CHANGED)
            return None
        return old if current else None


def begin_writes(app, directory):
    if not (app / "runtime").is_dir() or not pending(app.parent):
        return
    previous_python(app, directory)
    folder = _folder(app.parent)
    if not os.path.lexists(folder / "writing"):
        _save(folder, "writing", dict(op=_load(folder, "plan")["op"]))


def complete(app, directory):
    if not (app / "runtime").is_dir() or not pending(app.parent):
        return
    folder = _folder(app.parent)
    plan = _load(folder, "plan")
    ins._require(plan["version"] == app.name and _load(folder, "writing")["op"] == plan["op"]
                 and plan["directory"] == str(directory)
                 and _profile(directory)[1] == str(app / "runtime/python.exe"), _FAILURE)
    _archive(folder, plan["op"])


def _undo_pointer(path, backup, old, new, destination, rollback):
    observed = ins._signature_or_none(path)
    if observed and observed == new:
        ins._backup(path, observed, rollback, destination)
        observed = None
    if old and observed is None:
        ins._require(ins._signature(backup) == old, _CHANGED)
        ins._restore(backup, path)
        rollback.callback(ins._restore, path, backup)
    ins._require(ins._signature_or_none(path) == old, _CHANGED)


def restore(root, link, directory):
    """Reconcile an interrupted publication, including a receipt-only switch."""
    folder = _folder(root)
    with ExitStack() as locks, ExitStack() as rollback:
        ins._layout(locks, root, link)
        ins._hold(locks, root, True)
        ins._require(not folder.is_symlink() and not folder.is_junction(), _FAILURE)
        ins._require(not os.path.lexists(folder / "writing"), _WRITES)
        plan = _check_plan(folder, root, link, directory)
        ins._require(_profile(directory)[0] == plan["profile"]
                     and _observations(directory) == plan["observations"], _CHANGED)
        app = root / plan["version"]
        ready = _load(folder, "ready") if os.path.lexists(folder / "ready") else {}
        staged = _load(folder, "staged") if os.path.lexists(folder / "staged") else {}
        if os.path.lexists(app):
            ins._require(ins._id(app.lstat()) == _load(folder, "created")["identity"], _CHANGED)
            ins._require(not app.is_symlink() and not app.is_junction(), _CHANGED)
        _undo_pointer(link, _link_path(folder, link, plan["op"], "old"), plan["shortcut"],
                      ready.get("shortcut"), _link_path(folder, link, plan["op"], "new"), rollback)
        marker = root / ins._RECEIPT
        _undo_pointer(marker, folder / "receipt.old", plan["receipt"], staged.get("receipt"),
                      folder / "receipt.new", rollback)
        if os.path.lexists(app):
            app.rename(folder / "candidate")
            rollback.callback(ins._restore, folder / "candidate", app)
        if plan["previous"]:
            record, stamp = ins._existing(locks, root, link, upgrade=True)
            ins._require(stamp == plan["receipt"] and max(record["builds"], key=ins._version) == plan["previous"]
                         and str(read_link(link, root / plan["previous"])) == plan["python"], _CHANGED)
            ins._require([ins._signature(Path(plan["python"]).with_name(name))
                          for name in ("python.exe", "pythonw.exe")] == plan["runtime"], _CHANGED)
        _archive(folder, plan["op"])
        rollback.pop_all()
    if not plan["previous"]:
        ins._empty(root, plan["root"])
