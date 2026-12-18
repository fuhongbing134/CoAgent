"""C2 native calls use the existing execution owner and real source events."""
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from pathlib import Path
import shutil
import tempfile
import threading
import time

from workbench.execution.execution_runtime import Execution
from workbench.execution.recovery import RecoveryCoordinator, REGISTRY
from .budgets import Limits
from .common import DocsError, canonical, checked_path, digest
from .native_policy import MODEL, NativePolicy, POLICY, availability
from .source import source_payload, validate_source_event


def result_schema(purpose):
    def obj(properties):
        return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}

    string = {"type": "string"}
    strings = {"type": "array", "items": string}
    if purpose == "summary":
        return obj({"schema_version": {"type": "integer", "enum": [1]}, "covered_turn_ids": strings, "text": string})
    reference = obj({"chunk_id": string, "quote": string})
    statement = obj({"text": string, "evidence_refs": {"type": "array", "items": reference}})
    return obj({"schema_version": {"type": "integer", "enum": [1]},
                "status": {"type": "string", "enum": ["answered", "insufficient_evidence", "conflicting_evidence"]},
                "statements": {"type": "array", "items": statement}, "limitations": strings})


@dataclass(frozen=True)
class GenerationResult:
    text: str = ""
    ok: bool = False
    released: bool = True
    trace: dict = field(default_factory=dict)


_AUTO = object()


class NativeBackend:
    def __init__(self, db_path, instance_id, connection_factory, data_root, *, limits=None,
                 executable=_AUTO, environment=None, recovery_enabled=False, policy_factory=NativePolicy):
        self.db_path = Path(db_path).resolve()
        self.instance_id = instance_id
        self.connect = connection_factory
        self.data_root = checked_path(data_root)
        self.limits = limits or Limits()
        self.executable = shutil.which("codex") if executable is _AUTO else executable
        self.environment = dict(os.environ if environment is None else environment)
        self.recovery_enabled = recovery_enabled
        self.policy_factory = policy_factory
        self.lock = threading.RLock()
        self.active = {}
        self._status = None
        self._status_key = None

    def status(self):
        try:
            info = Path(self.executable).stat() if self.executable else None
            home = Path(self.environment.get("CODEX_HOME", str(Path(self.environment.get("USERPROFILE", str(Path.home()))) / ".codex")))
            key = ((info.st_size, info.st_mtime_ns, info.st_ctime_ns) if info else None,
                   tuple((home / name).exists() or (home / name).is_symlink() for name in ("AGENTS.md", "AGENTS.override.md")))
        except OSError:
            key = None
        with self.lock:
            if self._status is None or key != self._status_key:
                self._status = availability(self.executable, self.environment) if self.executable else {}
                if not self._status.get("available"):
                    reason = self._status.get("reason") or "未找到可用程序"
                    self._status = {
                        "available": False, "policy": POLICY, "model": MODEL,
                        "reason": f"{reason}。历史仍可查看。请核对资料专用 Codex 的版本和全局指令，"
                                  "如需指定程序，设置 AGENT_DOCS_CODEX_EXE 后重启工作台。"}
                self._status_key = key
            return dict(self._status)

    def _source(self, context, purpose):
        payload = source_payload(context, purpose)
        content = canonical(payload)
        room = "docs:" + context["collection_id"]
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM workbench_messages WHERE conversation_id=? AND content=?", (room, content)).fetchone():
                raise DocsError("admission_failed", "资料子调用来源已存在，未重复启动", 409)
            cursor = db.execute("""INSERT INTO workbench_messages
                (conversation_id,sender_id,recipient_id,content,created_at,status)
                VALUES (?,'codex','user',?,?,'pending')""",
                (room, content, datetime.now(timezone.utc).isoformat(timespec="seconds")))
            message_id = cursor.lastrowid
            validate_source_event(dict(id=message_id, conversation_id=room, sender_id="codex", recipient_id="user", content=content))
        return room, message_id

    def generate(self, purpose, prompt, *, context, cancelled, timeout):
        if not self.status()["available"]:
            raise DocsError("generation_unavailable", self.status()["reason"], 503)
        deadline = time.monotonic() + timeout
        native_root = checked_path(self.data_root / "native")
        native_root.mkdir(parents=True, exist_ok=True)
        execution = None
        message_id = None
        trace = {"purpose": purpose, "child_id": context["child_id"], "policy": POLICY}
        outcome = "failed"
        released = False
        try:
            with tempfile.TemporaryDirectory(prefix="question-", dir=native_root) as directory:
                policy = self.policy_factory(self.executable, directory, self.environment, cancelled)
                if cancelled.is_set():
                    raise DocsError("cancelled", "已停止资料问题", 409)
                output = Path(directory) / "answer.json"
                schema = Path(directory) / "schema.json"
                schema.write_text(canonical(result_schema(purpose)), encoding="utf-8")
                command = policy.command(output, schema)
                if time.monotonic() >= deadline:
                    raise DocsError("timeout", "资料原生准备已到执行上限", 408)
                room, message_id = self._source(context, purpose)
                trace["source_message_id"] = message_id
                coordinator = RecoveryCoordinator(self.db_path, self.instance_id, enabled=self.recovery_enabled)
                recovery = coordinator.close_for_request("codex", room, message_id)
                if recovery:
                    trace["recovery"] = {key: recovery[key] for key in
                                         ("operation_id", "old_run_id", "exit_confirmed", "notice")}
                execution = Execution(self.db_path, instance_id=self.instance_id, agent_id="codex",
                                      conversation_id=room, working_directory=directory,
                                      source_kind="docs_qa", message_id=message_id,
                                      initial_snapshot={"docs_source_sha256": digest(source_payload(context, purpose)),
                                                        "docs_purpose": purpose})
                trace["run_id"] = execution.token.run_id
                with self.lock:
                    self.active[context["request_id"]] = execution
                execution.select_legacy_session("codex", fresh=True)
                if cancelled.is_set():
                    execution.cancel()
                result = execution.launch(command, snapshot={"docs_source_sha256": digest(source_payload(context, purpose)),
                    "permission_policy_version": POLICY, "docs_policy_fingerprint": policy.fingerprint,
                    "docs_purpose": purpose, "docs_limits": self.limits.snapshot()},
                    cwd=directory, env=policy.environment, input=prompt,
                    timeout=max(0, deadline - time.monotonic()), capture_limit=1024 * 1024)
                execution.observe_session("codex", result.stdout.decode("utf-8", errors="replace"),
                                          normal_completion=result.outcome == "completed" and result.returncode == 0)
                outcome = result.outcome if result.outcome in {"completed", "cancelled"} else "failed"
                identity_valid = (execution.legacy_validation.status == 'verified'
                                  and execution.legacy_validation.normal_completion)
                if outcome == "completed" and not identity_valid:
                    outcome = "failed"
                trace.update(exit_evidence=result.exit_evidence, native_outcome=result.outcome,
                             returncode=result.returncode, error_type=result.error_type)
                released = execution.finish(outcome)
                trace["released"] = released
                if execution.dispatch_error:
                    raise DocsError("admission_failed", "原生新会话身份未通过核验，未继续派发", 409)
                if not released:
                    raise DocsError("exit_unknown", "资料执行退出未确认，保留占用；未继续派发", 409)
                if cancelled.is_set() or outcome == "cancelled":
                    raise DocsError("cancelled", "已停止资料问题", 409)
                if result.outcome == "timeout" or result.error_type == "ExecutionTimeout":
                    raise DocsError("timeout", "资料生成超时，未启动后继调用", 408)
                if result.outcome != "completed" or result.returncode != 0:
                    return GenerationResult(ok=False, released=released, trace=trace)
                if not identity_valid:
                    raise DocsError("identity_unverified", "资料生成缺少唯一且正常完成的原生会话证据，未发布结果", 503)
                policy.check()
                if not output.is_file() or output.stat().st_size > self.limits.result_bytes:
                    raise DocsError("generation_failed", "原生结果缺失或超过预算", 422)
                return GenerationResult(output.read_text(encoding="utf-8"), True, released, trace)
        except Exception as error:
            if isinstance(error, DocsError):
                error.trace = dict(trace)
                raise
            failure = DocsError("admission_failed", "资料执行准入或收尾失败，未继续派发", 409)
            failure.trace = dict(trace)
            raise failure from error
        finally:
            try:
                if execution is not None and not execution.done.is_set():
                    execution.finish("cancelled" if cancelled.is_set() else "failed")
            finally:
                with self.lock:
                    self.active.pop(context["request_id"], None)
                if message_id is not None:
                    try:
                        with closing(self.connect()) as db, db:
                            db.execute("UPDATE workbench_messages SET status=? WHERE id=? AND status='pending'",
                                       ("cancelled" if cancelled.is_set() else "completed" if outcome == "completed" and released else "failed", message_id))
                    finally:
                        REGISTRY.detach_message(self.db_path, message_id)

    def cancel(self, request_id):
        with self.lock:
            execution = self.active.get(request_id)
        if execution is not None:
            execution.cancel()
