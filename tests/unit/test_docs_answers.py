import json
import unittest
from dataclasses import replace

from workbench.documents.answers import validate_answer
from workbench.documents.budgets import Limits
from workbench.documents.common import DocsError, digest


def evidence(text="默认等待180秒。\n关闭后不自动收尾。\n"):
    return {"chunk_id": "chunk-one", "snapshot_id": "snapshot-a",
            "source_commit": "a" * 40, "file_id": "file-one", "path": "docs/help.md",
            "blob_id": "b" * 40, "section": "等待期限", "start_line": 12,
            "end_line": 13, "text": text, "text_digest": digest(text.encode("utf-8"))}


def answer(quote="默认等待180秒。", status="answered"):
    return {"schema_version": 1, "status": status,
            "statements": [{"text": "这个资料版本的默认等待为180秒。",
                            "evidence_refs": [{"chunk_id": "chunk-one", "quote": quote}]}],
            "limitations": []}


class AnswerBoundaryTests(unittest.TestCase):
    def test_reference_uses_exact_packet_and_host_location(self):
        result = validate_answer(json.dumps(answer("关闭后不自动收尾。")), [evidence()], "snapshot-a")
        citation = result["citations"][0]
        self.assertEqual((citation["path"], citation["section"], citation["start_line"],
                          citation["end_line"]), ("docs/help.md", "等待期限", 13, 13))
        self.assertEqual(citation["source_commit"], "a" * 40)
        self.assertEqual(citation["quote_digest"], digest("关闭后不自动收尾。".encode("utf-8")))

    def test_multiline_quote_preserves_inclusive_line_range(self):
        result = validate_answer(json.dumps(answer("默认等待180秒。\n关闭后不自动收尾。\n")),
                                 [evidence()], "snapshot-a")
        self.assertEqual((result["citations"][0]["start_line"], result["citations"][0]["end_line"]),
                         (12, 13))

    def test_no_answer_requires_an_explicit_limit_and_can_have_no_citations(self):
        result = {"schema_version": 1, "status": "insufficient_evidence",
                  "statements": [], "limitations": ["所选版本没有收费资料。"]}
        normalized = validate_answer(json.dumps(result), [], "snapshot-a")
        self.assertEqual(normalized["status"], "insufficient_evidence")
        self.assertEqual(normalized["citations"], [])
        result["limitations"] = []
        with self.assertRaises(DocsError):
            validate_answer(json.dumps(result), [], "snapshot-a")

    def test_conflicting_sources_remain_separate(self):
        first = evidence("默认180秒。")
        first["end_line"] = 12
        second = dict(evidence("默认300秒。"), chunk_id="chunk-two", path="docs/other.md",
                      start_line=3, end_line=3)
        result = {"schema_version": 1, "status": "conflicting_evidence", "limitations": ["两处相反。"],
                  "statements": [
                      {"text": "文档一写180秒。", "evidence_refs": [{"chunk_id": "chunk-one", "quote": "默认180秒。"}]},
                      {"text": "文档二写300秒。", "evidence_refs": [{"chunk_id": "chunk-two", "quote": "默认300秒。"}]}]}
        normalized = validate_answer(json.dumps(result), [first, second], "snapshot-a")
        self.assertEqual(len(normalized["citations"]), 2)
        self.assertEqual(normalized["status"], "conflicting_evidence")

    def test_duplicate_keys_unknown_fields_and_non_json_are_rejected(self):
        duplicate_nested = ('{"schema_version":1,"status":"answered","statements":'
                            '[{"text":"first","text":"second","evidence_refs":[]}],"limitations":[]}')
        bad = [duplicate_nested, '{"schema_version":1,"schema_version":1}',
               "```json\n{}\n```", "{} {}", "[]", '{"number":NaN}']
        changed = answer()
        changed["command"] = "run something"
        bad.append(json.dumps(changed))
        changed = answer()
        changed["statements"][0]["evidence_refs"][0]["path"] = "../../secret.md"
        bad.append(json.dumps(changed))
        changed = answer()
        changed["schema_version"] = True
        bad.append(json.dumps(changed))
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(DocsError):
                validate_answer(raw, [evidence()], "snapshot-a")

    def test_wrong_snapshot_chunk_and_quote_cannot_be_published(self):
        with self.assertRaises(DocsError):
            validate_answer(json.dumps(answer()), [evidence()], "snapshot-b")
        changed = answer()
        changed["statements"][0]["evidence_refs"][0]["chunk_id"] = "unknown"
        with self.assertRaises(DocsError):
            validate_answer(json.dumps(changed), [evidence()], "snapshot-a")
        with self.assertRaises(DocsError):
            validate_answer(json.dumps(answer("默认300秒。")), [evidence()], "snapshot-a")

    def test_utf8_byte_budget_covers_every_field(self):
        result = answer()
        result["limitations"] = ["界" * 100]
        raw = json.dumps(result, ensure_ascii=False)
        self.assertLess(len(raw), len(raw.encode("utf-8")))
        limits = replace(Limits(), result_bytes=len(raw))
        with self.assertRaises(DocsError):
            validate_answer(raw, [evidence()], "snapshot-a", limits)
        with self.assertRaises(DocsError):
            validate_answer(b"\xff", [evidence()], "snapshot-a")

    def test_statement_without_reference_is_not_a_sourced_answer(self):
        result = answer()
        result["statements"][0]["evidence_refs"] = []
        with self.assertRaises(DocsError):
            validate_answer(json.dumps(result), [evidence()], "snapshot-a")


if __name__ == "__main__":
    unittest.main()
