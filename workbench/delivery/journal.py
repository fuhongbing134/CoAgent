"""Durable write intent. One user-local journal, independent of chat databases."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import time

from workbench.delivery.reader import Unavailable, require
from workbench.execution.local_directory import local_scope
from workbench.execution.service_instance import ServiceInstanceLock


def _fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def _check_path(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1
            and not getattr(info, 'st_file_attributes', 0) & 0x400, 'storage')


class Journal:
    """Serialize dispatch and reconciliation across workbench instances.

    The OS lock covers one short-lived request, never the human's review time.
    An interrupted process loses its lock but leaves its committed intent.
    """

    def __init__(self, target, *, directory=None):
        if directory is None:
            base = os.environ.get('LOCALAPPDATA')
            require(base and local_scope(base), 'storage')
            directory = Path(base) / 'CoAgent-Delivery'
        require(directory.is_absolute() and not directory.is_relative_to(Path(target.root)), 'storage')
        directory.mkdir(exist_ok=True, mode=0o700)
        self.directory = directory
        self.scope = local_scope(str(directory)) if os.name == 'nt' else directory.stat().st_ino
        require(self.scope, 'storage')
        self.path = directory / 'operations-v1.sqlite3'
        self.project = _fingerprint(os.path.normcase(str(Path(target.root))))
        self.repo = _fingerprint(target.repo.lower())
        self.binding = _fingerprint([target.identity, target.repo, target.account])

    @contextmanager
    def acquire(self):
        scope = local_scope(str(self.directory)) if os.name == 'nt' else self.directory.stat().st_ino
        require(scope == self.scope, 'storage')
        for suffix in ('', '.service.lock', '-journal', '-wal', '-shm'):
            _check_path(self.path.with_name(self.path.name + suffix))
        try:
            lock = ServiceInstanceLock(self.path)
            lock.__enter__()
        except (RuntimeError, OSError):
            raise Unavailable('busy') from None
        try:
            with closing(sqlite3.connect(self.path, timeout=1)) as db:
                db.row_factory = sqlite3.Row
                db.execute('PRAGMA trusted_schema = OFF')
                db.execute('PRAGMA synchronous = FULL')
                db.execute("""CREATE TABLE IF NOT EXISTS operations(
                    id INTEGER PRIMARY KEY, project TEXT NOT NULL, repo TEXT NOT NULL,
                    binding TEXT NOT NULL, action TEXT NOT NULL, evidence TEXT NOT NULL,
                    started INTEGER NOT NULL, verified INTEGER, result TEXT)""")
                yield db
        finally:
            lock.__exit__(None, None, None)

    def last(self, db):
        return db.execute("""SELECT * FROM operations WHERE project=? OR repo=?
                             ORDER BY verified IS NULL DESC, id DESC LIMIT 1""",
                          (self.project, self.repo)).fetchone()

    def start(self, db, action, evidence):
        # Evidence is supplied only by fixed host adapters. No preview, text or grant is persisted.
        encoded = json.dumps(evidence, ensure_ascii=True, allow_nan=False)
        require(len(encoded) <= 4096 and not set(evidence).intersection(
            ('message', 'title', 'body', 'paths', 'summary', 'token', 'preview_id', 'diff')), 'storage')
        with db:
            result = db.execute("""INSERT INTO operations(project,repo,binding,action,evidence,started)
                                   VALUES(?,?,?,?,?,?)""", (self.project, self.repo, self.binding,
                                                            action, encoded, int(time.time())))
            return result.lastrowid

    def _pending(self, db, operation_id):
        row = db.execute("""SELECT action,evidence FROM operations
                            WHERE id=? AND binding=? AND verified IS NULL""",
                         (operation_id, self.binding)).fetchone()
        require(row is not None, 'storage')
        return row['action'], json.loads(row['evidence'])

    def record_pr(self, db, operation_id, number):
        # Keep the create response distinct from a later observation, even across a restart.
        with db:
            action, evidence = self._pending(db, operation_id)
            require(action == 'pr' and type(number) is int and number > 0
                    and 'pr_number' not in evidence, 'storage')
            evidence['pr_number'] = number
            self._update(db, operation_id, evidence)

    def finish(self, db, operation_id, message, *, status='verified', number=None):
        with db:
            action, evidence = self._pending(db, operation_id)
            require(status in ('verified', 'denied', 'observed'), 'storage')
            if action == 'pr' and status != 'denied':
                require(type(number) is int and number > 0, 'storage')
                if status == 'verified':
                    require(evidence.get('pr_number') == number, 'storage')
                else:
                    require('pr_number' not in evidence, 'storage')
                    evidence['observed_number'] = number
            else:
                require(number is None and 'pr_number' not in evidence, 'storage')
            evidence['result_status'] = status
            self._update(db, operation_id, evidence, message)

    def _update(self, db, operation_id, evidence, message=None):
        encoded = json.dumps(evidence, ensure_ascii=True, allow_nan=False)
        require(len(encoded) <= 4096, 'storage')
        verified = int(time.time()) if message is not None else None
        result = db.execute("""UPDATE operations SET evidence=?, verified=?, result=?
                               WHERE id=? AND binding=? AND verified IS NULL""",
                            (encoded, verified, message, operation_id, self.binding))
        require(result.rowcount == 1, 'storage')
