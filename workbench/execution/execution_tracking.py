"""Execution-domain data operations used by the workbench execution boundary.

The caller supplies an initialized database and instance identity. Exit evidence
is a caller assertion, NOT process verification. In particular, wait()/returncode
alone must never be translated into ``confirmed``. Real verification and startup
serialization belong to task 4B. Session finalization shares the run transaction.
"""
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import uuid
import time

from workbench.collaboration.attempt_identity import (
    attempt_for_call, bind_run, canonical, protected_attempt_run, record_evidence, validate_attempt)
from workbench.storage.database_schema import require_current
from workbench.execution.preflight_evidence import (
    ControlledPreflight, PRODUCER, append_fact, digest, now, receipt_identity)
from workbench.execution.execution_inspection import (InspectionQueryError, canonical_adapter,
                                  find_session_conflicts, session_owner_issue,
                                  unfinished_runs)
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.execution.stop_start_arbitration import (
    STARTUP_KEY, CollaborationStopped, JobArbitration, quarantine_abandoned, validate_source)

OBSERVATION_KEYS = {STARTUP_KEY, 'r6_timing', 'r7_progress', 'execution_identity', 'legacy_selection',
                    'recovery_result', 'session_observation', 'session_claim', 'model_requested',
                    'effort_requested', 'model_observed', 'member_tool_activity'}


def has_resume_timing(snapshot):
    timing = snapshot.get('r6_timing')
    observed = timing.get('resumed_after_ns') if isinstance(timing, dict) else None
    return type(observed) is int and observed >= 0


def _tool_activity(snapshot, exit_evidence, events):
    # Keep counts only. Missing evidence is not a measured zero, even on clean exit.
    unknown = dict(version=1, state='unknown')
    if exit_evidence != 'confirmed' or not has_resume_timing(snapshot):
        return unknown
    mode = snapshot.get('member_files_mode')
    if mode == 'none' and events is None:
        return dict(version=1, state='disabled')
    if mode not in ('read', 'write') or events is None:
        return unknown
    results = dict(read=0, created=0, edited=0, unchanged=0, refused=0)
    requests = dict(read_file=0, create_file=0, edit_file=0, invalid=0)
    for operation, status in events:
        if operation not in requests or status not in results:
            return unknown
        requests[operation] += 1
        results[status] += 1
    return dict(version=1, state='complete', calls=len(events), requests=requests, results=results)


class ModelSettingsUnavailable(ValueError):
    """No proven model selection. Never retry against the current preferences."""
    category = 'query_failed'
    reason_code = 'model_settings_unverified'

    message = '无法核实任务的模型设置，已停止派发。请核对设置后发起新任务。'

    def __init__(self):
        super().__init__(self.message)


def _job_model_settings(db, job_id, conversation_id):
    """Resolve the original entry inside admission, including after a restart."""
    from workbench.agents.model_settings import validate_snapshot

    entry = attempt_for_call(db, job_id, 'entry')
    if entry is None:
        # Direct service jobs have no Web entry. A Web job always reserves the
        # entry-<message> namespace, even if its original record was lost.
        if not job_id.startswith('entry-'):
            return None
        raise ModelSettingsUnavailable()
    source = db.execute("""SELECT 1 FROM workbench_messages m JOIN collab_calls c ON c.agent_id=m.sender_id
        WHERE c.job_id=? AND c.call_id='entry' AND c.role='entry' AND c.state='completed'
          AND m.id=? AND m.conversation_id=? AND m.sender_id=? AND m.recipient_id='user'
          AND m.status='completed'""", (job_id, entry['message_id'], conversation_id, entry['agent_id'])).fetchone()
    if source is None or entry['target_attempt'] != 1:
        raise ModelSettingsUnavailable()
    try:
        validate_attempt(db, job_id=job_id, call_id='entry', role='entry',
                         agent_id=entry['agent_id'], conversation_id=conversation_id,
                         message_id=entry['message_id'], planning_entry=True)
        run, startup = protected_attempt_run(db, entry)
        # Missing fields cannot by themselves prove a pre-settings job.
        settings = validate_snapshot(startup and startup.get('model_settings'))
    except (ValueError, TypeError, RecursionError) as error:
        raise ModelSettingsUnavailable() from error
    if (run['state'] != 'completed' or not run['exit_confirmed']
            or startup.get('model_settings_digest') != digest([job_id, run['run_id'], settings])):
        raise ModelSettingsUnavailable()
    return settings


class DomainBusy(RuntimeError):
    """An existing owner must not be replaced."""

    def __init__(self, message, *, reason_code='domain_occupied', records=()):
        super().__init__(message)
        self.reason_code = reason_code
        self.records = tuple(records)
        self.category = ('concurrent_rejection' if self.records and all(
            r.get('category') == 'concurrent_rejection' for r in self.records)
            else 'occupancy_blocked')


class StaleRun(RuntimeError):
    """The supplied run/instance/fence no longer owns the domain."""


class SessionReviewRequired(RuntimeError):
    """A retained binding/candidate needs explicit adoption or validation."""


@dataclass(frozen=True)
class SessionIdentity:
    adapter_id: str
    backend_scope: str
    config_fingerprint: str
    workspace_id: str
    workspace_version: int = 0

    def values(self):
        values = (self.adapter_id, self.backend_scope, self.config_fingerprint,
                  self.workspace_id, self.workspace_version)
        if any(not isinstance(v, str) or not v.strip() for v in values[:4]):
            raise ValueError('Verified session identity required')
        if type(self.workspace_version) is not int or self.workspace_version < 0:
            raise ValueError('Invalid workspace version')
        return values


@dataclass(frozen=True)
class SessionClaim:
    identity: SessionIdentity
    generation: int
    expected_id: str | None
    validation_only: bool = False


@dataclass(frozen=True)
class SessionValidation:
    status: str = 'unverified'
    actual_id: str | None = None
    normal_completion: bool = False
    observed_ids: tuple = ()
    model_observed: str | None = None

    def __post_init__(self):
        if self.status not in {'verified', 'invalid', 'unverified'}:
            raise ValueError('Invalid session validation status')


def invalidate_sessions(db, conversation_id):
    """Settings transaction helper. Retain IDs/candidates; never touch legacy tables."""
    if db.execute("SELECT 1 FROM execution_domains WHERE conversation_id=? AND state!='idle'",
                  (conversation_id,)).fetchone():
        raise DomainBusy('Cannot change workspace while an execution domain is occupied')
    db.execute("""UPDATE execution_sessions SET state='needs_validation',generation=generation+1,
        owner_run_id=NULL,instance_id=NULL WHERE conversation_id=?""", (conversation_id,))


@dataclass(frozen=True)
class RunToken:
    run_id: str
    instance_id: str
    fence: int
    # Carry the exact selection committed at admission without a second DB read.
    model_settings_json: str | None = field(default=None, compare=False, repr=False)


class ExecutionTracker:
    def __init__(self, path):
        self.path = Path(path).expanduser().resolve()
        self._arbitrators = {}

    @contextmanager
    def _transaction(self):
        # mode=rw deliberately refuses missing databases; initialization is explicit.
        with MigrationBarrier(self.path), closing(sqlite3.connect(
                self.path.as_uri() + '?mode=rw', uri=True, timeout=10)) as db:
            require_current(db)
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                db.execute('BEGIN IMMEDIATE')
                yield db

    def begin_run(self, **request):
        try:
            outcome = self._begin_run(**request)
            from workbench.execution.admission_retry import RefusalCandidate, seal_refusal
            if isinstance(outcome, RefusalCandidate):
                refusal = DomainBusy('Original live domain refused admission before business execution',
                                     reason_code='domain_occupied_active', records=[outcome.owner])
                refusal.admission_refusal = seal_refusal(self, outcome, request['admission_context'])
                raise refusal
            return outcome
        except Exception as error:
            # Admission failures are distinct from transport/protocol failures.
            # Record only against the exact unadmitted original; a duplicate
            # cannot attach a new failure to an already running/successful run.
            if request.get('source_kind') == 'collaboration':
                try:
                    with self._transaction() as db:
                        job, call = request.get('source_job_id'), request.get('source_call_id')
                        attempt = attempt_for_call(db, job, call)
                        if (attempt is not None and attempt['run_id'] is None
                                and attempt['message_id'] == request.get('source_message_id')
                                and attempt['agent_id'] == request.get('agent_id')
                                and attempt['conversation_id'] == request.get('conversation_id')):
                            record_evidence(db, job, call, stage='admission', source='execution_tracking',
                                            classification=type(error).__name__, reason=str(error))
                except Exception:
                    logging.exception('Could not record original attempt admission failure')
            raise

    def _begin_run(self, *, agent_id, conversation_id, instance_id, source_kind,
                  config_snapshot, source_job_id=None, source_call_id=None,
                  source_message_id=None, workspace_id=None, workspace_version=None,
                  planning_entry=False, admission_context=None, model_settings=None):
        """Create a pending run and reserve an idle domain in one transaction.

        config_snapshot must already be sanitized by the caller. This data layer
        neither resolves configuration nor reads credentials/environment variables.
        """
        for value in (agent_id, conversation_id, instance_id, source_kind):
            if not isinstance(value, str) or not value.strip():
                raise ValueError('Nonempty agent, conversation, instance and source required')
        if not isinstance(config_snapshot, dict) or OBSERVATION_KEYS.intersection(config_snapshot):
            raise ValueError('config_snapshot must be sanitized and cannot supply startup evidence')
        if type(planning_entry) is not bool or (planning_entry and source_kind != 'collaboration'):
            raise ValueError('Planning entry requires collaboration source')
        snapshot = dict(config_snapshot)
        gate = JobArbitration(self.path, source_job_id) if source_kind == 'collaboration' else None
        run_id = uuid.uuid4().hex
        with (gate.hold() if gate else nullcontext(False)) as abandoned:
            if abandoned:
                with self._transaction() as db:
                    gate.check_identity()
                    if planning_entry:
                        validate_source(db, job_id=source_job_id, call_id=source_call_id,
                            message_id=source_message_id, agent_id=agent_id,
                            conversation_id=conversation_id, planning_entry=True,
                            check_duplicate=False)
                    quarantine_abandoned(db, source_job_id,
                        entry_message_id=source_message_id if planning_entry else None)
                raise ValueError('Abandoned job arbitration; admission requires review')
            with self._transaction() as db:
                from workbench.execution.recovery import require_job_open
                require_job_open(db, source_job_id)
                if gate:
                    gate.check_identity()  # Migration protection is now held too.
                    attempt = validate_source(db, job_id=source_job_id, call_id=source_call_id,
                        message_id=source_message_id, agent_id=agent_id,
                        conversation_id=conversation_id, planning_entry=planning_entry)
                if gate and not planning_entry:
                    model_settings = _job_model_settings(db, source_job_id, conversation_id)
                elif model_settings is not None or planning_entry:
                    from workbench.agents.model_settings import defaults, validate_snapshot
                    try:
                        # Low-level callers without Web preferences follow the
                        # client defaults. Web sends require an explicit snapshot.
                        model_settings = validate_snapshot(defaults() if model_settings is None else model_settings)
                    except ValueError as error:
                        raise ModelSettingsUnavailable() from error
                if admission_context is not None:
                    configured = db.execute('SELECT working_directory FROM workbench_conversation_settings WHERE conversation_id=?',
                                            (conversation_id,)).fetchone()
                    if configured and configured[0] != admission_context.scope['raw']:
                        raise ValueError('Working directory changed after the local admission snapshot')
                if not gate:
                    associated = db.execute('SELECT 1 FROM collab_attempts WHERE message_id=?', (source_message_id,)).fetchone()
                    associated = associated or db.execute("SELECT 1 FROM execution_runs WHERE source_kind='collaboration' AND source_message_id=?", (source_message_id,)).fetchone()
                    associated = associated or db.execute('SELECT 1 FROM collaboration_entry_results WHERE message_id=?', (source_message_id,)).fetchone()
                    if source_job_id is not None or source_call_id is not None or associated:
                        raise ValueError('Collaboration source cannot be relabelled to bypass attempt admission')
                    if source_message_id is not None and db.execute('SELECT 1 FROM execution_runs WHERE source_message_id=?', (source_message_id,)).fetchone():
                        raise ValueError('Original message already admitted; no second execution')
                db.execute('INSERT OR IGNORE INTO execution_domains(agent_id,conversation_id) VALUES (?,?)',
                           (agent_id, conversation_id))
                domain = db.execute('SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                                    (agent_id, conversation_id)).fetchone()
                if domain['state'] != 'idle':
                    from workbench.execution.admission_retry import AdmissionContext, RefusalCandidate
                    if (gate and not planning_entry and attempt['role'] == 'collaborator'
                            and isinstance(admission_context, AdmissionContext)
                            and admission_context.epoch == instance_id == domain['instance_id']
                            and domain['state'] == 'running'
                            and admission_context.scope['path'] == os.path.normcase(str(workspace_id))):
                        from workbench.collaboration.attempt_identity import database_identity
                        return RefusalCandidate(dict(source_job_id=source_job_id, source_call_id=source_call_id,
                            source_message_id=source_message_id, agent_id=agent_id, conversation_id=conversation_id),
                            dict(attempt), dict(domain), database_identity(db))
                    raise DomainBusy('Execution domain is occupied; no takeover permitted',
                                     reason_code=('domain_occupied_active'
                                                  if domain['instance_id'] == instance_id
                                                  else 'domain_occupied_retained'),
                                     records=[dict(domain)])
                unfinished = unfinished_runs(db, agent_id, conversation_id)
                if unfinished:
                    raise DomainBusy('Unfinished run exists in an idle or inconsistent domain',
                                     reason_code='orphan_unfinished_run', records=unfinished)
                snapshot['execution_identity'] = dict(fence=domain['fence'] + 1, fresh=bool(domain['fresh_required']))
                if gate:
                    snapshot[STARTUP_KEY] = dict(version=1, planning_entry=planning_entry,
                        database_identity=list(gate.identity), job_id=source_job_id,
                        call_id=source_call_id, message_id=source_message_id, run_id=run_id,
                        instance_id=instance_id, fence=domain['fence'] + 1,
                        pid=None, created_filetime=None, resume='not_requested',
                        attempt_semantic_version=attempt['semantic_version'],
                        logical_task_key=attempt['logical_task_key'], target_attempt=attempt['target_attempt'],
                        adapter_boundary=dict(version=1, state='pending'))
                settings_json = None
                if model_settings is not None:
                    selection = model_settings['agents'][agent_id]
                    snapshot.update(model_requested=selection['model'], effort_requested=selection['effort'])
                    settings_json = canonical(model_settings)
                    if gate:
                        snapshot[STARTUP_KEY].update(model_settings=model_settings,
                            model_settings_digest=digest([source_job_id, run_id, model_settings]))
                encoded = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False)
                db.execute('''INSERT INTO execution_runs
                    (run_id,agent_id,conversation_id,source_kind,source_job_id,source_call_id,
                     source_message_id,instance_id,config_snapshot,workspace_id,workspace_version,state)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,'pending')''',
                    (run_id, agent_id, conversation_id, source_kind, source_job_id, source_call_id,
                     source_message_id, instance_id, encoded, workspace_id, workspace_version))
                if gate:
                    bind_run(db, source_job_id, source_call_id, source_message_id, run_id)
                changed = db.execute('''UPDATE execution_domains SET owner_run_id=?,instance_id=?,
                    fence=fence+1,state='reserved' WHERE agent_id=? AND conversation_id=?
                    AND state='idle' AND fence=?''',
                    (run_id, instance_id, agent_id, conversation_id, domain['fence'])).rowcount
                if changed != 1:
                    raise StaleRun('Domain reservation changed')
                if gate:
                    self._arbitrators[run_id] = gate
                return RunToken(run_id, instance_id, domain['fence'] + 1, settings_json)

    def _owned(self, db, token):
        if not isinstance(token, RunToken) or type(token.fence) is not int or token.fence < 1:
            raise StaleRun('Invalid run token')
        run = db.execute('SELECT * FROM execution_runs WHERE run_id=? AND instance_id=?',
                         (token.run_id, token.instance_id)).fetchone()
        if run is None:
            raise StaleRun('Unknown run or instance')
        gate = self._arbitrators.get(token.run_id)
        if gate is not None:
            gate.check_identity()  # Within the transaction's migration barrier.
        domain = db.execute('SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                            (run['agent_id'], run['conversation_id'])).fetchone()
        if (domain is None or domain['fence'] != token.fence or
                domain['owner_run_id'] != token.run_id or domain['instance_id'] != token.instance_id or
                domain['state'] not in {'reserved', 'running', 'quiescing'} or
                run['state'] not in {'pending', 'running', 'quiescing'}):
            raise StaleRun('Run no longer owns domain')
        return run, domain

    def _domain_state(self, db, token, previous, target):
        changed = db.execute('''UPDATE execution_domains SET state=?,
            owner_run_id=CASE WHEN ?='idle' THEN NULL ELSE owner_run_id END,
            instance_id=CASE WHEN ?='idle' THEN NULL ELSE instance_id END
            WHERE owner_run_id=? AND instance_id=? AND fence=? AND state=?''',
            (target, target, target, token.run_id, token.instance_id, token.fence, previous)).rowcount
        if changed != 1:
            raise StaleRun('Conditional domain update failed')

    def is_fresh(self, token):
        with self._transaction() as db:
            run, domain = self._owned(db, token)
            return bool(domain['fresh_required'])

    def mark_running(self, token):
        """Record startup; caller must serialize this with cancellation/Popen."""
        with self._transaction() as db:
            run, domain = self._owned(db, token)
            if run['cancel_requested']:
                raise CollaborationStopped('Cancellation requested; startup forbidden')
            if run['state'] == 'running' and domain['state'] == 'running':
                return False
            if run['state'] != 'pending' or domain['state'] != 'reserved':
                raise ValueError('Only a reserved pending run may start')
            db.execute("UPDATE execution_runs SET state='running' WHERE run_id=?", (token.run_id,))
            self._domain_state(db, token, 'reserved', 'running')
            return True

    def set_launch_snapshot(self, token, snapshot):
        """Freeze caller configuration, preserving tracker-owned startup evidence."""
        if not isinstance(snapshot, dict) or OBSERVATION_KEYS.intersection(snapshot):
            raise ValueError('Launch snapshot cannot supply startup evidence')
        with self._run_guard(token), self._transaction() as db:
            run, domain = self._owned(db, token)
            if run['state'] != 'pending' or domain['state'] != 'reserved':
                raise ValueError('Launch configuration is immutable after startup')
            if run['cancel_requested']:
                raise CollaborationStopped('Cancellation requested; startup forbidden')
            merged = dict(snapshot)
            previous = self._adapter_access(db, run, domain, token) or json.loads(run['config_snapshot'])
            for key in OBSERVATION_KEYS.intersection(previous):
                merged[key] = previous[key]
            db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                       (json.dumps(merged, ensure_ascii=False, sort_keys=True, allow_nan=False), token.run_id))

    def record_observation(self, token, kind, observed_ns):
        """Trusted native clock observations, independent of task success."""
        keys = dict(resumed_after='resumed_after_ns', alive='last_alive_ns',
                    exit_observed='exit_observed_ns')
        if kind not in keys or type(observed_ns) is not int or observed_ns < 0:
            raise ValueError('Native monotonic observation required')
        try:
            with self._run_guard(token), self._transaction() as db:
                run, _ = self._owned(db, token)
                snapshot = json.loads(run['config_snapshot'])
                timing = snapshot.setdefault('r6_timing', dict(clock='monotonic_ns'))
                key = keys[kind]
                if kind == 'resumed_after':
                    timing.setdefault(key, observed_ns)
                else:
                    timing[key] = max(observed_ns, timing.get(key, 0))
                if kind == 'exit_observed':
                    snapshot.setdefault('r7_progress', dict(events=[], next_seq=1, dropped=0))['closed'] = True
                self._write_startup(db, token, snapshot)
                return True
        except StaleRun:
            return False  # A terminal/superseded run never gains new observations.

    def record_progress(self, token, text, *, source=None):
        from workbench.execution.progress_stream import safe_preview
        text = safe_preview(text)
        lane = source.get('lane') if source is not None else None
        typed = source is not None and 'lane' in source
        if typed and (lane not in ('process', 'answer_preview') or source.get('display_mode') != 'replace'
                      or source.get('content_kind') not in (('summary', 'reasoning') if lane == 'process' else ('assistant_text',))):
            raise ValueError('Invalid process observation channel')
        if not text and not typed:
            return False
        try:
            with self._run_guard(token), self._transaction() as db:
                run, domain = self._owned(db, token)
                if run['state'] != 'running' or domain['state'] != 'running' or run['cancel_requested']:
                    return False
                if run['source_kind'] == 'collaboration':
                    call = db.execute('SELECT state FROM collab_calls WHERE job_id=? AND call_id=?',
                                      (run['source_job_id'], run['source_call_id'])).fetchone()
                    job = db.execute('SELECT stopped FROM collab_jobs WHERE job_id=?', (run['source_job_id'],)).fetchone()
                    if not call or call[0] != 'reserved' or not job or job[0]:
                        return False
                snapshot = json.loads(run['config_snapshot'])
                progress = snapshot.setdefault('r7_progress', dict(events=[], next_seq=1, dropped=0, closed=False))
                if progress.get('closed'):
                    return False
                event = dict(seq=progress['next_seq'], text=text, observed_ns=time.monotonic_ns())
                if source is not None:
                    event.update({key:source[key] for key in ('source_type','source_id','source_sha256','preview_truncated',
                                                            'lane','display_mode','content_kind') if key in source})
                if typed:
                    progress['format_version'] = 2
                    progress['events'] = [e for e in progress['events'] if e.get('lane') != lane]
                progress['events'].append(event)
                progress['next_seq'] += 1
                while len(progress['events']) > 24 or sum(len(e['text']) for e in progress['events']) > 16000:
                    progress['events'].pop(0)
                    progress['dropped'] += 1
                self._write_startup(db, token, snapshot)
                return True
        except StaleRun:
            return False

    def record_progress_visible(self, token, seq, alive_ns):
        """Paint acknowledgement followed by a real original-handle alive query.

        Observability only. This does not accept answers, results or authorization.
        """
        if type(seq) is not int or seq < 1 or type(alive_ns) is not int or alive_ns < 1:
            raise ValueError('Valid preview sequence and native observation required')
        try:
            with self._run_guard(token), self._transaction() as db:
                run, domain = self._owned(db, token)
                if run['cancel_requested'] or run['state'] != 'running' or domain['state'] != 'running':
                    return False
                snapshot = json.loads(run['config_snapshot'])
                progress = snapshot.get('r7_progress', {})
                if progress.get('closed') or not any(e['seq'] == seq for e in progress.get('events', [])):
                    return False
                receipt = dict(seq=seq, alive_ns=alive_ns)
                progress.setdefault('first_visible', receipt)
                progress['last_visible'] = receipt
                timing = snapshot.setdefault('r6_timing', dict(clock='monotonic_ns'))
                timing['last_alive_ns'] = max(alive_ns, timing.get('last_alive_ns', 0))
                self._write_startup(db, token, snapshot)
                return True
        except StaleRun:
            return False

    def arbitration_for(self, token):
        """Read identity before locking; every write/permission rechecks ownership."""
        if not isinstance(token, RunToken):
            raise StaleRun('Invalid run token')
        if token.run_id in self._arbitrators:
            return self._arbitrators[token.run_id]
        with self._transaction() as db:
            run = db.execute('SELECT source_kind,source_job_id FROM execution_runs WHERE run_id=? AND instance_id=?',
                             (token.run_id, token.instance_id)).fetchone()
            if run is None:
                raise StaleRun('Unknown run or instance')
        gate = JobArbitration(self.path, run['source_job_id']) if run['source_kind'] == 'collaboration' else None
        self._arbitrators[token.run_id] = gate
        return gate

    @contextmanager
    def _run_guard(self, token):
        gate = self.arbitration_for(token)
        with gate.hold() if gate else nullcontext(False) as abandoned:
            if abandoned:
                with self._transaction() as db:
                    gate.check_identity()
                    run = db.execute('SELECT source_job_id,source_call_id,source_message_id FROM execution_runs WHERE run_id=? AND instance_id=?',
                                     (token.run_id, token.instance_id)).fetchone()
                    if run is None:
                        raise StaleRun('Unknown run or instance')
                    quarantine_abandoned(db, run[0], entry_message_id=run[2] if run[1] == 'entry' else None)
            yield abandoned

    def termination_guard(self, token):
        # Only the short original-handle termination request uses this guard.
        # _run_guard persists an abandoned notification before it is consumed.
        return self._run_guard(token)

    def _startup(self, run, token):
        snapshot = json.loads(run['config_snapshot'])
        record = snapshot.get(STARTUP_KEY)
        gate = self._arbitrators[token.run_id]
        expected = dict(version=1, database_identity=list(gate.identity),
            job_id=run['source_job_id'], call_id=run['source_call_id'],
            message_id=run['source_message_id'], run_id=token.run_id,
            instance_id=token.instance_id, fence=token.fence)
        if (not isinstance(record, dict) or type(record.get('planning_entry')) is not bool
                or any(record.get(key) != value for key, value in expected.items())):
            raise StaleRun('Startup evidence identity mismatch or legacy run; review required')
        return snapshot, record

    @staticmethod
    def _write_startup(db, token, snapshot):
        db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                   (json.dumps(snapshot, ensure_ascii=False, sort_keys=True, allow_nan=False), token.run_id))

    def _adapter_original(self, db, run, domain, token, record):
        if run['cancel_requested']:
            raise CollaborationStopped('Cancellation requested before adapter entry')
        if (run['state'] != 'pending' or domain['state'] != 'reserved'
                or record.get('pid') is not None or record.get('resume') != 'not_requested'):
            raise StaleRun('Adapter boundary requires the original unstarted reservation')
        return self._current_attempt(db, run, token, record)

    @staticmethod
    def _current_attempt(db, run, token, record):
        attempt = validate_source(db, job_id=record['job_id'], call_id=record['call_id'],
            message_id=record['message_id'], agent_id=run['agent_id'],
            conversation_id=run['conversation_id'], planning_entry=record['planning_entry'],
            check_duplicate=False)
        if (attempt['run_id'] != token.run_id or
                record.get('attempt_semantic_version') != attempt['semantic_version'] or
                record.get('logical_task_key') != attempt['logical_task_key'] or
                record.get('target_attempt') != attempt['target_attempt']):
            raise StaleRun('Original attempt/run binding mismatch for guarded action')
        return attempt

    @contextmanager
    def collaboration_file_guard(self, token):
        # Same job mutex as the stop transaction. Finish the short database
        # transaction before touching a project file or replying to the client.
        with self._run_guard(token) as abandoned:
            with self._transaction() as db:
                run, domain = self._owned(db, token)
                if (abandoned or run['source_kind'] != 'collaboration' or run['cancel_requested']
                        or run['state'] != 'running' or domain['state'] != 'running'):
                    raise CollaborationStopped('Collaboration no longer active')
                _, record = self._startup(run, token)
                if record.get('resume') != 'succeeded':
                    raise StaleRun('Unconfirmed collaborator launch')
                self._current_attempt(db, run, token, record)
            yield

    def _adapter_access(self, db, run, domain, token):
        # Called at real adapter/session/configuration boundaries, under the job
        # guard and transaction. Direct tracker users consume pending as well.
        if run['source_kind'] != 'collaboration':
            return None
        snapshot, record = self._startup(run, token)
        boundary = record.get('adapter_boundary')
        if not isinstance(boundary, dict) or boundary.get('version') != 1:
            raise StaleRun('Adapter boundary unknown for legacy run; no inferred permission')
        if boundary.get('state') == 'entered':
            self._adapter_original(db, run, domain, token, record)
            return snapshot
        if boundary.get('state') != 'pending':
            raise StaleRun('Adapter boundary already blocked; no later adapter action')
        self._adapter_original(db, run, domain, token, record)
        record['adapter_boundary'] = dict(version=1, state='entered', producer=PRODUCER, decided_at=now())
        self._write_startup(db, token, snapshot)
        return snapshot

    def enter_adapter(self, token):
        with self._run_guard(token), self._transaction() as db:
            run, domain = self._owned(db, token)
            self._adapter_access(db, run, domain, token)

    def block_before_adapter(self, token, control, working_directory):
        """Collect outside arbitration, then seal original facts atomically.

        The control creates its own observation; callers cannot submit a clean
        dictionary or an arbitrary callback as trusted evidence.
        """
        if type(control) is not ControlledPreflight:
            raise TypeError('Exact internal controlled preflight required')

        def original(db):
            run, domain = self._owned(db, token)
            snapshot, record = self._startup(run, token)
            attempt = self._adapter_original(db, run, domain, token, record)
            if record.get('adapter_boundary') != dict(version=1, state='pending'):
                raise StaleRun('Adapter entry already decided or unknown; no positive evidence')
            if attempt['role'] != 'collaborator' or attempt['original_task_id'] is None:
                raise ValueError('Controlled preflight only supports an original collaborator task')
            if db.execute("SELECT 1 FROM execution_runs WHERE run_id!=? AND state IN ('pending','running','quiescing')",
                          (token.run_id,)).fetchone():
                raise ValueError('Controlled scope has another active execution; ownership is unknown')
            if (run['workspace_id'] != str(working_directory)
                    or snapshot.get('working_directory') != str(working_directory)):
                raise ValueError('Controlled scope differs from admitted execution workspace')
            return snapshot, record, attempt

        with self._run_guard(token), self._transaction() as db:
            _, record, attempt = original(db)
            identity = receipt_identity(attempt, record)
        resource = self._arbitrators[token.run_id].resource_descriptor()
        details = control.consume(self.path, working_directory, identity, resource)
        with self._run_guard(token), self._transaction() as db:
            snapshot, record, attempt = original(db)
            if receipt_identity(attempt, record) != identity:
                raise StaleRun('Original identity changed during pre-adapter observation')
            record['adapter_boundary'] = dict(version=1, state='blocked', producer=PRODUCER,
                decided_at=now(), identity=identity, receipt_sha256=digest(details))
            append_fact(db, attempt, details)
            self._write_startup(db, token, snapshot)

    def record_process(self, token, pid, created_filetime):
        if type(pid) is not int or pid <= 0 or type(created_filetime) is not int or created_filetime <= 0:
            raise ValueError('Original process PID and creation time required')
        with self._run_guard(token) as abandoned, self._transaction() as db:
            run, _ = self._owned(db, token)
            snapshot, record = self._startup(run, token)
            if record['pid'] is not None or record['resume'] != 'not_requested':
                raise ValueError('Original process identity is immutable')
            record.update(pid=pid, created_filetime=created_filetime)
            if abandoned:
                record['resume'] = 'blocked_abandoned'
                db.execute('UPDATE execution_runs SET cancel_requested=1 WHERE run_id=?', (token.run_id,))
            self._write_startup(db, token, snapshot)

    @contextmanager
    def resume_guard(self, token):
        """Commit intent, hold the common lock across OS resume and its receipt.

        No runtime/state/registry callback may acquire its lock inside this guard.
        An unresolved intent never grants permission for a second wake.
        """
        with self._run_guard(token) as abandoned:
            with self._transaction() as db:
                run, _ = self._owned(db, token)
                snapshot, record = self._startup(run, token)
                if record['resume'] != 'not_requested':
                    raise ValueError('Resume already decided or unknown; replay forbidden')
                if record['pid'] is None or record['created_filetime'] is None:
                    raise ValueError('Original process identity missing before resume')
                permitted = (not abandoned and not run['cancel_requested']
                             and record.get('adapter_boundary', {}).get('state') != 'blocked')
                if permitted:
                    try:
                        self._current_attempt(db, run, token, record)
                    except CollaborationStopped:
                        permitted = False
                record['resume'] = 'intent' if permitted else 'blocked_abandoned' if abandoned else 'blocked'
                if not permitted:
                    db.execute('UPDATE execution_runs SET cancel_requested=1 WHERE run_id=?', (token.run_id,))
                self._write_startup(db, token, snapshot)
            try:
                yield permitted
            finally:
                if permitted:
                    # If the system call or receipt failed, its effect is unknown.
                    # Never clear an intent or infer success from run.state.
                    with self._transaction() as db:
                        run, _ = self._owned(db, token)
                        snapshot, record = self._startup(run, token)
                        if record['resume'] == 'intent':
                            record['resume'] = 'unknown'
                            self._write_startup(db, token, snapshot)

    def record_resume_result(self, token, result):
        """Called by ManagedProcess while resume_guard is still held."""
        if result not in {'succeeded', 'skipped', 'failed'}:
            raise ValueError('Invalid actual resume result')
        gate = self._arbitrators[token.run_id]
        gate.require_held()
        with self._transaction() as db:
            run, _ = self._owned(db, token)
            snapshot, record = self._startup(run, token)
            if record['resume'] != 'intent':
                raise ValueError('Resume receipt requires the original pending intent')
            record['resume'] = result
            self._write_startup(db, token, snapshot)

    def stop_requested(self, token):
        # Read-only decision; actual resume permission always rereads under guard.
        with self._transaction() as db:
            run, _ = self._owned(db, token)
            if run['cancel_requested']:
                return True
            if run['source_kind'] != 'collaboration':
                return False
            message = db.execute('SELECT status FROM workbench_messages WHERE id=?',
                                 (run['source_message_id'],)).fetchone()
            job = db.execute('SELECT stopped FROM collab_jobs WHERE job_id=?',
                             (run['source_job_id'],)).fetchone()
            return message is None or message[0] == 'cancelled' or bool(job and job[0])

    def request_cancel(self, token):
        """Persist intent under startup arbitration; never claim completed exit."""
        with self._run_guard(token), self._transaction() as db:
            run, _ = self._owned(db, token)
            if run['cancel_requested']:
                return False
            db.execute('UPDATE execution_runs SET cancel_requested=1 WHERE run_id=?', (token.run_id,))
            return True

    def record_grok_diagnostic(self, token, summary):
        with self._transaction() as db:
            run, _ = self._owned(db, token)
            source_kind = 'collaboration' if summary.get('kind') == 'collaboration' else 'workbench'
            if run['agent_id'] != 'grok' or run['source_kind'] != source_kind:
                raise ValueError('Grok diagnostic source mismatch')
            snapshot = json.loads(run['config_snapshot'])
            snapshot['grok_diagnostic'] = summary
            db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                       (json.dumps(snapshot, ensure_ascii=False, allow_nan=False), token.run_id))

    def record_codex_backend(self, token, backend, source, *, process_evidence=None):
        with self._transaction() as db:
            run, _ = self._owned(db, token)
            snapshot = json.loads(run['config_snapshot'])
            snapshot.update(observed_backend=backend, backend_evidence_source=source)
            if process_evidence is not None:
                snapshot['backend_process_evidence'] = process_evidence
            db.execute('UPDATE execution_runs SET config_snapshot=? WHERE run_id=?',
                       (json.dumps(snapshot, ensure_ascii=False, allow_nan=False), token.run_id))

    def claim_session(self, token, identity, *, adoption=None, tools_disabled=False,
                      new_member_session=False, room_permissions=False):
        """Claim only after domain reservation. adoption is an explicit reviewed candidate.

        No CLI probing, timestamp selection or business-task replay occurs here.
        Review failures commit the merged evidence before reporting to the caller.
        """
        from workbench.execution.recovery import quarantined
        values = identity.values()
        review = None
        claim = None
        with self._run_guard(token), self._transaction() as db:
            run, domain = self._owned(db, token)
            if run['cancel_requested']:
                raise CollaborationStopped('Cancellation requested before session claim')
            if run['state'] != 'pending' or domain['state'] != 'reserved':
                raise StaleRun('Session claim requires an uncancelled reserved run')
            entered_snapshot = self._adapter_access(db, run, domain, token)
            db.execute('INSERT OR IGNORE INTO execution_sessions(agent_id,conversation_id) VALUES (?,?)',
                       (run['agent_id'], run['conversation_id']))
            session = db.execute('SELECT * FROM execution_sessions WHERE agent_id=? AND conversation_id=?',
                                 (run['agent_id'], run['conversation_id'])).fetchone()
            if session['owner_run_id'] == token.run_id:
                raise StaleRun('Session already claimed by this run')
            issue = session_owner_issue(session, run)
            if issue:
                raise DomainBusy('Session owner is retained; no takeover permitted',
                                 reason_code=issue['reason_code'], records=[issue])
            candidates = json.loads(session['legacy_candidates_json'])
            # The v2 migration snapshot is not current: 4B kept updating these tables.
            if run['agent_id'] == 'codex':
                rows = db.execute('SELECT codex_thread_id,updated_at FROM workbench_sessions WHERE conversation_id=?',
                                  (run['conversation_id'],))
                for sid, stamp in rows:
                    candidate = dict(source_table='workbench_sessions', original_agent_key='codex',
                                     conversation_id=run['conversation_id'], session_id=sid, updated_at=stamp)
                    if candidate not in candidates:
                        candidates.append(candidate)
            rows = db.execute('SELECT agent_id,session_id,updated_at FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id IN (?,?)',
                              (run['conversation_id'], run['agent_id'],
                               'deepseek-harness-headless' if run['agent_id']=='deepseek-harness'
                               else 'grok-headless' if run['agent_id']=='grok' else run['agent_id']))
            for key, sid, stamp in rows:
                candidate = dict(source_table='workbench_agent_sessions', original_agent_key=key,
                                 conversation_id=run['conversation_id'], session_id=sid, updated_at=stamp)
                if candidate not in candidates:
                    candidates.append(candidate)
            previous_identity = tuple(session[k] for k in ('adapter_id','backend_scope','config_fingerprint',
                                                          'workspace_id','workspace_version'))
            compatible = previous_identity == values
            expected = session['session_id']
            validation_only = False
            if domain['fresh_required']:
                expected, candidates = None, []
            if not domain['fresh_required'] and (session['state'] != 'ready' or not compatible):
                same_binding = (previous_identity[:2] == values[:2]
                                and previous_identity[3:] == values[3:])
                if (new_member_session is True or room_permissions is True and same_binding) and (
                        not compatible and adoption is None):
                    # Only the shared conversation was authorized. Keep former IDs
                    # in evidence below, but never pass one to another login.
                    from workbench.collaboration import member_scope
                    # Permission-only changes invalidate the native thread, while
                    # the accepted room history for this exact identity remains valid.
                    allowed = (member_scope.history_allowed_for_generation if room_permissions and same_binding
                               else member_scope.history_confirmed_for_generation)
                    if not allowed(db, run['conversation_id'], run['agent_id'], identity.backend_scope):
                        raise SessionReviewRequired('请先确认是否向本次账号发送共享历史。')
                    expected = None
                elif expected or candidates:
                    # Caller must supply the exact selected evidence and reviewed identity.
                    # An ID echo alone cannot establish ownership of a legacy session.
                    if (not adoption or adoption.get('candidate') not in candidates or
                            adoption.get('identity') != identity or
                            adoption.get('confirmed') is not True or not tools_disabled):
                        review = 'Session needs explicit candidate adoption and tool-disabled validation'
                    else:
                        expected = adoption['candidate'].get('session_id')
                        if not isinstance(expected, str) or not expected.strip():
                            review = 'Selected candidate has no valid session ID'
                        validation_only = True
                        candidate = adoption['candidate']
                        if (candidate.get('conversation_id', run['conversation_id']) != run['conversation_id'] or
                                any(candidate.get(k) is not None and candidate[k] != v
                                    for k, v in zip(('adapter_id','backend_scope','config_fingerprint',
                                                     'workspace_id','workspace_version'), values))):
                            review = 'Candidate provenance/namespace/workspace is incompatible'
                else:
                    expected = None
            # Only a usable selection is admitted. Existing review failures still
            # persist candidate evidence below, without claiming/launching a CLI.
            if expected and quarantined(db, identity.adapter_id, expected, identity.backend_scope):
                raise SessionReviewRequired('Selected backend session was isolated by recovery')
            if not review:
                self._check_session_available(db, run, identity.adapter_id, expected,
                                              backend_scope=identity.backend_scope)
            # Keep the formerly bound ID as evidence when identity changes.
            if session['session_id'] and (not compatible or session['state'] != 'ready'):
                bound = {k: session[k] for k in ('adapter_id','backend_scope','config_fingerprint',
                                                'workspace_id','workspace_version','session_id')}
                bound['source_table'] = 'execution_sessions'
                bound['conversation_id'] = run['conversation_id']
                if bound not in candidates:
                    candidates.append(bound)
            encoded = json.dumps(candidates, ensure_ascii=False, sort_keys=True)
            if review:
                db.execute("""UPDATE execution_sessions SET state='needs_validation',
                    legacy_candidates_json=?,generation=generation+? WHERE agent_id=? AND conversation_id=?""",
                    (encoded, int(session['state'] == 'ready'), run['agent_id'], run['conversation_id']))
            else:
                generation = session['generation'] + 1
                changed = db.execute("""UPDATE execution_sessions SET adapter_id=?,backend_scope=?,config_fingerprint=?,
                    workspace_id=?,workspace_version=?,session_id=?,generation=?,owner_run_id=?,instance_id=?,
                    state='needs_validation',legacy_candidates_json=? WHERE agent_id=? AND conversation_id=?
                    AND generation=?""", (*values, expected, generation, token.run_id, token.instance_id,
                    encoded, run['agent_id'], run['conversation_id'], session['generation'])).rowcount
                if changed != 1:
                    raise StaleRun('Session claim generation changed')
                db.execute('UPDATE execution_runs SET workspace_id=?,workspace_version=? WHERE run_id=?',
                           (identity.workspace_id, identity.workspace_version, token.run_id))
                snapshot = entered_snapshot or json.loads(run['config_snapshot'])
                snapshot['session_claim'] = dict(zip(('adapter_id','backend_scope','config_fingerprint','workspace_id','workspace_version'), values))
                snapshot['session_claim'].update(expected_id=expected, generation=generation)
                self._write_startup(db, token, snapshot)
                claim = SessionClaim(identity, generation, expected, validation_only)
        if review:
            raise SessionReviewRequired(review)
        return claim

    @staticmethod
    def _check_session_available(db, run, adapter_id, session_id, *, backend_scope=None):
        conflicts = find_session_conflicts(db, agent_id=run['agent_id'],
            conversation_id=run['conversation_id'], adapter_id=adapter_id,
            session_id=session_id, backend_scope=backend_scope,
            current_run_id=run['run_id'], current_instance_id=run['instance_id'])
        if conflicts:
            raise DomainBusy('Selected session has an associated execution owner',
                             reason_code='shared_session_occupied', records=conflicts)

    def select_legacy_session(self, token, adapter_id, legacy_key=None, *, fresh=False):
        """Select a fixed legacy ID under the admission write transaction.

        No unified claim is created. Visible binding/domain associations cover
        fixed legacy IDs only; they do not establish historical writer identity.
        """
        adapter_id = canonical_adapter(adapter_id)
        if type(fresh) is not bool:
            raise ValueError('Fresh selection must be boolean')
        if adapter_id not in {'codex', 'dsh', 'grok'}:
            raise ValueError('Unsupported legacy session adapter')
        if adapter_id == 'dsh':
            legacy_key = legacy_key or 'deepseek-harness-headless'
            if legacy_key not in {'deepseek-harness', 'deepseek-harness-headless', 'dsh'}:
                raise ValueError('Invalid DSH legacy session key')
        elif adapter_id == 'grok':
            legacy_key = legacy_key or 'grok-headless'
            if legacy_key not in {'grok', 'grok-headless'}:
                raise ValueError('Invalid Grok legacy session key')
        elif legacy_key not in {None, 'codex'}:
            raise ValueError('Invalid Codex legacy session key')
        with self._run_guard(token), self._transaction() as db:
            run, domain = self._owned(db, token)
            if run['cancel_requested']:
                raise CollaborationStopped('Cancellation requested before session selection')
            if run['state'] != 'pending' or domain['state'] != 'reserved':
                raise StaleRun('Session selection requires an uncancelled reserved run')
            entered_snapshot = self._adapter_access(db, run, domain, token)
            if canonical_adapter(run['agent_id']) != adapter_id:
                raise ValueError('Legacy adapter does not match execution agent')
            session = db.execute('SELECT * FROM execution_sessions WHERE agent_id=? AND conversation_id=?',
                                 (run['agent_id'], run['conversation_id'])).fetchone()
            issue = session_owner_issue(session, run)
            if issue:
                raise DomainBusy('Session owner is retained; no takeover permitted',
                                 reason_code=issue['reason_code'], records=[issue])
            if session is not None and session['owner_run_id'] == token.run_id:
                raise StaleRun('Unified session already claimed; legacy selection forbidden')
            from workbench.execution.recovery import quarantined
            from workbench.execution.recovery import legacy_binding_snapshot
            selection = dict(adapter=adapter_id, key=legacy_key, persist_binding=not fresh, generation=session['generation'] if session else None,
                **legacy_binding_snapshot(db, adapter_id, run['conversation_id']))
            snapshot = entered_snapshot or json.loads(run['config_snapshot'])
            snapshot['legacy_selection'] = selection
            self._write_startup(db, token, snapshot)
            if fresh or domain['fresh_required']:
                # Do not resume or replace the ordinary native thread. Retained
                # session/domain conflicts above still block; no adoption/reset.
                self._check_session_available(db, run, adapter_id, None)
                return None
            if adapter_id == 'codex':
                row = db.execute('SELECT codex_thread_id FROM workbench_sessions WHERE conversation_id=?',
                                 (run['conversation_id'],)).fetchone()
            else:
                row = db.execute('SELECT session_id FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id=?',
                                 (run['conversation_id'], legacy_key)).fetchone()
            selected = row[0] if row is not None else None
            if row is not None and (not isinstance(selected, str) or not selected.strip()):
                raise InspectionQueryError('Invalid legacy session binding')
            if selected and quarantined(db, adapter_id, selected):
                raise SessionReviewRequired('Selected legacy session was isolated by recovery')
            self._check_session_available(db, run, adapter_id, selected)
            return selected

    def _finish_session(self, db, token, run, claim, validation, evidence, outcome):
        session = db.execute('SELECT * FROM execution_sessions WHERE agent_id=? AND conversation_id=?',
                             (run['agent_id'], run['conversation_id'])).fetchone()
        keys = ('adapter_id','backend_scope','config_fingerprint','workspace_id','workspace_version')
        if (session is None or session['generation'] != claim.generation or
                session['owner_run_id'] != token.run_id or session['instance_id'] != token.instance_id or
                tuple(session[k] for k in keys) != claim.identity.values() or
                session['session_id'] != claim.expected_id):
            raise StaleRun('Session ownership/generation/identity changed; finalization rolled back')
        if (run['workspace_id'], run['workspace_version']) != (claim.identity.workspace_id, claim.identity.workspace_version):
            raise StaleRun('Run workspace identity changed')
        from workbench.execution.recovery import quarantined
        actual = validation.actual_id
        if actual and quarantined(db, claim.identity.adapter_id, actual, claim.identity.backend_scope):
            raise SessionReviewRequired('Observed backend session is isolated')
        if actual is not None and (not isinstance(actual, str) or not actual.strip()):
            raise ValueError('Invalid actual session ID')
        matched = bool(actual) and (claim.expected_id is None or actual == claim.expected_id)
        ready = (validation.status == 'verified' and matched and validation.normal_completion and
                 evidence == 'confirmed' and not run['cancel_requested'] and outcome != 'cancelled')
        candidates = json.loads(session['legacy_candidates_json'])
        if not ready:
            observed = set(validation.observed_ids)
            if actual:
                observed.add(actual)
            for sid in sorted(observed):
                if not isinstance(sid, str) or not sid.strip():
                    raise ValueError('Invalid observed session ID')
                candidate = dict(source_table='execution_result', session_id=sid,
                                 run_id=token.run_id, backend_scope=claim.identity.backend_scope,
                                 adapter_id=claim.identity.adapter_id, workspace_id=claim.identity.workspace_id,
                                 workspace_version=claim.identity.workspace_version,
                                 config_fingerprint=claim.identity.config_fingerprint,
                                 conversation_id=run['conversation_id'])
                if candidate not in candidates:
                    candidates.append(candidate)
        # A mismatch must never replace the expected binding. Unknown exits retain claim ownership.
        sid = actual if ready else session['session_id']
        db.execute("""UPDATE execution_sessions SET session_id=?,state=?,legacy_candidates_json=?,
            owner_run_id=?,instance_id=? WHERE agent_id=? AND conversation_id=? AND generation=?
            AND owner_run_id=? AND instance_id=?""", (sid, 'ready' if ready else 'needs_validation',
            json.dumps(candidates, ensure_ascii=False, sort_keys=True),
            token.run_id if evidence == 'unknown' else None,
            token.instance_id if evidence == 'unknown' else None,
            run['agent_id'], run['conversation_id'], claim.generation, token.run_id, token.instance_id))

    def finish_run(self, token, *, outcome, exit_evidence='unknown', session_claim=None,
                   session_validation=None, legacy_session=False, c02_usage=None, member_events=None):
        """Finish or retain ownership. Evidence: not_started / confirmed / unknown.

        not_started asserts no process was ever created (only pending/reserved).
        confirmed asserts the ENTIRE execution has exited, verified externally.
        unknown always retains ownership, even when the direct child has exited.
        Terminal duplicates are no-ops only while their fence is still current.
        """
        if outcome not in {'completed', 'failed', 'cancelled'}:
            raise ValueError('Invalid outcome')
        if exit_evidence not in {'not_started', 'confirmed', 'unknown'}:
            raise ValueError('Invalid exit evidence')
        with self._run_guard(token), self._transaction() as db:
            # Check identity/fence even for a duplicate; never affect a newer owner.
            if isinstance(token, RunToken) and type(token.fence) is int:
                previous = db.execute('''SELECT r.state,r.cancel_requested,d.fence,d.state AS domain_state
                    FROM execution_runs r JOIN execution_domains d
                    ON r.agent_id=d.agent_id AND r.conversation_id=d.conversation_id
                    WHERE r.run_id=? AND r.instance_id=?''', (token.run_id, token.instance_id)).fetchone()
                if (previous and previous['state'] in {'completed', 'failed', 'cancelled'}
                        and previous['fence'] == token.fence and previous['domain_state'] == 'idle'):
                    effective = 'cancelled' if previous['cancel_requested'] else outcome
                    if previous['state'] != effective:
                        raise ValueError('Terminal outcome cannot be overwritten')
                    return False
            run, domain = self._owned(db, token)
            if exit_evidence == 'not_started' and (
                    run['state'] != 'pending' or domain['state'] != 'reserved' or outcome == 'completed'):
                raise ValueError('not_started requires a pending failed/cancelled run')
            from workbench.execution.recovery import check_new_identity, RecoveryConflict
            validation = session_validation or SessionValidation()
            fresh = bool(domain['fresh_required'])
            identity_rejected = False
            rejection_reason = None
            snapshot = json.loads(run['config_snapshot'])
            if snapshot.get('c02_policy') and isinstance(c02_usage, dict):
                snapshot['c02_usage'] = {k: c02_usage[k] for k in ('inputTokens', 'outputTokens', 'totalTokens',
                    'cacheReadTokens', 'cacheWriteTokens', 'reasoningTokens')
                    if type(c02_usage.get(k)) is int and 0 <= c02_usage[k] <= 2**63 - 1}
            if session_claim is not None or legacy_session or validation.observed_ids:
                snapshot['session_observation'] = dict(observed_ids=list(validation.observed_ids), actual_id=validation.actual_id, status=validation.status)
                self._write_startup(db, token, snapshot)
            if fresh:
                try:
                    if validation.status != 'verified':
                        raise RecoveryConflict('Fresh backend identity was not verified')
                    check_new_identity(db, dict(run), canonical_adapter(run['agent_id']), validation.actual_id,
                        session_claim.identity.backend_scope if session_claim else None)
                except RecoveryConflict as error:
                    identity_rejected = True
                    rejection_reason = str(error)
                if rejection_reason is None and (exit_evidence != 'confirmed' or outcome != 'completed'
                        or not validation.normal_completion or run['cancel_requested']):
                    rejection_reason = 'Fresh backend result did not complete normally'
                if rejection_reason is not None:
                    snapshot['recovery_result'] = dict(version=1, identity_rejected=identity_rejected,
                        dispatch_allowed=False, reason=rejection_reason)
                    self._write_startup(db, token, snapshot)
                    outcome = 'cancelled' if run['cancel_requested'] else 'failed'
                    db.execute("""UPDATE workbench_messages SET status=CASE WHEN ? THEN 'cancelled' ELSE 'failed' END WHERE id=? AND conversation_id=?
                        AND sender_id=? AND recipient_id='user' AND status IN ('pending','completed')""",
                        (run['cancel_requested'],run['source_message_id'],run['conversation_id'],run['agent_id']))
            if run['source_kind'] == 'collaboration':
                current_run = dict(run, config_snapshot=json.dumps(snapshot, ensure_ascii=False))
                snapshot, record = self._startup(current_run, token)
                if exit_evidence == 'not_started' and record['pid'] is not None:
                    raise ValueError('Created process cannot be reported as not_started')
                record.update(exit_evidence=exit_evidence,
                              outcome='cancelled' if run['cancel_requested'] else outcome)
                self._write_startup(db, token, snapshot)
            snapshot = json.loads(db.execute('SELECT config_snapshot FROM execution_runs WHERE run_id=?',
                                            (token.run_id,)).fetchone()[0])
            if run['source_kind'] == 'workbench' and snapshot.get('member_role') == 'ordinary':
                snapshot['member_tool_activity'] = _tool_activity(snapshot, exit_evidence, member_events)
            snapshot.setdefault('execution_identity', {})['exit_evidence'] = exit_evidence
            snapshot['execution_identity']['outcome'] = 'cancelled' if run['cancel_requested'] else outcome
            if (run['agent_id'] == 'grok' and outcome == 'completed' and exit_evidence == 'confirmed'
                    and not run['cancel_requested'] and not identity_rejected
                    and validation.status == 'verified' and validation.normal_completion
                    and isinstance(validation.model_observed, str)
                    and re.fullmatch(r'grok-[0-9]+\.[0-9]+(?:-build(?:-fast)?)?', validation.model_observed)):
                snapshot['model_observed'] = validation.model_observed
            self._write_startup(db, token, snapshot)
            if 'r7_progress' in snapshot:
                snapshot['r7_progress']['closed'] = True
                self._write_startup(db, token, snapshot)
            if legacy_session and not identity_rejected:
                selection = snapshot.get('legacy_selection')
                if not isinstance(selection, dict):
                    raise StaleRun('Original legacy selection is missing')
                from workbench.execution.recovery import legacy_binding_snapshot
                current = legacy_binding_snapshot(db, selection['adapter'], run['conversation_id'])
                current_bindings, current_codex = current['binding'], current['codex']
                session = db.execute('SELECT generation FROM execution_sessions WHERE agent_id=? AND conversation_id=?', (run['agent_id'],run['conversation_id'])).fetchone()
                if (selection['binding'] != current_bindings or selection['codex'] != current_codex
                        or selection['generation'] != (session[0] if session else None)):
                    raise StaleRun('Legacy selection changed before finalization')
                if selection.get('persist_binding', True) and validation.status == 'verified' and validation.normal_completion and exit_evidence == 'confirmed' and not run['cancel_requested'] and outcome == 'completed':
                    from workbench.execution.recovery import quarantined
                    if quarantined(db, selection['adapter'], validation.actual_id):
                        raise SessionReviewRequired('Observed legacy session is isolated')
                    if fresh:
                        check_new_identity(db, dict(run), selection['adapter'], validation.actual_id)
                    if selection['adapter'] == 'codex':
                        db.execute('''INSERT INTO workbench_sessions
                            (conversation_id,codex_thread_id,updated_at) VALUES (?,?,?)
                            ON CONFLICT(conversation_id) DO UPDATE SET
                            codex_thread_id=excluded.codex_thread_id,updated_at=excluded.updated_at''',
                            (run['conversation_id'],validation.actual_id,now()))
                    else:
                        db.execute('''INSERT INTO workbench_agent_sessions
                            (conversation_id,agent_id,session_id,updated_at) VALUES (?,?,?,?)
                            ON CONFLICT(conversation_id,agent_id) DO UPDATE SET
                            session_id=excluded.session_id,updated_at=excluded.updated_at''',
                            (run['conversation_id'],selection['key'],validation.actual_id,now()))
            if session_claim is not None:
                effective_validation = SessionValidation() if identity_rejected else (
                    SessionValidation(validation.status, validation.actual_id, False, validation.observed_ids)
                    if fresh and outcome != 'completed' else validation)
                self._finish_session(db, token, run, session_claim,
                                     effective_validation, exit_evidence, outcome)
            persistent_session = session_claim is not None or (legacy_session and snapshot['legacy_selection'].get('persist_binding', True))
            if fresh and persistent_session and not identity_rejected and exit_evidence == 'confirmed' and validation.status == 'verified' and validation.normal_completion and not run['cancel_requested'] and outcome == 'completed':
                db.execute('UPDATE execution_domains SET fresh_required=0 WHERE owner_run_id=? AND instance_id=? AND fence=?', (token.run_id,token.instance_id,token.fence))
            state = ('quiescing' if exit_evidence == 'unknown' else
                     'cancelled' if run['cancel_requested'] else outcome)
            db.execute('UPDATE execution_runs SET state=?,exit_confirmed=? WHERE run_id=?',
                       (state, int(exit_evidence == 'confirmed'), token.run_id))
            self._domain_state(db, token, domain['state'], 'quiescing' if state == 'quiescing' else 'idle')
            if (fresh and run['source_kind'] == 'workbench' and state == 'completed' and not identity_rejected
                    and exit_evidence == 'confirmed' and validation.status == 'verified' and validation.normal_completion):
                db.execute("""UPDATE workbench_messages SET status='completed' WHERE id=? AND conversation_id=?
                    AND sender_id=? AND recipient_id='user' AND status='pending'""",
                    (run['source_message_id'],run['conversation_id'],run['agent_id']))
            attempt = attempt_for_call(db, run['source_job_id'], run['source_call_id']) if run['source_kind'] == 'collaboration' else None
            if attempt is not None and attempt['run_id'] == token.run_id:
                record_evidence(db, run['source_job_id'], run['source_call_id'],
                    stage='exit:' + exit_evidence, source='execution_tracking',
                    classification=state, reason='Managed execution exit evidence: ' + exit_evidence)
            return True
