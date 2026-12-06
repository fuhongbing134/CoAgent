"""One execution's startup/cancel/session/finish boundary; no registry mutation.

Lock order: snapshot ACTIVE_RUNS under its lock and RELEASE it before entering
this object's lock. Here: per-run lock -> job arbitration -> MigrationBarrier
-> BEGIN IMMEDIATE. The native resume guard never takes per-run/registry locks.
DB transactions never call registry/runtime callbacks. Process waits hold none
of these locks. ManagedProcess's private resume lock only guards memory/resume.
"""
import threading
import sqlite3
import time

from workbench.execution.execution_inspection import InspectionQueryError
from workbench.execution.execution_tracking import (DomainBusy, ExecutionTracker, SessionReviewRequired,
                                SessionValidation, StaleRun)
from workbench.execution.managed_process import ManagedProcess
from workbench.execution.preflight_evidence import ControlledPreflightFailure
from workbench.execution.stop_start_arbitration import CollaborationStopped


def execution_error_details(error, *, admission=False):
    """Safe admission diagnostics; never infer concurrency from a PID/instance alone."""
    category = getattr(error, 'category', None)
    reason = getattr(error, 'reason_code', None)
    if isinstance(error, StaleRun):
        category, reason = 'occupancy_blocked', 'ownership_inconsistent'
    elif isinstance(error, (InspectionQueryError, sqlite3.Error)):
        category, reason = 'query_failed', 'query_failed'
    elif isinstance(error, DomainBusy):
        category = 'concurrent_rejection' if category == 'concurrent_rejection' else 'occupancy_blocked'
    if category not in {'occupancy_blocked', 'concurrent_rejection', 'query_failed'}:
        if not admission:
            return None
        category, reason = 'query_failed', 'admission_unavailable'
    if not isinstance(reason, str) or not reason or not all(c in 'abcdefghijklmnopqrstuvwxyz_0123456789' for c in reason):
        reason = 'admission_unavailable'
    return dict(category=category, reason_code=reason)


def format_execution_error(error):
    details = execution_error_details(error)
    if details is None:
        return str(error).strip() or error.__class__.__name__
    labels = dict(occupancy_blocked='旧占用阻断', concurrent_rejection='本次并发拒绝',
                  query_failed='查询失败')
    explanations = dict(occupancy_blocked='关联占用或归属记录需核验，已停止后续派发。',
                        concurrent_rejection='检测到本次并发关联占用，本次不启动；未自动重试。',
                        query_failed='无法完成状态读取或准入核对，停止后续派发。')
    if details['category'] == 'occupancy_blocked':
        if details['reason_code'] == 'domain_occupied_active':
            labels['occupancy_blocked'] = '正在忙'
            explanations['occupancy_blocked'] = '该 agent 正在忙另一个任务，请等它完成后再试。'
        elif details['reason_code'] == 'domain_occupied_retained':
            explanations['occupancy_blocked'] = '存在旧执行占用，退出情况未知，需先处理遗留占用。'
    return f"[{labels[details['category']]}] {explanations[details['category']]} ({details['reason_code']})"


class ExecutionAdmissionError(RuntimeError):
    """Sanitized selection/configuration failure; original cause stays in traceback."""
    def __init__(self, error):
        details = execution_error_details(error, admission=True)
        self.category = details['category']
        self.reason_code = details['reason_code']
        super().__init__(format_execution_error(self))


class Execution:
    def __init__(self, path, *, instance_id, agent_id, conversation_id,
                 working_directory, source_kind, message_id, job_id=None, call_id=None,
                  planning_entry=False, admission_context=None):
        if not instance_id:
            raise RuntimeError('Execution service identity missing; start through startup_server')
        self.lock = threading.RLock()
        self.cancelled = threading.Event()
        self.done = threading.Event()
        self.released = False
        self.result = None
        self.process = None
        self.parallel_launch_gate = None
        self.session_claim = None
        self.session_selected = False
        self.selected_session_id = None
        self.session_validation = SessionValidation()
        self.dispatch_error = None
        self.adapter_blocked = False
        self.working_directory = working_directory
        self.agent_id = agent_id
        self.tracker = ExecutionTracker(path)
        self.token = self.tracker.begin_run(
            agent_id=agent_id, conversation_id=conversation_id, instance_id=instance_id,
            source_kind=source_kind, source_job_id=job_id, source_call_id=call_id,
            source_message_id=message_id, config_snapshot={'working_directory': str(working_directory)},
            workspace_id=str(working_directory), workspace_version=0,
            planning_entry=planning_entry, admission_context=admission_context)
        self.arbitration = self.tracker.arbitration_for(self.token)

    def before_adapter(self, control=None):
        """Persist the one-way boundary before any worker/preflight action."""
        with self.lock:
            if self.arbitration is None:
                if control is not None:
                    raise ValueError('Controlled preflight requires a collaboration attempt')
                return  # Ordinary workbench execution keeps its existing contract.
            if self.adapter_blocked or self.done.is_set():
                raise StaleRun('Pre-adapter boundary is closed; no later adapter action')
            if self.cancelled.is_set():
                raise CollaborationStopped('Cancelled before adapter entry')
            try:
                if control is None:
                    self.tracker.enter_adapter(self.token)
                    return
                # Even a scan/persistence error must not fall through to worker.
                self.adapter_blocked = True
                self.tracker.block_before_adapter(self.token, control, self.working_directory)
            except CollaborationStopped:
                self.cancelled.set()
                raise
            raise ControlledPreflightFailure(
                'Injected temporary resource failure before adapter entry; evidence retained, retry disabled')

    def claim_session(self, identity, **kwargs):
        with self.lock:
            try:
                self._check_session_selection()
                self.session_claim = self.tracker.claim_session(self.token, identity, **kwargs)
                self.selected_session_id = self.session_claim.expected_id
                self.session_selected = True
            except CollaborationStopped:
                self.cancelled.set()
                raise
            except SessionReviewRequired as error:
                # Preserve task-5 review semantics and its distinct user guidance.
                self.dispatch_error = str(error)
                raise
            except Exception as error:
                failure = ExecutionAdmissionError(error)
                self.dispatch_error = str(failure)
                raise failure from error
            return self.selected_session_id

    def _check_session_selection(self):
        # Caller holds self.lock. None is also a successfully frozen (new-session) selection.
        if (self.process is not None or self.session_selected or self.session_claim is not None
                or self.done.is_set() or self.dispatch_error or self.adapter_blocked):
            raise StaleRun('Session must be selected exactly once before launch')

    def select_legacy_session(self, adapter_id, legacy_key=None, *, fresh=False):
        with self.lock:
            try:
                self._check_session_selection()
                selected = self.tracker.select_legacy_session(self.token, adapter_id, legacy_key, fresh=fresh)
                self.selected_session_id = selected
                self.session_selected = True
            except CollaborationStopped:
                self.cancelled.set()
                raise
            except Exception as error:
                failure = ExecutionAdmissionError(error)
                self.dispatch_error = str(failure)
                raise failure from error
            return self.selected_session_id

    def observe_session(self, adapter_id, output, *, normal_completion):
        """Parse every execution, including partial cancelled/error output.

        Duplicate announcements of the same ID are harmless; distinct IDs are not.
        Protocol/message outcome is deliberately not an input.
        """
        import json
        ids = set()
        backend_error = False
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, TypeError):
                continue
            if not isinstance(event, dict):
                continue
            if event.get('type') in {'error', 'turn.failed'}:
                backend_error = True
            key = ('thread_id' if adapter_id == 'codex' and event.get('type') == 'thread.started'
                   else 'sessionId' if adapter_id == 'dsh' and event.get('type') == 'session'
                   else 'sessionId' if adapter_id == 'grok' and event.get('type') == 'end' else None)
            if key and isinstance(event.get(key), str) and event[key].strip():
                ids.add(event[key])
        if adapter_id == 'grok':
            from workbench.adapters.grok_adapter import parse_output
            _text, _sid, errors, _notes = parse_output(output)
            backend_error = backend_error or bool(errors)
        with self.lock:
            expected = self.session_claim.expected_id if self.session_claim else None
            actual = next(iter(ids)) if len(ids) == 1 else None
            status = ('invalid' if len(ids) > 1 or (actual and expected and actual != expected)
                      else 'verified' if actual else 'unverified')
            self.session_validation = SessionValidation(status, actual,
                normal_completion and not backend_error, tuple(sorted(ids)))
            return self.session_validation

    def cancel(self):
        with self.lock:
            if self.done.is_set():
                return
            self.cancelled.set()
            if self.parallel_launch_gate:
                self.parallel_launch_gate.abort()
            if self.process is not None:
                self.process.cancel()
            # A caller must still stop on persistence failure; memory/process
            # cancellation has already been accepted before this write.
            self.tracker.request_cancel(self.token)

    def launch(self, command, *, snapshot, **kwargs):
        if self.parallel_launch_gate:
            self.parallel_launch_gate.wait(self.cancelled.is_set)
        with self.lock:
            if self.adapter_blocked:
                raise StaleRun('Pre-adapter boundary is blocked; launch forbidden')
            if self.dispatch_error:
                raise RuntimeError(self.dispatch_error)
            if self.session_claim and self.session_claim.validation_only:
                # A verified restricted backend validation transport is not yet
                # available. Never turn candidate validation into a business run.
                self.dispatch_error = 'Restricted session validation transport not enabled'
                raise RuntimeError(self.dispatch_error)
            if self.process is not None:
                raise RuntimeError('A run cannot launch twice')
            try:
                self.tracker.set_launch_snapshot(self.token, snapshot)
            except CollaborationStopped:
                self.cancelled.set()
                raise
            self.process = ManagedProcess()
            if self.cancelled.is_set():
                self.process.cancel()

        previous_created = kwargs.pop('on_created', None)
        previous_running = kwargs.pop('on_running', None)
        previous_stage = kwargs.pop('on_stage', None)
        previous_output = kwargs.pop('on_output', None)
        previous_observation = kwargs.pop('on_observation', None)
        from workbench.execution.progress_stream import AssistantStream
        stream = AssistantStream(self.agent_id, lambda text: self.tracker.record_progress(self.token, text),
            event_emit=lambda text, source: self.tracker.record_progress(self.token, text, source=source))
        last_observation = 0

        def output(name, chunk):
            stream.feed(name, chunk)
            if previous_output:
                previous_output(name, chunk)

        def observation(kind, observed_ns):
            nonlocal last_observation
            # Bound SQLite traffic independently of native handle polling.
            if kind != 'alive' or observed_ns - last_observation >= 250_000_000:
                self.tracker.record_observation(self.token, kind, observed_ns)
                last_observation = observed_ns
            if previous_observation:
                previous_observation(kind, observed_ns)
        if self.arbitration and any(key in kwargs for key in ('resume_guard', 'stop_requested', 'termination_guard')):
            raise ValueError('Collaboration startup controls are owned by Execution')

        def created(process):
            if self.arbitration:
                self.tracker.record_process(self.token, process.pid, process.creation_filetime())
            if previous_created:
                previous_created(process)

        def running(process):
            with self.lock:
                if self.cancelled.is_set():
                    raise RuntimeError('Cancelled before startup commit')
                try:
                    self.tracker.mark_running(self.token)
                except CollaborationStopped:
                    self.cancelled.set()
                    process.cancel()
                    raise
            if previous_running:
                previous_running(process)

        def stage(name, process):
            if self.arbitration and name in {'resume_succeeded', 'resume_skipped', 'resume_failed'}:
                self.tracker.record_resume_result(self.token, name.removeprefix('resume_'))
            if previous_stage:
                previous_stage(name, process)

        if self.arbitration:
            kwargs.update(resume_guard=lambda: self.tracker.resume_guard(self.token),
                          stop_requested=lambda: self.tracker.stop_requested(self.token),
                          termination_guard=lambda: self.tracker.termination_guard(self.token))
        # Register the owner BEFORE creation; only original handles may be cleaned.
        # resume_succeeded is inside the common guard and takes no runtime lock.
        try:
            self.result = self.process.run(command, on_running=running, on_created=created,
                                           on_stage=stage, on_output=output, on_observation=observation,
                                           cancelled=self.cancelled.is_set, **kwargs)
        finally:
            stream.finish()
        return self.result

    def finish(self, outcome):
        with self.lock:
            try:
                if self.done.is_set():
                    return self.released
                evidence = (self.result.exit_evidence if self.result else
                            'unknown' if self.process and self.process.pid else 'not_started')
                if evidence == 'not_started' and outcome == 'completed':
                    outcome = 'failed'
                if self.cancelled.is_set():
                    outcome = 'cancelled'
                self.tracker.finish_run(self.token, outcome=outcome, exit_evidence=evidence,
                    session_claim=self.session_claim, session_validation=self.session_validation)
                self.released = evidence in {'not_started', 'confirmed'}
                return self.released
            finally:
                self.done.set()
