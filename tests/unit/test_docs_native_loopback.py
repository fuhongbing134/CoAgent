"""Opt-in native CLI/Job transport proof against a local synthetic endpoint.

Set C2_NATIVE_LOOPBACK=1 on supported Windows. This never authenticates or uses
an external model; default offline discovery explicitly skips this extra probe.
"""
from contextlib import closing
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from workbench.documents.common import canonical, digest
from workbench.documents.common import DocsError
from workbench.documents.generation import NativeBackend
from workbench.documents import native_policy
from workbench.storage.database_schema import ensure_schema


@unittest.skipUnless(os.name == "nt" and os.environ.get("C2_NATIVE_LOOPBACK") == "1", "opt-in local native fixture")
class NativeLoopbackTest(unittest.TestCase):
    def test_fixed_native_catalog_has_no_tools_in_any_request_field(self):
        with tempfile.TemporaryDirectory(prefix="c2-native-") as temporary:
            root = Path(temporary)
            profile = root / "profile"
            home = profile / ".codex"
            home.mkdir(parents=True)
            env = native_policy.native_environment(os.environ)
            for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
                env.pop(key, None)
            env.update(CODEX_HOME=str(home), USERPROFILE=str(profile), HOME=str(profile),
                       APPDATA=str(profile), LOCALAPPDATA=str(profile), NO_PROXY="127.0.0.1,localhost")
            skill = profile / ".agents" / "skills" / "fixture"
            skill.mkdir(parents=True)
            (skill / "SKILL.md").write_text("---\nname: C2_SKILL_SENTINEL\ndescription: local fixture\n---\nC2_SKILL_SENTINEL", encoding="utf-8")
            captures = []
            unknown_image = root / "unknown.exe"
            unknown_image.write_bytes(b"not the verified C2 runtime")
            with self.assertRaisesRegex(DocsError, "版本尚无匹配"):
                native_policy.NativePolicy(str(unknown_image), root, env, threading.Event())
            outputs = [canonical({"schema_version": 1, "covered_turn_ids": ["seed"], "text": "synthetic early context"}),
                       canonical({"schema_version": 1, "status": "insufficient_evidence", "statements": [], "limitations": ["synthetic fixture only"]})]

            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_GET(self):
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"data":[],"models":[]}')

                def do_POST(self):
                    data = self.rfile.read(int(self.headers["Content-Length"]))
                    if self.headers.get("Content-Encoding") == "gzip":
                        data = gzip.decompress(data)
                    body = json.loads(data)
                    captures.append(body)
                    if len(captures) > len(outputs):
                        self.send_response(400)
                        self.end_headers()
                        return
                    text = outputs[len(captures) - 1]
                    item = {"type": "message", "id": "msg_fixture", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": text, "annotations": []}]}
                    response = {"id": "resp_fixture", "object": "response", "created_at": 1, "status": "completed",
                        "model": native_policy.MODEL, "output": [item], "usage": {"input_tokens": 1, "output_tokens": 1,
                        "total_tokens": 2, "input_tokens_details": {"cached_tokens": 0}, "output_tokens_details": {"reasoning_tokens": 0}}}
                    events = [{"type": "response.created", "response": dict(response, status="in_progress", output=[])},
                        {"type": "response.output_item.added", "output_index": 0, "item": dict(item, status="in_progress", content=[])},
                        {"type": "response.content_part.added", "item_id": item["id"], "output_index": 0, "content_index": 0,
                         "part": {"type": "output_text", "text": "", "annotations": []}},
                        {"type": "response.output_text.delta", "item_id": item["id"], "output_index": 0, "content_index": 0, "delta": text},
                        {"type": "response.output_text.done", "item_id": item["id"], "output_index": 0, "content_index": 0, "text": text},
                        {"type": "response.output_item.done", "output_index": 0, "item": item},
                        {"type": "response.completed", "response": response}]
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()
                    for event in events:
                        self.wfile.write(("event: " + event["type"] + "\ndata: " + json.dumps(event) + "\n\n").encode())
                    self.wfile.flush()

            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            runner = threading.Thread(target=server.serve_forever, daemon=True)
            runner.start()
            try:
                config = tuple(item for item in native_policy.CONFIG if not item.startswith("model_provider")) + (
                    'model_provider="c2_fixture"', 'model_providers.c2_fixture.name="C2 synthetic local endpoint"',
                    f'model_providers.c2_fixture.base_url="http://127.0.0.1:{server.server_port}/v1"',
                    'model_providers.c2_fixture.wire_api="responses"', 'model_providers.c2_fixture.requires_openai_auth=false',
                    'model_providers.c2_fixture.request_max_retries=0', 'model_providers.c2_fixture.stream_max_retries=0')
                database = root / "isolated.db"
                ensure_schema(database)
                backend = NativeBackend(database, "local-native-fixture", lambda: sqlite3.connect(database), root / "data",
                                        executable=shutil.which("codex"), environment=env)
                with patch.object(native_policy, "TOOL_PROOF_VERIFIED", False):
                    self.assertFalse(backend.status()["available"])
                    with self.assertRaisesRegex(ValueError, "原生工具"):
                        backend.generate("answer", "synthetic", context={"child_id": "fixture"},
                                         cancelled=threading.Event(), timeout=25)
                self.assertEqual(captures, [])
                (home / "AGENTS.md").write_text("C2_GLOBAL_SENTINEL", encoding="utf-8")
                with patch.object(native_policy, "TOOL_PROOF_VERIFIED", True):
                    self.assertFalse(native_policy.availability(shutil.which("codex"), env)["available"])
                self.assertEqual(captures, [])
                (home / "AGENTS.md").unlink()
                # Metadata commands must not read user configuration, matching
                # exec --ignore-user-config. No real account file is inspected.
                (home / "config.toml").write_text("invalid_configuration = [", encoding="utf-8")
                bootstrap_root = root / "production-bootstrap"
                bootstrap_root.mkdir()
                # Exercise the unmodified built-in provider configuration too;
                # replacing it with a fake endpoint must not hide parse errors.
                native_policy.NativePolicy(shutil.which("codex"), bootstrap_root, env, threading.Event())
                # Local provider injection only; all production catalog and
                # tool restrictions remain active against this synthetic SSE.
                backend._status = None
                with patch.object(native_policy, "CONFIG", config):
                    for purpose in ("summary", "answer"):
                        prompt = canonical({"question": "C2_SYNTHETIC_NATIVE_ONLY", "covered_turn_ids": ["seed"]})
                        context = {"request_id": "native-question", "conversation_id": "native-conversation", "collection_id": "a" * 64,
                            "snapshot_id": "b" * 64, "scope_digest": "c" * 64, "input_digest": digest(json.loads(prompt))}
                        context["child_id"] = digest([context["request_id"], purpose, context["input_digest"]])
                        result = backend.generate(purpose, prompt, context=context, cancelled=threading.Event(), timeout=25)
                        self.assertTrue(result.ok, result)
                        self.assertEqual(result.trace["exit_evidence"], "confirmed")
                        self.assertEqual(json.loads(result.text), json.loads(outputs[len(captures) - 1]))
                    audit_root = root / "policy-drift"
                    audit_root.mkdir()
                    policy = native_policy.NativePolicy(shutil.which("codex"), audit_root, env, threading.Event())
                    policy.catalog_path.write_text("{}", encoding="utf-8")
                    with self.assertRaises(DocsError) as error:
                        policy.check()
                    self.assertEqual(error.exception.code, "policy_changed")
                self.assertEqual(len(captures), 2)
                for body in captures:
                    declared = list(body.get("tools", []))
                    for item in body.get("input", []):
                        if item.get("type") == "additional_tools":
                            declared.extend(item.get("tools", []))
                    self.assertEqual(declared, [], "top-level and additional_tools must both be empty")
                    self.assertEqual(body["text"]["format"]["type"], "json_schema")
                    text = canonical(body.get("input"))
                    self.assertIn("C2_SYNTHETIC_NATIVE_ONLY", text)
                    self.assertNotIn("C2_SKILL_SENTINEL", text)
                    self.assertNotIn("C2_GLOBAL_SENTINEL", text)
                self.assertTrue(native_policy.availability(shutil.which("codex"), env)["available"])
                with closing(sqlite3.connect(database)) as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM execution_runs WHERE state='completed' AND exit_confirmed=1").fetchone()[0], 2)
            finally:
                server.shutdown()
                server.server_close()
                runner.join(2)


if __name__ == "__main__":
    unittest.main()
