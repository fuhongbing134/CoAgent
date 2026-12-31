"""Persistent batch primitives. No implicit plan execution or Agent startup."""

import json
import sqlite3
from contextlib import closing, contextmanager, nullcontext
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from workbench.storage.database_schema import ensure_schema, require_current
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.execution.stop_start_arbitration import JobArbitration, cancel_job_runs, quarantine_abandoned
from workbench.agents.agent_registry import default_registry
from workbench.execution.recovery import require_job_open
from workbench.collaboration.collaboration_protocol import validate_plan

TERMINAL = {"completed", "failed", "timeout", "cancelled"}


class BatchStore:
    def __init__(self, path, registry=None, *, existing_only=False):
        self.path = str(Path(path).expanduser().resolve())
        self.registry = registry or default_registry()
        if not existing_only:
            ensure_schema(self.path)
        self._uri = Path(self.path).as_uri() + "?mode=rw" if existing_only else None

    @contextmanager
    def transaction(self):
        with MigrationBarrier(self.path), closing(sqlite3.connect(
                self._uri or self.path, uri=self._uri is not None, timeout=10)) as db:
            require_current(db)
            db.row_factory = sqlite3.Row
            with db:
                db.execute("BEGIN IMMEDIATE")
                yield db

    @contextmanager
    def job_transaction(self, job_id, *, allow_abandoned=False, allow_closed=False):
        """Short writes only: job arbitration precedes migration protection/DB."""
        gate = JobArbitration(self.path, job_id)
        with gate.hold() as abandoned:
            if abandoned:
                # No business validation/rollback may consume this one-shot
                # notification without leaving the job durably quarantined.
                with self.transaction() as db:
                    gate.check_identity()
                    quarantine_abandoned(db, job_id)
                if not allow_abandoned:
                    raise ValueError('Abandoned job arbitration; review required')
                # Only stopped cleanup may proceed after the independent commit.
            with self.transaction() as db:
                gate.check_identity()  # Recheck after acquiring migration protection.
                if not allow_closed:
                    require_job_open(db, job_id)
                yield db

    def registration_write(self, entry_db):
        """Join the entry receiver's atomic write, otherwise use the original transaction."""
        return self.transaction() if entry_db is None else nullcontext(entry_db)

    def create(self, job_id, request, plan, *, entry_db=None):
        if not isinstance(job_id, str) or not job_id.strip() or not isinstance(request, str) or not request.strip():
            raise ValueError("nonempty job_id and request required")
        validate_plan(plan, self.registry)
        encoded = json.dumps(plan, sort_keys=True, ensure_ascii=False)
        with self.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            from workbench.collaboration.attempt_identity import attempt_for_call, protected_attempt_run
            entry = attempt_for_call(db, job_id, 'entry')
            if entry is not None:
                original, protected = protected_attempt_run(db, entry)
                message = db.execute('SELECT status FROM workbench_messages WHERE id=?', (entry['message_id'],)).fetchone()
                if (original is None or protected is None or original['cancel_requested']
                        or original['state'] == 'recovery_closed' or not message or message[0] != 'completed'):
                    raise ValueError('Original entry source failed or was cancelled before registration')
            previous = db.execute("SELECT request,plan FROM collab_jobs WHERE job_id=?", (job_id,)).fetchone()
            if previous:
                if tuple(previous) != (request, encoded):
                    raise ValueError("job ID reused with different content")
                return False
            db.execute("INSERT INTO collab_jobs(job_id,request,plan) VALUES (?,?,?)", (job_id, request, encoded))
            db.execute("INSERT INTO collab_job_identity(job_id,semantic_version) VALUES (?,1)", (job_id,))
            db.executemany("INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps) VALUES (?,?,?,?,?)",
                           [(job_id, t["task_id"], t["agent_id"], t["instruction"], json.dumps(t["depends_on"])) for t in plan["tasks"]])
            return True

    def _job(self, db, job_id):
        row = db.execute("SELECT * FROM collab_jobs WHERE job_id=?", (job_id,)).fetchone()
        if row is None:
            raise ValueError("unknown job")
        return row

    def open_batch(self, job_id, batch_id, task_ids, invitation_ids, caller_id):
        """Explicitly select ready work; a plan alone never launches a task."""
        if not isinstance(batch_id, str) or not batch_id.strip() or not task_ids or len(set(task_ids)) != len(task_ids):
            raise ValueError("batch/task IDs required and must be unique")
        with self.job_transaction(job_id) as db:
            job = self._job(db, job_id)
            plan = json.loads(job["plan"])
            if job["stopped"] or caller_id != plan["owner_id"]:
                raise ValueError("stopped job or caller is not owner")
            rows = {r["task_id"]: dict(r) for r in db.execute("SELECT * FROM collab_tasks WHERE job_id=?", (job_id,))}
            if any(t not in rows for t in task_ids):
                raise ValueError("unknown task")
            selected = [rows[t] for t in task_ids]
            expected = {r["agent_id"] for r in selected if r["agent_id"] != caller_id}
            if expected != set(invitation_ids):
                raise ValueError("selected tasks must match invitations (owner's own work needs no self-invitation)")
            exists = db.execute("SELECT 1 FROM collab_batches WHERE job_id=? AND batch_id=?", (job_id, batch_id)).fetchone()
            if exists:
                actual = {r[0] for r in db.execute("SELECT task_id FROM collab_tasks WHERE job_id=? AND batch_id=?", (job_id, batch_id))}
                if actual != set(task_ids):
                    raise ValueError("batch ID reused")
                return False
            if any(r["state"] != "pending" or any(rows[d]["state"] != "completed" for d in json.loads(r["deps"])) for r in selected):
                raise ValueError("task already dispatched or dependencies not completed")
            if db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('queued','running')", (job_id,)).fetchone():
                raise ValueError("previous batch still active")
            db.execute("INSERT INTO collab_batches(job_id,batch_id) VALUES (?,?)", (job_id, batch_id))
            db.executemany("UPDATE collab_tasks SET state='queued',batch_id=? WHERE job_id=? AND task_id=?",
                           [(batch_id, job_id, t) for t in task_ids])
            return True

    def claim(self, job_id, task_id):
        with self.job_transaction(job_id) as db:
            if self._job(db, job_id)["stopped"]:
                return None
            row = db.execute("SELECT * FROM collab_tasks WHERE job_id=? AND task_id=? AND state='queued'", (job_id, task_id)).fetchone()
            if row is None:
                return None
            db.execute("UPDATE collab_tasks SET state='running' WHERE job_id=? AND task_id=?", (job_id, task_id))
            return dict(row)

    def finish(self, job_id, task_id, state, result):
        if state not in TERMINAL or not isinstance(result, str):
            raise ValueError("invalid terminal result")
        with self.transaction() as db:
            require_job_open(db, job_id)
            if self._job(db, job_id)["stopped"]:
                return False
            cursor = db.execute("UPDATE collab_tasks SET state=?,result=? WHERE job_id=? AND task_id=? AND state='running'",
                                (state, result, job_id, task_id))
            return cursor.rowcount == 1

    def consume_batch(self, job_id, batch_id):
        """Atomically return all results once, only after the entire batch terminates."""
        with self.transaction() as db:
            require_job_open(db, job_id)
            if self._job(db, job_id)["stopped"]:
                return None
            batch = db.execute("SELECT consumed FROM collab_batches WHERE job_id=? AND batch_id=?", (job_id,batch_id)).fetchone()
            if batch is None:
                raise ValueError("unknown batch")
            rows = list(db.execute("SELECT * FROM collab_tasks WHERE job_id=? AND batch_id=? ORDER BY task_id", (job_id,batch_id)))
            if batch[0] or any(r["state"] not in TERMINAL for r in rows):
                return None
            db.execute("UPDATE collab_batches SET consumed=1 WHERE job_id=? AND batch_id=?", (job_id,batch_id))
            return [dict(r) for r in rows]

    def stop(self, job_id):
        with self.job_transaction(job_id, allow_abandoned=True) as db:
            self._job(db, job_id)
            db.execute("""UPDATE collab_jobs SET stopped=1 WHERE job_id=? AND NOT EXISTS
                (SELECT 1 FROM collab_lifecycle WHERE job_id=? AND phase='completed')""", (job_id,job_id))
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))
            db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND state='reserved'", (job_id,))
            cancel_job_runs(db, job_id)


def execute_batch(store, job_id, task_ids, runner, *, parallel=False):
    """Runner returns (terminal_state, text). Caller must ensure isolation before parallel=True.

    Transport cancellation/process termination belongs to the runner. This function
    never resumes an owner or retries a crashed call automatically.
    """
    def execute(task_id):
        task = store.claim(job_id, task_id)
        if task is None:
            return
        try:
            state, result = runner(task)
            store.finish(job_id, task_id, state, result)
        except Exception as error:
            store.finish(job_id, task_id, "failed", str(error))
    with ThreadPoolExecutor(max_workers=len(task_ids) if parallel else 1) as pool:
        list(pool.map(execute, task_ids))
