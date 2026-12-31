"""Desktop service admission and shutdown, controlled exclusively by the parent pipe."""
from collections import Counter
from contextlib import closing, contextmanager
import logging
import threading

from workbench.delivery.watch_store import TERMINAL, pending_run
from workbench.execution.execution_inspection import canonical_adapter, classify_occupancy

_REQUEST = "工作台请求仍在处理。"
_READ = "工作台正在读取状态。"
_WORKER = "Agent 正在处理消息或交接任务。"
_SCAN = "协作状态正在核对。"
_COLLAB = "协作任务正在运行或收尾。"


@contextmanager
def _snapshot(lock):
    # A wedged component must leave the desktop visible and usable.
    if not lock.acquire(timeout=.2):
        raise RuntimeError("busy")
    try:
        yield
    finally:
        lock.release()


def _persistent_state(workbench, busy, notes):
    # Read one consistent view. Do not initialize, recover, cancel or mark anything read.
    with closing(workbench.connect_workbench(timeout=.25)) as db:
        db.execute("BEGIN")
        for item in classify_occupancy(db, current_instance_id=workbench.SERVICE_INSTANCE_ID):
            if not item["blocked"]:
                continue
            if item["classification"] != "previous_instance_retained":
                busy.append("仍有执行占用或退出未确认，请先核对运行状态。")
                break
            notes["retained"] = "存在旧实例遗留占用，本次退出不会解除。"
        rows = db.execute("""
            SELECT l.job_id, l.phase, q.generation
            FROM collab_lifecycle l
            JOIN collab_jobs j ON j.job_id = l.job_id
            LEFT JOIN collab_deadline_questions q ON q.job_id=l.job_id AND q.decision='pending'
            WHERE j.stopped=0 AND l.phase IN ('waiting_user', 'blocked')
              AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r
                              WHERE r.source_job_id=l.job_id)
            ORDER BY l.job_id""").fetchall()
        if rows:
            notes[tuple(map(tuple, rows))] = (
                f"还有 {len(rows)} 项协作等待回答或受阻。已有截止时间仍按原时间计算。")
        # A committed answer can outlive a failed background handoff. The
        # operation ID distinguishes a new answer even when the count is equal.
        pending = db.execute("""
            SELECT e.job_id, e.operation_id
            FROM collab_events e JOIN collab_lifecycle l ON l.job_id=e.job_id
            JOIN collab_jobs j ON j.job_id=e.job_id
            WHERE e.kind='resume_owner' AND e.state='pending'
              AND j.stopped=0 AND l.phase='working'
              AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r
                              WHERE r.source_job_id=e.job_id)
            ORDER BY e.job_id, e.operation_id""").fetchall()
        if pending:
            notes["handoff", tuple(map(tuple, pending))] = (
                f"有 {len(pending)} 项协作回答已保存，后续任务尚未执行。退出后请核对任务记录，请勿重复提交。")
        # Only explicit user operations have a collab_operations row. Expiry
        # follows a separate recovery path. A done cancellation acknowledges
        # quiescence, not the start of final delivery.
        finalizing = db.execute("""
            SELECT e.job_id, e.operation_id, l.phase
            FROM collab_events e JOIN collab_lifecycle l ON l.job_id=e.job_id
            JOIN collab_jobs j ON j.job_id=e.job_id
            JOIN collab_operations o ON o.job_id=e.job_id AND o.operation_id=e.operation_id
            WHERE e.kind='cancel_then_finalize' AND j.stopped=0
              AND ((l.phase='quiescing' AND e.state='pending')
                OR (l.phase='final_ready' AND e.state='done'))
              AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r
                              WHERE r.source_job_id=e.job_id)
            ORDER BY e.job_id, e.operation_id""").fetchall()
        if finalizing:
            notes["finalize", tuple(map(tuple, finalizing))] = (
                "协作提前收尾请求已保存，最终汇总尚未执行。退出后请核对任务记录，勿重复提交。")


def _delivery_state(actions, busy, notes):
    with _snapshot(actions.lock):
        if actions.active is not None:
            busy.append("GitHub 交付操作尚未完成。")
            return
    watch = actions.watch
    if watch:
        with _snapshot(watch.lock):
            if ((watch.thread and watch.thread.is_alive())
                    or (watch.task and watch.task.phase not in TERMINAL)):
                busy.append("原 PR 关注仍在进行，请先查看处理记录。")
                return
    journal = actions.journal
    if journal and journal.path.exists():
        # The journal lock also detects a concurrent write by another workbench.
        with journal.acquire() as db:
            if pending_run(journal, db):
                busy.append("交付修复的进程退出尚未核实。")
            operation = journal.last(db)
            if operation and operation["verified"] is None:
                number = operation["id"]
                notes["delivery", number] = (
                    f"交付操作 #{number} 结果待核对。退出不会重试，重开后请先查看记录。")


def _inspect(workbench, server, busy, notes):
    with _snapshot(workbench.ACTIVE_RUNS_LOCK):
        if workbench.ACTIVE_RUNS:
            busy.append("仍有运行中或取消未结束的 Agent。")
    with _snapshot(workbench.CAPABILITY_PROBES.lock):
        if workbench.CAPABILITY_PROBES.running:
            busy.append("运行环境检查尚未完成。")
    docs = workbench.DOCS_SERVICE
    if docs:
        with _snapshot(docs.lock):
            request = docs.state["active_request_id"]
            # A failed final save restores the last committed request ID.
            # The worker removes both handles under this lock after saving.
            if docs.threads or docs.cancelled or (request and not docs.closed):
                busy.append("资料问答仍在处理或保存。")
            elif docs.closed:
                notes["docs", request] = "资料问答的最新状态未能保存，退出后请重新打开并核对记录。"
    chat = getattr(server, "text_chat", None)
    if chat:
        with _snapshot(chat.lock):
            if chat.active:
                busy.append("API 对话仍在生成或清理。")
            if chat.unsaved:
                notes["api", chat.unsaved[1]] = "API 结果未保存，请先复制需要的内容。"
            if chat.connections:
                notes["connections"] = "退出后需重新连接 DeepSeek API，已保存的密钥和对话记录会保留。"
    actions = getattr(server, "delivery_actions", None)
    if actions:
        _delivery_state(actions, busy, notes)
    _persistent_state(workbench, busy, notes)


class ShutdownGate:
    """Each admission source enters this gate *before* doing work.

    A check never cancels work. A final check holds the admission lock from the
    idle snapshot through the close decision. No request/worker holds that lock
    across business logic. Only the desktop's own service uses this gate.
    """

    def __init__(self):
        self._condition = threading.Condition()
        self._active = Counter()
        self.stopped = threading.Event()
        self._preview = set()
        self.notices = []

    def _enter(self, kind):
        with self._condition:
            if self.stopped.is_set():
                return False
            self._active[kind] += 1
            return True

    def _leave(self, kind):
        with self._condition:
            self._active[kind] -= 1
            if not self._active[kind]:
                del self._active[kind]
            self._condition.notify_all()

    def wrap(self, handler):
        gate = self

        class Guarded(handler):
            def _dispatch(self, kind, call):
                if not gate._enter(kind):
                    self.close_connection = True
                    self.send_json(503, {"error": "工作台正在退出，未接受新请求。"})
                    return
                try:
                    return call()
                finally:
                    gate._leave(kind)

            def do_GET(self):
                return self._dispatch(_READ, super().do_GET)

            def do_POST(self):
                return self._dispatch(_REQUEST, super().do_POST)

            def run_agent_task(self, *args, **kwargs):
                # Registration precedes thread.start(). Dispatch may unregister
                # the run before handing off the first collaboration drive.
                if gate._enter(_WORKER):
                    try:
                        return super().run_agent_task(*args, **kwargs)
                    finally:
                        gate._leave(_WORKER)

        return Guarded

    def scan(self, target):
        if not self._enter(_SCAN):
            return False
        try:
            target()
        finally:
            self._leave(_SCAN)
        return True

    def start_collaboration(self, target):
        def run():
            try:
                target()
            finally:
                self._leave(_COLLAB)

        if not self._enter(_COLLAB):
            raise RuntimeError("工作台已停止接受协作任务。")
        try:
            threading.Thread(target=run, daemon=True).start()
        except Exception:
            self._leave(_COLLAB)
            raise

    def disconnect(self):
        """Parent disappeared. Prevent fresh dispatch before existing teardown."""
        with self._condition:
            self.stopped.set()

    def drain(self, timeout):
        """Wait for already admitted work to settle after admission closes."""
        with self._condition:
            return self._condition.wait_for(lambda: not self._active, timeout)

    def member_busy(self, workbench, agent, *, publishing=False):
        """Check one pinned identity across rooms and service instances.

        Publication also requires all current work to be idle. A project-wide
        change (agent=None) must account for every previous owner as well.
        This is a read-only control query. It must not acknowledge notices
        or change whether a user can exit with a previous owner's records.
        """
        from .member_packages import RELEASES
        from .existing import identity

        with self._condition:
            if self.stopped.is_set():
                return True
            if not (publishing and agent is None) and (not isinstance(agent, str) or agent not in RELEASES):
                return True
            target = canonical_adapter(agent)
            known = {canonical_adapter(name) for name in RELEASES}

            def conflicts(name):
                candidate = canonical_adapter(name)
                return target is None or candidate == target or candidate not in known

            try:
                if identity(workbench.DB_PATH) != workbench.SERVICE_DATABASE_IDENTITY:
                    return True
                with _snapshot(workbench.ACTIVE_RUNS_LOCK):
                    for run in workbench.ACTIVE_RUNS.values():
                        if publishing or conflicts(run["agent_id"]):
                            return True
                with closing(workbench.connect_workbench(timeout=.25)) as db:
                    db.execute("BEGIN")
                    items = classify_occupancy(db, current_instance_id=workbench.SERVICE_INSTANCE_ID)
                    return any(item["blocked"] and (
                        conflicts(item["agent_id"])
                        or item["classification"] == "record_inconsistent"
                        or (publishing and item["classification"] != "previous_instance_retained"))
                        for item in items)
            except Exception:
                # An unreliable observation cannot authorize a new identity.
                return True

    def publish_member(self, workbench, server, access, change):
        """Serialize admission, full-idle check, expanded grant and publication."""
        with self._condition:
            try:
                if self.check(workbench, server):
                    return "busy"
                target = access.publication_target(change)
                if self.member_busy(workbench, target, publishing=True):
                    return "busy"
                return "applied" if access.publish_member(change) else "unchanged"
            except Exception:
                # No retry or fall back to a local write after an uncertain commit.
                return "unconfirmed"

    def refresh(self, workbench, server, callback, *, restrict=None):
        with self._condition:
            busy = self.check(workbench, server)
            try:
                if not busy:
                    callback()
                elif not self.stopped.is_set() and restrict is not None and restrict():
                    return []
            except Exception:
                return ["未能核实成员变更，请核对设置。"]
            return busy

    def check(self, workbench, server, *, commit=False):
        with self._condition:
            # Give short-lived polling and scanner reads a chance to finish.
            self._condition.wait_for(lambda: not self._active or
                                     any(k not in (_SCAN, _READ) for k in self._active),
                                     timeout=.25)
            self.notices = []
            if self.stopped.is_set():
                return ["工作台已开始退出。"]
            if self._active:
                self._preview.clear()
                return list(self._active)
            busy, notes = [], {}
            try:
                _inspect(workbench, server, busy, notes)
            except Exception as error:
                # An invalid component snapshot must not unwind the control
                # channel, whose teardown would interrupt active work.
                # Never export exception text, command lines or user data.
                logging.warning("Desktop exit check failed: %s", type(error).__name__)
                busy.append("无法核实后台或交付状态，尚未退出，请检查后重试。")
            self.notices = list(notes.values())
            if commit and not busy and notes.keys() - self._preview:
                busy.append("待核对事项已变化，请重新确认退出。")
            self._preview = set() if busy else set(notes)
            if commit and not busy:
                self.stopped.set()
            return busy
