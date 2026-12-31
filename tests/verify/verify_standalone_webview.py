"""Run with the unpacked candidate's runtime/python.exe -I -S -B, no desktop or account."""
from importlib import metadata, util
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch


class StandaloneWebview(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = Path(sys.executable).resolve().parent
        if not (sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
                and (cls.root / "components.json").is_file()):
            raise RuntimeError("Use the standalone runtime with -I -S -B")

    def test_standalone_import_and_lazy_attributes(self):
        lock = json.loads((self.root / "components.json").read_bytes())
        self.assertIn("pywebview-6.2.1-py3-none-any.whl", lock)
        self.assertFalse(any("proxy_tools" in name for name in lock))
        self.assertIsNone(util.find_spec("proxy_tools"))
        self.assertNotIn("proxy_tools", metadata.requires("pywebview"))
        with self.assertRaises(metadata.PackageNotFoundError):
            metadata.distribution("proxy-tools")

        import webview
        self.assertEqual(Path(webview.__file__).resolve(),
                         self.root.parent / "deps/webview/__init__.py")
        self.assertNotIn("proxy_tools", sys.modules)
        names = {"OPEN_DIALOG", "FOLDER_DIALOG", "SAVE_DIALOG", "DRAG_REGION_SELECTOR", "screens"}
        self.assertTrue(names.issubset(dir(webview)))
        self.assertIsNone(webview.guilib)
        with self.assertRaises(AttributeError):
            getattr(webview, "coagent_absent_property")
        with self.assertLogs("pywebview", level="WARNING") as warnings:
            self.assertEqual((webview.OPEN_DIALOG, webview.FOLDER_DIALOG, webview.SAVE_DIALOG),
                             (10, 20, 30))
            self.assertEqual(webview.DRAG_REGION_SELECTOR, webview.settings["DRAG_REGION_SELECTOR"])
            with patch.object(webview, "settings", {"DRAG_REGION_SELECTOR": "#changed"}):
                self.assertEqual(webview.DRAG_REGION_SELECTOR, "#changed")
        for name in names - {"screens"}:
            self.assertTrue(any(name in entry for entry in warnings.output), name)
        self.assertIsNone(webview.guilib)
        backend = Mock(renderer="edgechromium")
        backend.get_screens.side_effect = [["first"], ["second"], OSError("lost display")]
        with patch.object(webview, "initialize", side_effect=[RuntimeError("offline"), backend]) as init:
            with self.assertRaisesRegex(RuntimeError, "offline"):
                _ = webview.screens
            self.assertIsNone(webview.guilib)
            self.assertEqual(webview.screens, ["first"])
            self.assertEqual(webview.renderer, "edgechromium")
            self.assertEqual(webview.screens, ["second"])
            with self.assertRaisesRegex(OSError, "lost display"):
                _ = webview.screens
            self.assertEqual(init.call_count, 2)


if __name__ == "__main__":
    unittest.main()
