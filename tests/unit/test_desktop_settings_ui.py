"""Exercise settings callbacks without opening Windows dialogs or changing any files."""
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import settings_ui


class SettingsBrowserTest(unittest.TestCase):
    def setUp(self):
        self.form = SimpleNamespace(IsDisposed=False)
        self.item = SimpleNamespace(Text="original", Enabled=True, ReadOnly=False, Focus=Mock())
        self.db = SimpleNamespace(Text="")
        self.fields = {"docs_source": self.item, "project": self.item, "database": self.db}

    @patch.object(settings_ui, "choose_path")
    def test_locked_and_disabled_fields_do_not_browse(self, choose):
        self.item.ReadOnly = True
        settings_ui.browse(self.form, self.fields, "project", "folder")
        self.item.ReadOnly, self.item.Enabled = False, False
        settings_ui.browse(self.form, self.fields, "docs_source", "folder")
        choose.assert_not_called()
        self.assertEqual(self.item.Text, "original")

    @patch.object(settings_ui, "error")
    @patch.object(settings_ui, "choose_path", side_effect=OSError("private details"))
    def test_native_error_keeps_path_and_allows_manual_input(self, choose, show):
        settings_ui.browse(self.form, self.fields, "docs_source", "folder")
        choose.assert_called_once_with(self.form, "folder", "original")
        self.assertEqual(self.item.Text, "original")
        show.assert_called_once()
        self.assertIn("粘贴", show.call_args.args[1])
        self.assertNotIn("private details", show.call_args.args[1])
        self.item.Focus.assert_called_once()

    @patch.object(settings_ui, "choose_path", side_effect=[None, "new", "late"])
    def test_cancel_accept_and_late_result(self, choose):
        settings_ui.browse(self.form, self.fields, "docs_source", "folder")
        self.assertEqual(self.item.Text, "original")
        settings_ui.browse(self.form, self.fields, "docs_source", "folder")
        self.assertEqual(self.item.Text, "new")
        self.assertFalse(self.db.Text)
        self.form.IsDisposed = True
        settings_ui.browse(self.form, self.fields, "docs_source", "folder")
        self.assertEqual(self.item.Text, "new")

    @patch.object(settings_ui, "choose_path", side_effect=["first", "second"])
    def test_project_only_suggests_database_when_empty(self, choose):
        settings_ui.browse(self.form, self.fields, "project", "folder")
        self.assertEqual(self.db.Text, str(Path("first") / "agent_bridge.db"))
        self.db.Text = "existing.db"
        settings_ui.browse(self.form, self.fields, "project", "folder")
        self.assertEqual(self.item.Text, "second")
        self.assertEqual(self.db.Text, "existing.db")
