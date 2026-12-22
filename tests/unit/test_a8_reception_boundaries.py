"""A8 reception tests: real persistence/dispatch, scripted workers, no live CLI.

The existing scripted_worker supplies synthetic exit evidence. These tests prove
protocol reception and its durable effects, not backend execution or UI timing.
"""

import copy
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import web_chat as web
from tests.unit.test_collaboration_foundation import payload
from tests.unit.test_direct_answer import scripted_worker
from workbench.collaboration.collaboration_service import CollaborationService
from workbench.collaboration.attempt_identity import register_entry_attempt
from workbench.collaboration.collaboration_entry import parse_entry_response


def reply(status="completed", **changes):
    item = payload()
    item.pop("plan")
    item["status"] = status
    item.update(changes)
    return item


def envelope(item, invitations=""):
    text = "A8 controlled reply\n```agent-collaboration\n" + json.dumps(item) + "\n```"
    return text + ("\n" + invitations if invitations else "")


def plan(final="codex", extra=()):
    return dict(owner_id="codex", final_responder_id=final, tasks=[
        dict(task_id="old", agent_id="codex", instruction="OLD", depends_on=[]),
        *copy.deepcopy(extra),
    ])


class ReceptionBoundaryTests(unittest.TestCase):
    @contextmanager
    def case(self, respond):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            self.path = Path(directory) / "a8.db"
            self.invoked = []
            stack.enter_context(patch.object(web, "DB_PATH", self.path))
            stack.enter_context(patch.object(web, "SERVICE_INSTANCE_ID", "a8-test-instance"))
            stack.enter_context(patch.object(web, "COLLAB_MESSAGES", {}))
            self.path.touch()
            web.initialize_workbench_tables()
            self.service = CollaborationService(
                self.path, web.invoke_collaboration, web.cancel_collaboration,
                finalize_message=web.finalize_message,
            )
            stack.enter_context(patch.object(web, "COLLAB_SERVICE", self.service))

            def worker(conversation, prompt, message_id, user_message_id):
                association = web.active_run(message_id).get("collaboration")
                if association:
                    job, call_id = association
                    with self.service.store.transaction() as db:
                        row = db.execute("SELECT agent_id,role FROM collab_calls "
                                         "WHERE job_id=? AND call_id=?", (job, call_id)).fetchone()
                    agent, role = row
                else:
                    job, agent, role = "entry", "codex", "entry"
                self.invoked.append((agent, role))
                return web.worker_reply(message_id, respond(job, agent, role, prompt), "completed")

            for name in ("run_codex", "run_deepseek_harness", "run_grok"):
                stack.enter_context(patch.object(web, name, scripted_worker(worker)))
            yield

    def register(self, current, invitations="", job="job"):
        item = reply("request_collaboration" if invitations else "continue_work", plan=current)
        raw = envelope(item, invitations)
        parsed = parse_entry_response(raw)[1]
        self.service.register_entry(job, "a8-chat", "codex", "A8 request", parsed, raw)

    def rows(self, table, job="job"):
        with self.service.store.transaction() as db:
            return [dict(row) for row in db.execute(
                f"SELECT * FROM {table} WHERE job_id=? ORDER BY rowid", (job,))]

    def snapshot(self, job="job"):
        return {table: self.rows(table, job) for table in (
            "collab_jobs", "collab_tasks", "collab_authorizations", "collab_calls")}

    def assert_preserved(self, before, *, failed_task=None):
        after = self.snapshot()
        self.assertEqual(after["collab_jobs"], before["collab_jobs"])
        self.assertEqual(after["collab_authorizations"], before["collab_authorizations"])
        self.assertEqual(len(after["collab_tasks"]), len(before["collab_tasks"]))
        for old, new in zip(before["collab_tasks"], after["collab_tasks"]):
            if old["task_id"] == failed_task:
                self.assertEqual(new["state"], "failed")
                self.assertEqual(new["result"], next(c["text"] for c in after["collab_calls"]
                    if c["role"] == "collaborator" and c["state"] == "failed"))
                self.assertEqual({k: v for k, v in old.items() if k not in {"state", "result"}},
                                 {k: v for k, v in new.items() if k not in {"state", "result"}})
            else:
                self.assertEqual(new, old)
        old_result = next(t for t in after["collab_tasks"] if t["task_id"] == "old")
        self.assertEqual(old_result["state"], "completed")
        self.assertTrue(old_result["result"])
        old_calls = {c["call_id"]: c for c in before["collab_calls"] if c["state"] != "reserved"}
        self.assertEqual({c["call_id"]: c for c in after["collab_calls"] if c["call_id"] in old_calls},
                         old_calls)

    def assert_rejected_reply(self, role, raw, diagnostic):
        failed = [c for c in self.rows("collab_calls") if c["role"] == role and c["state"] == "failed"]
        self.assertEqual(len(failed), 1)
        call = failed[0]
        self.assertEqual(call["text"], raw)
        self.assertIsNone(call["payload"])
        with self.service.store.transaction() as db:
            messages = list(db.execute(
                "SELECT m.status,m.content FROM workbench_messages m JOIN execution_runs r "
                "ON r.source_message_id=m.id WHERE r.source_job_id='job' AND r.source_call_id=?",
                (call["call_id"],)))
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0][0], "failed")
        self.assertIn(raw, messages[0][1])
        self.assertIn(diagnostic, messages[0][1])
        self.assertEqual(self.service.store.snapshot("job")["used"], len(self.rows("collab_calls")))

    def run_role_rejection(self, role, item, diagnostic, invitations=""):
        self.run_raw_rejection(role, envelope(item, invitations), diagnostic)

    def run_raw_rejection(self, role, raw, diagnostic):
        before = []

        def respond(job, agent, current_role, prompt):
            if current_role == role:
                before.append(self.snapshot())
                return raw
            return envelope(reply())

        with self.case(respond):
            self.register(plan(final="grok" if role == "final" else "codex"))
            self.service.drive("job")
            self.service.drive("job")
            self.assertEqual(len(before), 1)
            self.assert_preserved(before[0])
            self.assert_rejected_reply(role, raw, diagnostic)
            self.assertEqual(self.service.store.snapshot("job")["phase"], "failed")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")]
                             + ([("grok", "final")] if role == "final" else []))
            self.assertEqual(self.service.store.snapshot("job")["final_text"], "")

    def test_mixed_owner_conflicts_preserve_completed_work_and_grant_nothing(self):
        incoming = plan(extra=[dict(task_id="check", agent_id="grok", instruction="Check", depends_on=["old"])])
        valid = envelope(reply("request_collaboration", plan=incoming), "@Grok")
        for diagnostic, raw in (
            ("status/invitation conflict", valid.replace("request_collaboration", "continue_work")),
            ("task_id duplicates", valid.replace('"check"', '"old"')),
            ("duplicate JSON key: depends_on", valid.replace('"depends_on": ["old"]',
                                                            '"depends_on": [], "depends_on": ["old"]')),
            ("depends_on contains duplicate", valid.replace('["old"]', '["old", "old"]')),
            ("instruction_scope", valid.replace('"instruction": "Check"',
                                                 '"instruction": "Check", "instruction_scope": "Extra"')),
        ):
            with self.subTest(diagnostic=diagnostic):
                self.run_raw_rejection("owner", raw, diagnostic)

    def test_mixed_owner_dispatches_only_the_intended_new_tasks(self):
        pending = plan(extra=[
            dict(task_id="self", agent_id="codex", instruction="Inspect", depends_on=["old"]),
            dict(task_id="check", agent_id="grok", instruction="Check", depends_on=["self"]),
        ])
        replies = iter([reply(), reply("request_collaboration", plan=pending), reply(), reply(), reply()])

        def respond(job, agent, role, prompt):
            item = next(replies)
            return envelope(item, "@Grok" if item["status"] == "request_collaboration" else "")

        with self.case(respond):
            self.register(plan())
            self.service.drive("job")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner"),
                                            ("codex", "collaborator"), ("grok", "collaborator"),
                                            ("codex", "owner")])
            self.assertEqual(self.service.store.snapshot("job")["phase"], "completed")
            self.assertEqual(json.loads(self.rows("collab_authorizations")[0]["targets"]), ["grok"])
            self.assertEqual([(t["task_id"], t["state"]) for t in self.rows("collab_tasks")],
                             [("old", "completed"), ("self", "completed"), ("check", "completed")])

    def test_entry_missing_plan_keys_preserves_existing_job(self):
        for missing in ("owner_id", "final_responder_id", "tasks"):
            with self.subTest(missing=missing):
                bad = reply("request_collaboration", plan=plan(extra=[
                    dict(task_id="unauthorized", agent_id="grok", instruction="NEW", depends_on=[])]))
                del bad["plan"][missing]
                raw = envelope(bad, "@Grok")
                with self.case(lambda job, agent, role, prompt: raw if role == "entry" else envelope(reply())):
                    self.register(plan(), job="existing")
                    self.service.drive("existing")
                    before = self.snapshot("existing")
                    calls_before = list(self.invoked)
                    with self.service.store.transaction() as db:
                        message_id = db.execute(
                            "INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,"
                            "content,created_at,status) VALUES ('a8-chat','codex','user','','','pending')"
                        ).lastrowid
                        register_entry_attempt(db,message_id,"codex","a8-chat","@Codex A8 request")
                    web.register_active_run(message_id, "a8-chat", "codex")
                    try:
                        web.run_agent_task("codex", "a8-chat", "@Codex A8 request", message_id, 0)
                        web.run_agent_task("codex", "a8-chat", "@Codex A8 request", message_id, 0)
                    finally:
                        web.unregister_active_run(message_id)
                    self.service.drive("existing")
                    self.assertEqual(self.snapshot("existing"), before)
                    self.assertEqual(self.invoked, calls_before + [("codex", "entry")])
                    with self.service.store.transaction() as db:
                        message = db.execute("SELECT status,content FROM workbench_messages WHERE id=?",
                                             (message_id,)).fetchone()
                        self.assertEqual(message[0], "failed")
                        self.assertIn(raw, message[1])
                        self.assertIn(f"supply missing fields ['{missing}']", message[1])
                        for table in ("collab_jobs", "collab_authorizations", "collab_lifecycle"):
                            self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], 1)
                        self.assertEqual(db.execute("SELECT count(*) FROM collaboration_entry_results").fetchone()[0], 0)
                        self.assertEqual(db.execute("SELECT count(*) FROM collab_tasks").fetchone()[0], 1)
                        self.assertEqual(db.execute("SELECT count(*) FROM collab_calls").fetchone()[0], 3)

    def test_owner_missing_plan_keys_rejects_without_partial_dispatch(self):
        for missing in ("owner_id", "final_responder_id", "tasks"):
            with self.subTest(missing=missing):
                incoming = plan(extra=[dict(task_id="unauthorized", agent_id="grok", instruction="NEW", depends_on=["old"])])
                del incoming[missing]
                self.run_role_rejection("owner", reply("request_collaboration", plan=incoming),
                                        f"supply missing fields ['{missing}']", "@Grok")

    def test_owner_omitted_plan_completes_and_preserves_results(self):
        for final in ("codex", "grok"):
            with self.subTest(final=final):
                before = []

                def respond(job, agent, role, prompt):
                    if role == "owner":
                        before.append(self.snapshot())
                    return envelope(reply())

                with self.case(respond):
                    self.register(plan(final=final))
                    self.service.drive("job")
                    self.service.drive("job")
                    self.assertEqual(len(before), 1)
                    self.assert_preserved(before[0])
                    self.assertEqual(self.service.store.snapshot("job")["phase"], "completed")
                    self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")]
                                     + ([("grok", "final")] if final == "grok" else []))
                    self.assertTrue(all(c["state"] == "completed" for c in self.rows("collab_calls")))

    def test_owner_null_plan_is_not_omission(self):
        self.run_role_rejection("owner", reply(plan=None), "plan must be an object")

    def test_collaborator_plan_rejected_and_failed_dependency_not_released(self):
        incoming = plan(extra=[dict(task_id="unauthorized", agent_id="grok", instruction="NEW", depends_on=[])])
        raw = envelope(reply(plan=incoming))
        before = []

        def respond(job, agent, role, prompt):
            if agent == "deepseek-harness" and role == "collaborator":
                before.append(self.snapshot())
                return raw
            if role == "owner":
                return envelope(reply("blocked", blocked_reason="Failed CHECK prevents DEPENDENT; old result retained."))
            return envelope(reply())

        with self.case(respond):
            self.register(plan(extra=[
                dict(task_id="check", agent_id="deepseek-harness", instruction="CHECK", depends_on=["old"]),
                dict(task_id="dependent", agent_id="grok", instruction="DEPENDENT", depends_on=["check"]),
            ]), "@DeepSeek Harness @Grok")
            self.service.drive("job")
            self.service.drive("job")
            self.assertEqual(len(before), 1)
            self.assert_preserved(before[0], failed_task="check")
            self.assert_rejected_reply("collaborator", raw, "collaborator/final cannot continue or amend the plan")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("deepseek-harness", "collaborator"),
                                           ("codex", "owner")])
            self.assertEqual(self.service.store.snapshot("job")["phase"], "blocked")
            self.assertIn("Failed CHECK", self.service.store.snapshot("job")["reason"])

    def test_final_plan_cannot_add_tasks_or_authorization(self):
        incoming = plan(final="grok", extra=[
            dict(task_id="unauthorized", agent_id="deepseek-harness", instruction="NEW", depends_on=[])])
        self.run_role_rejection("final", reply(plan=incoming),
                                "collaborator/final cannot continue or amend the plan")

    def test_final_noncompleted_states_rejected_in_final_delivery(self):
        cases = [
            (reply("continue_work"), "", "collaborator/final cannot continue or amend the plan"),
            (reply("request_collaboration"), "@DeepSeek Harness", "only entry/owner may invite"),
            (reply("waiting_user", questions=["Which scope?"]), "", "final delivery must complete without further collaboration"),
            (reply("blocked", blocked_reason="Evidence missing"), "", "final delivery must complete without further collaboration"),
        ]
        for item, invitations, diagnostic in cases:
            with self.subTest(status=item["status"]):
                self.run_role_rejection("final", item, diagnostic, invitations)


if __name__ == "__main__":
    unittest.main()
