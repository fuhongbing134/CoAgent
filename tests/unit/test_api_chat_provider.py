"""REQ-015 provider tests. The network boundary is always replaced before use."""
import http.client
import io
import json
import socket
import ssl
import threading
import unittest
from email.message import Message
from unittest.mock import MagicMock, patch

from workbench.api_chat import provider


FLASH, PRO = "deepseek-flash", "deepseek-v4-pro"
KEY = "fixture-only"
DONE = b"data: [DONE]\r\n\r\n"
USAGE = {"prompt_tokens": 13, "completion_tokens": 7, "total_tokens": 20}
MESSAGES = [{"role": "user", "content": "第一轮"}, {"role": "assistant", "content": "第一版"},
            {"role": "user", "content": "再缩短"}]


def row(model=FLASH, **fields):
    return {"id": model, "max_output_tokens": 8192, "input_modalities": ["text"],
            "output_modalities": ["text"], "effort": {"supported_levels": ["low", "high", "max"]},
            **fields}


def event(obj):
    return b"data: " + json.dumps(obj, ensure_ascii=False).encode() + b"\r\n\r\n"


def part(delta, finish=None, **fields):
    return event({"id": "one", "model": FLASH,
                  "choices": [{"delta": delta, "index": 0, "finish_reason": finish}], **fields})


TEXT = part({"content": "你好"})
STOP = part({}, "stop")


class TestTransport(unittest.TestCase):
    def setUp(self):
        self.factory = self.enterContext(patch.object(provider.http.client, "HTTPSConnection"))
        self.enterContext(patch.object(ssl.SSLContext, "load_default_certs"))
        self.conn = self.factory.return_value
        self.reply = self.conn.getresponse.return_value.__enter__.return_value
        self.reply.status, self.reply.length = 200, None
        self.sink, self.cancel = [], threading.Event()
        self.api = provider.DeepSeek()

    def response(self, body, mime="text/event-stream"):
        self.reply.headers = Message()
        self.reply.headers["Content-Type"] = mime + "; charset=utf-8"
        self.reply.read1.side_effect = io.BytesIO(body).read1

    def catalog(self, *rows):
        self.response(json.dumps({"object": "list", "data": rows}).encode(), "application/json")
        return self.api.catalog(KEY)

    def generate(self, **overrides):
        args = dict(key=KEY, model=FLASH, effort="low", messages=MESSAGES, max_tokens=2048,
                    emit=lambda lane, text: self.sink.append((lane, text)), cancel=self.cancel)
        return self.api.generate(**{**args, **overrides})

    def error(self, code, method, *args, **kwargs):
        with self.assertRaises(provider.ProviderError) as raised:
            method(*args, **kwargs)
        self.assertEqual(raised.exception.code, code)
        self.assertNotIn(KEY, str(raised.exception))

    def test_catalog_fixed_target_tls_and_current_capabilities(self):
        result = self.catalog(row("unknown"), row(), row(PRO, max_output_tokens=800,
                              effort={"supported_levels": ["max", "other", "low"]}))
        self.assertEqual(result, {FLASH: {"levels": ["off", "low", "high", "max"], "max_tokens": 2048},
                                  PRO: {"levels": ["off", "low", "max"], "max_tokens": 800}})
        self.assertEqual(self.factory.call_args.args, ("api.deepseek.com",))
        context = self.factory.call_args.kwargs["context"]
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(context.check_hostname)
        self.assertIsNone(context.keylog_filename)
        self.assertEqual(self.conn.request.call_args.args, ("GET", "/models"))
        self.assertIsNone(self.conn.request.call_args.kwargs["body"])
        self.assertEqual(self.conn.request.call_count, 1)

    def test_no_capability_guess_or_ambiguous_model(self):
        for fields in ({"input_modalities": []}, {"output_modalities": "text"}, {"effort": None},
                       {"effort": {"supported_levels": ["low", None]}},
                       {"max_output_tokens": None}, {"max_output_tokens": True}, {"max_output_tokens": 0}):
            with self.subTest(fields=fields):
                self.assertEqual(list(self.catalog(row(PRO), row(**fields))), [PRO])
        self.error("catalog_duplicate", self.catalog, row(), row())
        self.error("catalog_model", self.catalog, row("unknown"))

    def test_optional_modality_metadata_for_verified_text_models_only(self):
        for model in (FLASH, PRO):
            for omitted in (("input_modalities",), ("output_modalities",),
                            ("input_modalities", "output_modalities")):
                with self.subTest(model=model, omitted=omitted):
                    item = row(model, max_output_tokens=256, effort={"supported_levels":["max"]})
                    for field in omitted:
                        del item[field]
                    self.assertEqual(self.catalog(item), {model: {"levels":["off","max"], "max_tokens":256}})
        self.error("catalog_model", self.catalog, dict(item, id="deepseek-unknown"))
        self.error("catalog_limit", self.catalog, {k:v for k,v in item.items() if k != "max_output_tokens"})
        self.error("catalog_effort", self.catalog, {k:v for k,v in item.items() if k != "effort"})

    def test_explicit_invalid_modality_never_falls_back(self):
        for side in ("input", "output"):
            for value in (None, [], "text", ["image"], ["text", None]):
                with self.subTest(side=side, value=value):
                    item = row()
                    del item["input_modalities"], item["output_modalities"]
                    item[side + "_modalities"] = value
                    self.error("catalog_" + side, self.catalog, item)

    def test_live_guard_reads_real_parser_without_retrying(self):
        from tests.integration.text_chat_server import LimitedLive
        guard = LimitedLive()
        flash = row(max_output_tokens=900)
        del flash["output_modalities"]
        flash["input_modalities"] = ["text", "image"]
        self.response(json.dumps({"object":"list", "data":[row(PRO), flash]}).encode(), "application/json")
        self.assertEqual(guard.catalog(KEY), {FLASH: {"levels":["off"], "max_tokens":512}})
        self.assertEqual(guard.catalog_result, "ok input_modalities=1 output_modalities=0")
        self.error("catalog_once", guard.catalog, KEY)
        self.assertEqual((guard.catalogs, guard.sends), (1, 0))
        self.conn.request.assert_called_once()
        self.assertEqual(self.conn.request.call_args.args, ("GET", "/models"))

    def test_live_guard_preserves_first_error_without_echo_or_pro_fallback(self):
        from tests.integration.text_chat_server import LimitedLive
        for body, code in ((b'bad-json', "catalog_json"),
                           (b'{"data":[]}', "catalog"),
                           (json.dumps({"object":"list","data":[row(PRO)]}).encode(), "catalog_flash"),
                           (json.dumps({"object":"list","data":[row(PRO),row(output_modalities=[KEY])]}).encode(),
                            "catalog_output")):
            with self.subTest(code=code):
                guard = LimitedLive()
                self.response(body, "application/json")
                self.conn.request.reset_mock()
                self.error(code, guard.catalog, KEY)
                self.error("catalog_once", guard.catalog, KEY)
                self.assertEqual(guard.catalog_result, code)
                self.assertEqual((guard.catalogs, guard.sends), (1, 0))
                self.conn.request.assert_called_once()

    def test_live_guard_preserves_auth_error(self):
        from tests.integration.text_chat_server import LimitedLive
        for status in (401, 403):
            guard = LimitedLive()
            self.reply.status = status
            self.response(KEY.encode(), "application/json")
            self.error("auth", guard.catalog, KEY)
            self.assertEqual(guard.catalog_result, "auth")
            self.assertEqual((guard.catalogs, guard.sends), (1, 0))

    def test_multiturn_stream_byte_splits_keepalive_and_separate_usage(self):
        body = (b": keep-alive\r\n\r\n" + part({"role": "assistant", "reasoning_content": "整理"})
                + TEXT + STOP + event({"choices": [], "usage": USAGE}) + DONE)
        self.response(body)
        reader = io.BytesIO(body)
        self.reply.read1.side_effect = lambda _: reader.read(1)
        self.assertEqual(self.generate(), {"model": FLASH, "usage": USAGE})
        self.assertEqual(self.sink, [("process", "整理"), ("answer", "你好")])
        self.assertEqual(self.conn.request.call_args.args, ("POST", "/chat/completions"))
        self.assertEqual(json.loads(self.conn.request.call_args.kwargs["body"]),
                         {"model": FLASH, "messages": MESSAGES, "max_tokens": 2048, "stream": True,
                          "stream_options": {"include_usage": True}, "thinking": {"type": "enabled"},
                          "reasoning_effort": "low"})
        self.assertEqual(self.conn.request.call_count, 1)

    def test_off_no_effort_and_usage_on_stop(self):
        self.response(part({"content": "原文"}, "stop", model=PRO, usage=USAGE) + DONE)
        self.assertEqual(self.generate(model=PRO, effort="off"), {"model": PRO, "usage": USAGE})
        body = json.loads(self.conn.request.call_args.kwargs["body"])
        self.assertNotIn("reasoning_effort", body)
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(self.sink, [("answer", "原文")])

    def test_chunked_http_parser_with_sse_split_over_multiple_chunks(self):
        fake_socket = MagicMock()
        body = TEXT + STOP + DONE
        encoded = b"".join(b"%x\r\n" % len(part) + part + b"\r\n"
                           for part in (body[:3], body[3:-1], body[-1:]))
        fake_socket.makefile.return_value = io.BytesIO(
            b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n"
            b"Content-Type: text/event-stream\r\n\r\n" + encoded + b"0\r\n\r\n")
        reply = http.client.HTTPResponse(fake_socket)
        reply.begin()
        self.conn.getresponse.return_value = reply
        self.assertEqual(self.generate(), {"model": FLASH, "usage": None})
        self.assertEqual(self.sink, [("answer", "你好")])

    def test_untrusted_usage_does_not_become_zero(self):
        for value in (None, {}, {**USAGE, "total_tokens": 19}, {**USAGE, "prompt_tokens": True}):
            self.response(TEXT + part({}, "stop", usage=value) + DONE)
            self.assertIsNone(self.generate()["usage"])
        self.response(TEXT + part({}, "stop", usage=USAGE) + event({"choices": [], "usage": USAGE}) + DONE)
        self.assertIsNone(self.generate()["usage"])
        self.response(TEXT + part({}, "stop", usage=USAGE) + DONE)
        self.assertIsNone(self.generate(max_tokens=6)["usage"])

    def test_usage_trailer_cannot_smuggle_tool_calls_after_stop(self):
        for field, value in (("tool_calls", [{"index": 0}]), ("function_call", {"name": "tool"})):
            with self.subTest(field=field):
                trailer = event({"choices": [], "usage": USAGE, field: value})
                self.response(TEXT + STOP + trailer + DONE)
                self.error("incomplete", self.generate)

    def test_unexpected_or_incomplete_stream_never_succeeds(self):
        no_model = event({"choices": [{"delta": {"content": "a"}, "index": 0, "finish_reason": "stop"}]})
        for code, body in (("model", no_model + DONE), ("model", TEXT + part({}, "stop", model=PRO) + DONE),
                           ("length", TEXT + part({}, "length") + DONE),
                           ("incomplete", TEXT + part({}, "content_filter") + DONE),
                           ("incomplete", TEXT + STOP), ("incomplete", DONE), ("incomplete", STOP + DONE),
                           ("incomplete", TEXT + DONE), ("incomplete", TEXT + STOP + TEXT + DONE),
                           ("incomplete", TEXT + part({}, "stop", id="two") + DONE),
                           ("incomplete", TEXT + part({"tool_calls": [{"index": 0}]}, "stop") + DONE),
                           ("incomplete", TEXT + part({"content": "\0"}, "stop") + DONE),
                           ("incomplete", TEXT + part({"reasoning_content": "late"}, "stop") + DONE),
                           ("incomplete", TEXT + event({"error": KEY}) + STOP + DONE),
                           ("incomplete", b"data: \xff\n\n" + TEXT + STOP + DONE),
                           ("incomplete", b'data: {"x":0,"x":1}\n\n' + TEXT + STOP + DONE)):
            with self.subTest(body=body):
                self.response(body)
                self.error(code, self.generate)
        self.response(part({"reasoning_content": "unexpected"}) + TEXT + STOP + DONE)
        self.error("incomplete", self.generate, effort="off")

    def test_preflight_rejects_before_connect(self):
        self.error("auth", self.generate, key="test\r\nX: other")
        self.error("model", self.generate, effort="other")
        self.error("model", self.generate, model="external")
        self.error("model", self.generate, max_tokens=2049)
        self.error("length", self.generate, messages=[{"role": "user", "content": "x" * 4001}])
        for messages in ([], MESSAGES[:2], [{"role": "system", "content": "a"}],
                         [{**MESSAGES[0], "reasoning_content": "no"}]):
            self.error("input", self.generate, messages=messages)
        self.cancel.set()
        self.error("stopped", self.generate)
        self.factory.assert_not_called()

    def test_http_failures_never_redirect_retry_or_echo_body(self):
        for status, code in [(307, "service"), (401, "auth"), (402, "balance"), (422, "model"),
                             (429, "rate"), (500, "service"), (503, "service")]:
            self.conn.request.reset_mock()
            self.response(KEY.encode())
            self.reply.status = status
            self.reply.headers["Location"] = "https://invalid.example"
            self.error(code, self.generate)
            self.reply.read1.assert_not_called()
            self.assertEqual(self.conn.request.call_count, 1)

    def test_connection_error_and_timeout(self):
        self.conn.connect.side_effect = OSError(KEY)
        self.error("network", self.generate)
        self.conn.request.assert_not_called()
        self.conn.connect.side_effect = None
        self.response(b"")
        self.reply.read1.side_effect = TimeoutError(KEY)
        self.error("timeout", self.generate)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_cleanup_error_cannot_turn_into_success(self):
        self.response(TEXT + STOP + DONE)
        self.conn.close.side_effect = OSError(KEY)
        self.error("cleanup", self.generate)
        self.assertEqual(self.conn.request.call_count, 1)

    def test_cancel_during_connect_and_blocked_read(self):
        self.conn.connect.side_effect = self.cancel.set
        self.error("stopped", self.generate)
        self.conn.request.assert_not_called()
        self.cancel.clear()
        self.conn.connect.side_effect = None
        interrupted = threading.Event()
        self.conn.sock.shutdown.side_effect = lambda _: interrupted.set()

        def slow(_):
            self.cancel.set()
            self.assertTrue(interrupted.wait(2))
            return TEXT + STOP + DONE

        self.response(b"")
        self.reply.read1.side_effect = slow
        self.error("stopped", self.generate)
        self.assertEqual(self.sink, [])
        self.conn.sock.shutdown.assert_called_once_with(socket.SHUT_RDWR)

    def test_budget_includes_heartbeats_and_does_not_reset(self):
        self.response(b": beat\n\n" + TEXT + STOP + DONE)
        with patch.object(provider, "_MAX_BYTES", len(TEXT + STOP + DONE)):
            self.error("length", self.generate)
        self.response(b"")
        with patch.object(provider.time, "monotonic", return_value=0) as clock:
            def slow(_):
                clock.return_value = 181
                return b": beat\n\n"

            self.reply.read1.side_effect = slow
            self.error("timeout", self.generate)
