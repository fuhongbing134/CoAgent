"""Private API transcript for one workbench. No CLI messages, credentials or streams."""
from contextlib import ExitStack, closing, contextmanager
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import threading

from workbench.execution.service_instance import ServiceInstanceLock


class HistoryError(RuntimeError):
    """Only fixed messages safe for the local UI cross this boundary."""


_TERMINAL = ('completed', 'failed', 'stopped', 'incomplete', 'interrupted')
_ACTIVE = "status IN ('accepted','running')"
_USAGE = ('prompt_tokens', 'completion_tokens', 'total_tokens')
_SCHEMA = (
    "CREATE TABLE owner (id INTEGER PRIMARY KEY CHECK(id=1), physical_id TEXT NOT NULL)",
    """CREATE TABLE chats (
        ordinal INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL, created_at TEXT NOT NULL, latest_at TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE turns (
        cid TEXT NOT NULL REFERENCES chats(id) ON DELETE CASCADE, seq INTEGER NOT NULL,
        request_id TEXT NOT NULL UNIQUE, question TEXT NOT NULL, answer TEXT NOT NULL DEFAULT '',
        model TEXT NOT NULL, effort TEXT NOT NULL, reported_model TEXT,
        prompt_tokens INTEGER, completion_tokens INTEGER, total_tokens INTEGER,
        status TEXT NOT NULL CHECK(status IN
            ('accepted','running','completed','failed','stopped','incomplete','interrupted')),
        reason TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, PRIMARY KEY(cid,seq),
        CHECK((status='completed')=(length(answer)>0))
    )""",
    # One generation across all tabs and conversations, even before sending.
    "CREATE UNIQUE INDEX one_inflight ON turns((1)) WHERE " + _ACTIVE,
)
_SUMMARY = """SELECT id, CASE WHEN title='' THEN '新对话 '||ordinal ELSE title END AS title,
    revision,latest_at, (SELECT coalesce(max(seq),0) FROM turns WHERE cid=chats.id) AS count
    FROM chats"""


def _now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def _check_paths(path):
    # The caller validates the resolved application-data root. A packaged
    # Windows application may use a redirected parent for that root.
    for item in (path.parent, path, path.with_name(path.name + '.service.lock')):
        try:
            info = item.lstat()
        except FileNotFoundError:
            continue
        if (stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                or (item != path.parent and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1))):
            raise HistoryError('历史存储位置不允许链接或别名，请检查数据目录。')


def _counts(usage):
    # Never serialize a provider object. Missing or inconsistent totals are unknown.
    if isinstance(usage, dict):
        values = tuple(usage.get(k) for k in _USAGE)
        if all(type(n) is int and 0 <= n < 2**53 for n in values) and values[0] + values[1] == values[2]:
            return values
    return None, None, None


class History:
    """One locked partition, serialized short transactions, no network activity."""

    def __init__(self, root: Path, identity: tuple[int, int]):
        root = Path(root)
        if (not root.is_absolute() or not isinstance(identity, tuple) or len(identity) != 2
                or any(type(n) is not int or n < 0 for n in identity) or not identity[1]):
            raise HistoryError('无法确认工作台身份或历史目录，未打开历史。')
        self._lock = threading.Lock()
        self._closed = False
        self._recovery_failed = False
        try:
            self.path = root.parent.resolve() / root.name / 'history.sqlite3'
            _check_paths(self.path)
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with ExitStack() as stack:
                stack.enter_context(ServiceInstanceLock(self.path))
                new = not self.path.exists()
                if new:
                    os.close(os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                self._db = stack.enter_context(closing(sqlite3.connect(
                    self.path.as_uri() + '?mode=rw', uri=True, check_same_thread=False, timeout=2)))
                self._db.row_factory = sqlite3.Row
                self._db.execute("PRAGMA foreign_keys=ON")
                self._db.execute("PRAGMA trusted_schema=OFF")
                self._open(new, f'{identity[0]}:{identity[1]}')
                self._resources = stack.pop_all()
        except HistoryError:
            raise
        except (OSError, RuntimeError, sqlite3.Error, ValueError):
            raise HistoryError('历史库被占用或无法打开，请检查数据目录和工作台实例。') from None

    def _open(self, new, owner):
        db = self._db
        if new:
            with db:
                db.execute('BEGIN IMMEDIATE')
                for statement in _SCHEMA:
                    db.execute(statement)
                db.execute("PRAGMA user_version=1")
                db.execute("INSERT INTO owner VALUES (1,?)", (owner,))
            return
        # Never initialize, migrate or recover an unrecognized file.
        schema = {row[0] for row in db.execute(
            "SELECT sql FROM sqlite_schema WHERE name NOT GLOB 'sqlite_*' AND sql IS NOT NULL")}
        if db.execute("PRAGMA user_version").fetchone()[0] != 1 or schema != set(_SCHEMA):
            raise HistoryError('历史库版本或结构不匹配，请检查数据目录。')
        current = db.execute("SELECT physical_id FROM owner WHERE id=1").fetchone()
        if not current or current[0] != owner:
            raise HistoryError('历史所属工作台已变化，请核对数据位置。')
        # Only this service owns the lock. An unfinished row is never replayed.
        pending = db.execute("SELECT cid, request_id FROM turns WHERE " + _ACTIVE).fetchone()
        if pending:
            try:
                self.finish(*pending, 'interrupted', reason='上次工作台中断，未自动重发，用量可能未知。')
            except HistoryError:
                # A verified but unwritable history can still be read. Do not
                # present a previous instance's call as a live generation.
                self._recovery_failed = True

    def _turn(self, row):
        data = dict(row)
        usage = {k: data.pop(k) for k in _USAGE}
        data['usage'] = usage if _counts(usage)[0] is not None else None
        if self._recovery_failed and data['status'] in ('accepted', 'running'):
            data.update(status='interrupted', reason='上次工作台已中断，状态未能保存，未自动重发。')
        return data

    def close(self):
        with self._lock:
            self._closed = True
            self._resources.close()

    @contextmanager
    def _access(self, write=False):
        with self._lock:
            if self._closed:
                raise HistoryError('历史服务已关闭。')
            if write and self._recovery_failed:
                raise HistoryError('未能保存上次中断状态，历史暂时只读。请检查存储后重启工作台。')
            try:
                with self._db as db:
                    if write:
                        db.execute("BEGIN IMMEDIATE")
                    yield db
            except (sqlite3.Error, OverflowError, UnicodeError) as error:
                if getattr(error, 'sqlite_errorcode', None) == sqlite3.SQLITE_CONSTRAINT_UNIQUE:
                    raise HistoryError('请求重复或仍在处理中，请刷新历史。') from None
                raise HistoryError('历史读写失败，请检查本地存储。') from None

    @staticmethod
    def _chat(db, cid):
        row = db.execute(_SUMMARY + " WHERE id=?", (cid,)).fetchone()
        if not row:
            raise HistoryError('对话不存在或已删除，请刷新。')
        return dict(row)

    def create(self, title):
        cid, now = 'api:' + secrets.token_hex(16), _now()
        with self._access(write=True) as db:
            db.execute("INSERT INTO chats(id,title,created_at,latest_at) VALUES(?,?,?,?)",
                       (cid, title.strip(), now, now))
            return self._chat(db, cid)

    def list_chats(self):
        with self._access() as db:
            return [dict(row) for row in db.execute(_SUMMARY + " ORDER BY latest_at DESC,ordinal DESC")]

    def chat(self, cid):
        with self._access() as db:
            return self._chat(db, cid)

    def _page(self, cid, before, limit, completed):
        if (type(limit) is not int or not 1 <= limit <= 50
                or before is not None and (type(before) is not int or not 1 <= before < 2**53)):
            raise HistoryError('历史分页参数无效。')
        with self._access() as db:
            self._chat(db, cid)
            query = "SELECT * FROM turns WHERE cid=? AND seq<?"
            if completed:
                query += " AND status='completed'"
            rows = db.execute(query + " ORDER BY seq DESC LIMIT ?", (cid, before or 2**53, limit))
            return [self._turn(row) for row in rows][::-1]

    def turns(self, cid, before=None, limit=50):
        return self._page(cid, before, limit, False)

    def recent(self, cid, limit=5):
        return self._page(cid, None, limit, True)

    def turn(self, cid, rid):
        with self._access() as db:
            row = db.execute("SELECT * FROM turns WHERE cid=? AND request_id=?", (cid, rid)).fetchone()
            return self._turn(row) if row else None

    def reminder_status(self, cid, rid):
        """Read only the status on the already verified handle, without holding up exit."""
        if not self._lock.acquire(timeout=.05):
            raise HistoryError('历史库正在使用。')
        try:
            if self._closed:
                raise HistoryError('历史服务已关闭。')
            db = self._db
            previous = db.execute("PRAGMA busy_timeout").fetchone()[0]
            try:
                db.execute("PRAGMA busy_timeout=50")
                row = db.execute("SELECT status FROM turns WHERE cid=? AND request_id=?", (cid, rid)).fetchone()
                return row[0] if row else None
            finally:
                db.execute(f"PRAGMA busy_timeout={previous}")
        finally:
            self._lock.release()

    @staticmethod
    def _check_revision(db, cid, revision):
        row = History._chat(db, cid)
        if type(revision) is not int or revision != row['revision']:
            raise HistoryError('对话已更新，请刷新后再确认。')
        return row['count']

    @staticmethod
    def _advance(db, cid):
        db.execute("UPDATE chats SET revision=revision+1,latest_at=? WHERE id=?", (_now(), cid))

    def begin(self, cid, revision, rid, question, model, effort):
        with self._access(write=True) as db:
            seq = self._check_revision(db, cid, revision) + 1
            db.execute("""INSERT INTO turns(cid,seq,request_id,question,model,effort,status,created_at)
                          VALUES (?,?,?,?,?,?,'accepted',?)""", (cid, seq, rid, question, model, effort, _now()))
            self._advance(db, cid)
            return self._turn(db.execute("SELECT * FROM turns WHERE request_id=?", (rid,)).fetchone())

    def mark_sending(self, cid, rid):
        with self._access(write=True) as db:
            return bool(db.execute("""UPDATE turns SET status='running'
                WHERE cid=? AND request_id=? AND status='accepted'""", (cid, rid)).rowcount)

    def finish(self, cid, rid, status, *, answer='', reported_model=None, usage=None, reason=''):
        if status not in _TERMINAL or (status == 'completed' and not answer.strip()):
            raise HistoryError('回答状态或正文无效。')
        if status != 'completed':
            answer = ''
        # Conditional update and revision change commit together, so a late
        # success cannot publish an answer after stop or resurrect a deleted chat.
        state = "status='running'" if status == 'completed' else _ACTIVE
        with self._access(write=True) as db:
            changed = db.execute("""UPDATE turns SET status=?,answer=?,reported_model=?,
                prompt_tokens=?,completion_tokens=?,total_tokens=?,reason=?
                WHERE cid=? AND request_id=? AND """ + state,
                (status, answer, reported_model, *_counts(usage), reason, cid, rid)).rowcount
            if changed:
                self._advance(db, cid)
            return bool(changed)

    def delete(self, cid, revision):
        with self._access(write=True) as db:
            self._check_revision(db, cid, revision)
            if db.execute("SELECT 1 FROM turns WHERE cid=? AND " + _ACTIVE, (cid,)).fetchone():
                raise HistoryError('请先结束当前回答，再删除对话。')
            db.execute("DELETE FROM chats WHERE id=?", (cid,))
