"""A10. Only temporary workspaces, loopback sockets and isolated service children."""
from dataclasses import replace
import json
import os
from pathlib import Path
import socket
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import child, first_run, shell, upgrade
from workbench.desktop.controller import Controller, PortConflict
from workbench.desktop.profile import Profile


class ConflictEvidence(unittest.TestCase):
    def test_only_bind_can_report_a_conflict(self):
        address = ("127.0.0.1", 8766)
        for phase, error in (("setsockopt", 10013), ("bind", 10048), ("bind", 10013),
                             ("bind", 10055), ("getsockname", 10048)):
            with self.subTest(phase=phase, error=error):
                server = Mock(server_address=address)
                failure = OSError()
                failure.winerror = error
                getattr(server.socket, phase).side_effect = failure
                conflict = phase == "bind" and error in (10048, 10013)
                with patch.object(socket, "SO_EXCLUSIVEADDRUSE", -5, create=True):
                    with self.assertRaises(child._BindConflict if conflict else OSError):
                        child.ExclusiveServer.server_bind(server)

    def test_only_matching_initial_error_with_expected_exit_and_eof_allows_selection(self):
        def receive(*, exit_code=1, tail=None, initial=True, kind="ready", opened=True,
                    hold=None, duplicate=False, **update):
            owner = Controller(Mock(port=8766))
            owner.process = Mock(pid=11)
            owner.open_requested, owner.hold = opened, hold
            if isinstance(exit_code, Exception):
                owner.process.wait.side_effect = exit_code
            else:
                owner.process.wait.return_value = exit_code
            error = dict(version=1, token=owner.token, pid=11, kind="error", stage="bind_conflict", port=8766)
            error.update(update)
            line = json.dumps(error)
            owner.events.put('{"port": 8767,' + line[1:] if duplicate else line)
            owner.events.put(tail)
            owner._receive(kind, initial=initial)

        self.assertRaises(PortConflict, receive)
        for args in (dict(pid=10), dict(token="stale"), dict(version=True), dict(port=8767),
                     dict(duplicate=True), dict(port=8766.0), dict(instance="other"),
                     dict(initial=False), dict(kind="prepared"), dict(opened=False), dict(hold=object()),
                     dict(exit_code=0), dict(exit_code=subprocess.TimeoutExpired("child", 5)),
                     dict(stage="port"), dict(stage="initialize"), dict(tail=b""), dict(tail=b"late")):
            with self.subTest(case=args), self.assertRaises(RuntimeError) as caught:
                receive(**args)
            self.assertNotIsInstance(caught.exception, PortConflict)

    def test_no_more_candidates_is_terminal(self):
        with patch.object(first_run, "available_port", return_value=True) as probe:
            with self.assertRaisesRegex(ValueError, "没有找到可用端口"):
                first_run.select_port(Mock(port=8864), self.fail, failed=set(range(8765, 8865)))
            probe.assert_not_called()


@unittest.skipUnless(os.name == "nt", "Windows desktop service")
class PortRecovery(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.home / "CoAgent/desktop"
        self.settings = self.folder / "startup.json"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.home)))
        for key in list(os.environ):
            if key.startswith("AGENT_"):
                del os.environ[key]

    def reserve(self):
        sock = self.enterContext(socket.socket())
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", 0))
        return sock

    def session(self, profile):
        owner = Controller(profile)
        if profile.version == 4:
            owner.opening = first_run.stage(self.folder, profile)
        view = shell.Session(owner, threading.Event(), self.folder, self.settings)
        self.addCleanup(lambda: view.owner.dispose())
        view.window, view.warn, view.connected = Mock(), Mock(), Mock()
        view.navigation.installed = True
        return view

    def test_two_collisions_same_window_only_final_child_can_publish(self):
        first = self.reserve()
        profile = replace(first_run.provision(self.folder), port=first.getsockname()[1])
        view = self.session(profile)
        original = view.owner
        alternatives = [self.reserve(), self.reserve()]
        ports = [s.getsockname()[1] for s in alternatives]
        for s in alternatives:
            s.close()
        prompts, attempts = [], []

        def confirm(text):
            previous = view.owner
            attempts.append((previous.token, previous.opening))
            self.assertEqual(previous.process.poll(), 1)
            self.assertTrue(previous.disconnected.is_set())
            self.assertFalse(self.settings.exists())
            first_run.verify_stage(self.folder, previous.profile, previous.opening)
            if not prompts:
                first.close()  # Never silently fall back, even if the first port becomes free.
                other = self.enterContext(socket.socket())
                other.bind(("127.0.0.1", ports[0]))
            prompts.append(text)
            return True

        view._ask_port = confirm
        with (patch.object(first_run, "range", return_value=[profile.port, *ports], create=True),
              patch.object(upgrade, "begin_writes", wraps=upgrade.begin_writes) as begin,
              patch.object(upgrade, "complete", wraps=upgrade.complete) as complete):
            worker = threading.Thread(target=view._work, daemon=True)
            worker.start()
            try:
                self.assertTrue(view.started.wait(60))
                self.assertFalse(view.failed, view.warn.call_args)
                self.assertEqual(len(prompts), 2)
                for text, old, new in zip(prompts, [profile.port, ports[0]], ports):
                    self.assertIn(str(old), text)
                    self.assertIn(str(new), text)
                self.assertEqual(begin.call_count, 3)
                complete.assert_called_once()
                attempts.append((view.owner.token, view.owner.opening))
                for ids in zip(*attempts):
                    self.assertEqual(len(set(ids)), 3)
                self.assertTrue(original.process.stdout.closed)
                view.window.load_url.assert_called_once_with(f"http://127.0.0.1:{ports[1]}/")
                self.assertFalse((self.folder / "opening.json").exists())
                self.assertEqual(view.owner.profile, replace(profile, port=ports[1]))
                self.assertFalse(view.owner.check(commit=True)[0])
                saved = Profile.load(self.settings)
                self.assertEqual((saved.database_id, saved.port), (profile.database_id, ports[1]))
                self.assertEqual(len(list(self.home.rglob("*.db"))), 1)
            finally:
                view.done.set()
                worker.join(5)

    def test_reopen_cancel_preserves_setting_and_workspace(self):
        profile = first_run.provision(self.folder)
        first_run.promote(self.folder, profile, first_run.stage(self.folder, profile))
        original = self.settings.read_bytes()
        view = self.session(profile)
        view.owner.start = Mock(side_effect=PortConflict())
        view._ask_port = Mock(return_value=False)
        with (patch.object(first_run, "available_port", return_value=True),
              patch.object(shell, "Controller") as new, patch.object(upgrade, "complete") as complete):
            view._work()
            new.assert_not_called()
            complete.assert_not_called()
        view._ask_port.assert_called_once()
        self.assertTrue(view.cancelled and view.done.is_set())
        view.warn.assert_not_called()
        view.window.destroy.assert_called_once()
        self.assertEqual(self.settings.read_bytes(), original)
        first_run.verify_stage(self.folder, profile, view.owner.opening)

    def test_changed_opening_is_not_overwritten(self):
        profile = first_run.provision(self.folder)
        view = self.session(profile)
        view.owner.start = Mock(side_effect=PortConflict())
        view._ask_port = lambda text: first_run.stage(self.folder, profile) is not None
        with patch.object(first_run, "available_port", return_value=True), patch.object(shell, "Controller") as new:
            with self.assertRaisesRegex(ValueError, "候选与选择不一致"):
                shell._start_service(view, True)
            new.assert_not_called()
        self.assertFalse(self.settings.exists())

    def test_existing_database_and_legacy_do_not_rebind_identity(self):
        from workbench.storage.database_schema import ensure_schema

        project = self.home / "existing"
        (project / "specs").mkdir(parents=True)
        for name in ("AGENTS.md", "specs/README.md"):
            (project / name).write_text("sample")
        db = self.home / "existing.db"
        ensure_schema(db)
        original = Profile.bind(str(project), str(db), 8765)
        self.folder.mkdir(parents=True)
        for p in (original, replace(original, version=4, origin="existing")):
            with self.subTest(version=p.version), patch.object(first_run, "available_port", return_value=True):
                view = self.session(p)
                view.owner.start = Mock(side_effect=PortConflict())
                view._ask_port = Mock(return_value=True)
                with patch.object(Controller, "start", return_value="ok"):
                    self.assertEqual(shell._start_service(view, p.version == 4), "ok")
                self.assertEqual(view.owner.profile, replace(p, port=8766))
                if p.version == 4:
                    first_run.verify_stage(self.folder, view.owner.profile, view.owner.opening)
                else:
                    self.assertIsNone(view.owner.opening)
                self.assertFalse(self.settings.exists())
