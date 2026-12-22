"""Only the local, redacted snapshot may reach the native status export."""
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import diagnostics
from workbench.desktop.workspace import Workspace


class StatusSummaryTests(unittest.TestCase):
    def setUp(self):
        self.owner = SimpleNamespace(disconnected=threading.Event(), docs_enabled=True, api_enabled=False,
                                     delivery_enabled=True, profile="private project", token="private token",
                                     candidates={"codex": "private executable path"})
        self.workspace = SimpleNamespace(session=SimpleNamespace(owner=self.owner), form=Mock(),
                                         prefs=SimpleNamespace(alerts=False), can_hide=Mock(return_value=True))
        self.browser = self.workspace.form.webview.CoreWebView2.Environment
        self.browser.BrowserVersionString = "159.0.4402.72 private suffix"
        self.enterContext(patch.object(diagnostics.importlib.metadata, "version", return_value="1.2.3"))
        self.inspect = self.enterContext(patch.object(diagnostics, "inspect_tools"))

    def test_status_only_does_not_launch_probes_or_use_profile_text(self):
        rows = diagnostics.status_rows(self.workspace)
        self.assertIn(("工作台", "本地服务", "已连接"), rows)
        self.assertIn(("服务入口", "GitHub 交付", "已启用"), rows)
        self.assertIn(("服务入口", "API 文本对话", "未启用"), rows)
        self.assertIn(("运行环境", "WebView2", "159.0.4402.72"), rows)
        self.assertIn("尚未检查", rows[-1][-1])
        text = diagnostics.report_text(rows)
        self.assertNotIn("private", text)
        self.assertNotIn("只读样例", text)
        self.inspect.assert_not_called()

    def test_disconnect_missing_versions_and_tray_are_independent(self):
        self.owner.disconnected.set()
        self.workspace.can_hide.return_value = False
        self.workspace.form.webview = None
        with patch.object(diagnostics.importlib.metadata, "version",
                          side_effect=[diagnostics.importlib.metadata.PackageNotFoundError(), "not-a-version"]):
            values = {name: value for _, name, value in diagnostics.status_rows(self.workspace)}
        self.assertIn("已断开", values["本地服务"])
        self.assertIn("不可用", values["隐藏到托盘"])
        for component in ("WebView2", "pythonnet", "pywebview"):
            self.assertEqual(values[component], "未核实")
        self.inspect.assert_not_called()

    def test_lost_connection_does_not_imply_a_missing_tray_icon(self):
        session = Mock(owner=self.owner, done=threading.Event())
        session.navigation.origin = "http://127.0.0.1:12345"
        window = Workspace(session)
        window.tray = Mock()
        window.tray.available.return_value = True
        self.assertTrue(window.can_hide())
        self.owner.disconnected.set()
        rows = diagnostics.status_rows(window)
        self.assertIn(("桌面", "隐藏到托盘", "不可用，请保留窗口"), rows)
        self.assertIn(("启动时入口", "GitHub 交付", "已启用"), rows)
        self.assertNotIn("系统托盘", diagnostics.report_text(rows))
        self.assertNotIn("服务入口", diagnostics.report_text(rows))

    def test_mark_preview_and_do_not_conflate_tool_versions_with_login(self):
        self.owner.is_preview = True
        example = [("Codex CLI", "示例 · 版本可读，未核实登录")]
        rows = diagnostics.status_rows(self.workspace, example)
        self.assertIn(("服务入口", "GitHub 交付", "已启用（只读样例）"), rows)
        self.assertIn(("工具样例", *example[0]), rows)
        self.assertNotIn("尚未检查", diagnostics.report_text(rows))
        self.owner.is_preview = False
        normal = diagnostics.status_rows(self.workspace, [("Codex CLI", "版本 1.2.3 · 登录未核实")])
        self.assertEqual(normal[-1], ("可选工具", "Codex CLI", "版本 1.2.3 · 登录未核实"))

    def test_export_is_exact_snapshot_and_never_overwrites(self):
        rows = diagnostics.status_rows(self.workspace)
        self.owner.disconnected.set()
        dest = Path(self.enterContext(tempfile.TemporaryDirectory())) / "sample.txt"
        diagnostics.export_status(dest, rows)
        data = dest.read_bytes()
        expected = "\r\n".join("\t".join(row) for row in (diagnostics.REPORT_HEADERS, *rows))
        self.assertEqual(data.decode("utf-8-sig"), expected)
        self.assertNotIn("private", expected)
        with self.assertRaises(FileExistsError):
            diagnostics.export_status(dest, diagnostics.status_rows(self.workspace))
        self.assertEqual(dest.read_bytes(), data)
        self.inspect.assert_not_called()
