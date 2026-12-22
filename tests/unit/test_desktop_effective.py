"""REQ-019 A4. In-memory startup and service snapshots only."""
from dataclasses import replace
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from workbench.desktop.controller import Controller
from workbench.desktop.profile import Profile, StartupOptions
from workbench.desktop.settings import Delivery, Features
from workbench.desktop.setup import effective_rows


class EffectiveSettingsTests(unittest.TestCase):
    def setUp(self):
        profile = Profile(r"C:\project", r"C:\original.db", 8765, r"C:\python.exe",
                          (1, 1), (1, 2), "a" * 64, StartupOptions(), history=(r"C:\history", 1, 3))
        self.owner = Controller(profile)
        self.owner.docs_enabled = self.owner.api_enabled = True

    def test_legacy_uses_running_values_without_environment_or_private_candidates(self):
        owner = self.owner
        owner.pending_profile = replace(owner.profile, port=9000, options=StartupOptions(wait_seconds=300))
        owner.candidates = {"codex": r"C:\private\codex.exe"}
        with patch.dict(os.environ, AGENT_DOCS_SOURCE_ROOT=r"C:\private", AGENT_TEXT_CHAT="0",
                        GROK_CLI="private-token", GH_TOKEN="private-token"):
            rows = effective_rows(owner)
        self.assertIn(("日常启动", "本机端口", "8765"), rows)
        self.assertIn(("日常启动", "回答期限", "开启，等待 180 秒"), rows)
        self.assertIn(("资料问答", "Git 资料源", owner.profile.project), rows)
        self.assertIn(("文本对话", "历史目录", owner.profile.history[0]), rows)
        self.assertIn(("查找偏好", "Codex", "沿用原查找顺序"), rows)
        for excluded in ("private", "9000", "300 秒", owner.token, owner.profile.checkpoint):
            self.assertNotIn(excluded, str(rows))
        legacy = SimpleNamespace(**vars(owner.profile))
        del legacy.features
        owner.profile = legacy
        self.assertEqual(effective_rows(owner), rows)

    def test_preview_injected_delivery_has_one_read_only_status_without_registration(self):
        owner = self.owner
        owner.is_preview = owner.delivery_enabled = True
        rows = effective_rows(owner)
        self.assertEqual(rows[0], ("运行", "当前模式", "隔离预览（只读）"))
        self.assertNotIn("查找偏好", [group for group, _, _ in rows])
        self.assertEqual([row for row in rows if "GitHub" in str(row)],
                         [("服务入口", "GitHub 交付", "已启用（只读样例）")])
        owner.delivery_enabled = False
        self.assertIn(("服务入口", "GitHub 交付", "未启用"), effective_rows(owner))

    def test_disabled_deadline_and_default_documents_partition(self):
        owner = self.owner
        owner.profile = replace(owner.profile, version=3, features=Features((r"C:\docs", 1, 4)),
                                options=StartupOptions(recovery=False, deadline=False))
        rows = effective_rows(owner)
        self.assertIn(("日常启动", "遗留任务恢复", "关闭"), rows)
        self.assertIn(("日常启动", "回答期限", "关闭"), rows)
        self.assertIn(("资料问答", "资料数据目录", "沿用原登记或默认分区"), rows)

    @unittest.skipUnless(os.name == "nt", "Windows desktop program and worktree path validation")
    def test_registered_paths_and_actions_only_appear_for_active_services(self):
        owner = self.owner
        delivery = Delivery(r"C:\tree", "sample/repo", "sample", ("commit", "push"), True, True, "b" * 64)
        features = Features((r"C:\docs", 1, 4), (r"C:\data", 1, 5), codex=r"C:\codex.exe", delivery=delivery)
        owner.profile = replace(owner.profile, version=3, features=features)
        owner.delivery_enabled = True
        rows = effective_rows(owner)
        self.assertIn(("资料问答", "Git 资料源", r"C:\docs"), rows)
        self.assertIn(("资料问答", "资料数据目录", r"C:\data"), rows)
        self.assertIn(("GitHub", "仓库", "sample/repo"), rows)
        self.assertIn(("GitHub", "登记能力", "逐条查询、本地提交、推送、只读合入检查、B1 关注原 PR"), rows)
        self.assertIn(("查找偏好", "Codex", r"C:\codex.exe"), rows)
        self.assertNotIn(delivery.target, str(rows))

        read_only = replace(delivery, actions=(), merge_check=False, b1=False)
        owner.profile = replace(owner.profile, features=replace(features, delivery=read_only))
        self.assertIn(("GitHub", "登记能力", "逐条查询"), effective_rows(owner))

        owner.docs_enabled = owner.delivery_enabled = False
        rows = effective_rows(owner)
        self.assertIn(("服务入口", "资料问答", "未启用"), rows)
        self.assertIn(("服务入口", "GitHub 交付", "未启用"), rows)
        self.assertIn(("服务入口", "API 文本对话", "已启用"), rows)
        self.assertFalse(any(group in ("资料问答", "GitHub") for group, _, _ in rows))
        owner.api_enabled = False
        rows = effective_rows(owner)
        self.assertIn(("服务入口", "API 文本对话", "未启用"), rows)
        self.assertNotIn(owner.profile.history[0], [value for _, _, value in rows])
