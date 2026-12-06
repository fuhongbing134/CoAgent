"""Authorization deadline arbitration for an explicitly isolated batch store."""

import json

from workbench.collaboration.collaboration_batches import TERMINAL
from workbench.collaboration.collaboration_http import handle_action_request
from workbench.collaboration.collaboration_lifecycle import LifecycleStore


class IsolatedDeadlineStore:
    """Use a dedicated test database and a shared, controlled millisecond clock."""

    def __init__(self, path, clock, registry=None):
        self._store = LifecycleStore(path, registry)
        self.clock = clock
        with self.transaction() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS isolated_deadline_questions (
                job_id TEXT NOT NULL, generation TEXT NOT NULL, conversation TEXT NOT NULL,
                owner TEXT NOT NULL, question TEXT NOT NULL, deadline INTEGER NOT NULL,
                decision TEXT, PRIMARY KEY (job_id, generation))""")
            db.execute("""CREATE TABLE IF NOT EXISTS isolated_deadline_receipts (
                job_id TEXT NOT NULL, operation TEXT NOT NULL, generation TEXT NOT NULL,
                answer TEXT NOT NULL, lower_ms INTEGER, upper_ms INTEGER,
                PRIMARY KEY (job_id, operation))""")
            db.execute("""CREATE TABLE IF NOT EXISTS isolated_deadline_final (
                job_id TEXT PRIMARY KEY, reason TEXT NOT NULL, snapshot TEXT NOT NULL)""")
            db.execute("""CREATE TABLE IF NOT EXISTS isolated_deadline_calls (
                job_id TEXT NOT NULL, kind TEXT NOT NULL, subject TEXT NOT NULL,
                target TEXT NOT NULL, input TEXT NOT NULL, state TEXT NOT NULL,
                result TEXT, PRIMARY KEY (job_id, kind, subject))""")

    def transaction(self):
        return self._store.transaction()

    def create(self, job_id, request, plan, *, round_limit=20):
        created = self._store.create(job_id, request, plan)
        self._store.initialize(job_id, round_limit=round_limit)
        return created

    def _job(self, db, job_id):
        return self._store._job(db, job_id)

    def publish(self, job_id, conversation, generation, owner, question):
        """Hold the fixture clock fixed across this transaction and its commit."""
        if not isinstance(question, dict):
            raise ValueError("question object required")
        encoded = json.dumps(question, sort_keys=True, ensure_ascii=False)
        with self.transaction() as db:
            plan = json.loads(self._job(db, job_id)["plan"])
            tasks = question.get("task_ids", [])
            known_tasks = {row["task_id"] for row in plan["tasks"]}
            if (owner != plan["owner_id"] or not isinstance(tasks, list)
                    or any(not isinstance(task, str) or task not in known_tasks for task in tasks)):
                raise ValueError("invalid owner or affected tasks")
            binding = db.execute("""SELECT conversation FROM isolated_deadline_questions
                WHERE job_id=? ORDER BY rowid LIMIT 1""", (job_id,)).fetchone()
            if binding and binding["conversation"] != conversation:
                raise ValueError("job belongs to another conversation")
            old = db.execute("""SELECT conversation, owner, question, deadline
                FROM isolated_deadline_questions WHERE job_id=? AND generation=?""",
                (job_id, generation)).fetchone()
            if old:
                if tuple(old)[:3] != (conversation, owner, encoded):
                    raise ValueError("question generation reused with different content")
                return old["deadline"]
            if self._final(db, job_id):
                raise ValueError("job already closed")
            for task in tasks:
                if db.execute("""SELECT 1 FROM isolated_deadline_calls
                    WHERE job_id=? AND kind='task' AND subject=?""", (job_id, task)).fetchone():
                    raise ValueError("affected work already dispatched")
            deadline = self.clock() + 180_000
            db.execute("INSERT INTO isolated_deadline_questions VALUES (?,?,?,?,?,?,NULL)",
                       (job_id, generation, conversation, owner, encoded, deadline))
            return deadline

    def receive(self, job_id, conversation, generation, operation, answer):
        """Commit the receipt before observing a time bound or deciding authorization."""
        if not isinstance(operation, str) or not operation.strip() or answer not in ("approve", "reject"):
            raise ValueError("operation ID and approve/reject required")
        with self.transaction() as db:
            question = db.execute("""SELECT conversation FROM isolated_deadline_questions
                WHERE job_id=? AND generation=?""", (job_id, generation)).fetchone()
            if question is None or question["conversation"] != conversation:
                raise ValueError("unknown question in this conversation")
            old = db.execute("""SELECT generation, answer FROM isolated_deadline_receipts
                WHERE job_id=? AND operation=?""", (job_id, operation)).fetchone()
            if old:
                if tuple(old) != (generation, answer):
                    raise ValueError("operation ID reused with different content")
                return False
            db.execute("INSERT INTO isolated_deadline_receipts VALUES (?,?,?,?,?,NULL)",
                       (job_id, operation, generation, answer, self.clock()))
            return True

    def observe(self, job_id, operation):
        """Bind an observation to a committed receipt, including after a restart."""
        with self.transaction() as db:
            row = db.execute("""SELECT lower_ms, upper_ms FROM isolated_deadline_receipts
                WHERE job_id=? AND operation=?""", (job_id, operation)).fetchone()
            if row is None:
                raise ValueError("unknown receipt")
            now = self.clock()
            if row["upper_ms"] is None and row["lower_ms"] is not None and now >= row["lower_ms"]:
                db.execute("""UPDATE isolated_deadline_receipts SET upper_ms=?
                    WHERE job_id=? AND operation=?""", (now, job_id, operation))
            return self._arbitrate(db, job_id, now)

    def scan(self, job_id):
        with self.transaction() as db:
            return self._arbitrate(db, job_id, self.clock())

    def stop(self, job_id):
        with self.transaction() as db:
            self._job(db, job_id)
            return self._freeze(db, job_id, "stopped")

    def _arbitrate(self, db, job_id, now):
        if self._final(db, job_id):
            return []
        questions = list(db.execute("""SELECT * FROM isolated_deadline_questions
            WHERE job_id=? AND decision IS NULL ORDER BY deadline, rowid""", (job_id,)))
        decisions = []
        due = None
        for question in questions:
            receipt = db.execute("""SELECT answer FROM isolated_deadline_receipts
                WHERE job_id=? AND generation=? AND upper_ms < ?
                ORDER BY rowid LIMIT 1""", (job_id, question["generation"], question["deadline"])).fetchone()
            if receipt:
                db.execute("""UPDATE isolated_deadline_questions SET decision=?
                    WHERE job_id=? AND generation=?""", (receipt["answer"], job_id, question["generation"]))
                decisions.append((question["generation"], question["owner"], receipt["answer"]))
                self._enqueue(db, job_id, "resume", question["generation"], question["owner"],
                              json.dumps({"answer": receipt["answer"], "question": json.loads(question["question"])}))
            elif due is None and now >= question["deadline"]:
                due = question["generation"]
        if due is not None:
            db.execute("""UPDATE isolated_deadline_questions SET decision='expired'
                WHERE job_id=? AND generation=?""", (job_id, due))
            self._freeze(db, job_id, "expired")
        return decisions

    def _final(self, db, job_id):
        return db.execute("SELECT * FROM isolated_deadline_final WHERE job_id=?", (job_id,)).fetchone()

    def _freeze(self, db, job_id, reason):
        if self._final(db, job_id):
            return False
        questions, receipts = self._records(db, job_id)
        tasks = [dict(row) for row in db.execute(
            "SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid", (job_id,))]
        snapshot = json.dumps({"questions": questions, "receipts": receipts, "tasks": tasks,
                               "budget": self._budget(db, job_id)}, ensure_ascii=False)
        db.execute("INSERT INTO isolated_deadline_final VALUES (?,?,?)", (job_id, reason, snapshot))
        plan = json.loads(self._job(db, job_id)["plan"])
        self._enqueue(db, job_id, "final", reason, plan["final_responder_id"], snapshot)
        return True

    def _enqueue(self, db, job_id, kind, subject, target, encoded, state="pending"):
        db.execute("INSERT INTO isolated_deadline_calls VALUES (?,?,?,?,?,?,NULL)",
                   (job_id, kind, subject, target, encoded, state))

    def _budget(self, db, job_id):
        row = db.execute("SELECT round_limit,used FROM collab_lifecycle WHERE job_id=?", (job_id,)).fetchone()
        return dict(row)

    def _charge(self, db, job_id, kind):
        # Keep one round available for final delivery while ordinary work runs.
        reserve = 0 if kind == "final" else 1
        return db.execute("""UPDATE collab_lifecycle SET used=used+1
            WHERE job_id=? AND used+1+? <= round_limit""", (job_id, reserve)).rowcount == 1

    def step(self, job_id, task_id, script):
        """Dispatch one explicitly selected task or durable event to a fixture script.

        A committed claim is the dispatch boundary. A lost result leaves that
        identity running for reconciliation, with no automatic replay.
        """
        with self.transaction() as db:
            self._job(db, job_id)
            self._arbitrate(db, job_id, self.clock())
            final = self._final(db, job_id)
            if task_id is None:
                kind = "final" if final else "resume"
                row = db.execute("""SELECT * FROM isolated_deadline_calls
                    WHERE job_id=? AND kind=? AND state='pending' ORDER BY rowid LIMIT 1""",
                    (job_id, kind)).fetchone()
                if row is None or not self._charge(db, job_id, kind):
                    return False
                call = dict(row)
                db.execute("""UPDATE isolated_deadline_calls SET state='running'
                    WHERE job_id=? AND kind=? AND subject=?""", (job_id, kind, call["subject"]))
            else:
                if final:
                    return False
                tasks = {row["task_id"]: dict(row) for row in db.execute(
                    "SELECT * FROM collab_tasks WHERE job_id=?", (job_id,))}
                if task_id not in tasks:
                    raise ValueError("unknown task")
                task = tasks[task_id]
                questions, _ = self._records(db, job_id)
                if (task["state"] != "pending"
                        or any(tasks[dep]["state"] != "completed" for dep in json.loads(task["deps"]))
                        or any(q["decision"] != "approve" for q in questions
                               if task_id in json.loads(q["question"]).get("task_ids", []))):
                    return False
                kind = "task"
                if not self._charge(db, job_id, kind):
                    return False
                call = dict(job_id=job_id, kind=kind, subject=task_id,
                            target=task["agent_id"], input=json.dumps(task))
                self._enqueue(db, job_id, kind, task_id, call["target"], call["input"], "running")
                db.execute("UPDATE collab_tasks SET state='running' WHERE job_id=? AND task_id=?",
                           (job_id, task_id))
        state, result = script(dict(call, input=json.loads(call["input"])))
        self.record_result(job_id, kind, call["subject"], state, result)
        return True

    def record_result(self, job_id, kind, subject, state, result):
        if state not in TERMINAL or not isinstance(result, str):
            raise ValueError("invalid terminal result")
        with self.transaction() as db:
            updated = db.execute("""UPDATE isolated_deadline_calls SET state=?, result=?
                WHERE job_id=? AND kind=? AND subject=? AND state='running'""",
                (state, result, job_id, kind, subject))
            if updated.rowcount and kind == "task" and not self._final(db, job_id):
                db.execute("UPDATE collab_tasks SET state=?,result=? WHERE job_id=? AND task_id=?",
                           (state, result, job_id, subject))
            return updated.rowcount == 1

    def _records(self, db, job_id):
        questions = [dict(row) for row in db.execute(
            "SELECT * FROM isolated_deadline_questions WHERE job_id=? ORDER BY rowid", (job_id,))]
        receipts = [dict(row) for row in db.execute("""SELECT r.*, q.deadline,
            CASE WHEN r.upper_ms < q.deadline THEN 'on_time'
                 WHEN r.lower_ms >= q.deadline THEN 'late'
                 ELSE 'unproven' END AS timing
            FROM isolated_deadline_receipts r JOIN isolated_deadline_questions q
              ON q.job_id=r.job_id AND q.generation=r.generation
            WHERE r.job_id=? ORDER BY r.rowid""", (job_id,))]
        return questions, receipts

    def deadline_view(self, job_id, conversation):
        with self.transaction() as db:
            questions, receipts = self._records(db, job_id)
            if not questions or any(row["conversation"] != conversation for row in questions):
                raise ValueError("unknown job in this conversation")
            final = self._final(db, job_id)
            calls = [dict(row) for row in db.execute("""SELECT kind,subject,target,state,result
                FROM isolated_deadline_calls WHERE job_id=? ORDER BY rowid""", (job_id,))]
            return {"questions": questions, "receipts": receipts,
                    "calls": calls, "budget": self._budget(db, job_id),
                    "final": {"reason": final["reason"], "snapshot": json.loads(final["snapshot"])} if final else None}


class IsolatedDeadlineCard:
    """Adapter for the existing local HTTP action boundary."""

    def __init__(self, store):
        self.store = store

    def handle_post(self, handler, token):
        handle_action_request(handler, self, token)

    def view(self, job_id, conversation_id):
        return self.store.deadline_view(job_id, conversation_id)

    def operate(self, job_id, conversation_id, operation_id, action, content, round_limit):
        if action != "answer" or round_limit is not None or not isinstance(content, dict):
            raise ValueError("answer with generation and decision required")
        if content.keys() != {"generation", "decision"} or not isinstance(content["generation"], str):
            raise ValueError("invalid answer content")
        changed = self.store.receive(job_id, conversation_id, content["generation"],
                                     operation_id, content["decision"])
        self.store.observe(job_id, operation_id)
        return changed
