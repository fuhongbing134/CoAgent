"""C2 source/recovery contracts and real Windows Jobs with a Python fixture.

No Codex/account/model is used here. Scripted exits do not prove OS containment;
the separate completed fixture test exercises the real ManagedProcess owner.
"""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.documents.common import DocsError, canonical, digest
from workbench.documents.generation import NativeBackend
from workbench.documents.source import source_payload, validate_source_event
from workbench.execution.managed_process import ProcessResult
from workbench.execution.recovery import RecoveryCoordinator, RecoveryConflict
from workbench.storage.database_schema import ensure_schema
from workbench.storage import web_store


class FixturePolicy:
    mode = "good"
    fingerprint = "python-fixture-not-native-policy"

    def __init__(self, executable, cwd, environment, cancelled):
        self.cwd = cwd
        self.environment = dict(environment)

    def check(self):
        return self.fingerprint

    def command(self, output_path, schema_path=None):
        code = r'''
import json,sys,uuid
payload=json.loads(sys.stdin.read())
mode=sys.argv[2]
if mode!='missing': print(json.dumps({'type':'thread.started','thread_id':uuid.uuid4().hex}),flush=True)
if mode=='multiple': print(json.dumps({'type':'thread.started','thread_id':uuid.uuid4().hex}),flush=True)
print(json.dumps({'type':'turn.started'}),flush=True)
answer=json.dumps({'schema_version':1,'status':'insufficient_evidence','statements':[],'limitations':['synthetic fixture only']})
open(sys.argv[1],'w',encoding='utf-8').write(answer)
if mode=='failed': print(json.dumps({'type':'turn.failed','error':{'message':'fixture error'}}),flush=True)
else: print(json.dumps({'type':'turn.completed','usage':{'input_tokens':1,'output_tokens':1}}),flush=True)
'''
        return [sys.executable, "-B", "-c", code, str(output_path), self.mode]


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="docs-execution-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "isolated.db"
        ensure_schema(self.db_path)
        self.backend = NativeBackend(self.db_path, "c2-instance", self.db, self.root,
            executable=sys.executable, recovery_enabled=True, policy_factory=FixturePolicy)
        self.backend.status = lambda: {"available": True, "reason": "test injection only"}
        FixturePolicy.mode = "good"

    def db(self):
        return sqlite3.connect(self.db_path)

    def query(self, sql, args=()):
        with closing(self.db()) as db:
            return db.execute(sql, args).fetchall()

    def context(self, request_id="q1", purpose="answer", payload=None):
        payload = payload or {"question": "synthetic only"}
        fingerprint = digest(payload)
        return {"request_id": request_id, "purpose": purpose, "child_id": digest([request_id, purpose, fingerprint]),
                "conversation_id": "c2conversation", "collection_id": "a" * 64, "snapshot_id": "b" * 64,
                "scope_digest": "c" * 64, "input_digest": fingerprint}

    def call(self, purpose="answer", request_id="q1"):
        payload = {"question": "synthetic only"}
        return self.backend.generate(purpose, canonical(payload), context=self.context(request_id, purpose, payload),
                                     cancelled=threading.Event(), timeout=5)

    def test_unverified_native_profile_cannot_create_a_source_or_start_execution(self):
        # Use the real availability gate, not the injected Python-fixture policy.
        del self.backend.status
        self.assertFalse(self.backend.status()["available"])
        with patch.object(self.backend, "_source", side_effect=AssertionError("must not admit")):
            with self.assertRaises(DocsError) as error:
                self.call()
        self.assertEqual(error.exception.code, "generation_unavailable")
        self.assertEqual(self.query("SELECT count(*) FROM execution_runs")[0][0], 0)
        self.assertEqual(self.query("SELECT count(*) FROM workbench_messages")[0][0], 0)

    @unittest.skipUnless(os.name == "nt", "real Windows Job fixture")
    def test_two_purposes_have_distinct_sources_and_confirmed_real_job_exits(self):
        for purpose in ("summary", "answer"):
            result = self.call(purpose)
            self.assertTrue(result.ok, result)
            self.assertTrue(result.released)
            self.assertEqual(result.trace["exit_evidence"], "confirmed")
        rows = self.query("SELECT source_message_id,state,exit_confirmed FROM execution_runs ORDER BY rowid")
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0][0], rows[1][0])
        self.assertTrue(all(row[1:] == ("completed", 1) for row in rows))
        self.assertEqual(self.query("SELECT count(*) FROM workbench_sessions"), [(0,)])
        with closing(self.db()) as db:
            db.row_factory = sqlite3.Row
            for row in db.execute("SELECT * FROM workbench_messages"):
                self.assertNotIn("synthetic only", row["content"])
                self.assertIn(json.loads(row["content"])["purpose"], {"summary", "answer"})

    @unittest.skipUnless(os.name == "nt", "real Windows Job fixture")
    def test_zero_exit_without_unique_normal_session_cannot_publish(self):
        for number, mode in enumerate(("missing", "multiple", "failed")):
            with self.subTest(mode=mode):
                FixturePolicy.mode = mode
                with self.assertRaises(DocsError) as error:
                    self.call(request_id=f"bad{number}")
                self.assertEqual(error.exception.code, "identity_unverified")
        self.assertEqual(self.query("SELECT DISTINCT state FROM execution_runs"), [("failed",)])

    def fake_exit(self, outcome, evidence):
        def run(_self, _command, **kwargs):
            kwargs["on_running"](None)
            return ProcessResult(outcome, 1, b"", b"", evidence,
                                 "ExecutionTimeout" if outcome == "timeout" else None)
        return run

    def test_summary_timeout_is_a_fatal_timeout_not_a_downgradable_result(self):
        with patch("workbench.execution.managed_process.ManagedProcess.run", self.fake_exit("timeout", "confirmed")):
            with self.assertRaises(DocsError) as error:
                self.call("summary")
        self.assertEqual(error.exception.code, "timeout")
        self.assertEqual(error.exception.trace["exit_evidence"], "confirmed")

    @unittest.skipUnless(os.name == "nt", "fresh-session Windows Job fixture")
    def test_retained_source_is_bound_then_closed_without_faking_old_exit(self):
        with patch("workbench.execution.managed_process.ManagedProcess.run", self.fake_exit("failed", "unknown")):
            with self.assertRaises(DocsError) as error:
                self.call(request_id="old")
        self.assertEqual(error.exception.code, "exit_unknown")
        original = self.query("SELECT content FROM workbench_messages WHERE id=1")[0][0]
        changed = json.loads(original)
        changed["purpose"] = "summary"
        changed["child_id"] = digest([changed["request_id"], changed["purpose"], changed["input_digest"]])
        with closing(self.db()) as db, db:
            db.execute("UPDATE workbench_messages SET content=? WHERE id=1", (canonical(changed),))
        coordinator = RecoveryCoordinator(self.db_path, "new-instance", enabled=True)
        with coordinator.connection() as db:
            with self.assertRaises(RecoveryConflict):
                coordinator.target(db, "codex", "docs:" + "a" * 64)
        with closing(self.db()) as db, db:
            db.execute("UPDATE workbench_messages SET content=? WHERE id=1", (original,))
        self.backend.instance_id = "new-instance"
        result = self.call(request_id="fresh")
        self.assertTrue(result.ok, result)
        self.assertFalse(result.trace["recovery"]["exit_confirmed"])
        self.assertIn("未确认", result.trace["recovery"]["notice"])
        self.assertTrue(result.trace["recovery"]["operation_id"])
        self.assertEqual(self.query("SELECT state,exit_confirmed FROM execution_runs ORDER BY rowid")[0], ("recovery_closed", 0))
        self.assertEqual(self.query("SELECT state,fresh_required FROM execution_domains"), [("idle", 1)])

    def test_malformed_purpose_is_a_source_error_not_a_type_error(self):
        value = source_payload(self.context(), "answer")
        value["purpose"] = []
        message = {"id": 1, "conversation_id": "docs:" + "a" * 64, "sender_id": "codex", "recipient_id": "user", "content": canonical(value)}
        with self.assertRaises(DocsError) as error:
            validate_source_event(message)
        self.assertEqual(error.exception.code, "source_invalid")

    def test_metadata_events_are_absent_from_ordinary_conversation_list(self):
        with closing(self.db()) as db, db:
            for room in ("ordinary", "Docs:ordinary", "docs:reserved"):
                db.execute("""INSERT INTO workbench_messages
                    (conversation_id,sender_id,recipient_id,content,created_at,status)
                    VALUES (?,'codex','user','metadata','date','pending')""", (room,))
        def open_database():
            db = self.db()
            db.row_factory = sqlite3.Row
            return db
        rows = web_store.fetch_conversations(open_database=open_database)
        self.assertEqual({row["conversation_id"] for row in rows}, {"ordinary", "Docs:ordinary"})


if __name__ == "__main__":
    unittest.main()
