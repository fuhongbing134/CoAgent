import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from tests.unit.test_collaboration_foundation import payload
from workbench.collaboration.isolated_deadline import IsolatedDeadlineCard, IsolatedDeadlineStore


class IsolatedDeadlineTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "deadline.db"
        self.now = 0
        self.store = self.reopen()
        self.store.create("job", "request", payload()["plan"])
        self.publish("first")

    def reopen(self):
        return IsolatedDeadlineStore(self.path, lambda: self.now)

    def publish(self, generation):
        return self.store.publish("job", "session", generation, "codex", {"question": generation})

    def receive(self, operation, answer="approve"):
        return self.store.receive("job", "session", "first", operation, answer)

    def view(self):
        return self.store.deadline_view("job", "session")

    def test_restart_keeps_deadline_and_accepts_strictly_earlier_answer(self):
        self.now = 179_999
        self.receive("op", "reject")
        self.store = self.reopen()
        self.assertEqual(self.publish("first"), 180_000)
        self.assertEqual(self.store.observe("job", "op"), [("first", "codex", "reject")])
        self.assertEqual(self.store.observe("job", "op"), [])
        self.now += 1
        self.store.scan("job")
        self.assertIsNone(self.view()["final"])

    def test_scanner_wins_before_confirmation_and_keeps_late_supplement(self):
        self.now = 179_999
        self.receive("unconfirmed")
        self.now = 180_000
        with ThreadPoolExecutor(max_workers=2) as workers:
            list(workers.map(lambda _: self.store.scan("job"), range(2)))
        frozen = self.view()["final"]
        self.assertEqual(frozen["reason"], "expired")
        self.assertEqual(frozen["snapshot"]["receipts"][0]["timing"], "unproven")
        self.assertEqual(self.reopen().observe("job", "unconfirmed"), [])
        self.receive("exact")
        self.store.observe("job", "exact")
        self.now += 1
        self.receive("after")
        self.assertFalse(self.receive("after"))
        with self.assertRaises(ValueError):
            self.receive("after", "reject")
        self.assertEqual([r["timing"] for r in self.view()["receipts"]],
                         ["unproven", "late", "late"])
        self.assertEqual(self.view()["final"], frozen)

    def test_distinct_generations_and_stop_win_over_expiration(self):
        self.now = 1
        self.publish("second")
        self.receive("op")
        self.store.observe("job", "op")
        self.assertTrue(self.store.stop("job"))
        self.now = 180_001
        self.reopen().scan("job")
        self.assertEqual(self.view()["final"]["reason"], "stopped")
        self.assertEqual([q["decision"] for q in self.view()["questions"]], ["approve", None])
        with self.assertRaises(ValueError):
            self.store.receive("job", "other", "first", "cross", "approve")

    def start_http(self):
        test = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                IsolatedDeadlineCard(test.store).handle_post(self, "test-token")

            def send_json(self, status, body):
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server.server_port

    def post(self, port, action, *, generation=None, decision="approve", operation=None,
             conversation="session", token="test-token"):
        body = dict(job_id="job", conversation_id=conversation, action=action)
        if action == "answer":
            body.update(operation_id=operation, content=dict(generation=generation, decision=decision))
        connection = HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            connection.request("POST", "/collaboration/action", json.dumps(body),
                               {"Origin": f"http://127.0.0.1:{port}", "X-Capability-Token": token})
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_http_answers_release_only_fully_authorized_work(self):
        port = self.start_http()
        for generation in ("second", "third"):
            self.store.publish("job", "session", generation, "codex",
                               {"question": generation, "task_ids": ["review"], "impact": "review"})
        calls = []

        def script(call):
            calls.append((call["kind"], call["subject"], call["target"]))
            return "completed", "result"

        self.assertFalse(self.store.step("job", "review", script))
        self.assertTrue(self.store.step("job", "research", script))
        self.store = self.reopen()
        self.now = 179_999
        self.assertEqual(self.post(port, "view")[1]["questions"][0]["deadline"], 180_000)
        self.assertEqual(self.post(port, "view", token="wrong")[0], 403)
        self.assertEqual(self.post(port, "view", conversation="other")[0], 400)
        for generation in ("second", "third"):
            self.assertFalse(self.store.step("job", "review", script))
            status, response = self.post(port, "answer", generation=generation, operation=generation)
            self.assertEqual(status, 200)
            self.assertTrue(response["changed"])
            self.assertTrue(self.reopen().step("job", None, script))
            self.assertFalse(self.post(port, "answer", generation=generation, operation=generation)[1]["changed"])
            self.assertFalse(self.reopen().step("job", None, script))
        self.assertTrue(self.store.step("job", "review", script))
        self.assertEqual(calls, [("task", "research", "codex"), ("resume", "second", "codex"),
                                 ("resume", "third", "codex"), ("task", "review", "deepseek-harness")])
        self.assertEqual(self.view()["budget"]["used"], 5)

    def test_expiry_during_script_freezes_and_supplements_original_card(self):
        port = self.start_http()

        def script(call):
            self.now = 180_000
            self.reopen().scan("job")
            return "completed", "after snapshot"

        self.assertTrue(self.store.step("job", "research", script))
        frozen = self.view()["final"]
        self.assertEqual(frozen["snapshot"]["tasks"][0]["state"], "running")
        self.assertFalse(self.store.stop("job"))
        for operation, instant in (("exact", 180_000), ("late", 180_001)):
            self.now = instant
            self.assertEqual(self.post(port, "answer", generation="first", operation=operation)[0], 200)
        self.assertFalse(self.store.step("job", "review", script))
        delivered = []

        def finalize(call):
            delivered.append(call["input"])
            return "completed", "partial delivery"

        with ThreadPoolExecutor(max_workers=2) as pool:
            outcomes = list(pool.map(lambda _: self.reopen().step("job", None, finalize), range(2)))
        self.assertEqual(sorted(outcomes), [False, True])
        self.assertEqual(delivered, [frozen["snapshot"]])
        card = self.post(port, "view")[1]
        self.assertEqual(card["final"], frozen)
        self.assertEqual(card["calls"][0]["result"], "after snapshot")
        self.assertEqual([row["timing"] for row in card["receipts"]], ["late", "late"])
        self.assertEqual(card["budget"]["used"], 3)

    def test_reject_resumes_owner_and_unknown_script_launch_is_not_replayed(self):
        self.store.publish("job", "session", "second", "codex",
                           {"question": "review permission", "task_ids": ["review"]})
        self.store.step("job", "research", lambda _: ("completed", "ready"))
        port = self.start_http()
        self.now = 179_999
        self.assertEqual(self.post(port, "answer", generation="second", decision="reject",
                                   operation="reject")[0], 200)

        def interrupted(call):
            self.assertEqual(call["target"], "codex")
            self.assertEqual(call["input"]["answer"], "reject")
            raise RuntimeError("lost result")

        with self.assertRaisesRegex(RuntimeError, "lost result"):
            self.store.step("job", None, interrupted)
        restarted = self.reopen()
        self.assertFalse(restarted.step("job", None, interrupted))
        self.assertFalse(restarted.step("job", "review", interrupted))
        self.assertTrue(restarted.record_result("job", "resume", "second", "completed", "reconciled"))
        self.assertFalse(restarted.record_result("job", "resume", "second", "completed", "duplicate"))

    def test_budget_exhaustion_keeps_final_slot_and_stop_closes_dispatch(self):
        self.store.create("limited", "request", payload()["plan"], round_limit=3)
        self.store.publish("limited", "session", "question", "codex", {"question": "scope"})
        calls = []

        def script(call):
            calls.append(call["kind"])
            return "completed", "result"

        self.assertTrue(self.store.step("limited", "research", script))
        self.assertFalse(self.store.step("limited", "review", script))
        self.assertTrue(self.store.stop("limited"))
        self.now = 180_000
        self.assertFalse(self.reopen().step("limited", "review", script))
        self.assertTrue(self.reopen().step("limited", None, script))
        self.assertFalse(self.reopen().step("limited", None, script))
        self.assertEqual(calls, ["task", "final"])
