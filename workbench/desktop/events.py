"""Desktop-only observations. Never drive a job, refresh a grant or load a lazy service."""
from collections import deque
from contextlib import closing, contextmanager
from functools import partial
from hashlib import blake2s
from itertools import islice
import json
import logging
import sqlite3
import time

from workbench.collaboration import correction, production_deadline, project_specs
from workbench.collaboration.waiting_scope import decode_questions

_SCAN = 64
_LIMIT = 16
_KINDS = {
    "waiting_user": "question", "blocked": "failed", "failed": "failed",
    "interrupted": "failed", "incomplete": "failed", "completed": "done",
    "answered": "done", "insufficient_evidence": "done", "conflicting_evidence": "done",
    "confirmation": "confirmation", "partial": "partial",
}

# A failed final call can still receive the system closeout once its exit
# is confirmed. Follow just those candidates, both on startup and at runtime.
_UNSETTLED = """CASE WHEN l.phase='failed' THEN
    EXISTS (SELECT 1 FROM collab_events e WHERE e.job_id=l.job_id
            AND e.kind='recovery_closed' AND e.state='done')
    AND EXISTS (SELECT 1 FROM collab_calls c WHERE c.job_id=l.job_id
                AND c.role='final' AND c.state='failed')
    ELSE l.phase NOT IN ('completed','interrupted','stopped') END"""


def _event(area, room, target, status, generation=None):
    kind = _KINDS.get(status)
    if kind:
        state = json.dumps([area, room, target, status, generation]).encode()
        revision = blake2s(state, digest_size=16).hexdigest()
        return dict(area=area, conversation=room, target=target, kind=kind, revision=revision)


class _Batch:
    def __init__(self):
        self.events = []
        self.remaining = 12000
        self.gap = False

    def offer(self, item):
        """False means retry from the source next poll, never enqueue stale copies."""
        if item is None:
            return True
        if any(not isinstance(s, str) or not 1 <= len(s) <= 200 or not s.isprintable()
               for s in (item["target"], item["conversation"])):
            self.gap = True
            return True
        size = len(json.dumps(item, ensure_ascii=True)) + 2
        if len(self.events) >= _LIMIT or size > self.remaining:
            self.gap = True
            return False
        self.remaining -= size
        self.events.append(item)
        return True


def _message(db, mid):
    row = db.execute("""
        SELECT m.conversation_id, m.status, a.job_id, m.content='交付检查，详情仅在交付面板显示。'
        FROM workbench_messages m LEFT JOIN collab_attempts a ON a.message_id=m.id
        WHERE m.id=? AND m.sender_id!='user' AND m.recipient_id='user'
          AND m.conversation_id NOT GLOB 'docs:*'
          AND (a.message_id IS NULL OR a.call_id='entry')
          AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations WHERE source_message_id=m.id)
        """, (mid,)).fetchone()
    if not row:
        return None, False
    room, status, job, delivery_marker = row
    if status == "pending":
        return None, True
    if delivery_marker:
        # RepairAgent writes its fixed placeholder before admission. An actual
        # ordinary reply can quote it verbatim, but has its own admitted run.
        run = db.execute("""SELECT json_extract(config_snapshot,'$.delivery_b1')
            FROM execution_runs WHERE source_message_id=? ORDER BY rowid DESC LIMIT 1""", (mid,)).fetchone()
        if not run or run[0]:
            return None, False
    if job:
        # Dispatch commits the entry *before* registering a job. Only an explicit
        # direct answer or an entry failure without a job is a user-facing result.
        if db.execute("SELECT 1 FROM collab_bindings WHERE job_id=?", (job,)).fetchone():
            return None, False
        if status == "completed" and not db.execute("""
                SELECT 1 FROM collaboration_entry_results
                WHERE message_id=? AND json_extract(payload_json,'$.status')='completed'
                AND json_array_length(payload_json,'$.plan.tasks')=0""", (mid,)).fetchone():
            return None, False
    return _event("chat", room, str(mid), status), False


def _job(db, job, *, store):
    row = db.execute(f"""
        SELECT b.conversation_id, l.phase, l.questions, {_UNSETTLED}
        FROM collab_bindings b JOIN collab_lifecycle l USING(job_id) JOIN collab_jobs j USING(job_id)
        WHERE b.job_id=? AND j.stopped=0
          AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations WHERE source_job_id=b.job_id)
        """, (job,)).fetchone()
    if not row:
        return None, False
    room, phase, encoded, watch = row
    record = correction.read(db, job) if phase in ("waiting_user", "completed") else None
    if record and phase == "completed" and record["status"] in {"rejected", "expired"}:
        return _event("collab", room, job, "partial"), watch
    if phase == "completed" and project_specs.incomplete_delivery(db, job):
        return _event("collab", room, job, "incomplete"), watch
    if phase == "waiting_user":
        questions, _ = decode_questions(encoded)
        if not questions:
            return None, True
        # A later launch can explicitly disable A4, leaving older rows in place.
        q = store.deadline_enabled and production_deadline.question(db, job)
        confirming = record and record["status"] == "pending"
        if confirming:
            generation = record["generation"]
            if (not getattr(store, "correction_enabled", False) or record["timed"] != store.deadline_enabled
                    or record["timed"] and (not q or q["generation"] != generation or q["clock_untrusted"])):
                return _event("collab", room, job, "failed", generation), True
            if record.get("choice"):
                return None, True
            if not q:
                return _event("collab", room, job, "confirmation", generation), True
        if q:
            generation = q["generation"]
            # There can be a committed answer while the owner is still waiting
            # for independent work, and an expired question before the next scan.
            if (q["decision"] != "pending" or q["conversation_id"] != room
                    or production_deadline.expiration_proven(q, store.deadline_clock())
                    or decode_questions(q["question_json"])[0] != questions
                    or not confirming and db.execute("""SELECT 1 FROM collab_deadline_receipts
                        WHERE job_id=? AND generation=? LIMIT 1""", (job, generation)).fetchone()):
                return None, True
            return _event("collab", room, job, "confirmation" if confirming else phase, generation), True
    if phase in ("waiting_user", "blocked"):
        # Pre-deadline or deadline-disabled jobs have no question generation.
        # Independent collaborators may advance used without a new question.
        owner = db.execute("""SELECT max(rowid) FROM collab_calls
            WHERE job_id=? AND role IN ('entry','owner') AND state='completed'""", (job,)).fetchone()[0]
        return _event("collab", room, job, phase, [owner, questions if phase == "waiting_user" else None]), True
    return _event("collab", room, job, phase), watch


class _Feed:
    """One high-water mark plus only unsettled objects. Recheck in round-robin order."""

    def __init__(self, db, table, key, read, baseline):
        self.tail = db.execute(f"SELECT coalesce(max(rowid),0) FROM {table}").fetchone()[0]
        self.initial = self.tail
        self.scanned = 0
        self.baseline = baseline
        self.new = f"SELECT rowid,{key} FROM {table} WHERE rowid>? ORDER BY rowid LIMIT ?"
        self.read = read
        self.active = {}

    def prime(self, db):
        if self.scanned >= self.initial:
            return
        # Even a long stretch of settled rows must advance the checkpoint
        # before SQLite interrupts a slow scan. Only retain unfinished objects.
        for rowid, key in db.execute(self.baseline, (self.scanned, self.initial)):
            if key is not None:
                event, watch = self.read(db, key)
                if watch:
                    self.active[key] = event
            self.scanned = rowid
        self.scanned = self.initial

    def poll(self, db, batch, inflight):
        def observe(key):
            if key in inflight:
                return None, True
            return self.read(db, key)

        for key in list(islice(self.active, _SCAN)):
            event, watch = observe(key)
            if event != self.active[key] and not batch.offer(event):
                return
            last = self.active.pop(key)
            if watch:
                self.active[key] = event or last
        rows = db.execute(self.new, (self.tail, _SCAN + 1)).fetchall()
        if len(rows) > _SCAN:
            batch.gap = True
        for rowid, key in rows[:_SCAN]:
            event, watch = observe(key)
            if not batch.offer(event):
                return
            if watch:
                self.active[key] = event
            self.tail = rowid


@contextmanager
def _locked(lock):
    if not lock.acquire(timeout=.05):
        raise TimeoutError()
    try:
        yield
    finally:
        lock.release()


def _document(state, rid):
    row = state["requests"].get(rid)
    if row and row["conversation_id"] in state["conversations"] and rid != state["active_request_id"]:
        return _event("docs", row["conversation_id"], rid, row["status"])


class EventSource:
    """Only the private control loop calls poll/current, serially, for this instance."""

    def __init__(self, workbench, server):
        self.workbench = workbench
        self.read_job = partial(_job, store=workbench.COLLAB_SERVICE.store)
        self.docs = None
        self.chat = getattr(server, "text_chat", None)
        if self.chat is not None:
            self.chat.desktop_terminals = deque(maxlen=_SCAN + 1)
        self.feeds = None
        self.gap = False
        try:
            self._prime()
        except Exception as exc:
            self.gap = True
            logging.warning("Desktop reminder baseline unavailable: %s", type(exc).__name__)

    @contextmanager
    def _snapshot(self):
        with closing(self.workbench.connect_workbench(timeout=.05)) as db:
            db.row_factory = sqlite3.Row
            end = time.monotonic() + .15
            db.set_progress_handler(lambda: time.monotonic() >= end, 1000)
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            yield db

    def _prime(self):
        with self._snapshot() as db:
            jobs = _Feed(db, "collab_bindings", "job_id", self.read_job, f"""
                SELECT b.rowid, CASE WHEN {_UNSETTLED} THEN b.job_id END
                FROM collab_bindings b JOIN collab_lifecycle l USING(job_id)
                WHERE b.rowid>? AND b.rowid<=? ORDER BY b.rowid""")
            messages = _Feed(db, "workbench_messages", "id", _message, """
                SELECT id, CASE WHEN status='pending' THEN id END
                FROM workbench_messages WHERE id>? AND id<=? ORDER BY id""")
            self.feeds = jobs, messages
            jobs.prime(db)
            messages.prime(db)

    def attach_docs(self, service):
        # The handler calls this before it can issue the first request. A fast
        # first answer must not become part of the historical baseline.
        if self.docs is not service:
            with service.lock:
                if self.docs is not service:
                    self.docs_seen = len(service._committed["requests"])
                    self.docs = service
        return service

    def _documents(self, batch):
        if self.docs is None:
            return
        with _locked(self.docs.lock):
            state = self.docs._committed
            if self.docs.closed and state["active_request_id"]:
                batch.gap = True
            requests = state["requests"]
            # DocsService appends one request at a time and never deletes one.
            count = len(requests) - self.docs_seen
            if count > _SCAN:
                batch.gap = True
                self.docs_seen = len(requests) - _SCAN
                count = _SCAN
            for rid in reversed(list(islice(reversed(requests), count))):
                if rid == state["active_request_id"] or not batch.offer(_document(state, rid)):
                    break
                self.docs_seen += 1

    def _turn(self, cid, rid):
        status = self.chat.history.reminder_status(cid, rid)
        if status:
            row = dict(request_id=rid, status=status)
            self.chat._overlay_interruption(cid, row)
            return _event("api", cid, rid, row["status"])

    def _api(self, batch):
        if self.chat is None:
            return
        with _locked(self.chat.lock):
            queue = self.chat.desktop_terminals
            if len(queue) == queue.maxlen:
                batch.gap = True
            while queue:
                cid, rid, status = queue[0]
                item = _event("api", cid, rid, status)
                if item and self._turn(cid, rid) == item and not batch.offer(item):
                    break
                queue.popleft()

    def _persistent(self, batch):
        if self.feeds is None:
            self._prime()
            return
        with self._snapshot() as db:
            # A reply may still turn into a release fault before unregister.
            # Pin the SQLite read view while the active ids cannot change.
            with _locked(self.workbench.ACTIVE_RUNS_LOCK):
                db.execute("SELECT max(id) FROM workbench_messages").fetchone()
                busy = set(self.workbench.ACTIVE_RUNS)
            jobs, messages = self.feeds
            jobs.poll(db, batch, {f"entry-{mid}" for mid in busy})
            messages.poll(db, batch, busy)
            # Resume interrupted history discovery after live work, keeping
            # the original cutoffs. Earlier unobserved transitions remain a gap.
            jobs.prime(db)
            messages.prime(db)

    def poll(self):
        batch = _Batch()
        batch.gap, self.gap = self.gap, False
        for read in (self._persistent, self._documents, self._api):
            try:
                read(batch)
            except Exception as exc:
                # Optional observations must never terminate the child control loop.
                batch.gap = True
                logging.warning("Desktop reminder source unavailable: %s", type(exc).__name__)
        return dict(events=batch.events, gap=batch.gap)

    def current(self, event):
        try:
            area, target = event["area"], event["target"]
            if area in ("chat", "collab"):
                with self._snapshot() as db:
                    read = _message if area == "chat" else self.read_job
                    return event == read(db, target)[0]
            if area == "docs" and self.docs is not None:
                with _locked(self.docs.lock):
                    return event == _document(self.docs._committed, target)
            if area == "api" and self.chat is not None:
                with _locked(self.chat.lock):
                    return event == self._turn(event["conversation"], target)
        except Exception as exc:
            logging.warning("Desktop reminder not verified: %s", type(exc).__name__)
        return False
