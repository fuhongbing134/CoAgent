"""Exercise the maintenance boundary in a private Windows directory, never the Start menu."""
import json
import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import Mock, patch

from workbench.desktop import maintenance
from workbench.desktop.activation import SingleInstance, installation_gate
from workbench.execution.service_instance import ServiceInstanceLock


@unittest.skipUnless(os.name == "nt", "Windows desktop maintenance")
class MaintenanceTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(temp).resolve() / "临时 样例"
        self.directory = self.base / "config"
        self.directory.mkdir(parents=True)
        self.root = self.base / "Programs" / "CoAgentDesktop"
        self.ns = uuid.uuid4().hex
        self.file = self.directory / "startup.json"
        self.db = self.base / "sample"
        self.db.write_bytes(b"not a database")

    def idle(self):
        return maintenance.idle(self.directory, self.root, namespace=self.ns)

    def data(self, **changes):
        self.file.write_text(json.dumps(dict({"database": str(self.db), "project": str(self.base / "project"),
                                              "version": 3, "features": {}}, **changes)), encoding="utf8")

    def refused(self):
        with self.assertRaises(ValueError):
            with self.idle():
                self.fail("incorrectly admitted")

    def test_lock_and_indeterminate_service_never_admitted(self):
        with SingleInstance(self.ns):
            self.refused()
        with self.idle():
            with SingleInstance(self.ns) as second:
                self.assertFalse(second.primary)
        self.data()
        self.refused()
        with ServiceInstanceLock(self.db):
            self.refused()
        with self.idle():
            with self.assertRaises(RuntimeError):
                with ServiceInstanceLock(self.db):
                    self.fail("second service")
        self.assertEqual(self.db.read_bytes(), b"not a database")
        self.file.write_text('{"broken":1}', encoding="utf8")
        self.refused()

    def test_other_logon_blocked_during_first_setup_and_upgrade(self):
        self.assertFalse(self.file.exists())
        with installation_gate(self.root):
            self.refused()
        with self.idle():
            with self.assertRaises(ValueError):
                with maintenance.idle(self.directory, self.root, namespace=uuid.uuid4().hex):
                    self.fail("second maintenance admitted")
        with installation_gate(self.root):
            pass

    def test_user_data_must_not_overlap(self):
        with ServiceInstanceLock(self.db):
            pass
        self.data(history=[str(self.root / "personal"), 1, 2])
        self.refused()
        self.data(features={"delivery":{"root": str(self.root)}})
        self.refused()
        self.data(project=str(self.root.parent))
        self.refused()
        self.assertFalse(self.root.exists())

    def test_shortcut_targets_isolated_interpreter_and_one_entry(self):
        import pythoncom
        from win32com.shell import shell
        link = self.base / "测试.lnk"
        maintenance.make_link(link, self.root)
        shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                               shell.IID_IShellLink)
        shortcut.QueryInterface(pythoncom.IID_IPersistFile).Load(str(link))
        self.assertEqual(shortcut.GetArguments(), '-I -B -X utf8 "' + str(self.root / "desktop_client.pyw") + '"')
        self.assertEqual(Path(shortcut.GetWorkingDirectory()), self.root)
        self.assertEqual(Path(shortcut.GetPath(0)[0]), maintenance.interpreter())
        self.assertEqual(Path(shortcut.GetIconLocation()[0]), self.root / "workbench/desktop/coagent.ico")

    def test_dependency_probe_isolated_no_service(self):
        with patch("workbench.desktop.maintenance.subprocess.run",
                   return_value=Mock(returncode=1)) as probe:
            with self.assertRaises(ValueError):
                maintenance.verify(self.root)
            args = probe.call_args.args[0]
            self.assertIn("-I", args)
            self.assertEqual(args[-1], "--check-install")
            self.assertEqual(args[-2], str(self.root / "desktop_client.pyw"))
            self.assertEqual(probe.call_args.kwargs["cwd"], self.root)
