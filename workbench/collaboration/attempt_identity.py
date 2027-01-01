"""Production attempt identities and conservative evidence, within caller transactions.

These records never authorize retry, process recovery, file rollback or an old
message replay. Planning entries are registered only with newly inserted HTTP
messages; ordinary attempts are registered by LifecycleStore.reserve_attempt.
"""
import json
from datetime import datetime, timezone
from pathlib import Path
import stat

SEMANTIC_VERSION = 1
RETRY_DISPATCH_STAGE = 'retry_dispatch_start:v1'


def database_identity(db):
    """Physical main-file identity; copied records are not the same authority."""
    filename = next((row[2] for row in db.execute('PRAGMA database_list') if row[1] == 'main'), '')
    try:
        info = Path(filename).lstat() if filename else None
        if (info is None or not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & 0x400
                or info.st_nlink != 1 or not info.st_ino):
            return None
        return info.st_dev, info.st_ino
    except OSError:
        return None


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def require_job_identity(db, job_id):
    row = db.execute('SELECT semantic_version FROM collab_job_identity WHERE job_id=?', (job_id,)).fetchone()
    if row is None or row[0] != SEMANTIC_VERSION:
        raise ValueError('Legacy collaboration identity unverified; start a new request. No replay.')


def material_snapshot(db, job_id):
    """Freeze the prompt material in the same transaction as its attempt key."""
    job = db.execute('SELECT * FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    life = db.execute('SELECT * FROM collab_lifecycle WHERE job_id=?', (job_id,)).fetchone()
    updates = [dict(r) for r in db.execute(
        'SELECT operation_id,content FROM collab_user_updates WHERE job_id=? ORDER BY rowid', (job_id,))]
    view = dict(state={**dict(life), 'phase': 'stopped' if job['stopped'] else life['phase']},
                request=job['request'], plan=json.loads(job['plan']), updates=updates,
                events=[dict(r) for r in db.execute(
                    'SELECT operation_id,kind,state FROM collab_events WHERE job_id=? ORDER BY rowid', (job_id,))])
    tasks = [dict(r) for r in db.execute('SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid', (job_id,))]
    calls = [dict(r) for r in db.execute('SELECT * FROM collab_calls WHERE job_id=? ORDER BY rowid', (job_id,))]
    if updates:
        # Label retained deadline receipts without changing the original updates
        # used for attempt identity and owner decision checks.
        view['unapplied_answer_ids'] = [row[0] for row in db.execute('''
            SELECT r.operation_id FROM collab_deadline_receipts r
            WHERE r.job_id=? AND EXISTS (
                SELECT 1 FROM collab_user_updates u WHERE u.job_id=r.job_id AND u.operation_id=r.operation_id)
            AND NOT EXISTS (
                SELECT 1 FROM collab_events e WHERE e.job_id=r.job_id
                AND e.operation_id=r.operation_id AND e.kind='resume_owner')
            ORDER BY r.rowid''', (job_id,))]
    view['execution_summary'] = execution_summary(db, job_id)
    from workbench.execution.admission_retry import summary
    view['retry_summary'] = summary(db, job_id)
    return view, tasks, calls


def continuation_key(db, job_id, kind, material):
    """A real progress cause, independent of the new call UUID or used budget."""
    view, tasks, _ = material
    row = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
    context = dict(plan=view['plan'],
        tasks=sorted((r['task_id'], r['state'], r['result']) for r in tasks),
        updates=view['updates'], targets=sorted(json.loads(row[0])) if row else [])
    return canonical([kind, context])


def attempt_for_call(db, job_id, call_id):
    cursor = db.execute('SELECT * FROM collab_attempts WHERE job_id=? AND call_id=?', (job_id, call_id))
    row = cursor.fetchone()
    return dict(zip((column[0] for column in cursor.description), row)) if row is not None else None


def validate_attempt(db, *, job_id, call_id, agent_id, conversation_id,
                     role=None, message_id=None, planning_entry=False, retry_permit=None):
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None or attempt['semantic_version'] != SEMANTIC_VERSION:
        raise ValueError('Original attempt identity required; legacy or unassociated invocation cannot replay')
    if (not 1 <= attempt['target_attempt'] <= 3 or not current_attempt(db, attempt) or attempt['agent_id'] != agent_id
            or attempt['conversation_id'] != conversation_id
            or (role is not None and attempt['role'] != role)
            or (message_id is not None and attempt['message_id'] != message_id)):
        raise ValueError('Attempt/call/message identity mismatch')
    try:
        key = json.loads(attempt['logical_task_key'])
    except (ValueError, TypeError) as error:
        raise ValueError('Invalid logical attempt key') from error
    if canonical(key) != attempt['logical_task_key'] or not isinstance(key, list) or not key:
        raise ValueError('Invalid canonical attempt key')
    if planning_entry:
        valid = (key == ['entry'] and attempt['role'] == 'entry'
                 and job_id == f'entry-{message_id}' and call_id == 'entry')
    else:
        require_job_identity(db, job_id)
        if attempt['role'] == 'collaborator':
            valid = key == ['task', attempt['original_task_id']]
            task = db.execute('SELECT agent_id FROM collab_tasks WHERE job_id=? AND task_id=?',
                              (job_id, attempt['original_task_id'])).fetchone()
            valid = valid and task is not None and task[0] == agent_id
        elif attempt['role'] == 'final':
            valid = key == ['final'] and attempt['original_task_id'] is None
        else:
            valid = (attempt['role'] == 'owner' and len(key) == 2
                     and key[0] in {'owner', 'clarify'} and isinstance(key[1], dict)
                     and attempt['original_task_id'] is None)
    if not valid:
        raise ValueError('Attempt logical role/task identity mismatch')
    if attempt['target_attempt'] > 1:
        from workbench.collaboration.retry_coordinator import RetryDispatchRejected, consume_dispatch_permit
        # A second/third attempt must first win the same persistent start gate
        # used by the explicit coordinator. Merely reserving it cannot launch.
        receipt = db.execute('''SELECT source,classification,details_json
            FROM collab_attempt_evidence WHERE job_id=? AND logical_task_key=?
              AND target_attempt=? AND stage=?''',
            (job_id, attempt['logical_task_key'], attempt['target_attempt'], RETRY_DISPATCH_STAGE)).fetchone()
        try:
            details = json.loads(receipt[2]) if receipt else {}
        except (ValueError, TypeError):
            details = {}
        if (attempt['role'] != 'collaborator' or receipt is None
                or receipt[0] != 'retry_coordinator.v1' or receipt[1] != 'start_committed'
                or details.get('call_id') != call_id
                or details.get('target_attempt') != attempt['target_attempt']
                or details.get('job_id') != job_id
                or details.get('original_task_id') != attempt['original_task_id']):
            raise RetryDispatchRejected('Retry start must be durably authorized before dispatch; no replay')
        if attempt['message_id'] is None:
            # The durable event is intentionally insufficient: only the
            # current process's original one-shot bearer can open dispatch.
            consumed = consume_dispatch_permit(db, retry_permit, job_id=job_id,
                    call_id=call_id, target_attempt=attempt['target_attempt'])
            if consumed is None:
                raise RetryDispatchRejected('Retry permit absent, consumed or lost after restart; no replay')
            # This private in-memory receipt must never enter persistent material.
            attempt['_retry_consumption'] = consumed
    return attempt


def register_entry_attempt(db, message_id, agent_id, conversation_id, instruction):
    """Only the new-message writer calls this before committing that insertion."""
    if not db.in_transaction or type(message_id) is not int or message_id <= 0:
        raise ValueError('Entry registration requires the new-message transaction')
    row = db.execute('SELECT conversation_id,sender_id,recipient_id,status FROM workbench_messages WHERE id=?',
                     (message_id,)).fetchone()
    if row is None or tuple(row) != (conversation_id, agent_id, 'user', 'pending'):
        raise ValueError('New entry message identity mismatch')
    db.execute('''INSERT INTO collab_attempts
        (job_id,logical_task_key,target_attempt,call_id,role,agent_id,conversation_id,
         instruction,semantic_version,dispatch_stage,message_id)
        VALUES (?, ?, 1, 'entry', 'entry', ?, ?, ?, 1, 'dispatched', ?)''',
        (f'entry-{message_id}', canonical(['entry']), agent_id, conversation_id, instruction, message_id))


def bind_message(db, job_id, call_id, message_id):
    attempt = attempt_for_call(db, job_id, call_id)
    row = db.execute('SELECT conversation_id,sender_id,recipient_id,status FROM workbench_messages WHERE id=?',
                     (message_id,)).fetchone()
    if (attempt is None or row is None or tuple(row) !=
            (attempt['conversation_id'], attempt['agent_id'], 'user', 'pending')):
        raise ValueError('Attempt dispatch message mismatch')
    changed = db.execute("""UPDATE collab_attempts SET message_id=?,dispatch_stage='dispatched'
        WHERE job_id=? AND call_id=? AND dispatch_stage='reserved' AND message_id IS NULL AND run_id IS NULL""",
        (message_id, job_id, call_id)).rowcount
    if changed != 1:
        raise ValueError('Attempt already dispatched; original message cannot be replaced')


def bind_run(db, job_id, call_id, message_id, run_id):
    changed = db.execute("""UPDATE collab_attempts SET run_id=?,dispatch_stage='admitted'
        WHERE job_id=? AND call_id=? AND message_id=? AND dispatch_stage='dispatched' AND run_id IS NULL""",
        (run_id, job_id, call_id, message_id)).rowcount
    if changed != 1:
        raise ValueError('Attempt already admitted or dispatch binding missing; no replay')


def current_attempt(db, attempt):
    latest = db.execute('''SELECT max(target_attempt) FROM collab_attempts
        WHERE job_id=? AND logical_task_key=?''', (attempt['job_id'], attempt['logical_task_key'])).fetchone()[0]
    return latest == attempt['target_attempt']


def settle_task(db, job_id, call_id, state, result):
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None or attempt['original_task_id'] is None or not current_attempt(db, attempt):
        return
    db.execute("""UPDATE collab_tasks SET state=?,result=?
        WHERE job_id=? AND task_id=? AND state='running'""",
        (state, result, job_id, attempt['original_task_id']))


def protected_attempt_run(db, attempt):
    """Return only the original run and its tracker-owned, database-bound record.

    This does not imply current dispatch permission, exit or side-effect safety.
    All readers use the same provenance checks on Row and plain tuple connections.
    """
    cursor = db.execute('SELECT * FROM execution_runs WHERE run_id=?', (attempt['run_id'],))
    row = cursor.fetchone()
    if row is None:
        return None, None
    run = dict(zip((column[0] for column in cursor.description), row))
    try:
        protected = json.loads(run['config_snapshot']).get('collaboration_startup')
        physical = database_identity(db)
        identity = list(physical) if physical is not None else None
    except (ValueError, TypeError, AttributeError, OSError):
        return None, None
    expected = dict(version=1, job_id=attempt['job_id'], call_id=attempt['call_id'],
        message_id=attempt['message_id'], run_id=attempt['run_id'], instance_id=run['instance_id'],
        database_identity=identity, attempt_semantic_version=attempt['semantic_version'],
        logical_task_key=attempt['logical_task_key'], target_attempt=attempt['target_attempt'])
    if (not isinstance(protected, dict) or identity is None
            or any(protected.get(key) != value for key, value in expected.items())
            or run['source_kind'] != 'collaboration'
            or (run['source_job_id'], run['source_call_id'], run['source_message_id']) !=
               (attempt['job_id'], attempt['call_id'], attempt['message_id'])
            or run['agent_id'] != attempt['agent_id'] or run['conversation_id'] != attempt['conversation_id']
            or protected.get('planning_entry') is not (attempt['role'] == 'entry')
            or type(protected.get('fence')) is not int or protected['fence'] <= 0):
        return None, None
    return run, protected


def execution_summary(db, job_id):
    """Freeze tracker facts for review, without granting dispatch or completion.

    Historical exits use their original binding, not a later domain's fence.
    Unbound role continuations are excluded: the review being reserved has not
    started yet and is not an unanswered exit question about the original tasks.
    """
    rows = []
    for record in db.execute('''SELECT * FROM collab_attempts WHERE job_id=?
            AND (run_id IS NOT NULL OR original_task_id IS NOT NULL) ORDER BY rowid''', (job_id,)):
        attempt = dict(record)
        item = {key: attempt[key] for key in (
            'job_id', 'logical_task_key', 'original_task_id', 'target_attempt',
            'call_id', 'message_id', 'run_id', 'agent_id', 'conversation_id', 'role')}
        item.update(identity_verified=False, run_state='unknown',
                    exit_evidence='unknown', exit_confirmed=False)
        rows.append(item)
        if attempt['run_id'] is None or attempt['semantic_version'] != SEMANTIC_VERSION:
            continue
        run, protected = protected_attempt_run(db, attempt)
        if protected is None:
            continue
        item.update(identity_verified=True, instance_id=run['instance_id'],
                    fence=protected['fence'], run_state=run['state'])
        terminal = run['state'] in {'completed', 'failed', 'cancelled'}
        if terminal and protected.get('exit_evidence') == 'confirmed' and run['exit_confirmed'] == 1:
            item.update(exit_evidence='confirmed', exit_confirmed=True)
        elif (run['state'] in {'failed', 'cancelled'} and run['exit_confirmed'] == 0
              and protected.get('exit_evidence') == 'not_started'
              and protected.get('pid') is None and protected.get('created_filetime') is None
              and protected.get('resume') == 'not_requested'):
            item['exit_evidence'] = 'not_started'
        domain = db.execute('''SELECT state,owner_run_id,instance_id,fence FROM execution_domains
            WHERE agent_id=? AND conversation_id=?''',
            (attempt['agent_id'], attempt['conversation_id'])).fetchone()
        item['domain'] = dict(domain) if domain else None
        snapshot = json.loads(run['config_snapshot'])  # Provenance checked above.
        timing = snapshot.get('r6_timing')
        if isinstance(timing, dict) and timing.get('clock') == 'monotonic_ns':
            item['r6_timing'] = dict(clock='monotonic_ns', **{
                key: timing[key] for key in ('resumed_after_ns', 'last_alive_ns', 'exit_observed_ns')
                if type(timing.get(key)) is int and timing[key] >= 0})
        progress = snapshot.get('r7_progress')
        if isinstance(progress, dict):
            # No assistant text or general configuration enters the system summary.
            summary = {key: progress[key] for key in ('closed', 'dropped') if key in progress}
            for key in ('first_visible', 'last_visible'):
                receipt = progress.get(key)
                if isinstance(receipt, dict):
                    summary[key] = {name: receipt[name] for name in ('seq', 'alive_ns') if name in receipt}
            summary['events'] = [{key: event[key] for key in (
                'seq', 'observed_ns', 'source_type', 'source_id', 'source_sha256', 'preview_truncated')
                if key in event} for event in progress.get('events', []) if isinstance(event, dict)]
            item['r7_progress'] = summary
    return dict(version=1, source='execution_runs.config_snapshot.collaboration_startup', runs=rows)


def record_receipt_check(db, job_id, call_id, trace):
    """The first rejected check is evidence, never a retry or a new task result."""
    if trace is not None and 'gate' in trace:
        fields = ('role', 'finals', 'marker', 'conversion', 'blocks', 'gate',
                  'files_unknown', 'reads', 'writes', 'refused')
        summary = {key: trace[key] for key in fields if key in trace}
        if trace['gate'] == 'file_evidence':
            for key in ('channel_ready', 'grok_search', 'grok_partial', 'grok_use'):
                if trace.get(key) is True:
                    summary[key] = True
        record_evidence(db, job_id, call_id, stage='receipt_check', source='managed.v1',
                        classification=trace['gate'], reason=canonical(summary))


def matches_attempt_details(attempt, details):
    """Match the immutable links emitted by record_evidence, without trusting JSON coercion."""
    if not isinstance(details, dict) or not attempt:
        return False
    process = details.get('process')
    if (not isinstance(process, dict) or process.get('identity_verified') is not True
            or not isinstance(attempt['run_id'], str) or not attempt['run_id']
            or process.get('run_id') != attempt['run_id']):
        return False
    keys = ('semantic_version', 'job_id', 'logical_task_key', 'original_task_id',
            'target_attempt', 'call_id', 'message_id')
    return all(key in details and type(details[key]) is type(attempt[key])
               and details[key] == attempt[key] for key in keys)


def verified_failure_exit(db, attempt, records, *, mode):
    """Check failed-run provenance for display. None denotes a pre-launch failure."""
    from .collaboration_protocol import strict_object
    from workbench.execution.recovery import terminal_source

    # Reuse the original database, unique producer, release and revocation checks.
    run = terminal_source(db, attempt['job_id'], attempt['call_id'], attempt['message_id'])
    snapshot = strict_object(run['config_snapshot'])
    start, identity = snapshot['collaboration_startup'], snapshot['execution_identity']
    recovery = snapshot.get('recovery_result', {})
    fence, = db.execute("""SELECT fence FROM execution_domains
        WHERE agent_id=:agent_id AND conversation_id=:conversation_id""", attempt).fetchone()
    launched = mode is not None
    exit_kind = 'confirmed' if launched else 'not_started'
    role = 'entry' if json.loads(attempt['logical_task_key'])[0] == 'clarify' else attempt['role']
    if (run['state'] != 'failed' or run['cancel_requested'] or run['exit_confirmed'] != int(launched)
            or snapshot.get('member_role', role) != role
            or start.get('agent_id', attempt['agent_id']) != attempt['agent_id']
            or start.get('conversation_id', attempt['conversation_id']) != attempt['conversation_id']
            or type(fence) is not int or fence < start['fence']
            or any(type(start[k]) is not int for k in ('version','attempt_semantic_version','message_id','target_attempt'))
            or not all(type(n) is int for n in start['database_identity'])
            or recovery.get('dispatch_allowed', True) is not True
            or recovery.get('identity_rejected', False) is not False):
        return False
    # Some original runs carry no native process metadata. They still require
    # an explicit, consistent exit and matching null identity on both receipts.
    if launched:
        untracked = (mode == 'write' and 'member_role' not in snapshot and 'member_files_mode' not in snapshot
                     and start['resume'] == 'not_requested' and start['pid'] is None
                     and start['created_filetime'] is None)
        if not untracked and (start['resume'] != 'succeeded' or 'member_role' not in snapshot
                              or snapshot['member_files_mode'] != mode
                              or any(type(start[k]) is not int or start[k] <= 0 for k in ('pid', 'created_filetime'))):
            return False
    terminal = dict(fence=start['fence'], exit_evidence=exit_kind, outcome='failed')
    if any(canonical({k: part[k] for k in terminal}) != canonical(terminal) for part in (start, identity)):
        return False
    fields = ('pid', 'created_filetime', 'resume', 'fence', 'instance_id', 'database_identity')
    expected = canonical([start[k] for k in fields])
    # Rule loading may have recorded its first fact before the process exited.
    exits = (exit_kind,) if mode == 'write' else ('unknown', exit_kind)
    for record in records:
        process = record['process']
        if (not matches_attempt_details(attempt, record)
                or process['evidence_source'] != 'execution_runs.config_snapshot.collaboration_startup'
                or canonical([process[k] for k in fields]) != expected
                or process['exit_evidence'] not in exits):
            return False
    return records[-1]['process']['exit_evidence'] == exit_kind


def record_evidence(db, job_id, call_id, *, stage, source, classification, reason=''):
    """Append the first fact at each stage; never upgrade unknown side effects."""
    from workbench.execution.recovery import revoked
    if revoked(db, job_id=job_id):
        return False
    attempt = attempt_for_call(db, job_id, call_id)
    if attempt is None:
        return False  # Old records are not assigned a guessed task or attempt.
    process = dict(run_id=attempt['run_id'], exit_evidence='unknown', pid=None,
                   created_filetime=None, resume='unknown', identity_verified=False,
                   evidence_source='execution_runs.config_snapshot.collaboration_startup')
    run, protected = protected_attempt_run(db, attempt)
    if protected is not None:
        process.update(identity_verified=True, database_identity=protected['database_identity'],
                       instance_id=run['instance_id'], fence=protected['fence'])
        for key in ('exit_evidence', 'pid', 'created_filetime', 'resume'):
            if key in protected:
                process[key] = protected[key]
    details = dict(semantic_version=SEMANTIC_VERSION, job_id=job_id,
        logical_task_key=attempt['logical_task_key'], original_task_id=attempt['original_task_id'],
        target_attempt=attempt['target_attempt'], call_id=call_id,
        message_id=attempt['message_id'], process=process,
        file_changes='unknown', external_effects='unknown', retry_allowed=False, rollback=False)
    cursor = db.execute('''INSERT OR IGNORE INTO collab_attempt_evidence
        (job_id,logical_task_key,target_attempt,stage,source,classification,reason,created_at,details_json)
        VALUES (?,?,?,?,?,?,?,?,?)''', (job_id, attempt['logical_task_key'], attempt['target_attempt'],
        stage, source, classification, str(reason)[:4000],
        datetime.now(timezone.utc).isoformat(timespec='microseconds'), canonical(details)))
    return cursor.rowcount == 1
