"""Trusted runless admission refusals, before any business execution capability.

Only the host's fixed local-path reader and actual original process handles can
support this class. No receipt proves the busy owner's workspace is unchanged.
"""
import ctypes
import json
import ntpath
import os
from pathlib import Path
import stat
import time
import uuid

from workbench.collaboration.attempt_identity import (
    attempt_for_call, canonical, current_attempt, database_identity, require_job_identity)
from workbench.execution.preflight_evidence import digest, now

FACT_STAGE = 'admission_refusal:v1'
QUALIFICATION_STAGE = 'admission_u2_reception:v1'
PRODUCER = 'execution_tracker.live_domain_refusal.v1'
CLASSIFICATION = 'same_host_live_domain_admission_refused_v1'


def local_scope(raw):
    """Read a fixed local directory chain without first resolving an alias."""
    if os.name != 'nt' or not isinstance(raw, str) or '%' in raw or '~' in raw:
        return None
    drive, tail = ntpath.splitdrive(raw)
    if (len(drive) != 2 or not drive[0].isalpha() or drive[1] != ':' or not tail.startswith(('\\', '/'))
            or any(part in {'.', '..'} for part in raw.replace('/', '\\').split('\\'))):
        return None
    get_type = ctypes.WinDLL('kernel32', use_last_error=True).GetDriveTypeW
    get_type.argtypes, get_type.restype = [ctypes.c_wchar_p], ctypes.c_uint
    if get_type(drive + '\\') != 3:  # DRIVE_FIXED; mapped network drives are excluded.
        return None
    entries = []
    path = Path(drive + '\\')
    try:
        for part in (None, *Path(tail).parts[1:]):
            if part is not None:
                path = path / part
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                    or not info.st_ino):
                return None
            entries.append([str(path), info.st_dev, info.st_ino])
    except OSError:
        return None
    return dict(raw=raw, path=os.path.normcase(str(path)), directories=entries)


class AdmissionContext:
    """Host-owned pre-lock snapshot; never accepted from JSON or configuration."""
    def __init__(self, epoch, scope, owners):
        self.epoch, self.scope, self.owners = epoch, scope, tuple(owners)


class RefusalCandidate:
    def __init__(self, request, attempt, owner, identity):
        self.id = uuid.uuid4().hex
        self.request, self.attempt, self.owner = request, attempt, owner
        self.identity = identity


def owner_snapshot(runs):
    """Caller has already copied registry references and released its lock."""
    owners = []
    for run in runs:
        execution = run.get('execution')
        if execution is None or execution.process is None:
            continue
        try:
            info = execution.tracker.path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not info.st_ino:
                continue
        except OSError:
            continue
        owners.append((execution.token, (info.st_dev, info.st_ino), run['agent_id'],
                       run['conversation_id'], execution.process, execution.done))
    return owners


def observe_owner(context, candidate):
    """Original handle polling only, with no registry/runtime/SQL lock held here."""
    owner = candidate.owner
    for token, identity, agent, conversation, process, done in context.owners:
        if ((token.run_id, token.instance_id, token.fence, identity, agent, conversation)
                == (owner['owner_run_id'], owner['instance_id'], owner['fence'], candidate.identity,
                    owner['agent_id'], owner['conversation_id']) and not done.is_set()):
            try:
                observed = process.alive_observation()
            except OSError:
                return None
            if observed is not None:
                return dict(run_id=token.run_id, instance_id=token.instance_id,
                            fence=token.fence, alive_ns=observed, clock='monotonic_ns')
    return None


def observe_fact_owner(context, fact):
    owner = fact['owner']
    candidate = RefusalCandidate({}, {}, dict(owner_run_id=owner['run_id'],
        instance_id=owner['instance_id'], fence=owner['fence'], agent_id=owner['agent_id'],
        conversation_id=owner['conversation_id']), tuple(fact['database_identity']))
    return observe_owner(context, candidate)


def _row(db, sql, values=()):
    cursor = db.execute(sql, values)
    value = cursor.fetchone()
    return dict(zip((c[0] for c in cursor.description), value)) if value else None


def fact_for(db, attempt):
    """Validate a tracker-owned original fact, without declaring current eligibility."""
    if (attempt['role'] != 'collaborator' or attempt['semantic_version'] != 1
            or attempt['logical_task_key'] != canonical(['task', attempt['original_task_id']])):
        return None
    call = _row(db, 'SELECT agent_id,role FROM collab_calls WHERE job_id=? AND call_id=?',
                (attempt['job_id'], attempt['call_id']))
    binding = _row(db, 'SELECT conversation_id FROM collab_bindings WHERE job_id=?', (attempt['job_id'],))
    if call != dict(agent_id=attempt['agent_id'], role='collaborator') or binding != dict(conversation_id=attempt['conversation_id']):
        return None
    row = _row(db, '''SELECT * FROM collab_attempt_evidence WHERE job_id=?
        AND logical_task_key=? AND target_attempt=? AND stage=?''',
        (attempt['job_id'], attempt['logical_task_key'], attempt['target_attempt'], FACT_STAGE))
    if row is None:
        return None
    try:
        fact = json.loads(row['details_json'])
        valid = (row['source'] == PRODUCER and row['classification'] == CLASSIFICATION
            and fact['version'] == 1 and fact['producer'] == PRODUCER and fact['injected'] is False
            and fact['database_identity'] == list(database_identity(db) or ())
            and all(fact[key] == attempt[key] for key in (
                'job_id', 'call_id', 'message_id', 'logical_task_key', 'target_attempt',
                'original_task_id', 'agent_id', 'conversation_id'))
            and attempt['run_id'] is None and fact['business_capability'] == 'never_granted'
            and fact['run_creation'] == 'refused_before_insert'
            and fact['file_changes'] == fact['external_effects'] == 'absent'
            and fact['owner']['instance_id'] == fact['epoch']
            and type(fact['owner']['alive_ns']) is int and fact['owner']['alive_ns'] > 0)
    except (ValueError, TypeError, KeyError):
        return None
    return fact if valid else None


def seal_refusal(tracker, candidate, context):
    """Observe outside locks, then seal the exact unchanged original refusal."""
    observation = observe_owner(context, candidate)
    if observation is None or local_scope(context.scope['raw']) != context.scope:
        return None
    from workbench.execution.stop_start_arbitration import (
        JobArbitration, quarantine_abandoned, validate_source)
    req = candidate.request
    gate = JobArbitration(tracker.path, req['source_job_id'])
    with gate.hold() as abandoned:
        if abandoned:
            with tracker._transaction() as db:
                gate.check_identity()
                quarantine_abandoned(db, req['source_job_id'])
            raise ValueError('Abandoned job arbitration; admission requires review')
        with tracker._transaction() as db:
            gate.check_identity()
            attempt = validate_source(db, job_id=req['source_job_id'], call_id=req['source_call_id'],
                message_id=req['source_message_id'], agent_id=req['agent_id'],
                conversation_id=req['conversation_id'])
            owner = _row(db, 'SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                         (req['agent_id'], req['conversation_id']))
            owner_run = _row(db, 'SELECT agent_id,conversation_id,instance_id,state FROM execution_runs WHERE run_id=?',
                             (owner['owner_run_id'],)) if owner else None
            if (attempt['run_id'] is not None or owner != candidate.owner
                    or database_identity(db) != candidate.identity
                    or owner['instance_id'] != context.epoch or owner['state'] != 'running'
                    or owner_run != dict(agent_id=req['agent_id'], conversation_id=req['conversation_id'],
                                         instance_id=context.epoch, state='running')):
                return None
            fact = {key: attempt[key] for key in ('job_id', 'call_id', 'message_id',
                'logical_task_key', 'target_attempt', 'original_task_id', 'agent_id', 'conversation_id')}
            fact.update(version=1, producer=PRODUCER, injected=False, classification=CLASSIFICATION,
                candidate_id=candidate.id, epoch=context.epoch, database_identity=list(candidate.identity),
                scope=context.scope, owner={**observation, 'agent_id': req['agent_id'],
                    'conversation_id': req['conversation_id']}, run_creation='refused_before_insert',
                business_capability='never_granted', file_changes='absent', external_effects='absent',
                effect_basis='this_attempt_only_before_adapter_session_process_or_external_access',
                management_effects='original_message_and_framework_evidence_database_only',
                collected_at=now(), rollback=False)
            db.execute('''INSERT INTO collab_attempt_evidence
                (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
                VALUES (?,?,?,?,?,?,?,?,?)''', (attempt['job_id'], attempt['logical_task_key'],
                attempt['target_attempt'], FACT_STAGE, PRODUCER, CLASSIFICATION,
                'Original live domain refused admission before business capability', now(), canonical(fact)))
    return dict(job_id=attempt['job_id'], call_id=attempt['call_id'], message_id=attempt['message_id'],
                candidate_id=candidate.id, sha256=digest(fact))


def reference_valid(db, job_id, call_id, message_id, reference, epoch):
    attempt = attempt_for_call(db, job_id, call_id)
    fact = fact_for(db, attempt) if attempt else None
    return (isinstance(reference, dict) and fact is not None and fact['epoch'] == epoch
            and reference == dict(job_id=job_id, call_id=call_id, message_id=message_id,
                                  candidate_id=fact['candidate_id'], sha256=digest(fact)))


def evaluate(db, job_id, call_id, *, epoch=None):
    """Current natural-U2 conditions; waiting for this owner is not eligibility."""
    result = dict(eligible=False, may_schedule=False, reasons=[], retry_allowed=False,
        automatic_retry_enabled=False, injected=False, rollback=False,
        file_changes='unknown', external_effects='unknown', resource='unknown')
    attempt = attempt_for_call(db, job_id, call_id)
    fact = fact_for(db, attempt) if attempt else None
    if fact is None:
        result['reasons'].append('trusted_live_domain_refusal_missing')
        return result
    result.update(file_changes='absent', external_effects='absent', fact=fact)
    reasons = result['reasons']
    try:
        require_job_identity(db, job_id)
    except ValueError:
        reasons.append('original_job_identity_unverified')
    if (attempt['role'] != 'collaborator' or attempt['target_attempt'] not in (1, 2)
            or not current_attempt(db, attempt) or (epoch is not None and fact['epoch'] != epoch)):
        reasons.append('attempt_or_epoch_not_current')
    job = _row(db, 'SELECT * FROM collab_jobs WHERE job_id=?', (job_id,))
    life = _row(db, 'SELECT * FROM collab_lifecycle WHERE job_id=?', (job_id,))
    task = _row(db, 'SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?', (job_id, attempt['original_task_id']))
    call = _row(db, 'SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id, call_id))
    message = _row(db, 'SELECT * FROM workbench_messages WHERE id=?', (attempt['message_id'],))
    try:
        plan = json.loads(job['plan'])
        planned = next(t for t in plan['tasks'] if t['task_id'] == attempt['original_task_id'])
        deps = json.loads(task['deps'])
        auth = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
        targets = json.loads(auth[0]) if auth else []
        completed = {r[0] for r in db.execute("SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
        if (job['stopped'] or life['phase'] != 'working' or task['state'] != 'failed'
                or call['state'] != 'failed' or call['role'] != 'collaborator' or call['agent_id'] != attempt['agent_id']
                or message['status'] != 'failed' or message['sender_id'] != attempt['agent_id']
                or message['conversation_id'] != attempt['conversation_id'] or message['recipient_id'] != 'user'
                or task['agent_id'] != attempt['agent_id'] or task['instruction'] != attempt['instruction']
                or planned['agent_id'] != attempt['agent_id'] or planned['instruction'] != attempt['instruction']
                or planned['depends_on'] != deps or not set(deps) <= completed
                or (attempt['agent_id'] != plan['owner_id'] and attempt['agent_id'] not in targets)):
            reasons.append('original_authorization_failure_or_plan_changed')
        if life['used'] + 3 > life['round_limit']:
            reasons.append('insufficient_budget_with_retained_capacity')
    except (KeyError, TypeError, ValueError, StopIteration):
        reasons.append('current_ledger_unverified')
    if db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone():
        reasons.append('another_call_pending')
    owner = fact['owner']
    result['resource'] = resource_state(db, fact)
    if db.execute("SELECT 1 FROM execution_runs WHERE run_id!=? AND state IN ('pending','running','quiescing') LIMIT 1",
                  (owner['run_id'],)).fetchone():
        reasons.append('another_execution_active')
    if result['resource'] == 'unknown':
        reasons.append('original_owner_release_unverified_or_replaced')
    result['may_schedule'] = not reasons
    result['eligible'] = not reasons and result['resource'] == 'released'
    return result


def resource_state(db, fact):
    """Pure SQL identity check, also used in the final permit-mint transaction."""
    owner = fact['owner']
    domain = _row(db, 'SELECT * FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                  (fact['agent_id'], fact['conversation_id']))
    old = _row(db, 'SELECT state,exit_confirmed,instance_id FROM execution_runs WHERE run_id=?', (owner['run_id'],))
    if (domain and domain['state'] == 'running' and domain['owner_run_id'] == owner['run_id']
            and domain['instance_id'] == owner['instance_id'] and domain['fence'] == owner['fence']):
        return 'wait_expected_resource'
    elif (domain and domain['state'] == 'idle' and domain['owner_run_id'] is None
            and domain['fence'] == owner['fence'] and old and old['instance_id'] == owner['instance_id']
            and old['state'] in {'completed', 'failed', 'cancelled'} and old['exit_confirmed'] == 1):
        return 'released'
    return 'unknown'


def record_reception(db, job_id, call_id):
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None or fact_for(db, attempt) is None:
        return False
    result = evaluate(db, job_id, call_id)
    db.execute('''INSERT OR IGNORE INTO collab_attempt_evidence
        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
        VALUES (?,?,?,?,?,?,?,?,?)''', (job_id, attempt['logical_task_key'], attempt['target_attempt'],
        QUALIFICATION_STAGE, PRODUCER, result['resource'] if result['may_schedule'] else 'ineligible',
        ','.join(result['reasons']), now(), canonical(result)))
    return True


def summary(db, job_id):
    """Public attempt facts only; no process references or bearer objects."""
    return [dict(target_attempt=r[0], stage=r[1], classification=r[2], reason=r[3])
        for r in db.execute('''SELECT target_attempt,stage,classification,reason FROM collab_attempt_evidence
            WHERE job_id=? AND stage IN (?,?,?) ORDER BY rowid''',
            (job_id, FACT_STAGE, 'natural_retry_schedule:v1', 'natural_retry_close:v1'))]
