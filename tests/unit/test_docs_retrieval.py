"""C2 complete-line chunks and deterministic lexical evidence packs."""
from dataclasses import replace
import unittest

from workbench.documents.budgets import Limits
from workbench.documents.common import DocsError, digest
from workbench.documents.retrieval import build_chunks, retrieve


def snapshot(documents):
    return {"manifest": {"snapshot_id": "a" * 64, "source_commit": "b" * 40},
            "files": [{"file_id": digest(path), "path": path, "blob_id": "c" * 40,
                       "text": text} for path, text in documents.items()]}


class RetrievalTests(unittest.TestCase):
    def test_chinese_and_english_terms_find_multiple_frozen_sources(self):
        source = snapshot({"config.md": "# AGENT_WAIT_SECONDS\n配置名称为AGENT_WAIT_SECONDS。\n",
                           "guide.md": "# 等待期限\n默认等待180秒。可以修改AGENT_WAIT_SECONDS。\n",
                           "other.md": "# 无关\n数据库备份。\n"})
        result = retrieve(source, "默认等待期限的参数AGENT_WAIT_SECONDS是什么？")
        self.assertEqual({chunk["path"] for chunk in result}, {"config.md", "guide.md"})
        self.assertEqual(result, retrieve(source, "默认等待期限的参数AGENT_WAIT_SECONDS是什么？"))
        self.assertTrue(all(item["snapshot_id"] == "a" * 64 for item in result))

    def test_complete_lines_and_sections_ignore_headings_inside_code_fences(self):
        text = "# 总览\n说明\n## 参数\n```python\n# not a section\nx = 1\n```\n默认等待180秒。\n"
        source = snapshot({"guide.md": text})
        chunks = build_chunks(source, replace(Limits(), chunk_chars=34, overlap_chars=8))
        original = text.split("\n")
        for chunk in chunks:
            self.assertEqual(chunk["text"], "\n".join(original[chunk["start_line"] - 1:chunk["end_line"]]))
            self.assertEqual(chunk["text_digest"], digest(chunk["text"].encode("utf-8")))
            self.assertNotIn("not a section", chunk["section"])
        self.assertTrue(any(item["section"] == "总览 / 参数" for item in chunks))

    def test_single_long_line_is_never_cut_into_false_line_ranges(self):
        text = "# 参数\n" + "等待" * 500 + "\n"
        source = snapshot({"guide.md": text})
        chunks = build_chunks(source)
        long = next(item for item in chunks if len(item["text"]) > 600)
        self.assertEqual((long["start_line"], long["end_line"]), (2, 2))
        self.assertEqual(retrieve(source, "等待", limits=replace(Limits(), evidence_chars=20)), [])

    def test_context_cannot_outweigh_a_direct_question_hit(self):
        source = snapshot({"old.md": "# old topic alpha beta gamma delta epsilon\nold topic\n",
                           "now.md": "# Current\nneedle value\n"})
        result = retrieve(source, "needle", context_terms=("old topic alpha beta gamma delta epsilon",),
                          limits=replace(Limits(), evidence_chunks=1))
        self.assertEqual(result[0]["path"], "now.md")

    def test_followup_context_and_pack_budgets_are_bounded(self):
        source = snapshot({f"{number}.md": f"# 等待参数{number}\n等待期限说明{number}。\n" for number in range(12)})
        result = retrieve(source, "那怎么改？", context_terms=("等待期限",))
        self.assertGreater(len(result), 0)
        self.assertLessEqual(len(result), 6)
        self.assertLessEqual(sum(len(item["text"]) for item in result), 8000)
        with self.assertRaises(DocsError):
            retrieve(source, "问题", context_terms=("x" * 14001,))
        with self.assertRaises(DocsError):
            retrieve(source, "x" * 2001)

    def test_missing_words_do_not_get_unrelated_sources_or_live_fallback(self):
        source = snapshot({"guide.md": "# 等待\n默认期限。\n"})
        self.assertEqual(retrieve(source, "unpublished_cost_metric"), [])
        self.assertEqual(build_chunks(snapshot({"empty.md": "\n\n"})), [])


if __name__ == "__main__":
    unittest.main()
