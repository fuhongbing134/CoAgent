"""REQ-020 D13. No program, credentials, external service or project required."""
from contextlib import ExitStack
from pathlib import Path
import json
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

from workbench.adapters.grok_adapter import command as grok_command
from workbench.desktop import member_auth, member_command as tools
from workbench.desktop.member_packages import DEEPSEEK, MemberError


_GROK_RETRY = {"GROK_MAX_RETRIES": "2", "GROK_TURN_TRANSIENT_RETRY": "false"}


@unittest.skipUnless(os.name == "nt", "Windows desktop paths")
class MemberCommandTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        self.project = self.temp / "test project"
        self.project.mkdir()
        self.root = self.temp / "isolated"
        self.root.mkdir()
        self.env = {"TEMP": str(self.root)}
        self.prompt = str(self.temp / "in.txt")
        self.answer = str(self.temp / "out.txt")
        self.probe = stack.enter_context(patch.object(tools, "_probe"))
        self.catalog = stack.enter_context(patch.object(tools.policy, "_restricted_catalog",
                                                         return_value=self.root / "catalog.json"))
        self.policy = stack.enter_context(patch.object(tools.member_dsh.dsh_planning, "_probe"))
        # Command fixtures never start the native loader. Keep their paths in
        # the caller's own TEMP even if it exceeds that loader's path budget.
        self.home_check = stack.enter_context(patch.object(tools, "check_home"))

    def codex(self, *, resume=False, mode="workspace-write"):
        return [sys.executable, "exec", "--sandbox", mode, "--cd", str(self.project),
                *(["resume"] if resume else []), "--json", "--skip-git-repo-check",
                "--output-last-message", self.answer, *(["sid_1"] if resume else []), "-"]

    def grok(self, final=False):
        return grok_command(sys.executable, self.prompt, self.project, "sid_2", final)

    def launch(self, agent, command, permission, *, broker=True):
        args = [sys.executable, "-I", "-B", str(self.temp / "test.py"), str(self.project),
                str(self.root / "receipts"), permission] if broker else None
        return tools.restrict(agent, command, self.env, self.project, permission, args)

    def codex_status(self, servers=()):
        self.probe.side_effect = [
            "hooks stable true\nsqlite stable true",
            "hooks stable false\nsqlite stable true",
            json.dumps([{"name": name, "enabled": True} for name in servers]),
        ]

    def grok_status(self, **extra):
        data = dict(hooks=[], plugins=[], mcpServers=[], lspServers=[],
                    permissions={"managedSettingsExists": False, "managedSettingsActive": False},
                    configSources={"layers": []})
        self.probe.return_value = json.dumps({**data, **extra})

    def test_codex_preserves_resume_output_and_limits_approvals_to_grant(self):
        self.codex_status(["workbench_files"])
        args = self.launch("codex", self.codex(resume=True), "read")
        self.assertEqual(args[args.index("--sandbox") + 1], "read-only")
        self.assertIn("--ignore-user-config", args)
        self.assertEqual(args[args.index("--cd") + 1], str(self.root / "work"))
        self.assertEqual(args[-7:], ["resume", "--json", "--skip-git-repo-check",
                                     "--output-last-message", self.answer, "sid_1", "-"])
        self.assertIn('mcp_servers.workbench_files.tools.read_file.approval_mode="approve"', args)
        self.assertNotIn("edit_file", str(args))
        self.assertNotIn("approval_policy=", str(args))
        self.assertNotIn("workspace-write", args)
        self.assertNotIn("default_tools_approval_mode", str(args))
        self.assertTrue(_GROK_RETRY.keys().isdisjoint(self.env))

    def test_codex_no_tools_is_fresh_without_an_mcp(self):
        self.codex_status()
        args = self.launch("codex", self.codex(mode="read-only"), "none", broker=False)
        self.assertNotIn("mcp_servers", str(args))
        self.assertNotIn("resume", args)
        self.assertIn('web_search="disabled"', args)

    def test_codex_blocks_unexpected_server_and_extra_profile(self):
        self.codex_status(["other", "workbench_files"])
        with self.assertRaises(MemberError):
            self.launch("codex", self.codex(), "write")
        with self.assertRaises(MemberError):
            self.launch("codex", [sys.executable, "--profile", "other", *self.codex()[1:]], "write")
        with self.assertRaises(MemberError):
            self.launch("codex", self.codex(mode="read-only"), "write")

    def test_only_grok_business_launch_gets_one_retry_without_turn_resubmission(self):
        self.grok_status()
        ambient = {"GROK_MAX_RETRIES": "9", "GROK_TURN_TRANSIENT_RETRY": "true"}
        with patch.dict(os.environ, ambient):
            login = member_auth.environment("grok", self.root)
            self.assertTrue(_GROK_RETRY.keys().isdisjoint(login))
            self.env = login.copy()
            fresh = grok_command(sys.executable, self.prompt, self.project, None, False)
            args = self.launch("grok", fresh, "none", broker=False)
            self.assertNotIn("--resume", args)
            self.assertEqual(self.probe.call_args.args[1], ["inspect", "--json"])
            self.assertTrue(_GROK_RETRY.keys().isdisjoint(self.probe.call_args.args[3]))
            self.assertEqual({key: self.env.get(key) for key in _GROK_RETRY}, _GROK_RETRY)
            self.assertEqual({key: os.environ.get(key) for key in ambient}, ambient)
            self.assertTrue(_GROK_RETRY.keys().isdisjoint(member_auth.environment("grok", self.root)))

    def test_grok_only_discovers_and_calls_managed_tools(self):
        self.grok_status()
        args = self.launch("grok", self.grok(), "write")
        self.assertEqual(args[2], self.prompt)
        self.assertIn("sid_2", args)
        self.assertEqual({key: self.env.get(key) for key in _GROK_RETRY}, _GROK_RETRY)
        self.assertEqual(args[args.index("--cwd") + 1], str(self.root / "work"))
        self.assertIn("--tools=search_tool,use_tool", args)
        self.assertEqual([args[i + 1] for i, v in enumerate(args) if v == "--allow"],
                         ["MCPTool(workbench_files__read_file)", "MCPTool(workbench_files__create_file)",
                          "MCPTool(workbench_files__edit_file)"])
        profile = Path(args[args.index("--agent") + 1])
        self.assertNotIn(self.project, profile.parents)
        guidance = profile.read_text(encoding="utf-8")
        for term in ("workbench_files read_file", "search_tool", "partial", "only that lookup once",
                     "use_tool", "tool_input", "Never retry"):
            self.assertIn(term, guidance)
        self.assertEqual(self.env["GROK_MANAGED_MCPS_ENABLED"], "0")

    def test_grok_no_tools_explicitly_removes_last_two_builtins(self):
        self.grok_status()
        args = self.launch("grok", self.grok(True), "none", broker=False)
        self.assertIn("--tools=search_tool,use_tool", args)
        self.assertIn("--disallowed-tools=search_tool,use_tool", args)
        self.assertNotIn("--agent", args)
        self.assertNotIn("--allow", args)
        self.assertIn("--deny", args)
        self.assertEqual({key: self.env.get(key) for key in _GROK_RETRY}, _GROK_RETRY)

    def test_grok_does_not_relax_final_or_allow_external_plugins(self):
        self.grok_status(plugins=[{"name": "other"}])
        with self.assertRaises(MemberError):
            self.launch("grok", self.grok(True), "read")
        with self.assertRaises(RuntimeError):
            self.launch("grok", self.grok(), "write")
        self.assertTrue(_GROK_RETRY.keys().isdisjoint(self.env))

    def test_deepseek_account_only_no_tools_and_stable_cwd(self):
        self.env["DSH_HOME"] = str(self.temp / "client")
        command = [sys.executable, "--profile", "headless", "--patch", "legacy",
                   "--json", "--session-id", "sid_3", "-"]
        args = self.launch(DEEPSEEK, command, "none", broker=False)
        self.assertNotIn("legacy", args)
        self.assertEqual(args[-4:], command[-4:])
        self.assertLess(args.index("--patch"), args.index("--permission-mode"))
        self.assertEqual(self.env["DSH_PERMISSION_MODE"], "read-only")
        self.assertTrue(_GROK_RETRY.keys().isdisjoint(self.env))
        self.assertTrue((self.temp / "work").is_dir())
        self.policy.assert_called_once()
        self.home_check.assert_called_once_with(DEEPSEEK, self.temp)
        layer = json.loads(Path(args[args.index("--patch") + 1]).read_bytes())
        records = {row["id"]: row for row in layer if "id" in row}
        self.assertEqual(records["agent-default-model"]["config"]["provider"], "deepseek-account")
        self.assertEqual(records["tool-registry-native"]["config"]["allow"], [])
        self.assertTrue(records["tool-fs"]["disabled"])
        self.assertTrue(records["tool-bash"]["disabled"])

    def test_deepseek_exposes_only_broker_schema_with_read_authorization(self):
        self.env["DSH_HOME"] = str(self.temp / "client")
        command = [sys.executable, "--profile", "headless", "--json", "-"]
        with patch.object(tools.member_dsh, "_verify") as probe:
            args = self.launch(DEEPSEEK, command, "read")
        probe.assert_called_once()
        self.assertEqual(probe.call_args.args[-1], "read")
        self.assertEqual(args.count("--patch"), 2)
        overlay = json.loads((self.root / "tools.json").read_bytes())
        self.assertEqual(overlay[-1]["config"]["allow"], ["read_file"])
        script = (self.root / "workbench-files.mjs").read_text(encoding="utf-8")
        self.assertIn('const allowed = ["read_file"];', script)
        self.assertIn("shell:false", script)
        self.assertNotIn("COAGENT_COMMAND", script)
        self.assertEqual(args[args.index("--permission-mode") + 1], "read-only")
        no_native = json.loads((self.root / "policy.json").read_bytes())
        disabled = {row["id"] for row in no_native if row.get("disabled")}
        self.assertTrue({"tool-pwsh", "tool-bash", "tool-fs", "tool-fs-search"} <= disabled)

    def test_deepseek_unknown_profile_blocks_ordinary_launch(self):
        self.env["DSH_HOME"] = str(self.temp / "client")
        command = [sys.executable, "--profile", "headless", "--json", "-"]
        with patch.object(tools.member_dsh, "ManagedProcess") as managed:
            result = managed.return_value.run.return_value
            result.outcome = "completed"
            result.returncode = 0
            result.exit_evidence = "confirmed"
            result.stderr = b""
            result.stdout = b"unexpected profile"
            with self.assertRaises(MemberError):
                self.launch(DEEPSEEK, command, "write")
            self.assertEqual(managed.return_value.run.call_args.args[0][-1], "--dump-config")

    def test_broker_cannot_change_the_project_or_elevate_a_read_grant(self):
        args = [sys.executable, "test.py", str(self.temp / "other"), str(self.temp), "read"]
        with self.assertRaises(MemberError):
            tools.restrict("grok", self.grok(), self.env, self.project, "read", args)
        args[-3] = str(self.project)
        args[-1] = "write"
        with self.assertRaises(MemberError):
            tools.restrict("codex", self.codex(), self.env, self.project, "read", args)

    def test_missing_broker_or_unknown_permissions_are_rejected(self):
        for agent, permission, broker in (("codex", "read", False), ("grok", "none", True),
                                          (DEEPSEEK, "admin", True), ("other", "none", False)):
            with self.assertRaises(MemberError):
                self.launch(agent, self.codex(), permission, broker=broker)
        self.probe.assert_not_called()

    def test_does_not_run_from_unexpected_contents(self):
        (self.root / "work").mkdir()
        (self.root / "work" / "extra").touch()
        with self.assertRaises(MemberError):
            self.launch("codex", self.codex(), "read")
        self.probe.assert_not_called()
