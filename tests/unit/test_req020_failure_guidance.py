"""REQ-020 A21. Managed ordinary messages fail locally, without replay or raw diagnostics."""
from contextlib import ExitStack, nullcontext
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import web_chat as web
from workbench.desktop.project_access import file_outcome
from workbench.execution import web_runs
from workbench.execution.execution_tracking import DomainBusy, SessionIdentity
from workbench.execution.managed_process import ManagedProcess, ProcessResult
from workbench.execution.recovery import REGISTRY
from workbench.workers import dispatch


_SECRET = "private-credential@example.invalid"
_AUTH = b'{"type":"turn.failed","error":{"code":"invalid_token","message":"private"}}'
_NET = b'{"type":"error","code":"connection_timeout"}'


def _result(output=b"", outcome="failed", evidence="confirmed", returncode=1):
    return ProcessResult(outcome, returncode, output, _SECRET.encode(), evidence)


def _ordinary(result=None, **kwargs):
    values = dict(member_role="ordinary", member_files_mode="none", member_scope=("codex",),
                  member_files=[], member_audience=SimpleNamespace(on_demand=True),
                  member_read_targets=(), member_file_targets=(), member_grant=object(),
                  result=result, session_validation=None, process=None,
                  planning_entry=False, fresh_after_recovery=False)
    return SimpleNamespace(**{**values, **kwargs})


class FailureGuidance(unittest.TestCase):
    def failed(self, execution):
        text, status = file_outcome(execution, _SECRET, "failed")
        self.assertEqual(status, "failed")
        self.assertNotIn(_SECRET, text)
        self.assertIn("未自动重发", text)
        return text

    def test_explicit_errors_and_lifecycle(self):
        for result, phrase in [
            (None, "项目授权"),
            (_result(_AUTH), "官方登录"),
            (_result(b'{"type":"session"}\n' + _NET + b"\r\n"), "连接异常"),
            (_result(_AUTH, evidence="unknown"), "退出未确认"),
            (_result(_AUTH, evidence="not_started"), "重新检查"),
            (_result(_AUTH, outcome="timeout"), "执行超时"),
        ]:
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.failed(_ordinary(result)))
        self.assertIn("退出未确认", self.failed(_ordinary(process=object())))
        self.assertIn("会话不一致", self.failed(_ordinary(
            _result(), session_validation=SimpleNamespace(status="invalid"))))

    def test_start_failure_guidance_follows_agent_management_controls(self):
        text = self.failed(_ordinary(_result(evidence="not_started")))
        self.assertLess(text.index("在途"), text.index("停用"))
        self.assertLess(text.index("停用"), text.index("重新检查"))
        self.assertLess(text.index("重新检查"), text.index("在此项目启用"))

    def test_exit_unconfirmed_takes_priority_over_session_review(self):
        text = self.failed(_ordinary(_result(_AUTH, evidence="unknown"),
                                     session_review_required=True, dispatch_error=_SECRET))
        self.assertIn("退出未确认", text)
        self.assertNotIn("新建共享对话", text)
        self.assertNotIn("登录", text)

    def test_untrusted_or_missing_evidence_cannot_diagnose(self):
        for output in (
            b'', b'401 unauthorized invalid_token connection_error',
            b'{"type":"error","message":"invalid_token"}',
            b'{"type":"error","code":"invalid_token","code":"network_error"}',
            b'{"type":"error","code":"invalid_token","error":{"code":"network_error"}}',
            b'{"type":"error","code":"invalid_token","scope":"tool"}',
            b'{"type":"turn.failed","error":"network_error"}',
            b'{"type":"turn.failed","error":{"code":"invalid_token","scope":"tool"}}',
            b'{"type":"error","code":"something_else"}',
            b'["turn.failed","error"]',
            b'{"type":"error","code":["invalid_token"]}',
            b'{"type":"final","code":"invalid_token","text":"401"}',
            b'{"type":"agent_message","error":{"code":"network_error"}}',
            _AUTH + b'\n{"type":"turn.completed"}',
            _AUTH + b'\xff', b'[' * 1500 + b']' * 1500,
            b"x" * (1024 * 1024) + b"\n" + _AUTH,
        ):
            with self.subTest(length=len(output)):
                self.assertIn("原因未确定", self.failed(_ordinary(_result(output))))
        self.assertIn("原因未确定", self.failed(_ordinary(_result(_AUTH, "completed", returncode=0))))
        truncated = ProcessResult("failed", 1, _AUTH, b"", "confirmed", "OutputLimitExceeded")
        self.assertIn("原因未确定", self.failed(_ordinary(truncated)))

    def test_preserve_file_effects_and_denials(self):
        execution = _ordinary(_result(_NET), member_files_mode="write", member_files=[
            {"status": "edited", "path": "x.txt"}, {"status": "refused", "path": "y.txt"},
            {"status": "unknown"}])
        text = self.failed(execution)
        for part in ("连接异常", "已修改并复读 x.txt", "实际改动未自动回退",
                     "拒绝操作 y.txt", "结果待核对", "请核对原文件"):
            self.assertIn(part, text)
        self.assertEqual(len(execution.member_files), 3)

    def test_config_check_failure_after_write_preserves_evidence(self):
        rows = [{"status": "edited", "path": "x.txt"}, {"status": "refused", "path": "y.txt"}]
        execution = _ordinary(_result(_AUTH), member_files_mode="write", member_files=rows,
                              member_verified_events=("write",), dispatch_error=_SECRET)
        text = self.failed(execution)
        self.assertIn("项目授权", text)
        self.assertNotIn("认证异常", text)
        self.assertIn("已修改并复读 x.txt", text)
        self.assertIn("拒绝操作 y.txt", text)
        self.assertIn("实际改动未自动回退", text)
        self.assertEqual(execution.member_verified_events, ("write",))
        self.assertIs(execution.member_files, rows)

    def test_other_statuses_and_collaboration_do_not_change(self):
        for role, status in [("ordinary", "completed"), ("ordinary", "cancelled"),
                             ("owner", "failed"), ("collaborator", "failed"),
                             ("entry", "failed"), ("final", "failed")]:
            with self.subTest(role=role, status=status):
                self.assertEqual(file_outcome(_ordinary(_result(_AUTH), member_role=role),
                                              "网络异常", status), ("网络异常", status))

    def test_adapters_do_not_replay_or_replace_other_members(self):
        for agent in ("codex", "deepseek-harness", "grok"):
            with self.subTest(agent=agent), tempfile.TemporaryDirectory() as tmp, ExitStack() as stack:
                execution = _ordinary(working_directory=Path(tmp), member_scope=(agent,))
                run = dict(execution=execution, agent_id=agent)
                def fail(*args, **kwargs):
                    execution.result = _result(_NET)
                    raise RuntimeError(_SECRET)
                process = Mock(side_effect=fail)
                messages = {1: ("答复", "completed")}
                def write(mid, text, status):
                    messages[mid] = text, status
                update = Mock(side_effect=write)
                stack.enter_context(patch.multiple(
                    web, DESKTOP_ACCESS=SimpleNamespace(worker=lambda run: nullcontext()),
                    active_run=Mock(return_value=run), touch_agent_last_seen=Mock(),
                    prepare_execution_session=Mock(return_value=None), CODEX_GIT_ROOT=None,
                    build_agent_prompt=Mock(return_value="test"), is_run_cancelled=Mock(return_value=False),
                    resolve_codex_command=Mock(return_value="codex.exe"), DSH_AUTH_PATCH=Path(__file__),
                    resolve_dsh_command=Mock(return_value="dsh.exe"),
                    resolve_grok_command=Mock(return_value="grok.exe"),
                    run_managed_process=process, update_workbench_message=update))
                reply = web.agent_worker(agent)("room", "test", 2, 1)
                process.assert_called_once()
                update.assert_called_once_with(2, reply.text, "failed")
                self.assertEqual(messages[1], ("答复", "completed"))
                self.assertIn("连接异常", reply.text)
                self.assertNotIn(_SECRET, reply.text)

    def test_unhandled_member_exception_is_safe(self):
        def start():
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE workbench_messages(id, status)")
            db.execute("INSERT INTO workbench_messages VALUES(2, 'pending')")
            return db
        from workbench.execution.execution_runtime import ExecutionAdmissionError
        for admission, execution, phrase in [
            (RuntimeError(_SECRET), None, "成员名单"),
            (ExecutionAdmissionError(sqlite3.Error(_SECRET)), None, "查询失败"),
            (DomainBusy(_SECRET, reason_code="domain_occupied_active"), None, "正在忙"),
            (DomainBusy(_SECRET, reason_code="domain_occupied_retained"), None, "退出情况未知"),
            (DomainBusy(_SECRET, records=[{"category": "concurrent_rejection"}]), None, "本次并发拒绝"),
            (None, _ordinary(_result(_AUTH)), "官方登录"),
            (None, _ordinary(_result(), member_files=[{}]), "勿重复发送"),
        ]:
            with self.subTest(phrase=phrase):
                fail = Mock()
                worker = Mock(side_effect=RuntimeError(_SECRET))
                run = dict(member_scope=object(), state_lock=threading.RLock(), claimed=False)
                begin = Mock(return_value=execution, side_effect=admission)
                dispatch.run_agent_task("codex", "room", "test", 2, 1,
                    COLLAB_CONTEXT=threading.local(), active_run=lambda mid: run,
                    agent_worker=lambda agent: worker, begin_execution=begin,
                    collaboration_service=Mock(), connect_workbench=start,
                    fail_entry_message=fail, finish_execution=Mock(), is_run_cancelled=Mock(),
                    unregister_active_run=Mock())
                self.assertEqual(worker.call_count, 0 if admission else 1)
                fail.assert_called_once()
                mid, stage, notice = fail.call_args.args
                self.assertEqual((mid, stage), (2, "ordinary"))
                self.assertNotIn(_SECRET, notice)
                self.assertIn(phrase, notice)

    def test_fallback_notice_does_not_expose_receipt_paths_in_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "receipt.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE workbench_messages(id, content, status)")
            db.execute("INSERT INTO workbench_messages VALUES(2, '已有结果', 'completed')")
            db.commit()
            run = {"state_lock": threading.RLock(), "cancel_requested": False}
            with patch.object(dispatch, "require_source_authority") as require, \
                    patch.object(dispatch, "record_evidence"), self.assertLogs(level="ERROR") as logs:
                dispatch.fail_entry_message(2, "ordinary", "核对 private-file.txt",
                    active_run=lambda mid: run, connect_workbench=lambda **kw: sqlite3.connect(path))
            status, content = db.execute("SELECT status, content FROM workbench_messages").fetchone()
            db.close()
            require.assert_called_once()
            self.assertEqual(status, "failed")
            self.assertEqual(content, "已有结果\n\n核对 private-file.txt")
            self.assertNotIn("private-file.txt", str(logs.output))

    def test_start_failure_only_affects_managed_pending_member(self):
        from workbench.web.routes import ChatHandler
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "start.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE workbench_messages(id, content, status)")
            db.executemany("INSERT INTO workbench_messages VALUES(?, ?, ?)", [
                (1, "保留", "completed"), (2, "", "pending"), (3, "", "pending")])
            db.commit()
            handler = SimpleNamespace(ACTIVE_RUNS_LOCK=threading.Lock(), ACTIVE_RUNS={},
                                      connect_workbench=lambda **kw: sqlite3.connect(path))
            with patch("workbench.web.routes.require_source_authority") as require:
                for mid in (1, 2, 3):
                    ChatHandler.fail_unstarted_request(handler, mid, ("room", "agent", "user", "now"),
                                                      RuntimeError(_SECRET), managed_ordinary=mid != 3)
            rows = db.execute("SELECT status, content FROM workbench_messages ORDER BY id").fetchall()
            db.close()
            self.assertEqual(require.call_count, 3)
            self.assertEqual(rows[0], ("completed", "保留"))
            self.assertEqual(rows[1][0], "failed")
            self.assertIn("未自动重发", rows[1][1])
            self.assertNotIn(_SECRET, rows[1][1])
            self.assertTrue(rows[2][1].startswith("本次新请求未启动"))

    def test_release_failure_appends_safe_notice(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "test.db"
            db = sqlite3.connect(path)
            db.execute("CREATE TABLE workbench_messages(id, content, status)")
            db.execute("INSERT INTO workbench_messages VALUES(2, '已有结果', 'completed')")
            db.commit()
            execution = _ordinary(token=object(), released=False, finish=Mock(side_effect=RuntimeError(_SECRET)))
            with patch("workbench.execution.recovery.require_source_authority"), self.assertLogs(level="ERROR") as logs:
                self.assertFalse(web_runs.finish_execution(2, outcome="completed",
                    active_run=lambda mid: dict(execution=execution),
                    connect_workbench=lambda: sqlite3.connect(path)))
            status, content = db.execute("SELECT status, content FROM workbench_messages").fetchone()
            db.close()
            self.assertEqual(status, "failed")
            self.assertTrue(content.startswith("已有结果"))
            self.assertIn("勿重复发送", content)
            self.assertNotIn(_SECRET, content + str(logs.output))


class ManagedSessionFailures(unittest.TestCase):
    """Exercise the real worker, session tracker, history and release paths with scripted CLI bytes."""

    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        path = self.root / "isolated.db"
        path.touch()
        access = SimpleNamespace(worker=lambda run: nullcontext(),
                                 command=lambda run, args, kwargs: nullcontext(args))
        stack.enter_context(patch.multiple(
            web, DB_PATH=path, SERVICE_INSTANCE_ID="fixture", ACTIVE_RUNS={},
            DESKTOP_MEMBERS=None, DESKTOP_ACCESS=access,
            resolve_working_directory=Mock(return_value=self.root),
            resolve_grok_command=Mock(return_value=sys.executable),
            touch_agent_last_seen=Mock(), build_agent_prompt=Mock(return_value="fixture")))
        web.initialize_workbench_tables()
        self.db = sqlite3.connect(path)
        stack.callback(self.db.close)
        self.launched = []

    @staticmethod
    def _completed(session):
        output = (_SECRET + '\n{"type":"text","data":"OK"}\n'
                  '{"type":"end","stopReason":"end_turn","sessionId":"' + session + '"}')
        return _result(output.encode(), "completed", returncode=0)

    def _send(self, mid, result, *, room="room", files=None, release_fault=False):
        with self.db:
            self.db.execute("INSERT INTO workbench_messages(id,conversation_id,sender_id,recipient_id,"
                            "content,created_at,status) VALUES (?,?,'grok','user','','','pending')", (mid, room))
        web.register_active_run(mid, room, "grok")
        execution = web.begin_execution(mid, source_kind="workbench")
        grant = SimpleNamespace(identity=SessionIdentity("grok", "test", "config", str(self.root), 0),
                                evidence_reference="test", check_launch=Mock())
        grant.configure = Mock(return_value=grant)
        execution.member_grant = grant
        execution.member_role = "ordinary"
        execution.member_history_confirmed = False
        execution.member_audience = SimpleNamespace(on_demand=True)
        execution.member_scope = ("grok",)
        execution.member_resume_gate = nullcontext
        execution.member_files_mode = "read" if files is not None else "none"
        execution.member_files = files
        execution.member_read_targets = ("x.txt",) if files is not None else ()
        execution.member_file_targets = ()

        def native_run(owner, command, **kwargs):
            self.launched.append("--resume" in command)
            kwargs["on_running"](owner)
            return result

        try:
            with patch.object(ManagedProcess, "run", native_run):
                reply = web.agent_worker("grok")(room, "test", mid, 0)
            if release_fault:
                with self.db:
                    self.db.execute("CREATE TRIGGER reject_release BEFORE UPDATE OF state ON execution_domains "
                                    "WHEN NEW.state='idle' BEGIN SELECT RAISE(ABORT,'release fault'); END")
                with self.assertLogs(level="ERROR"):
                    self.assertFalse(web.finish_execution(mid))
            else:
                web.finish_execution(mid)
            status, text = self.db.execute(
                "SELECT status,content FROM workbench_messages WHERE id=?", (mid,)).fetchone()
            self.assertNotIn(_SECRET, text)
            self.assertNotIn(_SECRET, reply.text)
            return status, text
        finally:
            web.unregister_active_run(mid)
            REGISTRY.detach_message(web.DB_PATH, mid)

    def test_diagnostics_stay_private_when_files_fail_after_successful_exit(self):
        status, text = self._send(1, self._completed("a"), files=[{"status": "refused", "path": "x.txt"}])
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("OK"))
        self.assertIn("拒绝操作 x.txt", text)
        self.assertEqual(self.launched, [False])

    def test_diagnostics_stay_private_when_release_fails_after_successful_exit(self):
        status, text = self._send(1, self._completed("a"), files=[{"status": "read", "path": "x.txt"}],
                                  release_fault=True)
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("OK"))
        self.assertIn("已读取 x.txt", text)
        self.assertIn("未释放", text)
        self.assertEqual(self.launched, [False])

    def _assert_manual_recovery(self, failure, cause):
        self.assertEqual(self._send(1, self._completed("a")), ("completed", "OK"))
        status, text = self._send(2, failure)
        self.assertEqual(status, "failed")
        self.assertIn(cause, text)
        self.assertIn("新建共享对话", text)
        self.assertEqual(self.launched, [False, True])
        session = "SELECT session_id,state FROM execution_sessions WHERE conversation_id='room'"
        self.assertEqual(self.db.execute(session).fetchone(), ("a", "needs_validation"))
        status, text = self._send(3, self._completed("never"))
        self.assertEqual(status, "failed")
        for fragment in ("会话", "账号", "登录", "新建共享对话", "未自动重发"):
            self.assertIn(fragment, text)
        self.assertEqual(self.launched, [False, True])
        self.assertEqual(self.db.execute(session).fetchone(), ("a", "needs_validation"))
        self.assertEqual(self._send(4, self._completed("new"), room="empty"), ("completed", "OK"))
        self.assertEqual(self.launched, [False, True, False])
        self.assertEqual(self.db.execute(session).fetchone(), ("a", "needs_validation"))

    def test_unusable_first_id_explains_recovery_without_disclosing_it(self):
        status, text = self._send(1, self._completed("private/session"))
        self.assertEqual(status, "failed")
        self.assertNotIn("private/session", text)
        self.assertNotIn("认证异常", text)
        self.assertIn("未自动重发", text)
        self.assertIn("新建共享对话", text)
        self.assertEqual(self.launched, [False])
        self.assertEqual(self.db.execute(
            "SELECT session_id, state FROM execution_sessions").fetchone(), (None, "needs_validation"))

    def test_network_failure_without_identity_allows_manual_first_use(self):
        status, text = self._send(1, _result(_NET))
        self.assertEqual(status, "failed")
        self.assertIn("连接异常", text)
        self.assertNotIn("新建共享对话", text)
        self.assertEqual(self._send(2, self._completed("fresh")), ("completed", "OK"))
        self.assertEqual(self.launched, [False, False])

    def test_network_loss_on_resume_requires_manual_recovery(self):
        self._assert_manual_recovery(_result(_NET), "连接异常")

    def test_session_conflict_on_successful_exit_requires_manual_recovery(self):
        self._assert_manual_recovery(self._completed("unexpected"), "会话不一致")

    def test_missing_session_on_successful_exit_requires_manual_recovery(self):
        self._assert_manual_recovery(_result(b'{"type":"text","data":"discarded"}',
                                             "completed", returncode=0), "会话待核对")

    def test_diagnostics_stay_private_when_receipts_are_unconfirmed(self):
        status, text = self._send(1, self._completed("a"), files=[{"status": "unknown"}])
        self.assertEqual(status, "failed")
        self.assertTrue(text.startswith("OK"))
        self.assertIn("结果待核对", text)
        self.assertEqual(self.launched, [False])
