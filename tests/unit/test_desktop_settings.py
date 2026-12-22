"""REQ-019 A4. Disposable local stores, no authenticated tools or requests."""
from contextlib import closing, ExitStack
from dataclasses import asdict
import hashlib
import http.client
import json
import os
from pathlib import Path
import socket
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.desktop.controller import Controller, DeadlineBlocked
from workbench.desktop.continuity import _stamp, checkpoint
from workbench.desktop.profile import CheckpointConflict, Profile, StartupConflict
from workbench.desktop.setup import _selection, fields, save_pending, selected, summary
from workbench.storage.database_schema import ensure_schema


@unittest.skipUnless(os.name == "nt", "Windows local paths and identity guards")
class SettingsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.project = self.home / "项目 A"
        (self.project / "specs").mkdir(parents=True)
        for name in ("AGENTS.md", "specs/README.md"):
            (self.project / name).write_text("sample")
        git = self.project / ".git"
        (git / "refs").mkdir(parents=True)
        (git / "objects").mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main")
        self.db = self.home / "sample.db"
        ensure_schema(self.db)
        self.path = self.home / "desktop" / "startup.json"
        self.history = self.home / "API 历史"
        self.data = self.home / "资料"
        self.history.mkdir()
        self.data.mkdir()
        for program in ("unused.exe", "unused.cmd"):
            (self.home / program).write_bytes(b"fixture only")
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_")}
        env.update(LOCALAPPDATA=str(self.home), AGENT_BRIDGE_DB=str(self.db),
                   AGENT_R3_SAFE_RETRY="1", AGENT_R6_READONLY_PARALLEL="1",
                   CODEX_CLI=str(self.home / "unused.exe"), DSH_CLI=str(self.home / "unused.cmd"),
                   GROK_CLI=str(self.home / "unused.exe"))
        self.enterContext(patch.dict(os.environ, env, clear=True))
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.values = dict(fields(None), project=str(self.project), port=str(probe.getsockname()[1]),
                               docs_enabled=False)
        self.initial = selected(self.values)
        self.initial.save(self.path)
        self.session = SimpleNamespace(owner=Controller(self.initial), done=threading.Event(),
                                       closing=threading.Lock(), save_to=self.path)
        self.session.owner.settings_path = self.path
        self.github = dict(delivery_enabled=True, root=str(self.project), repo="sample/repo", account="sample")

    def test_only_an_empty_wal_can_appear_or_disappear(self):
        wal = Path(f"{self.db}-wal")
        journal = Path(f"{self.db}-journal")
        self.assertFalse(wal.exists())
        self.assertFalse(journal.exists())
        before = self.path.read_bytes()
        wal.touch()
        self.assertEqual(Profile.load(self.path), self.initial)
        self.assertEqual(selected(self.values), self.initial)
        self.assertTrue(wal.is_file())
        wal.unlink()
        self.assertEqual(Profile.load(self.path), self.initial)
        for path, data in ((wal, b"x"), (journal, b""), (journal, b"x")):
            with self.subTest(file=path.name, size=len(data)):
                path.write_bytes(data)
                with self.assertRaises(CheckpointConflict):
                    Profile.load(self.path)
                self.assertEqual(path.read_bytes(), data)
                path.unlink()
        self.assertEqual(self.path.read_bytes(), before)

    def test_empty_wal_still_requires_an_ordinary_single_link(self):
        wal = Path(f"{self.db}-wal")
        target = self.home / "empty"
        target.touch()
        wal.hardlink_to(target)
        with self.assertRaises(ValueError):
            Profile.load(self.path)
        self.assertEqual(_selection(self.path, False), (None, True, ""))
        wal.unlink()
        wal.mkdir()
        with self.assertRaises((ValueError, OSError)):
            Profile.load(self.path)

    def test_empty_wal_cannot_be_swapped_during_inspection(self):
        from workbench.adapters import workspace_files_windows as win
        wal = Path(f"{self.db}-wal")
        moved = self.home / "moved"
        wal.touch()
        original = win.check_handle

        def during_inspection(handle):
            with self.assertRaises(PermissionError):
                wal.rename(moved)
            return original(handle)

        with patch.object(win, "check_handle", side_effect=during_inspection) as inspect:
            _stamp(wal)
            inspect.assert_called_once()
        wal.rename(moved)  # No handle leak.

    def test_upgrade_recognizes_only_the_exact_old_empty_wal_record(self):
        wal = Path(f"{self.db}-wal")
        wal.touch()
        stamps = [_stamp(self.db), _stamp(wal), None]
        old = hashlib.sha256(repr(stamps).encode("ascii")).hexdigest()
        self.assertNotEqual(self.initial.checkpoint, old)
        saved = json.loads(self.path.read_bytes())
        saved["checkpoint"] = old
        self.path.write_text(json.dumps(saved), encoding="utf8")
        before = self.path.read_bytes()
        self.assertEqual(Profile.load(self.path), self.initial)
        self.assertEqual(self.path.read_bytes(), before)
        wal.rename(self.home / "different-wal")
        for exists in (False, True):
            if exists:
                wal.touch()
            with self.assertRaises(CheckpointConflict):
                Profile.load(self.path)
            self.assertEqual(self.path.read_bytes(), before)

    def test_changed_checkpoint_prefills_only_verified_targets_and_requires_confirmation(self):
        chosen = selected(dict(self.values, **self.github, merge_check=True, wait_seconds="300",
                               api_enabled=True, history=str(self.history),
                               docs_enabled=True, docs_data=str(self.data)))
        chosen.save(self.path)
        before = self.path.read_bytes()
        with closing(sqlite3.connect(self.db)) as conn:
            conn.execute("CREATE TABLE changed(value)")
        with self.assertRaises(CheckpointConflict):
            Profile.load(self.path)
        previous, backup, notice = _selection(self.path, False)
        self.assertTrue(backup)
        self.assertIn("数据库或日志", notice)
        self.assertEqual(previous, chosen)
        self.assertEqual(fields(previous), fields(chosen))
        self.assertNotEqual(previous.checkpoint, checkpoint(self.db))
        self.assertEqual(selected(fields(previous)).checkpoint, checkpoint(self.db))
        for target in (self.history, self.data, self.project / ".git"):
            target.rename(target.with_suffix(".previous"))
            target.mkdir()
        with patch.dict(os.environ, AGENT_TEXT_CHAT_ROOT=str(self.history), AGENT_A4_WAIT_SECONDS="600"):
            previous, backup, notice = _selection(self.path, False)
            self.assertTrue(backup)
            self.assertIn("数据库或日志", notice)
            self.assertIn("设置 300，终端 600", notice)
            v = fields(previous)
        self.assertEqual(v["wait_seconds"], "300")
        self.assertEqual(v["project"], str(self.project))
        for key in ("api_enabled", "history", "docs_enabled", "docs_data", "delivery_enabled",
                    "repo", "merge_check"):
            self.assertFalse(v[key], key)
        for message in ("文本历史", "资料目录", "GitHub"):
            self.assertIn(message, notice)
        self.assertEqual(self.path.read_bytes(), before)

    def test_bad_record_or_identity_is_not_a_prefill_candidate(self):
        saved = json.loads(self.path.read_bytes())
        for delta in (dict(checkpoint=None), dict(checkpoint="z"*64), dict(checkpoint="a"*63),
                      dict(project_id=[1, 2]), dict(database_id=[1, 2]), dict(python="bad.exe"),
                      dict(unknown=True)):
            data = dict(saved, checkpoint="0"*64)
            data.update(delta)
            self.path.write_text(json.dumps(data), encoding="utf8")
            self.assertEqual(_selection(self.path, False), (None, True, ""), delta)

    def test_explicit_selection_survives_icon_reopen_without_secrets(self):
        with patch.dict(os.environ, GH_TOKEN="synthetic-token", DEEPSEEK_API_KEY="synthetic-key",
                        AGENT_DOCS_CREATE="1"):
            v = dict(self.values, **self.github, history=str(self.history), api_enabled=True,
                     docs_enabled=True, docs_data=str(self.data), recovery=False, deadline=False,
                     wait_seconds="300", branch=True, commit=True, push=True, pr=True, b1=True,
                     merge_check=True, grant="forged")
            chosen = selected(v)
            chosen.save(self.path)
            with ExitStack() as stack:
                opts = chosen.service_options(stack)
                self.assertEqual(opts["delivery_actions"], ("branch", "commit", "push", "pr"))
                self.assertTrue(opts["docs_enabled"] and opts["merge_check"] and opts["delivery_b1"])
                self.assertNotIn("codex_git_root", opts)
                self.assertEqual(opts["delivery"].repo, "sample/repo")
                with self.assertRaises(PermissionError):
                    self.data.rename(self.home / "moved")
            self.assertNotIn("AGENT_DOCS_CREATE", chosen.environment())
        for name in ("CODEX_CLI", "GROK_CLI", "DSH_CLI"):
            del os.environ[name]
        loaded = Profile.load(self.path)
        self.assertEqual(loaded, chosen)
        self.assertEqual(fields(loaded)["wait_seconds"], "300")
        env = loaded.environment()
        self.assertEqual([env[k] for k in ("CODEX_CLI", "DSH_CLI", "GROK_CLI")],
                         [v[k] for k in ("codex", "dsh", "grok")])
        self.assertEqual(env["AGENT_EXECUTION_RECOVERY"], "0")
        self.assertEqual(env["AGENT_A4_DEADLINE"], "0")
        self.assertEqual(env["AGENT_TEXT_CHAT_ROOT"], str(self.history))
        self.assertEqual(env["AGENT_TEXT_CHAT"], "1")
        self.assertNotIn("AGENT_R3_SAFE_RETRY", env)
        self.assertNotIn("AGENT_R6_READONLY_PARALLEL", env)
        self.assertNotIn("AGENT_TEXT_CHAT", os.environ)
        self.assertIn("300 秒", summary(loaded))
        self.assertEqual(list(self.history.iterdir()), [])
        self.assertEqual(list(self.data.iterdir()), [])
        for text in ("synthetic", "forged", "token", "secret", "approval", "grant"):
            self.assertNotIn(text, self.path.read_text(encoding="utf-8").lower())

    def test_invalid_settings_do_not_replace_valid_selection(self):
        before = self.path.read_bytes()
        for changes, reason in (
            (dict(port="65536"), "端口"), (dict(port="0"), "端口"), (dict(port="x"), "端口"),
            (dict(wait_seconds="0"), "等待"), (dict(wait_seconds="-1"), "等待"),
            (dict(delivery_enabled=True, account="user"), "完整"),
            (dict(**self.github, branch=True), "本地提交"),
            (dict(**self.github, b1=True), "本地提交、推送、只读合入检查"),
            (dict(**self.github, b1=True, commit=True, merge_check=True), "推送"),
            (dict(self.github, repo="https://github.com/example/private"), "仓库"),
            (dict(api_enabled=True), "历史"),
            (dict(api_enabled=True, history=str(self.project)), "独立"),
            (dict(docs_enabled=True, docs_data=str(self.data), history=str(self.data), api_enabled=True), "独立"),
            (dict(codex="codex --allow-all"), "路径"),
            (dict(codex=str(self.home / "nonexistent.exe")), "本机程序"),
            (dict(grok=str(self.home / "ghp_abcdefghijklmnop.exe")), "密钥"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, reason):
                candidate = selected(dict(self.values, **changes), running=self.initial)
                save_pending(self.session, candidate)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertIsNone(self.session.owner.pending_profile)

    def test_damaged_file_unknown_fields_and_invalid_actions_fail_closed(self):
        obj = asdict(selected(dict(self.values, **self.github)))
        f = obj["features"]
        for invalid in [dict(obj, version=3.0), dict(obj, features=None), dict(obj, api_key="secret"),
                        dict(obj, features=dict(f, approval=True)), dict(obj, history=[1, 1, 2]),
                        dict(obj, features=dict(f, docs_data=[str(self.data), 1, 2])),
                        *[dict(obj, features=dict(f, delivery=dict(f["delivery"], **change))) for change in
                          (dict(actions=["merge"]), dict(actions=["push", "push"]), dict(actions=["branch"]),
                           dict(b1=True), dict(merge_check=1), dict(grant="approval"))]]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Profile.parse(invalid)
        raw = self.path.read_text(encoding="utf-8")
        for damaged in ("{", '{"port":8765,' + raw[1:], "{}"):
            self.path.write_text(damaged, encoding="utf-8")
            with self.assertRaises(ValueError):
                Profile.load(self.path)
            with self.assertRaises(ValueError):
                self.initial.finish(self.path, "0" * 64)
            self.assertEqual(self.path.read_text(encoding="utf-8"), damaged)

    def test_optional_targets_replaced_after_selection_are_disabled_independently(self):
        v = dict(self.values, **self.github, docs_enabled=True, docs_data=str(self.data),
                 api_enabled=True, history=str(self.history))
        profile = selected(v)
        profile.save(self.path)
        with patch.dict(os.environ, AGENT_TEXT_CHAT="0"):
            self.assertNotEqual(Profile.load(self.path).environment().get("AGENT_TEXT_CHAT"), "1")
        with patch.dict(os.environ, AGENT_TEXT_CHAT_ROOT=str(self.data)):
            self.assertNotEqual(Profile.load(self.path).environment().get("AGENT_TEXT_CHAT"), "1")
        for target in (self.history, self.data, self.project / ".git"):
            target.rename(target.with_suffix(".previous"))
            target.mkdir()
        git = self.project / ".git"
        (git / "refs").mkdir()
        (git / "objects").mkdir()
        (git / "HEAD").write_text("ref: refs/heads/main")
        (self.home / "unused.exe").unlink()
        loaded = Profile.load(self.path)
        self.assertEqual(loaded.database_id, profile.database_id)
        from workbench.adapters.web_backends import resolve_codex_command, resolve_grok_command, resolve_dsh_command
        with patch.dict(os.environ, loaded.environment()):
            self.assertIsNone(resolve_codex_command())
            self.assertIsNone(resolve_grok_command())
            self.assertEqual(resolve_dsh_command(), str(self.home / "unused.cmd"))
        self.assertNotEqual(loaded.environment().get("AGENT_TEXT_CHAT"), "1")
        with ExitStack() as stack:
            self.assertEqual(loaded.service_options(stack), {"docs_enabled": False})
        self.assertFalse(list(self.history.iterdir()))

    def test_cancel_busy_exit_and_write_error_preserve_both_versions(self):
        original = self.path.read_bytes()
        owner = self.session.owner
        candidate = selected(dict(self.values, wait_seconds="300"), running=owner.profile)
        self.assertEqual(self.path.read_bytes(), original)
        for lock in (owner.lock, self.session.closing):
            with lock, self.assertRaises(ValueError):
                save_pending(self.session, candidate)
        with patch("os.replace", side_effect=PermissionError), self.assertRaises(PermissionError):
            save_pending(self.session, candidate)
        self.assertEqual(self.path.read_bytes(), original)
        self.assertIsNone(owner.pending_profile)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])
        save_pending(self.session, candidate)
        self.assertEqual(owner.profile.options.wait_seconds, 180)
        self.assertEqual(owner.pending_profile.options.wait_seconds, 300)
        self.assertEqual(Profile.load(self.path), candidate)
        self.path.write_text("{}", encoding="utf-8")
        with self.assertRaises(ValueError):
            save_pending(self.session, self.initial)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{}")
        self.assertEqual(owner.pending_profile, candidate)

    def test_v2_profile_upgrades_only_after_confirmation(self):
        legacy = Profile.bind(str(self.project), str(self.db), self.initial.port)
        legacy.save(self.path)
        self.assertNotIn("features", json.loads(self.path.read_text(encoding="utf-8")))
        previous = Profile.load(self.path)
        self.assertEqual(previous, legacy)
        upgraded = selected(fields(previous), running=previous)
        self.assertEqual(Profile.load(self.path).version, 2)
        upgraded.save(self.path, expected=previous)
        current = Profile.load(self.path)
        self.assertEqual(current.version, 3)
        self.assertEqual(current.database_id, legacy.database_id)
        self.assertEqual(current.checkpoint, legacy.checkpoint)
        self.assertIsNone(current.features.delivery)
        self.assertIsNone(current.history)

    def test_overflow_is_rejected_before_save_including_current_time(self):
        now = 1_700_000_000_001
        last = ((1 << 63) - 1 - now) // 1000
        before = self.path.read_bytes()
        with patch("workbench.desktop.profile.utc_ms", return_value=now):
            valid = selected(dict(self.values, wait_seconds=str(last)))
            self.assertEqual(valid.options.wait_seconds, last)
            with self.assertRaisesRegex(ValueError, "截止时间"):
                save_pending(self.session, selected(dict(self.values, wait_seconds=str(last + 1))))
        self.assertEqual(self.path.read_bytes(), before)
        self.assertIsNone(self.session.owner.pending_profile)

    def test_conflicting_terminal_values_keep_valid_binding_and_explicit_opt_out(self):
        chosen = selected(dict(self.values, **self.github, recovery=False, deadline=False, wait_seconds="300"))
        chosen.save(self.path)
        before = self.path.read_bytes()
        with patch.dict(os.environ, AGENT_EXECUTION_RECOVERY="1", AGENT_A4_DEADLINE="1",
                        AGENT_A4_WAIT_SECONDS="600"):
            with self.assertRaises(StartupConflict):
                Profile.load(self.path)
            prior, damaged, notice = _selection(self.path, False)
            self.assertFalse(damaged)
            self.assertEqual(prior, chosen)
            for key in chosen.options.environment():
                self.assertIn(key, notice)
            self.assertIn("设置 300，终端 600", notice)
            self.assertIn("清除", notice)
            self.assertFalse(fields(prior)["deadline"])
            with self.assertRaises(StartupConflict):
                selected(fields(prior))
            confirmed = selected(dict(fields(prior), recovery=True, deadline=True, wait_seconds="600"))
            self.assertTrue(confirmed.options.deadline)
            self.assertEqual(confirmed.features, chosen.features)
        with patch.dict(os.environ, AGENT_A4_WAIT_SECONDS="private-value"):
            prior, damaged, notice = _selection(self.path, False)
            self.assertFalse(damaged)
            self.assertEqual(prior, chosen)
            self.assertNotIn("private-value", notice)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(Profile.load(self.path), chosen)
        self.db.rename(self.home / "previous.db")
        ensure_schema(self.db)
        with patch.dict(os.environ, AGENT_A4_DEADLINE="1"):
            self.assertEqual(_selection(self.path, False), (None, True, ""))

    def test_delivery_storage_blocked_only_desktop_falls_back_to_shared_chat(self):
        from workbench.execution.service_instance import ServiceInstanceLock
        blocked = self.home / "CoAgent-Delivery"
        blocked.write_bytes(b"must stay unchanged")
        chosen = selected(dict(self.values, **self.github, commit=True, push=True, b1=True, merge_check=True))
        owner = Controller(chosen)
        with ExitStack() as stack:
            stack.callback(owner.dispose)
            owner.start()
            self.assertFalse(owner.delivery_enabled)
            for method, path, expected in (("GET", "/", 200), ("POST", "/api/delivery/actions/confirm", 404)):
                with closing(http.client.HTTPConnection("127.0.0.1", chosen.port, timeout=5)) as client:
                    client.request(method, path)
                    with client.getresponse() as response:
                        self.assertEqual(response.status, expected)
            self.assertFalse(owner.check(commit=True)[0])
        import web_chat as web
        with (patch.multiple(web, DB_PATH=self.db, DESKTOP_WORKSPACE=None, COLLAB_SERVICE=None),
              patch.dict(sys.modules, agent_bridge=SimpleNamespace(initialize_db=Mock())),
              self.assertRaises(FileExistsError)):
            with web.startup_server(0, docs_enabled=False, **chosen.features.delivery.service_options()):
                self.fail("the standalone Web host must still report delivery startup errors")
        with ServiceInstanceLock(self.db):
            self.assertEqual(blocked.read_bytes(), b"must stay unchanged")

    def test_delivery_startup_failure_closes_partial_resources_before_admission(self):
        import web_chat as web
        from workbench.delivery.reader import Unavailable
        from workbench.desktop.child import Desktop
        from workbench.desktop.existing import guard_existing

        chosen = selected(dict(self.values, **self.github, commit=True, push=True, b1=True, merge_check=True))
        desktop = Desktop()
        desktop.expected_checkpoint = chosen.checkpoint
        partial, watch = [], Mock()

        def fail(actions, *args, **kwargs):
            partial.append(actions.service)
            actions.watch = watch
            raise Unavailable("storage")

        with (patch.dict(os.environ, chosen.environment(), clear=True),
              patch.multiple(web, DB_PATH=self.db, DESKTOP_WORKSPACE=self.project, COLLAB_SERVICE=None),
              patch("workbench.delivery.actions.Actions.enable_watch", fail),
              guard_existing(chosen.database, chosen.database_id, chosen.project, chosen.project_id),
              web.startup_server(0, desktop=desktop, docs_enabled=False,
                                 **chosen.features.delivery.service_options()) as server):
            self.assertIsNone(server.delivery)
            self.assertIsNone(server.delivery_actions)
            self.assertTrue(partial[0].closed.is_set())
            watch.shutdown.assert_called_once_with()
        watch.shutdown.assert_called_once_with()

    def test_question_issued_after_disabling_for_next_start_blocks_before_cleanup(self):
        from workbench.collaboration.collaboration_service import CollaborationService
        from tests.unit.test_collaboration_foundation import payload

        owner = self.session.owner
        with ExitStack() as stack:
            stack.callback(owner.dispose)
            owner.start()
            save_pending(self.session, selected(dict(self.values, deadline=False), running=owner.profile))
            # Publish to the synthetic store after saving, while the current
            # service still handles deadlines. No agent or request is dispatched.
            source = CollaborationService(self.db, None, None, deadline_enabled=True, existing_only=True)
            source.register_entry("old", "room", "codex", "request",
                                  dict(payload(), status="waiting_user", questions=["Example?"]), "entry")
            with closing(sqlite3.connect(self.db)) as db, db:
                db.execute("""INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,
                    content,created_at,status) VALUES ('room','codex','user','','today','pending')""")
            self.assertTrue(owner.check()[1])
            self.assertFalse(owner.check(commit=True)[0])
        disabled = Profile.load(self.path)
        self.assertFalse(disabled.options.deadline)
        original = self.db.read_bytes()
        with ExitStack() as stack:
            blocked = Controller(disabled)
            stack.callback(blocked.dispose)
            with self.assertRaises(DeadlineBlocked):
                blocked.start()
        self.assertEqual(self.db.read_bytes(), original)
        previous, damaged, notice = _selection(self.path, True)
        self.assertFalse(damaged)
        self.assertEqual(previous, disabled)
        self.assertIn("勾选", notice)
        corrected = selected(dict(fields(previous), deadline=True))
        restored = Controller(corrected)
        self.addCleanup(restored.dispose)
        restored.start()
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT status FROM workbench_messages").fetchone()[0], "cancelled")
            self.assertEqual(db.execute("SELECT decision FROM collab_deadline_questions").fetchone()[0], "pending")
        self.assertTrue(restored.check()[1])
        self.assertFalse(restored.check(commit=True)[0])

    def test_reopened_b1_delivery_never_grants_actions(self):
        chosen = selected(dict(self.values, **self.github, commit=True, push=True,
                               merge_check=True, b1=True))
        chosen.save(self.path)
        owner = Controller(Profile.load(self.path))
        self.addCleanup(owner.dispose)
        origin = owner.start()
        self.assertTrue(owner.delivery_enabled)
        self.assertFalse(owner.api_enabled)
        for command in ("confirm", "check", "watch-start", "watch-approve", "merge"):
            with closing(http.client.HTTPConnection("127.0.0.1", chosen.port, timeout=5)) as client:
                client.request("POST", "/api/delivery/actions/" + command, b"{}",
                               {"Content-Type": "application/json", "Origin": origin})
                with client.getresponse() as response:
                    self.assertEqual(response.status, 404 if command == "merge" else 403)
        self.assertFalse(owner.check()[0])
        self.assertFalse(owner.check(commit=True)[0])
        self.assertEqual(list((self.home / "CoAgent-Delivery").iterdir()), [])

    def test_reopened_api_uses_original_history_without_terminal_opt_in(self):
        selected(dict(self.values, api_enabled=True, history=str(self.history))).save(self.path)
        self.assertNotIn("AGENT_TEXT_CHAT", os.environ)
        entry = self.home / "no_credentials.py"
        entry.write_text("import sys\nsys.path.insert(0, " + ascii(str(Path(__file__).resolve().parents[2]))
                         + ")\nfrom workbench.web import text_chat_http\n"
                         "text_chat_http.WindowsVault = lambda scope: None\n"
                         "from workbench.desktop.child import main\nraise SystemExit(main())\n", encoding="utf-8")
        owner = Controller(Profile.load(self.path), entry)
        self.addCleanup(owner.dispose)
        owner.start()
        self.assertTrue(owner.api_enabled)
        self.assertFalse(owner.docs_enabled)
        self.assertEqual(len(list(self.history.iterdir())), 1)
        with self.assertRaises(PermissionError):
            self.history.rename(self.home / "moved")
        self.assertFalse(owner.check(commit=True)[0])
        self.history.rename(self.home / "released")

    def test_real_service_reopen_uses_300_only_for_new_questions(self):
        # Use the real child lock, startup and shutdown. Inject a synthetic
        # waiting entry before ready, without running any model or Git command.
        entry = self.home / "fixture.py"
        entry.write_text("import sys\nsys.path.insert(0, " + ascii(str(Path(__file__).resolve().parents[2]))
                         + ")\n" + """
from workbench.desktop import child
from tests.unit.test_collaboration_foundation import payload
original = child.control
def publish(w, server, *args):
    body = payload()
    body.update(status='waiting_user', questions=['Synthetic?'])
    service = w.collaboration_service()
    job = str(w.AGENT_A4_WAIT_SECONDS)
    service.register_entry(job, 'synthetic-' + job, 'codex', 'request', body, 'entry')
    original(w, server, *args)
child.control = publish
raise SystemExit(child.main())
""", encoding="utf-8")

        def deadlines():
            with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
                return {job: (issued, due) for job, issued, due in db.execute(
                    "SELECT job_id,issued_ms,deadline_ms FROM collab_deadline_questions")}

        owner = self.session.owner
        owner.entry = entry
        with ExitStack() as stack:
            stack.callback(owner.dispose)
            owner.start()
            first = deadlines()["180"]
            self.assertEqual(first[1] - first[0], 180000)
            candidate = selected(dict(self.values, wait_seconds="300"), running=owner.profile)
            save_pending(self.session, candidate)
            self.assertEqual(deadlines(), {"180": first})
            busy, notices = owner.check()
            self.assertFalse(busy)
            self.assertTrue(notices)
            self.assertFalse(owner.check(commit=True)[0])
        renewed = Profile.load(self.path)
        self.assertNotEqual(renewed.checkpoint, self.initial.checkpoint)
        self.assertEqual(renewed.options.wait_seconds, 300)
        again = Controller(renewed, entry)
        self.addCleanup(again.dispose)
        again.start()
        reopened = deadlines()
        self.assertEqual(reopened["180"], first)
        issued, due = reopened["300"]
        self.assertEqual(due - issued, 300000)
        self.assertFalse(again.check()[0])
        self.assertFalse(again.check(commit=True)[0])
