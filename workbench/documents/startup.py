"""Local C2 deployment settings. Only the owner can register an existing directory.

The normal server freezes HEAD at startup. Resolving the data directory, opening
the catalog and checking the model all wait for an authorized request.
"""
import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import stat

from .catalog import GitSource
from .common import DocsError, atomic_json, checked_path, digest, read_json


def _absolute(value):
    if not value or not Path(value).is_absolute() or str(value).startswith(("\\\\", "//")):
        raise DocsError("docs_path", "请为资料问答配置本机绝对路径", 503)
    # Reject links first, then expand Windows short names for overlap checks.
    return checked_path(value).resolve(strict=False)


def capture(source):
    """A failed Git probe must never prevent shared chat from starting."""
    try:
        return GitSource(_absolute(source), startup_probe=True).head()
    except (OSError, ValueError, RuntimeError):
        return {}


@dataclass(frozen=True)
class Settings:
    source: Path
    root: Path
    workbench_id: str
    allow_legacy: bool
    executable: str | None


def _overlap(left, right):
    return left.is_relative_to(right) or right.is_relative_to(left)


def _layout(project, source, database, env):
    project, source, db = map(_absolute, (project, source, database))
    local = _absolute(env.get("LOCALAPPDATA")) / "CoAgent"
    history = _absolute(env.get("AGENT_TEXT_CHAT_ROOT") or local / "text-chat")
    base = local / "docs-qa"
    partition = digest([os.path.normcase(str(path)) for path in (source, db)])
    record = base / "registrations" / (partition + ".json")
    protected = (project, source, db, history, local / "text-chat")
    if any(_overlap(record, path) for path in protected):
        raise DocsError("data_scope", "资料登记位置与工作台其他数据重叠", 503)
    return source, db, protected, base / partition, checked_path(record)


def _workbench_id(source, db, expected, partition):
    try:
        info = db.lstat()
        repo = source.lstat()
    except OSError as error:
        raise DocsError("workbench_identity", "无法核对资料源或工作台数据库，请检查本机设置", 503) from error
    if not stat.S_ISDIR(repo.st_mode) or not repo.st_ino:
        raise DocsError("workbench_identity", "资料源位置不明确，请检查原项目目录", 503)
    identity = (info.st_dev, info.st_ino)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino or identity != expected:
        raise DocsError("workbench_identity", "工作台数据库身份已变，请核对原资料位置", 503)
    return digest([partition, repo.st_dev, repo.st_ino, identity])


def _check_root(root, protected, create):
    if any(_overlap(root, path) for path in protected):
        raise DocsError("data_scope", "请为资料问答指定项目以外的独立位置，不与其他工作台数据混用", 503)
    if not (root.is_dir() or (create and not root.exists())):
        raise DocsError("data_missing", "原资料目录不可用，请恢复原位置或检查本机设置", 503)
    if checked_path(root / "catalog").exists() and not checked_path(root / "questions.json").is_file():
        raise DocsError("data_missing", "原资料目录已有快照但缺少问答记录，请先核对原位置", 503)


def _directory_id(root):
    info = root.stat()
    return [info.st_dev, info.st_ino]


def _program(env, record):
    # An explicit or registered selection is authoritative, even when broken.
    candidate = env.get("AGENT_DOCS_CODEX_EXE", record.get("codex"))
    if candidate is None:
        candidate = shutil.which("codex")
    try:
        return str(_absolute(candidate))
    except (OSError, ValueError):
        return None


def resolve(project, source, database, identity, *, env=None):
    """Resolve an explicit, registered or fresh root. Do not open or create data."""
    env = os.environ if env is None else env
    source, db, protected, default, path = _layout(project, source, database, env)
    workbench = _workbench_id(source, db, identity, default.name)
    record = {}
    if path.exists():
        record = read_json(path, max_bytes=16384)
        if (not isinstance(record, dict) or record.get("workbench_id") != workbench
                or not isinstance(record.get("root"), str)
                or not isinstance(record.get("codex"), (str, type(None)))):
            raise DocsError("registration_invalid", "资料登记与工作台不符，请在本机核对原设置", 503)
    explicit = "AGENT_DOCS_DATA_ROOT" in env
    root = _absolute(env.get("AGENT_DOCS_DATA_ROOT", record.get("root", default)))
    registered = bool(record) and root == Path(record["root"])
    create = not registered and (not explicit or env.get("AGENT_DOCS_CREATE") == "1")
    _check_root(root, (*protected, path.parent), create)
    if registered and (_directory_id(root) != record.get("directory_id")
                       or not checked_path(root / "questions.json").is_file()):
        raise DocsError("registration_invalid", "原资料位置或记录已变化，请先核对目录归属", 503)
    return Settings(source, root, workbench, registered, _program(env, record))


def register(project, source, database, data, codex=None, *, env=None):
    """One explicit local deployment action. Never initialize or migrate state."""
    env = os.environ if env is None else env
    source, db, protected, default, path = _layout(project, source, database, env)
    info = db.lstat()
    workbench = _workbench_id(source, db, (info.st_dev, info.st_ino), default.name)
    root = _absolute(data)
    _check_root(root, (*protected, path.parent), False)
    if not checked_path(root / "questions.json").is_file():
        raise DocsError("data_missing", "原资料目录缺少问答记录，请核对原位置", 503)
    atomic_json(path, {"workbench_id": workbench, "root": str(root), "directory_id": _directory_id(root),
                       "codex": str(_absolute(codex)) if codex is not None else None}, max_bytes=16384)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="登记已确认属于本工作台的原资料目录，不读取问答正文。")
    parser.add_argument("--source", required=True)
    parser.add_argument("--database", required=True)
    parser.add_argument("--data", required=True)
    parser.add_argument("--codex")
    parser.add_argument("--confirm-owner", action="store_true", required=True)
    args = parser.parse_args()
    try:
        register(Path(__file__).resolve().parents[2], args.source, args.database, args.data, args.codex)
    except DocsError as error:
        parser.error(str(error))
    except (OSError, ValueError):
        parser.error("无法登记，请检查本机路径和权限")
    print("原资料目录已登记。使用同一项目和工作台启动后，在资料问答页核对。")
