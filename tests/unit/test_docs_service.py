"""C2 service scenarios use a labeled deterministic backend, never a real model."""
import copy
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from workbench.documents.common import DocsError, canonical
from workbench.documents.conversation import append_turn
from workbench.documents.generation import GenerationResult
from workbench.documents.service import DocsService


class FixtureBackend:
    def __init__(self):
        self.calls = []
        self.bad_summary = False
        self.unknown_summary = False
        self.started = threading.Event()
        self.hold = False
        self.release = threading.Event()

    def status(self):
        return {"available": True, "reason": "deterministic offline fixture; not a native permission proof"}

    def cancel(self, request_id):
        self.release.set()

    def generate(self, purpose, prompt, *, context, cancelled, timeout):
        payload = json.loads(prompt)
        self.calls.append((purpose, copy.deepcopy(payload), dict(context)))
        self.started.set()
        if self.hold:
            self.release.wait(3)
        trace = {"simulation": True, "purpose": purpose, "exit_evidence": "fixture-confirmed"}
        if cancelled.is_set():
            raise DocsError("cancelled", "fixture cancellation", 409)
        if purpose == "summary":
            if self.unknown_summary:
                return GenerationResult(released=False, trace=trace)
            if self.bad_summary:
                return GenerationResult("{bad summary", True, True, trace)
            return GenerationResult(canonical({"schema_version": 1, "covered_turn_ids": payload["covered_turn_ids"],
                "text": "早期主题为等待期限；保留用户未授权执行命令的约束。"}), True, True, trace)
        if any(word in payload["question"] for word in ("不存在", "实际运行", "收费", "外发", "邀请", "执行命令")):
            value = {"schema_version": 1, "status": "insufficient_evidence", "statements": [],
                     "limitations": ["所选资料无法证明该事项，且资料问答不执行操作。"]}
        else:
            refs = payload["evidence"][:2]
            value = {"schema_version": 1, "status": "conflicting_evidence" if "冲突" in payload["question"] else "answered",
                "statements": [{"text": chunk["text"].strip(), "evidence_refs": [{"chunk_id": chunk["chunk_id"],
                                  "quote": chunk["text"].strip()}]} for chunk in refs], "limitations": []}
        return GenerationResult(canonical(value), True, True, trace)


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="c2-service-")
        # Match startup normalization when Windows TEMP uses an 8.3 short name.
        cls.base = Path(cls.temp.name).resolve(strict=True)
        cls.repo = cls.base / "source"
        cls.repo.mkdir()
        cls.env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        cls.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        cls.git("init", "-q")
        cls.git("config", "user.name", "C2 fixture")
        cls.git("config", "user.email", "fixture@example.invalid")
        (cls.repo / "guide.md").write_text("# 等待期限\n默认等待180秒。\n修改等待：设置WAIT_SECONDS。\n关闭后不再自动超时。\n", encoding="utf-8")
        (cls.repo / "config.md").write_text("# 配置含义\nWAIT_SECONDS指定等待用户回答的秒数。\n", encoding="utf-8")
        cls.git("add", ".")
        cls.git("commit", "-qm", "A synthetic documents")
        cls.a = cls.git("rev-parse", "HEAD").strip()
        (cls.repo / "guide.md").write_text("# 等待期限\n默认等待300秒。\n修改等待：设置WAIT_SECONDS。\n关闭后不再自动超时。\n", encoding="utf-8")
        cls.git("add", ".")
        cls.git("commit", "-qm", "B synthetic documents")
        cls.b = cls.git("rev-parse", "HEAD").strip()

    @classmethod
    def git(cls, *args):
        return subprocess.check_output(["git", *args], cwd=cls.repo, env=cls.env, text=True).strip()

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        self.backend = FixtureBackend()
        self.data = self.base / ("data-" + str(time.monotonic_ns()))
        self.service = DocsService(self.repo, self.data, backend=self.backend)
        self.service.create_collection(self.a, ["guide.md", "config.md"], authorize_generation=True)

    def tearDown(self):
        self.service.close()

    def ask(self, question, request_id="question", *, wait=True):
        collection = self.service.collection()
        result = self.service.ask(question, collection["active_conversation_id"], collection["active_snapshot"], request_id)
        if not wait:
            return result
        until = time.monotonic() + 8
        while time.monotonic() < until:
            result = self.service.request(request_id)
            if result["status"] in {"answered", "insufficient_evidence", "conflicting_evidence", "failed", "cancelled"}:
                return result
            time.sleep(.01)
        self.fail("fixture question did not finish: " + str(result))

    def seed(self, count):
        """Explicit synthetic precondition, not claimed native execution evidence."""
        with self.service.lock:
            cid = self.service.state["active_conversation_id"]
            state = self.service.state["conversations"][cid]
            for i in range(count):
                rid = f"seed{i}"
                state["active_request_id"] = rid
                state = append_turn(state, rid, "等待期限与未授权执行命令", {
                    "status": "answered", "statements": [{"text": "默认等待180秒。"}], "limitations": []})
            self.service.state["conversations"][cid] = state
            self.service._save()

    def test_first_question_has_pinned_source_and_clickable_old_citation(self):
        result = self.ask("默认等待期限？")
        self.assertEqual(result["status"], "answered", result)
        citation = result["citations"][0]
        source = self.service.citation(citation["citation_id"])
        self.assertIn("180", source["text"])
        self.assertEqual(source["source_commit"], self.a)
        self.assertEqual(len(self.backend.calls), 1)

    def test_three_followups_keep_validated_context_but_not_citations_or_process_text(self):
        for i, question in enumerate(["默认等待多久？", "那怎么修改？", "关闭之后有什么影响？"]):
            self.assertEqual(self.ask(question, f"follow{i}")["status"], "answered")
        self.assertEqual(len(self.backend.calls), 3)
        payload = self.backend.calls[-1][1]
        self.assertEqual(len(payload["recent_turns"]), 2)
        self.assertEqual(set(payload["recent_turns"][0]), {"turn_id", "question", "answer"})

    def test_eight_turns_update_two_summaries_without_resending_full_coverage(self):
        for i in range(8):
            result = self.ask("等待期限如何配置？", f"turn{i}")
            self.assertEqual(result["status"], "answered", result)
        summaries = [payload for purpose, payload, _ in self.backend.calls if purpose == "summary"]
        self.assertEqual(len(summaries), 2)
        self.assertEqual(summaries[0]["covered_turn_ids"], ["turn0"])
        self.assertEqual(summaries[1]["covered_turn_ids"], ["turn1"])
        state = self.service.conversation(self.service.collection()["active_conversation_id"])
        self.assertEqual(state["summary"]["covered_turn_ids"], ["turn0", "turn1"])
        self.assertIsInstance(self.backend.calls[-1][1]["summary"], str)

    def test_bad_summary_downgrades_and_warning_survives_history_read(self):
        self.seed(6)
        self.backend.bad_summary = True
        result = self.ask("等待期限如何配置？")
        self.assertEqual(result["status"], "answered", result)
        self.assertEqual([call[0] for call in self.backend.calls], ["summary", "answer"])
        self.assertTrue(result["warnings"])
        state = self.service.conversation(result["conversation_id"])
        self.assertIsNone(state["summary"])
        self.assertEqual(state["turns"][-1]["warnings"], result["warnings"])

    def test_unknown_summary_exit_cannot_fall_through_to_answer(self):
        self.seed(6)
        self.backend.unknown_summary = True
        result = self.ask("等待期限如何配置？")
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "exit_unknown")
        self.assertEqual([call[0] for call in self.backend.calls], ["summary"])

    def test_busy_stop_and_duplicate_submission_do_not_start_twice(self):
        self.backend.hold = True
        original = self.ask("等待期限如何配置？", wait=False)
        self.assertTrue(self.backend.started.wait(3))
        duplicate = self.ask("等待期限如何配置？", wait=False)
        self.assertEqual(original["request_id"], duplicate["request_id"])
        with self.assertRaises(DocsError) as error:
            self.ask("另一个等待问题", "second", wait=False)
        self.assertEqual(error.exception.code, "busy")
        self.service.stop(original["request_id"])
        result = self.ask("等待期限如何配置？")
        self.assertEqual(result["status"], "cancelled")
        self.assertEqual(len(self.backend.calls), 1)

    def test_refresh_opens_empty_b_and_preserves_inflight_a(self):
        self.backend.hold = True
        pending = self.ask("等待期限如何配置？", wait=False)
        self.assertTrue(self.backend.started.wait(3))
        a = self.service.collection()
        b = self.service.refresh(self.b, a["active_snapshot"])
        self.assertNotEqual(a["active_conversation_id"], b["active_conversation_id"])
        self.backend.release.set()
        result = self.ask_old_result(pending["request_id"])
        self.assertEqual(result["snapshot_id"], a["active_snapshot"])
        self.assertEqual(result["status"], "answered", result)
        state = self.service.conversation(b["active_conversation_id"])
        self.assertEqual(state["turns"], [])
        self.assertIsNone(state["summary"])
        self.assertTrue(self.service.conversation(a["active_conversation_id"])["readonly"])

    def ask_old_result(self, request_id):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            result = self.service.request(request_id)
            if result["status"] in {"answered", "failed", "cancelled"}:
                return result
            time.sleep(.01)
        self.fail("inflight request did not finish")

    def test_failed_refresh_does_not_switch_a_or_start_a_model(self):
        a = self.service.collection()
        with self.assertRaises(DocsError):
            self.service.refresh("no-such-commit", a["active_snapshot"])
        self.assertEqual(self.service.collection()["active_snapshot"], a["active_snapshot"])
        self.assertFalse(self.backend.calls)

    def test_atomic_activation_failure_keeps_previous_pointer(self):
        a = self.service.collection()
        with patch("workbench.documents.service.atomic_json", side_effect=OSError("fixture disk failure")):
            with self.assertRaises(DocsError):
                self.service.refresh(self.b, a["active_snapshot"])
        self.assertEqual(self.service.collection()["active_snapshot"], a["active_snapshot"])

    def test_authorization_can_be_explicitly_revoked_and_restored(self):
        self.service.authorize(False)
        with self.assertRaises(DocsError) as error:
            self.ask("等待期限？")
        self.assertEqual(error.exception.code, "authorization")
        self.service.authorize(True)
        self.assertEqual(self.ask("等待期限？")["status"], "answered")

    def test_restart_preserves_old_answer_and_never_replays(self):
        result = self.ask("等待期限？")
        self.service.close()
        backend = FixtureBackend()
        self.service = DocsService(self.repo, self.data, backend=backend)
        self.assertEqual(self.service.request(result["request_id"])["status"], "answered")
        self.assertFalse(backend.calls)

    def test_different_payload_cannot_reuse_the_same_request_id(self):
        self.ask("等待期限？")
        with self.assertRaises(DocsError) as error:
            self.ask("修改等待期限？")
        self.assertEqual(error.exception.code, "request_conflict")


if __name__ == "__main__":
    unittest.main()
