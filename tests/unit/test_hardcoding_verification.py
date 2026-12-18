"""REQ-016 A7/A8. Synthetic clients, HTTP doubles and private temporary schema fixtures."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from tests.unit import test_concurrency_backend as probe
from tests.verify import smoke_test as smoke
from workbench.adapters import cli_candidates, model_selection, web_backends


class HistoricalSmokeTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.db = Path(temp).resolve() / "fixture.db"
        self.targets = ["--base-url", "http://127.0.0.1:8765", "--db", str(self.db)]
        self.enterContext(patch.dict(os.environ, AGENT_BRIDGE_DB=str(self.db)))
        self.http = self.enterContext(patch.object(smoke, "get_json"))
        self.resolvers = [self.enterContext(patch.object(web_backends, f"resolve_{name}_command",
                                                       return_value="private-cli-location"))
                          for name in ("codex", "dsh", "grok")]
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("CLI started")))

    def invoke(self, args, code):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(smoke.main(args), code)
        lines = output.getvalue().splitlines()
        self.assertIn("schema2", lines[0])
        self.assertEqual(json.loads(lines[-1].removeprefix("SUMMARY "))["exit_code"], code)
        self.assertNotIn(str(self.db), output.getvalue())
        self.assertNotIn("private-cli-location", output.getvalue())
        return output.getvalue()

    def assert_no_probes(self):
        self.http.assert_not_called()
        for resolver in self.resolvers:
            resolver.assert_not_called()

    def test_help_and_incomplete_targets_are_offline_even_with_inherited_database(self):
        with patch.object(sqlite3, "connect") as connect:
            with redirect_stdout(io.StringIO()) as help_text, self.assertRaises(SystemExit) as exit_code:
                smoke.main(["--help"])
            self.assertEqual(exit_code.exception.code, 0)
            self.assertIn("schema2", help_text.getvalue())
            for args, missing in [([], "--base-url"), (self.targets[:2], "--db"),
                                  (self.targets[2:], "--base-url"), (self.targets[:3] + [""], "--db")]:
                self.assertIn(missing, self.invoke(args, 2))
            connect.assert_not_called()
        self.assert_no_probes()

    def test_invalid_endpoints_do_not_touch_targets(self):
        with patch.object(sqlite3, "connect") as connect, patch("sys.stderr", io.StringIO()), redirect_stdout(io.StringIO()):
            for url in ("http://localhost:65536", "http://localhost:0", "http://localhost:abc",
                        "http://@localhost", "https://localhost", "http://host.invalid", "http://localhost/path"):
                with self.assertRaises(SystemExit) as exc:
                    smoke.main(["--base-url", url, *self.targets[2:]])
                self.assertEqual(exc.exception.code, 2)
            connect.assert_not_called()
        self.assert_no_probes()

    def test_other_schema_skips_business_tables_and_clients(self):
        db = sqlite3.connect(self.db)
        db.execute("PRAGMA user_version=5")
        db.close()
        trace = []
        connect = sqlite3.connect

        def observe(path, **options):
            self.assertTrue(path.endswith("?mode=ro"))
            conn = connect(path, **options)
            conn.set_trace_callback(trace.append)
            return conn

        with patch.object(sqlite3, "connect", side_effect=observe):
            self.assertIn("Not applicable", self.invoke(self.targets, 2))
        self.assertEqual(trace, ["PRAGMA query_only=ON", "BEGIN", "PRAGMA user_version", "ROLLBACK"])
        self.assert_no_probes()

    def test_missing_or_broken_schema_does_not_pass(self):
        self.assertIn("FAIL database_read", self.invoke(self.targets, 1))
        self.assertFalse(self.db.exists())
        db = sqlite3.connect(self.db)
        db.execute("PRAGMA user_version=2")
        db.close()
        self.assertIn("FAIL database_read", self.invoke(self.targets, 1))
        self.assert_no_probes()

    def test_old_sample_retains_three_client_checks_and_exit_codes(self):
        db = sqlite3.connect(self.db)
        db.executescript("""
            PRAGMA user_version=2;
            CREATE TABLE execution_domains(agent_id,conversation_id,state,owner_run_id,instance_id,fence);
            CREATE TABLE execution_runs(run_id,agent_id,conversation_id,state,instance_id,
                source_message_id,source_job_id,source_call_id,cancel_requested,exit_confirmed,config_snapshot);
            INSERT INTO execution_runs VALUES ('run','codex','room','completed','fixture',1,NULL,NULL,0,1,'{}');
        """)
        db.close()
        ids = ["codex", "deepseek-harness", "grok"]
        agents = dict(agents=[dict(agent_id=name) for name in ids], codex_cli_available=True,
                      dsh_cli_available=True, grok_cli_available=True)
        capabilities = dict(agent_configuration=[dict(id=name, cli_found=True) for name in ids])
        self.http.side_effect = [agents, capabilities, agents, capabilities, agents, capabilities]
        self.assertIn("PASS schema_version", self.invoke(self.targets, 0))
        self.resolvers[-1].return_value = None
        self.assertIn("FAIL local_cli_grok", self.invoke(self.targets, 1))
        self.resolvers[-1].side_effect = PermissionError()
        self.assertIn("UNVERIFIED local_cli_grok", self.invoke(self.targets, 2))


class ExperimentIdentityTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.dict(os.environ, {"LOCALAPPDATA": str(self.root)}, clear=True))
        self.which = self.enterContext(patch.object(cli_candidates.shutil, "which", return_value=None))
        self.enterContext(patch.object(subprocess, "Popen", side_effect=AssertionError("CLI started")))

    def file(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_codex_uses_same_newest_install_as_daily_not_alphabetical(self):
        older = self.file("OpenAI/Codex/bin/a/codex.exe")
        newer = self.file("OpenAI/Codex/bin/z/codex.exe")
        os.utime(older, (100, 100))
        os.utime(newer, (200, 200))
        self.assertEqual(web_backends.resolve_codex_command(), str(newer))
        target = probe.client_identity("codex", newer, "0.177.3")
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "codex-cli 0.177.3\n")) as run:
            client, report = probe.select_client("codex", target)
        self.assertEqual(run.call_args.args[0], [str(newer), "--version"])
        self.assertEqual(client.command, newer)
        self.assertEqual((report["source"], report["fixed_target"]), ("install_mtime", "match"))
        self.assertEqual(report["workbench_selection"], "unverified")
        self.assertNotIn("codex.exe", json.dumps(report))

    def test_override_never_falls_back_and_path_precedes_install(self):
        path = self.file("somewhere/codex.exe")
        installed = self.file("OpenAI/Codex/bin/z/codex.exe")
        self.which.return_value = str(path)
        self.assertEqual(cli_candidates.codex_candidate(), (str(path), "path"))
        self.which.return_value = None
        for env, discover in [("CODEX_CLI", cli_candidates.codex_candidate),
                              ("DSH_CLI", cli_candidates.dsh_candidate)]:
            os.environ[env] = str(installed)
            self.assertEqual(discover(), (str(installed), "override"))
            os.environ[env] = str(self.root / "missing.exe")
            self.assertEqual(discover(), (None, "override"))

    def test_path_or_version_difference_precedes_missing_information(self):
        one = self.file("one/codex.exe")
        other = self.file("other/codex.exe")
        for candidate, version, expected in [(one, None, "unverified"), (None, "1.0.0", "unverified"),
                                              (other, None, "mismatch"), (None, "2.0.0", "mismatch")]:
            actual = probe.client_identity("codex", one, "1.0.0")
            target = probe.client_identity("codex", candidate, version)
            self.assertEqual(probe.compare_clients("codex", actual, target), expected)
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "private-path 0.1.2")):
            self.assertIsNone(probe.get_cli_version(str(one)))

    @unittest.skipUnless(os.name == "nt", "Windows experiment entry")
    def test_simulated_overlap_does_not_turn_target_mismatch_into_workbench_proof(self):
        command = self.file("selected/codex.exe")
        os.environ["CODEX_CLI"] = str(command)
        target = self.file("different/codex.exe")

        def synthetic_run(prep, result):
            marker = prep["marker"]
            result.update(rc=0, out=json.dumps({"type": "thread.started", "thread_id": "private-" + marker}))
            prep["answer"].write_text(f"PROBE_START {marker} 1\nPROBE_END {marker} 20000000001", encoding="utf-8")

        with patch.object(probe, "_run_one", synthetic_run), patch.object(probe, "get_cli_version", return_value=None), \
                patch.object(tempfile, "tempdir", str(self.root)), redirect_stdout(io.StringIO()) as output:
            code = probe.main(["--backend", "codex", "--repeat", "1", "--target-cli", str(target),
                               "--evidence-root", str(self.root)])
        self.assertEqual(code, 0)
        report = json.loads(next(self.root.glob("codex_*/run_meta.json")).read_text(encoding="utf-8"))
        self.assertEqual(report["client"]["fixed_target"], "mismatch")
        self.assertEqual(report["client"]["comparison_scope"], "before_first_round")
        self.assertEqual(report["client"]["workbench_selection"], "unverified")
        for private in ("private-", "codex.exe", str(self.root), sys.executable):
            self.assertNotIn(private, str(report) + output.getvalue())

    @unittest.skipUnless(os.name == "nt", "Windows desktop runtime")
    def test_unverified_desktop_candidate_never_launches_or_falls_back(self):
        shim = self.file("Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd")
        self.assertEqual(cli_candidates.dsh_candidate(), (str(shim), "desktop_shim"))
        with patch.object(model_selection, "capability", return_value=("未知", False)) as verify:
            for source in ("desktop_shim", "override"):
                if source == "override":
                    os.environ["DSH_CLI"] = str(shim)
                    self.file("Programs/DeepSeek Harness/DeepSeek Harness.exe")
                    self.file("Programs/DeepSeek Harness/resources/app.asar")
                with redirect_stdout(io.StringIO()) as output:
                    self.assertEqual(probe.main(["--backend", "dsh"]), 2)
                first = output.getvalue().splitlines()[0]
                self.assertEqual(json.loads(first.removeprefix("CLIENT "))["source"], source)
                self.assertNotIn("dsh.cmd", first)
            verify.assert_called_once()
        os.environ["DSH_CLI"] = str(self.root / "missing.cmd")
        self.assertEqual(cli_candidates.dsh_candidate(), (None, "override"))

    @unittest.skipUnless(os.name == "nt", "Windows desktop runtime")
    def test_desktop_compares_both_electron_and_asar_entry_and_launches_checked_pair(self):
        shim = self.file("Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd")
        exe = self.file("Programs/DeepSeek Harness/DeepSeek Harness.exe")
        archive = self.file("Programs/DeepSeek Harness/resources/app.asar")
        target = probe.client_identity("dsh", shim, "0.3.0-rc.3")
        pair = next(key for key, version in model_selection.DSH_BUILDS.items() if version == target.version)
        with patch.object(model_selection, "_digest", side_effect=pair):
            client, report = probe.select_client("dsh", target)
        self.assertEqual(report["fixed_target"], "match")
        command, node = probe.build_command("dsh", client, self.root, self.root / "answer.txt")
        self.assertTrue(node)
        self.assertEqual(command[:3], [str(exe), "--expose-internals",
                         str(archive / "dsh/node_modules/@deepseek-ai/dsh/lib/bin.js")])
        for shell, entry in ((self.root / "another.exe", client.entry), (exe, archive / "other.js")):
            other = probe.Client(shim, shell, entry, None)
            self.assertEqual(probe.compare_clients("dsh", client, other), "mismatch")
        incomplete = probe.Client(shim, exe, None, client.version)
        self.assertEqual(probe.compare_clients("dsh", client, incomplete), "unverified")

    @unittest.skipUnless(os.name == "nt", "Windows desktop runtime")
    def test_desktop_update_between_rounds_stops_before_new_launch(self):
        self.file("Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd")
        self.file("Programs/DeepSeek Harness/DeepSeek Harness.exe")
        self.file("Programs/DeepSeek Harness/resources/app.asar")

        def prepare(backend, cli, marker, sleep_s):
            directory = self.root / marker
            directory.mkdir()
            return {"marker": marker, "workdir": directory, "answer": directory / "answer"}

        with patch.object(probe, "prepare_run", side_effect=prepare) as prepare_mock, \
                patch.object(probe, "_run_one") as run, redirect_stdout(io.StringIO()) as output, \
                patch.object(model_selection, "capability", side_effect=[("0.3.0-rc.3", True), ("未知", False)]):
            code = probe.main(["--backend", "dsh", "--repeat", "2", "--evidence-root", str(self.root)])
        self.assertEqual((code, prepare_mock.call_count, run.call_count), (2, 2, 2))
        self.assertIn("停止后续实验", output.getvalue())
