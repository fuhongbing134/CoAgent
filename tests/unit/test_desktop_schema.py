"""REQ-019 R03. Never clean up pending work in an incompatible store."""

from contextlib import closing
import os
import sqlite3
from unittest import skipUnless
from unittest.mock import patch

from tests.unit.test_desktop_existing import StoreFixture
from tests.unit.test_desktop_service import free_port
from workbench.collaboration.collaboration_lifecycle import LifecycleStore
from workbench.desktop.controller import Controller, MESSAGES
from workbench.desktop.existing import guard_existing, identity, initialize_existing
from workbench.desktop.profile import Profile
from workbench.execution.service_instance import ServiceInstanceLock
from workbench.storage.database_schema import ensure_schema
from workbench.storage.schema_definition import SCHEMA_SQL
from workbench.storage.web_store import connect_workbench, save_working_directory


@skipUnless(os.name == "nt", "Windows desktop startup")
class DesktopSchemaTests(StoreFixture):
    def check(self):
        with guard_existing(self.db, identity(self.db), self.project, identity(self.project)):
            with ServiceInstanceLock(self.db) as lock:
                initialize_existing(lock.database_path)

    def test_incompatible_settings_stop_real_child_before_pending_cleanup(self):
        ensure_schema(self.db)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("ALTER TABLE workbench_conversation_settings ADD COLUMN required TEXT NOT NULL")
        self.assert_child_rejects_before_cleanup()

    def test_missing_index_collation_stops_real_child_before_pending_cleanup(self):
        ensure_schema(self.db)
        with closing(sqlite3.connect(self.db)) as db:
            db.create_collation("LOCALIZED", lambda a, b: (a > b) - (a < b))
            db.execute("CREATE INDEX local_by_directory ON workbench_conversation_settings"
                       "(working_directory COLLATE LOCALIZED)")
        self.assert_child_rejects_before_cleanup()

    def assert_child_rejects_before_cleanup(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("INSERT INTO workbench_messages "
                       "(conversation_id,sender_id,recipient_id,content,created_at,status) "
                       "VALUES ('room','a','b','original','now','pending')")
        before = self.db.read_bytes()
        (self.project / "specs").mkdir()
        (self.project / "specs/README.md").write_text("fixture")
        (self.project / "AGENTS.md").write_text("fixture")
        missing = str(self.root / "missing.exe")
        with patch.dict(os.environ, LOCALAPPDATA=str(self.root), AGENT_BRIDGE_DB=str(self.db),
                        CODEX_CLI=missing, DSH_CLI=missing, GROK_CLI=missing,
                        AGENT_DOCS_SOURCE_ROOT=str(self.project), AGENT_TEXT_CHAT="0"):
            service = Controller(Profile.bind(str(self.project), str(self.db), free_port()))
            self.addCleanup(service.dispose)
            with self.assertRaises(RuntimeError) as failure:
                service.start()
            self.assertEqual(str(failure.exception), MESSAGES["database"])
            self.assertEqual(service.process.wait(5), 1)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT status,content FROM workbench_messages").fetchall(),
                             [("pending", "original")])
        self.assertEqual(before, self.db.read_bytes())

    def test_compatible_extensions_survive_upgrade_and_working_directory_write(self):
        with closing(sqlite3.connect(self.db)) as db:
            db.executescript(SCHEMA_SQL.replace("DEFAULT 20", "DEFAULT 8").replace(
                "CHECK (status IN", "check /* earlier layout */ (STATUS in"))
            db.executescript("""
                ALTER TABLE workbench_agent_sessions ADD COLUMN
                    permission_policy_version TEXT NOT NULL DEFAULT 'legacy';
                ALTER TABLE workbench_sessions ADD COLUMN old_note TEXT;
                ALTER TABLE workbench_conversation_settings ADD COLUMN extension INTEGER NOT NULL DEFAULT 0;
                ALTER TABLE collab_lifecycle ADD COLUMN stamp TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP;
                INSERT INTO collab_jobs(job_id,request,plan) VALUES ('job','request','{}');
                CREATE INDEX local_directory ON workbench_conversation_settings(working_directory);
                CREATE INDEX local_directory_ci ON workbench_conversation_settings(working_directory COLLATE nocase);
            """)
        ensure_schema(self.db, allow_legacy=True)
        self.check()
        LifecycleStore(self.db, existing_only=True).initialize("job")
        self.assertTrue(save_working_directory(
            "room", str(self.root), PROJECT_DIR=self.project, SESSION_CONFIGURATION_RESOLVER=None,
            connect_workbench=lambda timeout: connect_workbench(timeout=timeout, DB_PATH=self.db)))
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT round_limit,stamp IS NOT NULL FROM collab_lifecycle").fetchall(),
                             [(20, 1)])
            self.assertEqual(db.execute(
                "SELECT working_directory,extension FROM workbench_conversation_settings").fetchall(),
                [(str(self.root), 0)])

    def test_incompatible_additions(self):
        for n, sql in enumerate((
            "ALTER TABLE workbench_sessions ADD COLUMN x TEXT NOT NULL DEFAULT NULL",
            "ALTER TABLE workbench_sessions ADD COLUMN x TEXT NOT NULL DEFAULT (nullif(1,1))",
            "ALTER TABLE collab_attempts ADD COLUMN required TEXT NOT NULL",
            "ALTER TABLE collab_bindings ADD COLUMN extra TEXT",
            "ALTER TABLE collab_tasks ADD COLUMN rowid TEXT",
            "ALTER TABLE collab_tasks ADD COLUMN x AS (NULL) NOT NULL",
            "ALTER TABLE workbench_conversation_settings ADD COLUMN x TEXT CHECK (x IS NOT NULL)",
            "CREATE UNIQUE INDEX extra ON workbench_messages(conversation_id)",
            "CREATE INDEX expr ON workbench_conversation_settings(json(working_directory))",
            "CREATE INDEX filtered ON workbench_conversation_settings(working_directory) "
            "WHERE json(working_directory)='1'",
            "CREATE TRIGGER refuse BEFORE INSERT ON workbench_sessions "
            "BEGIN SELECT RAISE(ABORT,'write rejected'); END",
        )):
            with self.subTest(sql=sql):
                self.db = self.root / f"extension-{n}.db"
                ensure_schema(self.db)
                with closing(sqlite3.connect(self.db)) as db:
                    db.execute(sql)
                with self.assertRaisesRegex(RuntimeError, "Incompatible"):
                    self.check()

    def test_incompatible_current_version_declarations(self):
        for n, (name, old, new) in enumerate((
            ("collab_tasks", "DEFAULT 'pending'", "DEFAULT 'failed'"),
            ("collab_jobs", "DEFAULT 0", ""),
            ("collab_calls", "payload TEXT", "payload TEXT NOT NULL"),
            ("collab_operations", "operation_id TEXT NOT NULL, body", "body TEXT NOT NULL, operation_id"),
            ("workbench_messages", ", 'cancelled'", ""),
            ("workbench_messages", "'cancelled'", "'CANCELLED'"),
            ("workbench_messages", "AUTOINCREMENT", ""),
            ("execution_sessions", ", UNIQUE(backend_scope,session_id)", ""),
            ("execution_runs", "state TEXT NOT NULL", "state TEXT NOT NULL ON CONFLICT IGNORE"),
            ("execution_domains", " REFERENCES execution_runs(run_id)", ""),
            ("collab_events", "state TEXT", "state TEXT COLLATE NOCASE"),
            ("collab_events", "PRIMARY KEY(job_id,operation_id))",
             "PRIMARY KEY(job_id,operation_id)) STRICT"),
            ("collab_events", "PRIMARY KEY(job_id,operation_id))",
             "PRIMARY KEY(job_id,operation_id)) WITHOUT ROWID"),
        )):
            with self.subTest(table=name, change=old):
                self.db = self.root / f"schema-{n}.db"
                ensure_schema(self.db)
                with closing(sqlite3.connect(self.db)) as db:
                    ddl = db.execute("SELECT sql FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
                    self.assertIn(old, ddl)
                    db.execute("DROP TABLE " + name)
                    db.execute(ddl.replace(old, new))
                with self.assertRaisesRegex(RuntimeError, "Incompatible"):
                    self.check()
