"""REQ-019 A5. Synthetic stores only, no workbench process or external agent."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest

from workbench.collaboration.collaboration_service import CollaborationService
from workbench.desktop.existing import guard_existing, identity, initialize_existing
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.execution.service_instance import ServiceInstanceLock
from workbench.storage.database_schema import SCHEMA_VERSION, ensure_schema
from workbench.storage.web_store import connect_workbench, initialize_workbench_tables


class StoreFixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.project = self.root / "项目 A"
        self.project.mkdir()
        self.db = self.root / "本地 #1.db"


class ExistingStoreTests(StoreFixture):
    def initialize_web(self, existing):
        initialize_workbench_tables(DB_PATH=self.db,
                                    connect_workbench=lambda timeout: connect_workbench(
                                        DB_PATH=self.db, timeout=timeout),
                                    existing_only=existing)

    def test_existing_modes_do_not_provision_missing_file(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.initialize_web(True)
        self.assertFalse(self.db.exists())
        with self.assertRaises(sqlite3.OperationalError):
            CollaborationService(self.db, None, None, existing_only=True)
        self.assertFalse(self.db.exists())
        # Non-desktop callers still support the original initialization path.
        self.initialize_web(False)
        with closing(connect_workbench(DB_PATH=self.db)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM workbench_messages").fetchone()[0], 0)


@unittest.skipUnless(os.name == 'nt', 'Windows desktop handle and volume contract')
class DesktopBindingTests(StoreFixture):
    def guard(self):
        return guard_existing(self.db, identity(self.db), self.project, identity(self.project))

    def test_pinned_paths_preserve_history_and_release(self):
        for marker in ("alpha", "beta"):
            self.db = self.root / (marker + " # 原库.db")
            ensure_schema(self.db)
            with closing(connect_workbench(DB_PATH=self.db)) as db, db:
                db.execute("INSERT INTO workbench_messages (conversation_id,sender_id,recipient_id,"
                           "content,created_at,status) VALUES ('room','a','b',?,'now','completed')",
                           (marker,))
            with self.guard(), ServiceInstanceLock(self.db) as lock:
                initialize_existing(lock.database_path)
                with self.assertRaisesRegex(RuntimeError, "lock contention"):
                    with MigrationBarrier(self.db, exclusive=True):
                        self.fail("migration must not run during desktop use")
                store = CollaborationService(self.db, None, None, existing_only=True).store
                with store.transaction() as db:
                    self.assertEqual(db.execute("SELECT content FROM workbench_messages").fetchone()[0],
                                     marker)
                    db.execute("UPDATE workbench_messages SET content=content || '-ok'")
                for path in (self.db, self.project):
                    with self.assertRaises(PermissionError):
                        path.rename(self.root / "unexpected")
            with closing(connect_workbench(DB_PATH=self.db)) as db:
                self.assertEqual(db.execute("SELECT content FROM workbench_messages").fetchone()[0],
                                 marker + "-ok")
            with MigrationBarrier(self.db, exclusive=True):
                self.db.rename(self.root / (marker + ".released"))
            self.project.rename(self.root / "moved").rename(self.project)

    def test_database_ancestor_replacement_is_denied(self):
        folder = self.root / "data"
        folder.mkdir()
        self.db = folder / self.db.name
        ensure_schema(self.db)
        with self.guard():
            with self.assertRaises(PermissionError):
                folder.rename(self.root / "moved")
        folder.rename(self.root / "moved")

    def test_same_name_replacement_refused_for_project_and_database(self):
        ensure_schema(self.db)
        for path in (self.db, self.project):
            guard = self.guard()
            path.rename(self.root / ("old." + path.name))
            if path == self.db:
                ensure_schema(path)
            else:
                path.mkdir()
            with self.assertRaisesRegex(ValueError, "changed"):
                with guard:
                    self.fail("a replacement must never acquire the original binding")

    def test_reject_missing_empty_and_aliases(self):
        with self.assertRaises(FileNotFoundError):
            identity(self.db)
        self.assertFalse(self.db.exists())
        self.db.touch()
        with self.assertRaisesRegex(ValueError, "nonempty"):
            identity(self.db)
        self.assertEqual(self.db.stat().st_size, 0)
        with self.assertRaisesRegex(ValueError, "local path"):
            identity(Path("relative.db"))
        self.db.write_bytes(b"fixture")
        alias = self.root / "alias.db"
        os.link(self.db, alias)
        with self.assertRaisesRegex(ValueError, "hard links"):
            identity(self.db)

    def test_aliased_lock_rejected(self):
        ensure_schema(self.db)
        other = self.root / "other"
        other.write_bytes(b"keep")
        os.link(other, self.db.with_name(self.db.name + ".service.lock"))
        with self.assertRaisesRegex(ValueError, "sidecar"):
            with self.guard():
                self.fail("aliased sidecar")
        self.assertEqual(other.read_bytes(), b"keep")

    def test_guard_is_required_and_must_match(self):
        ensure_schema(self.db)
        with self.assertRaisesRegex(RuntimeError, "guard"):
            initialize_existing(self.db)
        other = self.root / "other.db"
        ensure_schema(other)
        with self.guard():
            with self.assertRaisesRegex(RuntimeError, "guard"):
                initialize_existing(other)
        with self.assertRaisesRegex(RuntimeError, "guard"):
            initialize_existing(self.db)

    def test_recheck_before_open_when_file_becomes_empty(self):
        ensure_schema(self.db)
        with self.guard(), ServiceInstanceLock(self.db) as lock:
            # Sharing permits normal data changes, so a file can become empty
            # even while deletion and replacement are blocked.
            self.db.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "nonempty"):
                initialize_existing(lock.database_path)
        self.assertEqual(self.db.stat().st_size, 0)

    def test_incompatible_databases_are_not_migrated_or_repaired(self):
        cases = [
            ("empty schema", "VACUUM"),
            ("legacy", "CREATE TABLE previous(name TEXT); PRAGMA user_version=1"),
            ("future", f"PRAGMA user_version={SCHEMA_VERSION + 1}"),
            ("wrong marker", f"PRAGMA user_version={SCHEMA_VERSION}"),
            ("missing column", "ALTER TABLE workbench_messages RENAME COLUMN status TO broken"),
        ]
        for index, (name, ddl) in enumerate(cases):
            with self.subTest(name=name):
                self.db = self.root / f"case-{index}.db"
                if name == "missing column":
                    ensure_schema(self.db)
                with closing(sqlite3.connect(self.db)) as db:
                    db.executescript(ddl)
                before = self.db.read_bytes()
                with self.guard(), ServiceInstanceLock(self.db) as lock:
                    with self.assertRaisesRegex(RuntimeError, "unsupported|inconsistent|Incompatible"):
                        initialize_existing(lock.database_path)
                self.assertEqual(self.db.read_bytes(), before)
                self.assertFalse(list(self.root.glob("*.backup")))
