"""C02 offline adapter checks. No client, user session or workspace DB is needed."""

from contextlib import closing
from dataclasses import replace
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import web_chat as web
from workbench.adapters import corrected_text, grok_adapter, model_selection, parallel_policy, structured_output as native
from workbench.adapters import web_backends
from workbench.adapters.model_catalog import Catalog
from workbench.agents.agent_registry import AgentRegistry, DEFAULT_AGENTS
from workbench.agents.model_settings import defaults
from workbench.collaboration.attempt_identity import register_entry_attempt
from workbench.collaboration.collaboration_entry import entry_prompt, parse_entry_response
from workbench.collaboration.collaboration_invitation import terminal_invitation
from workbench.collaboration.collaboration_protocol import HANDOFF_FIELDS, STATUSES
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.collaboration.structured_entry import compatible_receipt, entry_schema, structured_prompt
from workbench.execution.execution_runtime import Execution
from workbench.execution.managed_process import ManagedProcess, ProcessResult
from workbench.execution.progress_stream import AssistantStream


def decision(owner="codex", status="request_collaboration"):
    peer = "grok" if owner == "codex" else "codex"
    tasks = [dict(task_id="calc", agent_id=owner, instruction="计算排队时间差", depends_on=[])]
    invitations = []
    if status == "request_collaboration":
        tasks.append(dict(task_id="review", agent_id=peer, instruction="独立复核", depends_on=["calc"]))
        invitations.append(peer)
    if status == "completed":
        tasks = []
    plan = dict(owner_id=owner, final_responder_id="deepseek-harness", tasks=tasks)
    return dict(reply="请选一项" if status == "waiting_user" else "已收到",
                protocol_version=1, status=status, handoff={k: "无" for k in HANDOFF_FIELDS},
                questions=["排队时间或错误率？"] if status == "waiting_user" else [],
                blocked_reason="缺资料" if status == "blocked" else None,
                independent_task_ids=None, invitations=invitations,
                plan=None if status in ("waiting_user", "blocked") else plan)


def codex_events(value):
    return [dict(type="thread.started", thread_id="thread-A"), dict(type="turn.started"),
            dict(type="item.completed", item=dict(type="reasoning", text="整理依赖")),
            dict(type="item.completed", item=dict(type="agent_message", text=value)),
            dict(type="turn.completed")]


def grok_events(value):
    return [dict(type="available_commands"), dict(type="thought", data="整理依赖"),
            dict(type="text", data="RAW_PREVIEW"), dict(type="usage"),
            dict(type="end", sessionId="thread-A", stopReason="end_turn", structuredOutput=value,
                 modelUsage={"grok-4.7": {}})]


def encode(events):
    return "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events).encode()


def capability(agent, mode):
    permissions = ("--sandbox", "workspace-write") if agent == "codex" else (
        "--permission-mode", "dontAsk", "--allow", "Read", "--allow", "Grep", "--allow", "Bash",
        "--allow", "Write(./**)", "--agent", "workbench-files.md", "--allow",
        "MCPTool(workbench_files__*)", "--no-subagents")
    model = "gpt-6.1-sol" if agent == "codex" else "grok-4.7"
    return native.EntryCapability(agent, "fixture", "digest", model, "medium", mode, permissions)


class NativeContract(unittest.TestCase):
    def test_all_statuses_and_prompt(self):
        shape = entry_schema()
        self.assertEqual(set(shape["required"]), set(decision()))
        self.assertNotIn("close_tasks", shape["properties"])
        self.assertEqual(set(shape["properties"]["status"]["enum"]), STATUSES)
        self.assertFalse(shape["additionalProperties"])
        prompt = structured_prompt("原文标识")
        self.assertTrue(prompt.endswith("原文标识"))
        self.assertNotIn("```", prompt)
        self.assertIn("independent_task_ids", prompt)
        self.assertIn("invitations", prompt)
        self.assertIn("```agent-collaboration", entry_prompt("原文标识"))
        for owner in ("codex", "grok", "deepseek-harness"):
            for status in STATUSES:
                with self.subTest(owner=owner, status=status):
                    data = decision(owner, status)
                    receipt = compatible_receipt(json.dumps(data))
                    reply, payload = parse_entry_response(receipt)
                    self.assertEqual(reply, data["reply"])
                    self.assertEqual(payload, {k: v for k, v in data.items()
                                              if v is not None and k not in ("reply", "invitations")})
                    self.assertEqual(terminal_invitation(receipt), tuple(data["invitations"]))
                    self.assertEqual(receipt.count("```agent-collaboration"), 1)
                    self.assertNotIn('"invitations"', receipt)

    def test_independent_scope_round_trip(self):
        wait = decision(status="waiting_user")
        wait["plan"] = decision()["plan"]
        for scope in ([], ["calc"]):
            raw = compatible_receipt(dict(wait, independent_task_ids=scope))
            self.assertEqual(parse_entry_response(raw)[1]["independent_task_ids"], scope)
        for scope in (["calc", "calc"], ["__clarify_entry__"], ["outside"], [False], "calc"):
            with self.assertRaises(ValueError):
                compatible_receipt(dict(wait, independent_task_ids=scope))

    def test_unknown_or_lossy_identity_and_multitarget_names(self):
        data = decision()
        data["plan"]["tasks"].append(dict(task_id="inspect", agent_id="deepseek-harness",
                                          instruction="先检查资料", depends_on=[]))
        data["invitations"].insert(0, "deepseek-harness")
        self.assertTrue(compatible_receipt(data).endswith("\n@DeepSeek Harness @Grok"))
        for change in ({"name": "Grok\rName"}, {"enabled": False}):
            registry = AgentRegistry([*DEFAULT_AGENTS[:2], dict(DEFAULT_AGENTS[2], **change)])
            with self.assertRaises(ValueError):
                compatible_receipt(data, registry)

    def test_bad_native_shape_and_business_conflicts_are_never_repaired(self):
        data = decision()
        original = json.dumps(data)
        for key in data:
            with self.subTest(missing=key), self.assertRaises(ValueError):
                compatible_receipt({k: v for k, v in data.items() if k != key})
        no_deps = decision()
        del no_deps["plan"]["tasks"][1]["depends_on"]
        cycle = decision()
        cycle["plan"]["tasks"][0]["depends_on"] = ["review"]
        duplicate_task = decision()
        duplicate_task["plan"]["tasks"] *= 2
        cases = [
            "[]", original + original, original[:-1], "```" + original,
            '{"reply":"hidden",' + original[1:],
            original.replace('"agent_id":', '"agent_id":"grok","agent_id":'),
            original.replace('"protocol_version": 1', '"protocol_version": NaN'),
            no_deps, cycle, duplicate_task, dict(data, plan=None), dict(data, extra=None),
            dict(data, close_tasks=[]), dict(data, reply=""), dict(data, reply='{"protocol_version":1}'),
            dict(data, reply="x\n~~~json\n{}\n~~~"), dict(data, reply="\ud800"),
            dict(data, invitations=None), dict(data, invitations=["grok", "grok"]),
            dict(data, invitations=["xai"]), dict(data, invitations=["deepseek-harness"]),
            dict(data, invitations=[]), dict(data, status="continue_work"), dict(data, protocol_version=True),
            dict(data, questions=["?"]), dict(data, blocked_reason="reason"),
            dict(decision(status="waiting_user"), plan=decision(status="completed")["plan"]),
            dict(decision(status="blocked"), blocked_reason=None),
        ]
        for index, case in enumerate(cases):
            with self.subTest(case=index), self.assertRaises(ValueError):
                compatible_receipt(case)

    def test_readable_reply_rejects_nested_native_protocol_and_fragments(self):
        data = decision(status="completed")
        for body in ('{"plan":{"owner_id":"codex","tasks":[]},"independent_task_ids":[]}',
                     '前言 {"evidence":"CANDIDATE_SECRET"}', '{"owner_id":', r'{\"tasks\":[]}',
                     r'{"\u0070lan":{"task_id":"x"}}', '"depends_on":["x"]', '"structuredOutput":'):
            with self.subTest(reply=body), self.assertRaises(ValueError):
                compatible_receipt(dict(data, reply=body))
        for key in entry_schema()["required"]:
            with self.subTest(field=key), self.assertRaises(ValueError):
                compatible_receipt(dict(data, reply=json.dumps({key: None})))
        readable = '温度记录为 {"count":12}，另请说明 "plan" 一词的含义。'
        self.assertEqual(parse_entry_response(compatible_receipt(dict(data, reply=readable)))[0], readable)

    def test_protected_process_hides_protocol_before_emitting_any_snapshot(self):
        raw = '{"protocol_version":1,"handoff":{"evidence":"CANDIDATE_SECRET"}}'
        event = dict(type="item.completed", item=dict(type="reasoning", text=raw))
        regular = []
        AssistantStream("codex", regular.append).feed("stdout", encode([event]))
        self.assertEqual(regular, [raw])
        for agent in ("codex", "grok", "deepseek-harness"):
            observed = []
            stream = AssistantStream(agent, self.fail, structured_entry=True,
                                     event_emit=lambda text, _source: observed.append(text))
            if agent == "codex":
                stream.feed("stdout", encode([event]))
                self.assertEqual(observed, [])
                normal = dict(type="item.completed", item=dict(type="reasoning", text="核对数字"))
                stream.feed("stdout", encode([normal]))
            elif agent == "grok":
                for part in ["核对数字", *raw]:
                    stream.feed("stdout", encode([dict(type="thought", data=part)]))
            else:
                header = dict(type="coagent.progress", version=1, session_id="s", attempt_id="a")
                stream.feed("stdout", encode([dict(header, phase="start", index=0)]))
                for index, part in enumerate(["核对数字", *raw]):
                    stream.feed("stdout", encode([dict(header, phase="chunk", index=index,
                                                       kind="reasoning", text=part)]))
            stream.finish()
            self.assertEqual(observed, ["核对数字"], agent)

    def test_typed_process_survives_and_answer_is_never_queued(self):
        for agent, events in (("codex", codex_events(json.dumps(decision()))),
                              ("grok", grok_events(decision()))):
            observed = []
            stream = AssistantStream(agent, self.fail, structured_entry=True,
                                     event_emit=lambda text, source: observed.append((source["lane"], text)))
            for byte in encode(events):
                stream.feed("stdout", bytes([byte]))
            stream.feed("stderr", b'RAW_DIAGNOSTIC\n')
            stream.feed("stdout", b'{"type":"text","type":"thought","data":"RAW_PREVIEW"}\n')
            self.assertFalse(stream.lanes["answer_preview"].blocks)
            stream.finish()
            self.assertEqual(observed, [("process", "整理依赖")])
            ordinary = []
            stream = AssistantStream(agent, ordinary.append)
            stream.feed("stdout", encode(events))
            self.assertEqual(len(ordinary), 2)

    def test_hidden_legacy_dsh_preview_cannot_bypass_the_stream_lanes(self):
        stream = AssistantStream("deepseek-harness", self.fail, structured_entry=True,
                                 event_emit=lambda *_: self.fail("unexpected DSH preview"))
        stream.feed("stdout", encode([dict(type="text", text="candidate")]))
        stream.finish()

    def test_reject_conflicting_duplicate_incomplete_and_tool_events(self):
        c = codex_events(json.dumps(decision()))
        g = grok_events(decision("grok"))
        for agent, events, cases in (
            ("codex", c, [c[1:], [c[0], *c], [c[0], *c[2:]], c[:-2]+c[-1:],
                           [*c[:-1], dict(type="item.started", item=dict(type="file_change")), c[-1]],
                           [*c[:-1], dict(type="turn.failed")]]),
            ("grok", g, [[dict(type="usage", sessionId="other"), *g],
                         [*g[:-1], dict(g[-1], structuredOutputError="SECRET")],
                         [*g[:-1], dict(g[-1], stopReason="cancelled")],
                         [*g[:-1], dict(g[-1], sessionId="")], [dict(type="tool_call"), *g]]),
        ):
            for invalid in (events[:-1], events + [events[-1]], [dict(type="error")] + events,
                            events + [dict(type="text", data="late")], *cases):
                with self.subTest(agent=agent, invalid=invalid), self.assertRaises(ValueError):
                    native.read_terminal(encode(invalid), agent, structured=True)
            for malformed in (b"\xff\n", b"not-json\n", b'{"type":"error","type":"usage"}\n'):
                with self.assertRaises(ValueError):
                    native.read_terminal(malformed + encode(events), agent, structured=True)

    def test_reported_grok_model_must_be_registered_for_exact_command(self):
        key = capability("grok", "new")
        pinned = replace(key, reported_model="grok-4.7-build")
        execution = SimpleNamespace(planning_entry=True, entry_request="raw", entry_output=None)
        choice = dict(model=key.model, effort=key.effort)

        def select(permissions=key.permissions):
            return native.select_entry(execution, "grok", "fixture", choice, None, permissions)

        with patch.object(model_selection, "capability", return_value=("fixture", True)), \
             patch.object(model_selection, "_digest", return_value="digest"):
            with patch.object(native, "VERIFIED_ENTRIES", {key, pinned}):
                self.assertIsNone(select())
            with patch.object(native, "VERIFIED_ENTRIES", {pinned}):
                self.assertIsNone(select(("--deny", "*")))
                self.assertEqual(select().capability, pinned)
        self.assertTrue(pinned.matches_model("grok-4.7-build"))
        self.assertFalse(key.matches_model("grok-4.7-build"))
        for reported in (None, "grok-4.7", "grok-4.7-build-fast", "grok-4.6-build"):
            self.assertFalse(pinned.matches_model(reported))

    def test_product_combinations_and_emergency_disable(self):
        self.assertEqual({(a, m) for a in ("codex", "grok") for m in ("new", "resume")},
                         {(e.agent, e.session_mode) for e in native.VERIFIED_ENTRIES})
        for key in native.VERIFIED_ENTRIES:
            execution = SimpleNamespace(planning_entry=True, entry_request="hello", entry_output=None)
            choice = dict(model=key.model, effort="default")
            def select(permissions=key.permissions):
                return native.select_entry(execution, key.agent, "fixture", choice,
                                           "previous" if key.session_mode == "resume" else None, permissions)
            with patch.object(model_selection, "capability", return_value=(key.version, True)), \
                 patch.object(model_selection, "_digest", return_value=key.binary_sha256), \
                 patch.dict(os.environ, AGENT_C02_STRUCTURED="1"):
                self.assertIsNone(select(key.permissions + ("extra",)))
                self.assertIsNone(select(("--sandbox", "read-only")))
                execution.fresh_after_recovery = True
                self.assertIsNone(select())
                execution.fresh_after_recovery = False
                os.environ["AGENT_C02_STRUCTURED"] = "0"
                self.assertIsNone(select())
                self.assertIsNone(execution.entry_output)
                os.environ.pop("AGENT_C02_STRUCTURED")
                self.assertEqual(key, select().capability)

    def test_unknown_capabilities_select_text_before_launch(self):
        key = capability("codex", "new")
        execution = SimpleNamespace(planning_entry=True, entry_request="raw", entry_output=None)

        def select(mode=None, model=key.model):
            return native.select_entry(execution, "codex", "fixture", dict(model=model, effort="medium"),
                                       mode, key.permissions)

        self.assertIsNone(select())
        with patch.object(model_selection, "capability", return_value=("fixture", True)) as identify, \
             patch.object(model_selection, "_digest", return_value="digest"):
            for different in (dict(version="other"), dict(binary_sha256="other"), dict(model="other"),
                              dict(effort="high"), dict(permissions=()), dict(scenario="owner"),
                              dict(schema_version=2), dict(session_mode="resume")):
                with self.subTest(different=different), \
                     patch.object(native, "VERIFIED_ENTRIES", {replace(key, **different)}):
                    self.assertIsNone(select())
            with patch.object(native, "VERIFIED_ENTRIES", {key}):
                self.assertIsNone(select("resume-id"))
                self.assertIsNone(select(model="default"))
                execution.planning_entry = False
                self.assertIsNone(select())
                execution.planning_entry = True
                identify.return_value = ("unknown", False)
                self.assertIsNone(select())
                self.assertIsNone(execution.entry_output)
                identify.return_value = ("fixture", True)
                self.assertEqual(select().capability, key)
                with patch.object(model_selection, "_digest", return_value="changed"):
                    with self.assertRaises(native.EntryFailure):
                        execution.entry_output.evidence("program")


class AdapterBoundaries(unittest.TestCase):
    def invoke(self, agent, *, value=None, session=None, policy=None, bad_file=False,
               missing=False, exit_status="confirmed", events=None, stop=False, result_error=False,
               planning=True, enabled=True):
        corrected = policy == "corrected_text_v1"
        planning = planning and not corrected
        key = capability(agent, "resume" if session else "new")
        execution = Execution.__new__(Execution)
        execution.agent_id = agent
        execution.lock = threading.RLock()
        execution.cancelled = threading.Event()
        execution.fresh_after_recovery = False
        execution.session_claim = execution.entry_output = None
        execution.selected_session_id = session
        execution.planning_entry = planning
        execution.entry_request = "请求原文" if planning else None
        execution.execution_policy = policy
        execution.c02_isolated = False
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        execution.working_directory = root
        active = dict(execution=execution, state_lock=threading.Lock(), cancel_requested=False)
        choice = dict(model='default', effort='default') if corrected else dict(model=key.model, effort=key.effort)
        resolved = Mock(return_value=session)
        emitted = []
        self.commands = []
        legacy = entry_prompt("请求原文") if planning else "已批准的指令"

        def run(mid, command, **kwargs):
            self.commands.append(command)
            if agent == "codex":
                answer = Path(command[command.index("--output-last-message") + 1])
                if not missing:
                    answer.write_text("STALE" if bad_file else value, encoding="utf-8")
                stream = codex_events(value)
                prompt = kwargs["input"]
                if "--output-schema" in command:
                    self.schema = json.loads(Path(command[command.index("--output-schema") + 1]).read_text(encoding="utf-8"))
            else:
                stream = grok_events(value)
                if corrected:
                    del stream[-1]["structuredOutput"]
                    stream[2]["data"] = value
                prompt = Path(command[command.index("--prompt-file") + 1]).read_text(encoding="utf-8")
                if "--json-schema" in command:
                    self.schema = json.loads(command[command.index("--json-schema") + 1])
            self.prompt, self.cwd = prompt, kwargs["cwd"]
            if result_error:
                raise RuntimeError("sensitive-path PRIVATE_RAW_COMMAND")
            raw = encode(stream if events is None else events)
            execution.result = ProcessResult("completed", 0, raw, b"PRIVATE_STDERR", exit_status)
            execution.observe_session(agent, raw.decode(), normal_completion=True)
            return SimpleNamespace(returncode=0, stdout=raw.decode(), stderr="PRIVATE_STDERR")

        def reply(mid, text, status):
            emitted.append((text, status))

        build = Mock(side_effect=lambda room, agent, user, prompt, cwd: "context\n" + prompt)
        common = dict(COLLAB_CONTEXT=SimpleNamespace(execution_policy=policy),
                      active_run=lambda mid: active, build_agent_prompt=build,
                      is_run_cancelled=lambda mid: stop, prepare_execution_session=resolved,
                      run_managed_process=run, touch_agent_last_seen=Mock(), worker_reply=reply)
        with patch.object(native, "VERIFIED_ENTRIES", {key} if enabled else set()), \
             patch.object(model_selection, "capability", return_value=("fixture", True)), \
             patch.object(model_selection, "_digest", return_value="digest"), \
             patch.object(web_backends, "selection", return_value=choice), \
             patch.object(web_backends, "prepare_corrected_codex", return_value=SimpleNamespace(args=())) as codex_policy, \
             patch.object(parallel_policy, "prepare_text_policy", return_value=SimpleNamespace(args=(), environment={})) as grok_policy:
            if agent == "codex":
                web_backends.run_codex("room", legacy, 1, 0, **common,
                                       AGENT_CODEX_TIMEOUT_SECONDS=10, CODEX_SANDBOX="workspace-write",
                                       resolve_codex_command=lambda: "fixture")
            else:
                web_backends.run_grok("room", legacy, 1, 0, **common,
                                      AGENT_GROK_TIMEOUT_SECONDS=10, GROK_SESSION_KEY="grok",
                                      build_grok_command=web_backends.build_grok_command,
                                      resolve_grok_command=lambda: "fixture", parse_grok_output=grok_adapter.parse_output,
                                      save_agent_session_id=Mock())
        if corrected:
            build.assert_not_called()
            self.assertTrue(resolved.call_args.kwargs["fresh"])
            if not session:
                self.assertNotEqual(self.cwd, root)
                self.assertFalse(self.cwd.exists())
                self.assertEqual(self.prompt, legacy)
                (codex_policy if agent == 'codex' else grok_policy).assert_called_once()
        elif self.commands:
            build.assert_called_once()
            self.assertEqual(self.cwd, root)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(len(self.commands), 0 if corrected and session else 1)
        self.execution = execution
        return emitted[0]

    def test_commands_and_new_or_resumed_identity(self):
        for agent in ("codex", "grok"):
            value = json.dumps(decision(agent))
            for session in (None, "thread-A"):
                with self.subTest(agent=agent, session=session):
                    text, status = self.invoke(agent, session=session, value=value)
                    command = self.commands[0]
                    self.assertEqual(status, "completed", text)
                    self.assertEqual(self.schema, entry_schema())
                    self.assertEqual(self.prompt, "context\n" + structured_prompt("请求原文"))
                    self.assertEqual(text, compatible_receipt(value))
                    self.assertEqual("thread-A" in command, bool(session))
                    self.assertEqual(command.count("--output-schema" if agent == "codex" else "--json-schema"), 1)
                    self.assertEqual(self.execution.legacy_validation.actual_id, "thread-A")
                    self.assertFalse(self.execution.c02_isolated)
                    if agent == "codex":
                        self.assertIn("workspace-write", command)
                        self.assertFalse(Path(command[command.index("--output-schema") + 1]).exists())
                        self.assertFalse(Path(command[command.index("--output-last-message") + 1]).exists())
                    else:
                        self.assertIn("Write(./**)", command)
                        self.assertNotIn("--deny", command)
        data = decision("grok")
        self.assertEqual(self.invoke("grok", value=data)[0], compatible_receipt(data))

    def test_text_selection_keeps_old_prompt_and_tools(self):
        for agent in ("codex", "grok"):
            for planning in (True, False):
                text, status = self.invoke(agent, planning=planning, enabled=not planning, value="legacy")
                self.assertEqual(status, "completed", text)
                self.assertIsNone(self.execution.entry_output)
                self.assertNotIn("--json-schema", self.commands[0])
                self.assertNotIn("--output-schema", self.commands[0])
                self.assertEqual(self.prompt, "context\n" + (entry_prompt("请求原文") if planning else "已批准的指令"))

    def test_fail_closed_without_text_fallback_retry_or_raw_diagnostics(self):
        for agent in ("codex", "grok"):
            normal = json.dumps(decision(agent))
            for kwargs in (dict(session="wrong"), dict(exit_status="unknown"), dict(result_error=True),
                           dict(value='{"bad_field":"SECRET"}'), dict(value=normal[:-1]),
                           dict(value='{"reply":"SECRET",' + normal[1:])):
                with self.subTest(agent=agent, kwargs=kwargs):
                    text, status = self.invoke(agent, **(dict(value=normal) | kwargs))
                    self.assertEqual(status, "failed")
                    self.assertNotRegex(text, r"SECRET|RAW|PRIVATE|bad_field|protocol_version")
            self.assertEqual(self.invoke(agent, value=normal, stop=True)[1], "cancelled")
        for kwargs in (dict(bad_file=True), dict(missing=True)):
            self.assertEqual(self.invoke("codex", value=normal, **kwargs)[1], "failed")
        events = grok_events(decision("grok"))
        for usage in (None, {}, {"other-model": 1}, {"grok-4.7": {}, "other": {}}, {"grok-4.7-build": {}}):
            events[-1]["modelUsage"] = usage
            self.assertEqual(self.invoke("grok", events=events)[1], "failed")
        for value in (None, "", [], False):
            self.assertEqual(self.invoke("grok", value=value)[1], "failed")

    def test_restricted_text_never_resumes_or_appends_history(self):
        for agent in ("codex", "grok"):
            args = dict(value="only-result", policy="corrected_text_v1")
            self.assertEqual(self.invoke(agent, **args), ("only-result", "completed"))
            self.assertTrue(self.execution.c02_isolated)
            command = self.commands[0]
            self.assertNotIn("--allow", command)
            self.assertNotIn("--agent", command)
            self.assertIn("--ephemeral" if agent == "codex" else "--deny", command)
            self.assertIn("read-only" if agent == "codex" else "*", command)
            self.assertEqual(self.invoke(agent, **args, session="old")[1], "failed")
            self.assertEqual(self.invoke(agent, **args, exit_status="unknown")[1], "failed")
            self.assertFalse(self.execution.c02_isolated)
            self.assertEqual(self.invoke(agent, **args, events=[dict(type="tool_call")])[1], "failed")
            self.assertFalse(self.execution.c02_isolated)


@unittest.skipUnless(sys.platform == "win32", "Windows Job integration")
class StructuredDispatch(unittest.TestCase):
    """Drive the real entry path and Windows process lifecycle with synthetic JSONL."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.root / "test.db"
        self.path.touch()
        for key, value in (("DB_PATH", self.path), ("SERVICE_INSTANCE_ID", "c02-test"),
                           ("CODEX_SANDBOX", "workspace-write"), ("CODEX_GIT_ROOT", None)):
            self.enterContext(patch.object(web, key, value))
        self.enterContext(patch.object(web, "resolve_working_directory", return_value=self.root))
        self.enterContext(patch.object(web, "build_agent_prompt", side_effect=lambda c, a, u, p, d: p))
        for name in ("resolve_codex_command", "resolve_grok_command"):
            self.enterContext(patch.object(web, name, return_value=sys.executable))
        self.enterContext(patch("workbench.adapters.codex_diagnostics.cli_version", return_value="fixture"))
        self.enterContext(patch.object(model_selection, "capability", return_value=("fixture", True)))
        self.enterContext(patch.object(model_selection, "_digest", return_value="digest"))
        keys = {capability(agent, mode) for agent in ("codex", "grok") for mode in ("new", "resume")}
        self.enterContext(patch.object(native, "VERIFIED_ENTRIES", keys))
        menu = Catalog({key.model: ("medium",) for key in keys}, "fixture")
        self.enterContext(patch.object(model_selection, "client_menu", return_value=menu))
        web.initialize_workbench_tables()
        self.service = CollaborationService(self.path, self.fail, lambda job: True)
        self.enterContext(patch.object(web, "collaboration_service", return_value=self.service))
        self.enterContext(patch.object(self.service, "kick"))
        self.launches = []

    def rows(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql)]

    def dispatch(self, agent, number, data, *, bad_identity=False, incomplete=False):
        request = "@" + agent + " 请按约定处理"
        with closing(sqlite3.connect(self.path)) as db, db:
            db.execute("""INSERT INTO workbench_messages
                (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (?,'room',?,'user','','','pending')""", (number, agent))
            register_entry_attempt(db, number, agent, "room", request)
        web.register_active_run(number, "room", agent)
        self.addCleanup(web.unregister_active_run, number)
        prefs = defaults()
        prefs["agents"][agent] = dict(model=capability(agent, "new").model, effort="medium")
        web.active_run(number)["model_settings"] = prefs
        run_process = ManagedProcess.run

        def synthetic_process(owner, command, **kwargs):
            self.launches.append(command)
            if agent == "codex":
                value = json.dumps(data) if "--output-schema" in command else compatible_receipt(data)
                if incomplete:
                    value = value[:-1]
                output = Path(command[command.index("--output-last-message") + 1])
                output.write_text(value, encoding="utf-8")
                events = codex_events(value)
                if bad_identity:
                    events[0]["thread_id"] = "other"
            else:
                events = grok_events(data)
                if incomplete or "--json-schema" not in command:
                    del events[-1]["structuredOutput"]
                    events[2]["data"] = compatible_receipt(data)
                if bad_identity:
                    events[-1]["sessionId"] = "other"
            program = f"import sys; sys.stdout.buffer.write({encode(events)!r})"
            return run_process(owner, [sys.executable, "-I", "-c", program], **kwargs)

        with patch.object(ManagedProcess, "run", synthetic_process):
            web.run_agent_task(agent, "room", request, number, 0)
            web.run_agent_task(agent, "room", request, number, 0)
        self.assertEqual(len(self.launches), number)
        return self.rows("SELECT * FROM workbench_messages ORDER BY id")[-1]

    def test_disabling_capability_only_affects_future_entries(self):
        for index, agent in enumerate(("grok", "codex")):
            number = 1 + 2 * index
            data = decision(agent, "completed")
            failed = self.dispatch(agent, number, data, incomplete=True)
            self.assertEqual(failed["status"], "failed")
            self.assertNotRegex(failed["content"], "handoff|protocol_version")
            with patch.object(native, "VERIFIED_ENTRIES", frozenset()):
                accepted = self.dispatch(agent, number + 1, data)
            self.assertEqual(accepted["status"], "completed", accepted["content"])
            self.assertEqual(accepted["content"], compatible_receipt(data))
            flag = "--json-schema" if agent == "grok" else "--output-schema"
            self.assertIn(flag, self.launches[-2])
            self.assertNotIn(flag, self.launches[-1])
            self.assertEqual(self.rows("SELECT * FROM workbench_messages ORDER BY id")[number - 1], failed)
        snapshots = [json.loads(r["config_snapshot"]) for r in self.rows(
            "SELECT config_snapshot FROM execution_runs ORDER BY rowid")]
        self.assertEqual([s["entry_output_mode"] for s in snapshots], ["structured", "text"] * 2)
        self.assertEqual(len(self.rows("SELECT * FROM collaboration_entry_results")), 2)
        self.assertEqual(self.rows("SELECT * FROM collab_jobs"), [])

    def test_direct_new_resume_and_conflict_never_replays(self):
        for number, agent in enumerate(("codex", "codex", "grok", "grok"), 1):
            data = decision(agent, "completed")
            message = self.dispatch(agent, number, data)
            self.assertEqual(message["status"], "completed", message["content"])
            self.assertEqual(message["content"], compatible_receipt(data))
        self.assertEqual(len(self.rows("SELECT * FROM collaboration_entry_results")), 4)
        self.assertEqual(self.rows("SELECT * FROM collab_jobs"), [])
        snapshots = [json.loads(r["config_snapshot"]) for r in self.rows(
            "SELECT config_snapshot FROM execution_runs ORDER BY rowid")]
        self.assertEqual([s["launch_mode"] for s in snapshots], ["new", "resume"] * 2)
        self.assertEqual([s["entry_result_source"] for s in snapshots], ["codex_file"] * 2 + ["grok_end"] * 2)
        for snapshot in snapshots:
            self.assertEqual(snapshot["entry_receipt"], "v1_compatible")
            self.assertNotRegex(json.dumps(snapshot), "RAW_PREVIEW|answer_preview|protocol_version")
        for number, agent in enumerate(("codex", "grok"), 5):
            message = self.dispatch(agent, number, decision(agent), bad_identity=True)
            self.assertEqual(message["status"], "failed")
            self.assertNotRegex(message["content"], "RAW_PREVIEW|handoff|protocol_version")
        self.assertEqual(len(self.rows("SELECT * FROM collaboration_entry_results")), 4)
        self.assertEqual(self.rows("SELECT * FROM collab_authorizations"), [])

    def test_wait_reopen_answer_once_without_synthetic_plan_in_receipt(self):
        data = decision("grok", "waiting_user")
        message = self.dispatch("grok", 1, data)
        self.assertEqual(message["status"], "completed", message["content"])
        self.assertNotIn("plan", parse_entry_response(message["content"])[1])
        self.assertNotIn("__clarify_entry__", message["content"])
        web.initialize_workbench_tables()
        answered = decision("grok", "completed")
        answered["plan"]["final_responder_id"] = "grok"
        direct = compatible_receipt(answered)
        invoke = Mock(return_value=InvocationResult("completed", direct, True))
        restored = CollaborationService(self.path, invoke, lambda job: True)
        restored.store.operate("entry-1", "room", "op", "answer", "排队时间")
        restored.drive("entry-1")
        restored.drive("entry-1")
        self.assertEqual(restored.store.snapshot("entry-1")["phase"], "completed")
        invoke.assert_called_once()
        self.assertTrue(invoke.call_args.kwargs["entry_mode"])


class CorrectedTextGuard(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.codex = self.root / "codex.exe"
        self.grok = self.root / "grok.exe"
        self.codex.write_bytes(b"codex-fixture")
        self.grok.write_bytes(b"grok-fixture")
        self.enterContext(patch.object(corrected_text, "CODEX_01790_SHA256", model_selection._digest(self.codex)))
        self.enterContext(patch.object(corrected_text, "GROK_1077_SHA256", model_selection._digest(self.grok)))
        self.enterContext(patch.dict(corrected_text.VERIFIED_BINARIES, grok=model_selection._digest(self.grok)))

    def test_snapshot_guard_uses_default_models_and_exact_images_without_probes(self):
        settings = defaults()
        guard = corrected_text.guard_signature
        with patch.object(ManagedProcess, "run", side_effect=AssertionError("no subprocess in transaction")):
            expected = guard(self.codex, self.grok, settings)
            self.assertRegex(expected, "^[a-f0-9]{64}$")
            settings["agents"]["deepseek-harness"]["model"] = "deepseek-flash"
            self.assertEqual(guard(self.codex, self.grok, settings), expected)
            for agent, field in (("grok", "effort"), ("codex", "model")):
                with patch.dict(settings["agents"][agent], {field: "custom"}):
                    self.assertIsNone(guard(self.codex, self.grok, settings))
            self.assertIsNone(guard(self.codex, None, settings))
            self.assertIsNone(guard(self.codex, self.grok, None))
            self.assertIsNone(guard(self.root / "missing", self.grok, settings))
            self.assertFalse(parallel_policy.verified_binary("codex", self.codex))
            with patch.dict(parallel_policy.VERIFIED_BINARIES, grok="future-r6-only"):
                self.assertIsNone(guard(self.codex, self.grok, settings))
            self.grok.write_bytes(b"different-grok-revision")
            self.assertIsNone(guard(self.codex, self.grok, settings))

    def test_fresh_command_catalog_binary_and_feature_rechecks(self):
        catalog = self.root / "catalog.json"
        catalog.write_bytes(b"fixture-catalog")
        command = str(self.codex)
        opts = dict(policy_dir=self.root, cancelled=lambda: False, model="default", effort="default")
        env = dict(CODEX_HOME="auth-only", OPENAI_API_KEY="secret", NODE_OPTIONS="external-hook",
                   XAI_API_KEY="other-secret", AGENT_DB="fixture")
        self.assertEqual(corrected_text.minimal_environment(env, "codex"),
                         dict(CODEX_HOME="auth-only", OPENAI_API_KEY="secret"))
        self.assertEqual(corrected_text.minimal_environment(env, "grok"), dict(XAI_API_KEY="other-secret"))
        with patch.object(corrected_text, "_probe", return_value="shell_tool stable true") as probe, \
             patch.object(corrected_text, "_restricted_catalog", return_value=catalog), \
             patch.object(corrected_text, "CODEX_01773_CATALOG_SHA256", model_selection._digest(catalog)), \
             patch.object(corrected_text, "_codex_fingerprint", return_value="fixture") as fingerprint:
            with self.assertRaises(RuntimeError):
                corrected_text.prepare_corrected_codex(command, self.root, env, **(opts | dict(effort="high")))
            probe.assert_not_called()
            policy = corrected_text.prepare_corrected_codex(command, self.root, env, **opts)
            self.assertNotIn("OPENAI_API_KEY", probe.call_args.args[3])
            self.assertIn("--disable", policy.args)
            self.assertIn("shell_tool", policy.args)
            args = [command, *policy.args, "exec", *corrected_text.EXEC_FLAGS,
                    "--sandbox", "read-only", "--cd", str(self.root), "--ephemeral",
                    "--json", "--skip-git-repo-check", "--output-last-message", str(self.root / "reply"), "-"]
            policy.check()
            self.assertEqual(len(policy.check_command(args)), 64)
            for token in ("--ignore-user-config", "--ignore-rules", "--no-subagents", "read-only", "--ephemeral"):
                with self.subTest(token=token), self.assertRaises(RuntimeError):
                    policy.check_command([arg for arg in args if arg != token])
            fingerprint.return_value = "changed"
            with self.assertRaises(RuntimeError):
                policy.check()
            catalog.write_bytes(b"changed")
            with self.assertRaisesRegex(RuntimeError, "catalog"):
                policy.check_files()
            self.codex.write_bytes(b"different-codex-revision")
            with self.assertRaisesRegex(RuntimeError, "Codex changed"):
                policy.check_files()
