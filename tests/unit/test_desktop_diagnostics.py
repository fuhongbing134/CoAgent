"""Only synthetic tool files and process results, never the machine's CLI installations."""
import os
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop import diagnostics as tools
from workbench.execution.managed_process import ProcessResult


def completed(stdout):
    return ProcessResult("completed", 0, stdout, b"private stderr", "confirmed")


@unittest.skipUnless(os.name == "nt", "Windows local path and handle policy")
class DiagnosticsTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "模拟 安装"
        self.enterContext(patch.dict(os.environ, {
            "ProgramFiles": str(self.root), "PATH": "", "CODEX_CLI": "", "DSH_CLI": "", "GROK_CLI": "",
            "GH_TOKEN": "private", "OPENAI_API_KEY": "private", "NODE_OPTIONS": "private",
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_VALUE_0": "private",
        }))
        self.enterContext(patch.object(tools, "_folder", return_value=self.root))
        self.run = self.enterContext(patch.object(tools.ManagedProcess, "run"))
        self.cli = SimpleNamespace(codex="", dsh="", grok="", program_files=str(self.root))
        self.profile = SimpleNamespace(features=self.cli)

    def write(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not an executable")
        return str(path)

    def test_unverified_program_parent_is_not_a_missing_file(self):
        parent = self.write("placeholder")
        selected = str(Path(parent) / "grok.exe")
        self.assertEqual(tools._probe("grok", {"grok": selected}), tools._UNVERIFIED)
        self.assertEqual(tools._probe("grok", {"grok": self.cli.grok}), tools._MISSING)
        self.run.assert_not_called()

    def agents(self):
        self.cli.codex = self.write("codex.exe")
        self.cli.grok = self.write("grok.exe")
        self.cli.dsh = self.write("resources/runtime/cli/bin/dsh.cmd")
        self.write("DeepSeek Harness.exe")
        self.write("resources/app.asar")

    def delivery(self):
        self.write("Git/cmd/git.exe")
        self.write("GitHub CLI/gh.exe")

    def test_verified_version_queries_are_bounded_disposable_and_redacted(self):
        self.agents()
        self.delivery()
        self.run.side_effect = [completed(text) for text in (
            b"codex-cli 0.177.3\n", b"dsh 0.3.0-rc.3", b"Grok 1.0.77",
            b"git version 2.42.0.windows.1",
            b"gh version 2.66.0 (2025-01-01)\r\nhttps://github.com/cli/cli/releases/tag/v2.66.0\n")]
        with (patch.object(tools, "verified_binary", return_value=True),
              patch.object(tools, "capability", return_value=("0.3.0-rc.3", True))):
            rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
        self.assertEqual([text.split(" · ")[0] for _, text in rows], [
            "版本 0.177.3", "版本 0.3.0-rc.3", "版本 1.0.77", "版本 2.42.0.windows.1", "版本 2.66.0"])
        self.assertEqual(str(rows).count("登录未核实"), 4)
        self.assertNotIn("private", str(rows))
        self.assertNotIn("模拟", str(rows))
        self.assertEqual([Path(c.args[0][0]).name for c in self.run.call_args_list],
                         ["codex.exe", "DeepSeek Harness.exe", "grok.exe", "git.exe", "gh.exe"])
        for invocation in self.run.call_args_list:
            argv, opts = invocation.args[0], invocation.kwargs
            self.assertTrue(Path(argv[0]).is_absolute())
            self.assertEqual(argv[-1], "--version")
            self.assertLessEqual(opts["timeout"], 4)
            self.assertLessEqual(opts["capture_limit"], 4096)
            env = opts["env"]
            self.assertFalse({"GH_TOKEN", "OPENAI_API_KEY", "NODE_OPTIONS", "GIT_CONFIG_COUNT"} & env.keys())
            self.assertEqual(env["HOME"], opts["cwd"])
            self.assertFalse(Path(env["HOME"]).exists())
            if Path(argv[0]).name == "DeepSeek Harness.exe":
                self.assertEqual(env["ELECTRON_RUN_AS_NODE"], "1")
                self.assertTrue(argv[2].endswith("bin.js"))
            else:
                self.assertEqual(len(argv), 2)
        self.assertEqual(os.environ["GH_TOKEN"], "private")

    def test_unknown_binaries_and_mismatched_plugin_do_not_execute(self):
        self.agents()
        rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
        self.assertTrue(all("未执行" in status for _, status in rows[:3]))
        self.assertTrue(all("未找到" in status for _, status in rows[3:]))
        self.run.assert_not_called()

    def test_service_pin_wins_over_host_path_and_pending_preferences(self):
        selected = self.write("service/codex.exe")
        os.environ["CODEX_CLI"] = selected
        web = SimpleNamespace(resolve_codex_command=lambda: selected, resolve_dsh_command=lambda: None,
                              resolve_grok_command=Mock(side_effect=OSError("private")))
        choices = tools.service_candidates(web)
        self.assertEqual(choices, {"program_files": str(self.root), "codex": selected, "dsh": "", "grok": None})
        self.run.assert_not_called()
        os.environ["CODEX_CLI"] = self.write("host/codex.exe")
        os.environ["PATH"] = str(self.root / "host")
        self.cli.codex = self.write("pending/codex.exe")
        self.run.return_value = completed(b"codex-cli 0.177.3")
        with patch.object(tools, "verified_binary", return_value=True):
            rows = tools.inspect_tools(self.profile, candidates=choices)
        self.assertEqual(self.run.call_count, 1)
        self.assertEqual(self.run.call_args.args[0], [selected, "--version"])
        self.assertNotIn("模拟", str(rows))
        self.assertIn("未找到", rows[1][1])
        self.assertIn("无法确认", rows[2][1])

    def test_remote_search_is_not_attempted_at_startup(self):
        selected = self.write("local/grok.exe")
        os.environ["CODEX_CLI"] = r"\\example.invalid\share\codex.exe"
        os.environ["PATH"] = r"\\example.invalid\share"
        os.environ["GROK_CLI"] = selected
        del os.environ["DSH_CLI"]
        web = SimpleNamespace(resolve_codex_command=Mock(), resolve_dsh_command=Mock(),
                              resolve_grok_command=lambda: selected)
        self.assertEqual(tools.service_candidates(web), {
            "program_files": str(self.root), "codex": None, "dsh": None, "grok": selected})
        web.resolve_codex_command.assert_not_called()
        web.resolve_dsh_command.assert_not_called()
        self.run.assert_not_called()

    def test_no_fallback_for_missing_or_malformed_control_data(self):
        self.agents()
        web = SimpleNamespace(resolve_codex_command=lambda: self.cli.codex + " --help",
                              resolve_dsh_command=lambda: "relative.cmd",
                              resolve_grok_command=lambda: "C:/" + "长" * 1024 + ".exe")
        self.assertEqual(tools.service_candidates(web), {
            "program_files": str(self.root), "codex": None, "dsh": None, "grok": None})
        with patch.object(tools, "verified_binary", return_value=True):
            for choices in (None, {}, [], {"codex": 1, "grok": "grok.exe", "dsh": ["private"]},
                            {"codex": self.cli.codex + " --help", "git": self.cli.grok}):
                rows = tools.inspect_tools(self.profile, candidates=choices)
                self.assertTrue(all("无法确认" in status for _, status in rows[:3]))
                self.assertNotIn("private", str(rows))
        self.run.assert_not_called()

    def test_delivery_program_files_must_match_service_and_system(self):
        self.delivery()
        for root in ("", str(self.root / "other"), "relative", 0, None):
            with self.subTest(root=root):
                rows = tools.inspect_tools(self.profile, candidates={"program_files": root})
                self.assertTrue(all("无法确认" in status for _, status in rows[3:]))
        self.run.assert_not_called()

    def test_cancellation_before_or_during_verification_does_not_start_process(self):
        self.delivery()
        stop = threading.Event()
        stop.set()
        with patch.object(tools, "_command") as command:
            self.assertEqual(tools.inspect_tools(self.profile, candidates=vars(self.cli), cancelled=stop), [])
            command.assert_not_called()
            stop.clear()
            command.side_effect = lambda *_: stop.set() or ["git.exe", "--version"]
            self.assertEqual(tools.inspect_tools(self.profile, candidates=vars(self.cli), cancelled=stop), [])
            command.assert_called_once()
        self.run.assert_not_called()

    def test_close_cancels_running_job_and_skips_remaining_tools(self):
        self.delivery()
        stop = threading.Event()

        def close(command, **options):
            self.assertFalse(options["cancelled"]())
            stop.set()
            self.assertTrue(options["cancelled"]())
            return ProcessResult("cancelled", 1, b"private", b"", "confirmed")

        self.run.side_effect = close
        self.assertEqual(tools.inspect_tools(self.profile, candidates=vars(self.cli), cancelled=stop), [])
        self.run.assert_called_once()

    def test_batch_shims_and_links_rejected_before_launch(self):
        self.cli.codex = self.write("bin/codex.cmd")
        self.cli.dsh = self.write("dsh.cmd")
        self.cli.grok = self.write("bin/grok.exe")
        os.link(self.cli.grok, self.root / "alias")
        with patch.object(tools, "verified_binary", return_value=True):
            rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
        self.assertTrue(all("未执行" in status for _, status in rows[:2]))
        self.assertEqual(rows[2][1], tools._UNVERIFIED)
        self.run.assert_not_called()

    def test_inaccessible_parent_and_git_hardlink_skip_only_their_version_checks(self):
        self.cli.codex = self.write("codex.exe")
        self.delivery()
        os.link(self.root / "Git/cmd/git.exe", self.root / "git-alias")
        pin = tools._pin

        def guarded(stack, path):
            if path.name == "codex.exe":
                raise PermissionError("private")
            pin(stack, path)

        self.run.return_value = completed(b"gh version 2.106.1")
        with patch.object(tools, "_pin", side_effect=guarded):
            rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
        self.assertEqual([rows[i][1] for i in (0, 3)], [tools._UNVERIFIED] * 2)
        self.assertNotIn("private", str(rows))
        self.assertIn("2.106.1", rows[4][1])
        self.run.assert_called_once()
        self.assertEqual(Path(self.run.call_args.args[0][0]).name, "gh.exe")

    def test_grok_build_id_is_recognized_but_never_displayed_or_exported(self):
        self.cli.grok = self.write("bin/grok.exe")
        with patch.object(tools, "verified_binary", return_value=True):
            for suffix in (b"", b" (50ca579fa996)", b" (ABCDEF012345)"):
                self.run.return_value = completed(b"grok 1.0.77" + suffix + b"\r\n")
                status = tools._probe("grok", vars(self.cli))
                self.assertEqual(status, "版本 1.0.77 · 登录未核实")
            for suffix in (b" (abcdef)", b" (abcdef0123456)", b" (g00000000000)",
                           b" (abcdef012345) private", b"\n(abcdef012345)", b"\nprivate"):
                self.run.return_value = completed(b"grok 1.0.77" + suffix)
                self.assertIn("格式未识别", tools._probe("grok", vars(self.cli)))
        self.delivery()
        self.run.return_value = completed(b"git version 2.42.0 (50ca579fa996)")
        self.assertIn("格式未识别", tools._probe("git", vars(self.cli)))

    def test_timeout_isolated_from_usable_tool(self):
        self.delivery()
        self.run.side_effect = [ProcessResult("timeout", None, b"private", b"", "confirmed"),
                                completed(b"gh version 2.41.2")]
        rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
        self.assertIn("检查超时", rows[3][1])
        self.assertIn("版本 2.41.2", rows[4][1])
        self.assertNotIn("private", str(rows))

    def test_program_cannot_be_swapped_or_written_until_check_finishes(self):
        self.delivery()

        def check(command, **options):
            executable = Path(command[0])
            with self.assertRaises(PermissionError):
                executable.rename(self.root / "replaced")
            with self.assertRaises(PermissionError):
                executable.write_bytes(b"changed")
            return completed(b"git version 2.1.0")

        self.run.side_effect = check
        self.assertEqual(tools._probe("git", vars(self.cli)), "版本 2.1.0")
        (self.root / "Git/cmd/git.exe").rename(self.root / "released")

    def test_errors_and_unknown_exit_are_never_exported_as_versions(self):
        self.delivery()
        for failed, expected in (
                (completed(b"git version 2.1.0 private"), "格式未识别"),
                (completed(b"git version 2.1.0\nprivate"), "格式未识别"),
                (completed(b"\xff"), "当前不可用"),
                (ProcessResult("completed", 0, b"git version 2.1.0", b"", "unknown"), "退出未确认"),
                (ProcessResult("failed", 1, b"private", b"", "confirmed"), "当前不可用"),
                (OSError("private"), "当前不可用")):
            with self.subTest(expected=expected):
                self.run.side_effect = [failed, completed(b"gh version 1.2.3")]
                rows = tools.inspect_tools(self.profile, candidates=vars(self.cli))
                self.assertIn(expected, rows[3][1])
                self.assertNotIn("private", str(rows))
                self.assertIn("版本 1.2.3", rows[4][1])
