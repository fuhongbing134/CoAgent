"""Real SQLite and real loopback HTTP requests; no mocked services."""

import http.client
import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.collaboration_http import handle_action_request
from tests.unit.test_collaboration_foundation import payload


class ActionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = ActionStore(Path(self.temp.name) / "actions.db")
        self.store.create("job", "Original", payload()["plan"])
        self.store.initialize("job")
        self.store.bind("job", "conversation")

    def waiting(self):
        self.store.reserve("job", [("question", "codex", "owner")])
        item = payload()
        item.pop("plan")
        item.update(status="waiting_user", questions=["Scope?"])
        self.store.accept("job", "question", "Scope?", item)

    def test_answer_dedup_and_persistence(self):
        self.waiting()
        def answer(_):
            return self.store.operate("job", "conversation", "answer-1", "answer", "Windows")
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(answer, range(2))), [False, True])
        reopened = ActionStore(self.store.path)
        view = reopened.view("job", "conversation")
        self.assertEqual(view["state"]["phase"], "working")
        self.assertEqual(view["state"]["used"], 2)  # user answer itself is free
        self.assertEqual(len(view["updates"]), 1)
        self.assertEqual(view["events"][0]["kind"], "resume_owner")
        with self.assertRaises(ValueError):
            answer = reopened.operate("job", "conversation", "answer-1", "answer", "Linux")

    def test_early_finish_requires_transport_ack_and_stop_wins(self):
        self.store.reserve("job", [("work", "codex", "owner")])
        self.store.operate("job", "conversation", "finish", "finalize")
        self.assertEqual(self.store.snapshot("job")["phase"], "quiescing")
        self.assertFalse(self.store.accept("job", "work", "late", payload()))
        with self.assertRaises(ValueError):
            self.store.reserve("job", [("final", "deepseek-harness", "final")])
        self.store.operate("job", "conversation", "stop", "stop")
        self.assertFalse(self.store.confirm_quiescent("job", "finish"))
        self.store.confirm_quiescent("job", "stop")
        self.assertEqual(self.store.snapshot("job")["phase"], "stopped")

    def test_finalize_and_limits(self):
        self.store.operate("job", "conversation", "limit", "set_limit", round_limit=10)
        self.assertEqual(self.store.snapshot("job")["round_limit"], 10)
        self.store.operate("job", "conversation", "finish", "finalize")
        self.assertTrue(self.store.confirm_quiescent("job", "finish"))
        self.assertEqual(self.store.snapshot("job")["phase"], "final_ready")
        self.assertFalse(self.store.confirm_quiescent("job", "finish"))
        with self.assertRaises(ValueError):
            self.store.view("job", "other")

    def read_http(self, job=None, room="conversation", host="localhost:8888", token="fixture"):
        # Exercise both real routes and their JSON serialization without opening a socket.
        from workbench.web.routes import ChatHandler
        handler = ChatHandler.__new__(ChatHandler)
        focus = {"area": "collab", "conversation": room, "target": "job"}
        handler.server = SimpleNamespace(server_port=8888, desktop_focus=focus)
        handler.headers = {"Host": host}
        handler.collaboration_service = lambda: SimpleNamespace(store=self.store, action_changed=self.fail)
        replies = []
        handler.send_bytes = lambda status, kind, body: replies.append((status, json.loads(body)))
        if job is None:
            handler.path = "/api/collaboration/tasks?conversation_id=" + room
            handler.do_GET()
        else:
            raw = json.dumps(dict(action="view", job_id=job, conversation_id=room)).encode()
            handler.path = "/api/collaboration/action"
            handler.CAPABILITY_TOKEN = "fixture"
            handler.headers.update({"Origin": "http://" + host, "X-Capability-Token": token,
                                    "Content-Length": str(len(raw))})
            handler.rfile = BytesIO(raw)
            handler.do_POST()
        self.assertEqual(len(replies), 1)
        return replies[0]

    def test_unavailable_plan_reads(self):
        self.store.create("healthy", "Intact", payload()["plan"])
        self.store.initialize("healthy")
        self.store.bind("healthy", "conversation")
        status, healthy = self.read_http("healthy")
        self.assertEqual((status, healthy["request"]), (200, "Intact"))
        plan = payload()["plan"]
        damaged = {"json": "{", "encoding": b"\x80", "array": "[]", "null": "null", "missing": "{}",
                   "no tasks": json.dumps({k: v for k, v in plan.items() if k != "tasks"}),
                   "null tasks": json.dumps(dict(plan, tasks=None)),
                   "bad step": json.dumps(dict(plan, tasks=[{}])),
                   "no instruction": json.dumps(dict(plan, tasks=[dict(task_id="secret", agent_id="codex")])),
                   "bad owner": json.dumps(dict(plan, owner_id=[])),
                   "null owner": json.dumps(dict(plan, owner_id=None)),
                   "bad responder": json.dumps(dict(plan, final_responder_id={})),
                   "duplicate field": '{"tasks":null,' + json.dumps(plan)[1:],
                   "unpaired surrogate": json.dumps(plan).replace("Research", r"\ud800")}
        for name, raw in damaged.items():
            with self.store.transaction() as db:
                db.execute("UPDATE collab_jobs SET plan=CAST(? AS TEXT) WHERE job_id='job'", (raw,))
            before = Path(self.store.path).read_bytes()
            with self.subTest(case=name, method="GET"):
                status, listing = self.read_http()
                self.assertEqual(status, 200)
                self.assertEqual(listing["tasks"], [healthy, {"unavailable": True, "state": {"job_id": "job"}}])
            with self.subTest(case=name, method="POST"):
                self.assertEqual(self.read_http("job"), (503, {"error": "任务记录无法核实。请检查原运行和已有成果，勿重复提交。"}))
                self.assertEqual(self.read_http("healthy"), (200, healthy))
            self.assertEqual(Path(self.store.path).read_bytes(), before)

    def test_historical_plans_do_not_need_current_dispatch_eligibility(self):
        plan = payload()["plan"]
        original = dict(plan, owner_id="former", tasks=[dict(plan["tasks"][0], agent_id="former")])
        for saved in (dict(plan, tasks=[]), original):
            with self.subTest(plan=saved):
                with self.store.transaction() as db:
                    db.execute("UPDATE collab_jobs SET plan=? WHERE job_id='job'", (json.dumps(saved),))
                    db.execute("UPDATE collab_lifecycle SET phase='completed' WHERE job_id='job'")
                before = Path(self.store.path).read_bytes()
                status, task = self.read_http("job")
                self.assertEqual(status, 200)
                self.assertEqual(task["plan"], saved)
                status, listing = self.read_http()
                self.assertEqual((status, listing["tasks"]), (200, [task]))
                self.assertEqual(Path(self.store.path).read_bytes(), before)

    def test_unavailable_plan_authorization(self):
        with self.store.transaction() as db:
            db.execute("UPDATE collab_jobs SET plan='{' WHERE job_id='job'")
        before = Path(self.store.path).read_bytes()
        self.assertEqual(self.read_http(host="foreign")[0], 403)
        self.assertEqual(self.read_http("job", token="wrong")[0], 403)
        status, listing = self.read_http(room="other")
        self.assertEqual((status, listing["tasks"]), (200, []))
        for job in ("job", "unbound"):
            self.assertEqual(self.read_http(job, room="other"),
                             (400, {"error": "job does not belong to conversation"}))
        self.assertEqual(Path(self.store.path).read_bytes(), before)

    def test_real_http_security_and_update(self):
        store = self.store
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                handle_action_request(self, store, "test-token")
            def send_json(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *args):
                pass
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_port
            def post(value, authorized=True):
                connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                try:
                    headers = {"Content-Type": "application/json"}
                    if authorized:
                        headers.update({"Origin": f"http://127.0.0.1:{port}", "X-Capability-Token": "test-token"})
                    connection.request("POST", "/api/collaboration/action", json.dumps(value), headers)
                    response = connection.getresponse()
                    return response.status, json.loads(response.read())
                finally:
                    connection.close()
            request = dict(job_id="job", conversation_id="conversation", operation_id="add", action="append", content="Windows")
            self.assertEqual(post(request, False)[0], 403)
            self.assertEqual(post(request)[0], 200)
            self.assertFalse(post(request)[1]["changed"])
            request["conversation_id"] = "other"
            self.assertEqual(post(request)[0], 400)
            self.assertEqual(post([])[0], 400)
            view = dict(action="view", job_id="job", conversation_id="conversation")
            self.assertEqual(post(view)[0], 200)
            with store.transaction() as db:
                db.execute("UPDATE collab_jobs SET plan='{' WHERE job_id='job'")
            self.assertEqual(post(view), (503, {"error": "任务记录无法核实。请检查原运行和已有成果，勿重复提交。"}))
            with store.transaction() as db:
                self.assertEqual(db.execute("SELECT plan FROM collab_jobs WHERE job_id='job'").fetchone()[0], '{')
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def fail_owner(self):
        self.store.reserve('job', [('bad-owner', 'codex', 'owner')])
        self.assertFalse(self.store.accept('job', 'bad-owner', 'Rejected owner', None,
                                           error='Invalid protocol'))

    def test_failed_view_reports_no_cleanup_after_calls_settle(self):
        self.fail_owner()
        view = self.store.view('job', 'conversation')
        self.assertEqual(view['state']['phase'], 'failed')
        self.assertFalse(view['cleanup_pending'])

    def test_failed_view_retains_cleanup_for_reserved_call(self):
        self.store.reserve('job', [('pending-owner', 'codex', 'owner')])
        with self.store.transaction() as db:
            db.execute("UPDATE collab_lifecycle SET phase='failed' WHERE job_id='job'")
        self.assertTrue(self.store.view('job', 'conversation')['cleanup_pending'])

    def test_failed_view_retains_cleanup_for_pending_stop_event(self):
        self.fail_owner()
        with self.store.transaction() as db:
            db.execute("INSERT INTO collab_events(job_id,operation_id,kind) VALUES ('job','cleanup','cancel_then_stop')")
        self.assertTrue(self.store.view('job', 'conversation')['cleanup_pending'])

    def test_failed_view_requires_run_exit_evidence(self):
        self.fail_owner()
        with self.store.transaction() as db:
            db.execute("""INSERT INTO execution_runs(run_id,agent_id,conversation_id,
                source_kind,source_job_id,source_call_id,instance_id,config_snapshot,state)
                VALUES ('run','codex','conversation','collaboration','job','bad-owner','fixture','{}','failed')""")
            db.execute("INSERT INTO execution_domains(agent_id,conversation_id) VALUES ('codex','conversation')")
        self.assertTrue(self.store.view('job', 'conversation')['cleanup_pending'])
        with self.store.transaction() as db:
            db.execute("UPDATE execution_runs SET exit_confirmed=1 WHERE run_id='run'")
        self.assertFalse(self.store.view('job', 'conversation')['cleanup_pending'])


if __name__ == "__main__":
    unittest.main()
