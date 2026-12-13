"""C2 persistence boundary helpers. No business database or prompt access."""
import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path


class DocsError(ValueError):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code = code
        self.status = status


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    data = value if isinstance(value, bytes) else canonical(value).encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def checked_path(path):
    """Reject aliases before resolving; trusted roots still need OS ownership."""
    path = Path(os.path.abspath(Path(path).expanduser()))
    for part in [*reversed(path.parents), path]:
        try:
            info = part.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise DocsError("path_alias", "资料数据路径不允许链接或重解析别名")
        if part == path and stat.S_ISREG(info.st_mode) and info.st_nlink != 1:
            raise DocsError("path_alias", "资料数据文件不允许硬链接")
    return path


def strict_json(text):
    def object_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result

    def constant(_value):
        raise ValueError("Non-finite JSON number")

    value = json.loads(text, object_pairs_hook=object_pairs, parse_constant=constant)
    canonical(value).encode("utf-8")  # Reject escaped, unpaired Unicode surrogates.
    return value


def atomic_json(path, value, *, max_bytes=None):
    encoded = canonical(value).encode("utf-8")
    if max_bytes is not None and len(encoded) > max_bytes:
        raise DocsError("state_capacity", "资料历史达到存储预算；原记录可查看，请提高预算或选择新运行目录", 507)
    path = checked_path(path)
    checked_path(path.parent).mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".c2-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        checked_path(path)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_json(path, *, max_bytes=8 * 1024 * 1024):
    path = checked_path(path)
    if path.stat().st_size > max_bytes:
        raise DocsError("state_too_large", "资料状态超过读取预算", 503)
    try:
        return strict_json(path.read_text(encoding="utf-8"))
    except (UnicodeError, ValueError) as error:
        raise DocsError("state_corrupt", "资料状态损坏，已停止该操作", 503) from error
