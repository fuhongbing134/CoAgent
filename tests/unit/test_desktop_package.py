"""Offline package boundaries. No user installation, backend or GUI is started."""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from tools import build_desktop as builder


def digest(data):
    return hashlib.sha256(data).hexdigest()


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@unittest.skipUnless(os.name == "nt", "Windows package layout")
class PackageContractTests(unittest.TestCase):
    def test_actual_allowlist_is_accepted_by_maintenance(self):
        from workbench.desktop.install import _names

        pins = (builder.ROOT / "tools/desktop-deps.json").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(digest(pins), builder.PINS_SHA256)
        files = dict.fromkeys(builder.program_files())
        files.update({"deps/" + name: value for name, value in json.loads(pins).items()})
        _names(files)
        for invalid in ("deps/METADATA", "workbench/p-3.dist-info/METADATA",
                        "deps/other/METADATA", "deps/p-3.dist-info/secrets"):
            with self.subTest(name=invalid), self.assertRaises(ValueError):
                _names({**files, invalid: ""})


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.source = self.base / "源码"
        self.deps = self.base / "依赖"
        self.out = self.base / "离线包 甲"
        self.template = write(self.source / "tools/desktop_setup.pyw",
                              b"pin = '__COAGENT_MANIFEST_SHA256__'\r\n")
        self.code = write(self.source / "workbench/main.py", b"# reviewed")
        self.lib = write(self.deps / "lib/driver.dll", b"\0\xff")
        pins = json.dumps({"lib/driver.dll": digest(self.lib.read_bytes())}).encode()
        self.pins = write(self.source / "tools/desktop-deps.json", pins)
        self.enterContext(patch.object(builder, "ROOT", self.source))
        self.enterContext(patch.object(builder, "program_files", return_value=("workbench/main.py",)))
        self.enterContext(patch.object(builder, "PINS_SHA256", digest(pins)))

    def rejected(self, error=ValueError):
        with self.assertRaises(error):
            builder.build(self.deps, self.out)
        self.assertFalse(os.path.lexists(self.out))
        self.assertEqual(list(self.base.glob(".coagent-*")), [])

    def test_exact_payload_and_reproducible_entry(self):
        for name in (".env", "user/history.db", "workbench/unknown.py", "tools/helper.py"):
            write(self.source / name, b"private")
        for name in ("bin/launcher.exe", "lib/other.py", "__pycache__/a.pyc", "direct_url.json"):
            write(self.deps / name, b"private")
        checksum = builder.build(self.deps, self.out)
        raw = (self.out / "manifest.json").read_bytes()
        self.assertEqual(checksum, digest(raw))
        entry = (self.out / "setup.pyw").read_bytes()
        self.assertEqual(entry, f"pin = '{checksum}'\r\n".encode())
        files = {"workbench/main.py": digest(b"# reviewed"), "deps/lib/driver.dll": digest(b"\0\xff")}
        self.assertEqual(json.loads(raw.decode("utf-8")),
                         {"format": 1, "version": "0.3.6", "files": files})
        paths = {path.relative_to(self.out).as_posix()
                 for path in self.out.rglob("*") if path.is_file()}
        self.assertEqual(paths, {"manifest.json", "setup.pyw", *("app/" + name for name in files)})
        for name, expected in files.items():
            self.assertEqual(digest((self.out / "app" / name).read_bytes()), expected)
        self.assertEqual(builder.build(self.deps, self.base / "乙"), checksum)

    def test_untrusted_pin_map_and_modified_library(self):
        valid = self.pins.read_bytes()
        self.pins.write_bytes(b'{"../not-allowed":"bad"}')
        self.rejected()
        self.pins.write_bytes(valid)
        self.lib.write_bytes(b"changed")
        self.rejected()

    def test_missing_program_does_not_publish_partial_tree(self):
        self.code.unlink()
        self.rejected(FileNotFoundError)

    def test_template_needs_exactly_one_stamp(self):
        for content in (b"none", builder.STAMP * 2):
            self.template.write_bytes(content)
            self.rejected()

    def test_existing_output_stays_untouched(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            builder.build(self.deps, self.out)
        self.assertEqual(list(self.out.iterdir()), [])
        other = write(self.base / "occupied", b"keep")
        with self.assertRaises(FileExistsError):
            builder.build(self.deps, other)
        self.assertEqual(other.read_bytes(), b"keep")

    def test_destination_created_during_build_is_preserved(self):
        original = builder._write

        def occupy(folder, name, data):
            original(folder, name, data)
            if name == "setup.pyw":
                write(self.out / "mine", b"keep")

        with patch.object(builder, "_write", occupy), self.assertRaises(ValueError):
            builder.build(self.deps, self.out)
        self.assertEqual((self.out / "mine").read_bytes(), b"keep")
        self.assertEqual(list(self.base.glob(".coagent-*")), [])

    def test_modified_or_extra_staged_files_are_rejected(self):
        original = builder._write
        for target in ("manifest.json", "app/workbench/main.py", "app/unexpected"):
            def tamper(folder, name, data):
                original(folder, name, data)
                if name == "setup.pyw":
                    write(folder / target, b"changed")

            with self.subTest(target=target), patch.object(builder, "_write", tamper):
                self.rejected()

    def test_hard_link_and_junction_attributes_are_rejected(self):
        # Creating real links requires permissions unavailable to restricted builds.
        original = Path.lstat
        for target, links, flags in ((self.lib, 2, 0),
                                     (self.lib.parent, 1, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                                     (self.base, 1, stat.FILE_ATTRIBUTE_REPARSE_POINT)):
            def changed(path):
                result = original(path)
                if path == target:
                    return Mock(st_mode=result.st_mode, st_nlink=links, st_file_attributes=flags)
                return result

            with self.subTest(target=target), patch.object(Path, "lstat", changed):
                self.rejected()


class RuntimeTests(unittest.TestCase):
    def test_shared_stop_imports_from_reviewed_sources_alone(self):
        # Both builders ship this explicit list. Never fall back to the checkout.
        with tempfile.TemporaryDirectory() as temp:
            for name in builder.program_files():
                if name.endswith(".py"):
                    write(Path(temp) / name, (builder.ROOT / name).read_bytes())
            smoke = ("import sys; sys.path.insert(0, sys.argv[1]); import web_chat; "
                     "from workbench.web.stop_http import handle_message; "
                     "from workbench.execution.stop_scope import StopViews; "
                     "from workbench.collaboration.stop_impact import recheck")
            probe = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-c", smoke, temp],
                                   cwd=temp, capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(probe.returncode, 0, probe.stderr)

    def test_required_runtime_and_licenses_are_named_explicitly(self):
        program = set(builder.program_files())
        self.assertEqual(len(program), len(list(builder.program_files())))
        self.assertTrue({
            "desktop_client.pyw", "agent_bridge.py", "web_chat.py", "dsh-headless-auth.patch.yml",
            "workbench/desktop/child.py", "workbench/desktop/coagent.ico",
            "workbench/desktop/maintenance.py", "workbench/desktop/install.py", "workbench/desktop/picker.py",
            "workbench/desktop/readout.py", "workbench/desktop/dialogs.py", "workbench/desktop/diagnostics.py",
            "workbench/web/page.py", "workbench/web/mermaid/mermaid-11.12.2.min.js",
            "workbench/web/mermaid/LICENSE", "workbench/collaboration/collaboration_service.py",
            "workbench/adapters/corrected_text.py", "workbench/adapters/dsh_planning.py",
            "workbench/adapters/structured_output.py", "workbench/collaboration/correction.py",
            "workbench/collaboration/structured_entry.py", "workbench/collaboration/interrupted_receipts.py",
            "workbench/collaboration/send_intent.py", "workbench/storage/send_facts.py",
            "workbench/adapters/member_files.py", "workbench/adapters/member_commit_windows.py",
            "workbench/mcp/bridge.py", "workbench/delivery/stdio_tool.py",
            "workbench/adapters/dsh_progress_bridge.mjs", "workbench/documents/service.py",
        }.issubset(program))
        for name in program:
            self.assertTrue((builder.ROOT / name).is_file(), name)
        raw = (builder.ROOT / "tools/desktop-deps.json").read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(digest(raw), builder.PINS_SHA256)
        deps = json.loads(raw)
        self.assertEqual(sum(name.endswith("/licenses/LICENSE") for name in deps), 7)
        for arch in ("x64", "x86", "arm64"):
            self.assertIn(f"webview/lib/runtimes/win-{arch}/native/WebView2Loader.dll", deps)
        for name in program.union(deps):
            self.assertNotRegex(name, r"(^/|[:\\]|\.\.|__pycache__|(^|/)bin/|direct_url|\.pyc$|\.exe$)")

    @unittest.skipUnless(os.name == "nt" and (builder.ROOT.parent / "deps").is_dir(),
                         "requires the isolated offline Windows dependencies")
    def test_cli_builds_verified_bundle_in_new_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp).resolve() / "试用包 A"
            command = [sys.executable, "-I", "-B", "-X", "utf8", "tools/build_desktop.py",
                       "--deps", "../deps", "--output", str(out)]
            result = subprocess.run(command, cwd=builder.ROOT, capture_output=True,
                                    text=True, encoding="utf-8", timeout=45)
            self.assertEqual(result.returncode, 0, result.stderr)
            raw = (out / "manifest.json").read_bytes()
            self.assertIn(digest(raw), result.stdout)
            template = (builder.ROOT / "tools/desktop_setup.pyw").read_bytes()
            self.assertEqual((out / "setup.pyw").read_bytes(),
                             template.replace(builder.STAMP, digest(raw).encode("ascii")))
            app = out / "app"
            actual = {path.relative_to(app).as_posix(): digest(path.read_bytes())
                      for path in app.rglob("*") if path.is_file()}
            pins = json.loads((builder.ROOT / "tools/desktop-deps.json").read_bytes())
            self.assertEqual(actual.keys(), set(builder.program_files()) | {"deps/" + x for x in pins})
            self.assertEqual(json.loads(raw)["files"], actual)
            self.assertTrue(all(actual["deps/" + name] == value for name, value in pins.items()))


if __name__ == "__main__":
    unittest.main()
