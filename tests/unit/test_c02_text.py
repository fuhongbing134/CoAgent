"""C02 A1–A6: real parsing, scheduling, persistence and GET route with scripted replies."""
from io import BytesIO
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from workbench.agents.agent_registry import default_registry
from workbench.collaboration.collaboration_entry import parse_entry_response
from workbench.collaboration.collaboration_protocol import HANDOFF_FIELDS, strict_object
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.collaboration.waiting_scope import decode_questions
from workbench.web.routes import ChatHandler


DSH = "deepseek-harness"


def task(key, agent, *depends_on):
    instructions = {"old": "登记", "calc": "计算排队时间差", "review": "复核计算"}
    return dict(task_id=key, agent_id=agent, instruction=instructions[key], depends_on=list(depends_on))


def plan(*tasks, owner=DSH, final="codex"):
    return dict(owner_id=owner, final_responder_id=final, tasks=list(tasks))


def receipt(status="completed", *, invite="", **options):
    data = dict(protocol_version=1, status=status, questions=[], handoff={k: "无" for k in HANDOFF_FIELDS})
    data.update(options)
    text = "可读答复\n```agent-collaboration\n" + json.dumps(data, ensure_ascii=False) + "\n```"
    return text + ("\n@" + invite if invite else "")


class TextContractTests(unittest.TestCase):
    def test_strict_object_rejects_invalid_wire_data(self):
        for raw in ("[]", "}{", "{}{}", None, '{"id":NaN}', '{"id":1e999}',
                    r'{"scope":"\ud800"}', "[" * 2000 + "]" * 2000):
            with self.subTest(sample=str(raw)[:24]), self.assertRaises(ValueError):
                strict_object(raw)

    def test_duplicate_keys_at_each_boundary_and_illegal_roles(self):
        for name in (r"\ud800", "PRIVATE_KEY"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "^duplicate JSON key$"):
                strict_object('{"' + name + '":1,"' + name + '":2}')
        valid = receipt("continue_work", plan=plan(task("old", DSH)))
        for key in ("status", "handoff", "evidence", "owner_id", "task_id", "depends_on"):
            duplicate = valid.replace(f'"{key}":', f'"{key}":null,"{key}":')
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "duplicate JSON key: " + key):
                parse_entry_response(duplicate)
        for role in ("entry", "owner", "collaborator", "final"):
            phase = "final_delivery" if role == "final" else "collaboration"
            for raw in (receipt("waiting_user"), receipt("blocked"), receipt(custom="field"),
                        receipt("request_collaboration"), receipt(invite="Grok"), receipt() + receipt(),
                        receipt().replace('"questions": []', '"questions": [], "questions": []')):
                with self.subTest(role=role, raw=raw), self.assertRaises(ValueError):
                    parse_entry_response(raw, role=role, phase=phase)
        for role in ("collaborator", "final"):
            with self.subTest(role=role), self.assertRaises(ValueError):
                parse_entry_response(valid, role=role)
        with self.assertRaisesRegex(ValueError, "final delivery"):
            parse_entry_response(receipt("blocked", blocked_reason="缺资料"), role="final", phase="final_delivery")
        with self.assertRaises(ValueError):
            parse_entry_response(receipt().replace('"questions": []', '"questions": ' + "[" * 600 + "]" * 600))


class TextSchedulingTests(unittest.TestCase):
    def start(self, entry, replies, owner=DSH, *, deadline=False, isolated=False):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "case.db"
        self.calls, self.prompts, self.replies = [], [], list(replies)
        self.deadline = deadline
        self.isolated = isolated
        service = self.restart()
        request = "你先计算，Grok 复核，Codex 汇总。" if isolated else "选择指标后比较两组资料。"
        service.register_entry("job", "room", owner, request,
                               parse_entry_response(entry)[1], entry)
        return service

    def restart(self):
        def invoke(job, agent, role, prompt, **options):
            self.calls.append((agent, "clarify" if options.get("entry_mode") else role))
            self.prompts.append(prompt)
            return InvocationResult("completed", self.replies.pop(0), True,
                                    isolated=self.isolated and bool(options.get("execution_policy")))

        return CollaborationService(self.path, invoke, lambda job: True,
                                    correction_guard=(lambda db, job, attempt: "fixture") if self.isolated else None,
                                    deadline_enabled=self.deadline, deadline_clock=lambda: 123000)

    def grants(self, service):
        with service.store.transaction() as db:
            row = db.execute("SELECT targets FROM collab_authorizations WHERE job_id='job'").fetchone()
            return json.loads(row[0])

    def http(self, service, action=None):
        # Run the production routes and JSON serializer with an in-memory response sink.
        handler = ChatHandler.__new__(ChatHandler)
        handler.path = "/api/collaboration/tasks?conversation_id=room"
        handler.server = SimpleNamespace(server_port=8888)
        handler.headers = {"Host": "127.0.0.1:8888"}
        handler.collaboration_service = lambda: service
        responses = []
        handler.send_bytes = lambda status, kind, body: responses.append((status, json.loads(body)))
        if action is None:
            handler.do_GET()
        else:
            raw = json.dumps(action).encode()
            handler.path = "/api/collaboration/action"
            handler.rfile = BytesIO(raw)
            handler.CAPABILITY_TOKEN = "fixture"
            handler.headers.update({"Content-Length": str(len(raw)), "Origin": "http://127.0.0.1:8888",
                                    "X-Capability-Token": "fixture"})
            handler.do_POST()
        self.assertEqual(len(responses), 1)
        return responses[0]

    def route(self, service):
        status, snapshot = self.http(service)
        self.assertEqual(status, 200)
        self.assertEqual(snapshot["server_now_ms"], 123000)
        self.assertEqual(len(snapshot["tasks"]), 1)
        return snapshot["tasks"][0]

    def test_each_owner_with_reviewer_and_with_only_self_work(self):
        agents = ("codex", DSH, "grok")
        for index, owner in enumerate(agents):
            reviewer, final = agents[(index + 1) % 3], agents[(index + 2) % 3]
            for mixed in (True, False):
                with self.subTest(owner=owner, mixed=mixed):
                    tasks, order = [task("calc", owner)], [(owner, "collaborator")]
                    if mixed:
                        tasks.append(task("review", reviewer, "calc"))
                        order.append((reviewer, "collaborator"))
                    order.extend([(owner, "owner"), (final, "final")])
                    name = default_registry().require(reviewer).name
                    entry = receipt("request_collaboration" if mixed else "continue_work",
                                    invite=name if mixed else "", plan=plan(*tasks, owner=owner, final=final))
                    service = self.start(entry, [receipt()] * len(order), owner)
                    service.drive("job")
                    service.drive("job")
                    self.assertEqual(self.calls, order)
                    self.assertEqual(self.grants(service), [reviewer] if mixed else [])
                    view, saved, _ = service.material("job")
                    self.assertEqual(view["state"]["phase"], "completed")
                    self.assertEqual(view["plan"]["tasks"], tasks)
                    self.assertTrue(all(t["state"] == "completed" for t in saved))
                    self.assertIn("受邀人已有对应待办", self.prompts[-2])
                    self.assertIn('depends_on=["calc"]', self.prompts[-2])

    def test_old_no_plan_wait_restarts_and_replans_once(self):
        entry = receipt("waiting_user", questions=["排队时间还是错误率？"])
        resolved = receipt("continue_work", plan=plan(task("calc", DSH), final=DSH))
        for timed in (False, True):
            with self.subTest(timed=timed):
                service = self.start(entry, [resolved, receipt(), receipt()], deadline=timed)
                service.drive("job")
                before = self.route(service)
                restarted = self.restart()
                self.assertEqual(self.route(restarted), before)
                restarted.drive("job")
                self.assertEqual(self.calls, [])
                generation = before["deadline"]["generation"] if timed else None
                restarted.store.operate("job", "room", "a", "answer", "排队时间", question_generation=generation)
                restarted.drive("job")
                restarted.drive("job")
                self.assertEqual(self.calls, [(DSH, "clarify"), (DSH, "collaborator"), (DSH, "owner")])
                self.assertEqual(self.route(restarted)["state"]["phase"], "completed")

    def test_replan_keeps_explicit_independent_scope_while_waiting_again(self):
        first = receipt("waiting_user", questions=["选哪个指标？"])
        second = receipt("waiting_user", questions=["选哪个时段？"], independent_task_ids=["old"],
                         plan=plan(task("old", DSH), task("calc", DSH, "old")))
        service = self.start(first, [second, receipt()])
        service.store.operate("job", "room", "a", "answer", "排队时间")
        service.drive("job")
        restarted = self.restart()
        restarted.drive("job")
        view, tasks, _ = restarted.material("job")
        self.assertEqual(view["state"]["phase"], "waiting_user")
        questions, scope = decode_questions(view["state"]["questions"])
        self.assertEqual(questions, ["选哪个时段？"])
        self.assertIsNotNone(scope)
        self.assertEqual(scope["independent_task_ids"], ["old"])
        self.assertEqual(self.calls, [(DSH, "clarify"), (DSH, "collaborator")])
        self.assertEqual([(t["task_id"], t["state"]) for t in tasks], [("old", "completed"), ("calc", "pending")])

    def test_tampered_waiting_source_is_not_replayed(self):
        entry = receipt("waiting_user", questions=["选哪个指标？"])
        service = self.start(entry, [])
        with service.store.transaction() as db:
            malformed = entry.replace('"status":', '"status":"blocked", "status":')
            db.execute("UPDATE collab_calls SET text=? WHERE call_id='entry'", (malformed,))
        service = self.restart()
        service.store.operate("job", "room", "a", "answer", "排队时间")
        service.drive("job")
        service.drive("job")
        self.assertEqual(self.calls, [])
        self.assertEqual(self.route(service)["state"]["phase"], "failed")

    def test_http_confirmation_binds_persisted_card_and_never_uses_answer(self):
        new = [task("calc", DSH, "old"), task("review", "grok", "calc")]
        service = self.start(receipt("continue_work", plan=plan(task("old", DSH))),
                             [receipt(), receipt("waiting_user", questions=["选哪个指标？"]),
                              receipt("request_collaboration", invite="Grok"),
                              receipt("request_collaboration", invite="Grok", plan=plan(*new))],
                             deadline=True, isolated=True)
        service.drive("job")
        first = self.route(service)["deadline"]["generation"]
        service.store.operate("job", "room", "a", "answer", "选排队时间", question_generation=first)
        service.drive("job")
        before = self.route(service)
        service = self.restart()
        self.assertEqual(before, self.route(service))
        card = before["correction"]
        self.assertEqual(card["status"], "pending")
        self.assertEqual(card["tasks"], new)
        self.assertEqual(card["generation"], before["deadline"]["generation"])
        self.assertNotEqual(card["generation"], first)
        self.assertIn("选排队时间", card["basis"])
        self.assertIn("Grok", card["scope"])
        notices = []
        service.action_changed = notices.append
        body = dict(job_id="job", conversation_id="room", operation_id="choice",
                    question_generation=card["generation"])
        self.assertEqual(self.http(service, dict(body, action="answer", content="好"))[0], 400)
        body.update(action="confirm_correction", candidate_version=card["candidate_version"])
        self.assertEqual(self.http(service, dict(body, candidate_version="stale"))[0], 400)
        self.assertEqual(notices, [])
        status, response = self.http(service, body)
        self.assertEqual(status, 200)
        self.assertEqual(response["task"]["correction"]["status"], "applied")
        self.assertFalse(self.http(service, body)[1]["changed"])
        self.assertEqual(notices, ["job"])
        self.assertEqual(self.grants(service), ["grok"])
        self.assertEqual(len(self.calls), 4)

    def test_wait_or_block_then_append_without_repeating_done_work(self):
        for state in ("waiting_user", "blocked"):
            for empty in (False, True):
                with self.subTest(state=state, empty=empty):
                    fields = {"questions": ["哪个指标？"]} if state == "waiting_user" else {"blocked_reason": "未选指标"}
                    if empty:
                        fields["plan"] = plan()
                    update = receipt("request_collaboration", invite="Grok",
                                     plan=plan(task("calc", DSH, "old"), task("review", "grok", "calc")))
                    service = self.start(receipt("continue_work", plan=plan(task("old", DSH))),
                                         [receipt(), receipt(state, **fields), update, *[receipt()] * 4])
                    service.drive("job")
                    before = service.material("job")[1]
                    self.assertEqual(self.route(service)["state"]["phase"], state)
                    self.assertEqual(self.grants(service), [])
                    self.assertEqual([(t["task_id"], t["state"]) for t in before], [("old", "completed")])
                    self.assertTrue(before[0]["result"])
                    service = self.restart()
                    service.store.operate("job", "room", "a", "answer", "排队时间")
                    service.drive("job")
                    service.drive("job")
                    self.assertEqual(self.calls, [(DSH, "collaborator"), (DSH, "owner"), (DSH, "owner"),
                                                  (DSH, "collaborator"), ("grok", "collaborator"),
                                                  (DSH, "owner"), ("codex", "final")])
                    self.assertEqual(self.grants(service), ["grok"])
                    view, saved, _ = service.material("job")
                    self.assertEqual(saved[0], before[0])
                    self.assertEqual(view["state"]["phase"], "completed")

    def test_invite_without_plan_only_uses_existing_waiting_task(self):
        for assigned in (False, True):
            with self.subTest(assigned=assigned):
                tasks = [task("old", DSH)]
                if assigned:
                    tasks.append(task("review", "grok", "old"))
                replies = [receipt(), receipt("waiting_user", questions=["选哪个指标？"]),
                           receipt("request_collaboration", invite="Grok")]
                service = self.start(receipt("continue_work", plan=plan(*tasks)), replies + [receipt()] * 3)
                service.drive("job")
                before = service.material("job")[1][0]
                service.store.operate("job", "room", "a", "answer", "排队时间")
                service.drive("job")
                service.drive("job")
                view = self.route(self.restart())
                self.assertEqual(self.grants(service), ["grok"] if assigned else [])
                self.assertEqual(view["state"]["phase"], "completed" if assigned else "failed")
                self.assertEqual(view["plan"]["tasks"], tasks)
                self.assertEqual(service.material("job")[1][0], before)
                self.assertEqual(self.calls, [(DSH, "collaborator"), (DSH, "owner"), (DSH, "owner")] +
                                 ([("grok", "collaborator"), (DSH, "owner"), ("codex", "final")] if assigned else []))
                if not assigned:
                    self.assertEqual(view["completed_task_ids"], ["old"])
                    self.assertIn("Grok", view["failure_message"])

    def test_invalid_owner_append_never_modifies_done_work_or_grants(self):
        old = task("old", DSH)
        calc, review = task("calc", DSH, "old"), task("review", "grok", "calc")
        valid = receipt("request_collaboration", invite="Grok", plan=plan(calc, review))
        for broken in [valid.replace('"instruction":', '"extra":false, "instruction":', 1),
                       valid.replace('"depends_on":', '"depends_on":[], "depends_on":', 1),
                       valid.replace('["old"]', '["review"]'),
                       valid.replace('"owner_id": "deepseek-harness"', '"owner_id": "grok"'),
                       valid.replace('"task_id": "review"', '"task_id": "calc"'),
                       valid.replace('request_collaboration', 'continue_work')]:
            with self.subTest(broken=broken):
                service = self.start(receipt("continue_work", plan=plan(old)), [receipt(), broken])
                service.drive("job")
                service.drive("job")
                view, saved, calls = service.material("job")
                self.assertEqual(view["state"]["phase"], "failed")
                self.assertEqual(view["plan"]["tasks"], [old])
                self.assertEqual([(t["task_id"], t["state"]) for t in saved], [("old", "completed")])
                self.assertEqual(self.calls, [(DSH, "collaborator"), (DSH, "owner")])
                self.assertEqual(calls[-1]["state"], "failed")
                self.assertEqual(self.grants(service), [])
