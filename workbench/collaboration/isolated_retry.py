"""Script-only A3 execution on a dedicated, explicitly initialized database."""

import json
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from workbench.collaboration.collaboration_entry import parse_entry_response
from workbench.collaboration.collaboration_service import CollaborationService


@dataclass(frozen=True)
class Attempt:
    database_id: str
    job_id: str
    task_id: str
    number: int
    call_id: str
    run_id: str
    fixture_version: str


@dataclass(frozen=True)
class TemporaryResourceFailure:
    attempt: Attempt
    process_not_created: bool
    write_scope_clean: bool
    preflight_not_run: bool
    external_actions_not_run: bool

    def permits_retry(self, attempt):
        return self.attempt == attempt and all(value is True for value in (
            self.process_not_created, self.write_scope_clean,
            self.preflight_not_run, self.external_actions_not_run,
        ))


class IsolatedRetryService(CollaborationService):
    """Drive a fixed collaboration plan one scripted attempt per call to drive."""

    @classmethod
    def create(cls, path, script, clock_ms, *, fixture_version):
        Path(path).touch(exist_ok=False)
        return cls(path, script, clock_ms, fixture_version=fixture_version, _create=True)

    def __init__(self, path, script, clock_ms, *, fixture_version, _create=False):
        if not callable(script) or not callable(clock_ms) or not fixture_version:
            raise ValueError("A scripted transport, clock and fixture version are required")
        if not _create:
            # Check the marker without running migrations on an unrelated database.
            with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
                table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='isolated_retry_database'").fetchone()
                marker = db.execute("SELECT version FROM isolated_retry_database").fetchone() if table else None
                if marker != (fixture_version,):
                    raise ValueError("Not the requested isolated retry database")
        super().__init__(path, script, lambda _: True)
        self.clock_ms = clock_ms
        self.fixture_version = fixture_version
        with self.store.transaction() as db:
            if _create:
                db.execute("CREATE TABLE isolated_retry_database(id TEXT PRIMARY KEY, version TEXT NOT NULL)")
                db.execute("INSERT INTO isolated_retry_database VALUES (?,?)", (uuid.uuid4().hex, fixture_version))
                db.execute("""CREATE TABLE isolated_retry_attempts(
                    job_id TEXT, task_id TEXT, number INTEGER, call_id TEXT UNIQUE, run_id TEXT UNIQUE,
                    state TEXT NOT NULL, eligible_at INTEGER, evidence TEXT,
                    PRIMARY KEY(job_id, task_id, number))""")
            self.database_id = db.execute("SELECT id FROM isolated_retry_database").fetchone()[0]

    def _eligible(self, db, job_id, task, plan):
        auth = db.execute("SELECT targets FROM collab_authorizations WHERE job_id=?", (job_id,)).fetchone()
        targets = json.loads(auth[0]) if auth else []
        completed = {row[0] for row in db.execute(
            "SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
        return (task["state"] == "pending"
                and (task["agent_id"] == plan["owner_id"] or task["agent_id"] in targets)
                and set(json.loads(task["deps"])) <= completed)

    def _claim(self, job_id):
        with self.store.transaction() as db:
            job = self.store._job(db, job_id)
            if job["stopped"]:
                return None
            _, life, plan = self.store._life(db, job_id)
            if life["phase"] != "working":
                return None
            active = db.execute("""SELECT * FROM isolated_retry_attempts
                WHERE job_id=? AND state IN ('claimed','started')""", (job_id,)).fetchone()
            if active:
                task = db.execute("SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?",
                                  (job_id, active["task_id"])).fetchone()
                if active["state"] == "claimed" and self._eligible(db, job_id, task, plan):
                    return task, self._identity(active)
                return None
            tasks = db.execute("SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid", (job_id,)).fetchall()
            for task in tasks:
                prior = db.execute("""SELECT * FROM isolated_retry_attempts
                    WHERE job_id=? AND task_id=? ORDER BY number DESC LIMIT 1""",
                    (job_id, task["task_id"])).fetchone()
                if not self._eligible(db, job_id, task, plan):
                    continue
                if prior and (prior["eligible_at"] is None or self.clock_ms() < prior["eligible_at"]):
                    continue
                if life["used"] + 3 > life["round_limit"]:
                    return None
                attempt = Attempt(self.database_id, job_id, task["task_id"],
                                  prior["number"] + 1 if prior else 0,
                                  uuid.uuid4().hex, uuid.uuid4().hex, self.fixture_version)
                self.store._reserve(db, job_id, [(attempt.call_id, task["agent_id"], "collaborator")])
                db.execute("INSERT INTO isolated_retry_attempts VALUES (?,?,?,?,?,'claimed',NULL,NULL)",
                           (job_id, attempt.task_id, attempt.number, attempt.call_id, attempt.run_id))
                return task, attempt

    def _identity(self, row):
        return Attempt(self.database_id, row["job_id"], row["task_id"], row["number"],
                       row["call_id"], row["run_id"], self.fixture_version)

    def _can_start(self, db, attempt, task):
        job = self.store._job(db, attempt.job_id)
        if job["stopped"]:
            return False
        _, life, plan = self.store._life(db, attempt.job_id)
        current = db.execute("SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?",
                             (attempt.job_id, task["task_id"])).fetchone()
        return life["phase"] == "working" and self._eligible(db, attempt.job_id, current, plan)

    def _drive(self, job_id):
        claimed = self._claim(job_id)
        if claimed is None:
            return
        task, attempt = claimed
        with self.store.transaction() as db:
            if not self._can_start(db, attempt, task):
                return
            changed = db.execute("""UPDATE isolated_retry_attempts SET state='started'
                WHERE call_id=? AND state='claimed'""", (attempt.call_id,)).rowcount
        if not changed:
            return
        with self.store.transaction() as db:
            # The bounded script does no database I/O. This transaction orders
            # actual invocation against stop and commits result and release together.
            if not self._can_start(db, attempt, task):
                return
            try:
                response = self.invoke(attempt, task["agent_id"], task["instruction"])
            except Exception as error:
                self._finish(db, attempt, str(error), transport_failed=True)
                return
            self._finish(db, attempt, response)

    def _finish(self, db, attempt, response, *, transport_failed=False):
        payload = None
        eligible_at = None
        evidence = None
        if isinstance(response, TemporaryResourceFailure):
            evidence = json.dumps({
                "reported_attempt": vars(response.attempt),
                "process_not_created": response.process_not_created,
                "write_scope_clean": response.write_scope_clean,
                "preflight_not_run": response.preflight_not_run,
                "external_actions_not_run": response.external_actions_not_run,
            })
            text = "Temporary resource failure. No automatic rollback."
            if response.permits_retry(attempt) and attempt.number < 2:
                eligible_at = self.clock_ms() + (attempt.number + 1) * 1000
            elif response.attempt == attempt and response.write_scope_clean is False:
                text += " Residual changes reported. Retry withheld."
            elif not response.permits_retry(attempt):
                text += " Required evidence is missing or unverified. Retry withheld."
        else:
            text = str(response)
            if not transport_failed:
                try:
                    _, payload = parse_entry_response(text, role="collaborator")
                except ValueError:
                    pass
                if payload and payload["status"] != "completed":
                    payload = None
        state = "completed" if payload else "failed"
        encoded = json.dumps(payload, ensure_ascii=False) if payload else None
        db.execute("UPDATE collab_calls SET state=?,text=?,payload=? WHERE job_id=? AND call_id=?",
                   (state, text, encoded, attempt.job_id, attempt.call_id))
        db.execute("UPDATE isolated_retry_attempts SET state=?,eligible_at=?,evidence=? WHERE call_id=?",
                   (state, eligible_at, evidence, attempt.call_id))
        if eligible_at is None:
            # The task transition is the durable dependency release. Subsequent
            # drives claim each newly eligible task through its unique attempt 0.
            db.execute("UPDATE collab_tasks SET state=?,result=? WHERE job_id=? AND task_id=? AND state='pending'",
                       (state, encoded or "", attempt.job_id, attempt.task_id))
