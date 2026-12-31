"""REQ-020. Never open a default workspace, account or real chat history."""
from contextlib import closing
from dataclasses import replace
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import components, first_run as start
from workbench.desktop.profile import CheckpointConflict, Profile
from workbench.desktop.setup import fields, selected


@unittest.skipUnless(os.name == "nt", "Windows private desktop")
class FirstRunTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(temp) / "中文 本机" / "CoAgent" / "desktop"
        self.settings = self.folder / "startup.json"
        self.enterContext(patch.dict(os.environ, LOCALAPPDATA=str(self.folder.parents[1])))
        for name in list(os.environ):
            if name.startswith("AGENT_"):
                del os.environ[name]

    def test_creation_resumes_once_before_publication(self):
        with patch("workbench.storage.database_schema.ensure_schema", side_effect=OSError):
            self.assertRaises(OSError, start.provision, self.folder)
        self.assertFalse(self.settings.exists())
        p = start.provision(self.folder)
        self.assertEqual(p, start.provision(self.folder))
        self.assertEqual(len(list(self.folder.parent.rglob("*.db"))), 1)
        self.assertFalse(Path(p.database).is_relative_to(p.project))
        with closing(sqlite3.connect(p.database)) as db:
            self.assertEqual(db.execute("pragma quick_check").fetchall(), [("ok",)])
            self.assertEqual(db.execute("select count(*) from agents").fetchone()[0], 0)
        token = start.stage(self.folder, p)
        self.assertRaises(ValueError, start.promote, self.folder, p, token + "1")
        self.assertFalse(self.settings.exists())
        start.promote(self.folder, p, token)
        self.assertEqual(Profile.load(self.settings), p)
        self.settings.unlink()
        self.assertRaises(ValueError, start.provision, self.folder)
        self.assertIsNone(start.provision(self.folder, confirm_restore=lambda note:False))
        restored = start.provision(self.folder, confirm_restore=lambda note:True)
        self.assertEqual(restored.database_id, p.database_id)

    def test_reservation_never_replaces_unknown_contents(self):
        p = start.provision(self.folder)
        db = Path(p.database)
        previous = db.with_suffix(".saved")
        db.rename(previous)
        shutil.copyfile(previous, db)
        self.assertRaises(ValueError, start.provision, self.folder)
        self.assertRaises(ValueError, start.stage, self.folder, p)
        self.assertEqual(db.read_bytes(), previous.read_bytes())

    def test_lost_record_and_manual_rebinding_never_enable_legacy_access(self):
        p = start.provision(self.folder)
        self.assertRaises(ValueError, start.stage, self.folder, replace(p, origin="existing"))
        self.assertRaises(ValueError, start.stage, self.folder, replace(p, project_id=(1, 2)))
        self.assertRaises(ValueError, start.stage, self.folder,
                          replace(p, features=replace(p.features, grok=p.python)))
        (self.folder / "workspace.json").unlink()
        self.assertRaises(ValueError, start.provision, self.folder)
        self.assertTrue(Path(p.database).is_file())

    def test_offline_history_never_changes_the_original_binding(self):
        p = start.provision(self.folder)
        start.promote(self.folder, p, start.stage(self.folder, p))
        root = Path(p.history[0])
        old = root.with_name("offline")
        root.rename(old)
        current = Profile.load(self.settings)
        start.check_workspace(self.folder, current)
        start.check_workspace(self.folder, replace(current, history=None))
        self.assertEqual(current.environment()["AGENT_TEXT_CHAT"], "0")
        self.assertFalse(root.exists())
        root.mkdir()
        with self.assertRaisesRegex(ValueError, "文本历史绑定"):
            selected(dict(fields(current), api_enabled=True), running=current)
        self.assertEqual(current.environment()["AGENT_TEXT_CHAT"], "0")
        root.rmdir()
        old.rename(root)
        self.assertEqual(current.environment()["AGENT_TEXT_CHAT"], "1")

    def test_conflicting_registration_prevents_activation_and_service_publication(self):
        from workbench.desktop.project_access import verify_registration, ProjectAccess, MemberError
        p = start.provision(self.folder)
        agent = "deepseek-harness"
        verify_registration(p, agent)
        with closing(sqlite3.connect(p.database)) as db, db:
            db.execute("INSERT INTO agents VALUES (?,?,?,?,?,?,?)",
                       (agent, " DeepSeek Harness ", "deepseek", "custom", "old", "then", "then"))
        verify_registration(p, agent)
        with closing(sqlite3.connect(p.database)) as db, db:
            db.execute("UPDATE agents SET vendor='Other' WHERE agent_id=?", (agent,))
        self.assertRaises(MemberError, verify_registration, p, agent)
        w = SimpleNamespace(AGENT_LABELS={agent:"DeepSeek Harness"}, DESKTOP_MEMBERS=None)
        access = ProjectAccess(self.folder, p, w)
        with patch.object(access.store, "snapshot", return_value={"members":{agent:{}}}):
            self.assertRaises(MemberError, access.refresh)
        self.assertEqual(w.DESKTOP_MEMBERS["members"], [])
        with closing(sqlite3.connect(p.database)) as db:
            self.assertEqual(db.execute("SELECT vendor FROM agents").fetchall(), [("Other",)])

    def test_interrupted_existing_choice_offers_reselection_without_replay(self):
        from workbench.desktop import shell, setup
        from contextlib import nullcontext
        self.folder.mkdir(parents=True)
        candidate = self.folder / "opening.json"
        candidate.write_bytes(b"stale")
        with (patch.object(shell, "SingleInstance", return_value=nullcontext(Mock(primary=True))),
              patch.object(shell, "installation_gate", return_value=nullcontext()),
              patch.object(shell, "notify", side_effect=[False, True]),
              patch.object(setup, "choose", return_value=None) as choose,
              patch.object(start, "provision") as create):
            self.assertEqual(shell.launch(), 0)
            choose.assert_not_called()
            self.assertEqual(shell.launch(), 0)
            choose.assert_called_once()
            create.assert_not_called()
        self.assertEqual(candidate.read_bytes(), b"stale")
        self.assertFalse(self.settings.exists())

    def test_new_workspace_does_not_inherit_agent_authorizations(self):
        p = start.provision(self.folder)
        with patch.dict(os.environ, AGENT_BRIDGE_DB="ignored", AGENT_A4_WAIT_SECONDS="1", GROK_CLI="foreign", CODEX_CLI="other", DSH_CLI="elsewhere",
                        OPENAI_API_KEY="dummy", DEEPSEEK_API_KEY="dummy", AGENT_TEXT_CHAT_ROOT="old"):
            env = p.environment()
            self.assertEqual([env[k] for k in ("GROK_CLI", "CODEX_CLI", "DSH_CLI")], [os.devnull]*3)
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertNotIn("DEEPSEEK_API_KEY", env)
            self.assertEqual(env["AGENT_TEXT_CHAT_ROOT"], p.history[0])
        disabled = selected(dict(fields(p), api_enabled=False), running=p)
        self.assertIsNone(disabled.history)
        enabled = selected(dict(fields(disabled), api_enabled=True), running=disabled)
        self.assertEqual(enabled.history, p.history)

    def test_old_interpreter_check_and_reconnect_are_separate(self):
        p = start.provision(self.folder)
        raw = dict(p._payload(), python="old.exe")
        self.assertRaises(ValueError, start.migrate, raw, "unknown.exe")
        self.assertEqual(start.migrate(raw, "old.exe"), p)
        changed = dict(raw, checkpoint="a"*64)
        self.assertRaises(CheckpointConflict, start.migrate, changed, "old.exe")
        self.assertEqual(start.migrate(changed, "old.exe", recheck=True), p)
        changed["project_id"] = [1,2]
        self.assertRaises(ValueError, start.migrate, changed, "old.exe", recheck=True)

    def test_browser_port_replacement_is_optional(self):
        p = start.provision(self.folder)
        self.assertFalse(start.available_port(5061))
        self.assertIsNone(start.select_port(replace(p, port=5061), lambda _:False))
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            blocked = replace(p, port=occupied.getsockname()[1])
            other = start.select_port(blocked, lambda _:True)
            self.assertNotEqual(other.port, blocked.port)
            self.assertFalse(self.settings.exists())

    def test_child_rejects_port_taken_between_selection_and_bind(self):
        from workbench.desktop.controller import Controller
        p = start.provision(self.folder)
        with socket.socket() as occupied:
            occupied.bind(("127.0.0.1", 0))
            p = replace(p, port=occupied.getsockname()[1])
            child = Controller(p)
            child.opening = start.stage(self.folder, p)
            try:
                with self.assertRaises(RuntimeError):
                    child.start()
            finally:
                child.dispose()
        self.assertFalse(self.settings.exists())
        self.assertEqual(p.database_id, start.provision(self.folder).database_id)

    def test_child_admission_requires_publication(self):
        from workbench.desktop.controller import Controller
        p = start.provision(self.folder)
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            p = replace(p, port=probe.getsockname()[1])
        for _ in range(2):
            child = Controller(p)
            child.opening = start.stage(self.folder, p)
            try:
                child.start()
                with closing(HTTPConnection("127.0.0.1", p.port, timeout=4)) as c:
                    c.request("POST", "/api/messages", "{}")
                    self.assertEqual(c.getresponse().status, 503)
                with closing(HTTPConnection("127.0.0.1", p.port, timeout=4)) as c:
                    c.request("GET", "/api/agents")
                    self.assertTrue(json.loads(c.getresponse().read())["membership"]["opening"])
                for action in ("create", "credentials", "history"):
                    with closing(HTTPConnection("127.0.0.1", p.port, timeout=4)) as c:
                        c.request("POST", "/api/text-chat/" + action, "{}")
                        self.assertEqual(c.getresponse().status, 503)
                self.assertTrue(child.api_enabled)
                self.assertFalse(child.docs_enabled or child.delivery_enabled)
                start.promote(self.folder, p, child.opening)
                child.settings_path = self.settings
                child.publish()
                with closing(HTTPConnection("127.0.0.1", p.port, timeout=4)) as c:
                    c.request("GET", "/api/agents")
                    info = json.loads(c.getresponse().read())["membership"]
                    self.assertEqual(info["members"], [])
                    self.assertNotIn("opening", info)
                self.assertFalse(child.refresh_members())
                self.assertFalse(child.check(True)[0])
            finally:
                child.dispose()
            reloaded = Profile.load(self.settings)
            self.assertEqual(reloaded.database_id, p.database_id)
            p = reloaded

    def test_failed_publication_stops_service_before_interaction(self):
        from workbench.desktop.shell import Session
        p = start.provision(self.folder)
        owner = Mock(opening=start.stage(self.folder, p), profile=p, clean=False,
                     disconnected=threading.Event(), settings_path=None)
        owner.start.return_value = "http://127.0.0.1:12345"
        owner.check.return_value = ([], [])
        view = Session(owner, threading.Event(), self.folder, self.settings)
        view.window, view.warn = Mock(), Mock()
        view.navigation.installed = True
        view.connected = Mock()
        with patch.object(start, "promote", side_effect=OSError):
            view._work()
        owner.publish.assert_not_called()
        owner.check.assert_called_with(commit=True)
        self.assertTrue(view.done.is_set() and view.failed)
        self.assertFalse(self.settings.exists())

    def test_only_one_writer_until_confirmed_exit(self):
        from workbench.desktop.project_access import ProjectAccess
        p = start.provision(self.folder)
        a, b = (ProjectAccess(self.folder, p, None) for _ in range(2))
        run = SimpleNamespace(process=object(), result=SimpleNamespace(exit_evidence="confirmed"),
                              token=SimpleNamespace(run_id="synthetic"))
        with a.writer(run):
            with self.assertRaises(ValueError), b.writer(run):
                self.fail()
        run.result.exit_evidence = "unknown"
        with b.writer(run):
            pass
        with self.assertRaises(ValueError), a.writer(run):
            self.fail()

    def test_absent_loader_requires_application_repair(self):
        with patch.object(components, "find_spec", return_value=None):
            self.assertEqual(components.check_webview(), "loader")
