"""REQ-020 D7/D8/D11. Synthetic files, isolated homes, no actual login or download."""
from contextlib import ExitStack
from dataclasses import replace
import hashlib
import os
from pathlib import Path
from subprocess import PIPE, Popen
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch
import zipfile

from workbench.desktop import member_auth, member_ui, members
from workbench.desktop.project_access import ProjectAccess
from workbench.desktop.member_packages import DEEPSEEK, MemberError, RELEASES, pin_program
from workbench.documents.common import digest, read_json


class MemberScreenTests(unittest.TestCase):
    def test_preview_is_offline_and_explicit(self):
        with patch.object(member_ui.os, "startfile", create=True) as launch:
            for agent, release in RELEASES.items():
                note = member_ui.download_note(agent)
                self.assertIn(release.version, note)
                self.assertIn("Windows x64", note)
                self.assertIn("MB", note)
                self.assertIn("未检查", str(member_ui.describe(agent, None)))
            launch.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows desktop file locks")
class MemberStoreTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.before_grant = MagicMock()
        self.temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.profile = SimpleNamespace(project=self.temp / "project", database=self.temp / "demo.db",
                                       project_id=(11, 1), database_id=(11, 2))
        self.profile.project.mkdir()
        self.service = self.store()
        self.service.begin_run()
        self.ui = self.store(publish=self.publish)
        self.exe = self.temp / "grok.exe"
        self.exe.write_bytes(b"test-only")
        small = replace(RELEASES["grok"], size=9, expanded=9, sha256=digest(b"test-only"))
        stack.enter_context(patch.dict(RELEASES, {"grok": small}))
        self.probe = stack.enter_context(patch.object(member_auth, "probe"))
        self.process = stack.enter_context(patch("workbench.desktop.member_auth.subprocess.Popen",
                                                 side_effect=AssertionError("no client on test")))

    def test_file_preview_then_parent_refusal_does_not_mean_missing(self):
        source = self.temp / "input" / "download.exe"
        source.parent.mkdir()
        source.write_bytes(b"test-only")
        original = Path.lstat
        for agent in RELEASES:
            for kind, word in [(FileNotFoundError, "未找到"), (PermissionError, "无法核实"),
                               (OSError, "无法核实")]:
                with self.subTest(agent=agent, error=kind):
                    def inspect(path):
                        if path == source.parent:
                            raise kind("private-directory")
                        return original(path)

                    self.assertEqual(source.stat().st_size, 9)
                    with patch.object(Path, "lstat", inspect), self.assertRaises(kind) as failure:
                        self.ui.select(agent, source, package=agent != "grok")
                    message = member_ui._file_check_error(failure.exception)
                    self.assertIn(word, message)
                    self.assertNotIn("private-directory", message)
                    self.assertFalse(self.ui.details(agent))
        self.probe.assert_not_called()
        self.process.assert_not_called()

    def store(self, publish=None):
        return members.MemberStore(self.temp / "settings", self.profile, publish=publish)

    def publish(self, **change):
        # Isolate the journal and identity checks. The control-loop tests cover admission.
        return self.service.publish_approved(**change, before_grant=self.before_grant)

    def request_enable(self, agent, **opts):
        policy = self.ui.policy()
        opts.setdefault("expected", policy.revision)
        opts.setdefault("approval", self.ui.approval(agent))
        opts.setdefault("files", policy.files if policy.confirmed else "none")
        opts.setdefault("collaboration", policy.collaboration if policy.confirmed else False)
        self.ui.enable(agent, **opts)

    def signin(self, successful=True, revoke=False):
        request = member_auth.Login()

        def simulated(agent, path, home):
            self.assertEqual(str(self.exe), path)
            self.assertFalse(any(home.iterdir()))
            member_auth.environment(agent, home)
            if revoke:
                request.stop.set()
            return successful

        with patch.object(request, "authorize", side_effect=simulated):
            self.ui.login("grok", request)

    def enable(self):
        self.ui.select("grok", self.exe)
        self.signin()
        self.request_enable("grok", files="read", collaboration=True)
        return self.service.snapshot()["members"]["grok"]["generation"]

    def test_select_never_implicitly_enables_and_identity_is_project_bound(self):
        self.assertFalse(self.service.configured())
        self.ui.select("grok", self.exe)
        self.probe.assert_called_once()
        self.assertFalse(self.service.configured())
        self.assertIn("未启用成员", member_ui.enable_note(self.ui, "grok", "read", True))
        with self.assertRaises(MemberError):
            self.request_enable("grok")
        self.signin()
        self.assertEqual(self.service.snapshot()["members"], {})
        self.request_enable("grok")
        self.assertTrue(self.service.configured())
        first = self.service.snapshot()
        self.request_enable("grok")
        self.before_grant.assert_called_once_with()
        self.assertEqual(self.service.snapshot(), first)
        self.profile.database_id = (11, 3)
        self.assertFalse(self.store().configured())
        self.assertEqual(self.store().snapshot()["members"], {})

    def test_pin_allows_revoke_but_prevents_replacement_or_reenable(self):
        gen = self.enable()
        with self.service.pin("grok", gen) as launch:
            self.assertEqual("read", launch["files"])
            self.assertTrue(launch["collaboration"])
            self.ui.disable("grok", busy=lambda _: True)
            self.assertEqual(self.service.snapshot()["members"], {})
            self.assertTrue(self.ui.details("grok")["verified"])
            self.assertRaises(MemberError, self.request_enable, "grok")
            self.assertRaises(MemberError, self.ui.select, "grok", self.exe)
            with self.assertRaises(OSError):
                self.exe.write_bytes(b"overwrit!")
            with self.ui._lock("codex"):
                self.assertTrue(self.ui.configured())
        self.assertRaises(MemberError, self.request_enable, "grok", busy=lambda _: True)
        self.assertEqual({}, self.service.snapshot()["members"])
        self.request_enable("grok")
        with self.assertRaises(MemberError), self.service.pin("grok", gen):
            self.fail("stale grant")
        self.ui.disable("grok", forget=True)
        self.assertTrue(self.service.configured())
        self.assertIsNone(self.ui.details("grok"))
        self.assertTrue(self.exe.exists())

    def test_logout_while_pinned_drops_grant_without_touching_vendor(self):
        gen = self.enable()
        account = self.ui.details("grok")["account"]
        with self.service.pin("grok", gen), patch.object(member_auth, "logout") as logout:
            with self.assertRaisesRegex(MemberError, "未退出登录"):
                self.ui.logout("grok")
            logout.assert_not_called()
            self.assertEqual(self.service.snapshot()["members"], {})
            self.assertEqual(self.ui.details("grok")["account"], account)
        self.assertFalse(self.ui.details("grok")["verified"])
        self.assertRaises(MemberError, self.request_enable, "grok")
        with patch.object(member_auth, "logout", return_value=True) as logout:
            self.ui.logout("grok")
            logout.assert_called_once()
        self.assertIsNone(self.ui.details("grok")["account"])

    def test_exit_unknown_stops_dispatch_before_checking_whether_to_forget(self):
        self.enable()
        row = self.ui.details("grok")

        def still_busy(_):
            self.assertEqual(self.service.snapshot()["members"], {})
            return True

        with self.assertRaisesRegex(MemberError, "未解除关联"):
            self.ui.disable("grok", forget=True, busy=still_busy)
        self.assertEqual(self.ui.details("grok"), dict(row, generation=None))
        self.service.end_run()
        self.service.begin_run()
        self.assertEqual(self.ui.snapshot()["members"], {})
        self.assertFalse(self.ui.details("grok")["verified"])
        self.assertTrue(self.exe.exists())

    def test_confirmation_bound_to_account_even_when_no_dispatch_revision_change(self):
        self.ui.select("grok", self.exe)
        self.signin()
        previous = self.ui.approval("grok")
        revision = self.ui.policy().revision
        self.signin()
        self.assertEqual(self.ui.policy().revision, revision)
        for call in (self.request_enable, self.ui.logout, self.ui.disable):
            self.assertRaisesRegex(MemberError, "已有变化", call, "grok", approval=previous)
        self.assertEqual(self.service.snapshot()["members"], {})
        self.request_enable("grok", approval=self.ui.approval("grok"))
        before = self.ui.approval("grok")
        self.ui.disable("grok", approval=before)
        self.request_enable("grok")
        self.assertRaises(MemberError, self.ui.disable, "grok", forget=True, approval=before)
        self.assertIn("grok", self.service.snapshot()["members"])

    def test_revoke_invalidates_enable_in_flight_and_late_login(self):
        self.ui.select("grok", self.exe)
        self.signin()

        def revoke():
            self.store().disable("grok")
            return False

        self.assertRaisesRegex(MemberError, "已有变化", self.request_enable, "grok", stop=revoke)
        self.assertEqual(self.service.snapshot()["members"], {})
        request = member_auth.Login()
        with patch.object(request, "authorize", side_effect=lambda *_: not revoke()):
            self.assertRaisesRegex(MemberError, "已有变化", self.ui.login, "grok", request)
        self.assertFalse(self.ui.details("grok")["verified"])
        self.assertRaises(MemberError, self.request_enable, "grok")

    def test_registration_conflict_precedes_publication_and_reports_the_reason(self):
        self.ui.select("grok", self.exe)
        self.signin()
        message = "成员登记冲突。"
        with patch("workbench.desktop.project_access.verify_registration",
                   side_effect=MemberError(message)) as verify:
            with self.assertRaisesRegex(MemberError, "登记冲突"):
                member_ui._enable_member(self.ui, "grok", "read", False, lambda _: False,
                                         member_auth.Login(), expected=self.ui.policy().revision,
                                         approval=self.ui.approval("grok"))
            verify.assert_called_once_with(self.profile, "grok")
        self.assertFalse(self.ui.configured())
        self.assertEqual(self.service.snapshot()["members"], {})
        changed = MagicMock(side_effect=MemberError("刷新失败"))
        self.assertEqual(member_ui._refresh_after_change(self.ui, changed, False, message), (False, message))

    def test_publication_cannot_outlive_a_failed_dispatch_barrier(self):
        self.ui.select("grok", self.exe)
        self.signin()
        previous = self.service.snapshot()
        self.before_grant.side_effect = MemberError("dispatch unavailable")
        with self.assertRaisesRegex(MemberError, "dispatch unavailable"):
            self.request_enable("grok", files="read")
        self.before_grant.assert_called_once_with()
        self.assertEqual(self.service.snapshot(), previous)
        self.assertIsNone(self.ui.details("grok")["generation"])

    def test_nonpublished_edits_preserve_current_dispatch_revision(self):
        self.enable()
        self.ui.disable("grok")
        before = self.service.snapshot()
        self.signin()
        self.assertEqual(self.service.snapshot(), before)
        self.request_enable("grok")
        self.assertNotEqual(self.service.snapshot(), before)

    def test_losing_preferences_does_not_restore_legacy_members(self):
        self.enable()
        self.ui.state.unlink()
        self.assertTrue(self.ui.configured())
        restarted = self.store()
        restarted.begin_run()
        self.assertTrue(restarted.configured())
        self.assertEqual(restarted.snapshot()["members"], {})

    def test_no_project_file_grant_if_database_lives_in_project(self):
        self.profile.database = self.profile.project / "demo.db"
        self.service = self.store()
        self.service.begin_run()
        self.ui = self.store(publish=self.publish)
        self.ui.select("grok", self.exe)
        self.signin()
        with self.assertRaisesRegex(MemberError, "数据库"):
            self.request_enable("grok", files="read")
        self.request_enable("grok")
        self.assertEqual(self.service.snapshot()["members"]["grok"]["files"], "none")

    def test_unverified_executable_never_executes(self):
        self.exe.write_bytes(b"bad bytes")
        with self.assertRaises(MemberError):
            self.ui.select("grok", self.exe)
        self.probe.assert_not_called()
        self.assertIsNone(self.ui.details("grok"))

    def test_identical_program_replacement_forces_recheck_but_can_disable(self):
        generation = self.enable()
        other = self.temp / "other.exe"
        other.write_bytes(self.exe.read_bytes())
        other.replace(self.exe)
        with self.assertRaises(MemberError), self.ui.pin("grok", generation):
            self.fail("replacement")
        self.ui.disable("grok")
        self.ui.select("grok", self.exe)
        self.assertFalse(self.ui.details("grok")["verified"])

    def test_relogin_does_not_adopt_previous_home_or_late_callback(self):
        self.enable()
        with self.assertRaises(MemberError):
            self.signin()
        self.ui.disable("grok")
        old = self.ui.details("grok")["account"]
        with self.assertRaises(MemberError):
            self.signin(revoke=True)
        self.assertNotEqual(old, self.ui.details("grok")["account"])
        self.assertFalse(self.ui.details("grok")["verified"])
        with self.assertRaises(MemberError):
            self.signin(successful=False)
        self.assertFalse(self.ui.details("grok")["verified"])
        self.assertTrue(self.ui._account(old).is_dir())

    def test_login_exit_timeout_survives_restart_for_one_member_only(self):
        self.ui.select("grok", self.exe)
        task = MagicMock()
        task.poll.return_value = None
        task.wait.side_effect = member_auth.subprocess.TimeoutExpired("synthetic", 8)
        with (patch.object(member_auth.subprocess, "Popen", return_value=task),
              patch.object(member_auth.Login, "_wait"),
              self.assertRaisesRegex(MemberError, "登录程序退出")):
            self.ui.login("grok", member_auth.Login())
        self.service.end_run()
        self.service = self.store()
        self.service.begin_run()
        self.ui = self.store(publish=self.publish)
        self.ui.disable("grok")
        self.assertFalse(self.ui.details("grok")["verified"])
        with self.assertRaisesRegex(MemberError, "退出"):
            self.signin()
        with self.assertRaisesRegex(MemberError, "退出"):
            self.ui.select("grok", self.exe)
        with self.assertRaisesRegex(MemberError, "退出"):
            self.ui.disable("grok", forget=True)
        self.assertIsNotNone(self.ui.details("grok"))
        with self.ui._changing("codex", lambda _: False, None):
            pass

    def test_unknown_codex_logout_exit_blocks_replacement_after_reopen(self):
        request = member_auth.Login()
        pin = MagicMock()
        pin.__enter__.return_value = "a" * 64
        with patch.object(members, "pin_program", return_value=pin):
            self.ui.select("codex", self.exe)
            with patch.object(request, "authorize", return_value=True):
                self.ui.login("codex", request)
            self.request_enable("codex")
            with (patch.object(member_auth.ManagedProcess, "run",
                               return_value=SimpleNamespace(exit_evidence="unknown")),
                  self.assertRaisesRegex(MemberError, "退出")):
                self.ui.logout("codex")
            self.assertFalse(self.service.snapshot()["members"])
            self.service.end_run()
            self.service = self.store()
            self.service.begin_run()
            with self.assertRaisesRegex(MemberError, "退出"):
                self.store().select("codex", self.exe)

    def test_vendor_no_receipt_and_local_confirmed_exit_do_not_block_changes(self):
        self.enable()
        with self.assertRaisesRegex(MemberError, "退出状态待确认"):
            self.ui.logout("grok")
        self.signin()
        task = MagicMock(returncode=1)
        task.poll.return_value = 1
        with (patch.object(member_auth.subprocess, "Popen", return_value=task),
              self.assertRaisesRegex(MemberError, "登录未完成")):
            self.ui.login("grok", member_auth.Login())
        self.signin()

    def test_interrupted_management_needs_a_verified_new_boot_or_confirmed_exit(self):
        self.ui.select("grok", self.exe)
        root = self.ui.root
        with patch.object(member_auth, "_boot", return_value="a" * 64):
            with self.ui._changing("grok", lambda _: False, None):
                member_auth._starting()  # Simulate the UI disappearing mid-login.
            with self.assertRaisesRegex(MemberError, "重启 Windows"):
                self.ui.select("grok", self.exe)
        with patch.object(member_auth, "_boot", side_effect=MemberError("未能核对")):
            with self.assertRaisesRegex(MemberError, "未能核对"):
                self.signin()
        with patch.object(member_auth, "_boot", return_value="b" * 64):
            self.signin()
            self.assertFalse((root / "grok.process.json").exists())
            with self.ui._changing("grok", lambda _: False, None):
                member_auth._starting()
        # A copied, malformed or inaccessible marker must not count as another boot.
        marker = root / "grok.process.json"
        (root / "codex.process.json").write_bytes(marker.read_bytes())
        with self.assertRaisesRegex(MemberError, "记录异常"):
            self.ui.select("codex", self.exe)
        marker.write_text("!", encoding="utf-8")
        with self.assertRaisesRegex(MemberError, "退出记录"):
            self.signin()

    def test_unknown_probe_blocks_only_when_exit_not_known(self):
        with (patch.object(member_auth.ManagedProcess, "run") as launch,
              member_auth.identity_guard(self.ui.root, "grok")):
            launch.return_value.exit_evidence = "not_started"
            with self.assertRaises(MemberError):
                member_auth._run(self.exe, ["--version"], self.temp, {}, lambda: False)
        self.ui.select("grok", self.exe)
        with (patch.object(member_auth.ManagedProcess, "run") as launch,
              member_auth.identity_guard(self.ui.root, "grok")):
            launch.return_value.exit_evidence = "unknown"
            with self.assertRaises(MemberError):
                member_auth._run(self.exe, ["--version"], self.temp, {}, lambda: False)
        with self.assertRaisesRegex(MemberError, "退出"):
            self.signin()

    def test_marker_failure_blocks_login_before_launch(self):
        self.ui.select("grok", self.exe)
        with (patch.object(member_auth, "atomic_json", side_effect=OSError("no space")),
              self.assertRaises(OSError)):
            self.ui.login("grok", member_auth.Login())
        self.process.assert_not_called()
        self.assertFalse(self.ui.details("grok")["verified"])
        self.signin()

    def test_logout_unconfirmed_revokes_locally_first(self):
        self.enable()
        with self.assertRaisesRegex(MemberError, "退出状态待确认"):
            self.ui.logout("grok")
        self.assertEqual(self.service.snapshot()["members"], {})
        self.assertFalse(self.ui.details("grok")["verified"])

    def test_restart_after_normal_exit_rechecks_account_without_changing_installation(self):
        self.enable()
        self.service.end_run()
        another = self.store()
        another.begin_run()
        self.assertEqual(another.snapshot()["members"], {})
        self.assertEqual(str(self.exe), another.details("grok")["command"])
        with self.assertRaises(MemberError):
            self.request_enable("grok")

    def test_interrupted_revoke_is_closed_on_reopen(self):
        generation = self.enable()
        write = members.atomic_json

        def fail(path, *args, **kwargs):
            if path == self.service.state:
                raise OSError("disk full")
            return write(path, *args, **kwargs)

        with patch.object(members, "atomic_json", side_effect=fail), self.assertRaises(OSError):
            self.ui.disable("grok")
        with self.assertRaises(MemberError):
            self.service.snapshot()
        restarted = self.store()
        restarted.begin_run()
        self.assertEqual({}, self.ui.snapshot()["members"])
        with self.assertRaises(MemberError), self.ui.pin("grok", generation):
            self.fail("crash restored grant")

    def test_first_revoke_write_failure_clears_roster_before_refresh(self):
        generation = self.enable()
        self.profile.origin = "managed"
        w = SimpleNamespace(DESKTOP_MEMBERS={"members": ["grok"]})
        access = ProjectAccess(self.temp / "settings", self.profile, w)
        access.store = self.service
        before = self.service.snapshot()
        access.rows = before["members"]
        old_revision = access._version(before)
        self.assertEqual(access.current("grok", old_revision)["generation"], generation)
        old_marker = self.service.marker.read_bytes()

        def disk_full(path, *args, **kwargs):
            self.assertEqual(path, self.ui.marker)
            # Even before the failed write returns, the server must not see
            # the intact old files as a grant.
            with self.assertRaises(MemberError):
                access.current("grok", old_revision)
            raise OSError("disk full")

        with patch.object(members, "atomic_json", side_effect=disk_full) as write:
            with self.assertRaisesRegex(OSError, "disk full"):
                self.ui.disable("grok", forget=True)
        write.assert_called_once()
        self.assertFalse(self.ui.marker.exists())
        self.assertEqual(old_marker, (self.ui.root / "revoked.json").read_bytes())
        success, notice = member_ui._refresh_after_change(self.ui, access.refresh, False, "failed")
        self.assertFalse(success)
        self.assertIn("暂停成员派发", notice)
        self.assertEqual(access.rows, {})
        self.assertEqual(w.DESKTOP_MEMBERS["members"], [])
        self.ui.marker.write_bytes(old_marker)
        with self.assertRaises(MemberError):
            self.service.snapshot()
        self.service.end_run()
        self.assertEqual(self.ui.marker.read_bytes(), old_marker)
        with self.assertRaises(MemberError):
            self.ui.snapshot()
        self.service.begin_run()
        self.assertEqual(self.ui.snapshot()["members"], {})

    def run_ui_process(self, action):
        child = """
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
sys.path.insert(0,sys.argv[1])
from workbench.desktop import members
root = Path(sys.argv[2])
profile = SimpleNamespace(project=root / "project", database=root / "demo.db",
                          project_id=(11, 1), database_id=(11, 2))
ui = members.MemberStore(root / "settings", profile)
if not ui.snapshot()["members"]["grok"]["generation"]:
    raise RuntimeError("no initial grant")
""" + action
        command = [sys.executable, "-I", "-B", "-X", "utf8", "-c", child,
                   str(Path(members.__file__).resolve().parents[2]), str(self.temp)]
        with Popen(command, cwd=self.temp, stdout=PIPE, stderr=PIPE) as process:
            try:
                _, err = process.communicate(timeout=30)
            finally:
                if process.poll() is None:
                    process.kill()
        self.assertEqual(process.returncode, 0, err.decode("utf-8", "replace"))

    def test_revoke_from_another_process_during_pinned_request(self):
        generation = self.enable()
        with self.service.pin("grok", generation) as active:
            self.run_ui_process('ui.disable("grok", busy=lambda _: True, approval=ui.approval("grok"))')
            self.assertEqual(self.service.snapshot()["members"], {})
            self.assertTrue(Path(active["home"]).is_dir())
            self.assertTrue(self.ui.details("grok")["verified"])
        with self.assertRaises(MemberError), self.service.pin("grok", generation):
            self.fail("an old approval cannot launch the next role")

    def test_logout_first_write_and_rename_fail_in_another_process(self):
        generation = self.enable()
        before = self.ui.state.read_bytes(), self.ui.marker.read_bytes()
        # Simulate an independent UI losing write access and exiting. The
        # server must keep refusing dispatch even with both old files intact.
        self.run_ui_process("""
with patch.object(members, "atomic_json", side_effect=OSError("disk full")) as write, \\
     patch.object(Path, "replace", side_effect=OSError("read only")) as rename:
    try:
        ui.logout("grok")
    except OSError:
        write.assert_called_once()
        rename.assert_called_once()
    else:
        raise RuntimeError("failed write accepted")
""")
        self.assertEqual((self.ui.state.read_bytes(), self.ui.marker.read_bytes()), before)
        with self.assertRaises(MemberError):
            self.service.snapshot()
        with self.assertRaises(MemberError), self.service.pin("grok", generation):
            self.fail("stale grant allowed")
        restarted = self.store()
        restarted.begin_run()
        self.assertEqual(restarted.snapshot()["members"], {})
        with self.assertRaises(MemberError), restarted.pin("grok", generation):
            self.fail("crash restored grant")

    def test_outdated_state_cannot_undo_disable(self):
        self.enable()
        before = self.ui.state.read_bytes()
        marker = self.ui.marker.read_bytes()
        self.ui.disable("grok")
        self.ui.state.write_bytes(before)
        with self.assertRaises(MemberError):
            self.service.snapshot()
        self.ui.marker.write_bytes(marker)
        with self.assertRaises(MemberError):
            self.service.snapshot()

    def test_login_uses_only_official_account_verbs_and_status(self):
        with patch.object(member_auth.subprocess, "Popen") as client, patch.object(member_auth, "_run") as run:
            task = MagicMock(returncode=0)
            task.poll.return_value = 0
            client.return_value = task
            run.return_value = SimpleNamespace(outcome="completed", returncode=0, stderr=b"",
                                               stdout=b"Logged in using ChatGPT")
            for agent in ("codex", "grok"):
                home = self.temp / agent
                home.mkdir()
                folder = home / "client"
                folder.mkdir()
                (folder / "auth.json").write_text("synthetic status marker")
                login = member_auth.Login()
                self.assertTrue(login.authorize(agent, self.exe, home))
                expected = [str(self.exe), "login"] + (["--oauth"] if agent == "grok" else [])
                self.assertEqual(client.call_args.args[0], expected)
                self.assertEqual(client.call_args.kwargs["cwd"], home)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[1], ["login", "status"])

    def test_codex_rejects_wrong_channel_and_late_completion(self):
        with patch.object(member_auth.subprocess, "Popen") as client, patch.object(member_auth, "_run") as run:
            task = MagicMock(returncode=0)
            task.poll.return_value = 0
            client.return_value = task
            run.return_value = SimpleNamespace(outcome="completed", returncode=0, stderr=b"",
                                               stdout=b"Logged in using API key")
            for i in range(2):
                home = self.temp / ("user" + str(i))
                folder = home / "client"
                folder.mkdir(parents=True)
                (folder / "auth.json").write_text("synthetic")
                login = member_auth.Login()
                if i:
                    login.stop.set()
                with self.assertRaises(MemberError):
                    login.authorize("codex", self.exe, home)
            self.assertEqual(run.call_count, 1)

    def test_deepseek_login_has_no_test_prompt_or_profile_output(self):
        request = member_auth.Login()
        home = self.temp / "test"
        home.mkdir()

        def inspect(command, account, env, overlay, nonce):
            config = read_json(overlay)
            script = (overlay.parent / config[0]["insert"][0]["name"]).read_text(encoding="utf-8")
            self.assertIn("getProfile(client)", script)
            self.assertIn("current.attempt.id === state.attempt.id", script)
            self.assertIn("profile?.status === 'ready'", script)
            self.assertIn("COAGENT_OK_" + nonce, script)
            self.assertNotIn("profile.value", script)
            self.assertNotIn("getPlatformSession", script)
            self.assertNotIn("DEEPSEEK_API_KEY", env)
            return False

        # Check just the metadata layer in a synthetic directory. The native
        # path limit is tested separately, independent of the runner's TEMP.
        with patch.object(request, "_web_login", side_effect=inspect):
            self.assertFalse(request._web(self.exe, home, member_auth.environment(DEEPSEEK, home)))
        self.assertFalse(list((home / "tmp").iterdir()))
        self.process.assert_not_called()

    def test_long_deepseek_cache_path_rejected_before_login(self):
        with self.assertRaisesRegex(MemberError, "太长"):
            member_auth.Login().authorize(DEEPSEEK, self.exe, self.temp / ("x" * 81))
        self.process.assert_not_called()

    def test_isolated_account_home_and_environment(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "ambient", "DEEPSEEK_API_KEY": "ambient",
                                     "GROK_HOME": "foreign", "XAI_API_KEY": "ambient"}):
            for agent, key in (("grok", "GROK_HOME"), ("codex", "CODEX_HOME"), (DEEPSEEK, "DSH_HOME")):
                root = self.temp / agent
                root.mkdir()
                env = member_auth.environment(agent, root)
                self.assertEqual(Path(env[key]), root / "client")
                self.assertNotIn("ambient", env.values())
                self.assertNotIn("foreign", env.values())
                self.assertTrue(Path(env["TEMP"]).is_dir())
                self.assertNotIn("NODE_OPTIONS", env)

    def fixture_zip(self, path):
        package = self.temp / "test.whl"
        with zipfile.ZipFile(package, "w") as file:
            file.writestr(path, b"test-only")
            file.writestr("bin/helper.txt", b"resource")
        release = replace(RELEASES[DEEPSEEK], entry="bin/test.exe", files=2, expanded=17,
                          tree=digest({path: digest(b"test-only"), "bin/helper.txt": digest(b"resource")}),
                          size=package.stat().st_size, sha256=hashlib.sha256(package.read_bytes()).hexdigest())
        return package, patch.dict(RELEASES, {DEEPSEEK: release})

    def test_package_and_helpers_must_match(self):
        source, patch_release = self.fixture_zip("bin/test.exe")
        with patch_release:
            self.ui.select(DEEPSEEK, source, package=True)
            row = self.ui.details(DEEPSEEK)
            self.assertTrue(row["managed"])
            helper = Path(row["command"]).with_name("helper.txt")
            with pin_program(DEEPSEEK, row["command"], row["stamp"]):
                with self.assertRaises(OSError):
                    helper.write_bytes(b"changed!")
            helper.write_bytes(b"changed!")
            with self.assertRaises(MemberError):
                self.ui.select(DEEPSEEK, row["command"])
            self.probe.assert_called_once()
            self.assertIsNone(row["generation"])

    def test_damaged_and_aborted_import_do_not_publish(self):
        source, patch_release = self.fixture_zip("bin/test.exe")
        with patch_release:
            with self.assertRaises(MemberError):
                self.ui.select(DEEPSEEK, source, package=True, stop=lambda: True)
            source.write_bytes(b"?" * source.stat().st_size)
            with self.assertRaises(MemberError):
                self.ui.select(DEEPSEEK, source, package=True)
            self.probe.assert_not_called()
            self.assertEqual({}, read_json(self.ui.state)["records"])

    def test_bad_archive_path_rejected_even_if_digest_matches(self):
        source, patch_release = self.fixture_zip("../escaped")
        with patch_release, self.assertRaises(MemberError):
            self.ui.select(DEEPSEEK, source, package=True)
        self.probe.assert_not_called()
        self.assertFalse(list(self.temp.rglob("escaped")))
