"""Stage 2 real module/process tests; no replacement runners or mock responses."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from workbench.adapters.grok_adapter import requested_recipients
from workbench.collaboration.collaboration_entry import entry_prompt, parse_entry_response, route_message
from tests.unit.test_collaboration_foundation import payload


class EntryTests(unittest.TestCase):
    def _live_codex_entry(self, request):
        configured = os.environ.get("CODEX_CLI") or shutil.which("codex")
        if not configured:
            candidates = list((Path(os.environ.get("LOCALAPPDATA", "")) / "OpenAI/Codex/bin").glob("*/codex.exe"))
            configured = str(max(candidates, key=lambda p: p.stat().st_mtime)) if candidates else None
        self.assertTrue(configured, "Codex CLI unavailable")
        with tempfile.TemporaryDirectory() as directory:
            answer = Path(directory) / "answer.txt"
            try:
                result = subprocess.run([configured, "exec", "--sandbox", "read-only", "--skip-git-repo-check",
                    "--cd", str(Path(__file__).resolve().parents[2]), "--output-last-message", str(answer),
                    entry_prompt(request)], stdin=subprocess.DEVNULL, capture_output=True, timeout=180)
            except subprocess.TimeoutExpired:
                raise self.failureException("Codex CLI timed out after 180s") from None
            self.assertEqual(result.returncode, 0, "Codex CLI failed before entry validation")
            self.assertTrue(answer.is_file(), "Codex CLI produced no final response file")
            try:
                _, item = parse_entry_response(answer.read_text(encoding="utf-8"))
            except ValueError as exc:
                raise self.failureException(f"Codex entry protocol rejected ({type(exc).__name__})") from None
            return item

    @staticmethod
    def _entry_summary(item):
        return (f"status={item['status']}, plan={'present' if 'plan' in item else 'absent'}, "
                f"questions={len(item['questions'])}, tasks={len(item.get('plan', {}).get('tasks', []))}")

    def _assert_codex_plan(self, item):
        summary = self._entry_summary(item)
        self.assertEqual(item["status"], "continue_work", summary)
        self.assertTrue("plan" in item, summary)
        plan = item["plan"]
        self.assertEqual(plan["owner_id"], "codex", summary)
        self.assertEqual(plan["final_responder_id"], "deepseek-harness", summary)
        self.assertEqual({t["agent_id"] for t in plan["tasks"]}, {"codex"}, summary)

    @unittest.skipUnless(os.environ.get("RUN_LIVE_AGENT_TESTS") == "1", "explicit live CLI opt-in required")
    def test_live_codex_semantic_plan(self):
        item = self._live_codex_entry(
            "@DeepSeek Harness 最终由你汇总；@Codex 负责调研报告。"
            "主题是比较两种排队方案，唯一资料为本消息中的数据，方案甲平均等待 12 分钟，方案乙平均等待 8 分钟。"
            "请安排 Codex 根据这两项数据计算差值并写一段对比说明，交给 DeepSeek Harness 做最终汇总。"
            "入口现在仅规划，执行阶段由工作台另行安排，不进行调研或修改文件，不使用工具。")
        self._assert_codex_plan(item)

    @unittest.skipUnless(os.environ.get("RUN_LIVE_AGENT_TESTS") == "1", "explicit live CLI opt-in required")
    def test_live_codex_missing_topic_requires_clarification(self):
        item = self._live_codex_entry(
            "我需要一份调研报告，主题必须由我本人选定。请先问我选择「排队时间」还是「错误率」，"
            "提问时列出这两个候选词。等我答复后才能确定分工和安排任务。"
            "现在没有可以独立开展的工作，不要替我选择，不使用工具，不修改文件。")
        summary = self._entry_summary(item)
        self.assertEqual(item["status"], "waiting_user", summary)
        self.assertFalse("plan" in item, summary)
        questions = " ".join(item["questions"])
        self.assertTrue("排队时间" in questions and "错误率" in questions, summary)

    def test_missing_plan_diagnostic_distinguishes_waiting_and_blocked(self):
        for status in ("waiting_user", "blocked"):
            with self.subTest(status=status):
                item = payload()
                item.pop("plan")
                item["status"] = status
                item["questions"] = ["Choose a topic?"] if status == "waiting_user" else []
                if status == "blocked":
                    item["blocked_reason"] = "No access"
                text = "```agent-collaboration\n" + json.dumps(item) + "\n```"
                _, parsed = parse_entry_response(text)
                with self.assertRaisesRegex(AssertionError, f"status={status}, plan=absent"):
                    self._assert_codex_plan(parsed)

    def test_whole_message_routes_in_child_process(self):
        message = "@Codex 调研，@DeepSeek Harness 最终汇总"
        result = subprocess.run([sys.executable, "-X", "utf8", "-c",
            "import json,sys; from workbench.collaboration.collaboration_entry import route_message; "
            "s=sys.stdin.read(); ids,_=route_message(s); "
            "print(json.dumps((ids,{i:s for i in ids})))"],
            input=message, encoding="utf-8", errors="replace", capture_output=True,
            cwd=Path(__file__).resolve().parents[2], timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        recipients, prompts = json.loads(result.stdout)
        self.assertEqual(recipients, ["codex"])
        self.assertEqual(prompts["codex"], message)

    def test_routing_boundaries(self):
        self.assertEqual(route_message("@DeepSeek Harness 汇总，@Codex 调研"), (["deepseek-harness"], True))
        for text in ("hello", "`@Codex`", "```\n@Codex\n```", r"\@Codex", "mail@codex.com", "https://host/@Codex", "@all @Codex"):
            with self.subTest(text=text):
                self.assertEqual(route_message(text), (["codex", "deepseek-harness", "grok"], False))

    def test_shared_recipient_contract(self):
        path = Path(__file__).resolve().parents[1] / "fixtures" / "shared_recipients.json"
        cases = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(len(cases["acceptance"]), 14)
        for text, expected in cases["acceptance"] + cases["boundaries"]:
            with self.subTest(text=text):
                targets, directed = route_message(text)
                self.assertEqual((targets, directed), (expected, len(expected) == 1))
                self.assertEqual(requested_recipients(targets, expected, directed), expected)
                if directed:
                    with self.assertRaises(ValueError):
                        requested_recipients(targets, ["codex", "deepseek-harness", "grok"], directed)
                else:
                    offline = ["codex", "deepseek-harness"]
                    self.assertEqual(requested_recipients(targets, offline, directed), offline)

    def test_prompt_retains_request_and_contract(self):
        text = "@Codex 查成本，@DeepSeek 查性能"
        prompt = entry_prompt(text)
        self.assertTrue(prompt.endswith(text))
        self.assertIn("agent-collaboration", prompt)
        self.assertIn("continue_work", prompt)

    def test_choice_wait_example_is_accepted_without_business_tasks(self):
        prompt = entry_prompt("Choose A or B")
        example = prompt.split("无业务任务、仅等待用户选择的示例（省略 plan）：\n", 1)[1].splitlines()[0]
        item = json.loads(example)
        self.assertEqual(item["status"], "waiting_user")
        self.assertTrue(item["questions"])
        self.assertNotIn("plan", item)
        text = "```agent-collaboration\n" + example + "\n```"
        for role in ("entry", "owner"):
            self.assertEqual(parse_entry_response(text, role=role)[1], item)

    def test_waiting_empty_plan_diagnostic_and_execution_boundary(self):
        item = payload()
        item["status"] = "waiting_user"
        item["questions"] = ["Choose A or B"]
        item["plan"]["tasks"] = []
        def envelope():
            return "```agent-collaboration\n" + json.dumps(item) + "\n```"
        with self.assertRaisesRegex(ValueError, "must omit plan; do not invent tasks"):
            parse_entry_response(envelope(), role="entry")
        self.assertEqual(parse_entry_response(envelope(), role="owner")[1], item)
        item["questions"] = []
        item["status"] = "completed"
        self.assertEqual(parse_entry_response(envelope())[1]["plan"]["tasks"], [])
        item["status"] = "continue_work"
        with self.assertRaisesRegex(ValueError, "nonempty list"):
            parse_entry_response(envelope())

    def test_complete_prompt_examples_match_strict_protocol_and_roles(self):
        examples = re.findall(r"```agent-collaboration\n.*?\n```\n@[^\n]+", entry_prompt("Read-only request"), re.S)
        self.assertEqual(len(examples), 3)
        single = parse_entry_response(examples[0])[1]
        self.assertEqual(single["plan"]["owner_id"], "codex")
        self.assertEqual(single["plan"]["final_responder_id"], "grok")
        self.assertEqual([t["agent_id"] for t in single["plan"]["tasks"]], ["deepseek-harness"])
        self.assertEqual(examples[0].splitlines()[-1], "@DeepSeek Harness")
        multiple = parse_entry_response(examples[1])[1]
        self.assertEqual([t["agent_id"] for t in multiple["plan"]["tasks"]], ["deepseek-harness", "grok"])
        self.assertEqual(examples[1].splitlines()[-1], "@DeepSeek Harness @Grok")
        for role in ("entry", "owner"):
            mixed = parse_entry_response(examples[2], role=role)[1]
            self.assertEqual(mixed["status"], "request_collaboration")
            self.assertEqual([t["agent_id"] for t in mixed["plan"]["tasks"]], ["codex", "grok"])
            self.assertEqual(examples[2].splitlines()[-1], "@Grok")
        with self.assertRaisesRegex(ValueError, "single line"):
            parse_entry_response(examples[1].replace("@DeepSeek Harness @Grok", "@DeepSeek Harness\n@Grok"))

    def test_protocol_envelope(self):
        item = payload()
        item["status"] = "continue_work"
        text = "Readable answer\n```agent-collaboration\n" + json.dumps(item) + "\n```"
        readable, parsed = parse_entry_response(text)
        self.assertEqual(readable, "Readable answer")
        self.assertEqual(parsed, item)
        for bad in ("no protocol", text + "\ntrailing prose", text + "\n@Codex", text + "\n" + text):
            with self.subTest(text=bad), self.assertRaises(ValueError):
                parse_entry_response(bad)

    def test_invitation_and_questions(self):
        item = payload()
        item["status"] = "request_collaboration"
        text = "Plan\n```agent-collaboration\n" + json.dumps(item) + "\n```\n@DeepSeek Harness"
        self.assertEqual(parse_entry_response(text)[1]["status"], "request_collaboration")
        item.pop("plan")
        item["status"] = "waiting_user"
        item["questions"] = ["Who should summarize?"]
        text = "Question\n```agent-collaboration\n" + json.dumps(item) + "\n```"
        self.assertNotIn("plan", parse_entry_response(text)[1])

    def test_owner_delta_can_invite_agents_assigned_in_saved_plan(self):
        item = payload()
        item["status"] = "request_collaboration"
        item["plan"]["tasks"] = [dict(task_id="new", agent_id="grok", instruction="Inspect")]
        text = "Plan\r\n```agent-collaboration\r\n" + json.dumps(item) + "\r\n```\r\n"
        tail = "@DeepSeek Harness @Grok"
        self.assertEqual(parse_entry_response(text + tail, role="owner")[1]["plan"]["tasks"][0]["task_id"], "new")
        with self.assertRaisesRegex(ValueError, "assigned task"):
            parse_entry_response(text + tail)
        with self.assertRaisesRegex(ValueError, "single line"):
            parse_entry_response(text + "@DeepSeek Harness\r\n@Grok", role="owner")

    def test_diagnostic_names_invalid_field(self):
        item = payload()
        item["status"] = "continue_work"
        item["handoff"]["evidence"] = []
        text = "```agent-collaboration\n" + json.dumps(item) + "\n```"
        with self.assertRaisesRegex(ValueError, r"handoff\.evidence must be nonempty text"):
            parse_entry_response(text)


if __name__ == "__main__":
    unittest.main()
