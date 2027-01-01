"""Bounded orchestration through original production attempt/worker boundaries."""

import json
import logging
from dataclasses import dataclass
import threading
from typing import TYPE_CHECKING
from workbench.execution.recovery import job_tail_method, job_tail_scope, require_job_open, revoked
import uuid
from concurrent.futures import ThreadPoolExecutor

from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.attempt_identity import (
    attempt_for_call, current_attempt, record_evidence, record_receipt_check, require_job_identity,
    settle_task, validate_attempt)
from workbench.collaboration.collaboration_entry import (
    INVITATION_CONTRACT, PLANNING_ROLE_CONTRACT, ProtocolBlockError, entry_prompt,
    parse_entry_response, worker_reply_contract,
)
from workbench.collaboration.collaboration_invitation import terminal_invitation
from workbench.collaboration.collaboration_lifecycle import OwnerReviewRequired
from workbench.collaboration.collaboration_protocol import MISSING_PLAN, normalize_owner_plan, validate_plan
from workbench.collaboration import correction, production_deadline, task_files, project_specs
from workbench.collaboration.waiting_scope import (
    ANSWER_REVIEW_REQUIRED, decode_questions, encode_questions, permitted, validate_independent_ids)

if TYPE_CHECKING:
    from workbench.desktop.project_access import ReceiptAuthority


@dataclass(frozen=True)
class InvocationResult:
    state: str
    text: str
    dispatch_allowed: bool
    message_id: int | None = None
    admission_refusal: dict | None = None
    isolated: bool = False
    receipt_error: str | None = None
    file_evidence_missing: bool = False
    receipt_trace: dict | None = None
    receipt_authority: 'ReceiptAuthority | None' = None
    review_claim: object = None

    def __iter__(self):
        # Preserve tuple unpacking for scripted transports and clarification.
        return iter((self.state, self.text))


class DispatchHalted(RuntimeError):
    """The current drive stack must unwind, including call/replan callers."""


class CollaborationService:
    def __init__(self, path, invoke, cancel, *, finalize_message=None,
                 deadline_enabled=False, deadline_clock=None,
                 deadline_wait_seconds=production_deadline.DEFAULT_WAIT_SECONDS,
                 readonly_parallel=False, parallel_width=2, retry_epoch=None, retry_contexts=None,
                 retry_clock_ns=None, existing_only=False, correction_guard=None, approved_work=None,
                 correction_probe=None):
        if type(readonly_parallel) is not bool or type(parallel_width) is not int or parallel_width != 2:
            raise ValueError('R6 supports an explicit boolean and width two')
        self.registry_for_job = lambda job: None
        self.readonly_parallel = readonly_parallel
        self.store = ActionStore(path, finalize_message=finalize_message,
                                 deadline_enabled=deadline_enabled, deadline_clock=deadline_clock,
                                 deadline_wait_seconds=deadline_wait_seconds, existing_only=existing_only)
        self.store.correction_enabled = correction_guard is not None
        self.store.correction_guard = correction_guard
        self.store.correction_probe = correction_probe
        self.store.approved_work = approved_work
        self.desktop_gate = None
        self.store.before_reserve = self.require_dispatch
        self.invoke = invoke
        self.cancel = cancel
        self._guard = threading.Lock()
        self._locks = {}
        self._rerun = set()
        self._event_locks = {}
        self._deadline_stop = threading.Event()
        self._deadline_thread = None
        self.retry = None
        if retry_epoch is not None:
            from workbench.collaboration.retry_coordinator import NaturalRetryCoordinator
            self.retry = NaturalRetryCoordinator(self.store, epoch=retry_epoch,
                                                 contexts=retry_contexts, clock_ns=retry_clock_ns)

    def require_dispatch(self):
        if self.desktop_gate is not None and self.desktop_gate.stopped.is_set():
            raise DispatchHalted('桌面工作台已停止接受协作任务。')

    def _start_background(self, target):
        if self.desktop_gate is None:
            threading.Thread(target=target, daemon=True).start()
        else:
            self.desktop_gate.start_collaboration(target)

    def _scan_once(self):
        pending, self.store.correction_resume = self.store.correction_resume, ()
        for job_id in pending:
            self.kick(job_id)
        for job_id in self.store.recovery_ready_jobs():
            if not self.store.finish_partial_without_agent(job_id):
                self.action_changed(job_id)
        if self.retry is not None:
            for job_id in self.retry.ready_jobs():
                self.kick(job_id)
        for job_id in self.store.due_deadline_jobs():
            decision = self.store.process_deadline(job_id)
            if decision in {'expired','answered'}:
                self.action_changed(job_id)
            elif (self.store.deadline_cancellation_pending(job_id)
                  or self.store.deadline_resume_final_ready(job_id)):
                # Retry the same cancellation, or deliver the already
                # frozen snapshot. Never replay a started final call.
                self.action_changed(job_id)

    def start_deadline_scanner(self):
        """Explicit host-start hook; tests and isolated tools never spawn it."""
        if self._deadline_thread is not None:
            return
        self._deadline_stop.clear()
        def scan_loop():
            while not self._deadline_stop.is_set():
                try:
                    if self.desktop_gate is None:
                        self._scan_once()
                    elif not self.desktop_gate.scan(self._scan_once):
                        return
                except Exception:
                    logging.exception('Collaboration closeout scan failed; no consent was inferred')
                self._deadline_stop.wait(1.0)
        self._deadline_thread = threading.Thread(target=scan_loop,daemon=True,name='a4-deadline-scan')
        self._deadline_thread.start()

    def stop_deadline_scanner(self):
        self._deadline_stop.set()
        if self._deadline_thread is not None:
            self._deadline_thread.join(timeout=3)
            self._deadline_thread = None

    def register_entry(self, job_id, conversation, agent_id, request, payload, raw, *,
                       entry_message_id=None, entry_db=None):
        if entry_message_id is not None:
            with self.store.registration_write(entry_db) as db:
                require_job_open(db, job_id)
                attempt = validate_attempt(db, job_id=job_id, call_id='entry', agent_id=agent_id,
                    conversation_id=conversation, message_id=entry_message_id, planning_entry=True)
                if attempt['run_id'] is None:
                    raise ValueError('Entry has no original admitted run; no registration repair')
        if payload["status"] == "completed" and not payload.get("plan", {}).get("tasks"):
            raise ValueError("direct entry answer must finish before execution registration")
        if "plan" in payload and any(t["task_id"] == "__clarify_entry__" for t in payload["plan"]["tasks"]):
            raise ValueError("reserved system task ID: __clarify_entry__")
        if "plan" not in payload and payload["status"] not in {"waiting_user", "blocked"}:
            raise ValueError("execution entry requires a plan")
        if "plan" not in payload:
            payload = {**payload, "plan": dict(owner_id=agent_id,final_responder_id=agent_id,tasks=[
                dict(task_id="__clarify_entry__",agent_id=agent_id,instruction="等待澄清后重新理解分工",depends_on=[])])}
        if payload.get('independent_task_ids') and any(
                task not in {item['task_id'] for item in payload['plan']['tasks']}
                for task in payload['independent_task_ids']):
            raise ValueError('Independent waiting scope must reference original tasks')
        self.store.create(job_id,request,payload["plan"],entry_db=entry_db)
        with self.store.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            require_job_identity(db, job_id)
        self.store.initialize(job_id, entry_db=entry_db)
        self.store.bind(job_id, conversation, entry_db=entry_db)
        with self.store.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            db.execute("INSERT OR IGNORE INTO collab_calls(job_id,call_id,agent_id,role,state,text,payload) VALUES (?,'entry',?,'entry','completed',?,?)",
                       (job_id,agent_id,raw,json.dumps(payload,ensure_ascii=False)))
        self.seed(job_id,agent_id,payload,raw,entry_db=entry_db)

    def seed(self, job_id, agent_id, payload, raw, *, entry_db=None):
        targets = terminal_invitation(raw)
        with self.store.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            require_job_identity(db, job_id)
            if self.store._job(db,job_id)["stopped"]:
                return
            db.execute("INSERT OR REPLACE INTO collab_authorizations VALUES (?,?)", (job_id,json.dumps(targets)))
            if payload["status"] in {"waiting_user","blocked"}:
                validate_independent_ids(payload, plan=json.loads(self.store._job(db, job_id)['plan']),
                                         db=db, job_id=job_id)
                encoded_questions = encode_questions(payload, 'entry')
                db.execute("UPDATE collab_lifecycle SET phase=?,questions=?,reason=? WHERE job_id=?",
                           (payload["status"],encoded_questions,payload.get("blocked_reason", ""), job_id))
                if self.store.deadline_enabled and payload['status'] == 'waiting_user':
                    production_deadline.publish(db, job_id, 'entry', encoded_questions,
                                                self.store.deadline_clock(),
                                                wait_seconds=self.store.deadline_wait_seconds)
            if payload["status"] == "completed":
                db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=?",
                           ("Protocol incompatible: planning-only entry; legacy completed preserved, no automatic execution/retry. Verify prior effects.",job_id))

        if self.store.deadline_enabled and payload['status'] == 'waiting_user':
            self.store.confirm_deadline_publication(job_id, 'entry')

    def cancellation_changed(self, job_id, *, handoff=None):
        """Never wake a stopped job or replace a failed job's original reason."""
        def notify():
            try:
                self.events(job_id, resume=False, handoff=handoff)
            except Exception as error:
                logging.warning('Cancellation pending verification (%s)', type(error).__name__)
        self._start_background(notify)

    def action_changed(self, job_id):
        def handle():
            try:
                # Cancellation cannot wait for a busy drive. A resume, on the
                # other hand, is only received once the drive actually starts.
                self.events(job_id, resume=False)
                self.kick(job_id)
            except DispatchHalted as error:
                # An unregistered worker may have already drained this event.
                # A stale notification failure cannot replace the close reason.
                logging.warning('Cancellation pending verification (%s)', type(error).__name__)
            except Exception as error:
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    # Another drive can already have acknowledged the event.
                    # Its review requirement and the original block are durable.
                    db.execute("""UPDATE collab_lifecycle SET reason=? WHERE job_id=?
                                  AND phase IN ('working','waiting_user','final_ready','final_delivery')
                                  AND NOT (phase='working' AND reason=?)
                                  AND NOT EXISTS (SELECT 1 FROM collab_events WHERE job_id=?
                                      AND kind='resume_owner' AND state='pending')""",
                               (str(error), job_id, ANSWER_REVIEW_REQUIRED, job_id))
                logging.warning('Collaboration wakeup failed (%s)', type(error).__name__)
        self._start_background(handle)

    def kick(self, job_id):
        with self.store.transaction() as db:
            if revoked(db, job_id=job_id):
                return False
        with self._guard:
            lock = self._locks.setdefault(job_id, threading.Lock())
        if not lock.acquire(False):
            with self._guard:
                self._rerun.add(job_id)
            return False
        @job_tail_scope(self.store.path, job_id)
        def drive():
            try:
                self.drive(job_id)
            except Exception as error:
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=? AND phase NOT IN ('completed','quiescing','failed','interrupted','stopped')",
                               (str(error),job_id))
                    from .review_results import expire
                    expire(db, job_id)
            finally:
                lock.release()
                with self._guard:
                    again = job_id in self._rerun
                    self._rerun.discard(job_id)
                if again:
                    self.kick(job_id)
        try:
            self._start_background(drive)
        except Exception:
            lock.release()
            raise
        return True

    def event_lock_for(self, job_id):
        # A's exit observation must not block B's dispatch or recovery.
        with self._guard:
            return self._event_locks.setdefault(job_id, threading.RLock())

    def events(self, job_id, *, resume=True, handoff=None):
        with self.event_lock_for(job_id):
            self._events(job_id, resume=resume, handoff=handoff)

    def _events(self, job_id, *, resume, handoff):
        with self.store.transaction() as db:
            require_job_open(db, job_id)
            rows = [dict(r) for r in db.execute("SELECT * FROM collab_events WHERE job_id=? AND state='pending' ORDER BY rowid", (job_id,))]
        for event in rows:
            if event["kind"].startswith("cancel_then_"):
                # Only this particular commit can convey its pre-admission references.
                options = ({'originals': handoff[1]}
                           if handoff and event['operation_id'] == handoff[0] else {})
                if self.cancel(job_id, **options) is not True:
                    raise DispatchHalted('Cancellation exit/release not confirmed; event remains pending')
                self.store.confirm_quiescent(job_id,event["operation_id"])
                if event['operation_id'].startswith(production_deadline.EXPIRY_OPERATION_PREFIX):
                    self.store.finish_expired_without_budget(job_id)
            elif resume and event["kind"] == "resume_owner":
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    db.execute("UPDATE collab_events SET state='done' WHERE job_id=? AND operation_id=? AND state='pending'", (job_id,event["operation_id"]))

    def control(self, job_id):
        self.require_dispatch()
        if self.store.deadline_enabled:
            # Direct drive calls cannot bypass expiry before the periodic scan.
            self.store.process_deadline(job_id)
        self.events(job_id)
        state = self.store.snapshot(job_id)
        if state['phase'] == 'waiting_user':
            _, scope = decode_questions(state['questions'])
            return scope is not None
        return state["phase"] not in {"stopped", "quiescing", "blocked", "failed", "interrupted", "completed"}

    def material(self, job_id):
        with self.store.transaction() as db:
            binding = db.execute("SELECT conversation_id FROM collab_bindings WHERE job_id=?", (job_id,)).fetchone()
            if not binding:
                raise ValueError("missing conversation binding")
            tasks = [dict(r) for r in db.execute("SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid", (job_id,))]
            calls = [dict(r) for r in db.execute("SELECT * FROM collab_calls WHERE job_id=? ORDER BY rowid", (job_id,))]
        return self.store.view(job_id,binding[0]), tasks, calls

    def append_plan(self, job_id, plan):
        """Owner may add follow-up tasks; existing roles/tasks remain immutable."""
        validate_plan(plan,self.store.registry)
        with self.store.transaction() as db:
            require_job_open(db, job_id)
            require_job_identity(db, job_id)
            job,life,old = self.store._life(db,job_id)
            if life["phase"] != "working" or any(plan[k] != old[k] for k in ("owner_id","final_responder_id")):
                raise ValueError("cannot change roles or plan in this phase")
            old_tasks = {t["task_id"]: t for t in old["tasks"]}
            new_tasks = {t["task_id"]: t for t in plan["tasks"]}
            if any(new_tasks.get(key) != value for key,value in old_tasks.items()):
                raise ValueError("existing task definitions must not change")
            additions = [t for t in plan["tasks"] if t["task_id"] not in old_tasks]
            db.executemany("INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps) VALUES (?,?,?,?,?)",
                           [(job_id,t["task_id"],t["agent_id"],t["instruction"],json.dumps(t["depends_on"])) for t in additions])
            db.execute("UPDATE collab_jobs SET plan=? WHERE job_id=?", (json.dumps(plan,sort_keys=True,ensure_ascii=False),job_id))

    def _settle_withdrawn(self, job_id, call_id, agent_id, role, message_id):
        # invoke() unregisters its own slot before returning. A finalize handler
        # that ran too early could not authenticate that tokenless registration.
        with self.event_lock_for(job_id):
            cancelled, operation = self.store.unstarted_finalization(
                job_id, call_id, agent_id, role, message_id)
            if not operation:
                return cancelled
            # No handoff and no new authority over a replacement slot. Only
            # acknowledge this exact event after the standard exit/release check.
            if self.cancel(job_id) is not True:
                return True
            confirmed = self.store.confirm_quiescent(job_id, operation)
        if confirmed and self.store.snapshot(job_id)['phase'] == 'final_ready':
            self.kick(job_id)  # Busy driver coalesces this until its old stack unwinds.
        return True

    @job_tail_method
    def _invoke(self, job_id, agent_id, role, prompt, call_id, *, entry_mode=False, execution_policy=None, launch_group=None, retry_permit=None):
        result = None
        try:
            kwargs = dict(call_id=call_id)
            if entry_mode:
                kwargs['entry_mode'] = True
            if execution_policy is not None:
                kwargs['execution_policy'] = execution_policy
            if launch_group is not None:
                kwargs['launch_group'] = launch_group
            if retry_permit is not None:
                kwargs['retry_permit'] = retry_permit
            # A reservation can outlive the host, especially in a parallel
            # group. Preserve its debit and settle through the failure path.
            self.require_dispatch()
            result = self.invoke(job_id, agent_id, role, prompt, **kwargs)
            if isinstance(result, InvocationResult):
                if not result.dispatch_allowed:
                    from workbench.execution.admission_retry import reference_valid
                    known_refusal = False
                    if self.retry is not None:
                        with self.store.transaction() as db:
                            require_job_open(db, job_id)
                            known_refusal = reference_valid(db, job_id, call_id,
                                result.message_id, result.admission_refusal, self.retry.epoch)
                    if not known_refusal:
                        reason = None if result.receipt_authority or result.review_claim else result.text
                        raise DispatchHalted(reason or 'Execution not released')
                return result
            # Scripted transports used by protocol tests have no process ownership.
            return result
        except Exception as error:
            if launch_group is not None:
                launch_group.abort()
            from workbench.collaboration.retry_coordinator import RetryDispatchFailure, RetryDispatchRejected
            if isinstance(error, (RetryDispatchFailure, RetryDispatchRejected)):
                # Retain a settled failure, or leave the rightful retry call untouched.
                raise DispatchHalted(str(error)) from error
            if (isinstance(result, InvocationResult) and result.state == 'cancelled'
                    and not result.dispatch_allowed and self._settle_withdrawn(
                        job_id, call_id, agent_id, role, result.message_id)):
                # The authoritative cancellation is not a transport failure. In
                # particular a late return must not overwrite final_ready.
                raise DispatchHalted('Original reservation cancelled before launch') from error
            failure = (
                "Recovery paused: file changes, prior run exit and external effects "
                f"are unverified. No automatic retry or rollback. {error}"
            )[:4000]
            try:
                with self.store.job_transaction(job_id) as db:
                    require_job_open(db, job_id)
                    changed = db.execute("UPDATE collab_calls SET state='failed',text=? WHERE job_id=? AND call_id=? AND state='reserved'",
                               (failure, job_id, call_id)).rowcount
                    if changed:
                        settle_task(db, job_id, call_id, 'failed', failure)
                        record_evidence(db, job_id, call_id, stage='transport', source='collaboration_service',
                                        classification=type(error).__name__, reason=failure)
                    db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=? AND phase NOT IN ('completed','stopped','quiescing','failed','interrupted')",
                               (failure, job_id))
                    from .review_results import expire
                    expire(db, job_id)
            except Exception:
                logging.exception('Could not persist transport failure; dispatch halted')
            raise DispatchHalted(failure) from error

    @staticmethod
    def _previous_result(reservation):
        call = reservation['call']
        if call['state'] == 'completed' and call['payload'] is not None:
            return json.loads(call['payload'])
        raise DispatchHalted('Original attempt already reserved/dispatched; outcome unverified. No replay.')

    def call(self, job_id, agent_id, role, instruction, *, task_id=None):
        reservation = self.store.reserve_attempt(job_id, uuid.uuid4().hex, agent_id, role,
                                                  instruction, task_id=task_id)
        if not reservation['created']:
            return self._previous_result(reservation)
        return self._execute_reserved(job_id, reservation)

    @job_tail_method
    def _execute_reserved(self, job_id, reservation, *, execution_policy=None, launch_group=None, retry_permit=None):
        attempt = reservation['attempt']
        agent_id, role, instruction = (attempt[k] for k in ('agent_id', 'role', 'instruction'))
        call_id = reservation['attempt']['call_id']
        try:
            registry = self.registry_for_job(job_id)
        except (ValueError, OSError) as error:
            self.store.accept_result(job_id, call_id, '', error=str(error), failure_stage='transport')
            return None
        try:
            policy, (view, tasks, calls) = correction.prepare(self.store, job_id, role, reservation['material'])
        except correction.Unavailable:
            self.store.accept_result(job_id, call_id, correction.BLOCKED, error=correction.BLOCKED,
                                     failure_stage='transport')
            return None
        if policy:
            execution_policy = policy
        update_count = len(view["updates"])
        on_demand = getattr(registry, 'on_demand', False)
        managed_worker = on_demand and role == 'collaborator'
        prompt = "" if managed_worker else (
            PLANNING_ROLE_CONTRACT + "\n" + INVITATION_CONTRACT + "\n"
            + "协作调用。只执行当前任务，不自行启动其他Agent。返回可读答复和一个 agent-collaboration 围栏JSON协议块。"
            "默认省略 plan。负责人只需等待或受阻且无新增工作时省略整个 plan，不要虚构任务。"
            "负责人需要新一轮检视时，"
            "可返回仅含新增任务的plan（也兼容完整plan）；遗漏旧任务表示保留，不得修改已有任务和角色。"
            "新增任务可依赖当前计划中的旧任务。复用其他协作成果时，将可核对的来源和版本写进当前任务说明，"
            "depends_on 只使用当前计划的 task_id。完成时省略plan；completed空任务plan也仅表示无更新。协作者和最终答复者不要返回plan。"
            "协作者完成返回completed，不写邀请。负责人可waiting_user并提供questions；仅在明确存在不受任何待答问题影响的原计划任务时，"
            "可额外给出 independent_task_ids 列出具体 task_id；未知时省略，工作台保持全局等待。"
            "仅当前负责人明确决定不再恢复时，可在continue_work或completed回执增加close_tasks={task_ids:[原task_id],reason:非空说明}；"
            "只关闭因失败/取消依赖无法执行的pending后继，或在有效答复后的首次复核中关闭受原问题或原受阻决定影响的pending任务。"
            "受阻须有入口或负责人明确发出的 blocked 回执，系统提示本身不赋予关闭权限。"
            "不得关闭原独立白名单任务、正在运行的任务或同时新增plan；恢复仍开放则不要给close_tasks。"
            "存在其他待执行工作用continue_work；全部已核对且关闭覆盖剩余pending才completed。关闭后将单独进行部分成果最终交付。"
            "负责人收到用户对等待或受阻的答复后，先按最新决定复核旧任务，再决定继续、关闭或澄清。"
            "view.events 最后一条 resume_owner 对应本轮恢复答复。view.unapplied_answer_ids 所列限时收件仅留档，"
            "不得将对应的 updates 当作新决定或授权。保留其余有效用户补充。"
            "全部任务结束才completed。最终交付只汇总已有材料，不使用修改工具、不再邀请，"
            "材料不足如实披露，状态completed。"
            "view.execution_summary是工作台按原任务/调用/运行身份核对并冻结的系统记录，不是Agent自述。"
            "复核原计划任务时，identity_verified=true且exit_evidence=confirmed表示该原运行已确认退出；"
            "not_started表示有证据未创建进程；unknown或缺记录则不能推断退出。任务/调用completed不单独证明退出。"
            "当前尚未绑定运行的负责人/最终调用不列入runs，不属于原任务退出缺证。"
            "domain是当前占用快照，后续负责人可能推进其fence，不改变历史原运行的有效退出事实。"
            "r6_timing只在同instance_id和同clock下比较保守区间；r7_progress仅为过程来源及可见回执元数据，"
            "不含完整过程正文，缺观察不能补造。摘要不授予权限、不接受回答、不替代正式结果或依赖条件。"
            "已有可信退出事实时直接据其复核，无需用户重复确认；仍须按实际成果及原授权决定后续。")
        if registry:
            if len(registry.enabled_agents()) < 3:
                prompt = prompt.replace('，例如 @DeepSeek Harness @Grok', '', 1)
            prompt = ('本次授权仅限以下身份：' + ', '.join(a.agent_id for a in registry.enabled_agents())
                      + '。不得向其他成员分工。\n' + prompt)
        # A worker gets the business instruction and only its assigned rules.
        # Keep the full decision in the local attempt for validation.
        visible = project_specs.public_instruction(instruction) if managed_worker else instruction
        prompt += "\n当前角色：" + role + "\n当前任务：" + visible + "\n"
        if role == 'owner':
            if on_demand:
                prompt += task_files.planning_rule(registry)
            elif getattr(registry, 'member_files_mode', 'none') != 'none':
                mode = '读取文件' if registry.member_files_mode == 'read' else '新建或修改文件'
                prompt += '本次每项执行任务均须通过工作台工具' + mode + '。不可增加其他类型的任务。\n'
            prompt += ('\n已登记任务（编号、执行者、依赖、状态）：'
                       + json.dumps([[t['task_id'], t['agent_id'], json.loads(t['deps']), t['state']]
                                     for t in tasks], ensure_ascii=False)
                       + '\n邀请前逐一核对。若生效计划中尚无对方的任务，必须在本轮 plan.tasks 中列出新任务、'
                         '执行者、完整指令、依赖，再于末行邀请。只复用已完成结果，不要重列已做的工作。')
        if on_demand:
            if managed_worker:
                prompt += worker_reply_contract()
            elif role in ('owner', 'final') and any(t['state'] in ('failed', 'cancelled') for t in tasks):
                prompt += ('\n只汇总已完成任务的成果，列明失败、取消和未执行项。不得引用拒收稿，'
                           '不得凭进程退出或文件操作认定任务完成，不要自动重做或追加替代任务。\n')
            material = project_specs.scoped_material(
                view, tasks, calls, role, attempt['original_task_id'], protected=registry.project_specs)
        else:
            material = dict(view=view,tasks=tasks,calls=calls)
        prompt += "\n完整材料：" + json.dumps(material,ensure_ascii=False)
        if execution_policy == correction.EXECUTE:
            prompt = correction.business_prompt(role, instruction, view, tasks)
        if execution_policy == 'readonly_parallel_v1':
            prompt += ('\n本次主机强制受限文本并行：只依据已提供材料推理与写答复，'
                       '不调用工具、不写文件、不访问外部服务。先输出一条可读的过程说明，再继续完成任务；'
                       '过程说明不是最终协议，只有最终答复附完整协议。')
        invocation = self._invoke(job_id,agent_id,role,prompt,call_id,
                                   execution_policy=execution_policy, launch_group=launch_group, retry_permit=retry_permit)
        state,text = invocation
        message_id = getattr(invocation, 'message_id', None)
        trace = getattr(invocation, 'receipt_trace', None)
        authority = getattr(invocation, 'receipt_authority', None)
        review = getattr(invocation, 'review_claim', None)
        self.events(job_id)
        try:
            if state != 'completed':
                raise ValueError(state)
            readable,payload = parse_entry_response(text,registry,role=role,trace=trace,
                phase="final_delivery" if role=="final" else "collaboration",
                review_ids=review.ids if review else ())
            if role == "owner":
                # Check the parsed input using the invocation snapshot, but pass
                # the unmerged payload to accept for transactional revalidation.
                merged = normalize_owner_plan(payload.get("plan", MISSING_PLAN), view["plan"],
                                              status=payload["status"], registry=self.store.registry)
                task_files.check_plan(registry, merged)
        except ValueError as error:
            stage = 'protocol' if state == 'completed' else 'transport'
            reason = str(error)
            if managed_worker and state == 'failed' and getattr(invocation, 'file_evidence_missing', False):
                stage, reason = 'files', correction.WORKER_FILES
            elif managed_worker and state == 'completed':
                reason = correction.WORKER_BLOCK if isinstance(error, ProtocolBlockError) else correction.WORKER_INVALID
            elif on_demand and role == 'final' and state == 'completed':
                reason = correction.FINAL_BLOCK
            elif on_demand and role == 'owner':
                if getattr(invocation, 'receipt_error', None):
                    stage, reason = 'protocol', invocation.receipt_error
                elif state == 'completed':
                    if trace is not None:
                        trace.setdefault('gate', 'owner_plan')
                    reason = correction.OWNER_BLOCK if isinstance(error, ProtocolBlockError) else correction.OWNER_INVALID
            receipt = self.store.accept_result(
                job_id, call_id, text, error=reason, failure_stage=stage, receipt_trace=trace,
                receipt_authority=authority, review_claim=review,
                expected_updates=update_count if role == 'owner' else None, message_id=message_id)
            return {'status': 'user_update_received'} if receipt.disposition == 'superseded' else None
        receipt = self.store.accept_result(job_id,call_id,text,payload,invitation_ids=terminal_invitation(text),
                                   receipt_authority=authority, review_claim=review,
                                   error=None if state=="completed" else state,
                                   expected_updates=update_count if role=="owner" else None, message_id=message_id,
                                   isolated=getattr(invocation, 'isolated', False), receipt_trace=trace)
        if receipt.disposition == 'correcting':
            return self._correct_once(job_id, call_id, update_count)
        if receipt.disposition == 'superseded':
            return {'status': 'user_update_received'}
        return payload if receipt else None

    def _correct_once(self, job_id, source, update_count):
        fix = correction.claim(self.store, job_id, source)
        if not fix:
            return None
        reply = self._invoke(job_id, correction.OWNER, 'owner', fix['instruction'], fix['call_id'],
                             execution_policy=correction.REPAIR)
        state, text = reply
        self.events(job_id)
        try:
            if state != 'completed':
                raise ValueError(correction.FAILED)
            _, payload = parse_entry_response(text, self.registry_for_job(job_id), role='owner')
            targets = terminal_invitation(text)
        except ValueError:
            payload, targets = None, ()
        available = bool(payload and correction.ready(self.store, job_id))
        if not available:
            payload = None
        receipt = self.store.accept_result(job_id, fix['call_id'], text, payload, invitation_ids=targets,
            error=None if payload else correction.FAILED, expected_updates=update_count,
            failure_stage='transport' if state != 'completed' else 'protocol',
            message_id=getattr(reply, 'message_id', None), isolated=getattr(reply, 'isolated', False))
        return {'status': 'continue_work'} if receipt else None

    @job_tail_method
    def drive(self, job_id):
        try:
            return self._drive(job_id)
        except DispatchHalted:
            self.store.finish_partial_without_agent(job_id)
            return

    def _drive(self, job_id):
        decision_used = False
        while self.control(job_id):
            view,tasks,calls = self.material(job_id)
            phase = view["state"]["phase"]
            plan = view["plan"]
            if phase in {'working', 'waiting_user', 'final_ready'}:
                try:
                    registry = self.registry_for_job(job_id)
                    if registry:
                        validate_plan(plan, registry)
                except (ValueError, OSError) as error:
                    with self.store.job_transaction(job_id) as db:
                        db.execute("UPDATE collab_lifecycle SET phase='blocked',reason=? WHERE job_id=? AND phase=?",
                                   (str(error), job_id, phase))
                    return
            if phase == "final_ready":
                if self.store.finish_partial_without_agent(job_id):
                    return
                self.call(job_id,plan["final_responder_id"],"final",
                          "向用户最终交付结论。若 reason 显示等待期限到期，必须写明未获用户有效答复，"
                          "列出未答问题、冻结时已完成与未完成工作；不要把沉默当作授权。"
                          "历史未答问题写入正文或 handoff，不表示再次等待用户；最终协议使用 status=completed、questions=[]。"
                          "若材料有recovery_closed事件，必须区分完成成果、失败原任务、已关闭的未完成工作与副作用不确定性，不能宣称全部成功。"
                          "不要派发新任务，保留文件改动不回退。")
                self.store.finish_partial_without_agent(job_id)
                return
            if phase not in {'working', 'waiting_user'} or any(c['state'] == 'reserved' for c in calls):
                return
            if any(t["task_id"] == "__clarify_entry__" and t["state"] == "pending" for t in tasks):
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    if not self._clarification_source(db, job_id):
                        db.execute("UPDATE collab_lifecycle SET phase='failed',reason='Unverified clarification placeholder' WHERE job_id=? AND phase='working'", (job_id,))
                        return
                if self.replan(job_id,view) is False:
                    return
                continue
            pending = [t for t in tasks if t["state"] == "pending"]
            done = {t["task_id"] for t in tasks if t["state"] == "completed"}
            ready = [t for t in pending if set(json.loads(t["deps"])) <= done]
            # Latest owner invitation authorizes only those collaborator tasks.
            with self.store.transaction() as db:
                require_job_open(db, job_id)
                auth = db.execute("SELECT targets FROM collab_authorizations WHERE job_id=?", (job_id,)).fetchone()
            targets = set(json.loads(auth[0])) if auth else set()
            ready = [t for t in ready if t["agent_id"] == plan["owner_id"] or t["agent_id"] in targets]
            review_required = view['state']['reason'] == ANSWER_REVIEW_REQUIRED
            if phase == 'waiting_user':
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    ready = [t for t in ready if permitted(db, job_id, t['task_id'])]
            elif review_required:
                # A user answer must be interpreted by the original owner before
                # any formerly blocked task can use the old plan. A reply may
                # have arrived just as the preceding owner call returned.
                ready = []
                decision_used = False
            if ready and getattr(registry, 'project_specs', False):
                with self.store.transaction() as db:
                    precheck = project_specs.needs_owner(db, job_id, plan)
                    if precheck and (phase != 'working' or
                            view['state']['round_limit'] - view['state']['used'] < len(pending) + 3):
                        if phase == 'working':
                            db.execute("UPDATE collab_lifecycle SET phase='blocked',reason=? "
                                       "WHERE job_id=? AND phase='working'",
                                       ('规范复核和后续工作额度不足，请核对调用上限。', job_id))
                        return
                if precheck:
                    if not self.call(job_id, plan['owner_id'], 'owner',
                                     '请在业务开始前核对原计划的规范依据。确认后沿用原分工并 continue_work，'
                                     '不要重列任务；若有疑问请先澄清。'):
                        return
                    continue
            if ready:
                decision_used = False
                try:
                    group = []
                    if (self.readonly_parallel and phase == 'working'
                            and view['state']['round_limit'] - view['state']['used'] >= 4):
                        for task in ready:
                            if (task['agent_id'] in {'codex', 'grok'}
                                    and task['agent_id'] not in {t['agent_id'] for t in group}):
                                group.append(task)
                            if len(group) == 2:
                                break
                    if len(group) == 2:
                        reservations = self.store.reserve_ready_group(job_id, [t['task_id'] for t in group])
                        from workbench.adapters.parallel_policy import ParallelLaunchGate
                        launch_group = ParallelLaunchGate()
                        failures = []
                        # No registry/job/SQLite lock is held during transport or join.
                        with ThreadPoolExecutor(max_workers=2, thread_name_prefix='collab-r6') as pool:
                            futures = [pool.submit(self._execute_reserved, job_id, reservation,
                                                   execution_policy='readonly_parallel_v1', launch_group=launch_group)
                                       for reservation in reservations]
                            for future in futures:
                                try:
                                    future.result()
                                except Exception as error:
                                    failures.append(error)
                        if failures:
                            raise failures[0]  # Every route was collected before unwinding.
                    else:
                        task = ready[0]
                        self.call(job_id,task["agent_id"],"collaborator",task["instruction"], task_id=task["task_id"])
                except OwnerReviewRequired:
                    # The answer won the reservation race. No attempt or debit was made.
                    continue
                except ValueError as error:
                    if "budget" not in str(error):
                        raise
                    if phase == 'waiting_user':
                        return  # Preserve the genuine unanswered question.
                    self.store.prepare_final(job_id,"额度不足，依据已有材料收尾")
                    continue
                if not self.control(job_id):
                    return
                continue
            if phase == 'waiting_user':
                return  # Never ask an owner or finalize merely because scope work ran.
            if self.retry is not None and not review_required:
                retry = self.retry.advance(job_id)
                reservation = retry['reservation']
                if reservation is not None:
                    try:
                        permit = self.retry.authorize_dispatch_start(job_id, reservation['call_id'])
                    except Exception as error:
                        reason = 'Safe retry start persistence failed; original debit retained. Exit/effects unknown; no replay. ' + str(error)
                        try:
                            self.retry.fail_unadmitted_claim(job_id, reservation['call_id'], reason)
                        except Exception:
                            logging.exception('Could not settle natural retry claim; original start failure retained')
                        raise DispatchHalted(reason) from error
                    if not permit:
                        self.retry.fail_unadmitted_claim(job_id, reservation['call_id'],
                            'Safe retry start revalidation failed; original debit retained. Exit/effects unknown; no replay.')
                        return
                    self._execute_reserved(job_id, reservation, retry_permit=permit)
                    continue
                if retry['pending']:
                    return
            if any(c["state"] == "reserved" for c in calls) or any(t["state"] in {"queued", "running"} for t in tasks):
                return  # Completion/event callback kicks the job; waiting is not failure.
            if decision_used:
                with self.store.transaction() as db:
                    require_job_open(db, job_id)
                    db.execute("UPDATE collab_lifecycle SET phase='blocked',reason=? WHERE job_id=? AND phase='working'",
                               ("No runnable work after one owner decision; check failed dependencies or missing authorization.",job_id))
                return
            decision_used = True
            try:
                result = self.call(
                    job_id, plan["owner_id"], "owner",
                    "Review results. Compare the original request and user updates against the saved plan. "
                    "If a user just answered a waiting question, re-evaluate affected tasks before dispatch; "
                    "Continue independent work with clear roles and dependencies. If a remaining role is "
                    "materially ambiguous, defer only its dependent tasks and ask a specific question via "
                    "waiting_user. Explicitly list the already-planned independent_task_ids if any tasks "
                    "are provably unaffected by every unanswered question; otherwise omit the list. "
                    "After clarification, append the resolved tasks "
                    "with their dependencies. Names merely quoted or explicitly excluded confer no authorization. "
                    "Remaining self tasks: continue_work; authorize others: request_collaboration plus terminal "
                    "invitation. Complete only after all requested work is accounted for; otherwise explain blocked_reason.",
                )
            except ValueError as error:
                if "budget" not in str(error):
                    raise
                self.store.prepare_final(job_id,"Budget exhausted; deliver existing material")
                continue
            if result and result["status"] == "user_update_received":
                decision_used = False
                continue
            if not result or not self.control(job_id):
                return

    def _clarification_source(self, db, job_id):
        return self.store.clarification_source(db, job_id)

    @job_tail_method
    def replan(self, job_id, view):
        agent_id = view["plan"]["owner_id"]
        try:
            reservation = self.store.reserve_attempt(job_id, uuid.uuid4().hex, agent_id, 'owner',
                'Clarify the original request using the persisted user updates.', continuation_kind='clarify')
            if not reservation['created']:
                return False
            call_id = reservation['attempt']['call_id']
            view, _, _ = reservation['material']
            update_count = len(view['updates'])
        except ValueError as error:
            if "budget" not in str(error):
                raise
            self.store.prepare_final(job_id,"澄清额度用尽；尚未确定完整分工")
            return
        request = view["request"] + "\n用户补充：\n" + "\n".join(u["content"] for u in view["updates"])
        registry = self.registry_for_job(job_id)
        invocation = self._invoke(job_id,agent_id,"owner",entry_prompt(request, registry),call_id,entry_mode=True)
        state,raw = invocation
        message_id = getattr(invocation, 'message_id', None)
        trace = getattr(invocation, 'receipt_trace', None)
        self.events(job_id)
        if self.store.snapshot(job_id)["phase"] in {"stopped","quiescing","final_ready"}:
            self.store.accept_result(job_id,call_id,raw,error='Invocation cancelled',message_id=message_id)
            return
        try:
            # A failed precheck already carries its original refusal. Do not
            # classify the safe failure notice as another model response.
            _,payload = parse_entry_response(raw, registry, trace=trace if state == 'completed' else None)
            if state != "completed":
                raise ValueError(state)
            if payload["status"] == "completed" and payload["plan"]["owner_id"] != agent_id:
                if trace is not None:
                    trace['gate'] = 'clarify_owner'
                raise ValueError("direct clarification answer cannot change owner")
        except ValueError as error:
            stage = 'transport' if state != 'completed' else 'protocol'
            reason = str(error)
            if getattr(registry, 'on_demand', False) and (state == 'completed' or getattr(invocation, 'receipt_error', None)):
                stage = 'protocol'
                reason = getattr(invocation, 'receipt_error', None) or correction.CLARIFY_BLOCK
            self.store.accept_result(job_id,call_id,raw,error=reason,
                                     expected_updates=update_count,message_id=message_id,
                                     failure_stage=stage, receipt_trace=trace)
            return
        with self.store.job_transaction(job_id) as db:
            require_job_open(db, job_id)
            attempt = attempt_for_call(db, job_id, call_id)
            if attempt is None or not current_attempt(db, attempt):
                return False
            if message_id is not None and attempt['message_id'] != message_id:
                raise ValueError('Clarification attempt/message mismatch')
            require_job_identity(db, job_id)
            def finalize(disposition, reason=''):
                result = self.store.finalize(db, message_id=message_id, job_id=job_id,
                              call_id=call_id, disposition=disposition, reason=reason)
                if disposition != 'inspect':
                    record_evidence(db, job_id, call_id, stage='protocol' if disposition == 'rejected' else 'reception',
                        source='collaboration_replan', classification=disposition, reason=reason)
                    if disposition == 'rejected' and trace is not None:
                        trace['gate'] = 'clarify_source'
                        record_receipt_check(db, job_id, call_id, trace)
                return result
            job = self.store._job(db, job_id)
            life = db.execute("SELECT * FROM collab_lifecycle WHERE job_id=?", (job_id,)).fetchone()
            call = db.execute("SELECT * FROM collab_calls WHERE job_id=? AND call_id=?", (job_id,call_id)).fetchone()
            if job["stopped"] or life["phase"] != "working" or not call or call["state"] != "reserved":
                finalize('cancelled' if job['stopped'] or (call and call['state']=='cancelled') else 'superseded',
                         'Clarification is no longer current')
                return
            if finalize('inspect') == 'cancelled':
                db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND call_id=?", (job_id,call_id))
                return
            if db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved' AND call_id!=?", (job_id,call_id)).fetchone():
                finalize('superseded', 'Another invocation is reserved')
                return
            current_count = db.execute("SELECT count(*) FROM collab_user_updates WHERE job_id=?", (job_id,)).fetchone()[0]
            if current_count != update_count:
                db.execute("UPDATE collab_calls SET state='completed',text=? WHERE job_id=? AND call_id=?", (raw,job_id,call_id))
                finalize('superseded', 'User update superseded this reply')
                return  # drive obtains a fresh view; stale answers cannot finish the job.
            if not self._clarification_source(db, job_id):
                db.execute("UPDATE collab_calls SET state='failed',text=? WHERE job_id=? AND call_id=?", (raw,job_id,call_id))
                db.execute("UPDATE collab_lifecycle SET phase='failed',reason='Unverified clarification placeholder' WHERE job_id=?", (job_id,))
                finalize('rejected', 'Unverified clarification placeholder')
                return
            db.execute("UPDATE collab_calls SET state='completed',text=?,payload=? WHERE job_id=? AND call_id=? AND state='reserved'",
                       (raw,json.dumps(payload,ensure_ascii=False),job_id,call_id))
            finalize('accepted')
            if payload["status"] == "completed":
                plan = json.loads(job["plan"])
                plan["final_responder_id"] = payload["plan"]["final_responder_id"]
                db.execute("UPDATE collab_jobs SET plan=? WHERE job_id=?", (json.dumps(plan,sort_keys=True,ensure_ascii=False),job_id))
                db.execute("UPDATE collab_tasks SET state='completed',result=? WHERE job_id=? AND task_id='__clarify_entry__' AND state='pending'",
                           ("澄清已解决\n" + payload["handoff"]["response_or_changes"],job_id))
                same = plan["owner_id"] == plan["final_responder_id"]
                db.execute("UPDATE collab_lifecycle SET phase=?,final_text=?,questions='[]',reason='' WHERE job_id=? AND phase='working'",
                           ("completed" if same else "final_ready",raw if same else "",job_id))
                return
            if "plan" in payload:
                plan = payload["plan"]
                db.execute("UPDATE collab_jobs SET plan=? WHERE job_id=?", (json.dumps(plan,sort_keys=True,ensure_ascii=False),job_id))
                db.execute("DELETE FROM collab_tasks WHERE job_id=?", (job_id,))
                db.executemany("INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps) VALUES (?,?,?,?,?)",
                               [(job_id,t["task_id"],t["agent_id"],t["instruction"],json.dumps(t["depends_on"])) for t in plan["tasks"]])
            # Keep call result, replacement plan, authorization and lifecycle atomic.
            db.execute("INSERT OR REPLACE INTO collab_authorizations VALUES (?,?)", (job_id,json.dumps(terminal_invitation(raw))))
            if payload["status"] in {"waiting_user", "blocked"}:
                encoded_questions = encode_questions(payload, call_id)
                db.execute("UPDATE collab_lifecycle SET phase=?,questions=?,reason=? WHERE job_id=?",
                           (payload["status"],encoded_questions,payload.get("blocked_reason",""),job_id))
                if self.store.deadline_enabled and payload['status'] == 'waiting_user':
                    production_deadline.publish(db, job_id, call_id, encoded_questions,
                                                self.store.deadline_clock(),
                                                wait_seconds=self.store.deadline_wait_seconds)
        if self.store.deadline_enabled and payload['status'] == 'waiting_user':
            self.store.confirm_deadline_publication(job_id, call_id)
