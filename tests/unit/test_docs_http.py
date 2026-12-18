"""Live loopback HTTP routes with synthetic Git sources and an offline backend."""
from http.server import ThreadingHTTPServer
import json
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import build_opener, ProxyHandler, Request

import test_docs_service as fixtures
from workbench.web.routes import ChatHandler


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures.ServiceTests.setUpClass()

    @classmethod
    def tearDownClass(cls):
        fixtures.ServiceTests.tearDownClass()

    def setUp(self):
        self.case = fixtures.ServiceTests(methodName="runTest")
        self.case.setUp()
        service = self.case.service

        class Handler(ChatHandler):
            CAPABILITY_TOKEN = "c2-fixture-token"

            def docs_service(self):
                return service

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.origin = "http://127.0.0.1:" + str(self.server.server_port)
        self.opener = build_opener(ProxyHandler({}))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)
        self.case.tearDown()

    def api(self, path, body=None, *, token=True, origin=None, raw=None, extra_headers=None):
        headers = {"X-Capability-Token": "c2-fixture-token"} if token else {}
        data = raw if raw is not None else json.dumps(body).encode() if body is not None else None
        if data is not None:
            headers.update({"Content-Type": "application/json", "Origin": origin or self.origin})
        if extra_headers:
            headers.update(extra_headers)
        request = Request(self.origin + path, data=data, headers=headers)
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        with response:
            text = response.read().decode()
            return response.status, json.loads(text) if response.headers.get_content_type() == "application/json" else text

    def test_all_document_data_requires_same_origin_capability(self):
        for path in ("/api/docs/collection", "/api/docs/conversations/unknown", "/api/docs/citations/unknown"):
            with self.subTest(path=path):
                code, value = self.api(path, token=False)
                self.assertEqual(code, 403)
                self.assertNotIn("180", json.dumps(value))
        self.assertEqual(self.api("/api/docs/conversations", {}, origin="http://evil.invalid")[0], 403)
        self.assertEqual(self.api("/api/docs/collection", extra_headers={"Host": "evil.invalid"})[0], 403)
        self.assertFalse(self.case.backend.calls)

    def test_unknown_fields_duplicate_json_and_wrong_shapes_are_rejected(self):
        self.assertEqual(self.api("/api/docs/conversations", {"source_message_id": 9})[0], 400)
        self.assertEqual(self.api("/api/docs/authorization", raw=b'{"authorize_generation":false,"authorize_generation":true}')[0], 422)
        _, state = self.api("/api/docs/collection")
        revision = state["revision"]
        for args, status, reason in (
                ({"authorize_generation": "yes", "expected_revision": revision}, 400, "authorization"),
                ({"authorize_generation": False}, 400, "request_fields"),
                ({"authorize_generation": False, "expected_revision": None}, 400, "revision"),
                ({"authorize_generation": False, "expected_revision": revision - 1}, 409, "stale")):
            with self.subTest(args=args):
                code, error = self.api("/api/docs/authorization", args)
                self.assertEqual((code, error["code"]), (status, reason))
        self.assertEqual(self.api("/api/docs/collection")[1], state)
        self.assertFalse(self.case.backend.calls)

    def test_ordinary_routes_cannot_read_or_create_reserved_sources(self):
        for path in ("/api/messages?conversation_id=docs:reserved", "/api/settings?conversation_id=docs:reserved"):
            self.assertEqual(self.api(path)[0], 403)
        self.assertEqual(self.api("/api/messages", {"conversation_id": "docs:reserved", "content": "fake metadata"})[0], 403)
        self.assertFalse(self.case.backend.calls)

    def test_http_question_polling_and_old_citation_do_not_repost(self):
        _, collection = self.api("/api/docs/collection")
        body = {"question": "默认等待期限？", "conversation_id": collection["active_conversation_id"],
                "snapshot_id": collection["active_snapshot"], "request_id": "http-question",
                "expected_revision": collection["revision"]}
        code, result = self.api("/api/docs/questions", body)
        self.assertEqual(code, 202)
        until = time.monotonic() + 5
        while result["status"] in {"preparing_context", "summarizing", "generating_answer"} and time.monotonic() < until:
            time.sleep(.02)
            code, result = self.api("/api/docs/questions/http-question")
        self.assertEqual(result["status"], "answered", result)
        self.assertEqual(len(self.case.backend.calls), 1)
        citation = result["citations"][0]
        _, source = self.api("/api/docs/citations/" + citation["citation_id"])
        self.assertIn("180", source["text"])
        self.assertEqual(source["source_commit"], self.case.a)
        self.assertEqual(self.api("/api/docs/questions", body)[0], 202)
        self.assertEqual(len(self.case.backend.calls), 1)

    def test_http_refresh_uses_new_conversation_and_old_is_readonly(self):
        _, a = self.api("/api/docs/collection")
        check = {"mode": "current", "commit": self.case.b, "paths": [], "expected_revision": a["revision"]}
        code, preview = self.api("/api/docs/preview", check)
        self.assertEqual(code, 200, preview)
        self.assertEqual(preview["modified"], ["guide.md"])
        update = dict(check, preview_id=preview["preview_id"])
        code, b = self.api("/api/docs/refresh", update)
        self.assertEqual(code, 200, b)
        self.assertNotEqual(a["active_conversation_id"], b["active_conversation_id"])
        _, old = self.api("/api/docs/conversations/" + a["active_conversation_id"])
        self.assertTrue(old["readonly"])
        self.assertEqual(self.api("/api/docs/questions", {"question": "等待期限？", "request_id": "old",
            "conversation_id": a["active_conversation_id"], "snapshot_id": a["active_snapshot"],
            "expected_revision": a["revision"]})[0], 409)
        self.assertEqual(self.api("/api/docs/refresh", update)[0], 409)
        self.assertFalse(b["authorized"])
        self.assertFalse(self.case.backend.calls)

    def test_explicit_authorization_can_be_revoked_and_restored(self):
        _, initial = self.api("/api/docs/collection")
        code, state = self.api("/api/docs/authorization", {"authorize_generation": False,
                                                         "expected_revision": initial["revision"]})
        self.assertEqual(code, 200)
        self.assertFalse(state["authorized"])
        self.assertEqual(self.api("/api/docs/questions", {"question": "等待期限？", "request_id": "denied",
            "conversation_id": state["active_conversation_id"], "snapshot_id": state["active_snapshot"],
            "expected_revision": state["revision"]})[0], 403)
        code, state = self.api("/api/docs/authorization", {"authorize_generation": True,
                                                         "expected_revision": state["revision"]})
        self.assertEqual(code, 200)
        self.assertTrue(state["authorized"])
        self.assertFalse(self.case.backend.calls)


if __name__ == "__main__":
    unittest.main()
