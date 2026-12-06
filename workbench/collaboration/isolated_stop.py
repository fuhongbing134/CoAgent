"""A5 arbitration for explicitly provisioned Windows test databases."""

import ctypes
import hashlib
import os
import sqlite3
import uuid
from contextlib import closing, contextmanager
from ctypes import wintypes
from pathlib import Path

from workbench.execution.managed_process import ManagedProcess


@contextmanager
def _mutex(name):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    signatures = {
        "CreateMutexW": ([wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE),
        "WaitForSingleObject": ([wintypes.HANDLE, wintypes.DWORD], wintypes.DWORD),
        "ReleaseMutex": ([wintypes.HANDLE], wintypes.BOOL),
        "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
    }
    for api, (arguments, result) in signatures.items():
        function = getattr(kernel, api)
        function.argtypes, function.restype = arguments, result
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        result = kernel.WaitForSingleObject(handle, 5000)
        if result == 258:
            raise TimeoutError("Stop arbitration mutex unavailable")
        if result not in (0, 128):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            yield result == 128
        finally:
            kernel.ReleaseMutex(handle)
    finally:
        kernel.CloseHandle(handle)


class IsolatedStop:
    """One managed attempt per job, with a durable budget reservation."""

    @classmethod
    def create(cls, path):
        if os.name != "nt":
            raise OSError("Windows stop arbitration requires Windows")
        path = Path(path)
        with path.open("xb"):
            pass
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""CREATE TABLE isolated_stop_jobs(
                job_id TEXT PRIMARY KEY, round_limit INTEGER NOT NULL,
                used INTEGER NOT NULL DEFAULT 0, stopped INTEGER NOT NULL DEFAULT 0,
                run_id TEXT, state TEXT, pid INTEGER, created INTEGER,
                resume_intent INTEGER NOT NULL DEFAULT 0,
                resumed INTEGER NOT NULL DEFAULT 0, outcome TEXT, exit_evidence TEXT)""")
        return cls(path)

    def __init__(self, path):
        if os.name != "nt":
            raise OSError("Windows stop arbitration requires Windows")
        self.path = Path(path).resolve(strict=True)
        info = self.path.stat()
        self.identity = (info.st_dev, info.st_ino)
        if not info.st_ino:
            raise ValueError("Stable database file identity required")
        with self._connect("ro") as db:
            if not db.execute("""SELECT 1 FROM sqlite_master
                WHERE type='table' AND name='isolated_stop_jobs'""").fetchone():
                raise ValueError("Not an isolated stop database")

    @contextmanager
    def _connect(self, mode="rw"):
        info = self.path.stat()
        if (info.st_dev, info.st_ino) != self.identity:
            raise ValueError("Isolated database identity changed")
        with closing(sqlite3.connect(self.path.as_uri() + f"?mode={mode}", uri=True)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def _lock(self, job_id):
        key = hashlib.sha256(repr((self.identity, job_id)).encode()).hexdigest()
        return _mutex("Global\\AgentLab.IsolatedStop." + key)

    @staticmethod
    def _job(db, job_id):
        row = db.execute("SELECT * FROM isolated_stop_jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return row

    def add_job(self, job_id, round_limit):
        if type(round_limit) is not int or round_limit < 1:
            raise ValueError("Positive round limit required")
        with self._lock(job_id), self._connect() as db:
            db.execute("INSERT INTO isolated_stop_jobs(job_id, round_limit) VALUES (?,?)",
                       (job_id, round_limit))

    def claim(self, job_id):
        with self._lock(job_id), self._connect() as db:
            job = self._job(db, job_id)
            if job["stopped"] or job["state"] is not None or job["used"] + 2 > job["round_limit"]:
                return None
            run_id = uuid.uuid4().hex
            db.execute("""UPDATE isolated_stop_jobs SET state='claimed', used=used+1, run_id=?
                WHERE job_id=?""", (run_id, job_id))
            return run_id

    def stop(self, job_id):
        with self._lock(job_id), self._connect() as db:
            self._job(db, job_id)
            db.execute("UPDATE isolated_stop_jobs SET stopped=1 WHERE job_id=?", (job_id,))

    def recover(self, job_id):
        with self._lock(job_id), self._connect("ro") as db:
            # Keep the original identity and budget. Even an abandoned mutex
            # cannot establish whether a dispatched attempt crossed ResumeThread.
            return dict(self._job(db, job_id))

    def dispatch(self, job_id, run_id, command, *, on_stage=None):
        if not run_id:
            return None
        with self._lock(job_id) as abandoned, self._connect() as db:
            job = self._job(db, job_id)
            if abandoned or job["stopped"] or job["run_id"] != run_id or job["state"] != "claimed":
                return None
            db.execute("UPDATE isolated_stop_jobs SET state='dispatched' WHERE job_id=?", (job_id,))

        @contextmanager
        def resume_guard():
            with self._lock(job_id) as abandoned:
                with self._connect() as db:
                    job = self._job(db, job_id)
                    permitted = not abandoned and not job["stopped"] and job["state"] == "dispatched"
                    if permitted:
                        db.execute("""UPDATE isolated_stop_jobs SET state='resume_intent', resume_intent=1
                            WHERE job_id=?""", (job_id,))
                yield permitted

        def created(process):
            with self._lock(job_id), self._connect() as db:
                db.execute("UPDATE isolated_stop_jobs SET pid=?, created=? WHERE job_id=?",
                           (process.pid, process.creation_filetime(), job_id))

        def stage(name, process):
            if name == "resume_succeeded":
                # The managed process still holds the resume guard here.
                with self._connect() as db:
                    db.execute("UPDATE isolated_stop_jobs SET state='resumed', resumed=1 WHERE job_id=?", (job_id,))
            elif on_stage:
                on_stage(name, process)

        def stopped():
            with self._connect("ro") as db:
                return bool(self._job(db, job_id)["stopped"])

        result = ManagedProcess().run(command, resume_guard=resume_guard, on_created=created,
                                      on_stage=stage, stop_requested=stopped, timeout=5)
        with self._lock(job_id), self._connect() as db:
            job = self._job(db, job_id)
            state = "settled" if result.exit_evidence in ("confirmed", "not_started") else "unknown"
            outcome = "cancelled" if job["stopped"] else result.outcome
            db.execute("""UPDATE isolated_stop_jobs SET state=?, outcome=?, exit_evidence=?
                WHERE job_id=? AND run_id=?""", (state, outcome, result.exit_evidence, job_id, run_id))
        return result
