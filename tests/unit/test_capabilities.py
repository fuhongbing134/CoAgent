import builtins
import http.client
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from workbench.agents import capability_probe as probes
import web_chat


class FrontendTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required for frontend regression checks")
    def test_polling_regressions(self):
        script = web_chat.PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        result = subprocess.run(
            ["node", str(Path(__file__).with_name("test_frontend.cjs"))],
            input=script, text=True, encoding="utf-8", capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


class WaitConfigurationTests(unittest.TestCase):
    def test_startup_wait_configuration_and_service_factory(self):
        root = str(Path(__file__).resolve().parents[2])
        code = (
            "import json,sys; sys.path.insert(0,sys.argv[1]); import web_chat; "
            "from unittest.mock import patch; "
            "factory=patch.object(web_chat,'CollaborationService'); "
            "constructor=factory.start(); web_chat.collaboration_service(); "
            "print(json.dumps([web_chat.AGENT_A4_WAIT_SECONDS,"
            "constructor.call_args.kwargs['deadline_wait_seconds']]))"
        )
        for value, expected in ((None, 180), ('', 180), ('300', 300),
                                ('0', 180), ('-1', 180), ('invalid', 180), ('1.5', 180)):
            with self.subTest(value=value):
                environment = os.environ.copy()
                environment.pop('AGENT_A4_WAIT_SECONDS', None)
                if value is not None:
                    environment['AGENT_A4_WAIT_SECONDS'] = value
                result = subprocess.run([sys.executable, '-I', '-B', '-c', code, root],
                                        env=environment, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout), [expected, expected])
                if value not in {None, '', '300'}:
                    self.assertIn(b'AGENT_A4_WAIT_SECONDS', result.stderr)


class ProbeTests(unittest.TestCase):
    def test_ssl_import_failure_is_isolated_to_host_https(self):
        real_import = builtins.__import__

        def import_with_broken_ssl(name, *args, **kwargs):
            if name == "ssl":
                raise ImportError("injected _ssl load failure")
            return real_import(name, *args, **kwargs)

        def git(directory, *args):
            return subprocess.CompletedProcess("git", int(args[0] != "status"), "", "")

        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory, \
                patch.object(builtins, "__import__", side_effect=import_with_broken_ssl), \
                patch.object(probes, "run_git", side_effect=git):
            manager = probes.ProbeManager()
            manager._run(directory)
            snapshot = manager.snapshot(directory)

        self.assertEqual(snapshot["agent_sandbox"], {"state": "not_tested"})
        self.assertEqual([item["status"] for item in snapshot["results"]],
                         ["passed", "passed", "failed", "failed", "skipped"])
        for item in snapshot["results"]:
            self.assertEqual(item["environment"], "workbench")
            if item["name"] == "https":
                self.assertEqual(item["detail"], "host_native_dependency_failed_ssl")

    def test_worker_failure_releases_global_slot(self):
        manager = probes.ProbeManager(lambda directory: (_ for _ in ()).throw(RuntimeError("failed")))
        with patch.object(probes.threading, "Thread") as worker:
            manager.start(Path.cwd())
            job = worker.call_args.kwargs
            job["target"](*job["args"])
        self.assertFalse(manager.running)
        self.assertEqual(manager.snapshot(Path.cwd())["state"], "failed")

    def test_background_deduplication_directory_isolation_and_expiry(self):
        now = [0]
        calls = []
        def collect(directory):
            calls.append(directory)
            return [{"status": "passed"}]
        manager = probes.ProbeManager(collect, lambda: now[0])
        # Cache behavior needs path identities, not real directories or wall-clock waits.
        first, second = Path.cwd() / "probe-first", Path.cwd() / "probe-second"
        with patch.object(probes.threading, "Thread") as worker:
            manager.start(first)
            manager.start(first)
            worker.return_value.start.assert_called_once()
            self.assertEqual(manager.snapshot(first)["state"], "running")
            self.assertEqual(manager.snapshot(second)["state"], "not_tested")
            with self.assertRaises(ValueError):
                manager.start(second)
            job = worker.call_args.kwargs
            job["target"](*job["args"])
            self.assertEqual(manager.snapshot(first)["state"], "completed")
            self.assertEqual(len(calls), 1)
            with self.assertRaises(ValueError):
                manager.start(first)
            now[0] = probes.CACHE_TTL_SECONDS + 1
            self.assertTrue(manager.snapshot(first)["expired"])
            snapshot = manager.snapshot(first)
            snapshot["results"].clear()
            self.assertEqual(len(manager.snapshot(first)["results"]), 1)

    def test_http_errors_are_responses_git_timeout_and_file_cleanup(self):
        def git(directory, *args):
            if args[0] == "status":
                raise subprocess.TimeoutExpired("git", 8)
            return subprocess.CompletedProcess("git", 0, "https://evil.example/repo", "")
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory, patch.object(probes, "run_git", side_effect=git), \
                patch.object(probes, "build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError("https://github.com", 403, "Forbidden", {}, None)
            results = probes.collect(Path(directory))
            self.assertEqual(list(Path(directory).iterdir()), [])
        self.assertEqual(results[0]["status"], "passed")
        self.assertEqual(results[1]["detail"], "timeout")
        self.assertEqual([r["http_status"] for r in results if r["name"] == "https"], [403, 403])
        self.assertEqual(results[-1]["status"], "skipped")

    def test_remote_url_rewrite_is_not_executed(self):
        responses = [subprocess.CompletedProcess("git", 0, "", ""),
                     subprocess.CompletedProcess("git", 0, "https://github.com/owner/repo.git", ""),
                     subprocess.CompletedProcess("git", 0, "url.evil.insteadof https://github.com", "")]
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as directory, patch.object(probes, "run_git", side_effect=responses) as git, \
                patch.object(probes, "build_opener") as opener:
            opener.return_value.open.side_effect = TimeoutError()
            results = probes.collect(Path(directory))
        self.assertEqual(results[-1]["status"], "skipped")
        self.assertFalse(any("ls-remote" in call.args for call in git.call_args_list))

    def test_git_is_noninteractive_bounded_and_does_not_use_shell(self):
        with patch.object(probes.subprocess, "run") as run:
            probes.run_git(Path.cwd(), "status")
        kwargs = run.call_args.kwargs
        self.assertFalse(kwargs["shell"])
        self.assertEqual(kwargs["timeout"], 8)
        self.assertEqual(kwargs["env"]["GIT_OPTIONAL_LOCKS"], "0")
        self.assertEqual(kwargs["env"]["GCM_INTERACTIVE"], "Never")


class HttpTests(unittest.TestCase):
    def setUp(self):
        web_chat.CLI_AVAILABILITY_CACHE = None

    @classmethod
    def setUpClass(cls):
        cls.server = web_chat.ThreadingHTTPServer(("127.0.0.1", 0), web_chat.ChatHandler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def request(self, method, path, headers=None, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        status, data = response.status, response.read()
        connection.close()
        return status, data

    def test_mermaid_static_assets_respect_allowlist_and_host(self):
        from workbench.web import routes

        def asset_request(target, host=None):
            connection = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
            try:
                connection.request("GET", target, headers={"Host": host} if host else {})
                response = connection.getresponse()
                return response.status, response.getheader("Content-Type"), response.read()
            finally:
                connection.close()

        assets = (
            ("/mermaid/frame.html", "frame.html", "text/html; charset=utf-8"),
            ("/mermaid/render.js", "render.js", "text/javascript; charset=utf-8"),
            ("/mermaid/mermaid-11.12.2.min.js", "mermaid-11.12.2.min.js", "text/javascript; charset=utf-8"),
        )
        directory = Path(routes.__file__).with_name("mermaid")
        with tempfile.TemporaryDirectory(dir=Path(__file__).resolve().parent) as temporary, \
                patch.object(web_chat, "DB_PATH", Path(temporary) / "unused.sqlite"), \
                patch.object(sqlite3, "connect", side_effect=AssertionError("Static assets must not open a database")) as connect:
            for target, filename, content_type in assets:
                with self.subTest(target=target):
                    status, actual_type, data = asset_request(target)
                    self.assertEqual(status, 200)
                    self.assertEqual(actual_type, content_type)
                    self.assertEqual(data, (directory / filename).read_bytes())
                    status, _, data = asset_request(target, "untrusted.example")
                    self.assertEqual(status, 403)
                    self.assertEqual(json.loads(data), {"error": "Invalid Host"})
            for target in ("/mermaid/not-listed.js", "/mermaid/../page.py"):
                with self.subTest(target=target):
                    status, _, data = asset_request(target)
                    self.assertEqual(status, 404)
                    self.assertEqual(json.loads(data), {"error": "Not found"})
            with patch.object(routes, "__file__", str(Path(temporary) / "routes.py")):
                status, _, data = asset_request("/mermaid/frame.html")
                self.assertEqual(status, 404)
                self.assertEqual(json.loads(data), {"error": "Mermaid resource unavailable"})
            connect.assert_not_called()
            self.assertFalse((Path(temporary) / "unused.sqlite").exists())

    def test_task_query_includes_server_clock_and_preserves_card_deadline(self):
        from workbench.collaboration.collaboration_service import CollaborationService
        from tests.unit.test_collaboration_foundation import payload

        with tempfile.TemporaryDirectory() as directory:
            clock = [1000]
            service = CollaborationService(Path(directory) / 'countdown.db',
                lambda *_args, **_kwargs: ('failed', 'unused'), lambda _job: True,
                deadline_enabled=True, deadline_clock=lambda: clock[0])
            item = payload()
            item.update(status='waiting_user', questions=['Which language?'])
            service.register_entry('clock-job', 'default', 'codex', 'Request', item, 'Entry')
            with patch.object(web_chat.ChatHandler, 'collaboration_service', new=staticmethod(lambda: service)):
                status, raw = self.request('GET', '/api/collaboration/tasks?conversation_id=default')
                self.assertEqual(status, 200)
                first = json.loads(raw)
                self.assertEqual(first['server_now_ms'], 1000)
                self.assertEqual(first['tasks'][0]['deadline']['deadline_ms'], 181000)
                clock[0] = 2000
                status, raw = self.request('GET', '/api/collaboration/tasks?conversation_id=default')
                self.assertEqual(status, 200)
                second = json.loads(raw)
                self.assertEqual(second['server_now_ms'], 2000)
                self.assertEqual(second['tasks'][0]['deadline']['deadline_ms'], 181000)
                self.assertEqual(self.request('GET', '/api/collaboration/tasks', {'Host': 'evil.example'})[0], 403)

    def test_non_directory_returns_json_error_for_get_and_post(self):
        headers = {"Origin": f"http://127.0.0.1:{self.server.server_port}",
                   "Content-Type": "application/json",
                   "X-Capability-Token": web_chat.CAPABILITY_TOKEN}
        with patch.object(web_chat.ChatHandler, "resolve_working_directory", side_effect=NotADirectoryError("not a directory")):
            for method, path, body in [("GET", "/api/capabilities", None),
                                       ("POST", "/api/capabilities/probe", "{}")]:
                status, data = self.request(method, path, headers, body)
                self.assertEqual(status, 503)
                self.assertIn("error", json.loads(data))

    def test_explicit_broadcast_cannot_silently_lose_grok(self):
        headers = {'Content-Type': 'application/json',
                   'Origin': f'http://127.0.0.1:{self.server.server_port}',
                   'X-Capability-Token': web_chat.CAPABILITY_TOKEN}
        targets = ['codex', 'grok']
        with patch.object(web_chat.ChatHandler, 'resolve_message_recipients', return_value=(targets, dict.fromkeys(targets, 'hello'))), \
             patch.object(web_chat.ChatHandler, 'resolve_grok_command', return_value=None), \
             patch.object(web_chat.ChatHandler, 'resolve_codex_command', return_value=None), \
             patch.object(web_chat.ChatHandler, 'connect_workbench') as db:
            for explicit in (True, False):
                body = {'content': '@all hello'}
                if explicit:
                    body['recipients'] = targets
                status, data = self.request('POST', '/api/messages', headers, json.dumps(body))
                self.assertEqual(status, 503)
                error = json.loads(data)['error']
                self.assertIn('Grok' if explicit else 'Codex', error)
                if explicit:
                    self.assertIn('刷新', error)
            db.assert_not_called()

    def test_grok_diagnostic_arms_only_first_matching_ordinary_message(self):
        active = {}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'route.db'

            def connect(timeout=10):
                return sqlite3.connect(path, timeout=timeout)

            from workbench.storage.database_schema import ensure_schema
            ensure_schema(path)
            handler = web_chat.ChatHandler
            with patch.object(handler, 'connect_workbench', new=staticmethod(connect)), \
                 patch.object(handler, 'ACTIVE_RUNS', active), \
                 patch.object(handler, 'register_active_run', side_effect=lambda message_id, *_: active.update({message_id: {}})), \
                 patch.object(handler, 'run_agent_task'), \
                 patch.object(handler, 'resolve_grok_command', return_value='fake-grok'), \
                 patch.dict(os.environ, {'WORKBENCH_GROK_DIAGNOSTIC_CONVERSATION': 'armed'}):
                for conversation, content, expected in (
                    ('normal', 'hello', False),
                    ('named', '@Grok hello', False),
                    ('armed', 'hello', True),
                    ('armed', 'hello again', False),
                ):
                    status, data = self.request('POST', '/api/messages', {'Content-Type': 'application/json'},
                                                json.dumps({'conversation_id': conversation, 'content': content,
                                                            'recipients': ['grok']}))
                    self.assertEqual(status, 202, data)
                    message_id = json.loads(data)['assistant_message_ids']['grok']
                    self.assertEqual(active.pop(message_id).get('grok_diagnostic', False), expected)
                    with connect() as db:
                        attempts = db.execute('SELECT job_id,call_id,dispatch_stage FROM collab_attempts WHERE message_id=?', (message_id,)).fetchall()
                        self.assertEqual(attempts, [(f'entry-{message_id}','entry','dispatched')] if content.startswith('@Grok') else [])
                        db.execute("UPDATE workbench_messages SET status='completed' WHERE id=?", (message_id,))
                    db.close()

    def test_entry_identity_failure_rolls_back_http_messages_before_worker(self):
        from workbench.storage.database_schema import ensure_schema
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'atomic-entry.db'
            ensure_schema(path)
            def connect(timeout=10):
                return sqlite3.connect(path,timeout=timeout)
            db = connect()
            with db:
                db.execute("CREATE TRIGGER reject_entry BEFORE INSERT ON collab_attempts BEGIN SELECT RAISE(ABORT,'entry binding fault'); END")
            db.close()
            handler = web_chat.ChatHandler
            with patch.object(handler,'connect_workbench',new=staticmethod(connect)), \
                 patch.object(handler,'ACTIVE_RUNS',{}), \
                 patch.object(handler,'register_active_run') as register, \
                 patch.object(handler,'run_agent_task') as worker, \
                 patch.object(handler,'resolve_grok_command',return_value='fake-grok'):
                status, data = self.request('POST','/api/messages',{'Content-Type':'application/json'},
                    json.dumps(dict(conversation_id='atomic',content='@Grok work',recipients=['grok'])))
            self.assertEqual(status,503,data)
            register.assert_not_called()
            worker.assert_not_called()
            db = connect()
            self.assertEqual(db.execute('SELECT count(*) FROM workbench_messages').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM collab_attempts').fetchone()[0],0)
            db.close()

    def test_cli_discovery_is_cached_until_ttl(self):
        with patch.object(web_chat, "resolve_codex_command", return_value="codex") as codex, \
                patch.object(web_chat, "resolve_dsh_command", return_value=None) as dsh, \
                patch.object(web_chat, "resolve_grok_command", return_value=None) as grok, \
                patch.object(web_chat.time, "monotonic", return_value=10) as clock:
            self.assertTrue(web_chat.cli_availability()["codex_cli_available"])
            clock.return_value = 10 + web_chat.CLI_CACHE_TTL_SECONDS - 1
            web_chat.cli_availability()
            codex.assert_called_once()
            dsh.assert_called_once()
            grok.assert_called_once()
            clock.return_value += 1
            web_chat.cli_availability()
            self.assertEqual(codex.call_count, 2)
            self.assertEqual(dsh.call_count, 2)
            self.assertEqual(grok.call_count, 2)

    def test_probe_requires_origin_token_json_and_valid_payload(self):
        origin = f"http://127.0.0.1:{self.server.server_port}"
        headers = {"Origin": origin, "X-Capability-Token": web_chat.CAPABILITY_TOKEN,
                   "Content-Type": "application/json"}
        with patch.object(web_chat.CAPABILITY_PROBES, "start") as start, \
                patch.object(web_chat.ChatHandler, "resolve_working_directory", return_value=Path.cwd()):
            self.assertEqual(self.request("POST", "/api/capabilities/probe", body="{}")[0], 403)
            self.assertEqual(self.request("POST", "/api/capabilities/probe", {**headers, "Origin":"https://evil.example"}, "{}")[0], 403)
            self.assertEqual(self.request("POST", "/api/capabilities/probe", {**headers, "Content-Type":"text/plain"}, "{}")[0], 415)
            self.assertEqual(self.request("POST", "/api/capabilities/probe", headers, "[]")[0], 400)
            start.assert_not_called()
            self.assertEqual(self.request("POST", "/api/capabilities/probe", headers, "{}")[0], 202)
            start.assert_called_once()

    def test_get_only_reads_cache_and_rejects_foreign_host(self):
        with patch.object(web_chat.CAPABILITY_PROBES, "start") as start, \
                patch.object(web_chat.ChatHandler, "resolve_working_directory", return_value=Path.cwd()), \
                patch.object(web_chat, "resolve_codex_command", return_value=None), \
                patch.object(web_chat, "resolve_dsh_command", return_value=None), \
                patch.object(web_chat, "resolve_grok_command", return_value=None), \
                patch.object(subprocess, "run", side_effect=AssertionError("unexpected probe")):
            status, data = self.request("GET", "/api/capabilities")
            self.assertEqual(status, 200)
            snapshot = json.loads(data)
            self.assertEqual(set(snapshot), {"probe", "agent_configuration"})
            self.assertEqual(snapshot["probe"]["state"], "not_tested")
            agents = snapshot["agent_configuration"]
            self.assertEqual([a["id"] for a in agents], ["codex", "deepseek-harness", "grok"])
            for agent in agents:
                self.assertEqual(set(agent), {"id", "name", "configuration", "cli_found"})
                self.assertIs(agent["cli_found"], False)
                self.assertIsInstance(agent["name"], str)
                self.assertIsInstance(agent["configuration"], str)
            codex, dsh, grok = (agent["configuration"] for agent in agents)
            for option in ('default_permissions="step1-git"', "--sandbox workspace-write", "--sandbox read-only"):
                self.assertIn(option, codex)
            self.assertIn("未指定 Codex Git 目录", codex)
            for state, notice in (("registered", "已登记"), ("invalid", "专项未启用")):
                with patch.object(self.server, "codex_root_status", state, create=True):
                    status, output = self.request("GET", "/api/capabilities")
                    self.assertEqual(status, 200)
                    description = json.loads(output)["agent_configuration"][0]["configuration"]
                    self.assertIn(notice, description)
                    self.assertNotIn(str(Path.cwd()), description)
            self.assertIn("--profile " + web_chat.DSH_PROFILE, dsh)
            self.assertNotIn("auto", grok)
            for option in ("dontAsk", "Read", "Grep", "Bash", "Write(./**)", "MCPTool(workbench_files__*)",
                           "feature/GitDiscussion", "Bash(git *)", "--no-subagents", "--deny *", "--disable-web-search"):
                self.assertIn(option, grok)
            for text in (codex, grok):
                self.assertIn("专门最终交付", text)
                self.assertIn("受限双路", text)
                self.assertNotIn(str(Path.home()), text)
            start.assert_not_called()
            self.assertEqual(self.request("GET", "/api/capabilities", {"Host":"evil.example"})[0], 403)
        status, page = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertNotIn(b"__CAPABILITY_TOKEN__", page)
        self.assertIn(web_chat.CAPABILITY_TOKEN.encode(), page)


if __name__ == "__main__":
    unittest.main()
