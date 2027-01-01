"""One execution's startup/cancel/session/finish boundary; no registry mutation.

Lock order: snapshot ACTIVE_RUNS under its lock and RELEASE it before entering
this object's lock. Here: per-run lock -> job arbitration -> MigrationBarrier
-> BEGIN IMMEDIATE. The native resume guard never takes per-run/registry locks.
DB transactions never call registry/runtime callbacks. Process waits hold none
of these locks. ManagedProcess's private resume lock only guards memory/resume.
"""
from contextlib import contextmanager, nullcontext
from dataclasses import replace
import threading
import json
import sqlite3
import time

from workbench.execution.execution_inspection import InspectionQueryError
from workbench.execution.execution_tracking import (DomainBusy, ExecutionTracker, ModelSettingsUnavailable,
                                SessionReviewRequired, SessionValidation, StaleRun)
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
    if details['reason_code'] == ModelSettingsUnavailable.reason_code:
        return f"[模型设置] {ModelSettingsUnavailable.message} ({details['reason_code']})"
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


def _codex_error_turn_completed(output):
    """Error notifications stay provisional until one explicit successful turn.

    Matches the 0.173.0-alpha.4.1 exec emitter: Error keeps Running;
    TurnStatus decides the terminal event. Other/ambiguous streams stay failed.
    """
    # Validate framing and core payloads, not external item-specific schemas.
    item_types = {'agent_message', 'reasoning', 'command_execution', 'file_change',
                  'mcp_tool_call', 'collab_tool_call', 'web_search', 'todo_list', 'error'}
    required_usage = ('input_tokens', 'cached_input_tokens', 'output_tokens', 'reasoning_output_tokens')
    phase, errors = 'thread', 0
    for line in output.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
        except (ValueError, TypeError, RecursionError):
            return False
        if not isinstance(event, dict):
            return False
        kind = event.get('type')
        if kind == 'thread.started':
            if phase != 'thread' or not isinstance(event.get('thread_id'), str) or not event['thread_id'].strip():
                return False
            phase = 'turn'
        elif kind == 'turn.started':
            if phase != 'turn':
                return False
            phase = 'active'
        elif kind == 'error':
            message = event.get('message')
            if (phase != 'active' or not isinstance(message, str)
                    or message.startswith('failed to serialize exec json event:')):
                return False
            errors += 1
        elif kind == 'turn.completed':
            usage = event.get('usage')
            if (phase != 'active' or not isinstance(usage, dict)
                    or any(name not in usage for name in required_usage)
                    or any(type(usage.get(name, 0)) is not int or not 0 <= usage.get(name, 0) <= 2**63 - 1
                           for name in (*required_usage, 'cache_write_input_tokens'))):
                return False
            phase = 'completed'
        elif kind in ('item.started', 'item.updated', 'item.completed'):
            item = event.get('item')
            if (phase != 'active' or not isinstance(item, dict) or not isinstance(item.get('id'), str)
                    or not item['id'] or not isinstance(item.get('type'), str) or item['type'] not in item_types):
                return False
            field = ('text' if item['type'] in ('agent_message', 'reasoning') else
                     'message' if item['type'] == 'error' else None)
            if field and not isinstance(item.get(field), str):
                return False
        else:
            # Includes turn.failed, another turn/thread, and unknown protocol.
            return False
    return phase == 'completed' and errors > 0


class Execution:
    def __init__(self, path, *, instance_id, agent_id, conversation_id,
                 working_directory, source_kind, message_id, job_id=None, call_id=None,
                  planning_entry=False, admission_context=None, initial_snapshot=None, model_settings=None):
        if not instance_id:
            raise RuntimeError('Execution service identity missing; start through startup_server')
        if initial_snapshot is not None and not isinstance(initial_snapshot, dict):
            raise ValueError('Initial execution snapshot must be an object')
        self.lock = threading.RLock()
        # Ordinary effects never hold this gate while acquiring the runtime lock.
        self.effect_gate = threading.Lock()
        self.cancelled = threading.Event()
        self.host_stopped = None
        self.done = threading.Event()
        self.released = False
        self.result = None
        self.process = None
        self.parallel_launch_gate = None
        self.session_claim = None
        self.session_review_required = False
        self.session_selected = False
        self.selected_session_id = None
        self.session_validation = SessionValidation()
        self.legacy_validation = SessionValidation()
        self.dispatch_error = None
        self.adapter_blocked = False
        self.working_directory = working_directory
        self.agent_id = agent_id
        self.planning_entry = planning_entry
        self.execution_policy = None
        self.entry_request = None
        self.entry_output = None
        self.native_terminal = None
        self.c02_hide_preview = False
        self.c02_isolated = False
        from workbench.execution.recovery import REGISTRY
        self.tracker = ExecutionTracker(path)
        self.token = self.tracker.begin_run(
            agent_id=agent_id, conversation_id=conversation_id, instance_id=instance_id,
            source_kind=source_kind, source_job_id=job_id, source_call_id=call_id,
            source_message_id=message_id, config_snapshot={**(initial_snapshot or {}), 'working_directory': str(working_directory)},
            workspace_id=str(working_directory), workspace_version=0,
            planning_entry=planning_entry, admission_context=admission_context, model_settings=model_settings)
        # begin_run has committed: register before any fallible follow-up read.
        # The original outer dispatch tail can then hand off even a failed init.
        REGISTRY.register(path, self.token, job_id, message_id)
        self.arbitration = self.tracker.arbitration_for(self.token)
        self.fresh_after_recovery = self.tracker.is_fresh(self.token)

    @property
    def model_settings(self):
        """Return an independent view of the settings frozen for this execution."""
        data = self.token.model_settings_json
        return json.loads(data) if data is not None else None

    def _stop_requested(self):
        # Memory-only, including inside the native process resume guard.
        return self.cancelled.is_set() or (self.host_stopped is not None and self.host_stopped.is_set())

    def before_adapter(self, control=None):
        """Persist the one-way boundary before any worker/preflight action."""
        with self.lock:
            if self.arbitration is None:
                if control is not None:
                    raise ValueError('Controlled preflight requires a collaboration attempt')
                return  # Ordinary workbench execution keeps its existing contract.
            if self.adapter_blocked or self.done.is_set():
                raise StaleRun('Pre-adapter boundary is closed; no later adapter action')
            if self._stop_requested():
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
                # Preserve the trusted failure category separately from diagnostic text.
                self.session_review_required = True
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

        Legacy text permits duplicate announcements of the same ID. Structured
        entries and isolated work require a unique terminal sequence.
        """
        if (getattr(self, 'entry_output', None) is not None or (
                getattr(self, 'execution_policy', None) == 'corrected_text_v1'
                and adapter_id in ('codex', 'grok'))):
            from workbench.adapters.structured_output import read_terminal
            try:
                # Use original bytes. The compatibility text decoder replaces invalid UTF-8.
                terminal = read_terminal(self.result.stdout, adapter_id, structured=self.entry_output is not None)
            except (ValueError, RecursionError):
                observed = SessionValidation('invalid')
                terminal = None
            else:
                actual = terminal.session_id
                valid = self.selected_session_id in (None, actual)
                if self.entry_output is not None:
                    valid = valid and self.entry_output.capability.matches_model(terminal.model)
                observed = SessionValidation('verified' if valid else 'invalid', actual,
                                             normal_completion and valid, (actual,), terminal.model)
            with self.lock:
                self.native_terminal = terminal if observed.normal_completion else None
                return self._remember_session(observed)
        import json
        ids = set()
        grok_models = set()
        managed = getattr(self, 'member_grant', None) is not None
        invalid_member_id = False
        backend_error = False
        codex_error = False
        for line in output.splitlines():
            try:
                event = json.loads(line)
            except (ValueError, TypeError, RecursionError):
                continue
            if not isinstance(event, dict):
                continue
            codex_error = codex_error or event.get('type') == 'error'
            if event.get('type') in {'error', 'turn.failed'}:
                backend_error = True
            key = ('thread_id' if adapter_id == 'codex' and event.get('type') == 'thread.started'
                   else 'sessionId' if adapter_id == 'dsh' and event.get('type') == 'session'
                   else 'sessionId' if adapter_id == 'grok' and event.get('type') == 'end' else None)
            if key and isinstance(event.get(key), str) and event[key].strip():
                sid = event[key]
                if managed:
                    try:
                        sid.encode('utf-8')
                    except UnicodeEncodeError:
                        # An escaped lone surrogate cannot be saved in SQLite.
                        # Keep collecting other, representable observations.
                        invalid_member_id = True
                        continue
                    # Desktop Codex and Grok resume commands require an ASCII
                    # alphanumeric first character, unlike the legacy clients.
                    if adapter_id in ('codex', 'grok') and not (sid[0].isascii() and sid[0].isalnum()):
                        invalid_member_id = True
                ids.add(sid)
            if adapter_id == 'grok' and event.get('type') == 'end':
                usage = event.get('modelUsage')
                # A missing or ambiguous end event invalidates the observation.
                grok_models.add(next(iter(usage)) if isinstance(usage, dict) and len(usage) == 1 else None)
        if adapter_id == 'codex' and codex_error:
            backend_error = not _codex_error_turn_completed(output)
        if adapter_id == 'grok':
            from workbench.adapters.grok_adapter import parse_output
            try:
                _text, _sid, errors, _notes = parse_output(output)
                if isinstance(_sid, str) and _sid.strip():
                    ids.add(_sid)
                backend_error = backend_error or bool(errors)
            except RecursionError:
                backend_error = True
        with self.lock:
            expected = self.session_claim.expected_id if self.session_claim else self.selected_session_id
            actual = next(iter(ids)) if len(ids) == 1 else None
            status = ('invalid' if invalid_member_id or len(ids) > 1 or (actual and expected and actual != expected)
                      else 'verified' if actual else 'unverified')
            model = next(iter(grok_models)) if len(grok_models) == 1 else None
            observed = SessionValidation(status, actual, normal_completion and not backend_error,
                                         tuple(sorted(ids)), model)
            return self._remember_session(observed)

    def _remember_session(self, observed):
        self.legacy_validation = observed
        # Native legacy storage is not task-5 namespace/adoption verification.
        validation = (SessionValidation('unverified', observed.actual_id, observed.normal_completion,
                                        observed.observed_ids)
                      if self.session_claim is None and not self.fresh_after_recovery else observed)
        # A process can announce an ID that the adapter will reject. Keep the
        # observation, but do not publish any desktop binding before that check.
        if getattr(self, 'member_grant', None) is not None:
            self.member_observation = validation
            self.session_validation = replace(validation, normal_completion=False)
        else:
            self.session_validation = validation
        return validation

    def signal_cancel(self):
        """Memory and original handles only. Caller holds self.lock."""
        self.cancelled.set()
        if self.parallel_launch_gate:
            self.parallel_launch_gate.abort()
        if self.process is not None:
            self.process.cancel()

    def cancel(self):
        with self.lock:
            if self.done.is_set():
                return
            self.signal_cancel()
            # A caller must still stop on persistence failure; memory/process
            # cancellation has already been accepted before this write.
            self.tracker.request_cancel(self.token)

    @contextmanager
    def _resume_guard(self, permission):
        # Acquire room and project permissions before job arbitration. No
        # registry/runtime lock or process wait is allowed inside this scope.
        with permission():
            if self.arbitration:
                with self.tracker.resume_guard(self.token) as permit:
                    yield permit
            else:
                with self.effect_gate:
                    yield not self._stop_requested()

    def launch(self, command, *, snapshot, parallel_revalidate=None, private_output=False, **kwargs):
        managed = getattr(self, 'member_grant', None) is not None
        permission = getattr(self, 'member_resume_gate', None) if managed else nullcontext
        if managed and (not callable(permission) or 'resume_guard' in kwargs):
            raise ValueError('Managed member requires the current launch approval')
        gate = self.parallel_launch_gate
        if gate is not None:
            if parallel_revalidate is None:
                gate.abort()
                raise RuntimeError('R6 launch requires post-arrival policy verification')
            gate.wait(self._stop_requested, revalidate=parallel_revalidate)
        elif parallel_revalidate is not None:
            raise RuntimeError('R6 native launch group missing')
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
                if self.entry_output is not None:
                    snapshot = {**snapshot, **self.entry_output.evidence(command[0])}
                elif self.planning_entry:
                    snapshot = {**snapshot, 'entry_output_mode': 'text'}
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
            structured_entry=self.entry_output is not None or self.c02_hide_preview,
            event_emit=lambda text, source: self.tracker.record_progress(self.token, text, source=source))
        last_observation = 0

        def output(name, chunk):
            if not private_output:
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

        if managed or self.arbitration or 'resume_guard' not in kwargs:
            kwargs['resume_guard'] = lambda: self._resume_guard(permission)
        if self.arbitration:
            kwargs.update(stop_requested=lambda: self.tracker.stop_requested(self.token),
                          termination_guard=lambda: self.tracker.termination_guard(self.token))
        # Register the owner BEFORE creation; only original handles may be cleaned.
        # resume_succeeded is inside the common guard and takes no runtime lock.
        try:
            self.result = self.process.run(command, on_running=running, on_created=created,
                                           on_stage=stage, on_output=output, on_observation=observation,
                                           cancelled=self._stop_requested, **kwargs)
        finally:
            stream.finish()
        return self.result

    def finish(self, outcome):
        from workbench.execution.recovery import REGISTRY
        REGISTRY.finalizing(self.tracker.path, self.token)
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
                    session_claim=self.session_claim, session_validation=(self.legacy_validation
                        if self.session_selected and self.session_claim is None and not self.fresh_after_recovery else self.session_validation),
                    legacy_session=self.session_selected and self.session_claim is None,
                    member_events=getattr(self, 'member_verified_events', None),
                    **({'c02_usage': self.c02_usage} if getattr(self, 'c02_usage', None) else {}))
                with self.tracker._transaction() as db:
                    row = db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?', (self.token.run_id,)).fetchone()
                    if json.loads(row[0]).get('recovery_result', {}).get('dispatch_allowed') is False:
                        self.dispatch_error = 'Fresh backend identity was rejected; no continuation'
                self.released = evidence in {'not_started', 'confirmed'}
                return self.released
            finally:
                self.done.set()
