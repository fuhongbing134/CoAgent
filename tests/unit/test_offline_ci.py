"""C1 runner contracts, counted separately from the 16 product methods."""
import json
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from tools.ci.guards import Guard, GuardRejected, ToolUnavailable, minimal_environment, require_executable
from tools.ci.manifest import SELECTED, STDIO_SOURCE, validate_selection
from tools.ci.run_offline import PreparationError, aggregate, collect_group, fresh_output
from workbench.execution.managed_process import ProcessResult
from tools.ci.worker import RecordedResult


ROOT = Path(__file__).resolve().parents[2]


class OfflineCiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.owned = Path(self.temp.name).resolve()
        self.node = self.owned / "node.exe"
        self.powershell = self.owned / "powershell.exe"
        self.guard = Guard(ROOT, self.owned, self.node, self.powershell)

    def test_fixed_selection_rejects_missing_duplicate_reordered_and_extra(self):
        self.assertEqual(len(validate_selection()), 16)
        for selection in (SELECTED[:-1], SELECTED + (SELECTED[0],),
                          (SELECTED[0],) + SELECTED[:-1], tuple(reversed(SELECTED))):
            with self.subTest(selection=len(selection)), self.assertRaises(ValueError):
                validate_selection(selection)

    def test_database_boundary_handles_uris_memory_and_escape(self):
        self.guard.database(":memory:")
        self.guard.database(self.owned / "state.db")
        self.guard.database((self.owned / "state.db").as_uri() + "?mode=rw")
        self.guard.database("file::memory:?cache=shared")
        for path in (ROOT / "agent_bridge.db", (ROOT / "agent_bridge.db").as_uri() + "?mode=ro",
                     self.owned / ".." / "escape.db", "file://remote/share/db?mode=ro", ""):
            with self.subTest(kind=type(path).__name__), self.assertRaises(GuardRejected):
                self.guard.database(path)

    def test_node_process_allowlist_rejects_shell_unknown_script_cwd_and_env(self):
        self.guard.method = SELECTED[11]
        command = ["node", str(ROOT / "tests/unit/test_frontend.cjs")]
        self.assertEqual(self.guard.ordinary(command, cwd=self.owned)[0], str(self.node))
        for other, options in ((command, {"shell": True}),
                               (["node", "unknown.cjs"], {}),
                               (command, {"cwd": ROOT}),
                               (command, {"env": {**os.environ, "C1_UNAPPROVED": "1"}})):
            kwargs = {"cwd": self.owned, **options}
            with self.subTest(options=list(options)), self.assertRaises(GuardRejected):
                self.guard.ordinary(other, **kwargs)

    def test_powershell_capture_is_exact_and_never_the_real_interpreter(self):
        self.guard.method = SELECTED[12]
        capture = self.owned / "capture.ps1"
        record = str(self.owned / "captured.json").replace("'", "''")
        capture.write_text(
            "[pscustomobject]@{arguments=@($args | ForEach-Object { [string]$_ });database=$env:AGENT_BRIDGE_DB;"
            "recovery=$env:AGENT_EXECUTION_RECOVERY;deadline=$env:AGENT_A4_DEADLINE;"
            "seconds=$env:AGENT_A4_WAIT_SECONDS;version=$PSVersionTable.PSVersion.ToString()} "
            "| ConvertTo-Json | Set-Content -Encoding UTF8 -LiteralPath '" + record + "'\nexit 0\n", encoding="ascii")
        command = [str(self.powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(ROOT / "start_workbench.ps1"), "-Python", str(capture),
                   "-Database", str(self.owned / "existing database.db"), "-Port", "8879"]
        self.assertEqual(self.guard.ordinary(command, cwd=self.owned), command)
        replaced = command.copy()
        replaced[8] = sys.executable
        with self.assertRaises(GuardRejected):
            self.guard.ordinary(replaced, cwd=self.owned)
        capture.write_text("exit 0\n", encoding="ascii")
        with self.assertRaises(GuardRejected):
            self.guard.ordinary(command, cwd=self.owned)

    def test_native_python_sources_are_fixed_and_markers_owned(self):
        self.guard.method = SELECTED[14]
        self.guard.native([sys.executable, "-B", "-c", STDIO_SOURCE], cwd=self.owned,
                          env={**os.environ, "JOB_TEST": "value"})
        with self.assertRaises(GuardRejected):
            self.guard.native([sys.executable, "-B", "-c", "pass"], cwd=self.owned)
        self.guard.method = SELECTED[15]
        source = f"open({str(self.owned / 'ran')!r},'w').write('ran')"
        self.guard.native([sys.executable, "-B", "-c", source], cwd=self.owned)
        for value in (source + ";import os", f"open({str(ROOT / 'ran')!r},'w').write('ran')"):
            with self.subTest(value=len(value)), self.assertRaises(GuardRejected):
                self.guard.native([sys.executable, "-B", "-c", value], cwd=self.owned)

    def test_report_does_not_turn_skips_missing_duplicates_or_failure_green(self):
        passed = {"name": "controlled", "status": "passed", "discovered": 1, "executed": 1}
        self.assertEqual(aggregate([passed])["status"], "passed")
        for key in ("skipped", "missing", "duplicates", "failures", "errors"):
            with self.subTest(key=key):
                self.assertEqual(aggregate([{**passed, key: 1}])["status"], "failed")
        self.assertEqual(aggregate([passed, passed])["status"], "failed")
        self.assertEqual(aggregate([])["status"], "failed")
        result = RecordedResult()
        unittest.TestSuite([unittest.FunctionTestCase(lambda: self.skipTest("controlled skip"))]).run(result)
        self.assertEqual(result.summary()["skipped"], 1)
        self.assertNotIn("controlled skip", json.dumps(result.summary()))

    def test_popen_class_and_windows_canonical_audit_remain_strict(self):
        class CompatibleSubclass(subprocess.Popen):
            pass
        self.assertTrue(issubclass(CompatibleSubclass, subprocess.Popen))
        self.guard.method = SELECTED[11]
        command = [str(self.node), str(ROOT / "tests/unit/test_frontend.cjs")]
        self.guard.launch.command = command
        canonical = subprocess.list2cmdline(command) if os.name == "nt" else command
        self.guard.audit_process(str(self.node), canonical, self.owned, None)
        for executable, line, cwd, env in (
                (str(self.node), canonical + " unexpected" if isinstance(canonical, str) else command + ["unexpected"], self.owned, None),
                (str(self.powershell), canonical, self.owned, None),
                (str(self.node), canonical, ROOT, None),
                (str(self.node), canonical, self.owned, {**os.environ, "C1_UNAPPROVED": "1"})):
            with self.subTest(executable=Path(executable).name), self.assertRaises(GuardRejected):
                self.guard.audit_process(executable, line, cwd, env)
        self.guard.launch.command = None
        with self.assertRaisesRegex(GuardRejected, "unregistered_process_alias_rejected"):
            self.guard.audit_process(str(self.node), canonical, self.owned, None)

    def test_unknown_owned_job_stops_next_worker_and_keeps_prior_results(self):
        calls = []

        class FakeOwnedJob:
            # This simulates supervisor error handling; it is not OS exit evidence.
            def run(owner, command, **options):
                ordinal = len(calls)
                calls.append(command)
                failed = ordinal == 1
                path = Path(command[command.index("--result") + 1])
                path.write_text(json.dumps({
                    "name": command[command.index("--name") + 1],
                    "status": "failed" if failed else "passed", "discovered": 1,
                    "executed": 1, "failures": int(failed), "errors": 0, "skipped": 0,
                    "missing": 0, "duplicates": 0, "subtests": []}), encoding="utf-8")
                return ProcessResult("failed" if failed else "completed", int(failed), b"", b"",
                                     "unknown" if failed else "confirmed", "InjectedQueryFailure" if failed else None)

        report = {"products": aggregate([]), "phases": {}}
        with patch("tools.ci.run_offline.ManagedProcess", FakeOwnedJob):
            with self.assertRaisesRegex(PreparationError, "worker_exit_unconfirmed"):
                collect_group(ROOT, self.owned, self.node, self.powershell, "product", SELECTED[:3],
                              report, time.monotonic())
        self.assertEqual(len(calls), 2, "unknown exit must prevent the third dispatch")
        self.assertEqual(report["products"]["executed"], 2)
        self.assertEqual(report["products"]["failures"], 1)
        self.assertEqual([m["name"] for m in report["products"]["methods"]], list(SELECTED[:2]))
        self.assertEqual(report["products"]["methods"][0]["status"], "passed")
        self.assertEqual(report["products"]["methods"][1]["supervision"]["exit_evidence"], "unknown")
        self.assertEqual(report["products"]["status"], "failed")
        self.assertEqual(report["phases"]["supervision"], "failed")

    def test_new_output_and_tool_requirements_fail_closed(self):
        output = self.owned / "new-output"
        self.assertEqual(fresh_output(output), output)
        with self.assertRaises(ValueError):
            fresh_output(output)
        for path in (self.owned / "missing-node.exe", Path("node")):
            with self.assertRaises(ToolUnavailable):
                require_executable(path, "node")
        with patch.dict(os.environ, {"PSMODULEPATH": "untrusted-host-module-path",
                                     "PSMODULEANALYSISCACHEPATH": "untrusted-host-cache"}):
            env = minimal_environment(self.owned, self.node, self.powershell)
        self.assertEqual(env["PSMODULEPATH"].split(os.pathsep),
                         [str(self.powershell.parent / "Modules" / name) for name in
                          ("Microsoft.PowerShell.Management", "Microsoft.PowerShell.Utility")])
        self.assertEqual(Path(env["PSMODULEANALYSISCACHEPATH"]),
                         self.owned / "powershell-module-analysis.cache")
        self.assertFalse(Path(env["PSMODULEANALYSISCACHEPATH"]).exists())
        self.assertEqual(env["RUN_LIVE_AGENT_TESTS"], "0")
        self.assertEqual(Path(env["AGENT_BRIDGE_DB"]).parent, self.owned)
        self.assertFalse({"HOME", "CODEX_HOME", "OPENAI_API_KEY", "HTTPS_PROXY"} & env.keys())


if __name__ == "__main__":
    unittest.main()
