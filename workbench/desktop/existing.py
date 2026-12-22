"""Pin the existing desktop workspace and SQLite file without provisioning them."""

from contextlib import ExitStack, closing, contextmanager
from contextvars import ContextVar
import ctypes
from pathlib import Path
import re
import sqlite3
import stat

from workbench.execution.local_directory import local_scope
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.storage.database_schema import _check_tables, require_current
from workbench.storage.schema_definition import (
    SCHEMA_SQL, EXECUTION_SCHEMA_SQL, ATTEMPT_SCHEMA_SQL, DEADLINE_SCHEMA_SQL, RECOVERY_SCHEMA_SQL,
)


_binding = ContextVar("desktop_binding", default=None)


def identity(path) -> tuple[int, int]:
    """Read the local identity before resolving aliases or opening SQLite."""
    path = Path(path)
    if not local_scope(str(path.parent)) or ":" in path.name or path.name == "..":
        raise ValueError("Expected a local path without aliases")
    info = path.lstat()
    if not info.st_ino or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError("Unverified path identity")
    if not stat.S_ISDIR(info.st_mode) and (
            not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_size):
        raise ValueError("Expected a nonempty regular file without hard links")
    return info.st_dev, info.st_ino


def _hold(stack, path, directory):
    from workbench.adapters import workspace_files_windows as win

    # Read data / list directory prompts Windows to enforce sharing. Keep reads
    # and writes available to SQLite, but exclude DELETE access (rename/replace).
    handle = win.kernel.CreateFileW(
        str(path), win.READ_ATTRIBUTES | 1, win.SHARE_READ | win.SHARE_WRITE,
        None, 3, 0x02000000 | win.OPEN_REPARSE_POINT, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    stack.callback(win.kernel.CloseHandle, handle)
    if win.check_handle(handle, directory=directory) != path:
        raise ValueError("Opened path differs from its selected name")


@contextmanager
def guard_history(binding):
    """Pin the confirmed root and its parents before any history directory is created."""
    with ExitStack() as stack:
        try:
            path, *expected = binding
            path = Path(path)
            if identity(path) != tuple(expected):
                raise ValueError("Unexpected history root")
            for parent in reversed(path.parents):
                _hold(stack, parent, True)
            _hold(stack, path, True)
            enabled = identity(path) == tuple(expected)
        except (OSError, ValueError, RuntimeError):
            enabled = False
        yield enabled


@contextmanager
def guard_existing(database, expected_db, project, expected_project):
    """Hold the path chains and a shared migration permit for this service."""
    project, database = Path(project), Path(database)
    with ExitStack() as stack:
        held = set()
        for path, expected, directory in (
                (project, tuple(expected_project), True), (database, tuple(expected_db), False)):
            if identity(path) != expected:
                raise ValueError("The selected project or database has changed")
            for parent in reversed(path.parents):
                if parent not in held:
                    _hold(stack, parent, True)
                    held.add(parent)
            _hold(stack, path, directory)
            if identity(path) != expected:
                raise ValueError("Identity changed while binding desktop paths")

        for suffix in (".service.lock", ".migration.lock", "-journal", "-wal", "-shm"):
            try:
                info = database.with_name(database.name + suffix).lstat()
            except FileNotFoundError:
                continue
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                    or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Unsafe database sidecar")
        stack.enter_context(MigrationBarrier(database))
        token = _binding.set((database, tuple(expected_db), project, tuple(expected_project)))
        stack.callback(_binding.reset, token)
        yield


# These v1 writes use INSERT ... VALUES without column names in collaboration
# actions, lifecycle, service and worker dispatch. Even nullable additions break them.
_POSITIONAL = {"collab_bindings", "collab_operations", "collab_user_updates",
               "collab_authorizations", "collaboration_entry_results"}


def _columns(db, table):
    columns = {}
    for _, name, kind, required, default, pk, hidden in db.execute(
            "SELECT * FROM pragma_table_xinfo(?)", (table,)):
        if table == "collab_lifecycle" and name == "round_limit":
            # LifecycleStore supplies the limit explicitly, including on older stores.
            default = None
        columns[name] = (kind, required, default, pk, hidden)
    return columns


def _can_omit(name, column):
    _, required, default, _, hidden = column
    if hidden or name.lower() == "rowid":
        return False
    if default is None or default.strip().upper() == "NULL":
        return not required
    # Recognize literals and SQLite clock defaults. Never evaluate a database's
    # expressions to guess whether a NOT NULL extension can be left out.
    return re.fullmatch(
        r"""'(?:''|[^'])*'|"(?:""|[^"])*"|x'(?:[0-9a-f]{2})*'|true|false|current_(date|time|timestamp)"""
        r"|[+-]?(?:0x[0-9a-f]+|(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)",
        default.strip(), re.IGNORECASE) is not None


def _write_clauses(sql):
    # SQLite exposes neither CHECK expressions nor conflict policies via PRAGMA.
    # Compare the project's clauses ignoring whitespace, comments and keyword
    # case, but preserve string values (including parentheses in literals).
    tokens = re.findall(r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|\[[^]]*\]"""
                        r"|`(?:``|[^`])*`|\w+|\S", sql, re.DOTALL)
    clauses, check, depth = set(), [], 0
    for token in tokens:
        if token.startswith(("--", "/*")):
            continue
        if not token.startswith("'"):
            token = token.lower()
        if check or token == "check":
            check.append(token)
            depth += (token == "(") - (token == ")")
            if len(check) > 1 and depth == 0:
                clauses.add(tuple(check))
                check.clear()
        elif token in ("autoincrement", "conflict", "collate"):
            clauses.add(token)
    return clauses


def _constraints(db, table, collations):
    sql, = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
    # A missing rowid breaks chronological reads. STRICT can reject writes
    # accepted by the original declarations.
    flags = db.execute("SELECT wr,strict FROM pragma_table_list WHERE schema='main' AND name=?",
                       (table,)).fetchone()
    indexes = set()
    for index, unique, partial in db.execute('SELECT name,"unique",partial FROM pragma_index_list(?)',
                                             (table,)):
        keys = tuple(db.execute('SELECT name,coll FROM pragma_index_xinfo(?) WHERE "key"=1 ORDER BY seqno',
                                (index,)))
        # SQLite can read the schema without a collation registered only by
        # the index creator, but maintaining that index would fail on writes.
        if any(coll.lower() not in collations for _, coll in keys):
            raise RuntimeError("Incompatible workbench index collation: " + table)
        # Even a non-unique expression or predicate can fail on a write.
        if unique or partial or any(column is None for column, _ in keys):
            indexes.add((unique, partial, keys))
    foreign = {row[1:] for row in db.execute("SELECT * FROM pragma_foreign_key_list(?)", (table,))}
    return flags, indexes, foreign, _write_clauses(sql)


def _check_write_contract(db):
    # _check_tables verifies table presence and the v3–5 column contracts.
    # Use only the trusted project DDL, including v5's additions to execution_domains.
    tables = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
    collations = {name.lower() for _, name in db.execute("PRAGMA collation_list")}
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA_SQL + EXECUTION_SCHEMA_SQL)
        base = {name for name, in reference.execute(tables)}
        reference.executescript(ATTEMPT_SCHEMA_SQL + DEADLINE_SCHEMA_SQL + RECOVERY_SCHEMA_SQL)
        for name, in reference.execute(tables):
            expected, actual = _columns(reference, name), _columns(db, name)
            if name in base and not expected.items() <= actual.items():
                raise RuntimeError("Incompatible workbench columns: " + name)
            if name in _POSITIONAL and tuple(expected) != tuple(actual):
                raise RuntimeError("Incompatible positional write: " + name)
            if any(not _can_omit(key, actual[key]) for key in actual.keys() - expected.keys()):
                raise RuntimeError("Incompatible workbench extension: " + name)
            if _constraints(db, name, collations) != _constraints(reference, name, collations) or db.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='trigger' AND tbl_name=? COLLATE NOCASE",
                    (name,)).fetchone():
                raise RuntimeError("Incompatible workbench constraints: " + name)


def initialize_existing(db_path):
    """Called under the execution-service lock, before any business write."""
    bound = _binding.get()
    path = Path(db_path)
    if bound is None:
        raise RuntimeError("No active desktop database guard")
    database, db_id, project, project_id = bound
    if path != database or identity(path) != db_id or identity(project) != project_id:
        raise RuntimeError("No matching desktop database guard")
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        require_current(db)
        _check_tables(db)
        _check_write_contract(db)
