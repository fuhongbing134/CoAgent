"""Private unprivileged directories only. No production shortcuts, service or account."""
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import build_standalone as build
from workbench.desktop import install, package_layout as layout


def files_v2():
    names = layout.REQUIRED | {"runtime/" + name for name in layout.RUNTIME}
    return {name: {"category": layout.category(name), "size": len(name),
                   "sha256": hashlib.sha256(name.encode()).hexdigest()} for name in names}


class PackagingTests(unittest.TestCase):
    def test_supplement_is_pinned_and_required_at_build_time(self):
        name = "THIRD_PARTY_NOTICES.txt"
        data = (build.ROOT / name).read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(data).hexdigest(), build.NOTICES_HASH)
        self.assertEqual(next(build.contents(None)), (name, data))
        with patch.object(build.legacy, "_read", return_value=data + b"!"):
            with self.assertRaises(ValueError):
                next(build.contents(None))
        with patch.object(build.legacy, "_read", side_effect=FileNotFoundError):
            with self.assertRaises(FileNotFoundError):
                next(build.contents(None))

    def test_b311_notices_preserve_source_sections(self):
        _, data = next(build.contents(None))
        for author, size, digest in (
            ("Motek", 1027, "b2f15baeb3bd987fca987ee5071f29520e4686d118672705b9024693012f2347"),
            ("Cisco", 856, "c9a066bc8bffad16521e7eef7c09100116e2bb27a8bfd1d224b026b2fca0f116"),
        ):
            with self.subTest(author=author):
                marker = f"----- pywin32-311/pywin32-b311-{author}.txt\n".encode()
                self.assertEqual(data.count(marker), 1)
                source, text = data.split(marker)[1].split(b"\n\n", 1)
                self.assertIn(b"8b328dffac71b7afaf2d72f47c4048f27a32f6c8", source)
                self.assertEqual(hashlib.sha256(text[:size]).hexdigest(), digest)
                with patch.object(build.legacy, "_read", return_value=data.replace(text[:size], b"")):
                    with self.assertRaises(ValueError):
                        next(build.contents(None))

    def test_only_exact_supplement_path_is_allowed_and_old_manifests_still_load(self):
        old = files_v2()
        layout.validate(old)
        name = "THIRD_PARTY_NOTICES.txt"
        self.assertNotIn(name, old)
        meta = old["desktop_client.pyw"]
        layout.validate({**old, name: meta})
        for bad in (name.lower(), "notes.txt", "extra/" + name, name + ".exe"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                layout.validate({**old, bad: dict(meta, category=layout.category(bad))})

    def test_every_desktop_module_on_reviewed_allowlist(self):
        sources = {p.relative_to(build.ROOT).as_posix()
                   for p in (build.ROOT / "workbench/desktop").glob("*.py")}
        self.assertEqual(sources, {p for p in build.legacy.program_files()
                                   if p.startswith("workbench/desktop/") and p.endswith(".py")})

    def test_delayed_import_syntax_checked_without_execution(self):
        build._check_source("deferred.py", b"raise RuntimeError('not a launch')")
        for name in ("workbench/desktop/welcome.py", "desktop_client.pyw", "deps/test.py", "setup.pyw"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                build._check_source(name, b"def missing_colon()\n    pass")
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                build, "contents", return_value=[("workbench/desktop/welcome.py", b"def broken")]):
            with self.assertRaisesRegex(ValueError, "welcome.py"):
                build.package(Path(tmp), Path(tmp) / "app.zip")
            self.assertEqual(list(Path(tmp).rglob("*.pyc")), [])

    def test_lock_and_relative_pth(self):
        raw = (build.ROOT / "tools/standalone-lock.json").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(raw).hexdigest(), build.LOCK_HASH)
        pins = json.loads(raw)
        self.assertIn(build.PYTHON, pins)
        self.assertTrue(all(len(digest) == 64 for digest in pins.values()))
        self.assertNotIn(b"import site", build.PTH)
        self.assertNotIn(b":", build.PTH)

    def test_categories_locations_lengths_and_caps(self):
        files = files_v2()
        layout.validate(files)
        for name in ("../x.py", "workbench/../x.py", "workbench/aux.py", "workbench//a.py",
                     "workbench/a.py:1", "deps/__pycache__/foo.py", "deps/win32/bogus.exe",
                     "runtime/../a.exe", "runtime/evil.pyd", "extras/x.py", "deps"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                layout.validate({**files, name: dict(files["desktop_client.pyw"], category=layout.category(name))})
        for changes in ({"size": True}, {"size": -1}, {"category": "runtime"}, {"size": 100 << 20},
                        {"sha256": "0" * 63}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                layout.validate({**files, "web_chat.py": dict(files["web_chat.py"], **changes)})
        with self.assertRaises(ValueError):
            layout.validate({**files, **{f"workbench/m{i}.py": files["web_chat.py"] for i in range(701)}})
        with self.assertRaises(ValueError):
            layout.validate({**files, **{f"workbench/m{i}.py": dict(files["web_chat.py"], size=10 << 20)
                                         for i in range(5)}})
        del files["runtime/pythonw.exe"]
        with self.assertRaises(ValueError):
            layout.validate(files)

    def test_rejects_unverified_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            first = next(iter(json.loads((build.ROOT / "tools/standalone-lock.json").read_bytes())))
            (Path(tmp) / first).write_bytes(b"wrong")
            with self.assertRaises(ValueError):
                list(build.dependencies(Path(tmp)))


@unittest.skipUnless(os.name == "nt", "real Windows file identities and ShellLink")
class ChangeTests(unittest.TestCase):
    def setUp(self):
        from workbench.desktop import maintenance, upgrade
        self.m, self.u = maintenance, upgrade
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "临时 桌面"
        self.root = self.base / "Programs/CoAgentDesktop"
        self.link = self.base / "开始菜单.lnk"
        self.directory = self.base / "用户"
        self.directory.mkdir(parents=True)
        self.config = self.directory / "startup.json"
        self.marker = self.root / install._RECEIPT

    def package(self, version, *, legacy=False):
        folder = self.base / version
        names = set(install._REQUIRED) if legacy else set(files_v2())
        for name in names:
            path = folder / "app" / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(name.encode())
        files = ({name: hashlib.sha256(name.encode()).hexdigest() for name in names}
                 if legacy else files_v2())
        doc = {"format": 1 if legacy else 2, "version": version, "files": files}
        (folder / "manifest.json").write_text(json.dumps(doc), encoding="utf8")
        return folder

    def apply(self, folder, *, verify=lambda app: None):
        return install.install(folder, self.root, self.link, make_link=self.m.make_link, verify=verify,
                               active=nullcontext, directory=self.directory)

    def save(self, python):
        self.config.write_text(json.dumps({"python": str(python)}), encoding="utf8")

    def prepare_upgrade(self):
        self.apply(self.package("0.3.6", legacy=True))
        old = self.m.interpreter().with_name("python.exe")
        self.save(old)
        before = [install._signature(p) for p in (self.link, self.marker, self.config)]
        self.apply(self.package("0.4.0"))
        app = self.root / "0.4.0"
        self.assertEqual(self.u.previous_python(app, self.directory), old)
        return app, before

    def test_direct_then_before_writes_restore_original_file_numbers(self):
        app, before = self.prepare_upgrade()
        self.u.restore(self.root, self.link, self.directory)
        self.assertEqual(before, [install._signature(p) for p in (self.link, self.marker, self.config)])
        self.assertFalse(app.exists())
        self.assertFalse(self.u.pending(self.root))
        self.assertEqual(install.uninstall(self.root, self.link, active=nullcontext), "0.3.6")
        self.assertTrue(self.config.exists())

    def test_process_interruption_before_and_after_each_pointer(self):
        # Exit only the disposable installer. The test must recover using disk
        # identities, never the live process's exception rollback stack.
        source = self.package("0.4.0")
        helper = self.base / "interrupted.py"
        helper.write_text("""
import os, sys
from contextlib import nullcontext
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from workbench.desktop import install, maintenance, upgrade
source, root, link, directory = map(Path, sys.argv[2:6])
phase = sys.argv[6]
def stop(*args, **kwargs):
    os._exit(23)
original_publish = install._publish
def publish(path, *args, **kwargs):
    result = original_publish(path, *args, **kwargs)
    if path.name == install._RECEIPT:
        stop()
    return result
if phase == 'after-check':
    upgrade.Change.ready = stop
elif phase == 'receipt':
    install._publish = publish
elif phase == 'shortcut':
    upgrade.Change.published = stop
install.install(source, root, link, active=nullcontext, make_link=maintenance.make_link,
                verify=stop if phase == 'before-check' else lambda app: None, directory=directory)
""", encoding="utf8")
        for previous in (False, True):
            if previous:
                self.apply(self.package("0.3.6", legacy=True))
                self.save(self.m.interpreter().with_name("python.exe"))
                before = [install._signature(p) for p in (self.link, self.marker, self.config)]
            for stage in ("before-check", "after-check", "receipt", "shortcut"):
                with self.subTest(previous=previous, stage=stage):
                    result = subprocess.run([sys.executable, "-I", "-B", str(helper), str(build.ROOT),
                                             str(source), str(self.root), str(self.link), str(self.directory),
                                             stage], cwd=self.base, timeout=30)
                    self.assertEqual(result.returncode, 23)
                    self.u.restore(self.root, self.link, self.directory)
                    self.assertFalse(self.u.pending(self.root))
                    self.assertFalse((self.root / "0.4.0").exists())
                    self.assertEqual(previous, self.root.exists())
                    self.assertEqual(previous, self.link.exists())
                    if previous:
                        self.assertEqual(before, [install._signature(p)
                                                  for p in (self.link, self.marker, self.config)])

    def test_intermediate_upgrade_then_final(self):
        self.apply(self.package("0.3.6", legacy=True))
        self.save(self.m.interpreter().with_name("python.exe"))
        for version in ("0.3.9", "0.4.0"):
            app = self.root / version
            previous = self.config.read_bytes()
            self.apply(self.package(version))
            self.assertEqual(str(self.u.previous_python(app, self.directory)), json.loads(previous)["python"])
            self.u.begin_writes(app, self.directory)
            with self.assertRaisesRegex(ValueError, "业务数据"):
                self.u.restore(self.root, self.link, self.directory)
            self.save(app / "runtime/python.exe")
            self.u.complete(app, self.directory)
            self.assertIsNone(self.u.previous_python(app, self.directory))
        self.assertEqual(install.uninstall(self.root, self.link, active=nullcontext), "0.4.0")
        self.assertTrue(self.config.exists())

    def test_reselection_does_not_reset_upgrade_guard(self):
        from workbench.desktop import first_run, shell
        from workbench.desktop.controller import Controller, PortConflict

        app, _ = self.prepare_upgrade()
        original = self.config.read_bytes()
        profile = first_run.provision(self.base / "sample/desktop")
        # Reuse the real switch record, keeping the service and UI controlled.
        owner = Mock(profile=profile, opening="first")
        owner.start.side_effect = PortConflict()
        view = shell.Session(owner, Mock(), self.directory, self.config)
        view._ask_port = Mock(side_effect=[True, False])
        with (patch.object(shell, "__file__", str(app / "workbench/desktop/shell.py")),
              patch.object(first_run, "verify_stage"), patch.object(first_run, "stage", return_value="next"),
              patch.object(first_run, "available_port", return_value=True),
              patch.object(Controller, "start", side_effect=PortConflict())):
            self.assertIsNone(shell._start_service(view, True))
        self.assertEqual(view._ask_port.call_count, 2)
        self.assertEqual(self.config.read_bytes(), original)
        folder = self.u._folder(self.root)
        self.assertEqual(self.u._load(folder, "writing")["op"], self.u._load(folder, "plan")["op"])
        with self.assertRaisesRegex(ValueError, "业务数据"):
            self.u.restore(self.root, self.link, self.directory)

    def test_restore_after_partial_pointer_change(self):
        app, before = self.prepare_upgrade()
        folder = self.u._folder(self.root)
        plan = self.u._load(folder, "plan")
        self.link.rename(self.base / "candidate.lnk")
        self.u._link_path(folder, self.link, plan["op"], "old").rename(self.link)
        with self.assertRaises(ValueError):
            self.u.previous_python(app, self.directory)
        self.u.restore(self.root, self.link, self.directory)
        self.assertEqual(before, [install._signature(p) for p in (self.link, self.marker, self.config)])

    def test_previous_config_and_entry_must_agree(self):
        self.apply(self.package("0.3.6", legacy=True))
        self.save(self.base / "another/python.exe")
        before = install._signature(self.link)
        with self.assertRaises(ValueError):
            self.apply(self.package("0.4.0"))
        self.assertEqual(install._signature(self.link), before)
        self.assertFalse(self.u.pending(self.root))

    def test_changed_configuration_or_entry_stops_recovery(self):
        app, _ = self.prepare_upgrade()
        self.save(self.base / "unrelated/python.exe")
        with self.assertRaises(ValueError):
            self.u.previous_python(app, self.directory)
        with self.assertRaises(ValueError):
            self.u.restore(self.root, self.link, self.directory)
        self.assertTrue(app.exists())
        self.assertEqual(self.m.read_link(self.link, app), app / "runtime/python.exe")

    def test_external_change_during_confirmation_blocks_rollback(self):
        self.apply(self.package("0.3.6", legacy=True))
        db = self.directory / "sentinel.db"
        db.write_bytes(b"opaque")
        config = {"python": str(self.m.interpreter().with_name("python.exe")), "database": str(db)}
        self.config.write_text(json.dumps(config), encoding="utf8")
        self.apply(self.package("0.4.0"))
        db.write_bytes(b"preserve newer content")
        with self.assertRaises(ValueError):
            self.u.restore(self.root, self.link, self.directory)
        self.assertEqual(db.read_bytes(), b"preserve newer content")
        self.assertTrue(self.u.pending(self.root))

    def test_replaced_receipt_same_bytes_never_moved(self):
        app, _ = self.prepare_upgrade()
        original = self.base / "kept"
        self.marker.rename(original)
        self.marker.write_bytes(original.read_bytes())
        current = install._signature(self.marker)
        with self.assertRaises(ValueError):
            self.u.previous_python(app, self.directory)
        with self.assertRaises(ValueError):
            self.u.restore(self.root, self.link, self.directory)
        self.assertEqual(install._signature(self.marker), current)
        self.assertTrue(app.exists())

    def test_missing_handoff_prevents_uninstall_and_start(self):
        app, _ = self.prepare_upgrade()
        (self.u._folder(self.root) / "published").rename(self.base / "unpublished")
        with self.assertRaises((OSError, ValueError)):
            self.u.previous_python(app, self.directory)
        with self.assertRaises(ValueError):
            install.uninstall(self.root, self.link, active=nullcontext)
        self.assertTrue(app.exists())

    def test_same_release_cannot_overlay_current_app(self):
        source = self.package("0.4.0")
        self.apply(source)
        before = install._signature(self.link)
        with self.assertRaises(ValueError):
            self.apply(source)
        self.assertEqual(install._signature(self.link), before)
        self.assertFalse(self.u.pending(self.root))

    def test_failed_upgrade_check_preserves_current_install_and_allows_retry(self):
        self.apply(self.package("0.4.2"))
        old = self.root / "0.4.2"
        self.save(old / "runtime/python.exe")
        protected = (self.link, self.marker, self.config, old / "desktop_client.pyw")
        before = [install._signature(path) for path in protected]
        source = self.package("0.4.4")
        failed = Mock(side_effect=ValueError("自检失败"))
        with patch.object(self.m, "make_link") as make_link, self.assertRaisesRegex(ValueError, "自检失败"):
            self.apply(source, verify=failed)
        failed.assert_called_once_with(self.root / "0.4.4")
        make_link.assert_not_called()
        self.assertEqual(before, [install._signature(path) for path in protected])
        self.assertEqual(self.m.read_link(self.link, old), old / "runtime/python.exe")
        self.assertEqual(set(self.root.iterdir()), {old, self.marker})
        self.assertFalse(self.u.pending(self.root))
        self.assertEqual(self.apply(source), "0.4.4")

    def test_failed_activation_restores_original(self):
        self.apply(self.package("0.3.6", legacy=True))
        before = [install._signature(p) for p in (self.link, self.marker)]
        with patch.object(self.u.Change, "published", side_effect=ValueError("故障")), self.assertRaises(ValueError):
            self.apply(self.package("0.4.0"))
        self.assertEqual(before, [install._signature(p) for p in (self.link, self.marker)])
        self.assertFalse(self.u.pending(self.root))

    def test_manifest_length_checked_before_copy(self):
        folder = self.package("0.4.0")
        (folder / "app/runtime/python.exe").write_bytes(b"altered")
        with self.assertRaises(ValueError):
            self.apply(folder)
        self.assertFalse(self.root.exists())
