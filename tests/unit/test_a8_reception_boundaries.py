"""A8 reception tests: real persistence/dispatch, scripted workers, no live CLI.

The existing scripted_worker supplies synthetic exit evidence. These tests prove
protocol reception and its durable effects, not backend execution or UI timing.
"""

import copy
from contextlib import ExitStack, contextmanager
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import web_chat as web
from tests.fixtures.bound_cancellation import bound_cancellation
from workbench.collaboration import correction, managed_receipts
from workbench.collaboration.collaboration_http import public_task
from workbench.collaboration.member_scope import Scope
from workbench.storage.web_store import protect_history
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
    def case(self, respond, *, managed=False, members=("codex",), worker_status="completed",
             missing_read=False, channel_ready=None):
        with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
            self.path = Path(directory) / "a8.db"
            self.invoked = []
            self.prompts = []
            stack.enter_context(patch.object(web, "DB_PATH", self.path))
            stack.enter_context(patch.object(web, "SERVICE_INSTANCE_ID", "a8-test-instance"))
            stack.enter_context(patch.object(web, "COLLAB_MESSAGES", {}))
            self.path.touch()
            web.initialize_workbench_tables()
            self.service = CollaborationService(
                self.path, web.invoke_collaboration, bound_cancellation(self.path),
                finalize_message=web.finalize_message,
            )
            stack.enter_context(patch.object(web, "COLLAB_SERVICE", self.service))
            if managed:
                registry = Scope("rev", members, members, "read", "read", 1, True).registry()
                self.service.registry_for_job = lambda job: registry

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
                self.prompts.append(prompt)
                if managed:
                    execution = web.active_run(message_id)["execution"]
                    execution.member_role = web.COLLAB_CONTEXT.member_role
                    execution.receipt_trace = dict(role=execution.member_role, marker='absent',
                                                   conversion='none', finals=1, extra='never-persist')
                if managed and role == "owner":
                    # Supply only the result of preparing a simple project's rules.
                    execution.member_registry = registry
                    execution.spec_review_inputs = ({}, {})  # No project rules or review material in this fixture.
                    execution.project_spec_fact = dict(version=1, allowed=True, rules={}, provided={})
                status = worker_status if role == "collaborator" else "completed"
                if missing_read and role == "collaborator":
                    execution = web.active_run(message_id)["execution"]
                    execution.member_role = role
                    execution.member_audience = SimpleNamespace(on_demand=True)
                    execution.member_files_mode = "read"
                    execution.member_files = []
                    execution.member_read_targets = ("d.txt",)
                    execution.member_file_targets = ()
                    if channel_ready is not None:
                        from workbench.adapters.grok_adapter import parse_output
                        execution.member_channel_ready = channel_ready
                        execution.project_spec_fact = dict(version=1, allowed=True, rules={}, provided={})
                        events = [dict(type="tool_call", toolName="search_tool", rawInput="private-query"),
                                  dict(type="tool_call_update", rawOutput=dict(type="SearchTool",
                                       content='{"status":"partial","private":"token"}')),
                                  dict(type="tool_call", toolName="use_tool", rawInput="private-file")]
                        parse_output("\n".join(map(json.dumps, events)),
                                     completion_evidence={"file_events": execution.receipt_trace})
                    with patch.object(web, "DESKTOP_ACCESS", object()), patch.object(
                            managed_receipts, "normalize", side_effect=AssertionError("unverified files")):
                        return web.worker_reply(message_id, respond(job, agent, role, prompt), status)
                return web.worker_reply(message_id, respond(job, agent, role, prompt), status)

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

    def failed_messages(self):
        with self.service.store.transaction() as db:
            messages = [dict(row) for row in db.execute(
                "SELECT * FROM workbench_messages WHERE status='failed'")]
            protect_history(db, messages)
        return [message["content"] for message in messages]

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

    def test_managed_review_requires_one_block_without_replaying_completed_work(self):
        valid = envelope(reply())
        for invalid in ("private-raw", valid + "\n" + valid, valid.replace("agent-collaboration", "json"),
                        valid.removesuffix("```")):
            with self.subTest(length=len(invalid)), self.case(
                    lambda job, agent, role, prompt: invalid if role == "owner" else valid, managed=True):
                self.register(plan())
                self.service.drive("job")
                self.service.drive("job")
                self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")])
                task = public_task(self.service.store.view("job", "a8-chat"))
                self.assertEqual(task["state"]["phase"], "failed")
                self.assertEqual(task["state"]["reason"], correction.OWNER_BLOCK)
                self.assertEqual(task["completed_task_ids"], ["old"])
                self.assertEqual(task["state"]["final_text"], "")
                ev = self.rows("collab_attempt_evidence")
                self.assertEqual([e["classification"] for e in ev if e["stage"] in ("transport", "protocol")],
                                 ["protocol_failed"])
                self.assertEqual(self.failed_messages(), [correction.OWNER_BLOCK])

    def test_owner_format_failure_defers_to_stop_or_new_user_input(self):
        for action in ("append", "stop"):
            def respond(job, agent, role, prompt):
                if role != "owner":
                    return envelope(reply())
                self.service.store.operate(job, "a8-chat", "changed", action,
                                           "new request" if action == "append" else "")
                return "not a protocol"

            with self.subTest(action=action), self.case(respond, managed=True):
                self.register(plan())
                self.service.call("job", "codex", "collaborator", "OLD", task_id="old")
                result = self.service.call("job", "codex", "owner", "review")
                if action == "append":
                    self.assertEqual(result, {"status": "user_update_received"})
                task = public_task(self.service.store.view("job", "a8-chat"))
                self.assertEqual(task["state"]["phase"], "working" if action == "append" else "stopped")
                self.assertFalse(any(e["stage"] == "receipt_check" for e in self.rows("collab_attempt_evidence")))
                self.assertNotIn("failure_message", task)
                self.assertEqual(self.rows("collab_tasks")[0]["state"], "completed")
                self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")])
                with self.service.store.transaction() as db:
                    self.assertEqual(db.execute(
                        "SELECT status FROM workbench_messages ORDER BY id DESC LIMIT 1").fetchone()[0],
                        "cancelled")

    def test_invalid_owner_json_is_not_reported_as_a_missing_block(self):
        def respond(job, agent, role, prompt):
            return "```agent-collaboration\n{\n```" if role == "owner" else envelope(reply())

        with self.case(respond, managed=True):
            self.register(plan())
            self.service.drive("job")
            self.assertEqual([e['classification'] for e in self.rows('collab_attempt_evidence')
                              if e['stage'] == 'receipt_check'], ['payload'])
            task = public_task(self.service.store.view("job", "a8-chat"))
            self.assertEqual(task["state"]["phase"], "failed")
            self.assertNotEqual(task["failure_message"], correction.OWNER_BLOCK)
            self.assertEqual(task["completed_task_ids"], ["old"])

    def test_managed_worker_and_owner_examples_are_valid_and_have_no_invitation(self):
        with self.case(lambda *args: envelope(reply()), managed=True):
            current = plan()
            current["tasks"][0]["instruction"] = '按项目约定报告字符数\n本次读取：["d.txt"]'
            self.register(current)
            self.service.drive("job")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")])
            self.assertEqual(self.service.store.snapshot("job")["phase"], "completed")
            for (agent, role), prompt in zip(self.invoked, self.prompts):
                header, material = prompt.split("\n完整材料：", 1)
                if role == "collaborator":
                    self.assertIn('本次读取：["d.txt"]', header)
                    self.assertNotIn("request_collaboration", header)
                else:
                    self.assertEqual(json.loads(material)["tasks"][0]["state"], "completed")
                self.assertNotIn("@Grok", header)
                # The worker now supplies the single example after the project material.
                context = SimpleNamespace(member_role=role, project_spec_fact={})
                prepared = managed_receipts.attach(context, agent, prompt)
                self.assertEqual(prepared.count("```agent-collaboration\n"), 1)
                sample = '已核对\n' + context.receipt_marker + '\n' + prepared[prepared.index('```agent-collaboration\n'):]
                sample = sample.replace('【示例待填】', '已核对的')
                _, example = parse_entry_response(managed_receipts.normalize(context, sample),
                                                  self.service.registry_for_job("job"), role=role)
                self.assertEqual(example["status"], "completed")
                self.assertNotIn("plan", example)

    def test_managed_worker_block_failure_keeps_internal_record_and_blocks_dependency(self):
        valid = envelope(reply())
        for raw in ("private-raw", valid + "\n" + valid, valid.replace("agent-collaboration", "json")):
            def respond(job, agent, role, prompt):
                if role == "collaborator":
                    return raw
                return envelope(reply("blocked", blocked_reason="Missing receipt"))

            with self.subTest(length=len(raw)), self.case(respond, managed=True):
                self.register(plan(extra=[
                    dict(task_id="dependent", agent_id="codex", instruction="WAIT", depends_on=["old"])]))
                self.service.drive("job")
                self.service.drive("job")
                self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")])
                tasks = self.rows("collab_tasks")
                self.assertEqual([t["state"] for t in tasks], ["failed", "pending"])
                self.assertEqual(tasks[0]["result"], raw)
                self.assertEqual(self.service.store.snapshot("job")["phase"], "blocked")
                first = json.loads(self.prompts[-1].split("\n完整材料：", 1)[1])["tasks"][0]
                self.assertEqual(first["state"], "failed")
                self.assertIsNone(first["result"])
                self.assertEqual([(e["classification"], e["reason"]) for e in self.rows("collab_attempt_evidence")
                                  if e["stage"] in ("protocol", "transport")],
                                 [("protocol_failed", correction.WORKER_BLOCK)])
                self.assertEqual(self.failed_messages(), [correction.WORKER_BLOCK])
                checks = [e for e in self.rows("collab_attempt_evidence")
                          if e["stage"] == "receipt_check" and e["classification"] == "block_count"]
                self.assertEqual(len(checks), 1)
                self.assertEqual(json.loads(checks[0]["reason"])["blocks"], raw.count("```agent-collaboration"))
                self.assertNotIn("private-raw", checks[0]["reason"])

    def test_missing_file_receipt_settles_attempt_before_any_format_repair(self):
        with self.case(lambda *args: envelope(reply()), managed=True, missing_read=True):
            current = plan()
            current["tasks"][0]["instruction"] = '读取文件\n本次读取：["d.txt"]'
            self.register(current)
            self.service.drive("job")
            self.service.drive("job")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner")])
            self.assertEqual(self.rows("collab_tasks")[0]["state"], "failed")
            self.assertEqual(self.failed_messages(), [correction.WORKER_FILES])
            self.assertEqual([(e["classification"], e["reason"]) for e in self.rows("collab_attempt_evidence")
                              if e["stage"] in ("protocol", "transport", "files")],
                             [("files_failed", correction.WORKER_FILES)])

    def test_failed_read_keeps_only_observed_signals_and_never_replays(self):
        for ready in (True, False):
            with self.subTest(ready=ready), self.case(lambda *a: envelope(reply()), managed=True,
                    members=("codex", "grok"), missing_read=True, channel_ready=ready):
                current = plan()
                current["tasks"][0].update(agent_id="grok", instruction='读取文件\n本次读取：["d.txt"]')
                self.register(current, "@Grok")
                self.service.drive("job")
                self.service.drive("job")
                self.assertEqual(self.invoked, [("grok", "collaborator"), ("codex", "owner")])
                self.assertEqual([row["state"] for row in self.rows("collab_tasks")], ["failed"])
                self.assertEqual(self.failed_messages(), [correction.WORKER_FILES])
                evidence = self.rows("collab_attempt_evidence")
                self.assertEqual([e["classification"] for e in evidence if e["stage"] == "files"],
                                 ["files_failed"])
                checks = [json.loads(e["reason"]) for e in evidence
                          if e["stage"] == "receipt_check" and e["classification"] == "file_evidence"]
                expected = dict(role="collaborator", marker="absent", conversion="none", finals=1,
                                gate="file_evidence", files_unknown=False, reads=0, writes=0, refused=0,
                                grok_search=True, grok_partial=True, grok_use=True)
                if ready:
                    expected["channel_ready"] = True
                self.assertEqual(checks, [expected])
                for key in ("grok_search", "grok_partial", "grok_use", "channel_ready"):
                    self.assertIs(checks[0].get(key), expected.get(key))

    def test_managed_separate_final_rejection_keeps_business_result_on_reopen(self):
        def respond(job, agent, role, prompt):
            return "private-rejected" if role == "final" else envelope(reply())

        with self.case(respond, managed=True, members=("codex", "grok")):
            self.register(plan(final="grok"))
            self.service.drive("job")
            self.service.drive("job")
            self.assertEqual(self.invoked, [("codex", "collaborator"), ("codex", "owner"), ("grok", "final")])
            task = public_task(self.service.store.view("job", "a8-chat"))
            self.assertEqual(task["completed_task_ids"], ["old"])
            self.assertEqual(task["failure_message"], correction.FINAL_BLOCK)
            self.assertEqual(self.failed_messages(), [correction.FINAL_BLOCK])

    def assert_owner_check(self, gate):
        attempts = [a for a in self.rows("collab_attempts") if a["role"] == "owner"]
        self.assertEqual(len(attempts), 1)
        checks = [e for e in self.rows("collab_attempt_evidence") if e["stage"] == "receipt_check"
                  and json.loads(e["details_json"])["call_id"] == attempts[0]["call_id"]]
        self.assertEqual([e["classification"] for e in checks], [gate])
        self.assertEqual(json.loads(checks[0]["details_json"])["message_id"], attempts[0]["message_id"])
        self.assertNotIn("never-persist", checks[0]["reason"])
        self.assertNotIn("extra", json.loads(checks[0]["reason"]))
        self.assertEqual(json.loads(checks[0]["reason"])["blocks"], 1)

    @contextmanager
    def rejected_replacement(self):
        current = plan()
        current['tasks'][0]['instruction'] = '读取文件\n本次读取：["d.txt"]'
        replacement = copy.deepcopy(current)
        replacement['tasks'][0]['task_id'] = 'other-id'

        def respond(job, agent, role, prompt):
            if role == 'collaborator':
                return 'private-rejected'
            return envelope(reply('continue_work', plan=replacement))

        with self.case(respond, managed=True):
            self.register(current)
            self.service.drive('job')
            self.service.drive('job')
            yield

    def check_replacement_views(self, exact):
        from workbench.desktop.focus import include_reply
        owner, = [a for a in self.rows('collab_attempts') if a['role'] == 'owner']
        mid = owner['message_id']
        task = public_task(self.service.store.view('job', 'a8-chat'))
        page = web.fetch_messages('a8-chat', 500)
        message, = [m for m in page if m['id'] == mid]
        focused = []
        include_reply(focused, web.connect_workbench, dict(target=mid, conversation='a8-chat'))
        self.assertEqual(focused[0]['content'], message['content'])
        self.assertNotIn('private-rejected', json.dumps([task, page, focused]))
        self.assertIn(correction.WORKER_BLOCK, [m['content'] for m in page])
        self.assertEqual(task['state']['reason'], task['failure_message'])
        if exact:
            self.assertEqual(message['content'], correction.REPLACEMENT_BLOCKED)
            self.assertEqual(task['failure_message'], correction.REPLACEMENT_BLOCKED)
        else:
            self.assertIn('协作回复未接收', message['content'])
            self.assertEqual(task['failure_message'], correction.UNVERIFIED)
        return task, message

    def test_replacement_outer_state_conflict(self):
        with self.rejected_replacement():
            for phase in ('working', 'blocked', 'completed'):
                with self.subTest(phase=phase):
                    with self.service.store.transaction() as db:
                        self.assertEqual(db.execute("UPDATE collab_lifecycle SET phase=?", (phase,)).rowcount, 1)
                    self.check_replacement_views(False)
                    internal = self.service.store.view('job', 'a8-chat')['state']
                    self.assertEqual((internal['phase'], internal['reason']), (phase, correction.REPLACEMENT_BLOCKED))
            with self.service.store.transaction() as db:
                db.execute("UPDATE collab_lifecycle SET phase='stopped'")
            stopped = public_task(self.service.store.view('job', 'a8-chat'))
            self.assertEqual(stopped['state']['reason'], '')
            self.assertNotIn('failure_message', stopped)
            with self.service.store.transaction() as db:
                db.execute("UPDATE collab_lifecycle SET phase='failed',reason=CAST(x'80' AS TEXT)")
            self.check_replacement_views(False)

    def test_replacement_owner_message_conflict(self):
        from workbench.desktop.focus import include_reply
        for change in ("status='completed'", "sender_id='user'"):
            with self.subTest(change=change), self.rejected_replacement():
                with self.service.store.transaction() as db:
                    changed = db.execute(f"""UPDATE workbench_messages SET {change}
                        WHERE id=(SELECT message_id FROM collab_attempts WHERE role='owner')""")
                    self.assertEqual(changed.rowcount, 1)
                    ordinary = [db.execute("""INSERT INTO workbench_messages
                        (conversation_id,sender_id,recipient_id,content,created_at,status)
                        VALUES ('a8-chat',?,?,?,'now','completed')""", (who, to, correction.REPLACEMENT_BLOCKED)).lastrowid
                        for who, to in (('user','codex'), ('codex','user'))]
                self.check_replacement_views(False)
                page = {m['id']:m['content'] for m in web.fetch_messages('a8-chat', 500)}
                for mid in ordinary:
                    focused = []
                    include_reply(focused, web.connect_workbench, dict(target=mid, conversation='a8-chat'))
                    self.assertEqual(focused[0]['content'], correction.REPLACEMENT_BLOCKED)
                    self.assertEqual(page[mid], focused[0]['content'])

    def test_replacement_owner_snapshot_damage(self):
        for value, exact in (
            ("'{'", False), ("'[]'", False), ("CAST(x'80' AS TEXT)", False),
            ("json_set(config_snapshot,'$.r7_progress',json('[1]'))", True),
            ("json_set(config_snapshot,'$.r7_progress',json_object('events',1))", True),
        ):
            with self.subTest(value=value), self.rejected_replacement():
                with self.service.store.transaction() as db:
                    changed = db.execute(f"""UPDATE execution_runs SET config_snapshot={value}
                        WHERE source_message_id=(SELECT message_id FROM collab_attempts WHERE role='owner')""")
                    self.assertEqual(changed.rowcount, 1)
                before = self.snapshot(), self.rows('collab_attempts')
                task, message = self.check_replacement_views(exact)
                self.assertIsNone(message.get('execution_progress'))
                if value == "CAST(x'80' AS TEXT)":
                    self.assertIs(task['cleanup_pending'], True)
                self.assertEqual((self.snapshot(), self.rows('collab_attempts')), before)
                self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])

    def test_bad_progress_event_does_not_hide_rejected_messages(self):
        good = dict(seq=1, text='visible', lane='process', display_mode='append')
        with self.rejected_replacement():
            mid, = [a['message_id'] for a in self.rows('collab_attempts') if a['role'] == 'collaborator']
            for event in (good, dict(seq=1, lane='process'), dict(good, seq=True), dict(good, seq=2**53),
                          dict(good, lane='other'), dict(good, display_mode='wrong'), dict(good, text=7),
                          dict(good, text='\ud800'), dict(good, nested={'raw': '\udc00'})):
                with self.subTest(event=event), self.service.store.transaction() as db:
                    preview = json.dumps(dict(format_version=2, events=[event]))
                    self.assertEqual(db.execute("""UPDATE execution_runs SET config_snapshot=json_set(
                        config_snapshot,'$.r7_progress',json(?)) WHERE source_message_id=?""",
                                                (preview, mid)).rowcount, 1)
                self.check_replacement_views(True)
                page = web.fetch_messages('a8-chat', 500)
                json.dumps(page, ensure_ascii=False, allow_nan=False).encode('utf-8')
                message, = [m for m in page if m['id'] == mid]
                if event is good:
                    self.assertEqual(message['execution_progress']['events'], [good])
                else:
                    self.assertIsNone(message.get('execution_progress'))

    def test_replacement_marker_is_not_a_blocked_reason(self):
        for reason in ('需确认', correction.REPLACEMENT_BLOCKED):
            def respond(job, agent, role, prompt):
                return envelope(reply('blocked', blocked_reason=reason)) if role == 'owner' else 'private-rejected'
            with self.subTest(reason=reason), self.case(respond, managed=True):
                self.register(plan())
                self.service.drive('job')
                view = self.service.store.view('job', 'a8-chat')
                self.assertEqual((view['state']['phase'], view['state']['reason']), ('blocked', reason))
                visible = public_task(view)
                if reason == correction.REPLACEMENT_BLOCKED:
                    self.assertEqual(visible['state']['reason'], correction.UNVERIFIED)
                else:
                    self.assertEqual(visible['state']['reason'], reason)
                    self.assertNotIn('failure_message', visible)

    def test_replacement_notice_belongs_to_the_failed_owner(self):
        with self.rejected_replacement():
            self.check_replacement_views(True)
            with self.service.store.transaction() as db:
                changed = db.execute("""UPDATE collab_attempt_evidence SET details_json=json_set(
                    details_json,'$.message_id',99) WHERE stage='protocol' AND reason=?""",
                    (correction.REPLACEMENT_BLOCKED,)).rowcount
                self.assertEqual(changed, 1)
            self.check_replacement_views(False)
            original = self.snapshot()
            self.service.drive('job')
            self.check_replacement_views(False)
            self.assertEqual(self.snapshot(), original)
            self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])

    def test_replacement_notice_needs_consistent_evidence_on_both_sides(self):
        blocked = correction.REPLACEMENT_BLOCKED
        for statement, args in (
            ("UPDATE collab_lifecycle SET reason=''", ()),
            ("UPDATE collab_lifecycle SET reason=?", (correction.OWNER_BLOCK,)),
            ("DELETE FROM collab_attempt_evidence WHERE stage='protocol' AND reason=?", (blocked,)),
            ("UPDATE collab_attempt_evidence SET reason=? WHERE reason=?", (correction.OWNER_BLOCK, blocked)),
            ("UPDATE collab_attempt_evidence SET details_json='{' WHERE reason=?", (blocked,)),
            ("UPDATE collab_attempt_evidence SET source=CAST(x'80' AS TEXT) WHERE reason=?", (blocked,)),
            ("UPDATE collab_attempt_evidence SET classification='files_failed' WHERE reason=?", (blocked,)),
            ("UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.fence',"
             "json('true')) WHERE reason=?", (blocked,)),
            ("UPDATE collab_jobs SET plan=json_set(plan,'$.owner_id','grok')", ()),
            ("UPDATE collab_tasks SET state='completed'", ()),
            ("UPDATE collab_tasks SET instruction='different'", ()),
            ("DELETE FROM collab_job_identity WHERE job_id='job'", ()),
            ("UPDATE collab_attempts SET run_id='wrong' WHERE role='owner'", ()),
            ("UPDATE execution_runs SET config_snapshot=json_set(config_snapshot,"
             "'$.execution_identity.outcome','cancelled') WHERE source_message_id="
             "(SELECT message_id FROM collab_attempts WHERE role='owner')", ()),
            ("DELETE FROM collab_attempt_evidence WHERE stage='exit:confirmed' AND logical_task_key="
             "(SELECT logical_task_key FROM collab_attempts WHERE role='owner')", ()),
            ("UPDATE execution_runs SET cancel_requested=1 WHERE source_message_id="
             "(SELECT message_id FROM collab_attempts WHERE role='owner')", ()),
            ("INSERT INTO collab_calls VALUES ('job','extra','codex','owner','failed','private-rejected',NULL)", ()),
        ):
            with self.subTest(statement=statement), self.rejected_replacement():
                with self.service.store.transaction() as db:
                    self.assertEqual(db.execute(statement, args).rowcount, 1)
                self.check_replacement_views(False)
                self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])

    def test_rejected_worker_cannot_be_repeated_by_changing_the_task_id(self):
        with self.rejected_replacement():
            self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])
            self.assertEqual([(t['task_id'], t['state']) for t in self.rows('collab_tasks')],
                             [('old', 'failed')])
            task = public_task(self.service.store.view('job', 'a8-chat'))
            self.assertEqual(task['state']['reason'], correction.REPLACEMENT_BLOCKED)
            self.assert_owner_check('lifecycle')
            self.assertCountEqual(self.failed_messages(),
                                  [correction.WORKER_BLOCK, correction.REPLACEMENT_BLOCKED])
            # An old row can contain opaque text. Only the receiver's evidence
            # may establish the public diagnosis, never the stored message.
            with self.service.store.transaction() as db:
                db.execute("UPDATE workbench_messages SET content=? WHERE status='failed'",
                           ('private-rejected',))
            self.assertCountEqual(self.failed_messages(),
                                  [correction.WORKER_BLOCK, correction.REPLACEMENT_BLOCKED])
            for sql in (
                "UPDATE collab_calls SET role='collaborator' WHERE role='owner'",
                "UPDATE workbench_messages SET conversation_id='wrong' WHERE status='failed'",
                "UPDATE collab_attempt_evidence SET details_json='{' WHERE stage='protocol'",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.message_id',99)",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.call_id','another')",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.process.run_id','another')",
                "UPDATE collab_attempt_evidence SET details_json=json_set(details_json,'$.target_attempt',json('true'))",
            ):
                with self.subTest(sql=sql), self.service.store.transaction() as db:
                    db.execute("SAVEPOINT mismatch")
                    self.assertGreater(db.execute(sql).rowcount, 0)
                    messages = [dict(row) for row in db.execute(
                        "SELECT * FROM workbench_messages WHERE status='failed'")]
                    protect_history(db, messages)
                    self.assertNotIn(correction.REPLACEMENT_BLOCKED, [m['content'] for m in messages])
                    self.assertNotIn('private-rejected', [m['content'] for m in messages])
                    db.execute("ROLLBACK TO mismatch")
                    db.execute("RELEASE mismatch")
            with self.service.store.transaction() as db:
                db.execute("UPDATE workbench_messages SET content=? WHERE status='failed'",
                           (correction.REPLACEMENT_BLOCKED,))
                db.execute("UPDATE collab_attempt_evidence SET source='entry_dispatch' WHERE reason=?",
                           (correction.REPLACEMENT_BLOCKED,))
            self.assertNotIn(correction.REPLACEMENT_BLOCKED, self.failed_messages())
            self.assertIn(correction.WORKER_BLOCK, self.failed_messages())

    def test_completed_read_cannot_be_reissued_with_just_a_different_id(self):
        current = plan()
        current['tasks'][0]['instruction'] = '读取文件\n本次读取：["d.txt"]'
        repeated = copy.deepcopy(current)
        repeated['tasks'][0]['task_id'] = 'renamed'

        def respond(job, agent, role, prompt):
            if role == 'owner':
                return envelope(reply('continue_work', plan=repeated))
            return envelope(reply())

        with self.case(respond, managed=True):
            self.register(current)
            self.service.drive('job')
            self.service.drive('job')
            self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])
            self.assertEqual([(t['task_id'], t['state']) for t in self.rows('collab_tasks')],
                             [('old', 'completed')])
            self.assertEqual(self.service.store.snapshot('job')['reason'], correction.REPEATED_TASK)
            self.assertEqual(self.failed_messages(), [correction.REPEATED_TASK])
            self.assert_owner_check('lifecycle')

    def test_direct_clarification_cannot_replace_owner_or_repeat_the_call(self):
        for gate in ('project_rules', 'clarify_owner', 'clarify_source'):
            owner = 'codex' if gate == 'clarify_source' else 'grok'
            answer = reply(plan=dict(owner_id=owner, final_responder_id=owner, tasks=[]))
            if gate != 'project_rules':
                answer['handoff']['evidence'] = '仅交流'
            with self.subTest(gate=gate), self.case(lambda *args: envelope(answer), managed=True,
                                                    members=("codex", "grok")), ExitStack() as stack:
                item = reply('waiting_user', questions=['由谁处理'])
                self.service.register_entry('job', 'a8-chat', 'codex', 'A8 request', item, envelope(item))
                self.service.store.operate('job', 'a8-chat', 'answer', 'answer', 'Codex')
                if gate == 'clarify_source':
                    stack.enter_context(patch.object(self.service, '_clarification_source', side_effect=[True, False]))
                self.service.drive('job')
                self.service.drive('job')
                self.assertEqual(self.invoked, [('codex', 'owner')])
                self.assertEqual(self.service.store.snapshot('job')['phase'], 'failed')
                self.assert_owner_check(gate)

    def test_owner_cannot_change_definition_after_completion(self):
        changed = plan()
        changed['tasks'][0]['instruction'] = 'DIFFERENT'
        with self.case(lambda job, agent, role, prompt: envelope(
                reply('continue_work', plan=changed) if role == 'owner' else reply()), managed=True):
            self.register(plan())
            self.service.drive('job')
            self.assertEqual(self.invoked, [('codex', 'collaborator'), ('codex', 'owner')])
            self.assertEqual(self.rows('collab_tasks')[0]['state'], 'completed')
            self.assert_owner_check('owner_plan')

    def test_clarification_rejection_has_no_second_plan(self):
        with self.case(lambda *args: 'private-rejected', managed=True):
            item = reply('waiting_user', questions=['由谁处理'])
            self.service.register_entry('job', 'a8-chat', 'codex', 'A8 request', item, envelope(item))
            self.service.store.operate('job', 'a8-chat', 'answer', 'answer', 'Codex')
            self.service.drive('job')
            self.service.drive('job')
            self.assertEqual(self.invoked, [('codex', 'owner')])
            self.assertEqual(self.failed_messages(), [correction.CLARIFY_BLOCK])
            self.assertEqual(self.service.store.snapshot('job')['phase'], 'failed')
            self.assertEqual([e["classification"] for e in self.rows("collab_attempt_evidence")
                              if e["stage"] == "receipt_check"], ["block_count"])

    def test_rule_rejection_is_superseded_by_new_input_without_replaying_work(self):
        def respond(job, agent, role, prompt):
            if role == 'owner':
                self.service.store.operate(job, 'a8-chat', 'updated', 'append', 'new request')
                new = plan()
                new['tasks'][0].update(task_id='new', instruction='工作\n规范判定：{}')
                return envelope(reply('continue_work', plan=new))
            return envelope(reply())

        with self.case(respond, managed=True):
            self.register(plan())
            self.service.call('job', 'codex', 'collaborator', 'OLD', task_id='old')
            result = self.service.call('job', 'codex', 'owner', 'review')
            self.assertEqual(result, {'status': 'user_update_received'})
            self.assertEqual(self.rows('collab_tasks')[0]['state'], 'completed')
            with self.service.store.transaction() as db:
                self.assertEqual(db.execute('SELECT status FROM workbench_messages ORDER BY id DESC LIMIT 1')
                                 .fetchone()[0], 'cancelled')

    def test_managed_owner_can_append_after_success(self):
        addition = plan()
        addition['tasks'][0].update(task_id='next', instruction='NEW')

        def respond(job, agent, role, prompt):
            if role == 'owner' and len(self.invoked) == 2:
                return envelope(reply('continue_work', plan=addition))
            return envelope(reply())

        with self.case(respond, managed=True):
            self.register(plan())
            self.service.drive('job')
            self.assertEqual([(t['task_id'], t['state']) for t in self.rows('collab_tasks')],
                             [('old', 'completed'), ('next', 'completed')])
            self.assertEqual(self.invoked.count(('codex', 'collaborator')), 2)

    def test_managed_rejected_worker_text_never_reaches_owner_or_separate_final(self):
        def respond(job, agent, role, prompt):
            if role == "collaborator":
                return "private-rejected"
            return envelope(reply())

        with self.case(respond, managed=True, members=("codex", "deepseek-harness", "grok")):
            current = plan(final="grok")
            current["tasks"][0]["agent_id"] = "deepseek-harness"
            self.register(current, "@DeepSeek Harness")
            self.service.drive("job")
            self.service.drive("job")
            self.assertEqual(self.rows("collab_tasks")[0]["state"], "failed")
            self.assertEqual(self.invoked, [("deepseek-harness", "collaborator"), ("codex", "owner"),
                                            ("grok", "final")])
            for prompt in self.prompts[1:]:
                self.assertNotIn("private-rejected", prompt)
                self.assertIn("不得引用拒收稿", prompt)

    def test_worker_block_notice_is_limited_to_managed_block_count_rejections(self):
        for managed, raw, status in ((False, "private-raw", "completed"),
                                     (True, "```agent-collaboration\n{\n```", "completed"),
                                     (True, correction.WORKER_BLOCK, "failed")):
            def respond(job, agent, role, prompt):
                return raw if role == "collaborator" else envelope(reply())

            with self.subTest(managed=managed, status=status), self.case(
                    respond, managed=managed, worker_status=status):
                self.register(plan())
                self.service.drive("job")
                if not managed:
                    self.assertNotIn("```agent-collaboration\n", self.prompts[0])
                self.assertEqual(self.rows("collab_tasks")[0]["state"], "failed")
                messages = self.failed_messages()
                self.assertEqual(len(messages), 1)
                self.assertNotIn(correction.WORKER_BLOCK, messages[0])
                self.assertNotIn(raw, messages[0])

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
