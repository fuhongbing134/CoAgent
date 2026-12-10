import json
import unittest
from copy import deepcopy
from dataclasses import replace

from workbench.documents.budgets import Limits
from workbench.documents.common import DocsError, canonical
from workbench.documents.conversation import (
    append_turn, apply_summary, mark_failed, new_conversation, plan_context, validate_summary,
)


def normalized_answer(text="版本A原文说明了等待期限。"):
    return {"schema_version": 1, "status": "answered",
            "statements": [{"text": text, "evidence_refs": [{"chunk_id": "unit-source", "quote": text}]}],
            "limitations": [], "citations": [{"must_not_enter_prompt": "source metadata"}]}


def start(state, request_id):
    state = deepcopy(state)
    state["active_request_id"] = request_id
    return state


def completed(state, request_id, text="版本A原文说明了等待期限。"):
    return append_turn(start(state, request_id), request_id, "问题" + request_id, normalized_answer(text))


def summary_result(plan, text="用户在讨论等待期限；早期约束仅为历史陈述。"):
    return json.dumps({"schema_version": 1, "covered_turn_ids": plan["newly_covered_turn_ids"],
                       "text": text}, ensure_ascii=False)


class ConversationTests(unittest.TestCase):
    def test_empty_context_and_immutable_append(self):
        state = new_conversation("snapshot-a", "scope-a")
        original = deepcopy(state)
        self.assertEqual(plan_context(state)["recent_turns"], [])
        changed = completed(state, "request-one")
        self.assertEqual(state, original)
        context = plan_context(changed)
        self.assertEqual(context["recent_turns"], [
            {"turn_id": "request-one", "question": "问题request-one", "answer": "版本A原文说明了等待期限。"}])
        self.assertNotIn("citations", canonical(context["recent_turns"]))
        self.assertIsNone(changed["active_request_id"])

    def test_seventh_and_eighth_questions_have_exact_incremental_coverage(self):
        state = new_conversation("snapshot-a", "scope-a")
        for number in range(1, 7):
            state = completed(state, "turn-" + str(number))
        state = start(state, "turn-7")
        seventh = plan_context(state)
        self.assertEqual([turn["turn_id"] for turn in seventh["recent_turns"]],
                         ["turn-2", "turn-3", "turn-4", "turn-5", "turn-6"])
        first_plan = seventh["summary_plan"]
        self.assertEqual(first_plan["covered_turn_ids"], ["turn-1"])
        first = validate_summary(summary_result(first_plan), first_plan)
        state = apply_summary(state, first_plan, first, request_id="turn-7")
        state = append_turn(state, "turn-7", "前面的约束是什么？", normalized_answer())
        state = start(state, "turn-8")
        eighth = plan_context(state)
        self.assertEqual([turn["turn_id"] for turn in eighth["recent_turns"]],
                         ["turn-3", "turn-4", "turn-5", "turn-6", "turn-7"])
        second_plan = eighth["summary_plan"]
        self.assertEqual(second_plan["newly_covered_turn_ids"], ["turn-2"])
        self.assertEqual(set(second_plan["prior_summary"]), {"summary_id", "text"})
        second = validate_summary(summary_result(second_plan), second_plan)
        state = apply_summary(state, second_plan, second, request_id="turn-8")
        self.assertEqual(state["summary"]["covered_turn_ids"], ["turn-1", "turn-2"])
        self.assertEqual(state["summary_history"], [first])
        self.assertEqual(len(state["turns"]), 7)

    def test_long_coverage_metadata_never_becomes_the_model_summary_payload(self):
        state = new_conversation("snapshot-a", "scope-a")
        for number in range(80):
            request_id = f"request-{number:025d}"
            state = start(state, request_id)
            plan = plan_context(state)
            if plan["summary_plan"]:
                request = plan["summary_plan"]
                raw = summary_result(request, "仍在讨论资料版本A。")
                self.assertLess(len(raw), Limits().summary_output_chars)
                summary = validate_summary(raw, request)
                state = apply_summary(state, request, summary, request_id=request_id)
            state = append_turn(state, request_id, "继续说明。", normalized_answer("资料事实必须重新检索。"))
        self.assertGreater(len(canonical(state["summary"])), Limits().summary_output_chars)
        context = plan_context(state)
        self.assertEqual(set(context["summary"]), {"summary_id", "text"})
        self.assertNotIn("covered_turn_ids", canonical(context["summary"]))

    def test_length_selection_keeps_a_suffix_of_complete_turns(self):
        state = new_conversation("snapshot-a", "scope-a")
        for number in range(3):
            state = completed(state, f"turn-{number}", "短回答。")
        one = plan_context(state)["recent_turns"][-1:]
        limits = replace(Limits(), history_chars=len(canonical(one)))
        plan = plan_context(start(state, "next"), limits)
        self.assertEqual([item["turn_id"] for item in plan["recent_turns"]], ["turn-2"])
        self.assertEqual(plan["summary_plan"]["newly_covered_turn_ids"], ["turn-0", "turn-1"])
        self.assertTrue(plan["warnings"])

    def test_over_budget_compaction_is_not_truncated_or_repeated(self):
        state = completed(new_conversation("snapshot-a", "scope-a"), "long", "长" * 600)
        limits = replace(Limits(), history_chars=20, summary_input_chars=120,
                         summary_output_chars=60)
        plan = plan_context(start(state, "next"), limits)
        self.assertEqual(plan["recent_turns"], [])
        self.assertIsNone(plan["summary_plan"])
        self.assertIsNone(plan["summary"])
        self.assertTrue(any("summary_input_limit" in warning for warning in plan["warnings"]))
        self.assertEqual(len(state["turns"]), 1)

    def test_failure_and_cancelled_records_are_not_memory(self):
        state = completed(new_conversation("snapshot-a", "scope-a"), "good")
        state = mark_failed(start(state, "bad"), "bad", "failed", question="这次失败。")
        state = mark_failed(start(state, "stop"), "stop", "cancelled", question="这次停止。")
        self.assertEqual(len(state["turns"]), 3)
        self.assertEqual([item["turn_id"] for item in plan_context(state)["recent_turns"]], ["good"])
        self.assertIsNone(state["active_request_id"])

    def test_summary_compare_and_swap_rejects_cancel_refresh_and_newer_revision(self):
        state = new_conversation("snapshot-a", "scope-a")
        for number in range(6):
            state = completed(state, f"turn-{number}")
        state = start(state, "next")
        plan = plan_context(state)["summary_plan"]
        summary = validate_summary(summary_result(plan), plan)
        variants = []
        newer = deepcopy(state)
        newer["revision"] += 1
        variants.append(newer)
        readonly = deepcopy(state)
        readonly["readonly"] = True
        variants.append(readonly)
        cancelled = mark_failed(state, "next", "cancelled")
        variants.append(cancelled)
        replaced = deepcopy(state)
        replaced["active_request_id"] = "different"
        variants.append(replaced)
        for variant in variants:
            before = deepcopy(variant)
            with self.subTest(state=variant["active_request_id"]), self.assertRaises(DocsError):
                apply_summary(variant, plan, summary, request_id="next")
            self.assertEqual(variant, before)
        self.assertIsNone(state["summary"])

    def test_invalid_summary_never_advances_coverage(self):
        state = new_conversation("snapshot-a", "scope-a")
        for number in range(6):
            state = completed(state, f"turn-{number}")
        plan = plan_context(start(state, "next"))["summary_plan"]
        wrong = {"schema_version": 1, "covered_turn_ids": ["wrong"], "text": "概括。"}
        bad = [json.dumps(wrong), '{"schema_version":1,"schema_version":1}',
               '{"schema_version":1,"covered_turn_ids":["turn-0"],"text":"a","text":"b"}',
               summary_result(plan, "长" * Limits().summary_output_chars)]
        extra = json.loads(summary_result(plan))
        extra["execute"] = "not allowed"
        bad.append(json.dumps(extra))
        for raw in bad:
            with self.subTest(raw=raw[:60]), self.assertRaises(DocsError):
                validate_summary(raw, plan)
        self.assertIsNone(state["summary"])

    def test_new_version_is_empty_and_only_admitted_old_question_may_finish_readonly(self):
        old = start(new_conversation("snapshot-a", "scope-a"), "in-flight")
        old["readonly"] = True
        with self.assertRaises(DocsError):
            append_turn(old, "in-flight", "旧问题。", normalized_answer())
        old = append_turn(old, "in-flight", "旧问题。", normalized_answer(), allow_readonly=True)
        new = new_conversation("snapshot-b", "scope-a")
        self.assertEqual(new["turns"], [])
        self.assertIsNone(new["summary"])
        self.assertNotEqual(old["conversation_id"], new["conversation_id"])
        with self.assertRaises(DocsError):
            append_turn(old, "in-flight", "迟到重复结果。", normalized_answer(), allow_readonly=True)

    def test_persisted_cross_version_and_incomplete_records_fail_closed(self):
        state = completed(new_conversation("snapshot-a", "scope-a"), "first")
        state["turns"][0]["snapshot_id"] = "snapshot-b"
        with self.assertRaises(DocsError):
            plan_context(state)
        state = completed(new_conversation("snapshot-a", "scope-a"), "first")
        state["turns"][0]["answer"]["status"] = []
        with self.assertRaises(DocsError):
            plan_context(state)


if __name__ == "__main__":
    unittest.main()
