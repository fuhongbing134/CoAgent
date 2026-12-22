"""Temporary trees and fake links only. Never touch the installed desktop."""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import install as setup


@unittest.skipUnless(os.name == "nt", "Windows maintenance handles")
class InstallTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())) / "本机 用户"
        self.package = self.base / "安装 来源"
        self.app = self.package / "app"
        self.root = self.base / "Programs/CoAgentDesktop"
        self.link = self.base / "工作台.lnk"
        self.manifest = self.package / "manifest.json"
        self.make()

    def make(self, version="0.3.0"):
        files = {}
        for name in ("desktop_client.pyw", "workbench/desktop/child.py", "workbench/desktop/coagent.ico",
                     "deps/pythonnet/__init__.py", "web_chat.py"):
            path = self.app / name
            path.parent.mkdir(parents=True, exist_ok=True)
            data = (name + version).encode()
            path.write_bytes(data)
            files[name] = hashlib.sha256(data).hexdigest()
        self.doc = {"format": 1, "version": version, "files": files}
        self.save()

    def save(self):
        self.manifest.write_text(json.dumps(self.doc), encoding="utf8")

    def install(self, **overrides):
        options = dict(make_link=lambda destination, app: destination.write_text(str(app), encoding="utf8"),
                       verify=lambda app: None, active=nullcontext)
        return setup.install(self.package, self.root, self.link, **{**options, **overrides})

    def uninstall(self, **overrides):
        return setup.uninstall(self.root, self.link, active=overrides.get("active", nullcontext))

    def test_install_update_keep_old_version_and_uninstall(self):
        self.assertEqual(self.install(), "0.3.0")
        first = self.root / "0.3.0"
        self.assertEqual(self.link.read_text(encoding="utf8"), str(first))
        self.make("0.4.0")
        self.assertEqual(self.install(), "0.4.0")
        self.assertEqual(self.link.read_text(encoding="utf8"), str(self.root / "0.4.0"))
        self.assertTrue((first / "desktop_client.pyw").is_file())
        self.assertEqual(self.uninstall(), "0.4.0")
        self.assertFalse(self.link.exists())
        self.assertFalse(self.root.exists())
        self.assertTrue(self.manifest.is_file())

    def test_first_verify_failure_leaves_no_broken_root_and_can_retry(self):
        failed = Mock(side_effect=ValueError("组件不全"))
        with self.assertRaisesRegex(ValueError, "组件不全"):
            self.install(verify=failed)
        failed.assert_called_once()
        self.assertFalse(self.root.exists())
        self.assertFalse(self.link.exists())
        self.assertEqual(self.install(), "0.3.0")

    def test_interrupted_copy_allows_first_install_and_update_to_retry_same_version(self):
        copy = setup.shutil.copyfileobj

        def interrupted(source, output):
            if source.read(1) == b"w":
                output.write(b"partial")
                output.flush()
                raise OSError("disk full")
            source.seek(0)
            copy(source, output)

        for version in ("0.3.0", "0.4.0"):
            self.make(version)
            marker = self.root / ".coagent-install.json"
            previous = (self.link.read_bytes(), marker.read_bytes()) if self.link.exists() else None
            with patch.object(setup.shutil, "copyfileobj", interrupted), self.assertRaises(ValueError):
                self.install()
            self.assertFalse((self.root / version).exists())
            if previous:
                self.assertEqual((self.link.read_bytes(), marker.read_bytes()), previous)
                self.assertTrue((self.root / "0.3.0/desktop_client.pyw").exists())
            else:
                self.assertFalse(self.root.exists())
                self.assertFalse(self.link.exists())
            self.assertEqual(self.install(), version)

    def test_failed_update_does_not_change_old_entry(self):
        self.install()
        original = self.link.read_bytes()
        state = self.root / ".coagent-install.json"
        old = state.read_bytes()
        self.make("1.0.0")

        def fail_link(path, app):
            path.write_bytes(b"partial shortcut")
            raise OSError("link failure")

        with self.assertRaises(ValueError):
            self.install(make_link=fail_link)
        self.assertEqual(list(self.base.glob("*.lnk")), [self.link])
        with self.link.open("rb"), self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.link.read_bytes(), original)
        self.assertEqual(state.read_bytes(), old)
        self.assertFalse((self.root / "1.0.0").exists())
        self.assertEqual(self.install(), "1.0.0")

    def test_link_replaced_during_receipt_publication_survives_update(self):
        self.install()
        marker = self.root / ".coagent-install.json"
        old = setup._signature(marker)
        self.make("0.4.0")
        publish = setup._publish
        other = self.base / "other.lnk"
        other.write_bytes(b"user shortcut")
        replacement = setup._signature(other)

        def swap_link(*args, **kwargs):
            result = publish(*args, **kwargs)
            other.replace(self.link)
            return result

        with patch.object(setup, "_publish", swap_link), self.assertRaises(ValueError):
            self.install()
        self.assertEqual(setup._signature(self.link), replacement)
        self.assertEqual(setup._signature(marker), old)
        self.assertFalse((self.root / "0.4.0").exists())

    def test_identical_receipt_replaced_before_publish_is_not_overwritten(self):
        self.install()
        marker = self.root / ".coagent-install.json"
        old = setup._signature(self.link)
        self.make("0.4.0")
        publish = setup._publish
        other = self.base / "other.json"
        other.write_bytes(marker.read_bytes())
        replacement = setup._signature(other)

        def swap_marker(*args, **kwargs):
            other.replace(marker)
            return publish(*args, **kwargs)

        with patch.object(setup, "_publish", swap_marker), self.assertRaises(ValueError):
            self.install()
        self.assertEqual(setup._signature(marker), replacement)
        self.assertEqual(setup._signature(self.link), old)
        self.assertFalse((self.root / "0.4.0").exists())

    def test_new_link_after_backup_blocks_publication_and_restore(self):
        self.install()
        marker = self.root / ".coagent-install.json"
        old_marker = setup._signature(marker)
        old_link = setup._signature(self.link)
        self.make("0.4.0")
        backup = setup._backup

        def occupy_link(path, *args):
            saved = backup(path, *args)
            if path == self.link:
                path.write_bytes(b"user shortcut")
            return saved

        with patch.object(setup, "_backup", occupy_link), self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.link.read_bytes(), b"user shortcut")
        self.assertEqual([setup._signature(p) for p in self.base.glob("*.bak")], [old_link])
        self.assertEqual(setup._signature(marker), old_marker)
        self.assertFalse((self.root / "0.4.0").exists())

    def test_active_lock_covers_validation_publish_and_removal(self):
        @contextmanager
        def busy():
            raise ValueError("工作台运行中")
            yield

        verify = Mock()
        with self.assertRaisesRegex(ValueError, "运行中"):
            self.install(active=busy, verify=verify)
        verify.assert_not_called()
        self.assertFalse(self.root.exists())
        self.install()
        self.make("0.4.0")
        with self.assertRaisesRegex(ValueError, "运行中"):
            self.install(active=busy)
        with self.assertRaisesRegex(ValueError, "运行中"):
            self.uninstall(active=busy)
        self.assertTrue(self.link.exists())
        self.assertFalse((self.root / "0.4.0").exists())

    def test_only_higher_canonical_versions_are_allowed(self):
        self.install()
        original = self.link.read_bytes()
        for version in ("0.2.10", "0.3.0", "0.04.0", "1.1", "../1.2.3", "1.2.3/release", 123):
            self.doc["version"] = version
            self.save()
            with self.subTest(version=version), self.assertRaises(ValueError):
                self.install()
        self.assertEqual(self.link.read_bytes(), original)

    def test_missing_extra_tampered_files_and_duplicate_json_keys(self):
        verify = Mock()
        self.doc["files"].pop("workbench/desktop/coagent.ico")
        self.save()
        with self.assertRaises(ValueError):
            self.install(verify=verify)
        self.make()
        (self.app / "injected.py").write_text("pass")
        with self.assertRaises(ValueError):
            self.install(verify=verify)
        (self.app / "injected.py").unlink()
        (self.app / "desktop_client.pyw").write_bytes(b"other")
        with self.assertRaises(ValueError):
            self.install(verify=verify)
        self.make()
        self.manifest.write_text('{"format":1,' + json.dumps(self.doc)[1:])
        with self.assertRaises(ValueError):
            self.install(verify=verify)
        verify.assert_not_called()
        self.assertFalse(self.root.exists())

    def test_refuses_path_traversal_windows_aliases_and_user_data(self):
        for name in ("../escape.py", r"workbench\..\escape.py", "workbench/../escape.py",
                     "workbench//escape.py", "workbench/NUL.py", "workbench/x:y.py",
                     "workbench/desktop/child.PY", "workbench/desktop./child.py",
                     "workbench/.git/hook.py", "deps/.env", "workbench/messages.db",
                     "program.py", "C:/elsewhere.py"):
            self.doc["files"][name] = "0" * 64
            self.save()
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.install()
            self.doc["files"].pop(name)
        self.assertFalse(self.root.exists())

    def test_package_root_and_shortcut_must_not_overlap(self):
        root = self.root
        self.root = self.package / "Programs/CoAgentDesktop"
        with self.assertRaises(ValueError):
            self.install()
        self.root = root
        self.link = root / "coagent.lnk"
        with self.assertRaises(ValueError):
            self.install()
        self.assertFalse(root.exists())

    def test_existing_foreign_folders_and_links_are_never_claimed(self):
        self.link.write_bytes(b"foreign")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.link.read_bytes(), b"foreign")
        self.link.unlink()
        self.root.mkdir(parents=True)
        note = self.root / "personal.txt"
        note.write_text("mine")
        for action in (self.install, self.uninstall):
            with self.assertRaises(ValueError):
                action()
        self.assertEqual(note.read_text(), "mine")

    def test_link_path_hash_and_identity_guard_update_and_uninstall(self):
        self.install()
        self.make("0.4.0")
        saved = self.link
        other = self.base / "another.lnk"
        other.write_bytes(saved.read_bytes())
        for mode in ("wrong name", "replaced", "changed"):
            if mode == "wrong name":
                self.link = other
            elif mode == "replaced":
                self.link = saved
                other.replace(saved)
            else:
                saved.write_bytes(b"other application")
            for action in (self.install, self.uninstall):
                with self.subTest(mode=mode), self.assertRaises(ValueError):
                    action()
            self.assertTrue((self.root / "0.3.0/desktop_client.pyw").exists())
        self.assertEqual(saved.read_bytes(), b"other application")

    def test_changed_replaced_and_extra_files_survive_removal(self):
        self.install()
        old = self.root / "0.3.0"
        extra = old / "workbench/notes.json"
        extra.write_bytes(b"notes")
        changed = old / "web_chat.py"
        changed.write_bytes(b"personal changes")
        replaced = old / "desktop_client.pyw"
        replacement = self.base / "new"
        replacement.write_bytes(replaced.read_bytes())
        replacement.replace(replaced)
        (old / "workbench/desktop/child.py").unlink()
        self.make("0.4.0")
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.uninstall(), "0.3.0")
        self.assertFalse(self.link.exists())
        self.assertFalse((old / "deps").exists())
        self.assertEqual(extra.read_bytes(), b"notes")
        self.assertEqual(changed.read_bytes(), b"personal changes")
        self.assertTrue(replaced.is_file())
        with self.assertRaisesRegex(ValueError, "备份并移出"):
            self.install()
        self.assertEqual(extra.read_bytes(), b"notes")

    def test_held_file_blocks_uninstall_before_first_delete(self):
        self.install()
        target = self.root / "0.3.0/workbench/desktop/child.py"
        with target.open("rb"), self.assertRaisesRegex(ValueError, "占用"):
            self.uninstall()
        self.assertTrue(self.link.exists())
        self.assertTrue((self.root / "0.3.0/desktop_client.pyw").exists())
        self.assertEqual(self.uninstall(), "0.3.0")

    def test_commit_failure_cancels_prior_delete_marks(self):
        self.install()
        original = setup._delete

        def fail_before_link(stream):
            if setup._id(os.fstat(stream.fileno())) == link_stamp[:2]:
                raise PermissionError("injected sharing violation")
            original(stream)

        link_stamp = setup._signature(self.link)
        with patch.object(setup, "_delete", fail_before_link), self.assertRaisesRegex(ValueError, "占用"):
            self.uninstall()
        self.assertTrue(self.link.is_file())
        for name, digest in self.doc["files"].items():
            self.assertEqual(setup._signature(self.root / "0.3.0" / name)[-1], digest)
        self.assertEqual(self.uninstall(), "0.3.0")

    def test_many_entries_across_versions_fit_removal_preflight(self):
        for version in ("0.3.0", "0.4.0"):
            self.make(version)
            for i in range(264):
                name = f"deps/module_{i}.py"
                (self.app / name).write_bytes(b"")
                self.doc["files"][name] = hashlib.sha256(b"").hexdigest()
            self.save()
            self.assertEqual(self.install(), version)
        self.assertEqual(self.uninstall(), "0.4.0")
        self.assertFalse(self.root.exists())

    def test_corrupt_local_receipt_cannot_request_deletion(self):
        self.install()
        target = self.base / "important.txt"
        target.write_bytes(b"keep")
        marker = self.root / ".coagent-install.json"
        record = json.loads(marker.read_bytes())
        record["builds"]["0.3.0"]["files"]["../../../important.txt"] = setup._signature(target)
        marker.write_text(json.dumps(record), encoding="utf8")
        with self.assertRaises(ValueError):
            self.uninstall()
        self.assertTrue(self.link.exists())
        self.assertEqual(target.read_bytes(), b"keep")

    def test_tampering_after_verification_aborts_publication_and_preserves_changes(self):
        def tamper(app):
            (app / "web_chat.py").write_bytes(b"unknown contents")

        with self.assertRaises(ValueError):
            self.install(verify=tamper)
        self.assertFalse(self.link.exists())
        self.assertEqual((self.root / "0.3.0/web_chat.py").read_bytes(), b"unknown contents")
