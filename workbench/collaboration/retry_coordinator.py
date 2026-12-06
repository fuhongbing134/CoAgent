"""A3 bounded retry *reservation* against verified, pre-adapter failures.

An explicit trusted caller may schedule and claim another attempt on schema-3
records.  The coordinator NEVER launches an adapter or replays a claimed run.
The automatic production wake/transport switch remains disabled until its
independent review and Windows integration acceptance.

The immutable evidence table is an event log: a schedule is a new event on the
failed attempt; a claim is another event in the same transaction as the next
attempt/call/budget.  No mutable queue table or migration is required.
"""
import json
import threading
import uuid
import weakref
import time

from workbench.collaboration.attempt_identity import (
    RETRY_DISPATCH_STAGE, attempt_for_call, canonical, current_attempt, database_identity,
    material_snapshot, require_job_identity,
)
from workbench.execution.preflight_evidence import (
    FACT_STAGE, QUALIFICATION_STAGE, capture_manifest, evaluate_u2, now,
)

SCHEDULE_STAGE = 'retry_schedule:v1'
CLAIM_STAGE = 'retry_claim:v1'
DISPOSITION_STAGE = 'retry_dispatch_disposition:v1'
POLICY_VERSION = 1
BACKOFF_MS = {1: 1000, 2: 2000}


class _RetryDispatchPermit:
    """Opaque, nonserializable one-shot permission held only by this process."""
    __slots__ = ('job_id', 'call_id', 'target_attempt', 'database_identity', '__weakref__')

    def __init__(self, job_id, call_id, target_attempt, identity):
        self.job_id, self.call_id, self.target_attempt = job_id, call_id, target_attempt
        self.database_identity = identity


class _RetryConsumption(_RetryDispatchPermit):
    """Local proof that this message transaction spent the original bearer."""


class RetryDispatchFailure(RuntimeError):
    """A dispatch registration failure already settled on the original ledger."""


class RetryDispatchRejected(ValueError):
    """This invocation has no retry authority; do not settle the rightful call."""


_PERMIT_LOCK = threading.Lock()
_PERMITS = weakref.WeakSet()
_CONSUMPTIONS = weakref.WeakSet()


def consume_dispatch_permit(db, permit, *, job_id, call_id, target_attempt):
    """Consume exactly once during the original dispatch-message transaction.

    A database start-intent by itself is not a replay permit. If the process
    crashes between start-intent and message, its weak in-process permit dies.
    A new process cannot recreate it because the start-intent is immutable.
    """
    with _PERMIT_LOCK:
        if (not isinstance(permit, _RetryDispatchPermit) or permit not in _PERMITS
                or permit.database_identity != database_identity(db)
                or (permit.job_id, permit.call_id, permit.target_attempt) !=
                   (job_id, call_id, target_attempt)):
            return None
        _PERMITS.discard(permit)
        receipt = _RetryConsumption(job_id, call_id, target_attempt, permit.database_identity)
        _CONSUMPTIONS.add(receipt)
        return receipt


def _unadmitted_ledger(db, attempt):
    job_id, call_id = attempt['job_id'], attempt['call_id']
    call = _row(db, 'SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id, call_id))
    task = _row(db, 'SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?',
                (job_id, attempt['original_task_id']))
    life = _row(db, 'SELECT phase FROM collab_lifecycle WHERE job_id=?', (job_id,))
    job = _row(db, 'SELECT stopped FROM collab_jobs WHERE job_id=?', (job_id,))
    if (call is None or call['state'] != 'reserved' or call['role'] != 'collaborator'
            or call['agent_id'] != attempt['agent_id'] or task is None or task['state'] != 'running'
            or task['agent_id'] != attempt['agent_id'] or task['instruction'] != attempt['instruction']
            or job is None or job['stopped'] or life is None or life['phase'] != 'working'):
        return False
    if attempt['message_id'] is not None:
        message = _row(db, 'SELECT conversation_id,sender_id,recipient_id,status FROM workbench_messages WHERE id=?',
                       (attempt['message_id'],))
        if (message is None or (message['conversation_id'], message['sender_id'], message['recipient_id'], message['status'])
                != (attempt['conversation_id'], attempt['agent_id'], 'user', 'pending')):
            return False
    return True


def _dispose_dispatch(db, job_id, call_id, classification, reason, *, expected_attempt=None):
    """Settle only an unadmitted current retry; never infer process exit."""
    from workbench.execution.recovery import require_job_open
    require_job_open(db, job_id)
    require_job_identity(db, job_id)
    attempt = attempt_for_call(db, job_id, call_id)
    if (attempt is None or attempt['role'] != 'collaborator'
            or attempt['target_attempt'] not in (2, 3) or not current_attempt(db, attempt)
            or (expected_attempt is not None and attempt['target_attempt'] != expected_attempt)
            or attempt['run_id'] is not None):
        return None
    prior = _evidence(db, attempt, DISPOSITION_STAGE)
    if prior is not None:
        return prior['reason']
    intent = _evidence(db, attempt, RETRY_DISPATCH_STAGE)
    try:
        details = json.loads(intent['details_json']) if intent else {}
    except (ValueError, TypeError):
        return None
    if (intent is None or intent['source'] != 'retry_coordinator.v1'
            or intent['classification'] != 'start_committed'
            or any(details.get(key) != attempt[key] for key in
                   ('job_id', 'call_id', 'target_attempt', 'original_task_id'))):
        return None
    if not _unadmitted_ledger(db, attempt):
        return None
    reason = ('Retry dispatch registration unresolved; original attempt and budget retained. '
              'Execution outcome, exit and side effects are unknown. No replay or rollback. ' + reason)[:4000]
    db.execute('''INSERT INTO collab_attempt_evidence
        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
        VALUES (?,?,?,?,?,?,?,?,?)''', (job_id, attempt['logical_task_key'], attempt['target_attempt'],
        DISPOSITION_STAGE, 'retry_coordinator.v1', classification, reason, now(), canonical(dict(
            job_id=job_id, call_id=call_id, original_task_id=attempt['original_task_id'],
            target_attempt=attempt['target_attempt'], message_id=attempt['message_id'],
            run_id=None, exit_evidence='unknown', file_changes='unknown', external_effects='unknown',
            replay_permitted=False, rollback=False))))
    db.execute("UPDATE collab_calls SET state='failed',text=? WHERE job_id=? AND call_id=?", (reason, job_id, call_id))
    db.execute("UPDATE collab_tasks SET state='failed',result=? WHERE job_id=? AND task_id=?",
               (reason, job_id, attempt['original_task_id']))
    if attempt['message_id'] is not None:
        db.execute("UPDATE workbench_messages SET status='failed',content=content || ? WHERE id=? AND status='pending'",
                   ('\n\n' + reason, attempt['message_id']))
    db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=?", (reason, job_id))
    return reason


def retire_dispatch_failure(store, job_id, call_id, consumption, reason):
    """Persist failure only for this transaction's genuine, already-spent permit."""
    with store.job_transaction(job_id) as db:
        with _PERMIT_LOCK:
            if (not isinstance(consumption, _RetryConsumption) or consumption not in _CONSUMPTIONS
                    or consumption.database_identity != database_identity(db)
                    or (consumption.job_id, consumption.call_id) != (job_id, call_id)):
                return None
        return _dispose_dispatch(db, job_id, call_id, 'registration_failed', reason,
                                 expected_attempt=consumption.target_attempt)


def _row(db, sql, values):
    cursor = db.execute(sql, values)
    row = cursor.fetchone()
    return dict(zip((col[0] for col in cursor.description), row)) if row else None


def _evidence(db, attempt, stage):
    return _row(db, '''SELECT * FROM collab_attempt_evidence WHERE
        job_id=? AND logical_task_key=? AND target_attempt=? AND stage=?''',
        (attempt['job_id'], attempt['logical_task_key'], attempt['target_attempt'], stage))


def _positive_receipt(db, attempt):
    qualification = _evidence(db, attempt, QUALIFICATION_STAGE)
    fact = _evidence(db, attempt, FACT_STAGE)
    if qualification is None or fact is None or qualification['classification'] != 'eligible_at_reception':
        return None
    try:
        q = json.loads(qualification['details_json'])
        f = json.loads(fact['details_json'])
    except (ValueError, TypeError):
        return None
    if (q.get('eligible') is not True or q.get('injected') is not True
            or q.get('job_id') != attempt['job_id'] or q.get('call_id') != attempt['call_id']
            or q.get('target_attempt') != attempt['target_attempt']
            or f.get('classification') != 'controlled_resource_unavailable_v1'
            or f.get('file_changes') != 'absent' or f.get('external_effects') != 'absent'):
        return None
    scope = f.get('scope')
    if (not isinstance(scope, dict) or scope.get('ownership') != 'new_internal_single_use_fixture'
            or not isinstance(f.get('file_evidence'), dict)):
        return None
    return f


def _scope_still_clean(fact):
    """Validate current controlled workspace before returning a claim permit.

    This intentionally cannot establish arbitrary CLI/external-effects safety.
    A runtime rescan is only meaningful for an internally allocated private
    fixture; it is not a replacement for per-adapter attestation.
    """
    scope, files = fact['scope'], fact['file_evidence']
    try:
        from pathlib import Path
        from workbench.execution.preflight_evidence import _identity
        root = Path(scope['root'])
        workspace = Path(scope['working_directory'])
        managed = Path(scope['managed_directory'])
        database = Path(scope['database'])
        if ([ _identity(path, directory=is_dir) for path, is_dir in (
                (root, True), (workspace, True), (managed, True), (database, False)) ]
                != [scope['root_identity'], scope['workspace_identity'],
                    scope['management_identity'], scope['database_identity']]):
            return False
        before = files['after']
        observed = capture_manifest(workspace)
        return (before['status'] == observed['status'] == 'complete'
                and before['entries'] == observed['entries']
                and before['sha256'] == observed['sha256'])
    except (OSError, ValueError, TypeError, KeyError):
        return False


class ControlledRetryCoordinator:
    """Explicit test-scoped API: no timer, process startup, or CLI re-execution."""

    def __init__(self, store, *, clock_ms):
        if not callable(clock_ms):
            raise ValueError('Explicit integer-millisecond clock required')
        self.store, self.clock_ms = store, clock_ms

    def _clock(self):
        value = self.clock_ms()
        if type(value) is not int or value < 0:
            raise ValueError('Invalid retry clock: must be a nonnegative integer millisecond')
        return value

    def schedule(self, job_id, call_id):
        """Record only a qualified retry deadline, not a launch permission.

        The reception qualification must already have been persisted by the
        normal production failure transaction, never self-certified here.
        """
        tick = self._clock()
        with self.store.job_transaction(job_id) as db:
            attempt = attempt_for_call(db, job_id, call_id)
            if (attempt is None or attempt['role'] != 'collaborator'
                    or attempt['target_attempt'] not in BACKOFF_MS
                    or not current_attempt(db, attempt)
                    or _positive_receipt(db, attempt) is None
                    or not evaluate_u2(db, job_id, call_id)['eligible']):
                return None
            prior = _evidence(db, attempt, SCHEDULE_STAGE)
            if prior is not None:
                try:
                    payload = json.loads(prior['details_json'])
                except (TypeError, ValueError):
                    return None
                return payload if payload.get('call_id') == call_id else None
            payload = dict(policy_version=POLICY_VERSION,
                job_id=job_id, logical_task_key=attempt['logical_task_key'],
                original_task_id=attempt['original_task_id'],
                failed_attempt=attempt['target_attempt'], next_attempt=attempt['target_attempt'] + 1,
                call_id=call_id, run_id=attempt['run_id'],
                due_ms=tick + BACKOFF_MS[attempt['target_attempt']],
                qualification_stage=QUALIFICATION_STAGE,
                scope='controlled_private_workspace_only',
                may_launch=False)
            db.execute('''INSERT INTO collab_attempt_evidence
                (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
                VALUES (?,?,?,?,?,?,?,?,?)''',
                (job_id,attempt['logical_task_key'],attempt['target_attempt'], SCHEDULE_STAGE,
                 'retry_coordinator.v1','scheduled','qualified controlled failure',now(),canonical(payload)))
            return payload

    def claim(self, job_id, task_id):
        """One atomic debit and new reserved identity, if eligible and due.

        A claimed attempt is intentionally *not* auto-replayed after crashes.
        Separate, independently reviewed dispatch-start/recovery is required.
        """
        tick = self._clock()
        with self.store.job_transaction(job_id) as db:
            require_job_identity(db, job_id)
            attempt = _row(db, '''SELECT * FROM collab_attempts WHERE
                job_id=? AND original_task_id=? ORDER BY target_attempt DESC LIMIT 1''',
                (job_id, task_id))
            if (attempt is None or attempt['target_attempt'] not in BACKOFF_MS
                    or not current_attempt(db, attempt)):
                return None
            event = _evidence(db, attempt, SCHEDULE_STAGE)
            if event is None or event['classification'] != 'scheduled':
                return None
            try:
                payload = json.loads(event['details_json'])
            except (TypeError, ValueError):
                return None
            if (payload.get('policy_version') != POLICY_VERSION
                    or payload.get('failed_attempt') != attempt['target_attempt']
                    or payload.get('next_attempt') != attempt['target_attempt'] + 1
                    or payload.get('logical_task_key') != attempt['logical_task_key']
                    or payload.get('original_task_id') != task_id
                    or payload.get('call_id') != attempt['call_id']
                    or payload.get('run_id') != attempt['run_id']
                    or type(payload.get('due_ms')) is not int
                    or payload['due_ms'] > tick):
                return None
            fact = _positive_receipt(db, attempt)
            if (fact is None or not evaluate_u2(db, job_id, attempt['call_id'])['eligible']
                    or not _scope_still_clean(fact)):
                return None
            return self._claim_identity(db, attempt, task_id)

    def _claim_identity(self, db, attempt, task_id):
        job_id = attempt['job_id']
        task = _row(db, 'SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?', (job_id, task_id))
        if (task is None or task['state'] != 'failed'
                or task['agent_id'] != attempt['agent_id']
                or task['instruction'] != attempt['instruction']):
            return None
        # _reserve rechecks authorization, budget, previous domain release,
        # and job stop under this same job-arbitrated write transaction.
        next_call_id = uuid.uuid4().hex
        if not self.store._reserve(db, job_id, [(next_call_id, attempt['agent_id'], 'collaborator')]):
            raise ValueError('Unassociated retry call cannot be adopted')
        db.execute('''INSERT INTO collab_attempts
            (job_id,logical_task_key,target_attempt,call_id,original_task_id,role,
            agent_id,conversation_id,instruction,semantic_version)
            VALUES (?,?,?,?,?,?,?,?,?,1)''',
            (job_id, attempt['logical_task_key'], attempt['target_attempt'] + 1,
             next_call_id,task_id,'collaborator',attempt['agent_id'],
             attempt['conversation_id'],attempt['instruction']))
        updated = db.execute("UPDATE collab_tasks SET state='running' WHERE job_id=? AND task_id=? AND state='failed'",
                             (job_id, task_id)).rowcount
        if updated != 1:
            raise RuntimeError('Retry task changed while claiming')
        db.execute('''INSERT INTO collab_attempt_evidence
            (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
            VALUES (?,?,?,?,?,?,?,?,?)''',
            (job_id,attempt['logical_task_key'],attempt['target_attempt'],CLAIM_STAGE,
             'retry_coordinator.v1','claimed','new attempt reserved, not dispatched',now(),
             canonical(dict(old_call_id=attempt['call_id'],new_call_id=next_call_id,
                 old_attempt=attempt['target_attempt'],new_attempt=attempt['target_attempt']+1,
                 may_launch=False))))
        return dict(job_id=job_id, task_id=task_id,
            target_attempt=attempt['target_attempt'] + 1, call_id=next_call_id,
            agent_id=attempt['agent_id'], instruction=attempt['instruction'],
            material=material_snapshot(db, job_id), dispatch_stage='reserved',
            may_launch=False)

    def _start_fact(self, db, attempt):
        return _positive_receipt(db, attempt)

    def _start_scope_clean(self, fact):
        return _scope_still_clean(fact)

    def authorize_dispatch_start(self, job_id, call_id):
        """Commit a one-shot start intent; do not invoke an adapter.

        A crash after this commit has an unknown launch outcome. A subsequent
        caller must not issue another permit, even without a message/run.
        """
        with self.store.job_transaction(job_id) as db:
            require_job_identity(db, job_id)
            identity = database_identity(db)
            if identity is None:
                return False
            attempt = attempt_for_call(db, job_id, call_id)
            if (attempt is None or attempt['target_attempt'] not in (2, 3)
                    or attempt['role'] != 'collaborator' or not current_attempt(db, attempt)
                    or attempt['dispatch_stage'] != 'reserved'
                    or attempt['message_id'] is not None or attempt['run_id'] is not None):
                return False
            if _evidence(db, attempt, RETRY_DISPATCH_STAGE) is not None:
                return False
            prior = _row(db, '''SELECT * FROM collab_attempts WHERE job_id=?
                AND logical_task_key=? AND target_attempt=?''',
                (job_id, attempt['logical_task_key'], attempt['target_attempt'] - 1))
            fact = self._start_fact(db, prior) if prior is not None else None
            if fact is None:
                return False
            receipt = _evidence(db, prior, CLAIM_STAGE)
            if receipt is None or receipt['classification'] != 'claimed':
                return False
            try:
                claim_details = json.loads(receipt['details_json'])
            except (ValueError, TypeError):
                return False
            if (claim_details.get('new_call_id') != call_id
                    or claim_details.get('new_attempt') != attempt['target_attempt']
                    or not self._start_scope_clean(fact)):
                return False
            if self.store._job(db, job_id)['stopped']:
                return False
            job, life, plan = self.store._life(db, job_id)
            if life['phase'] != 'working':
                return False
            task = _row(db, 'SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?',
                        (job_id, attempt['original_task_id']))
            call = _row(db, 'SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id, call_id))
            binding = _row(db, 'SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job_id,))
            if (task is None or task['state'] != 'running' or task['agent_id'] != attempt['agent_id']
                    or task['instruction'] != attempt['instruction'] or call is None
                    or call['state'] != 'reserved' or call['role'] != 'collaborator'
                    or call['agent_id'] != attempt['agent_id'] or binding is None
                    or binding['conversation_id'] != attempt['conversation_id']):
                return False
            try:
                planned = next(t for t in plan['tasks'] if t['task_id'] == attempt['original_task_id'])
                dependencies = json.loads(task['deps'])
                auth = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
                targets = json.loads(auth[0]) if auth else []
                completed = {x[0] for x in db.execute(
                    "SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
                if (planned['agent_id'] != attempt['agent_id']
                        or planned['instruction'] != attempt['instruction']
                        or planned['depends_on'] != dependencies
                        or not set(dependencies) <= completed
                        or (attempt['agent_id'] != plan['owner_id'] and attempt['agent_id'] not in targets)):
                    return False
            except (KeyError, TypeError, ValueError, StopIteration):
                return False
            from workbench.execution.stop_start_arbitration import collaboration_runs_released
            if not collaboration_runs_released(db, job_id):
                return False
            # No other active run may have written into the controlled scope.
            if db.execute("SELECT 1 FROM execution_runs WHERE state IN ('pending','running','quiescing') LIMIT 1").fetchone():
                return False
            if db.execute('''SELECT 1 FROM collab_calls WHERE job_id=?
                AND state='reserved' AND call_id!=?''', (job_id, call_id)).fetchone():
                return False
            if life['used'] + 2 > life['round_limit']:
                return False
            db.execute('''INSERT INTO collab_attempt_evidence
                (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
                VALUES (?,?,?,?,?,?,?,?,?)''',
                (job_id, attempt['logical_task_key'],attempt['target_attempt'], RETRY_DISPATCH_STAGE,
                 'retry_coordinator.v1','start_committed','one-shot dispatch-start intent',now(),
                 canonical(dict(job_id=job_id,call_id=call_id,
                     target_attempt=attempt['target_attempt'],
                     original_task_id=attempt['original_task_id'],
                     replay_permitted=False))))
            permit = _RetryDispatchPermit(job_id, call_id, attempt['target_attempt'], identity)
        # The database transaction committed before a permit can be issued.
        # Crash here is fail-closed: persisted intent has no bearer capability.
        with _PERMIT_LOCK:
            _PERMITS.add(permit)
        return permit

    def pause_abandoned_dispatch(self, job_id, call_id):
        """Explicit maintenance API for a later exclusive host-start hook only.

        Takes the real service lock before the job lock; a running host refuses
        this API. Not a scanner or a hook inside an already-held host lock.
        Even a missing message/run is unknown, never permission to replay.
        """
        from workbench.execution.service_instance import ServiceInstanceLock
        with ServiceInstanceLock(self.store.path), self.store.job_transaction(job_id) as db:
            identity = database_identity(db)
            if identity is None:
                return None
            with _PERMIT_LOCK:
                if any((item.database_identity, item.job_id, item.call_id) == (identity, job_id, call_id)
                       for item in list(_PERMITS) + list(_CONSUMPTIONS)):
                    return None
            if db.execute("SELECT 1 FROM execution_runs WHERE state IN ('pending','running','quiescing') LIMIT 1").fetchone():
                return None
            return _dispose_dispatch(db, job_id, call_id, 'outcome_unknown_no_replay',
                                     'Start intent lost its process-local capability; review required.')


NATURAL_SCHEDULE = 'natural_retry_schedule:v1'
NATURAL_CLOSE = 'natural_retry_close:v1'
NATURAL_STOP_TEXT = '自动重试已停止；已保留原失败、现有成果与调用账目，未补发或回退。退出及副作用未确认的部分仍需核实。'


class NaturalRetryCoordinator(ControlledRetryCoordinator):
    """One host-epoch policy over original attempts, not a transport or thread."""
    def __init__(self, store, *, epoch, contexts, clock_ns=None):
        if not isinstance(epoch, str) or not epoch or not callable(contexts):
            raise ValueError('Natural retry requires actual host epoch and context reader')
        self.store, self.epoch, self.contexts = store, epoch, contexts
        self.clock_ns = clock_ns or time.monotonic_ns
        self._scope = threading.local()

    def _start_fact(self, db, attempt):
        from workbench.execution.admission_retry import fact_for, resource_state
        fact = fact_for(db, attempt)
        return fact if fact and fact['epoch'] == self.epoch and resource_state(db, fact) == 'released' else None

    def _start_scope_clean(self, fact):
        context = getattr(self._scope, 'context', None)
        return context is not None and context.epoch == fact['epoch'] and context.scope == fact['scope']

    def authorize_dispatch_start(self, job_id, call_id):
        with self.store.transaction() as db:
            attempt = attempt_for_call(db, job_id, call_id)
        self._scope.context = self.contexts(attempt['conversation_id']) if attempt else None
        try:
            return super().authorize_dispatch_start(job_id, call_id)
        finally:
            self._scope.context = None

    def _close(self, db, attempt, reason, *, interrupted=False):
        if _evidence(db, attempt, NATURAL_CLOSE) is not None:
            return
        db.execute('''INSERT INTO collab_attempt_evidence
            (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
            VALUES (?,?,?,?,?,?,?,?,?)''', (attempt['job_id'], attempt['logical_task_key'],
            attempt['target_attempt'], NATURAL_CLOSE, 'retry_coordinator.natural.v1',
            'interrupted' if interrupted else 'closed', reason, now(), canonical(dict(
                epoch=self.epoch, replay_permitted=False, rollback=False))))
        db.execute("UPDATE collab_lifecycle SET reason=? WHERE job_id=? AND phase='working'",
                   (NATURAL_STOP_TEXT, attempt['job_id']))

    def advance(self, job_id):
        """Recheck original facts after batch collection, then schedule/claim once."""
        from workbench.execution.admission_retry import evaluate, fact_for, observe_fact_owner
        with self.store.transaction() as db:
            attempts = [dict(r) for r in db.execute('''SELECT a.* FROM collab_attempts a
                JOIN collab_tasks t ON t.job_id=a.job_id AND t.task_id=a.original_task_id
                WHERE a.job_id=? AND t.state='failed' ORDER BY a.rowid''', (job_id,))
                if current_attempt(db, r) and _evidence(db, r, NATURAL_CLOSE) is None]
            facts = [(a, fact_for(db, a)) for a in attempts]
        pending = False
        for original, fact in facts:
            if fact is None:
                continue
            context = self.contexts(original['conversation_id'])  # Native/path/runtime reads outside SQL.
            alive = observe_fact_owner(context, fact) if context else None
            tick = self.clock_ns()
            if type(tick) is not int or tick < 0:
                raise ValueError('Natural retry clock must be monotonic integer nanoseconds')
            with self.store.job_transaction(job_id) as db:
                attempt = attempt_for_call(db, job_id, original['call_id'])
                if not current_attempt(db, attempt) or _evidence(db, attempt, NATURAL_CLOSE):
                    continue
                q = evaluate(db, job_id, attempt['call_id'], epoch=self.epoch)
                if (context is None or context.epoch != fact['epoch'] or context.scope != fact['scope']):
                    self._close(db, attempt, 'Safe retry opportunity closed: original local scope or host changed; effects unknown.')
                    continue
                if q['resource'] == 'wait_expected_resource' and alive is None:
                    self._close(db, attempt, 'Safe retry opportunity closed: original owner liveness unverified; no replay.')
                    continue
                if q['reasons'] == ['another_call_pending']:
                    pending = True  # Re-evaluate after the normal batch actually releases.
                    continue
                if not q['may_schedule']:
                    self._close(db, attempt, 'Safe retry opportunity closed: ' + ','.join(q['reasons']))
                    continue
                event = _evidence(db, attempt, NATURAL_SCHEDULE)
                if event is None:
                    payload = dict(policy=1, epoch=self.epoch, clock='monotonic_ns',
                        due_ns=tick + BACKOFF_MS[attempt['target_attempt']] * 1_000_000,
                        original_call_id=attempt['call_id'], next_attempt=attempt['target_attempt'] + 1)
                    db.execute('''INSERT INTO collab_attempt_evidence
                        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
                        VALUES (?,?,?,?,?,?,?,?,?)''', (job_id, attempt['logical_task_key'], attempt['target_attempt'],
                        NATURAL_SCHEDULE, 'retry_coordinator.natural.v1', 'scheduled',
                        'Waiting for fixed backoff and the original owner release', now(), canonical(payload)))
                else:
                    try:
                        payload = json.loads(event['details_json'])
                    except (ValueError, TypeError):
                        payload = {}
                if (payload.get('policy') != 1 or payload.get('epoch') != self.epoch
                        or payload.get('clock') != 'monotonic_ns'
                        or payload.get('original_call_id') != attempt['call_id']
                        or payload.get('next_attempt') != attempt['target_attempt'] + 1
                        or type(payload.get('due_ns')) is not int):
                    self._close(db, attempt, 'Safe retry opportunity closed: schedule identity unverified; no replay.')
                    continue
                if tick < payload['due_ns'] or not q['eligible']:
                    db.execute("UPDATE collab_lifecycle SET reason=? WHERE job_id=? AND phase='working'",
                        ('安全重试等待原资源释放及固定退避；下一尝试 ' + str(payload['next_attempt']) + '，原失败和预算已保留。', job_id))
                    pending = True  # Due is a lower bound, never a lifetime/TTL.
                    continue
                reservation = self._claim_identity(db, attempt, attempt['original_task_id'])
                if reservation is not None:
                    reservation['attempt'] = attempt_for_call(db, job_id, reservation['call_id'])
                    return dict(pending=True, reservation=reservation)
        return dict(pending=pending, reservation=None)

    def ready_jobs(self):
        from workbench.execution.admission_retry import FACT_STAGE
        with self.store.transaction() as db:
            return [r[0] for r in db.execute('''SELECT DISTINCT e.job_id FROM collab_attempt_evidence e
                JOIN collab_lifecycle l ON l.job_id=e.job_id
                JOIN collab_jobs j ON j.job_id=e.job_id
                JOIN collab_attempts a ON a.job_id=e.job_id AND a.logical_task_key=e.logical_task_key AND a.target_attempt=e.target_attempt
                JOIN collab_tasks t ON t.job_id=a.job_id AND t.task_id=a.original_task_id
                JOIN collab_calls c ON c.job_id=a.job_id AND c.call_id=a.call_id
                WHERE e.stage=? AND l.phase='working' AND j.stopped=0 AND t.state='failed' AND c.state='failed'
                AND NOT EXISTS (SELECT 1 FROM collab_attempts n WHERE n.job_id=a.job_id AND n.logical_task_key=a.logical_task_key AND n.target_attempt>a.target_attempt)
                AND NOT EXISTS (SELECT 1 FROM collab_attempt_evidence x WHERE x.job_id=a.job_id AND x.logical_task_key=a.logical_task_key AND x.target_attempt=a.target_attempt AND x.stage=?)''',
                (FACT_STAGE, NATURAL_CLOSE))]

    def fail_unadmitted_claim(self, job_id, call_id, reason):
        from workbench.execution.admission_retry import fact_for
        with self.store.job_transaction(job_id) as db:
            attempt = attempt_for_call(db, job_id, call_id)
            fact = self._claimed_fact(db, attempt)
            if fact is None or fact['epoch'] != self.epoch:
                return False
            return self._fail_unadmitted(db, attempt, reason)

    def _fail_unadmitted(self, db, attempt, reason):
        job_id, call_id = attempt['job_id'], attempt['call_id']
        if (attempt['role'] != 'collaborator' or attempt['target_attempt'] not in (2, 3)
                or not current_attempt(db, attempt) or attempt['run_id'] is not None
                or not _unadmitted_ledger(db, attempt)):
            return False
        if attempt['message_id'] is not None:
            db.execute("UPDATE workbench_messages SET status='failed',content=content||? WHERE id=?", ('\n' + NATURAL_STOP_TEXT, attempt['message_id']))
        self._close(db, attempt, reason, interrupted=True)
        db.execute("UPDATE collab_calls SET state='failed',text=? WHERE job_id=? AND call_id=?", (NATURAL_STOP_TEXT, job_id, call_id))
        db.execute("UPDATE collab_tasks SET state='failed',result=? WHERE job_id=? AND task_id=? AND state='running'",
                   (NATURAL_STOP_TEXT, job_id, attempt['original_task_id']))
        db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=?", (NATURAL_STOP_TEXT, job_id))
        return True

    def _claimed_fact(self, db, attempt):
        from workbench.execution.admission_retry import fact_for
        if attempt is None or attempt['target_attempt'] not in (2, 3):
            return None
        prior = _row(db, 'SELECT * FROM collab_attempts WHERE job_id=? AND logical_task_key=? AND target_attempt=?',
                     (attempt['job_id'], attempt['logical_task_key'], attempt['target_attempt'] - 1))
        fact = fact_for(db, prior) if prior else None
        claim = _evidence(db, prior, CLAIM_STAGE) if prior else None
        try:
            details = json.loads(claim['details_json']) if claim else {}
        except (ValueError, TypeError):
            return None
        if (fact is None or claim is None or claim['source'] != 'retry_coordinator.v1'
                or claim['classification'] != 'claimed'
                or details.get('old_call_id') != prior['call_id']
                or details.get('new_call_id') != attempt['call_id']
                or details.get('new_attempt') != attempt['target_attempt']):
            return None
        return fact

    def recover(self, instance):
        from workbench.execution.recovery import revoked
        # Close old natural opportunities together, before generic host cleanup.
        from workbench.execution.service_instance import ServiceInstanceLock
        from workbench.execution.admission_retry import FACT_STAGE, fact_for
        if (type(instance) is not ServiceInstanceLock or instance._file is None or instance._file.closed
                or not instance.database_path.samefile(self.store.path)):
            raise ValueError('Actual held same-database service instance required')
        jobs = {}
        with self.store.transaction() as db:
            for row in db.execute('''SELECT a.* FROM collab_attempts a
                JOIN collab_attempt_evidence e ON e.job_id=a.job_id AND e.logical_task_key=a.logical_task_key
                AND e.target_attempt=a.target_attempt WHERE e.stage=?
                AND NOT EXISTS (SELECT 1 FROM collab_attempt_evidence n WHERE n.job_id=e.job_id
                    AND n.logical_task_key=e.logical_task_key AND n.stage=e.stage AND n.target_attempt>e.target_attempt)''', (FACT_STAGE,)):
                jobs.setdefault(row['job_id'], []).append(dict(row))
        for job_id, originals in jobs.items():
            with self.store.job_transaction(job_id, allow_closed=True) as db:
                if revoked(db, job_id=job_id):
                    continue
                if self.store._job(db, job_id)['stopped'] or self.store._life(db, job_id)[1]['phase'] != 'working':
                    continue
                closed = False
                for original in originals:
                    fact = fact_for(db, original)
                    if fact is None or fact['epoch'] == self.epoch or _evidence(db, original, NATURAL_CLOSE):
                        continue
                    reason = 'Host restart interrupted this natural retry opportunity; exit/effects unknown, no replay or refund.'
                    self._close(db, original, reason, interrupted=True)
                    closed = True
                    latest = _row(db, '''SELECT * FROM collab_attempts WHERE job_id=? AND logical_task_key=?
                        ORDER BY target_attempt DESC LIMIT 1''', (job_id, original['logical_task_key']))
                    claimed = self._claimed_fact(db, latest)
                    if claimed is not None and claimed['call_id'] == original['call_id']:
                        self._fail_unadmitted(db, latest, reason)
                if not closed:
                    continue
                states = {state: [r[0] for r in db.execute('SELECT task_id FROM collab_tasks WHERE job_id=? AND state=?',
                          (job_id, state))] for state in ('completed', 'failed', 'pending', 'running')}
                public = ('服务已重启，原自动重试机会已停止；保留已有成果与原账，未补发或回退。'
                          '已完成：' + '、'.join(states['completed']) + '；失败：' + '、'.join(states['failed'])
                          + '；原待执行：' + '、'.join(states['pending']) + '；运行结果待核实：' + '、'.join(states['running']))
                db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=? AND phase IN ('working','failed')",
                           (public, job_id))
