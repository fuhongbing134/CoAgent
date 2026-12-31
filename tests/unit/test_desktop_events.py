"""REQ-019 A7, confined schema, offline API and docs workers, no external tools."""
from contextlib import closing
from functools import partial
from itertools import count
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
from types import SimpleNamespace as State
import unittest
from unittest.mock import patch

from tests.unit import test_recovery_closure
from tests.unit.test_collaboration_foundation import payload
from workbench.api_chat.history import History
from workbench.api_chat.service import Run, TextChat
from workbench.collaboration import production_deadline
from workbench.collaboration.attempt_identity import register_entry_attempt
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.desktop.events import EventSource
from workbench.documents import service as docs_service
from workbench.storage.web_store import connect_workbench


class DesktopEvents(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        path = self.root / "fixture.db"
        self.service = CollaborationService(path, None, None, deadline_enabled=True)
        self.w = State(COLLAB_SERVICE=self.service, connect_workbench=partial(connect_workbench, DB_PATH=path),
                       ACTIVE_RUNS_LOCK=threading.Lock(), ACTIVE_RUNS={})
        self.db = self.enterContext(closing(sqlite3.connect(path, isolation_level=None)))
        self.events = EventSource(self.w, State())

    def message(self, room, status="pending", content="private answer", sender="codex"):
        return self.db.execute("""INSERT INTO workbench_messages
            (conversation_id,sender_id,recipient_id,content,created_at,status)
            VALUES (?,?,'user',?,'now',?)""", (room, sender, content, status)).lastrowid

    def question(self, job, room):
        request = payload()
        request.update(status="waiting_user", questions=["private question"])
        self.service.register_entry(job, room, "codex", "private request", request, "private entry")

    def history(self, count, phase="completed"):
        with self.db:
            self.db.execute("BEGIN")
            for n in range(count):
                job = f"recent-{n}"
                self.db.execute("INSERT INTO collab_jobs(job_id,request,plan) VALUES (?,'private','{}')", (job,))
                self.db.execute("INSERT INTO collab_lifecycle(job_id,phase) VALUES (?,?)", (job, phase))
                self.db.execute("INSERT INTO collab_bindings VALUES (?,'b')", (job,))

    def poll(self):
        result = self.events.poll()
        self.assertFalse(result["gap"])
        self.assertNotIn("private", json.dumps(result))
        for event in result["events"]:
            self.assertEqual(set(event), {"area", "conversation", "target", "kind", "revision"})
            self.assertRegex(event["revision"], "^[0-9a-f]{32}$")
            self.assertTrue(self.events.current(event))
        return result["events"]

    def test_baseline_and_cross_conversation_results_beyond_visible_list(self):
        self.message("a", "completed")
        pending = self.message("a")
        self.question("job", "b")
        self.history(25)
        self.events = EventSource(self.w, State())
        self.assertEqual(self.poll(), [])
        self.db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (pending,))
        self.db.execute("UPDATE collab_lifecycle SET phase='completed' WHERE job_id='job'")
        for n in range(25):
            self.message("a", "cancelled")
        batch = self.poll()
        self.assertCountEqual([(e["conversation"], e["target"], e["kind"]) for e in batch],
                              [("b", "job", "done"), ("a", str(pending), "failed")])
        self.assertEqual(self.poll(), [])
        self.db.execute("DELETE FROM workbench_messages")
        self.db.execute("DELETE FROM collab_bindings")
        self.assertFalse(any(map(self.events.current, batch)))

    def test_managed_closeout_reports_incomplete_tasks_without_replaying_history(self):
        self.db.execute("CREATE TABLE IF NOT EXISTS shared_requests(job TEXT, audience TEXT)")
        for job, first, second in [("none", "failed", "cancelled"), ("some", "completed", "failed"),
                                   ("all", "completed", "completed")]:
            self.question(job, "shared")
            self.db.execute("INSERT INTO shared_requests(job,audience) VALUES (?,?)",
                            (job, json.dumps({"room_mode": "read"})))
            self.db.execute("UPDATE collab_tasks SET state=CASE task_id WHEN 'research' THEN ? ELSE ? END "
                            "WHERE job_id=?", (first, second, job))
            self.db.execute("UPDATE collab_lifecycle SET phase='completed' WHERE job_id=?", (job,))
        batch = self.poll()
        self.assertCountEqual([(e["target"], e["kind"]) for e in batch],
                              [("none", "failed"), ("some", "failed"), ("all", "done")])
        self.assertEqual(self.poll(), [])
        self.events = EventSource(self.w, State())
        self.assertEqual(self.poll(), [])
        self.assertTrue(all(self.events.current(e) for e in batch))

    def test_final_failure_becomes_system_closeout_even_after_restart(self):
        fixture = test_recovery_closure.RecoveryClosureTests()
        fixture.path = self.root / "fixture.db"

        def fail_final(*args, **kwargs):
            fixture.add_unknown_run(service, kwargs["call_id"])
            return "failed", "private unknown exit"

        self.w.COLLAB_SERVICE = service = fixture.close_fixture(invoke=fail_final)
        self.events = EventSource(self.w, State())
        service.drive("job")
        self.assertEqual(service.store.snapshot("job")["phase"], "failed")
        failure, = self.poll()
        self.assertEqual(failure["kind"], "failed")
        self.assertEqual(self.poll(), [])
        reopened = EventSource(self.w, State())
        self.assertEqual(reopened.poll(), dict(events=[], gap=False))
        self.db.execute("UPDATE execution_runs SET exit_confirmed=1 WHERE run_id='fixture-run'")
        service._scan_once()
        self.assertEqual(service.store.snapshot("job")["phase"], "completed")
        self.assertFalse(self.events.current(failure))
        done, = self.poll()
        self.assertEqual((done["target"], done["kind"]), ("job", "done"))
        self.assertEqual(reopened.poll(), dict(events=[done], gap=False))
        self.assertEqual(self.poll(), [])
        self.assertEqual(reopened.poll(), dict(events=[], gap=False))

    def test_interrupted_baseline_resumes_without_replaying_or_skipping_new_work(self):
        self.history(330)
        self.question("old", "b")
        pending = self.message("a")
        clock = iter((0, 1))
        with patch("workbench.desktop.events.time", State(monotonic=lambda: next(clock, 1))), \
                self.assertLogs(level="WARNING"):
            self.events = EventSource(self.w, State())
        new = self.message("new", "completed")
        self.question("new-job", "b")
        initial = self.events.poll()
        self.assertTrue(initial["gap"])
        self.assertCountEqual([e["target"] for e in initial["events"]], [str(new), "new-job"])
        self.assertEqual(self.poll(), [])
        self.db.execute("UPDATE collab_lifecycle SET phase='completed' WHERE job_id='old'")
        self.db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (pending,))
        self.assertCountEqual([(e["target"], e["kind"]) for e in self.poll()],
                              [("old", "done"), (str(pending), "failed")])
        self.assertEqual(self.poll(), [])

    def test_idle_poll_does_not_scan_history_or_mutate_source(self):
        self.history(100, "failed")
        self.db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<5000)
            INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
            SELECT 'old','codex','user','private','now','completed' FROM n""")
        self.question("j", "a")
        self.events = EventSource(self.w, State())
        statements = []
        connect = self.w.connect_workbench

        def traced(timeout):
            db = connect(timeout=timeout)
            db.set_trace_callback(statements.append)
            return db

        self.w.connect_workbench = traced
        version = self.db.execute("PRAGMA data_version").fetchone()[0]
        self.assertEqual(self.poll(), [])
        self.assertEqual(self.db.execute("PRAGMA data_version").fetchone()[0], version)
        queries = [sql for sql in statements if sql.strip().startswith("SELECT")]
        self.assertLess(len(queries), 20)
        self.assertTrue(any("collab_deadline_questions" in sql for sql in queries))
        for sql in queries:
            plan = [row[-1] for row in self.db.execute("EXPLAIN QUERY PLAN " + sql)]
            self.assertFalse(any(step.startswith("SCAN ") for step in plan), plan)

    def test_repeated_interruptions_advance_both_scans_without_starving_current_work(self):
        self.question("known", "a")
        self.history(330)
        self.question("unseen", "b")
        self.question("waiting", "c")
        self.db.execute("""WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<500)
            INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status)
            SELECT 'old','codex','user','private','now','completed' FROM n""")
        pending = self.message("c")
        # Every SQLite progress callback exceeds the budget, including retries.
        with patch("workbench.desktop.events.time", State(monotonic=count().__next__)), \
                self.assertLogs(level="WARNING"):
            self.events = EventSource(self.w, State())
            self.db.execute("UPDATE collab_lifecycle SET phase='completed' WHERE job_id IN ('known','unseen')")
            latest = self.message("new", "completed")
            first = self.events.poll()
            self.assertTrue(first["gap"])
            self.assertCountEqual([e["target"] for e in first["events"]], ["known", str(latest)])
            for _ in range(50):
                packet = self.events.poll()
                # No evidence for when 'unseen' completed, so don't replay it.
                self.assertEqual(packet["events"], [])
                if not packet["gap"]:
                    break
            else:
                self.fail("Interrupted history scan made no progress")
        self.db.execute("UPDATE collab_lifecycle SET phase='failed' WHERE job_id='waiting'")
        self.db.execute("UPDATE workbench_messages SET status='completed' WHERE id=?", (pending,))
        self.assertCountEqual([(e["target"], e["kind"]) for e in self.poll()],
                              [("waiting", "failed"), (str(pending), "done")])
        self.assertEqual(self.poll(), [])

    def test_question_receipt_republication_expiry_and_stop(self):
        self.question("j", "b")
        self.question("k", "c")
        first, second = self.poll()
        self.assertEqual((first["area"], first["kind"]), ("collab", "question"))
        self.db.execute("UPDATE collab_lifecycle SET used=used+1")
        self.assertEqual(self.poll(), [])
        self.assertFalse(self.events.current(dict(first, target="k", conversation="c")))
        self.db.execute("""INSERT INTO collab_deadline_receipts
            VALUES ('j','op','entry','private',10,11,'on_time')""")
        self.assertFalse(self.events.current(first))
        self.db.execute("UPDATE collab_deadline_questions SET decision='answered' WHERE job_id='j'")
        production_deadline.publish(self.db, "j", "owner2", '["private question"]',
                                    production_deadline.utc_ms())
        new, = self.poll()
        self.assertNotEqual(new["revision"], first["revision"])
        self.assertFalse(self.events.current(first))
        self.db.execute("UPDATE collab_deadline_questions SET deadline_ms=1")
        self.assertFalse(self.events.current(new))
        self.assertFalse(self.events.current(second))
        self.db.execute("UPDATE collab_jobs SET stopped=1 WHERE job_id='j'")
        self.db.execute("UPDATE collab_lifecycle SET phase='failed'")
        failure, = self.poll()
        self.assertEqual((failure["target"], failure["kind"]), ("k", "failed"))
        self.assertEqual(self.poll(), [])

    def test_no_deadline_question_and_blocked_recheck(self):
        self.question("old", "a")
        self.db.execute("UPDATE collab_deadline_questions SET decision='answered'")
        self.db.execute("UPDATE collab_lifecycle SET phase='blocked',questions='[]'")
        self.service = CollaborationService(self.root / "fixture.db", None, None)
        self.w.COLLAB_SERVICE = self.service
        self.events = EventSource(self.w, State())
        self.db.execute("UPDATE collab_lifecycle SET phase='waiting_user',questions='[\"fresh\"]'")
        fresh, = self.poll()
        self.assertEqual(fresh["target"], "old")
        self.db.execute("UPDATE collab_jobs SET stopped=1")
        self.question("j", "a")
        original, = self.poll()
        self.db.execute("UPDATE collab_lifecycle SET questions='[\"second\"]'")
        updated, = self.poll()
        self.assertFalse(self.events.current(original))
        self.assertEqual(updated["kind"], "question")
        self.db.execute("UPDATE collab_lifecycle SET phase='blocked',questions='[]'")
        blocked, = self.poll()
        self.assertEqual(blocked["kind"], "failed")
        self.db.execute("UPDATE collab_lifecycle SET phase='working'")
        self.assertFalse(self.events.current(blocked))
        self.assertEqual(self.poll(), [])

    def test_only_public_message_results_after_commit(self):
        self.message("docs:internal", "completed")
        self.message("a", "completed", sender="user")
        self.message("a", "completed", content="交付检查，详情仅在交付面板显示。")
        self.message("a", "cancelled")
        self.db.execute("BEGIN")
        internal = self.message("a")
        direct = self.message("a")
        planned = self.message("a")
        failed = self.message("a")
        for mid in (internal, direct, planned, failed):
            register_entry_attempt(self.db, mid, "codex", "a", "private")
        self.db.execute("UPDATE collab_attempts SET call_id='owner',role='owner' WHERE message_id=?", (internal,))
        self.db.commit()
        self.assertEqual(self.poll(), [])
        self.db.execute("BEGIN")
        for mid, tasks in ((direct, []), (planned, ["task"])):
            self.db.execute("INSERT INTO collaboration_entry_results VALUES (?,'a',?)",
                            (mid, json.dumps({"status": "completed", "plan": {"tasks": tasks}})))
        self.db.execute("UPDATE workbench_messages SET status='completed' WHERE status='pending'")
        self.db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (failed,))
        self.assertEqual(self.poll(), [])
        self.db.commit()
        result = self.poll()
        self.assertEqual([(e["target"], e["kind"]) for e in result],
                         [(str(direct), "done"), (str(failed), "failed")])
        self.assertEqual(self.poll(), [])

    def test_delivery_placeholder_only_suppressed_for_internal_source(self):
        for internal in (True, False):
            mid = self.message("a", "completed", content="交付检查，详情仅在交付面板显示。")
            self.db.execute("""INSERT INTO execution_runs
                (run_id,agent_id,conversation_id,source_kind,source_message_id,instance_id,config_snapshot,state)
                VALUES (?,'codex','a','workbench',?,'fixture',?,'completed')""",
                (str(mid), mid, json.dumps({"delivery_b1": True} if internal else {})))
        ordinary, = self.poll()
        self.assertEqual((ordinary["target"], ordinary["kind"]), (str(mid), "done"))

    def test_bounded_batches_resync_from_original_rows_and_reject_invalid_ids(self):
        self.message("a" * 201, "completed")
        ids = [str(self.message("😃" * 200, "completed")) for _ in range(70)]
        seen = []
        for _ in range(25):
            result = self.events.poll()
            self.assertLessEqual(len(json.dumps(result)), 12288)
            self.assertLessEqual(len(result["events"]), 16)
            seen.extend(event["target"] for event in result["events"])
            if not result["gap"]:
                break
        self.assertEqual(seen, ids)
        self.assertEqual(self.poll(), [])

    def test_release_fault_supersedes_early_reply_and_contention_only_sets_gap(self):
        mid = self.message("a", "completed")
        self.w.ACTIVE_RUNS[mid] = {}
        with self.w.ACTIVE_RUNS_LOCK, self.assertLogs(level="WARNING"):
            self.assertEqual(self.events.poll(), dict(events=[], gap=True))
        self.assertEqual(self.poll(), [])
        self.db.execute("UPDATE workbench_messages SET status='failed' WHERE id=?", (mid,))
        self.assertEqual(self.poll(), [])
        del self.w.ACTIVE_RUNS[mid]
        actual, = self.poll()
        self.assertEqual((actual["target"], actual["kind"]), (str(mid), "failed"))
        self.assertEqual(self.poll(), [])

    def test_busy_or_unavailable_store_does_not_abort_control_or_claim_current(self):
        self.message("a", "failed")
        failed, = self.poll()
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("BEGIN EXCLUSIVE")
        with self.assertLogs(level="WARNING") as logs:
            self.assertFalse(self.events.current(failed))
            self.assertEqual(self.events.poll(), dict(gap=True, events=[]))
            other = EventSource(self.w, State())
        self.assertNotIn(str(self.root), str(logs.output))
        self.db.rollback()
        self.assertEqual(other.poll(), dict(gap=True, events=[]))
        self.assertTrue(self.events.current(failed))
        self.assertEqual(self.poll(), [])

    def test_docs_late_attachment_fast_finish_failed_dispatch_replay_and_cancel(self):
        source = self.root / "source"
        source.mkdir()
        docs = docs_service.DocsService(source, self.root / "data", backend=State(
            status=lambda: {"available": True}, cancel=lambda rid: None))
        self.addCleanup(docs.close)
        manifest = dict(snapshot_id="snapshot", scope_digest="scope", scope=["sample.md"],
                        collection_id=docs.catalog.collection_id, source_commit="offline")
        self.enterContext(patch.object(docs.catalog, "load_snapshot", return_value={"manifest": manifest, "files": []}))
        with patch.object(docs.catalog, "build_snapshot", return_value=manifest):
            docs._publish(dict(mode="manual", branch=None, updated_at=None, missing_paths=[],
                               paths=manifest["scope"], source_commit="offline"), authorized=True)
        room = docs.state["active_conversation_id"]

        def ask(rid):
            with docs.lock:
                docs.ask("private", room, "snapshot", rid)
                thread = docs.threads.get(rid)
            if thread:
                thread.join(3)
                self.assertFalse(thread.is_alive())

        with patch.object(docs_service, "retrieve", return_value=[]):
            ask("old")
            self.assertIs(self.events.attach_docs(docs), docs)
            with docs.lock:
                docs.ask("private", room, "snapshot", "cancel")
                worker = docs.threads["cancel"]
                docs.stop("cancel")
                self.assertEqual(self.poll(), [])
            worker.join(3)
            self.assertEqual(docs.request("cancel")["status"], "cancelled")
            ask("new")
            self.events.attach_docs(docs)
            ask("new")
        with patch.object(threading.Thread, "start", side_effect=RuntimeError):
            ask("failure")
        results = self.poll()
        self.assertEqual([(e["area"], e["target"], e["kind"]) for e in results],
                         [("docs", "new", "done"), ("docs", "failure", "failed")])
        self.assertEqual(self.poll(), [])
        del docs._committed["conversations"][room]
        self.assertFalse(self.events.current(results[0]))

        write = docs_service.atomic_json

        def fail_final(path, state, **options):
            if state["active_request_id"] is None:
                raise OSError("private disk error")
            write(path, state, **options)

        with patch.object(docs_service, "atomic_json", fail_final), patch.object(docs_service, "retrieve", return_value=[]):
            ask("unsaved")
        self.assertTrue(docs.closed)
        self.assertEqual(self.events.poll(), dict(events=[], gap=True))

    def test_api_finish_once_without_connection_delete_and_storage_failure(self):
        history = History(self.root / "history", (1, 2))
        chat = TextChat(history, "fixture", provider=object())
        self.addCleanup(chat.close)

        def finish(rid, status):
            cid = history.create("private")["id"]
            history.begin(cid, 0, rid, "private", "model", "effort")
            history.mark_sending(cid, rid)
            run = Run(cid, rid, "private owner", 0, answer="private result")
            with chat.lock:
                chat._finish(run, status)
                chat._finish(run, "failed")
            return cid

        finish("old", "completed")
        self.assertIsNone(chat.desktop_terminals)
        self.events = EventSource(self.w, State(text_chat=chat))
        finish("stop", "stopped")
        room = finish("good", "completed")
        finish("timeout", "incomplete")
        deleted = finish("deleted", "failed")
        history.delete(deleted, 2)
        with history._lock, self.assertLogs(level="WARNING"):
            self.assertEqual(self.events.poll(), dict(gap=True, events=[]))
        busy = history._db.execute("PRAGMA busy_timeout").fetchone()[0]
        with closing(sqlite3.connect(history.path, isolation_level=None)) as other:
            other.execute("BEGIN EXCLUSIVE")
            with self.assertLogs(level="WARNING"):
                self.assertEqual(self.events.poll(), dict(gap=True, events=[]))
            other.rollback()
        self.assertEqual(history._db.execute("PRAGMA busy_timeout").fetchone()[0], busy)
        with patch.object(history, "turn", side_effect=AssertionError("must not load text")):
            results = self.poll()
        self.assertEqual(history._db.execute("PRAGMA busy_timeout").fetchone()[0], busy)
        self.assertEqual([(e["area"], e["target"], e["kind"]) for e in results],
                         [("api", "good", "done"), ("api", "timeout", "failed")])
        history.delete(room, 2)
        self.assertFalse(self.events.current(results[0]))
        self.assertEqual(self.poll(), [])
        with patch.object(history, "finish", side_effect=OSError("private disk error")):
            finish("unsaved", "completed")
        error, = self.poll()
        self.assertEqual((error["target"], error["kind"]), ("unsaved", "failed"))
        history.close()
        with self.assertLogs(level="WARNING"):
            self.assertFalse(self.events.current(error))
