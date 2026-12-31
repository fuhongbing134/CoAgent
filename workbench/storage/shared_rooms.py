"""Managed shared rooms. Settings and the first message commit together."""

import sqlite3
import threading
import unicodedata
from contextlib import closing, contextmanager, nullcontext

# One project per desktop child. The process serving local tools takes this
# same lock before checking the live room revision and performing one action.
permission_lock = threading.RLock()
_binding = ""
_state_lock = threading.Lock()
_updating = set()
_unconfirmed = set()
_MODES = ("none", "read", "project")
_FIELDS = "room, title, title_revision, mode, revision"
_CHANGED = "对话设置已变化，请刷新后核对名称和文件权限。"


def bind(binding):
    global _binding
    _binding = binding


def _create(db):
    db.execute("""CREATE TABLE IF NOT EXISTS shared_room_settings (
        project TEXT NOT NULL, room TEXT NOT NULL, title TEXT NOT NULL,
        title_revision INTEGER NOT NULL, mode TEXT NOT NULL, revision INTEGER NOT NULL,
        PRIMARY KEY (project, room))""")


def _exists(db, table="shared_room_settings"):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def _has_messages(db, room):
    return db.execute("""SELECT 1 FROM workbench_messages WHERE conversation_id=?
                      UNION ALL SELECT 1 FROM messages WHERE conversation_id=? LIMIT 1""",
                      (room, room)).fetchone()


def _title(value):
    if not isinstance(value, str) or len(value.strip()) > 80 or any(
        unicodedata.category(char).startswith("C") or unicodedata.category(char) in ("Zl", "Zp")
        for char in value.strip()
    ):
        raise ValueError("名称最多 80 个字符，请勿使用控制字符。")
    return value.strip()


def _metadata(row):
    room, title, names, mode, revision = row
    if (type(names) is not int or names < 0 or type(revision) is not int or revision < 0
            or mode not in _MODES or (revision == 0 and mode != 'none')):
        raise ValueError("对话设置无法核实，文件工具已停用。")
    return dict(room_title=_title(title), title_revision=names, room_mode=mode, room_revision=revision)


def _read(db, room):
    if _exists(db):
        row = db.execute(f"SELECT {_FIELDS} FROM shared_room_settings WHERE project=? AND room=?",
                         (_binding, room)).fetchone()
        if row:
            return _metadata(row)
    return dict(room_title="", title_revision=0, room_mode="none", room_revision=0)


def summaries(db):
    result = {}
    if _exists(db):
        for row in db.execute(f"SELECT {_FIELDS} FROM shared_room_settings WHERE project=?", (_binding,)):
            try:
                data = _metadata(row)
                result[row[0]] = data
            except ValueError:
                result[row[0]] = dict(room_invalid=True, room_mode='none')
    held = set()
    if _exists(db, "shared_room_pending"):
        held.update(row[0] for row in db.execute("SELECT room FROM shared_room_pending WHERE project=?", (_binding,)))
    with _state_lock:
        held.update(room for binding, room in _updating | _unconfirmed if binding == _binding)
    for room in held:
        result.setdefault(room, {}).update(room_mode='none', room_unconfirmed=True)
    return result


def _pending(db, key):
    return _exists(db, "shared_room_pending") and db.execute(
        "SELECT 1 FROM shared_room_pending WHERE project=? AND room=?", key).fetchone()


def _checked(db, room, rev, expected):
    data = _read(db, room)
    if not _has_messages(db, room) or data[rev] != expected:
        raise ValueError(_CHANGED)
    return data


def _mark_pending(connect, key, revision):
    # Commit this hold independently. If the process stops before the second
    # transaction commits, the next process still has to verify this room.
    with closing(connect(timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        _checked(db, key[1], "room_revision", revision)
        prior = bool(_pending(db, key))
        db.execute("""CREATE TABLE IF NOT EXISTS shared_room_pending (
            project TEXT NOT NULL, room TEXT NOT NULL, PRIMARY KEY (project, room))""")
        db.execute("INSERT OR IGNORE INTO shared_room_pending VALUES (?,?)", key)
    return prior


@contextmanager
def _changing_permission(connect, key, revision):
    # Block new calls immediately, including while a previously admitted action
    # finishes. Do not hold the state lock when waiting for that action.
    with _state_lock:
        if key in _updating:
            raise ValueError("正在更新文件权限，请稍后刷新核对。")
        _updating.add(key)
        held = key in _unconfirmed
    try:
        try:
            pending = _mark_pending(connect, key, revision)
        except (sqlite3.Error, OSError) as error:
            with _state_lock:
                _unconfirmed.add(key)
            raise ValueError("本次未修改原权限，无法确认待核对记录已保存。本次运行暂停文件工具，请检查存储后重新设置。") from error
        # No database transaction is held while waiting for an admitted tool.
        with permission_lock:
            yield held or pending
    except (sqlite3.Error, OSError):
        with _state_lock:
            _unconfirmed.add(key)
        raise
    else:
        with _state_lock:
            _unconfirmed.discard(key)
    finally:
        with _state_lock:
            _updating.discard(key)


def permission(db, room):
    with _state_lock:
        if (_binding, room) in _updating or (_binding, room) in _unconfirmed:
            raise ValueError("对话权限保存结果待核实，请重新设置。")
    if _pending(db, (_binding, room)):
        raise ValueError("对话权限保存结果待核实，请重新设置。")
    data = _read(db, room)
    return data["room_mode"], data["room_revision"]


def receipt(connect, payload):
    """A lost response must never cause an automatic resubmission."""
    room, request = payload.get("conversation_id"), payload.get("request_id")
    if (set(payload) != {"conversation_id", "request_id"}
            or not isinstance(room, str) or not 1 <= len(room) <= 200 or not room.isprintable()
            or not isinstance(request, str) or not 16 <= len(request) <= 96 or not request.isascii()):
        raise ValueError("请核对原共享对话及发送记录。")
    with closing(connect(timeout=5)) as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='shared_requests'").fetchone():
            row = db.execute("SELECT 1 FROM shared_requests WHERE room=? AND request_id=?", (room, request))
            return {"accepted": bool(row.fetchone())}
        return {"accepted": False}


def admit(db, room, payload):
    """After receipt replay checks, still inside the message write transaction."""
    if 'room_mode' not in payload:
        # Legacy explicit file requests are only supported on a pristine room.
        if permission(db, room) != ('none', 0) or (
                payload.get('files_mode', 'none') != 'none' and _has_messages(db, room)):
            raise ValueError("请刷新页面并核对本对话的文件权限。")
        return
    mode, revision = payload['room_mode'], payload.get('room_revision')
    if mode not in _MODES or type(revision) is not int:
        raise ValueError(_CHANGED)
    stored = permission(db, room)
    if 'room_title' in payload:
        if revision != 1 or _has_messages(db, room) or stored != ('none', 0):
            raise ValueError(_CHANGED)
        title = _title(payload['room_title'])
        _create(db)
        db.execute("INSERT INTO shared_room_settings VALUES (?,?,?,1,?,1)", (_binding, room, title, mode))
    elif stored != (mode, revision):
        raise ValueError(_CHANGED)


def save(connect, payload):
    """Update one setting. A late title edit must never restore old permissions."""
    room = payload.get("conversation_id")
    if not isinstance(room, str) or not 1 <= len(room) <= 200 or not room.isprintable():
        raise ValueError("请选择有效的共享对话。")
    rename = 'room_title' in payload
    field, rev = ('room_title', 'title_revision') if rename else ('room_mode', 'room_revision')
    if set(payload) != {'conversation_id', field, rev} or type(payload[rev]) is not int:
        raise ValueError(_CHANGED)
    value = _title(payload[field]) if rename else payload[field]
    if not rename and value not in _MODES:
        raise ValueError("请选择有效的文件权限。")
    key = (_binding, room)
    guard = nullcontext() if rename else _changing_permission(connect, key, payload[rev])
    with guard as reverify:
        with closing(connect(timeout=5)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            data = _checked(db, room, rev, payload[rev])
            if data[field] != value or reverify:
                data[field] = value
                data[rev] += 1
                _create(db)
                db.execute("INSERT OR REPLACE INTO shared_room_settings VALUES (?,?,?,?,?,?)",
                           (*key, data['room_title'], data['title_revision'], data['room_mode'], data['room_revision']))
            if not rename:
                db.execute("DELETE FROM shared_room_pending WHERE project=? AND room=?", key)
    return data
