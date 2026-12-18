"""REQ-012 R20/R21. Real repository guides, temporary Git and an offline backend."""
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import test_docs_service as fixtures
from test_docs_answers import answer, evidence
from test_docs_retrieval import snapshot
from workbench.documents.answers import validate_answer
from workbench.documents.budgets import Limits
from workbench.documents.common import DocsError, canonical, digest
from workbench.documents.curated import DEFAULT_PATHS, question_purpose, starters
from workbench.documents.retrieval import retrieve
from workbench.documents.service import DocsService


WAIT = "docs/guides/WEB_COLLABORATION_GUIDE.md"
API = "docs/guides/REQ015_ISOLATED_CHECK.md"
PROGRESS = "docs/guides/AGENT_PROGRESS_DISPLAY.md"
REQUIREMENT = "docs/requirements/EXAMPLE_REQUIREMENTS.md"
ARCH = "docs/architecture/ARCHITECTURE.md"
QUESTIONS = [
    "用户回答等待时长默认是多少，怎么改成 300 秒？",
    "如何保存和更换 DeepSeek API 密钥？",
    "短任务为什么看不到过程输出？",
]


class CuratedTests(unittest.TestCase):
    def test_starters_only_for_present_guides(self):
        self.assertEqual(len(set(DEFAULT_PATHS)), 25)
        self.assertEqual(starters(DEFAULT_PATHS), QUESTIONS)
        self.assertEqual(starters([PROGRESS, WAIT]), [QUESTIONS[0], QUESTIONS[2]])
        self.assertEqual(starters([REQUIREMENT, "other/" + API]), [])
        self.assertEqual(starters([]), [])

    def test_real_sections_reach_offline_model_without_changing_identity(self):
        environment = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        with patch.dict(os.environ, environment, clear=True):
            fixtures.ServiceTests.setUpClass()
        self.addCleanup(fixtures.ServiceTests.tearDownClass)
        helper = fixtures.ServiceTests()
        helper.git("config", "core.longpaths", "true")
        root = Path(__file__).resolve().parents[2]
        for path in DEFAULT_PATHS:
            target = helper.repo / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes((root / path).read_bytes())
        helper.git("add", ".")
        helper.git("commit", "-qm", "Curated guide fixture")
        helper.backend = fixtures.FixtureBackend()
        helper.service = DocsService(helper.repo, helper.base / "daily", backend=helper.backend)
        self.addCleanup(helper.service.close)
        helper.service.create_collection(helper.git("rev-parse", "HEAD"), list(DEFAULT_PATHS),
                                         authorize_generation=True)
        self.assertEqual(helper.service.collection()["starters"], QUESTIONS)
        checks = [(QUESTIONS[0], WAIT, "AGENT_A4_WAIT_SECONDS"),
                  (QUESTIONS[1], API, "更换已保存的密钥并连接"),
                  (QUESTIONS[2], PROGRESS, "短任务可能赶不上页面轮询"),
                  ("为什么看不到 Agent 的过程文字？", PROGRESS, "上游没有输出时显示等待")]
        for number, (question, path, text) in enumerate(checks):
            with self.subTest(question=question):
                result = helper.ask(question, "guide-" + str(number))
                self.assertEqual(result["status"], "answered", result)
                call, payload, _ = helper.backend.calls[number]
                self.assertEqual((call, payload["question_purpose"]), ("answer", "usage"))
                self.assertLessEqual(len(payload["evidence"]), 6)
                chunk = payload["evidence"][0]
                self.assertEqual((chunk["path"], chunk["source_role"]), (path, "usage"))
                self.assertIn(text, chunk["text"])
                original = {key: val for key, val in chunk.items() if key not in {"chunk_id", "source_role"}}
                self.assertEqual(chunk["chunk_id"], digest(original))
                self.assertEqual(result["citations"][0]["chunk_id"], chunk["chunk_id"])
        self.assertEqual(len(helper.backend.calls), 4)

    def test_one_topical_passage_before_truncation_and_other_evidence_retained(self):
        source = snapshot({WAIT: "# 配置\n密钥存放规则。\n## 变更历史\n密钥配置。\n",
                           REQUIREMENT: "# 密钥配置\n密钥存放目标。\n",
                           ARCH: "# 说明\n密钥存放组件。\n"})
        for question, expected in (("如何配置密钥？", WAIT), ("密钥架构", ARCH), ("密钥需求", REQUIREMENT)):
            with self.subTest(question=question):
                picked = retrieve(source, question, limits=replace(Limits(), evidence_chunks=1))
                self.assertEqual([chunk["path"] for chunk in picked], [expected])
                self.assertNotIn("变更历史", picked[0]["section"])
                self.assertEqual({chunk["path"] for chunk in retrieve(source, question)}, {WAIT, REQUIREMENT, ARCH})

    def test_generic_history_title_and_context_cannot_displace_specific_hit(self):
        for content in ("# 说明\n如何配置\n", "# 密钥\n如何配置\n", "# 演练\n密钥\n",
                        "# 变更历史\n密钥\n", "# 旧主题\n旧主题\n"):
            source = snapshot({WAIT: content, REQUIREMENT: "# 如何配置密钥\n密钥说明。\n"})
            picked = retrieve(source, "如何配置密钥", context_terms=("旧主题",))
            self.assertEqual(picked[0]["path"], REQUIREMENT)

    def test_usage_guard_checks_cited_sources_after_validation(self):
        docs = [dict(evidence(), path=REQUIREMENT), dict(evidence(), path=WAIT, chunk_id="unused")]
        for question in ("如何启用？", "这个需求上线了吗？", "这个需求有没有上线？"):
            result = validate_answer(canonical(answer()), docs, "snapshot-a", purpose=question_purpose(question))
            self.assertEqual(result["status"], "insufficient_evidence")
            self.assertIn("上线", result["limitations"][0])
            self.assertEqual(result["statements"], [])
        result = validate_answer(canonical(answer()), docs, "snapshot-a", purpose=question_purpose("需求写了什么？"))
        self.assertEqual(result["status"], "answered")
        with self.assertRaises(DocsError):
            validate_answer(canonical(answer("杜撰引文")), docs, "snapshot-a", purpose="usage")

    def test_live_state_cannot_be_proven_and_conflicts_are_not_silenced(self):
        raw = canonical(answer())
        docs = [dict(evidence(), path=WAIT)]
        for question in ("我这台电脑实际启用的是多少秒？", "本机回答时长是多少？", "当前实际运行配置是什么？"):
            result = validate_answer(raw, docs, "snapshot-a", purpose=question_purpose(question))
            self.assertEqual(result["status"], "insufficient_evidence")
        self.assertEqual(question_purpose("本机如何设置等待时长？"), "usage")
        conflicting = answer(status="conflicting_evidence")
        conflicting["statements"][0]["evidence_refs"].append({"chunk_id": "other", "quote": "默认300秒。"})
        docs = [dict(evidence(), path=REQUIREMENT), dict(evidence("默认300秒。"), path="docs/drafts/test.md",
                                                      chunk_id="other", end_line=12)]
        result = validate_answer(canonical(conflicting), docs, "snapshot-a", purpose="usage")
        self.assertEqual((result["status"], len(result["citations"])), ("conflicting_evidence", 2))
