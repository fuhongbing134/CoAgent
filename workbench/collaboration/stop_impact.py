"""Compute a single job's cancellation scope on the same snapshot as the card or decision."""

import hmac

from workbench.collaboration import interrupted_receipts, production_deadline
from workbench.collaboration.attempt_identity import (
    SEMANTIC_VERSION, attempt_for_call, canonical, current_attempt, matches_attempt_details, protected_attempt_run,
    require_job_identity)
from workbench.collaboration.collaboration_protocol import strict_object
from workbench.collaboration.waiting_scope import decode_questions
from workbench.execution.recovery import require_job_open, revoked
from workbench.execution.stop_scope import StopConflict, domain_released
from workbench.execution.stop_start_arbitration import collaboration_runs_released


class StopDecision:
    """Request-local only. Hand pre-admission references to this commit's notifier."""

    def __init__(self, view, proof):
        self.view = view
        self.proof = proof
        self.originals = {}


def _require(condition):
    if not condition:
        raise StopConflict('协作归属、状态或影响范围已变化，请重新核对原任务。')


def _message(db, call, attempt, local):
    """Prove the pending message slot even before its execution is admitted."""
    mid, room, agent = attempt['message_id'], attempt['conversation_id'], attempt['agent_id']
    if mid is None:
        # No message has been created. The reservation itself is the target.
        _require(attempt['dispatch_stage'] == 'reserved' and attempt['run_id'] is None)
        return None, None
    msg = db.execute("""SELECT conversation_id,sender_id,recipient_id,status,created_at
        FROM workbench_messages WHERE id=?""", (mid,)).fetchone()
    _require(msg and tuple(msg[:3]) == (room, agent, 'user') and not revoked(db, message_id=mid))
    rows = db.execute('SELECT run_id FROM execution_runs WHERE source_message_id=?', (mid,))
    _require([r[0] for r in rows] == ([attempt['run_id']] if attempt['run_id'] else []))
    if local:
        pair = None if call['role'] == 'entry' else (attempt['job_id'], call['call_id'])
        _require(local.message_id == mid and local.room == room
                 and local.agent == agent and local.pair == pair)
    if not attempt['run_id'] and call['state'] == 'reserved':
        # No producer is not proof of ownership. Require the original live
        # dispatch, including its creation identity and registration generation.
        _require(msg['status'] == 'pending' and local and local.nonce
                 and local.source == (*msg[:3], msg['created_at']) and local.token is None)
        return msg['status'], local.nonce
    return msg['status'], None


def _released_call(db, run, original, identity):
    """Both card and message need the same terminal and original exit evidence."""
    return (identity.get('outcome') == original.get('outcome') == run['state']
            and identity.get('exit_evidence') == original.get('exit_evidence')
            == ('confirmed' if run['exit_confirmed'] else 'not_started')
            and identity.get('fence') == original['fence']
            and domain_released(db, run, identity.get('fence'))
            and collaboration_runs_released(db, run['source_job_id'], run['source_call_id']))


def stopped_reply_released(db, run, identity):
    """Resolve a cancelled reply without rewriting its original execution."""
    attempt = attempt_for_call(db, run['source_job_id'], run['source_call_id'])
    if not attempt or attempt['run_id'] != run['run_id'] or attempt['semantic_version'] != SEMANTIC_VERSION:
        return False
    _, original = protected_attempt_run(db, attempt)
    if not original or not _released_call(db, run, original, identity):
        return False
    if run['state'] == 'cancelled':
        return run['cancel_requested'] == 1
    # Dispatch can finish before reception. The stop then cancels the reserved
    # business call, while the completed execution keeps its own terminal state.
    if run['state'] != 'completed' or run['cancel_requested']:
        return False
    return db.execute("""SELECT 1 FROM collab_calls c JOIN collab_bindings b USING(job_id)
        JOIN collab_events e USING(job_id) JOIN collab_jobs j USING(job_id)
        JOIN collab_lifecycle l USING(job_id)
        WHERE c.job_id=? AND c.call_id=? AND c.role=? AND c.agent_id=? AND c.state='cancelled'
          AND b.conversation_id=? AND e.state IN ('pending','claimed','done')
          AND ((j.stopped=1 AND e.kind='cancel_then_stop')
            OR (l.phase='failed' AND e.kind='cancel_then_cleanup'))""",
        (attempt['job_id'], attempt['call_id'], attempt['role'],
         attempt['agent_id'], attempt['conversation_id'])).fetchone() is not None


def _execution(db, attempt, local):
    if not attempt['run_id']:
        return False, None
    run, original = protected_attempt_run(db, attempt)
    _require(original and not revoked(db, run_id=run['run_id']))
    token = (run['run_id'], run['instance_id'], original['fence'])
    if local and local.token:
        _require(local.token == token)
    snapshot = strict_object(run['config_snapshot'])
    identity = snapshot.get('execution_identity')
    _require(isinstance(identity, dict))
    live = run['state'] in ('pending', 'running', 'quiescing')
    if live:
        _require(type(identity.get('fence')) is int and identity['fence'] == original['fence'])
        domain = db.execute("""SELECT owner_run_id,instance_id,fence FROM execution_domains
            WHERE conversation_id=? AND agent_id=? AND state!='idle'""",
            (attempt['conversation_id'], attempt['agent_id'])).fetchone()
        _require(domain and tuple(domain) == token)
    else:
        _require(_released_call(db, run, original, identity))
    return live, (*token, run['state'], run['cancel_requested'], run['exit_confirmed'])


def _check_delegation(db, job, plan, entry, historical):
    """Only a received clarification of the system placeholder can change owner."""
    _require(entry is not None)
    agent = entry['agent_id']
    placeholder = interrupted_receipts.clarification_plan(agent)
    registered = db.execute("SELECT payload FROM collab_calls WHERE job_id=? AND call_id='entry'",
                            (job,)).fetchone()
    payload = strict_object(registered[0])
    _require(payload['status'] in ('waiting_user', 'blocked') and payload['plan'] == placeholder)
    decisions = db.execute("""SELECT a.call_id, c.payload, e.details_json, m.status
        FROM collab_attempt_evidence e JOIN collab_attempts a USING(job_id,logical_task_key,target_attempt)
        JOIN collab_calls c USING(job_id,call_id) JOIN workbench_messages m ON m.id=a.message_id
        WHERE e.job_id=? AND e.stage='reception' AND e.source='collaboration_replan'
        AND e.classification='accepted' AND c.state='completed'""", (job,))
    for attempt in historical.values():
        _require(attempt['agent_id'] == agent and attempt['original_task_id'] is None
                 and interrupted_receipts.clarifies(attempt['logical_task_key'], placeholder))
    delegated = False
    for key, body, details, status in decisions:
        _require(key in historical and status == 'completed'
                 and matches_attempt_details(historical[key], strict_object(details)))
        answer = strict_object(body)
        if 'plan' in answer:
            offered = answer['plan']
            _require(not delegated and answer['status'] != 'completed'
                     and all(offered[k] == plan[k] for k in ('owner_id', 'final_responder_id'))
                     and all(t in plan['tasks'] for t in offered['tasks']))
            delegated = True
    _require(delegated)


def _calls(db, job_id, view, plan, originals=None):
    """Cross-check both directions. A job ID or local message map alone is insufficient."""
    room = view.room
    calls = {r['call_id']: r for r in db.execute(
        'SELECT call_id,role,agent_id,state FROM collab_calls WHERE job_id=?', (job_id,))}
    attempts = {r['call_id']: r for r in db.execute(
        'SELECT * FROM collab_attempts WHERE job_id=?', (job_id,))}
    bound = {a['message_id'] for a in attempts.values() if a['message_id'] is not None}
    local = view.registrations(job_id, bound)
    # A local dispatch for this job that disappeared from its durable binding
    # is itself a conflict, even if its replacement has no producer yet.
    _require(local.keys() <= bound)
    runs = {r[0] for r in db.execute(
        'SELECT run_id FROM execution_runs WHERE source_job_id=?', (job_id,))}
    _require(runs == {a['run_id'] for a in attempts.values() if a['run_id']})
    if job_id.startswith('entry-') or 'entry' in attempts:
        entry = attempts.get('entry')
        _require(entry and entry['run_id'] and job_id == f"entry-{entry['message_id']}"
                 and entry['role'] == 'entry'
                 and entry['logical_task_key'] == canonical(['entry'])
                 and db.execute("""SELECT 1 FROM collaboration_entry_results
                     WHERE message_id=? AND conversation_id=?""", (entry['message_id'], room)).fetchone())
    active, related, facts = [], [], []
    historical = {}
    for key in sorted(calls.keys() | attempts.keys()):
        call, attempt = calls.get(key), attempts.get(key)
        _require(call and attempt and attempt['semantic_version'] == SEMANTIC_VERSION
                 and attempt['conversation_id'] == room
                 and (call['role'], call['agent_id']) == (attempt['role'], attempt['agent_id']))
        mid, agent = attempt['message_id'], attempt['agent_id']
        role = call['role']
        if role == 'entry':
            _require(key == 'entry' and call['state'] == 'completed')
        elif role == 'collaborator':
            _require(attempt['logical_task_key'] == canonical(['task', attempt['original_task_id']]))
        elif role == 'final':
            _require(agent == plan['final_responder_id'] and attempt['logical_task_key'] == canonical(['final'])
                     and attempt['original_task_id'] is None)
        else:
            _require(role == 'owner')
            if agent != plan['owner_id']:
                historical[key] = attempt
        status, nonce = _message(db, call, attempt, local.get(mid))
        if nonce:
            _require(local[mid].slot.get('dispatch_nonce') == nonce)
            if originals is not None:
                originals[mid] = local[mid]
        if mid is not None:
            related.append(mid)
        live, run_fact = _execution(db, attempt, local.get(mid))
        if call['state'] == 'reserved' or live:
            _require(role != 'entry' and key not in historical and current_attempt(db, attempt))
            if call['role'] == 'collaborator':
                _require(any(t['task_id'] == attempt['original_task_id'] and t['agent_id'] == agent
                             for t in plan['tasks']))
            active.append((agent, mid, attempt['original_task_id']))
        facts.append((tuple(call), attempt['logical_task_key'], attempt['target_attempt'],
                      mid, status, nonce, run_fact))
    if historical:
        _check_delegation(db, job_id, plan, attempts.get('entry'), historical)
    return facts, related, active


def _same_question(db, deadline, current):
    published = deadline['question_json']
    original, scope = decode_questions(published)
    if not original:
        return False
    if scope:
        strict_object(published)  # Ambiguous fields cannot identify the original issue.
        if scope['source_call_id'] != deadline['generation']:
            return False
    if published == current:
        return True
    # An append deliberately revokes independence while preserving the issue.
    # Do not accept a changed list, a new scope, or a missing append receipt.
    if not scope or decode_questions(current) != (original, None):
        return False
    for body, content in db.execute("""SELECT o.body,u.content FROM collab_user_updates u
            JOIN collab_operations o USING(job_id,operation_id) WHERE u.job_id=?""",
            (deadline['job_id'],)):
        operation = strict_object(body)
        if operation.get('action') == 'append' and operation.get('content') == content and content.strip():
            return True
    return False


def offer(db, job_id, view, clock, *, originals=None):
    """The UI receives numbers, names and an opaque proof, never task material."""
    view.require_database(db)
    require_job_open(db, job_id)
    require_job_identity(db, job_id)
    job = db.execute("""SELECT j.rowid,j.plan,j.stopped,b.conversation_id,l.phase,l.questions,
                       l.used,l.round_limit FROM collab_jobs j JOIN collab_bindings b USING(job_id)
                       JOIN collab_lifecycle l USING(job_id) WHERE j.job_id=?""", (job_id,)).fetchone()
    _require(job and job['conversation_id'] == view.room and not job['stopped'])
    phase = job['phase']
    _require(phase in {'working', 'blocked', 'waiting_user', 'final_ready', 'final_delivery', 'failed'})
    plan = strict_object(job['plan'])
    tasks = [tuple(t) for t in db.execute("""SELECT task_id,agent_id,state,batch_id
        FROM collab_tasks WHERE job_id=? ORDER BY task_id""", (job_id,))]
    _require([(t[0], t[1]) for t in tasks] == sorted((t['task_id'], t['agent_id']) for t in plan['tasks']))
    events = [tuple(e) for e in db.execute("""SELECT operation_id,kind FROM collab_events
        WHERE job_id=? AND state IN ('pending','claimed') ORDER BY rowid""", (job_id,))]
    _require(not any(kind.startswith('cancel_then_') for _, kind in events))
    calls, related, active = _calls(db, job_id, view, plan, originals)
    cleanup = phase == 'failed'
    if cleanup:
        _require(active)
    else:
        bound = {task for _, _, task in active}
        _require(all(t[2] != 'running' or t[0] in bound for t in tasks))
    deadline = production_deadline.question(db, job_id)
    waiting = deadline and deadline['decision'] == 'pending'
    # Never retire an older or foreign question alongside the one on this card.
    _require(db.execute("""SELECT count(*) FROM collab_deadline_questions
        WHERE job_id=? AND decision='pending'""", (job_id,)).fetchone()[0] == int(bool(waiting)))
    answered = False
    if waiting:
        # A failed independent call can outlive its question. The original
        # clock stays in the proof but does not gate cleanup or reopen a reply.
        _require(deadline['conversation_id'] == view.room and (cleanup or phase == 'waiting_user')
                 and _same_question(db, deadline, job['questions']))
        if not cleanup:
            now = clock()
            answered, deferred = production_deadline.pending_answer(db, deadline, now)
            _require(deferred or not production_deadline.expiration_proven(deadline, now))
    question = (deadline['generation'], deadline['decision'], deadline['deadline_ms'],
                deadline['question_json'], answered) if deadline else None
    updates = [r[0] for r in db.execute(
        'SELECT operation_id FROM collab_operations WHERE job_id=? ORDER BY rowid', (job_id,))]
    kind = 'cleanup' if cleanup else 'stop'
    pending = [] if cleanup else [t[0] for t in tasks
                                  if t[0] != '__clarify_entry__' and t[2] in ('queued', 'pending', 'review')]
    impact = view.sign(tuple(job), tasks, calls, question, events, updates)
    return dict(kind=kind, proof=view.sign(kind, job_id, impact) + impact,
                members=sorted({a for a, _, _ in active}), pending=pending, message_ids=related,
                waiting=phase == 'waiting_user' and not answered, answered=answered, active=len(active),
                # Only unfinished original messages may need closing at commit.
                pending_messages=[mid for _, mid, _ in active if mid is not None])


def check_target(expected, action, job_id, room):
    view, proof = expected.view, expected.proof
    # Reject a forged target before touching that job's arbitration object.
    _require(view.room == room and len(proof) == 128
             and hmac.compare_digest(view.sign(action, job_id, proof[64:]), proof[:64]))


def recheck(db, job_id, expected, clock):
    try:
        result = offer(db, job_id, expected.view, clock, originals=expected.originals)
        _require(hmac.compare_digest(result['proof'], expected.proof))
        return result['pending_messages']
    except (KeyError, TypeError, ValueError) as error:
        raise StopConflict('协作已变化，请重新查看原任务。') from error


def present(db, result, view, clock):
    phase, job_id = result['state']['phase'], result['state']['job_id']
    if result['management_closed']:
        return
    if phase in {'failed', 'stopped'}:
        kind = 'cancel_then_cleanup' if phase == 'failed' else 'cancel_then_stop'
        event = next((e for e in result['events'] if e['kind'] == kind and e['state'] != 'cancelled'), None)
        if event or (phase == 'failed' and not result['cleanup_pending']):
            try:
                view.require_database(db)
                require_job_identity(db, job_id)
                _, _, active = _calls(db, job_id, view, result['plan'])
            except (ValueError, KeyError, TypeError, RuntimeError):
                if event:
                    result['stop_outcome'] = 'unconfirmed'
                else:
                    result['stop_unavailable'] = True
                return
            if event:
                released = event['state'] == 'done' and not active
                result['stop_outcome'] = 'released' if released else 'unconfirmed'
                if active:
                    result['stop_pending_members'] = sorted({a for a, _, _ in active})
            return
    if phase in {'completed', 'interrupted', 'stopped', 'quiescing'}:
        return
    try:
        control = offer(db, job_id, view, clock)
    except (ValueError, KeyError, TypeError, RuntimeError):
        result['stop_unavailable'] = True
    else:
        del control['pending_messages']
        result['stop_control'] = control
