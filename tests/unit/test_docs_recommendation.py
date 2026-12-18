"""Starter settings read only synthetic Git objects; no native model is used."""
import copy
from dataclasses import replace
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import test_docs_service as fixtures
from workbench.documents.budgets import Limits
from workbench.documents.catalog import Catalog
from workbench.documents.common import DocsError
from workbench.documents.service import DocsService
from workbench.web.routes import ChatHandler


README = "README.md"
DEMO = "docs/guides/REPRODUCIBLE_DEMO_CI.md"
QA = "docs/guides/PROJECT_DOCS_QA.md"


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="c2-recommendation-")
        self.root = Path(self.temp.name).resolve(strict=True)
        self.repo = self.root / "source"
        self.repo.mkdir()
        self.env = {key: value for key, value in os.environ.items()
                    if not key.upper().startswith("GIT_")}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-q")
        self.git("config", "user.name", "C2 recommendation fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.write(README, "# Starter project\nCommitted introduction.\n")
        self.write(DEMO, "# Offline demo\nSynthetic committed instructions.\n")
        self.first = self.commit()
        self.backend = fixtures.FixtureBackend()
        self.service = DocsService(self.repo, self.root / "data", backend=self.backend)

    def tearDown(self):
        self.service.close()
        self.temp.cleanup()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, env=self.env,
                                       text=True).strip()

    def write(self, path, text):
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")

    def commit(self):
        self.git("add", ".")
        self.git("commit", "-qm", "Synthetic starter version")
        return self.git("rev-parse", "HEAD")

    def test_partial_recommendation_ignores_live_files_and_writes_nothing(self):
        (self.repo / README).write_bytes(b"\xffprivate dirty contents")
        self.write(QA, "UNCOMMITTED PRIVATE SENTINEL")
        before = copy.deepcopy(self.service.state)
        stored = self.service.path.read_bytes()
        with patch.object(self.service.catalog, "build_snapshot", side_effect=AssertionError("snapshot write")), \
                patch.object(self.backend, "status", side_effect=AssertionError("backend access")):
            result = self.service.recommendation()
        self.assertEqual(result, {"source_commit": self.first, "paths": [README, DEMO],
                                  "missing_paths": [QA]})
        self.assertEqual(self.service.state, before)
        self.assertEqual(self.service.path.read_bytes(), stored)
        self.assertFalse((self.service.catalog.data_root / "snapshots").exists())
        self.assertFalse(self.service.catalog.data_root.exists())
        self.assertFalse(self.backend.calls)
        self.assertFalse(self.service.state["authorized"])

    def test_head_is_resolved_once_and_returned_commit_remains_usable_after_it_moves(self):
        self.write(README, "# Updated project\nSecond version.\n")
        self.write(QA, "# New guide\nAvailable only at the second commit.\n")
        second = self.commit()
        self.git("update-ref", "HEAD", self.first)
        read_git = self.service.catalog._git
        resolutions = []

        def move_after_resolution(context, arguments, **kwargs):
            value = read_git(context, arguments, **kwargs)
            if arguments[0] == "rev-parse":
                resolutions.append(arguments)
                self.git("update-ref", "HEAD", second)
            return value

        with patch.object(self.service.catalog, "_git", side_effect=move_after_resolution):
            result = self.service.recommendation()
        self.assertEqual(len(resolutions), 1)
        self.assertEqual(self.git("rev-parse", "HEAD"), second)
        self.assertEqual(result["source_commit"], self.first)
        self.assertEqual(result["paths"], [README, DEMO])
        self.assertEqual(result["missing_paths"], [QA])
        created = self.service.create_collection(result["source_commit"], result["paths"])
        self.assertEqual(created["source_commit"], self.first)
        snapshot = self.service.catalog.load_snapshot(created["active_snapshot"])
        self.assertIn("Committed introduction.", snapshot["files"][0]["text"])
        self.assertFalse(created["authorized"])
        self.assertFalse(self.backend.calls)

    def test_no_committed_starter_files_is_an_explicit_failure(self):
        self.git("rm", README, DEMO)
        self.write("other.txt", "No recommended Markdown in this version.")
        self.commit()
        with self.assertRaises(DocsError) as error:
            self.service.recommendation()
        self.assertEqual(error.exception.code, "recommendation_empty")
        self.assertEqual(error.exception.status, 400)
        self.assertIn("没有可用", str(error.exception))
        self.assertIsNone(self.service.state["collection"])
        self.assertFalse(self.service.catalog.data_root.exists())
        self.assertFalse(self.backend.calls)

    def test_existing_collection_is_rejected_before_git_and_preserves_scope_and_authorization(self):
        self.service.create_collection(self.first, [README], authorize_generation=True)
        before = copy.deepcopy(self.service.state)
        stored = self.service.path.read_bytes()
        with patch.object(self.service.catalog, "_repository", side_effect=AssertionError("unexpected Git read")):
            with self.assertRaises(DocsError) as error:
                self.service.recommendation()
        self.assertEqual(error.exception.code, "collection_exists")
        self.assertEqual(error.exception.status, 409)
        self.assertEqual(self.service.state, before)
        self.assertEqual(self.service.path.read_bytes(), stored)
        self.assertFalse(self.backend.calls)

    def test_explicit_creation_still_rejects_missing_files_and_invalid_commits(self):
        before = copy.deepcopy(self.service.state)
        stored = self.service.path.read_bytes()
        with self.assertRaises(DocsError) as error:
            self.service.create_collection(self.first, [README, QA])
        self.assertEqual(error.exception.code, "source_missing")
        for commit in (None, "", "-HEAD", "HEAD\0", "a" * 201):
            with self.subTest(commit=commit), self.assertRaises(DocsError) as error:
                self.service.create_collection(commit, [README])
            self.assertEqual(error.exception.code, "invalid_commit")
        self.assertEqual(self.service.state, before)
        self.assertEqual(self.service.path.read_bytes(), stored)
        self.assertFalse(self.service.catalog.data_root.exists())
        self.assertFalse(self.backend.calls)

    def test_nonregular_starter_file_is_rejected_instead_of_reported_missing(self):
        blob = self.git("rev-parse", self.first + ":" + README)
        self.git("update-index", "--cacheinfo", "120000," + blob + "," + README)
        self.git("commit", "-qm", "Synthetic link object")
        with self.assertRaises(DocsError) as error:
            self.service.recommendation()
        self.assertEqual(error.exception.code, "source_type")
        self.assertFalse(self.service.catalog.data_root.exists())

    def test_duplicate_tree_entries_are_corruption_for_recommendation_and_creation(self):
        blob = bytes.fromhex(self.git("rev-parse", self.first + ":" + README))

        def tree_object(raw):
            return subprocess.check_output(
                ["git", "hash-object", "--literally", "-t", "tree", "-w", "--stdin"],
                cwd=self.repo, env=self.env, input=raw).decode("ascii").strip()

        guides = tree_object(b"100644 PROJECT_DOCS_QA.md\0" + blob)
        docs = tree_object(b"40000 guides\0" + bytes.fromhex(guides))
        duplicate = (b"100644 README.md\0" + blob) * 2
        tree = tree_object(duplicate + b"40000 docs\0" + bytes.fromhex(docs))
        commit = self.git("commit-tree", tree, "-m", "Synthetic duplicate-path tree")
        self.git("update-ref", "HEAD", commit)
        before = copy.deepcopy(self.service.state)
        stored = self.service.path.read_bytes()
        for read in (self.service.recommendation,
                     lambda: self.service.create_collection(commit, [README, QA])):
            with self.subTest(operation=read), self.assertRaises(DocsError) as error:
                read()
            self.assertEqual(error.exception.code, "git_object")
            self.assertEqual(self.service.state, before)
            self.assertEqual(self.service.path.read_bytes(), stored)
            self.assertFalse(self.service.catalog.data_root.exists())
            self.assertFalse(self.backend.calls)

    def test_recommendation_reuses_file_and_total_budgets_and_encoding_rejection(self):
        self.write(README, "a" * 200)
        self.write(DEMO, "b" * 200)
        self.commit()
        for name, limits in [
                ("file", replace(Limits(), max_file_bytes=100)),
                ("total", replace(Limits(), max_file_bytes=220, max_total_bytes=300)),
                ("count", replace(Limits(), max_files=1))]:
            with self.subTest(budget=name):
                catalog = Catalog(self.repo, self.root / ("budget-" + name), limits=limits)
                with self.assertRaises(DocsError) as error:
                    catalog.recommendation()
                self.assertEqual(error.exception.code, "invalid_scope" if name == "count" else "source_too_large")
                self.assertFalse(catalog.data_root.exists())
        for raw in (b"\xffinvalid UTF-8", b"text\0binary"):
            with self.subTest(raw=raw):
                (self.repo / README).write_bytes(raw)
                self.commit()
                with self.assertRaises(DocsError) as error:
                    self.service.recommendation()
                self.assertEqual(error.exception.code, "source_encoding")
        self.assertFalse(self.backend.calls)

    def test_recommendation_retains_local_git_repository_guards(self):
        self.git("config", "remote.origin.promisor", "true")
        with self.assertRaises(DocsError) as error:
            self.service.recommendation()
        self.assertEqual(error.exception.code, "git_promisor")
        self.assertFalse(self.service.catalog.data_root.exists())
        self.assertFalse(self.backend.calls)

    def test_http_recommendation_requires_same_origin_capability_and_cannot_replace_collection(self):
        service = self.service

        class Handler(ChatHandler):
            CAPABILITY_TOKEN = "c2-recommendation-token"

            def docs_service(self):
                return service

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        origin = "http://127.0.0.1:" + str(server.server_port)
        opener = build_opener(ProxyHandler({}))

        def get(headers):
            request = Request(origin + "/api/docs/recommendation", headers=headers)
            try:
                response = opener.open(request, timeout=5)
            except HTTPError as error:
                response = error
            with response:
                return response.status, json.loads(response.read())

        token = {"X-Capability-Token": Handler.CAPABILITY_TOKEN}
        try:
            self.assertEqual(get({})[0], 403)
            self.assertEqual(get(dict(token, Origin="http://evil.invalid"))[0], 403)
            self.assertEqual(get(dict(token, Host="evil.invalid"))[0], 403)
            code, result = get(dict(token, Origin=origin))
            self.assertEqual(code, 200, result)
            self.assertEqual(result, {"source_commit": self.first, "paths": [README, DEMO],
                                      "missing_paths": [QA]})
            self.assertIsNone(service.state["collection"])
            self.assertFalse(service.state["authorized"])
            service.create_collection(result["source_commit"], [README])
            stored = service.path.read_bytes()
            code, result = get(token)
            self.assertEqual(code, 409, result)
            self.assertEqual(result["code"], "collection_exists")
            self.assertEqual(service.path.read_bytes(), stored)
            self.assertFalse(self.backend.calls)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(2)


if __name__ == "__main__":
    unittest.main()
