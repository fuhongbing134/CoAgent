import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import tempfile
import unittest
from contextlib import closing
from unittest.mock import patch

from workbench.desktop.controller import Controller
from workbench.desktop.navigation import external, Navigation
from workbench.desktop.profile import Profile
from workbench.desktop.setup import fields, selected
from workbench.storage.database_schema import ensure_schema, restore_backup


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class NavigationTest(unittest.TestCase):
    def test_origin_and_external_schemes(self):
        nav = Navigation(None)
        self.assertFalse(nav.allowed("http://127.0.0.1:9000/"))
        nav.origin = "http://127.0.0.1:9000"
        self.assertTrue(nav.allowed(nav.origin + "/docs"))
        self.assertFalse(nav.allowed(nav.origin + "@example.com/"))
        self.assertTrue(external("https://example.com/"))
        for url in ("file:///c:/", "javascript:void(0)", "ms-settings:", "https://a@example.com",
                    "https://example.com\\x", "https://example.com\n"):
            self.assertFalse(external(url))


@unittest.skipUnless(os.name == "nt", "Desktop requires Windows")
class ServiceTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "样例 空间"
        (self.project / "specs").mkdir(parents=True)
        (self.project / "specs/README.md").write_text("sample")
        (self.project / "AGENTS.md").write_text("sample")
        self.db = self.root / "fixture.db"
        ensure_schema(self.db)
        self.env = patch.dict(os.environ, {"LOCALAPPDATA": str(self.root), "AGENT_BRIDGE_DB": str(self.db),
                              "AGENT_DOCS_SOURCE_ROOT": str(self.project), "AGENT_TEXT_CHAT": "0",
                              "CODEX_CLI": str(self.root / "none.exe"), "DSH_CLI": str(self.root / "none.exe"),
                              "GROK_CLI": str(self.root / "none.exe")})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.cfg = Profile.bind(str(self.project), str(self.db), free_port())

    def start(self, profile=None):
        service = Controller(profile or self.cfg)
        self.addCleanup(service.dispose)
        service.start()
        return service

    def test_existing_profile(self):
        path = self.root / "profile.json"
        self.cfg.save(path)
        self.assertEqual(Profile.load(path), self.cfg)
        data = json.loads(path.read_text(encoding="utf8"))
        for field, invalid in (("version", 1), ("port", 99999), ("port", True),
                               ("python", "untrusted.exe"), ("token", "ignored")):
            with self.assertRaises(ValueError):
                Profile.parse(dict(data, **{field: invalid}))
        self.db.rename(self.root / "old.db")
        ensure_schema(self.db)
        with self.assertRaises(ValueError):
            Profile.load(path)

    @staticmethod
    def add_pending(path):
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,
                       content,created_at,status) VALUES ('fixture','codex','user','','today','pending')""")

    def status(self):
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
            return db.execute("SELECT status FROM workbench_messages").fetchone()[0]

    def test_desktop_writes_update_checkpoint_at_confirmed_close(self):
        self.add_pending(self.db)
        cfg = Profile.bind(str(self.project), str(self.db), self.cfg.port)
        settings = self.root / "startup.json"
        cfg.save(settings)
        owner = self.start(cfg)
        owner.settings_path = settings
        self.assertEqual(self.status(), "cancelled")
        self.assertFalse(owner.check(commit=True)[0])
        owner.dispose()
        renewed = Profile.load(settings)
        self.assertNotEqual(renewed.checkpoint, cfg.checkpoint)
        self.assertEqual(renewed.database_id, cfg.database_id)
        reopened = self.start(renewed)
        self.assertFalse(reopened.check(commit=True)[0])

    def test_v3_reopens_after_read_only_query_leaves_empty_wal(self):
        self.add_pending(self.db)
        cfg = selected(dict(fields(self.cfg), docs_enabled=False))
        self.assertEqual(cfg.version, 3)
        settings = self.root / "startup.json"
        cfg.save(settings)
        owner = self.start(cfg)
        owner.settings_path = settings
        self.assertFalse(owner.check(commit=True)[0])
        self.assertTrue(owner.clean)
        owner.dispose()

        wal = Path(f"{self.db}-wal")
        self.assertFalse(wal.exists())
        before = self.db.read_bytes()
        saved = settings.read_bytes()
        # status() opens and closes an actual SQLite mode=ro connection.
        self.assertEqual(self.status(), "cancelled")
        self.assertEqual(wal.stat().st_size, 0)
        loaded = Profile.load(settings)
        self.assertEqual(loaded, owner.profile)
        self.assertEqual(self.db.read_bytes(), before)
        self.assertEqual(settings.read_bytes(), saved)
        self.assertEqual(wal.stat().st_size, 0)

        reopened = self.start(loaded)
        reopened.settings_path = settings
        self.assertFalse(reopened.check(commit=True)[0])
        self.assertEqual(Profile.load(settings), reopened.profile)

    def test_wal_commit_after_preparation_blocks_startup_before_recovery(self):
        settings = self.root / "startup.json"
        self.cfg.save(settings)
        owner = Controller(Profile.load(settings))
        self.addCleanup(owner.dispose)
        owner.prepare()
        owner._receive("prepared", timeout=30)
        before = self.db.read_bytes()
        # Pin the old snapshot so the committed message stays in the WAL.
        with closing(sqlite3.connect(self.db)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM workbench_messages").fetchone()
            self.add_pending(self.db)
            wal = Path(f"{self.db}-wal")
            self.assertGreater(wal.stat().st_size, 0)
            self.assertEqual(self.db.read_bytes(), before)
            owner._send(op="open")
            with self.assertRaisesRegex(RuntimeError, "原目录"):
                owner._ready(timeout=15)
            self.assertEqual(self.status(), "pending")

    def test_restoring_other_database_in_place_invalidates_existing_profile(self):
        other = self.root / "other.db"
        ensure_schema(other)
        self.add_pending(other)
        history = self.root / "history"
        history.mkdir()
        settings = self.root / "startup.json"
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(history)}):
            for operation in ("copy", "restore"):
                with self.subTest(operation=operation):
                    cfg = Profile.bind(str(self.project), str(self.db), self.cfg.port)
                    cfg.save(settings)
                    if operation == "copy":
                        shutil.copy2(other, self.db)
                    else:
                        restore_backup(self.db, other, writers_stopped=True)
                    self.assertEqual(self.db.stat().st_ino, cfg.database_id[1])
                    with self.assertRaises(ValueError):
                        Profile.load(settings)
                    with self.assertRaisesRegex(RuntimeError, "原目录"):
                        self.start(cfg)
                    self.assertEqual(self.status(), "pending")
                    self.assertEqual(list(history.iterdir()), [])

    def test_restore_during_preparation_prevents_startup_writes_and_history_mount(self):
        other = self.root / "other.db"
        ensure_schema(other)
        self.add_pending(other)
        history = self.root / "history"
        history.mkdir()
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(history)}):
            owner = Controller(Profile.bind(str(self.project), str(self.db), self.cfg.port))
            self.addCleanup(owner.dispose)
            owner.prepare()
            owner._receive("prepared", timeout=30)
            restore_backup(self.db, other, writers_stopped=True)
            owner._send(op="open")
            with self.assertRaisesRegex(RuntimeError, "原目录"):
                owner._ready(timeout=15)
            self.assertEqual(self.status(), "pending")
            self.assertEqual(list(history.iterdir()), [])

    def test_history_swap_during_preparation_disables_only_text_chat(self):
        history = self.root / "history"
        history.mkdir()
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(history)}):
            owner = Controller(Profile.bind(str(self.project), str(self.db), self.cfg.port))
            self.addCleanup(owner.dispose)
            owner.prepare()
            owner._receive("prepared", timeout=30)
            history.rename(self.root / "original")
            history.mkdir()
            owner._send(op="open")
            owner.open_requested = True
            owner._ready(timeout=15)
            self.assertFalse(owner.api_enabled)
            self.assertEqual(list(history.iterdir()), [])
            self.assertFalse(owner.check(commit=True)[0])

    def test_desktop_without_optional_bridge_holds_confirmed_history_until_close(self):
        entry = self.root / "child.py"
        # No personal vault or MCP server is needed for local service startup.
        entry.write_text("import sys\nsys.path.insert(0, " + ascii(str(Path(__file__).resolve().parents[2]))
                         + ")\nsys.modules['agent_bridge'] = None\n"
                         "from workbench.desktop.child import main\n"
                         "from workbench.web import text_chat_http\n"
                         "text_chat_http.WindowsVault = lambda scope: None\nraise SystemExit(main())\n")
        history = self.root / "history"
        history.mkdir()
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(history)}):
            owner = Controller(Profile.bind(str(self.project), str(self.db), self.cfg.port), entry)
            self.addCleanup(owner.dispose)
            owner.start()
            self.assertTrue(owner.api_enabled)
            with self.assertRaises(PermissionError):
                history.rename(self.root / "replacement")
            self.assertFalse(owner.check(commit=True)[0])
            history.rename(self.root / "released")

    def test_saved_options_survive_icon_launch_and_conflicts_require_confirmation(self):
        settings = self.root / "startup.json"
        explicit = {"AGENT_EXECUTION_RECOVERY": "0", "AGENT_A4_DEADLINE": "0",
                    "AGENT_A4_WAIT_SECONDS": "300"}
        with patch.dict(os.environ, explicit):
            cfg = Profile.bind(str(self.project), str(self.db), self.cfg.port)
            cfg.save(settings)
            for name in explicit:
                del os.environ[name]
            loaded = Profile.load(settings)
            self.assertEqual(loaded, cfg)
            self.assertEqual({key: loaded.environment()[key] for key in explicit}, explicit)
            self.assertFalse(self.start(loaded).check(commit=True)[0])
            with patch.dict(os.environ, {"AGENT_EXECUTION_RECOVERY": "1"}):
                with self.assertRaises(ValueError):
                    Profile.load(settings)
                with self.assertRaises(ValueError):
                    loaded.environment()
            data = json.loads(settings.read_text(encoding="utf8"))
            for key, value in (("recovery", 1), ("deadline", "0"), ("wait_seconds", True),
                               ("wait_seconds", 0), ("arbitrary", "value")):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    Profile.parse(dict(data, options=dict(data["options"], **{key: value})))

    def test_real_control_and_port_retention(self):
        owner = self.start()
        self.assertEqual(owner.check(), ([], []))
        self.assertEqual(owner.check(commit=True), ([], []))
        self.assertTrue(owner.clean)
        # The child exited, but the browser has not yet disposed its old view.
        address = ("127.0.0.1", self.cfg.port)
        with socket.socket() as other:
            other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            with self.assertRaises(OSError):
                other.bind(address)
        owner.dispose()
        with socket.socket() as other:
            other.bind(address)

    def test_aborted_preparation_never_takes_ownership(self):
        owner = Controller(self.cfg)
        self.addCleanup(owner.dispose)
        owner.prepare()
        owner._receive("prepared", timeout=30)
        self.assertFalse(owner.open_requested)
        with socket.socket() as other:
            other.bind(("127.0.0.1", self.cfg.port))
        from workbench.execution.service_instance import ServiceInstanceLock
        with ServiceInstanceLock(self.db):
            owner.dispose()
        self.assertEqual(owner.process.returncode, 0)

    def test_endpoint_stays_reserved_on_control_loss(self):
        owner = self.start()
        owner.process.stdin.close()
        self.assertTrue(owner.disconnected.wait(10))
        owner.process.wait(5)
        with socket.socket() as other:
            with self.assertRaises(OSError):
                other.bind(("127.0.0.1", self.cfg.port))

    def test_disabled_optional_sources_preserve_chat(self):
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(self.project / "history"),
                                     "AGENT_DOCS_SOURCE_ROOT": str(self.root / "other")}):
            self.assertNotIn("AGENT_TEXT_CHAT", self.cfg.environment())
            owner = self.start()
            client = http.client.HTTPConnection("127.0.0.1", self.cfg.port, timeout=5)
            try:
                client.request("GET", "/")
                self.assertEqual(client.getresponse().status, 200)
            finally:
                client.close()
            self.assertFalse((self.project / "history").exists())
            self.assertFalse(owner.check(commit=True)[0])
        with patch.dict(os.environ, {"AGENT_BRIDGE_DB": str(self.root / "wrong.db")}):
            with self.assertRaises(ValueError):
                self.cfg.environment()
        with self.assertRaises(ValueError):
            self.cfg.save(self.db)

    def test_history_partition_must_match_previous_selection(self):
        history = self.root / "chat"
        history.mkdir()
        file = self.root / "profile.json"
        with patch.dict(os.environ, {"AGENT_TEXT_CHAT": "1", "AGENT_TEXT_CHAT_ROOT": str(history)}):
            self.assertNotIn("AGENT_TEXT_CHAT", self.cfg.environment())
            profile = Profile.bind(str(self.project), str(self.db), self.cfg.port)
            profile.save(file)
            self.assertEqual(Profile.load(file).environment()["AGENT_TEXT_CHAT"], "1")
            history.rename(self.root / "previous")
            history.mkdir()
            loaded = Profile.load(file)
            self.assertNotIn("AGENT_TEXT_CHAT", loaded.environment())
            self.assertEqual(loaded.database_id, self.cfg.database_id)
            self.assertEqual(list(history.iterdir()), [])
        self.assertNotEqual(Profile.load(file).environment().get("AGENT_TEXT_CHAT"), "1")

    def test_second_service_same_db(self):
        service = self.start()
        cfg = Profile.bind(str(self.project), str(self.db), free_port())
        # A live owner's normal changes must not masquerade as a failed idle check.
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO workbench_conversation_settings VALUES ('test', 'temp', 'now')")
        with self.assertRaisesRegex(RuntimeError, "原数据库已被占用"):
            self.start(cfg)
        self.assertIsNone(service.process.poll())
        self.assertFalse(service.check(commit=True)[0])

    def test_occupied_port(self):
        with socket.socket() as foreign:
            foreign.bind(("127.0.0.1", self.cfg.port))
            foreign.listen()
            with self.assertRaisesRegex(RuntimeError, "端口"):
                self.start()
            foreign.settimeout(.1)
            with self.assertRaises(TimeoutError):
                foreign.accept()

    def test_web_and_workspaces(self):
        chosen = self.root / "selected"
        chosen.mkdir()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO workbench_conversation_settings VALUES (?,?,?)",
                       ("existing", str(chosen), "today"))
        # Complete the external fixture edit before confirming the selected file.
        owner = self.start(Profile.bind(str(self.project), str(self.db), self.cfg.port))
        def get(path):
            client = http.client.HTTPConnection("127.0.0.1", self.cfg.port, timeout=5)
            try:
                client.request("GET", path)
                response = client.getresponse()
                if path in ("/", "/docs"):
                    home = path == "/"
                    self.assertEqual(response.getheader("X-Frame-Options"), "DENY" if home else "SAMEORIGIN")
                    expected = "frame-ancestors 'none'" if home else "frame-ancestors 'self'"
                    self.assertEqual(response.getheader("Content-Security-Policy"), expected)
                return response.status, response.read().decode()
            finally:
                client.close()
        self.assertEqual(get("/")[0], 200)
        self.assertEqual(get("/docs")[0], 200)
        self.assertEqual(get("/api/docs/status")[0], 403)
        for room, expected in (("existing", chosen), ("default", self.project)):
            code, text = get("/api/settings?conversation_id=" + room)
            self.assertEqual(code, 200)
            self.assertEqual(Path(json.loads(text)["working_directory"]), expected)
        self.assertFalse(owner.check(commit=True)[0])
