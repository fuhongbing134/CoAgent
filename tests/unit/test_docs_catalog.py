"""C2 source boundaries, using only newly created local Git repositories."""
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from workbench.documents.budgets import Limits
from workbench.documents.catalog import Catalog
from workbench.documents.common import DocsError


@unittest.skipUnless(shutil.which("git"), "Git is required for the isolated source contracts")
class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.repo, self.data = self.root / "repo", self.root / "data"
        self.repo.mkdir()
        self.environment = {key: value for key, value in os.environ.items()
                            if not key.upper().startswith("GIT_")}
        self.environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                                GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0")
        self.git("init", "--quiet")
        self.git("config", "user.name", "C2 isolated test")
        self.git("config", "user.email", "c2@example.invalid")
        self.write("docs/guide.md", "# 等待期限\n默认等待180秒。\n配置开关为enabled。\n")
        self.first = self.commit()
        self.catalog = Catalog(self.repo, self.data)

    def git(self, *arguments):
        result = subprocess.run([shutil.which("git"), "-C", str(self.repo),
                                 "-c", "core.hooksPath=" + str(self.root / "empty-hooks"),
                                 "-c", "core.fsmonitor=false", *arguments],
                                env=self.environment, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", "replace"))
        return result.stdout.decode("utf-8").strip()

    def write(self, path, value):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(value, encoding="utf-8", newline="\n")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "--quiet", "-m", "isolated source")
        return self.git("rev-parse", "HEAD")

    def publish(self, commit=None, **kwargs):
        return self.catalog.build_snapshot(commit or self.first, ["docs/guide.md"], **kwargs)

    def test_committed_snapshot_ignores_dirty_files_and_normalizes_source_lines(self):
        self.write("docs/guide.md", "UNCOMMITTED PRIVATE SENTINEL")
        manifest = self.publish()
        loaded = self.catalog.load_snapshot(manifest["snapshot_id"])
        self.assertEqual(loaded["manifest"]["source_commit"], self.first)
        self.assertIn("180秒", loaded["files"][0]["text"])
        self.assertNotIn("SENTINEL", loaded["files"][0]["text"])
        source = self.catalog.read_source(manifest["snapshot_id"], manifest["files"][0]["file_id"], 2, 2)
        self.assertEqual(source["text"], "默认等待180秒。")
        self.assertEqual(source["path"], "docs/guide.md")

    def test_refresh_cas_scope_and_missing_version_preserve_active_and_old_source(self):
        old = self.publish()
        self.write("docs/guide.md", "# 等待期限\n默认等待300秒。\n")
        second = self.commit()
        with self.assertRaises(DocsError) as error:
            self.publish(second)
        self.assertEqual(error.exception.status, 409)
        with self.assertRaises(DocsError):
            self.publish("f" * 40, expected_snapshot=old["snapshot_id"])
        self.assertEqual(self.catalog.collection()["active_snapshot"], old["snapshot_id"])
        newer = self.publish(second, expected_snapshot=old["snapshot_id"])
        self.assertIn("300秒", self.catalog.load_snapshot(newer["snapshot_id"])["files"][0]["text"])
        self.assertIn("180秒", self.catalog.load_snapshot(old["snapshot_id"])["files"][0]["text"])
        with self.assertRaises(DocsError) as error:
            self.catalog.build_snapshot(second, ["other.md"], expected_snapshot=newer["snapshot_id"])
        self.assertEqual(error.exception.code, "scope_change")

    def test_prepare_snapshot_never_changes_active_or_publishes_a_failed_refresh(self):
        old = self.publish()
        self.write("docs/guide.md", "# 等待期限\n默认等待300秒。\n")
        newer = self.commit()
        prepared = self.catalog.build_snapshot(newer, ["docs/guide.md"], publish=False)
        self.assertEqual(self.catalog.collection()["active_snapshot"], old["snapshot_id"])
        self.assertIn("300秒", self.catalog.load_snapshot(prepared["snapshot_id"])["files"][0]["text"])
        with self.assertRaises(DocsError):
            self.catalog.build_snapshot("f" * 40, ["docs/guide.md"], publish=False)
        self.assertEqual(self.catalog.collection()["active_snapshot"], old["snapshot_id"])
        with self.assertRaises(DocsError) as error:
            self.catalog.build_snapshot(newer, ["docs/guide.md"], publish=False,
                                        expected_snapshot=old["snapshot_id"])
        self.assertEqual(error.exception.code, "snapshot_contract")
        fresh = Catalog(self.repo, self.root / "prepare-only-data")
        fresh.build_snapshot(self.first, ["docs/guide.md"], publish=False)
        self.assertIsNone(fresh.collection()["active_snapshot"])

    def test_invalid_paths_and_ranges_are_rejected_at_boundary(self):
        for path in ["../secret.md", "/docs/guide.md", "C:/secret.md", "docs\\guide.md",
                     "docs/./guide.md", "docs//guide.md", "docs/guide.txt", "docs/guide.md\0"]:
            with self.subTest(path=repr(path)), self.assertRaises(DocsError):
                self.catalog.build_snapshot(self.first, [path])
        for scope in [[], ["docs/guide.md", "DOCS/guide.md"], "docs/guide.md"]:
            with self.subTest(scope=scope), self.assertRaises(DocsError):
                self.catalog.build_snapshot(self.first, scope)
        manifest = self.publish()
        for first, last in [(True, 2), (0, 1), (2, 1), (1, 100)]:
            with self.subTest(first=first, last=last), self.assertRaises(DocsError):
                self.catalog.read_source(manifest["snapshot_id"], manifest["files"][0]["file_id"], first, last)
        with self.assertRaises(DocsError):
            self.catalog.read_source(manifest["snapshot_id"], "../guide.md", 1, 1)

    def test_git_replacement_refs_cannot_change_pinned_commit(self):
        self.write("docs/guide.md", "# 别的提交\n默认等待999秒。\n")
        other = self.commit()
        self.git("replace", self.first, other)
        result = self.publish()
        text = self.catalog.load_snapshot(result["snapshot_id"])["files"][0]["text"]
        self.assertIn("180秒", text)
        self.assertNotIn("999秒", text)

    def test_environment_overrides_are_not_inherited(self):
        with patch.dict(os.environ, {"GIT_DIR": str(self.root / "nonexistent"),
                                     "GIT_WORK_TREE": str(self.root),
                                     "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "include.path",
                                     "GIT_CONFIG_VALUE_0": str(self.root / "outside")}, clear=False):
            self.assertEqual(self.publish()["source_commit"], self.first)

    def test_external_config_and_alternate_object_sources_are_rejected(self):
        outside = self.root / "external-config"
        outside.write_text("[user]\nname = SENTINEL\n", encoding="utf-8")
        self.git("config", "include.path", str(outside))
        with self.assertRaises(DocsError) as error:
            self.publish()
        self.assertEqual(error.exception.code, "git_include")
        self.git("config", "--unset", "include.path")
        alternates = self.repo / ".git" / "objects" / "info" / "alternates"
        alternates.parent.mkdir(exist_ok=True)
        alternates.write_text(str(self.root / "outside-objects"), encoding="utf-8")
        with self.assertRaises(DocsError) as error:
            self.publish()
        self.assertEqual(error.exception.code, "git_alternates")

    def test_partial_clone_configuration_and_promisor_packs_are_refused(self):
        for key, value in [("remote.origin.promisor", "true"),
                           ("remote.origin.partialclonefilter", "blob:none"),
                           ("extensions.partialclone", "origin")]:
            with self.subTest(key=key):
                self.git("config", key, value)
                with self.assertRaises(DocsError) as error:
                    self.publish()
                self.assertEqual(error.exception.code, "git_promisor")
                self.git("config", "--unset", key)
        pack = self.repo / ".git" / "objects" / "pack" / ("pack-" + "1" * 40 + ".promisor")
        pack.write_text("", encoding="utf-8")
        with self.assertRaises(DocsError) as error:
            self.publish()
        self.assertEqual(error.exception.code, "git_promisor")

    def test_complete_local_git_guard_denies_transports_and_missing_objects(self):
        command, environment = self.catalog._repository()
        self.assertEqual(environment["GIT_ALLOW_PROTOCOL"], "")
        self.assertEqual(environment["GIT_PROTOCOL_FROM_USER"], "0")
        self.assertIn("protocol.allow=never", command)
        self.git("config", "remote.origin.url", str(self.root / "not-an-authorized-object-source"))
        blob = self.git("rev-parse", self.first + ":docs/guide.md")
        loose = self.repo / ".git" / "objects" / blob[:2] / blob[2:]
        self.assertTrue(loose.is_relative_to(self.root))
        loose.chmod(stat.S_IREAD | stat.S_IWRITE)
        loose.unlink()
        with self.assertRaises(DocsError) as error:
            self.publish()
        self.assertEqual(error.exception.code, "git_object")
        self.assertIsNone(self.catalog.collection()["active_snapshot"])

    def test_linked_worktree_reads_its_verified_common_object_directory(self):
        worktree = self.root / "linked"
        self.git("worktree", "add", "--quiet", "--detach", str(worktree), self.first)
        linked_catalog = Catalog(worktree, self.root / "linked-data")
        manifest = linked_catalog.build_snapshot(self.first, ["docs/guide.md"])
        self.assertEqual(manifest["source_commit"], self.first)
        self.assertIn("180秒", linked_catalog.load_snapshot(manifest["snapshot_id"])["files"][0]["text"])

    @unittest.skipUnless(os.name == "nt", "Windows short path spelling")
    def test_linked_worktree_accepts_short_name_for_same_marker(self):
        import ctypes

        worktree = self.root / "linked worktree with long name"
        self.git("worktree", "add", "--quiet", "--detach", str(worktree), self.first)
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(worktree), buffer, len(buffer))
        self.assertTrue(0 < length < len(buffer))
        short = Path(buffer.value)
        if short.name == worktree.name:
            self.skipTest("8.3 names disabled on this volume")
        self.assertTrue((short / ".git").samefile(worktree / ".git"))
        catalog = Catalog(short, self.root / "short-data")
        snapshot = catalog.build_snapshot(self.first, ["docs/guide.md"])
        self.assertEqual(snapshot["source_commit"], self.first)

    def test_linked_worktree_rejects_wrong_missing_and_hardlinked_backlinks(self):
        worktree = self.root / "linked"
        self.git("worktree", "add", "--quiet", "--detach", str(worktree), self.first)
        marker = worktree / ".git"
        backlink = self.repo / ".git" / "worktrees" / "linked" / "gitdir"
        other = self.root / "other-marker"
        other.write_bytes(marker.read_bytes())
        catalog = Catalog(worktree, self.root / "linked-data")
        for target in (other, self.root / "missing"):
            with self.subTest(target=target):
                backlink.write_text(str(target) + "\n", encoding="utf-8")
                with self.assertRaises(DocsError) as error:
                    catalog.build_snapshot(self.first, ["docs/guide.md"])
                self.assertEqual((error.exception.code, error.exception.status), ("git_metadata", 503))
        alias = self.root / "hardlink"
        alias.hardlink_to(other)
        backlink.write_text(str(alias) + "\n", encoding="utf-8")
        with self.assertRaises(DocsError) as error:
            catalog.build_snapshot(self.first, ["docs/guide.md"])
        self.assertEqual(error.exception.code, "path_alias")
        self.assertIsNone(catalog.collection()["active_snapshot"])

    def test_symlink_and_submodule_git_modes_cannot_be_read_as_markdown(self):
        blob = self.git("hash-object", "docs/guide.md")
        self.git("update-index", "--add", "--cacheinfo", "120000," + blob + ",link.md")
        self.git("update-index", "--add", "--cacheinfo", "160000," + self.first + ",sub.md")
        self.git("commit", "--quiet", "-m", "restricted modes")
        commit = self.git("rev-parse", "HEAD")
        for path in ["link.md", "sub.md"]:
            with self.subTest(path=path), self.assertRaises(DocsError) as error:
                self.catalog.build_snapshot(commit, [path])
            self.assertEqual(error.exception.code, "source_type")

    def test_encoding_and_resource_limits_refuse_instead_of_truncating(self):
        self.catalog = Catalog(self.repo, self.data, limits=replace(Limits(), max_file_bytes=8))
        with self.assertRaises(DocsError) as error:
            self.publish()
        self.assertEqual(error.exception.code, "source_too_large")
        self.assertIsNone(self.catalog.collection()["active_snapshot"])
        (self.repo / "docs/guide.md").write_bytes(b"\xff\xfeinvalid")
        bad = self.commit()
        self.catalog = Catalog(self.repo, self.data)
        with self.assertRaises(DocsError) as error:
            self.publish(bad)
        self.assertEqual(error.exception.code, "source_encoding")

    def test_snapshot_count_and_tampering_preserve_explicit_failure(self):
        self.catalog = Catalog(self.repo, self.data, limits=replace(Limits(), max_snapshots=1))
        manifest = self.publish()
        self.write("docs/guide.md", "# 更新\n新的资料。\n")
        second = self.commit()
        with self.assertRaises(DocsError) as error:
            self.publish(second, expected_snapshot=manifest["snapshot_id"])
        self.assertEqual(error.exception.code, "snapshot_limit")
        self.assertEqual(self.catalog.collection()["active_snapshot"], manifest["snapshot_id"])
        target = self.data / "snapshots" / manifest["snapshot_id"] / "files" / (manifest["files"][0]["file_id"] + ".txt")
        target.write_text("TAMPERED", encoding="utf-8")
        with self.assertRaises(DocsError) as error:
            self.catalog.load_snapshot(manifest["snapshot_id"])
        self.assertEqual(error.exception.code, "state_corrupt")

    def test_manifest_mutation_cannot_relabel_snapshot(self):
        manifest = self.publish()
        target = self.data / "snapshots" / manifest["snapshot_id"] / "manifest.json"
        value = json.loads(target.read_text(encoding="utf-8"))
        value["source_commit"] = "f" * 40
        target.write_text(json.dumps(value), encoding="utf-8")
        with self.assertRaises(DocsError) as error:
            self.catalog.load_snapshot(manifest["snapshot_id"])
        self.assertEqual(error.exception.code, "state_corrupt")

    def test_data_root_must_not_write_inside_source(self):
        with self.assertRaises(DocsError) as error:
            Catalog(self.repo, self.repo / "state")
        self.assertEqual(error.exception.code, "data_scope")


if __name__ == "__main__":
    unittest.main()
