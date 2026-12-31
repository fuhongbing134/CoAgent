"""Project-wide desktop permissions, history continuity and per-room ceilings."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from workbench.collaboration import member_scope as scope
from workbench.desktop import members, member_ui
from workbench.desktop.member_packages import MemberError
from workbench.storage import shared_rooms


@unittest.skipUnless(os.name == "nt", "named desktop mapping")
class ProjectPolicyTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        project = self.root / "project"
        project.mkdir()
        self.profile = SimpleNamespace(project=project, project_id=(1, 2),
                                       database=self.root / "test.db", database_id=(1, 3))
        self.service = self.store()
        self.service.begin_run()
        self.addCleanup(self.finish)
        self.ui = self.store(publish=self.publish)

    def publish(self, **change):
        return self.service.publish_approved(**change, before_grant=lambda: None)

    def store(self, publish=None):
        return members.MemberStore(self.root / "settings", self.profile, publish=publish)

    def finish(self):
        if self.service._run:
            self.service.end_run()

    def seed(self, agent):
        # An already validated synthetic login. Never start a CLI or read its files.
        record = dict(command=str(self.root / (agent + ".exe")), stamp="a" * 64,
                      account=uuid4().hex, verified=True, generation=None,
                      files="none", collaboration=False, managed=False)
        self.ui._account(record["account"]).mkdir(parents=True)
        self.ui._store(agent, record, self.service._run, expected=self.ui.policy().revision)

    def enable(self, agent, **opts):
        policy = self.ui.policy()
        opts.setdefault("files", policy.files)
        opts.setdefault("collaboration", policy.collaboration)
        opts.setdefault("expected", policy.revision)
        opts.setdefault("approval", self.ui.approval(agent))
        with patch.object(self.ui, "_program"):
            self.ui.enable(agent, **opts)

    def test_existing_project_preset_is_not_published_until_confirmed_enable(self):
        from workbench.desktop.project_access import ProjectAccess
        self.profile.origin = "existing"
        host = SimpleNamespace(DESKTOP_MEMBERS=None, DESKTOP_ACCESS=None)
        access = ProjectAccess(self.root / "settings", self.profile, host)
        self.assertTrue(self.ui.preset_only())
        self.ui.set_policy("none", False, expected=self.ui.policy().revision)
        access.refresh()
        self.assertIsNone(host.DESKTOP_MEMBERS)
        self.assertIsNone(host.DESKTOP_ACCESS)
        self.assertTrue(self.ui.preset_only())
        self.assertIn("未生效", member_ui._policy_heading(self.ui.policy(), self.ui.preset_only()))
        self.seed("codex")
        self.enable("codex")
        self.assertFalse(self.ui.preset_only())
        self.assertEqual(self.service.snapshot()["project_files"], "none")
        self.assertFalse(self.service.snapshot()["project_collaboration"])
        self.assertNotIn("未生效", member_ui._policy_heading(self.ui.policy(), self.ui.preset_only()))

    def test_one_setting_all_members_stop_and_reenable(self):
        initial = self.ui.policy()
        self.assertEqual((initial.files, initial.collaboration, initial.confirmed), ("write", True, False))
        self.assertFalse(self.ui.configured())
        self.assertFalse(self.service.snapshot()["project_specs"])
        agents = ("codex", "deepseek-harness", "grok")
        for agent in agents:
            self.seed(agent)
        self.enable("codex", files="write", collaboration=True, expected=initial.revision)
        with self.assertRaisesRegex(MemberError, "当前项目"):
            self.enable("grok", files="none")
        for agent in agents[1:]:
            self.enable(agent)
        before = self.service.snapshot()
        self.assertTrue(before["project_specs"])
        self.assertEqual([r["files"] for r in before["members"].values()], ["write"] * 3)
        self.assertTrue(self.ui.set_policy("read", False, expected=before["revision"]))
        after = self.service.snapshot()
        self.assertNotEqual(before["revision"], after["revision"])
        self.assertEqual(after["project_files"], "read")
        self.assertFalse(after["project_specs"])
        for agent, row in after["members"].items():
            self.assertEqual(row["generation"], before["members"][agent]["generation"])
            self.assertEqual((row["files"], row["collaboration"]), ("read", False))
        with self.assertRaisesRegex(MemberError, "已有变化"):
            self.ui.set_policy("write", True, expected=before["revision"])
        with self.assertRaisesRegex(MemberError, "不支持"):
            self.ui.set_policy("unknown", False, expected=after["revision"])
        self.assertFalse(self.ui.set_policy("read", False, expected=after["revision"]))
        self.assertEqual(self.service.snapshot(), after)
        self.ui.disable("grok")
        self.ui.set_policy("none", False, expected=self.ui.policy().revision)
        self.assertNotIn("grok", self.service.snapshot()["members"])
        self.enable("grok")
        row = self.service.snapshot()["members"]["grok"]
        self.assertEqual(row["files"], "none")
        self.assertNotEqual(row["generation"], after["members"]["grok"]["generation"])

    def test_busy_revoke_keeps_other_identities_and_project_settings(self):
        for agent in ('codex', 'deepseek-harness', 'grok'):
            self.seed(agent)
            self.enable(agent, files='read', collaboration=True)
        before = self.service.snapshot()
        busy = 'deepseek-harness'
        with self.service._lock(busy):
            self.ui.disable(busy, approval=self.ui.approval(busy))
            current = self.service.snapshot()
        self.assertNotEqual(current['revision'], before['revision'])
        self.assertEqual(current['members'], {k: v for k, v in before['members'].items() if k != busy})
        self.assertEqual((current['project_files'], current['project_collaboration']), ('read', True))
        self.assertTrue(self.ui.details(busy)['verified'])

    def test_restart_preserves_project_choices_not_login(self):
        self.seed("codex")
        self.enable("codex", files="read", collaboration=True)
        self.service.end_run()
        self.service.begin_run()
        self.assertEqual(self.ui.policy().files, "read")
        self.assertTrue(self.ui.policy().confirmed)
        self.assertEqual({}, self.service.snapshot()["members"])
        self.assertRaises(MemberError, self.enable, "codex")

    def test_legacy_requires_explicit_migration_and_cannot_silently_widen(self):
        self.seed("codex")
        self.seed("grok")
        state = self.ui._read()
        state["managed"] = True
        for name, mode in [("codex", "read"), ("grok", "none")]:
            state["records"][name].update(files=mode, generation=uuid4().hex)
        self.service._save(state, self.service._run)
        old = self.service.snapshot()
        self.assertTrue(self.ui.policy().legacy)
        self.assertEqual(self.ui.policy().files, "none")
        self.assertEqual(old["members"]["codex"]["files"], "read")
        self.assertFalse(old["project_specs"])
        self.ui.set_policy("read", True, expected=old["revision"])
        self.assertFalse(self.ui.policy().legacy)
        self.assertTrue(self.service.snapshot()["project_specs"])
        self.assertEqual(self.service.snapshot()["members"]["grok"]["files"], "read")

    def test_stale_enable_and_project_with_database(self):
        self.seed("codex")
        initial = self.ui.policy()
        self.ui.set_policy("none", False, expected=initial.revision)
        with self.assertRaisesRegex(MemberError, "已有变化"):
            self.enable("codex", files="write", collaboration=True, expected=initial.revision)
        self.assertFalse(self.service.snapshot()["members"])
        self.profile.database = self.profile.project / "inside.db"
        other = self.store()
        other.begin_run()
        self.addCleanup(other.end_run)
        self.assertEqual(other.policy().files, "none")
        self.assertRaises(MemberError, other.set_policy, "read", False, expected=other.policy().revision)

    def test_operation_blocks_policy_publication_and_pending_is_not_success(self):
        before = self.ui.policy()
        with self.service.permission_gate(), patch.object(members.time, "monotonic", side_effect=[0, 4]):
            with self.assertRaisesRegex(MemberError, "未更改"):
                self.ui.set_policy("write", True, expected=before.revision)
        self.assertEqual(self.ui.policy(), before)
        ok, text = member_ui._refresh_after_change(self.ui, lambda: False, True, "成功")
        self.assertFalse(ok)
        self.assertIn("尚未确认", text)


class RoomPolicyTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        for table in ("workbench_messages", "messages"):
            self.db.execute(f"CREATE TABLE {table}(id INTEGER, conversation_id TEXT)")
        self.current = dict(revision="v1", members=["codex", "grok"], collaboration=["codex", "grok"],
                            files=dict(codex="write", grok="write"), project_files="write",
                            generations=dict(codex="account1", grok="account2"), project_specs=True)
        self.req = dict(member_revision="v1", content="@Codex help", recipients=["codex"],
                        collaboration_scope=["codex"], conversation_id="a", room_mode="project",
                        room_title="开发", room_revision=1, request_id=uuid4().hex)

    def test_scope_checks_fields_and_lookup_respects_ceiling(self):
        for fields in (dict(room_mode="unknown"), dict(room_revision=False), dict(room_revision=0),
                       dict(files_mode="write"), dict(room_mode=None)):
            self.assertRaises(ValueError, scope.request_scope, self.current, dict(self.req, **fields))
        for mode, expected in (("none","none"), ("read","read"), ("project","write")):
            audience = scope.request_scope(self.current, dict(self.req, room_mode=mode))
            self.assertTrue(audience.on_demand)
            self.assertEqual(audience.mode_for("codex"), expected)
            self.assertEqual(audience.registry().mode_for("grok"), "none")
            self.assertEqual(audience.registry().project_specs, mode != "none")
        self.current["project_files"] = "read"
        self.assertEqual(scope.request_scope(self.current, self.req).files_mode, "read")
        self.current["files"]["codex"] = "none"
        self.assertEqual(scope.request_scope(self.current, self.req).files_mode, "none")

    def test_accepted_identity_keeps_history_not_old_tool_grants(self):
        req = self.req
        first = scope.request_scope(self.current, req)
        self.assertIsNone(scope.prepare(self.db, "a", req, first, self.current))
        shared_rooms.admit(self.db, "a", req)
        self.db.execute("INSERT INTO workbench_messages VALUES (1,'a')")
        scope.record(self.db, "a", req, first, 1, {"codex": 2}, True)
        self.assertEqual(first, scope.for_job(self.db, self.current, "entry-2"))
        self.assertFalse(scope.history_confirmed(self.db, "a", "codex", first))
        self.assertTrue(scope.history_allowed_for_generation(self.db, "a", "codex", "account1"))
        self.assertFalse(scope.history_allowed_for_generation(self.db, "b", "codex", "account1"))
        self.db.execute("UPDATE shared_room_settings SET mode='read',revision=2")
        self.assertRaises(ValueError, scope.for_job, self.db, self.current, "entry-2")
        self.db.execute("UPDATE shared_room_settings SET mode='project',revision=3")
        self.assertRaises(ValueError, scope.recheck, self.db, "a", self.current, first)
        second = dict(req, room_revision=3, request_id=uuid4().hex, member_revision="v2")
        second.pop("room_title")
        self.current.update(revision="v2", project_files="read")
        audience = scope.request_scope(self.current, second)
        self.assertIsNone(scope.prepare(self.db, "a", second, audience, self.current))
        self.assertEqual(audience.files_mode, "read")
        for replacement in (False, True):
            if replacement:
                self.current["generations"]["codex"] = "new-account"
            else:
                second.update(collaboration_scope=["codex", "grok"])
            code, notice = scope.prepare(self.db, "a", second, scope.request_scope(self.current, second), self.current)
            self.assertEqual(code, 409)
            self.assertIn("codex" if replacement else "grok", notice["added"])
            self.assertFalse(scope.history_allowed_for_generation(self.db, "a", "codex", "new-account"))
