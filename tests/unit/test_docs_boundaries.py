"""Persistence/error regressions from independent C2 review; synthetic data only."""
import copy
import json
from unittest.mock import patch
import unittest

import test_docs_service as fixtures
from workbench.documents.answers import parse_result
from workbench.documents.answers import validate_answer
from workbench.documents.common import DocsError, atomic_json, canonical
from workbench.documents.generation import GenerationResult
from workbench.documents.retrieval import retrieve
from workbench.documents.service import DocsService


class BoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.ServiceTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixtures.ServiceTests.tearDownClass()

    def setUp(self):
        self.case = fixtures.ServiceTests(methodName="runTest")
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def test_corrupt_authorization_or_repository_binding_never_sends_summary(self):
        for key, value in (("authorized", "true"), ("collection_id", "d" * 64)):
            service = self.case.service
            original = copy.deepcopy(service.state)
            service.close()
            broken = copy.deepcopy(original)
            if key == "authorized":
                broken[key] = value
            else:
                broken["collection"][key] = value
            atomic_json(service.path, broken)
            backend = fixtures.FixtureBackend()
            with self.assertRaises(DocsError):
                DocsService(self.case.repo, self.case.data, backend=backend)
            self.assertFalse(backend.calls)
            atomic_json(service.path, original)
            self.case.service = DocsService(self.case.repo, self.case.data, backend=self.case.backend)

    def test_escaped_invalid_unicode_is_rejected_at_model_boundary(self):
        for code in ("answer_invalid", "summary_invalid"):
            with self.assertRaises(DocsError) as error:
                parse_result('{"text":"\\ud800"}', 1024, code)
            self.assertEqual(error.exception.code, code)
        with self.assertRaises(DocsError):
            self.case.ask("\ud800")
        self.assertFalse(self.case.service.closed)
        self.assertEqual(self.case.ask("等待期限？")["status"], "answered")

    def test_state_larger_than_old_read_limit_remains_readable_with_current_budget(self):
        service = self.case.service
        # Explicit size fixture, not a model answer or a real user-history sample.
        with service.lock:
            service.state["size_fixture"] = "x" * (9 * 1024 * 1024)
            service._save()
        service.close()
        self.case.service = DocsService(self.case.repo, self.case.data, backend=self.case.backend)
        self.assertEqual(len(self.case.service.state["size_fixture"]), 9 * 1024 * 1024)
        before = self.case.service.path.read_bytes()
        with self.case.service.lock:
            self.case.service.state["size_fixture"] = "x" * self.case.service.limits.state_bytes
            with self.assertRaises(DocsError) as error:
                self.case.service._save()
        self.assertEqual(error.exception.code, "state_capacity")
        self.assertEqual(self.case.service.path.read_bytes(), before)
        self.assertFalse(self.case.service.closed)

    def test_interrupted_question_is_visible_as_failed_after_restart(self):
        service = self.case.service
        state = copy.deepcopy(service.state)
        cid = state["active_conversation_id"]
        conversation = state["conversations"][cid]
        state["requests"]["interrupted"] = {"request_id": "interrupted", "conversation_id": cid,
            "snapshot_id": conversation["snapshot_id"], "scope_digest": conversation["scope_digest"],
            "question": "等待期限？", "status": "generating_answer"}
        state["active_request_id"] = conversation["active_request_id"] = "interrupted"
        service.close()
        atomic_json(service.path, state)
        self.case.service = DocsService(self.case.repo, self.case.data, backend=self.case.backend)
        request = self.case.service.request("interrupted")
        turns = self.case.service.conversation(cid)["turns"]
        self.assertEqual(request["status"], "failed")
        self.assertEqual(turns[-1]["status"], "failed")
        self.assertFalse(turns[-1]["validated"])
        self.assertFalse(self.case.backend.calls)

    def test_near_capacity_rejects_before_generation_and_preserves_history(self):
        service = self.case.service
        # Explicit storage-size fixture. A valid raw answer can expand into
        # host citations stored in both the request and the visible turn.
        with service.lock:
            current = len(canonical(service.state).encode("utf-8"))
            service.state["size_fixture"] = "x" * (service.limits.state_bytes - current - 230 * 1024)
            service._save()
        before = service.path.read_bytes()
        self.assertGreater(service.limits.state_bytes - len(before), 213000)
        with self.assertRaises(DocsError) as error:
            self.case.ask("等待期限？", "near-capacity")
        self.assertEqual(error.exception.code, "state_capacity")
        self.assertEqual(service.path.read_bytes(), before)
        self.assertIsNone(service.collection()["active_request_id"])
        self.assertFalse(self.case.backend.calls)
        self.assertNotIn("near-capacity", service.state["requests"])

    def test_legal_quote_expansion_saves_with_space_and_refresh_preserves_reserve(self):
        self.case.service.close()
        (self.case.repo / "capacity.md").write_text("# 合成容量资料\n" + "a" * 600 + "\n", encoding="utf-8")
        self.case.git("add", "capacity.md")
        self.case.git("commit", "-qm", "synthetic citation capacity")
        commit = self.case.git("rev-parse", "HEAD")
        self.case.service = DocsService(self.case.repo, self.case.data / "expansion", backend=self.case.backend)
        service = self.case.service
        service.create_collection(commit, ["capacity.md"], authorize_generation=True)
        snapshot = service.catalog.load_snapshot(service.collection()["active_snapshot"])
        packet = retrieve(snapshot, "a" * 600)
        value = {"schema_version": 1, "status": "answered", "statements": [{"text": "合成引用扩展",
            "evidence_refs": [{"chunk_id": packet[0]["chunk_id"], "quote": "a" * n} for n in range(1, 201)]}], "limitations": []}
        raw = canonical(value)
        answer = validate_answer(raw, packet, snapshot["manifest"]["snapshot_id"])
        self.assertLess(len(raw.encode("utf-8")), service.limits.result_bytes)
        self.assertLess(len(canonical(answer).encode("utf-8")), 4 * service.limits.result_bytes)
        self.assertGreater(2 * len(canonical(answer).encode("utf-8")), 230 * 1024)
        with patch.object(self.case.backend, "generate", return_value=GenerationResult(raw, True, True)) as generate:
            result = self.case.ask("a" * 600, "legal-expansion")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(generate.call_count, 1)
        self.assertEqual(len(result["citations"]), 200)
        with service.lock:
            service.state["requests"]["held"] = {"reserved_bytes": service.limits.state_bytes}
            service.state["active_request_id"] = "held"
        before = service.path.read_bytes()
        try:
            with self.assertRaises(DocsError) as error:
                service.refresh(commit, service.collection()["active_snapshot"])
            self.assertEqual(error.exception.code, "state_capacity")
            self.assertEqual(service.path.read_bytes(), before)
        finally:
            with service.lock:
                service.state["active_request_id"] = None
                service.state["requests"].pop("held")

    def test_catalog_constructor_failure_does_not_leak_owner_lock(self):
        service = self.case.service
        service.close()
        with patch("workbench.documents.service.Catalog", side_effect=ValueError("fixture init failure")):
            with self.assertRaises(ValueError):
                DocsService(self.case.repo, self.case.data, backend=self.case.backend)
        self.case.service = DocsService(self.case.repo, self.case.data, backend=self.case.backend)
        self.assertFalse(self.case.service.closed)

    def test_thread_start_failure_cannot_leave_the_collection_busy(self):
        with patch("workbench.documents.service.threading.Thread.start", side_effect=RuntimeError("fixture capacity")):
            result = self.case.ask("等待期限？", wait=False)
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error_code"], "thread_start_failed")
        self.assertIsNone(self.case.service.collection()["active_request_id"])
        self.assertFalse(self.case.backend.calls)
        self.assertEqual(self.case.ask("等待期限？", "next")["status"], "answered")


if __name__ == "__main__":
    unittest.main()
