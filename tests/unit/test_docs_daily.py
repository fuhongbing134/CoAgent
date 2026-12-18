"""Offline checks for the daily workspace. Every source and owner is synthetic."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
import copy
import json
import os
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from workbench.documents.common import DocsError, atomic_json
from workbench.documents.service import DocsService
import test_docs_service as fixtures


class DailyUseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="daily-docs-")
        cls.addClassCleanup(cls.tmp.cleanup)
        cls.root = Path(cls.tmp.name).resolve(strict=True)
        cls.repo = cls.root / "repo"
        cls.repo.mkdir()

        def git(*args):
            env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
            env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
            return subprocess.check_output(["git", *args], cwd=cls.repo, env=env, text=True).strip()

        def commit(files):
            for path, text in files.items():
                target = cls.repo / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, encoding="utf-8")
            git("add", ".")
            git("commit", "-qm", "test data")
            return git("rev-parse", "HEAD")

        git("init", "-q", "-b", "feature/docs")
        git("config", "user.name", "Offline fixture")
        git("config", "user.email", "fixture@localhost")
        cls.guide = "docs/guides/WEB_COLLABORATION_GUIDE.md"
        cls.a = commit({"README.md": "# 控制台", cls.guide: "# 等待期限\n默认等待 180 秒",
                        "extra.md": "自选文档", "docs/drafts/draft.md": "草案", "docs/archive/file.md": "已过期"})
        cls.unrelated = commit({"other.py": "x=2", "docs/drafts/draft.md": "过期资料"})
        git("checkout", "-qb", "main")
        git("rm", "extra.md")
        cls.b = commit({cls.guide: "# 等待期限\n默认等待 300 秒"})
        (cls.repo / cls.guide).write_text("未提交的 999 秒", encoding="utf-8")

    def setUp(self):
        self.data = self.root / str(time.monotonic_ns())
        self.backend = fixtures.FixtureBackend()
        self.startup = {"source_commit": self.a, "branch": "feature/docs"}
        self.service = self.open()

    def open(self, owner="one", allow=False):
        return DocsService(self.repo, self.data, backend=self.backend, workbench_id=owner,
                           startup=self.startup, allow_legacy=allow)

    def tearDown(self):
        self.backend.release.set()
        self.service.close()

    def version_files(self):
        return set((self.data / "catalog" / "snapshots").iterdir())

    def test_only_one_preparation_succeeds_and_no_background_sends(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda _: self.service.prepare(), range(2)))
        self.assertEqual(first, second)
        self.assertEqual(first["scope"], ["README.md", self.guide])
        self.assertEqual(len(first["starters"]), 1)
        self.assertIn("docs/guides/REQ015_ISOLATED_CHECK.md", first["missing_paths"])
        self.assertEqual((first["source_commit"], first["branch"]), (self.a, "feature/docs"))
        self.assertEqual(len(first["conversations"]), 1)
        self.assertEqual(len(self.version_files()), 1)
        self.assertFalse(first["authorized"])
        self.assertFalse(self.backend.calls)
        with self.assertRaisesRegex(DocsError, "另一工作台"):
            self.open()

    def test_preview_no_writes_new_chat_once_and_old_authorization_invalid(self):
        a = self.service.prepare()
        rev = self.service.authorize(True, expected_revision=a["revision"])["revision"]
        original = self.service.path.read_bytes()
        before = self.version_files()
        same = self.service.preview("current", self.unrelated, [], rev)
        self.assertFalse(same["changed"])
        changed = self.service.preview("current", "", [], rev)
        self.assertEqual(changed["modified"], [self.guide])
        self.assertEqual((changed["source_commit"], changed["branch"]), (self.b, "main"))
        self.assertEqual(self.service.path.read_bytes(), original)
        self.assertEqual(self.version_files(), before)
        with self.assertRaisesRegex(DocsError, "待更新"):
            self.service.apply_preview("current", "", [], rev, same["preview_id"])
        self.service.create_conversation(expected_revision=rev)
        with self.assertRaisesRegex(DocsError, "已变化"):
            self.service.create_conversation(expected_revision=rev)
        self.assertEqual(self.version_files(), before)
        next_a = self.service.collection()
        self.assertTrue(next_a["authorized"])
        self.assertEqual(len(next_a["conversations"]), 2)
        with self.assertRaisesRegex(DocsError, "已变化"):
            self.service.apply_preview("current", "", [], rev, changed["preview_id"])
        self.assertFalse(self.backend.calls)

    def test_changed_version_uses_new_grant_and_retains_old_citation_on_reopen(self):
        a = self.service.prepare()
        rev = self.service.authorize(True)["revision"]
        rid = "first"
        self.service.ask("默认等待期限", a["active_conversation_id"], a["active_snapshot"], rid,
                         expected_revision=rev)
        deadline = time.monotonic() + 5
        while self.service.collection()["active_request_id"] and time.monotonic() < deadline:
            time.sleep(.01)
        cite = self.service.request(rid)["citations"][0]["citation_id"]
        rev = self.service.collection()["revision"]
        preview = self.service.preview("current", "", [], rev)
        b = self.service.apply_preview("current", "", [], rev, preview["preview_id"])
        self.assertEqual(len(b["conversations"]), 2)
        self.assertFalse(b["authorized"])
        with self.assertRaisesRegex(DocsError, "尚未授权"):
            self.service.ask("默认等待期限", b["active_conversation_id"], b["active_snapshot"], "second")
        with self.assertRaisesRegex(DocsError, "已变化"):
            self.service.authorize(True, expected_revision=rev)
        self.service.close()
        self.service = self.open()
        self.assertEqual(self.service.prepare()["source_commit"], self.b)
        old = self.service.conversation(a["active_conversation_id"])
        self.assertEqual(old["branch"], "feature/docs")
        self.assertTrue(old["readonly"])
        self.assertIn("180", self.service.citation(cite)["text"])
        self.assertEqual(len(self.backend.calls), 1)
        self.service.authorize(True)
        self.service.ask("默认等待期限", b["active_conversation_id"], b["active_snapshot"], "other")
        deadline = time.monotonic() + 5
        while self.service.collection()["active_request_id"] and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertEqual(self.service.request("other")["status"], "answered")
        self.service.close()
        saved = json.loads(self.service.path.read_text(encoding="utf-8"))
        for fields in ({"request_id": "other"}, {"request_id": "other", "turn_id": "other"}, {}):
            damaged = copy.deepcopy(saved)
            turn = damaged["conversations"][a["active_conversation_id"]]["turns"][0]
            del turn["request_id"]
            turn.update(fields)
            atomic_json(self.service.path, damaged)
            with self.assertRaisesRegex(DocsError, "轮次"):
                self.open()
        damaged = copy.deepcopy(saved)
        # Even consistently altered copies must fail the independent snapshot check.
        turn = damaged["conversations"][a["active_conversation_id"]]["turns"][0]
        for saved_copy in (damaged["requests"][rid], damaged["requests"][rid]["answer"], turn["answer"]):
            saved_copy["citations"][0]["snapshot_id"] = b["active_snapshot"]
        atomic_json(self.service.path, damaged)
        original = self.service.path.read_bytes()
        with self.assertRaisesRegex(DocsError, "历史引用"):
            self.open()
        self.assertEqual(self.service.path.read_bytes(), original)

    def test_legacy_confirmation_backup_explicit_range_change_and_identity(self):
        old = self.service.create_collection(self.a, ["extra.md"], authorize_generation=True)
        legacy = copy.deepcopy(self.service.state)
        self.service.close()
        for key in ("grant", "workbench_id", "revision"):
            del legacy[key]
        legacy["schema_version"] = 1
        for key in ("branch", "updated_at", "mode", "missing_paths"):
            del legacy["collection"][key]
        atomic_json(self.service.path, legacy)
        original = self.service.path.read_bytes()
        with self.assertRaisesRegex(DocsError, "确认归属"):
            self.open()
        self.assertEqual(self.service.path.read_bytes(), original)
        self.service = self.open(allow=True)
        self.assertEqual((self.data / "questions.v1.backup.json").read_bytes(), original)
        rev = self.service.prepare()["revision"]
        self.assertEqual(self.service.collection()["scope"], ["extra.md"])
        with self.assertRaisesRegex(DocsError, "extra.md"):
            self.service.preview("current", "", [], rev)
        args = ("curated", "", [], rev)
        check = self.service.preview(*args)
        self.assertEqual(check["removed"], ["extra.md"])
        self.assertTrue(self.service.collection()["authorized"])
        active = self.service.apply_preview(*args, check["preview_id"])
        self.assertFalse(active["authorized"])
        self.service.close()
        with self.assertRaisesRegex(DocsError, "另一工作台"):
            self.open("two")
        self.service = self.open()
        past = self.service.conversation(old["active_conversation_id"])
        self.assertEqual(past["scope"], ["extra.md"])
        self.assertTrue(past["readonly"])
        self.assertEqual(self.service.collection()["scope"], ["README.md", self.guide])
        self.assertFalse(self.backend.calls)

    def test_no_version_or_invalid_grant_cannot_silently_recover(self):
        self.service.startup = {}
        with self.assertRaisesRegex(DocsError, "启动时版本未知"):
            self.service.prepare()
        self.assertIsNone(self.service.collection()["active_snapshot"])
        self.service.create_collection(self.a, ["README.md"])
        self.service.close()
        bad = json.loads(self.service.path.read_text(encoding="utf-8"))
        bad["authorized"] = True
        atomic_json(self.service.path, bad)
        with self.assertRaisesRegex(DocsError, "许可"):
            self.open()

    def test_unexpected_lock_target_is_rejected_before_open(self):
        with patch("workbench.documents.service.ServiceInstanceLock") as lock:
            lock.return_value.database_path = self.data.parent / "different"
            with self.assertRaisesRegex(DocsError, "资料锁位置"):
                self.open()
            lock.return_value.__enter__.assert_not_called()

    def test_unavailable_generator_cannot_register_a_question(self):
        a = self.service.prepare()
        self.service.authorize(True)
        with patch.object(self.backend, "status", return_value={"available": False}):
            with self.assertRaisesRegex(DocsError, "暂不能生成"):
                self.service.ask("等待期限", a["active_conversation_id"], a["active_snapshot"], "absent")
        self.assertFalse(self.service.state["requests"])
        self.assertFalse(self.backend.calls)

    def test_capacity_and_inflight_scope_change_preserve_old_state(self):
        a = self.service.prepare()
        self.service.authorize(True)
        self.backend.hold = True
        # Windows Git probes can take longer than the fixture's default release timeout.
        wait = self.backend.release.wait
        gate = patch.object(self.backend.release, "wait", lambda timeout: wait(30))
        gate.start()
        self.addCleanup(gate.stop)
        self.service.ask("等待期限", a["active_conversation_id"], a["active_snapshot"], "held")
        self.assertTrue(self.backend.started.wait(5))
        rev = self.service.collection()["revision"]
        args = ("manual", self.b, ["README.md"], rev)
        preview = self.service.preview(*args)
        with self.assertRaisesRegex(DocsError, "更换资料范围"):
            self.service.apply_preview(*args, preview["preview_id"])
        self.backend.release.set()
        self.service.close()
        self.service = self.open()
        self.service.catalog.limits = replace(self.service.limits, max_snapshots=1)
        with self.assertRaisesRegex(DocsError, "上限"):
            self.service.apply_preview(*args, preview["preview_id"])
        self.assertEqual(self.service.collection()["active_snapshot"], a["active_snapshot"])
        self.assertEqual(len(self.backend.calls), 1)
