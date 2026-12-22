"""REQ-019 R4. Synthetic shell handles only. Never show a dialog or open a file."""
import os
from pathlib import Path
import unittest
from unittest.mock import DEFAULT, Mock, patch

from workbench.desktop import picker


@unittest.skipUnless(os.name == "nt", "Windows native settings dialog")
class PickerTests(unittest.TestCase):
    def setUp(self):
        self.form = Mock()
        self.form.Handle.ToInt64.return_value = 0x100000005
        self.root = Path(__file__).absolute().parent
        self.choice = self.root / "样例 目录"
        methods = "_create _parse _folder _options _types _show _result _name _free _release".split()
        self.enterContext(patch.multiple(picker, **dict.fromkeys(methods, DEFAULT)))

        def write(out, value):
            out._obj.value = value

        picker._create.side_effect = lambda *args: write(args[-1], 101)
        picker._parse.side_effect = lambda *args: write(args[-1], 102)
        picker._result.side_effect = lambda dialog, out: write(out, 103)
        picker._name.side_effect = lambda item, kind, out: write(out, str(self.choice))
        picker._show.return_value = 0

    def released(self):
        return [args[0].value for args, _ in picker._release.call_args_list]

    def test_folder_uses_explicit_location_and_owned_single_selection(self):
        self.assertEqual(picker.choose_path(self.form, "folder", str(self.root)), str(self.choice))
        self.assertEqual(picker._show.call_args.args[1], 0x100000005)
        self.assertEqual(picker._parse.call_args.args[0], str(self.root))
        self.assertEqual(picker._folder.call_args.args[1].value, 102)
        flags = picker._options.call_args.args[1]
        # No recent entries or dereferenced links. Existing filesystem folder, keep cwd.
        required = 0x02000000 | 0x100000 | 0x800 | 0x40 | 0x20 | 0x8
        self.assertEqual(flags & required, required)
        self.assertFalse(flags & 0x200)  # FOS_ALLOWMULTISELECT
        picker._types.assert_not_called()
        self.assertEqual(picker._name.call_args.args[1], 0x80058000)
        picker._free.assert_called_once()
        self.assertEqual(self.released(), [103, 102, 101])

    def test_file_uses_parent_and_cli_limits_explicit_extensions(self):
        self.choice = self.root / "原库.db"
        self.assertEqual(picker.choose_path(self.form, "file", str(self.choice)), str(self.choice))
        self.assertEqual(picker._parse.call_args.args[0], str(self.root))
        flags = picker._options.call_args.args[1]
        self.assertTrue(flags & 0x1000)
        self.assertFalse(flags & 0x20)
        picker._types.assert_not_called()

        self.choice = self.root / "程序.CMD"
        self.assertEqual(picker.choose_path(self.form, "cli", ""), str(self.choice))
        self.assertEqual(picker._types.call_args.args[2]._obj.pattern, "*.exe;*.cmd;*.bat")
        self.choice = self.root / "程序.txt"
        with self.assertRaises(ValueError):
            picker.choose_path(self.form, "cli", "")
        self.assertEqual(picker._free.call_count, 3)

    def test_cancel_never_uses_history_or_returns_the_starting_location(self):
        picker._show.return_value = -2147023673
        for initial in ("", "relative", str(self.root / "missing-folder"), r"\\server\share"):
            with self.subTest(initial=initial):
                self.assertIsNone(picker.choose_path(self.form, "folder", initial))
                self.assertEqual(picker._parse.call_args.args[0], picker._THIS_PC)
        picker._result.assert_not_called()
        self.assertEqual(self.released(), [102, 101] * 4)

    def test_failed_show_or_unconfirmed_status_never_reads_a_selection(self):
        for status in (-2147024891, 1):
            picker._show.return_value = status
            with self.subTest(status=status), self.assertRaises(OSError):
                picker.choose_path(self.form, "file", "")
        picker._result.assert_not_called()
        self.assertEqual(self.released(), [102, 101] * 2)

    def test_stale_start_and_result_failures_propagate_and_release_owned_resources(self):
        picker._folder.side_effect = OSError("stale folder")
        with self.assertRaisesRegex(OSError, "stale folder"):
            picker.choose_path(self.form, "folder", str(self.root))
        picker._show.assert_not_called()
        self.assertEqual(self.released(), [102, 101])
        picker._folder.side_effect = None
        picker._name.side_effect = OSError("lost selection")
        with self.assertRaisesRegex(OSError, "lost selection"):
            picker.choose_path(self.form, "folder", "")
        picker._free.assert_not_called()
        self.assertEqual(self.released(), [102, 101, 103, 102, 101])

    def test_unsupported_mode_does_not_open_a_different_picker(self):
        with self.assertRaises(ValueError):
            picker.choose_path(self.form, "unknown", "")
        picker._create.assert_not_called()
