"""Daily C2 setup and local Git metadata. No real database, profile or model."""
from datetime import datetime
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tests.unit import test_docs_catalog as fixtures
from workbench.documents import startup
from workbench.documents.catalog import Catalog
from workbench.documents.common import DocsError
from workbench.documents.generation import NativeBackend


@unittest.skipUnless(shutil.which("git"), "Local Git required")
class StartupVersionTests(unittest.TestCase):
    def setUp(self):
        case = self.case = fixtures.CatalogTests()
        self.addCleanup(case.doCleanups)
        case.setUp()

    def test_frozen_branch_detached_head_and_no_working_copy_fallback(self):
        c = self.case
        c.git("checkout", "-qb", "feature/guide")
        head = startup.capture(c.repo)
        self.assertEqual(head, {"source_commit": c.first, "branch": "feature/guide"})
        c.git("checkout", "--detach", "-q", c.first)
        self.assertEqual(c.catalog.head(), {"source_commit": c.first, "branch": None})
        c.write("docs/guide.md", "dirty")
        info = c.catalog.inspect(head["source_commit"], ["docs/guide.md"])
        self.assertNotEqual(info["hashes"]["docs/guide.md"], hashlib.sha256(b"dirty").hexdigest())
        self.assertFalse(c.data.exists())

    def test_moving_head_and_invalid_source_never_claim_a_version(self):
        c = self.case
        read = c.catalog._git
        branches = iter([b"refs/heads/a", b"refs/heads/b"])

        def move(context, args, **kwargs):
            return next(branches) if args[0] == "symbolic-ref" else read(context, args, **kwargs)

        with patch.object(c.catalog, "_git", side_effect=move), self.assertRaises(DocsError) as failure:
            c.catalog.head()
        self.assertEqual(failure.exception.code, "head_changed")
        self.assertEqual(startup.capture(c.repo / "docs"), {})
        self.assertEqual(startup.capture("relative"), {})
        with patch("workbench.documents.catalog.time.monotonic", side_effect=[0, 16]):
            self.assertEqual(startup.capture(c.repo), {})
        self.assertFalse(c.data.exists())

    def test_inspect_only_selected_paths_and_reuse_tree_within_one_read(self):
        c = self.case
        c.environment["GIT_COMMITTER_DATE"] = "2025-06-01T09:40:00+08:00"
        c.write("docs/one[2].md", "source")
        c.commit()
        c.environment["GIT_COMMITTER_DATE"] = "2025-06-02T09:40:00+08:00"
        c.write("docs/one2.md", "unrelated")
        commit = c.commit()
        paths = ["docs/guide.md", "docs/missing.md", "docs/one[2].md"]
        with patch.object(c.catalog, "_object", wraps=c.catalog._object) as read:
            value = c.catalog.inspect("HEAD", paths, allow_missing=True)
            self.assertEqual(sum(call.args[2] == "tree" for call in read.call_args_list), 2)
        self.assertEqual(value["source_commit"], commit)
        self.assertEqual(value["paths"], [paths[0], paths[2]])
        self.assertEqual(value["missing_paths"], [paths[1]])
        self.assertEqual(value["hashes"][paths[2]], hashlib.sha256(b"source").hexdigest())
        self.assertEqual(datetime.fromisoformat(value["updated_at"]),
                         datetime.fromisoformat("2025-06-01T09:40:00+08:00"))
        with self.assertRaises(DocsError) as failure:
            c.catalog.inspect(commit, paths)
        self.assertEqual(failure.exception.code, "source_missing")
        self.assertFalse(c.data.exists())

    def test_unknown_date_and_missing_git_do_not_prevent_history(self):
        c = self.case
        (c.repo / ".git/shallow").write_text(c.first + "\n", encoding="ascii")
        info = c.catalog.inspect(c.first, ["docs/guide.md"])
        self.assertIsNone(info["updated_at"])
        snap = c.publish()
        old = Catalog(c.repo, c.data, git_executable=c.root / "missing-git")
        self.assertEqual(old.load_snapshot(snap["snapshot_id"])["manifest"], snap)
        with self.assertRaises(DocsError) as failure:
            old.head()
        self.assertEqual(failure.exception.code, "git_unavailable")

    def test_batch_reads_are_bounded_and_repeated_independently_for_publication(self):
        c = self.case
        text = "\nbytes\n" + "b" * 40 + " blob 0\n\n"
        paths = [f"docs/item-{i}.md" for i in range(25)]
        for name in paths:
            c.write(name, text)
        commit = c.commit()
        with patch.object(c.catalog, "_git", wraps=c.catalog._git) as read:
            info = c.catalog.inspect(commit, paths)
            self.assertFalse(c.data.exists())
            manifest = c.catalog.build_snapshot(commit, paths)
        batched = [call.args[1][1] for call in read.call_args_list
                   if call.kwargs.get("data", b"").count(b"\n") == 25]
        self.assertEqual(batched, ["--batch-check", "--batch"] * 2)
        self.assertEqual(info["hashes"], {f["path"]: f["raw_sha256"] for f in manifest["files"]})
        self.assertEqual(set(info["hashes"].values()), {hashlib.sha256(text.encode()).hexdigest()})

    def test_reject_malformed_git_frames_and_check_aggregate_before_fetch(self):
        catalog = self.case.catalog
        context = catalog._repository()
        oid = hashlib.sha1(b"blob 3\0abc").hexdigest()
        header = f"{oid} blob 3\n".encode()
        wrong = f"{'1' * 40} blob 3\n".encode()
        for metadata, body in [(wrong, wrong + b"abc\n"), (header, wrong + b"abc\n"),
                               (header, header + b"abc"), (header, header + b"abc\nextra"),
                               (header, header + b"abd\n"), (header * 2, b"")]:
            with self.subTest(body=body), patch.object(catalog, "_git", side_effect=[metadata, body]):
                with self.assertRaises(DocsError) as error:
                    catalog._objects(context, [oid], "blob", 3, 6)
                self.assertEqual(error.exception.code, "git_object")
        with patch.object(catalog, "_git", return_value=header * 2) as read, self.assertRaises(DocsError) as error:
            catalog._objects(context, [oid, oid], "blob", 3, 5)
        self.assertEqual((error.exception.code, read.call_count), ("source_too_large", 1))


class DeploymentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve(strict=True)
        self.repo, self.old = self.root / "project", self.root / "legacy"
        self.repo.mkdir()
        self.old.mkdir()
        (self.old / "questions.json").write_bytes(b"STATE_NOT_TO_BE_READ_BY_DEPLOYMENT")
        self.db = self.repo / "fixture.db"
        self.db.write_bytes(b"identity only")
        self.identity = self.db.stat().st_dev, self.db.stat().st_ino
        self.local = self.root / "local"
        self.env = {"LOCALAPPDATA": str(self.local), "AGENT_TEXT_CHAT_ROOT": str(self.root / "api"),
                    "AGENT_DOCS_CODEX_EXE": str(self.root / "does-not-exist.exe")}

    def resolve(self, **extra):
        return startup.resolve(self.repo, self.repo, self.db, self.identity, env=dict(self.env, **extra))

    def register(self):
        startup.register(self.repo, self.repo, self.db, self.old, self.root / "approved.exe", env=self.env)

    def test_default_partition_stable_distinct_and_no_write(self):
        settings = self.resolve()
        self.assertEqual(settings.root.parent, self.local / "CoAgent/docs-qa")
        self.assertFalse(settings.allow_legacy)
        self.assertEqual(self.resolve(), settings)
        other = self.root / "other"
        other.mkdir()
        second = startup.resolve(self.repo, other, self.db, self.identity, env=self.env)
        self.assertNotEqual(settings.root, second.root)
        self.assertNotEqual(settings.workbench_id, second.workbench_id)
        self.assertFalse(self.local.exists())

    def test_explicit_root_not_a_registration_and_invalid_locations_never_fall_back(self):
        settings = self.resolve(AGENT_DOCS_DATA_ROOT=str(self.old))
        self.assertEqual(settings.root, self.old)
        self.assertFalse(settings.allow_legacy)
        new = self.root / "fresh"
        with self.assertRaises(DocsError):
            self.resolve(AGENT_DOCS_DATA_ROOT=str(new))
        self.assertEqual(self.resolve(AGENT_DOCS_DATA_ROOT=str(new), AGENT_DOCS_CREATE="1").root, new)
        self.assertFalse(new.exists())
        (new / "catalog").mkdir(parents=True)
        with self.assertRaises(DocsError) as error:
            self.resolve(AGENT_DOCS_DATA_ROOT=str(new), AGENT_DOCS_CREATE="1")
        self.assertEqual(error.exception.code, "data_missing")
        for bad in ["", "relative", self.repo, self.repo / "nested", self.root, self.db,
                    self.root / "api/nested", self.local / "CoAgent/text-chat"]:
            with self.subTest(bad=bad), self.assertRaises(DocsError):
                self.resolve(AGENT_DOCS_DATA_ROOT=str(bad), AGENT_DOCS_CREATE="1")

    def test_registration_and_independent_overrides(self):
        self.register()
        self.env.pop("AGENT_DOCS_CODEX_EXE")
        selected = self.resolve()
        self.assertTrue(selected.allow_legacy)
        self.assertEqual(selected.root, self.old)
        self.assertEqual(selected.executable, str(self.root / "approved.exe"))
        fresh = self.root / "different"
        fresh.mkdir()
        override = self.resolve(AGENT_DOCS_DATA_ROOT=str(fresh), AGENT_DOCS_CODEX_EXE=str(self.root / "override"))
        self.assertFalse(override.allow_legacy)
        self.assertEqual(override.root, fresh)
        self.assertEqual(override.executable, str(self.root / "override"))
        self.assertEqual((self.old / "questions.json").read_bytes(), b"STATE_NOT_TO_BE_READ_BY_DEPLOYMENT")
        self.assertFalse((self.old / "owner.service.lock").exists())
        self.assertFalse((self.root / "api").exists())

    def test_replaced_source_and_corrupt_registration_never_claim_old_state(self):
        source = self.root / "other-project"
        source.mkdir()
        startup.register(self.repo, source, self.db, self.old, env=self.env)
        source.rename(self.root / "retained-project")
        source.mkdir()
        with self.assertRaises(DocsError) as error:
            startup.resolve(self.repo, source, self.db, self.identity, env=self.env)
        self.assertEqual(error.exception.code, "registration_invalid")
        self.register()
        for path in (self.local / "CoAgent/docs-qa/registrations").glob("*.json"):
            path.write_bytes(b"broken")
        with self.assertRaises(DocsError) as error:
            self.resolve()
        self.assertEqual(error.exception.code, "state_corrupt")

    def test_web_entry_passes_frozen_head_and_identity_to_one_lazy_service(self):
        import web_chat
        self.register()
        settings = self.resolve()
        head = {"source_commit": "d" * 40, "branch": "demo"}
        with patch.multiple(web_chat, PROJECT_DIR=self.repo, DB_PATH=self.db,
                            SERVICE_DATABASE_IDENTITY=self.identity, SERVICE_INSTANCE_ID="fixture",
                            DOCS_SOURCE=self.repo, DOCS_STARTUP=head, DOCS_SERVICE=None), \
                patch.dict(os.environ, self.env, clear=True), \
                patch("workbench.documents.service.DocsService") as service:
            self.assertIs(web_chat.docs_service(), web_chat.docs_service())
            service.assert_called_once()
            self.assertEqual(service.call_args.args, (self.repo, self.old))
            options = service.call_args.kwargs
            self.assertEqual(options["workbench_id"], settings.workbench_id)
            self.assertTrue(options["allow_legacy"])
            self.assertIs(options["startup"], head)
            self.assertEqual(options["backend"].executable, settings.executable)
        self.assertFalse((self.old / "owner.service.lock").exists())

    def test_registered_directory_or_database_replaced(self):
        self.register()
        self.old.rename(self.root / "preserved")
        with self.assertRaises(DocsError):
            self.resolve(AGENT_DOCS_CREATE="1")
        with self.assertRaises(DocsError):
            self.resolve(AGENT_DOCS_DATA_ROOT=str(self.root / "project/../legacy"), AGENT_DOCS_CREATE="1")
        self.old.mkdir()
        (self.old / "questions.json").write_bytes(b"other")
        with self.assertRaises(DocsError) as error:
            self.resolve()
        self.assertEqual(error.exception.code, "registration_invalid")
        self.db.rename(self.root / "backup")
        with self.assertRaises(DocsError):
            self.resolve()
        self.db.write_bytes(b"replacement")
        with self.assertRaises(DocsError) as error:
            self.resolve()
        self.assertEqual(error.exception.code, "workbench_identity")
        self.identity = self.db.stat().st_dev, self.db.stat().st_ino
        with self.assertRaises(DocsError) as error:
            self.resolve()
        self.assertEqual(error.exception.code, "registration_invalid")

    def test_unavailable_explicit_cli_never_silently_uses_chat(self):
        env = {"CODEX_HOME": str(self.root / "empty-profile"), "CODEX_CLI": "ordinary-chat"}
        with patch("shutil.which", side_effect=AssertionError("PATH fallback")):
            for path in ("", "relative", str(self.root / "missing.exe")):
                settings = self.resolve(AGENT_DOCS_CODEX_EXE=path)
                backend = NativeBackend(self.db, "fixture", None, settings.root, environment=env,
                                        executable=settings.executable)
                status = backend.status()
                self.assertFalse(status["available"])
                self.assertIn("专用 Codex", status["reason"])
                self.assertNotIn(str(self.root), status["reason"])
                self.assertEqual(env["CODEX_CLI"], "ordinary-chat")
            unknown = self.root / "unrecognized.exe"
            unknown.write_bytes(b"fixture without executable content")
            settings = self.resolve(AGENT_DOCS_CODEX_EXE=str(unknown))
            backend = NativeBackend(self.db, "fixture", None, settings.root, environment=env,
                                    executable=settings.executable)
            reason = backend.status()["reason"]
            self.assertIn("版本尚无匹配" if os.name == "nt" else "Windows", reason)
            self.assertNotIn(str(unknown), reason)
        self.env.pop("AGENT_DOCS_CODEX_EXE")
        with patch("shutil.which", return_value=str(self.root / "approved.exe")):
            settings = self.resolve()
        with patch("workbench.documents.generation.availability", return_value={"available": True}) as check:
            backend = NativeBackend(self.db, "fixture", None, settings.root, environment=env,
                                    executable=settings.executable)
            self.assertTrue(backend.status()["available"])
            check.assert_called_once_with(str(self.root / "approved.exe"), env)
