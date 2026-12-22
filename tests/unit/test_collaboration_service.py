"""Service contract tests; scripted results are not real Agent/CLI evidence."""

import subprocess
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.collaboration_entry import (
    INVITATION_CONTRACT, PLANNING_ROLE_CONTRACT, entry_prompt, parse_entry_response,
)
from tests.unit.test_collaboration_foundation import payload


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "service.db"

    @staticmethod
    def non_protocol_process(job, agent, role, prompt, **kwargs):
        # Actual unrelated program output verifies rejection, not Agent semantics.
        process = subprocess.run([sys.executable,"-c","import sys; print(sys.version_info.major)"],
                                 capture_output=True,text=True,timeout=10)
        return ("completed" if process.returncode == 0 else "failed",process.stdout)

    @staticmethod
    def no_process_to_cancel(job):
        # These tests have no running child when invoking cancellation events.
        return True

    def service(self):
        return CollaborationService(self.path,self.non_protocol_process,self.no_process_to_cancel)

    def test_final_only_prompt_example_dispatches_no_ordinary_final_task(self):
        example = re.findall(r"```agent-collaboration\n.*?\n```\n@[^\n]+",
                             entry_prompt("Read-only request"), re.S)[0]
        entry = parse_entry_response(example)[1]
        invoked = []

        def scripted_transport(job, agent, role, prompt, **kwargs):
            invoked.append((agent, role, prompt))
            reply = payload()
            reply.pop("plan")
            reply["handoff"]["evidence"] = "Controlled fixture; no real model or file-read claim"
            return "completed", "Fixture\n```agent-collaboration\n" + json.dumps(reply) + "\n```"

        service = CollaborationService(self.path, scripted_transport, self.no_process_to_cancel)
        service.register_entry("final-only", "conversation", "codex", "Read-only request", entry, example)
        service.drive("final-only")
        service.drive("final-only")
        view, tasks, calls = service.material("final-only")
        self.assertEqual([(agent, role) for agent, role, _ in invoked],
                         [("deepseek-harness", "collaborator"), ("codex", "owner"), ("grok", "final")])
        for prompt in [entry_prompt("Read-only request"), *(p for _, _, p in invoked)]:
            self.assertIn(PLANNING_ROLE_CONTRACT, prompt)
            self.assertIn(INVITATION_CONTRACT, prompt)
            self.assertIn("每个 JSON 键只写一次", prompt)
        self.assertEqual([(t["agent_id"], t["state"]) for t in tasks], [("deepseek-harness", "completed")])
        self.assertEqual([c["role"] for c in calls], ["entry", "collaborator", "owner", "final"])
        self.assertEqual((view["state"]["phase"], view["state"]["used"]), ("completed", 4))

    def test_last_round_delivers_partial_results_with_or_without_ready_recovery(self):
        for ready in (False, True):
            with self.subTest(ready=ready):
                job = f"budget-{ready}"
                roles = []

                def invoke(job_id, agent, role, prompt, **kwargs):
                    roles.append(role)
                    if len(roles) == 1:
                        return "failed", "Original attempt failed"
                    reply = payload()
                    reply.pop("plan")
                    reply["handoff"]["response_or_changes"] = "Substitute result"
                    if len(roles) == 2:
                        service.store.operate(job_id, "conversation", "limit", "set_limit",
                                              round_limit=4)
                    else:
                        self.assertEqual(role, "final")
                        self.assertIn("Original attempt failed", prompt)
                        self.assertIn("Substitute result", prompt)
                    return "completed", ("Partial results\n\n```agent-collaboration\n"
                                         + json.dumps(reply) + "\n```")

                service = CollaborationService(self.path, invoke, self.no_process_to_cancel)
                entry = payload()
                entry["status"] = "continue_work"
                entry["plan"] = dict(owner_id="codex", final_responder_id="codex", tasks=[
                    dict(task_id="original", agent_id="codex", instruction="Original", depends_on=[]),
                    dict(task_id="substitute", agent_id="codex", instruction="Substitute", depends_on=[]),
                    dict(task_id="recovery", agent_id="codex", instruction="Recovery",
                         depends_on=["substitute" if ready else "original"]),
                ])
                service.register_entry(job, "conversation", "codex", "Request", entry, "Plan")
                service.drive(job)
                service.drive(job)
                view, tasks, calls = service.material(job)
                self.assertEqual(roles, ["collaborator", "collaborator", "final"])
                self.assertEqual([call["role"] for call in calls], ["entry", *roles])
                self.assertEqual((view["state"]["phase"], view["state"]["used"]), ("completed", 4))
                self.assertEqual({task["task_id"]: task["state"] for task in tasks},
                                 {"original": "failed", "substitute": "completed",
                                  "recovery": "cancelled"})

    def test_transport_failure_preserves_attempt_without_retry_or_release(self):
        attempts = []

        def failed_transport(job, agent, role, prompt, **kwargs):
            attempts.append(kwargs["call_id"])
            raise TimeoutError("transport lost")

        service = CollaborationService(self.path, failed_transport, self.no_process_to_cancel)
        item = payload()
        item.update(status="request_collaboration")
        service.register_entry("job", "conversation", "codex", "Request", item,
                               "Plan\n@DeepSeek Harness")
        used_before = service.store.snapshot("job")["used"]
        service.drive("job")
        service.drive("job")

        view, tasks, calls = service.material("job")
        self.assertEqual(len(attempts), 1)
        self.assertEqual(view["state"]["used"], used_before + 1)
        self.assertEqual(view["state"]["phase"], "failed")
        self.assertEqual([(call["call_id"], call["state"]) for call in calls if call["role"] != "entry"],
                         [(attempts[0], "failed")])
        failure = next(call["text"] for call in calls if call["call_id"] == attempts[0])
        self.assertIn("are unverified", failure)
        self.assertIn("No automatic retry or rollback", failure)
        self.assertIn("transport lost", failure)
        self.assertEqual(view["state"]["reason"], failure)
        self.assertEqual(tasks[-1]["state"], "pending")

    def test_append_plan_normalizes_existing_and_new_dependencies(self):
        service = self.service()
        original = payload()["plan"]
        service.store.create("job", "Request", original)
        service.store.initialize("job")
        amended = payload()["plan"]
        del amended["tasks"][0]["depends_on"]
        amended["tasks"].append(dict(task_id="independent", agent_id="codex", instruction="Inspect"))
        service.append_plan("job", amended)
        self.assertEqual(amended["tasks"][0]["depends_on"], [])
        self.assertEqual(amended["tasks"][-1]["depends_on"], [])
        repeated = payload()["plan"]
        repeated["tasks"].append(dict(task_id="independent", agent_id="codex", instruction="Inspect", depends_on=[]))
        service.append_plan("job", repeated)
        with service.store.transaction() as db:
            saved = json.loads(db.execute("SELECT plan FROM collab_jobs WHERE job_id='job'").fetchone()[0])
            count = db.execute("SELECT count(*) FROM collab_tasks WHERE job_id='job'").fetchone()[0]
        self.assertEqual(saved, repeated)
        self.assertEqual(count, 3)

    def test_legacy_entry_fails_without_execution(self):
        service = self.service()
        item = payload()
        item["plan"]["tasks"] = item["plan"]["tasks"][:1]
        item["plan"]["final_responder_id"] = "codex"
        service.register_entry("job","conversation","codex","Original",item,"Original completed output")
        service.drive("job")
        view = service.store.view("job","conversation")
        self.assertEqual(view["state"]["phase"],"failed")
        self.assertEqual(service.material("job")[1][0]["state"], "pending")
        self.assertEqual(view["state"]["used"],1)

    def test_no_plan_question_becomes_persistent_card(self):
        service = self.service()
        item = payload()
        item.pop("plan")
        item.update(status="waiting_user",questions=["Who owns the work?"])
        raw = "Please clarify\n```agent-collaboration\n" + json.dumps(item) + "\n```"
        service.register_entry("job","conversation","codex","Original",item,raw)
        view = service.store.view("job","conversation")
        self.assertEqual(view["state"]["phase"],"waiting_user")
        self.assertEqual(view["plan"]["tasks"][0]["task_id"],"__clarify_entry__")
        service.store.operate("job","conversation","answer","answer","Codex")
        service.drive("job")  # actual non-protocol subprocess must fail, never deliver
        self.assertEqual(service.store.snapshot("job")["phase"],"failed")
        self.assertEqual(service.store.snapshot("job")["used"],2)

    def test_independent_work_precedes_role_clarification(self):
        request = (
            "@Codex 先调研，复核人待定，最后由 DeepSeek Harness 汇总。"
            "引用 @Grok 只是举例，不委托 Grok。"
        )
        self.assertTrue(entry_prompt(request).endswith(request))
        calls = []

        def protocol_reply(status, **fields):
            item = payload()
            item.pop("plan")
            item.update(status=status, **fields)
            return "Result\n```agent-collaboration\n" + json.dumps(item) + "\n```"

        def scripted_transport(job, agent, role, prompt, **kwargs):
            calls.append((agent, role))
            if role == "owner":
                self.assertIn("defer only its dependent tasks", prompt)
                self.assertIn(request, prompt)
                return "completed", protocol_reply("waiting_user", questions=["谁负责复核？"])
            return "completed", protocol_reply("completed")

        service = CollaborationService(self.path, scripted_transport, self.no_process_to_cancel)
        plan = payload()["plan"]
        plan["tasks"] = plan["tasks"][:1]
        raw = protocol_reply("continue_work", plan=plan)
        service.register_entry("job", "conversation", "codex", request, parse_entry_response(raw)[1], raw)
        service.drive("job")
        view = service.store.view("job", "conversation")
        self.assertEqual(view["plan"]["final_responder_id"], "deepseek-harness")
        self.assertEqual(view["state"]["phase"], "waiting_user")
        self.assertEqual(calls, [("codex", "collaborator"), ("codex", "owner")])
        with service.store.transaction() as db:
            self.assertEqual(json.loads(db.execute(
                "SELECT targets FROM collab_authorizations WHERE job_id='job'"
            ).fetchone()[0]), [])

    def test_real_process_output_rejected_by_orchestrator(self):
        service = self.service()
        item = payload()
        item.update(status="request_collaboration")
        service.register_entry("job","conversation","codex","Original",item,"Plan\n@DeepSeek Harness")
        service.drive("job")
        self.assertEqual(service.store.snapshot("job")["phase"],"failed")
        self.assertLessEqual(service.store.snapshot("job")["used"],8)

    def test_early_finish_kills_real_process_before_ack(self):
        process = subprocess.Popen([sys.executable,"-c","import time; time.sleep(30)"])
        self.addCleanup(lambda: process.kill() if process.poll() is None else None)
        def cancel(job):
            process.terminate()
            process.wait(timeout=5)
            return True
        service = CollaborationService(self.path,self.non_protocol_process,cancel)
        item = payload()
        item["status"] = "continue_work"
        service.register_entry("job","conversation","codex","Original",item,"Initial material")
        service.store.operate("job","conversation","finish","finalize")
        self.assertEqual(service.store.snapshot("job")["phase"],"quiescing")
        service.events("job")
        self.assertIsNotNone(process.poll())
        self.assertEqual(service.store.snapshot("job")["phase"],"final_ready")

    def test_owner_may_append_review_but_not_change_roles(self):
        service = self.service()
        item = payload()
        item["status"] = "request_collaboration"
        service.register_entry("job","conversation","codex","Original",item,"Plan\n@DeepSeek Harness")
        plan = payload()["plan"]
        plan["tasks"].append(dict(task_id="review-again",agent_id="deepseek-harness",instruction="Review corrected work",depends_on=["review"]))
        service.append_plan("job",plan)
        self.assertEqual(len(service.material("job")[1]),3)
        plan["final_responder_id"] = "codex"
        with self.assertRaises(ValueError):
            service.append_plan("job",plan)

    def test_incremental_plan_preserves_results_and_rejects_invalid_batches(self):
        for invalid in ("other-job/old-task", "missing", "cycle", "rewrite"):
            with self.subTest(invalid=invalid):
                calls = []
                baseline = payload()["plan"]
                baseline["final_responder_id"] = "codex"
                baseline["tasks"] = baseline["tasks"][:1]
                baseline["tasks"][0]["instruction"] = "Reuse source job old-job, task old-task, version v1"
                revision = dict(baseline, tasks=[
                    dict(task_id="follow-up", agent_id="codex", instruction="Follow up", depends_on=["research"]),
                ])

                def response(status, **fields):
                    item = payload()
                    item.pop("plan")
                    item.update(status=status, **fields)
                    return "Result\n```agent-collaboration\n" + json.dumps(item) + "\n```"

                def scripted_transport(job, agent, role, prompt, **kwargs):
                    calls.append(role)
                    if role == "collaborator":
                        if calls.count("collaborator") == 1:
                            self.assertIn(baseline["tasks"][0]["instruction"], prompt)
                            self.assertIn("version v1", prompt)
                        return "completed", response("completed")
                    if calls.count("owner") == 1:
                        return "completed", response("continue_work", plan=revision)
                    self.assertIn("depends_on 只使用当前计划", prompt)
                    bad_tasks = [dict(task_id="otherwise-valid", agent_id="codex", instruction="Do not run")]
                    if invalid == "rewrite":
                        bad_tasks.append(dict(baseline["tasks"][0], instruction="Replace existing task"))
                    else:
                        dep = "invalid" if invalid == "cycle" else invalid
                        bad_tasks.append(dict(task_id="invalid", agent_id="codex", instruction="Invalid",
                                              depends_on=[dep]))
                    return "completed", response("continue_work", plan=dict(baseline, tasks=bad_tasks))

                service = CollaborationService(self.path, scripted_transport, self.no_process_to_cancel)
                raw = response("continue_work", plan=baseline)
                service.register_entry(invalid, "conversation", "codex", "Reuse an old result",
                                       parse_entry_response(raw)[1], raw)
                service.drive(invalid)
                view, tasks, persisted_calls = service.material(invalid)
                self.assertEqual(calls, ["collaborator", "owner", "collaborator", "owner"])
                self.assertEqual(view["plan"]["tasks"], baseline["tasks"] + revision["tasks"])
                self.assertEqual([(task["task_id"], task["state"]) for task in tasks],
                                 [("research", "completed"), ("follow-up", "completed")])
                self.assertEqual(json.loads(tasks[0]["result"])["handoff"], payload()["handoff"])
                self.assertEqual(persisted_calls[-1]["state"], "failed")


if __name__ == "__main__":
    unittest.main()
