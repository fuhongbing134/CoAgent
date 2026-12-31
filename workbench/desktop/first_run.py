"""User-confirmed provisioning. No fallback from an existing or damaged database."""
from contextlib import closing
from dataclasses import replace
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import stat

from workbench.documents.common import checked_path, read_json, atomic_json, digest
from .existing import identity
from .profile import Profile, StartupOptions, executable
from .settings import Features, directory as directory_binding

TEMPLATE = {
    "AGENTS.md": "# 本地项目\n\n只处理用户授权的项目和任务。操作前先查阅 specs/README.md。\n",
    "specs/README.md": "# 项目约定\n\n这是新建的工作区。执行范围以本次授权为准，遇到冲突先说明情况。\n",
}
# Chromium's restricted port set. A successful socket bind alone isn't sufficient.
BLOCKED = frozenset((1, 7, 9, 11, 13, 15, 17, 19, 20, 21, 22, 23, 25, 37, 42, 43,
                     53, 69, 77, 79, 87, 95, 101, 102, 103, 104, 109, 110, 111, 113,
                     115, 117, 119, 123, 135, 137, 139, 143, 161, 179, 389, 427, 465,
                     512, 513, 514, 515, 526, 530, 531, 532, 540, 548, 554, 556, 563,
                     587, 601, 636, 989, 990, 993, 995, 1719, 1720, 1723, 2049, 3659,
                     4045, 5060, 5061, 6000, 6566, *range(6665, 6670), 6697, 10080))


def available_port(port):
    if port in BLOCKED:
        return False
    try:
        with socket.socket() as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            sock.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False


def select_port(profile, confirm, *, failed=frozenset()):
    if not failed and available_port(profile.port):
        return profile
    for candidate in range(8765, 8865):
        if candidate != profile.port and candidate not in failed and available_port(candidate):
            reason = "受浏览器限制" if profile.port in BLOCKED else "已被占用或无法绑定"
            if failed:
                reason = "在启动时被占用或无法绑定，本次服务尚未启动"
            if confirm(f"端口 {profile.port} {reason}。\n改用本机端口 {candidate} 并在启动成功后保存？"):
                return replace(profile, port=candidate)
            return None
    raise ValueError("没有找到可用端口。请在启动设置指定其他端口。")


def _stamp(path):
    info = checked_path(path).lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
        raise ValueError("新库文件归属不明。")
    return [info.st_dev, info.st_ino]


def _record(path):
    data = read_json(path, max_bytes=65536)
    if (not isinstance(data, dict) or data.get("version") != 1
            or not re.fullmatch("[a-f0-9]{32}", str(data.get("id", "")))
            or data.get("phase") not in ("creating", "reserved", "ready", "active")):
        raise ValueError("工作台创建记录不完整，已停止以保留现场。")
    return data


def _paths(folder, record):
    base = checked_path(folder.parent / "workspaces" / record["id"])
    return base, base / "project", base / "store" / "agent_bridge.db", base / "history"


def _validate(folder, record, *, active_profile=None):
    base, project, database, history = _paths(folder, record)
    roots = record.get("roots")
    if (not isinstance(roots, list) or len(roots) != 4
            or roots[:3] != [list(identity(p)) for p in (base, project, database.parent)]
            or record.get("file") != _stamp(database)):
        raise ValueError("受管工作台的位置或文件身份已变化，未创建替代数据。")
    # On an established workspace keep the original binding. Features.apply
    # and guard_history will disable only the API if this directory is offline.
    original = roots[3]
    if (not isinstance(original, list) or len(original) != 2
            or not all(type(v) is int and v >= 0 for v in original)
            or ((active_profile is None or record["phase"] != "active") and list(identity(history)) != original)
            or (active_profile and active_profile.history and list(active_profile.history[1:]) != original)):
        raise ValueError("工作台的文本历史绑定与原登记不一致。")
    return project, database, history


def check_workspace(folder, profile):
    root = folder.parent / "workspaces"
    project, database = Path(profile.project), Path(profile.database)
    if profile.origin != "managed":
        if project.is_relative_to(root) or database.is_relative_to(root):
            raise ValueError("受管目录仅可通过原创建记录恢复。")
        return
    if any(getattr(profile.features, name) for name in ("codex", "dsh", "grok", "delivery", "docs_source", "docs_data")):
        raise ValueError("新建工作台未开放旧项目的程序、资料源和交付设置。")
    record = _record(folder / "workspace.json")
    p, db, history = _validate(folder, record, active_profile=profile)
    if (record["phase"] not in ("ready", "active") or (p, db) != (project, database)
            or (identity(p), identity(db)) != (profile.project_id, profile.database_id)
            or profile.history and Path(profile.history[0]) != history):
        raise ValueError("受管工作台与创建记录不一致。")


def provision(folder, *, confirm_restore=None):
    """Call only under the desktop singleton and creation lock, after explicit consent."""
    from workbench.storage.database_schema import ensure_schema
    from .activation import installation_gate
    checked_path(folder).mkdir(parents=True, exist_ok=True)
    record_path = folder / "workspace.json"
    with installation_gate(folder / "workspace-creation"):
        if (folder / "startup.json").exists():
            raise ValueError("已有启动设置，请先核对已有工作台。")
        if not record_path.exists():
            parent = checked_path(folder.parent / "workspaces")
            if parent.exists() and any(parent.iterdir()):
                raise ValueError("已有工作区但缺少创建记录，请先核对。")
            data = {"version": 1, "phase": "creating", "id": secrets.token_hex(16)}
            atomic_json(record_path, data)
        else:
            data = _record(record_path)
        base, project, db, history = _paths(folder, data)
        if data["phase"] == "active":
            _validate(folder, data)
            if confirm_restore is None:
                raise ValueError("已用工作台缺少正式启动设置，请恢复原设置或核对备份。")
            if not confirm_restore(f"启动设置缺失，已核实受管工作区身份。\n项目　{project}\n"
                                   f"原库　{db}\n文本历史　{history}\n\n"
                                   "继续将使用这份原库及历史，恢复默认端口和回答期限，"
                                   "按原规则处理遗留任务。成员需重新确认。继续？"):
                return None
            _validate(folder, data)
        if data["phase"] == "creating":
            # Never reuse even an empty file found in an unproven directory.
            base.mkdir(parents=True, exist_ok=False)
            project.mkdir()
            (project / "specs").mkdir()
            history.mkdir()
            db.parent.mkdir()
            for relative, text in TEMPLATE.items():
                with (project / relative).open("x", encoding="utf8", newline="\n") as output:
                    output.write(text)
            with db.open("xb"):
                pass
            data.update(phase="reserved", file=_stamp(db),
                        roots=[list(identity(p)) for p in (base, project, db.parent, history)])
            atomic_json(record_path, data)
        _validate(folder, data)
        if data["phase"] in ("reserved", "ready"):
            if data["phase"] == "reserved" and not db.stat().st_size:
                ensure_schema(db)
            _validate(folder, data)
            with closing(sqlite3.connect(db.as_uri() + "?mode=ro", uri=True)) as conn:
                from workbench.storage.database_schema import require_current, _check_tables
                require_current(conn)
                _check_tables(conn)
                if (conn.execute("PRAGMA quick_check").fetchone() != ("ok",)
                        or any(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone()
                               for table in ("agents", "messages", "workbench_messages"))):
                    raise ValueError("未能确认新库为空，已停止。")
            # A directory that exists may still reject files (ACL, quota).
            import tempfile
            with tempfile.TemporaryFile(dir=history) as test:
                test.write(b"ready")
                test.flush()
            data["phase"] = "ready"
            atomic_json(record_path, data)
        result, _ = Profile._bind(project, db, 8765, StartupOptions(), version=4,
                                  features=Features(), origin="managed",
                                  history=directory_binding(str(history), "文本历史"))
        return result


def stage(folder, profile):
    check_workspace(folder, profile)
    op = secrets.token_hex(16)
    atomic_json(folder / "opening.json", {"op": op, "profile": profile._payload()}, max_bytes=65536)
    return op


def verify_stage(folder, profile, op):
    check_workspace(folder, profile)
    item = read_json(folder / "opening.json", max_bytes=65536)
    if not op or digest(item) != digest({"op": op, "profile": profile._payload()}):
        raise ValueError("本次启动候选与选择不一致。")


def promote(folder, profile, op):
    verify_stage(folder, profile, op)
    profile.save(folder / "startup.json")
    if profile.origin == "managed":
        data = _record(folder / "workspace.json")
        data["phase"] = "active"
        atomic_json(folder / "workspace.json", data)
    (folder / "opening.json").unlink(missing_ok=True)


def migrate(raw, previous, *, recheck=False):
    """The installer proves the previous link. Never execute its interpreter."""
    if not previous or raw.get("python") != str(previous):
        raise ValueError("旧版解释器与安装来源不一致，请保留原配置并核对安装记录。")
    old = Profile.parse(dict(raw, python=str(executable())), defer_checkpoint=recheck)
    if recheck:
        from .continuity import checkpoint
        old = replace(old, checkpoint=checkpoint(old.database))
        old._check_options()
    return replace(old, version=4, origin=old.origin or "existing")
