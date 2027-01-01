"""Settle a pending message only with a verified request and original exit evidence."""

import json

from workbench.execution.recovery import RecoveryConflict, terminal_source
from . import member_scope
from .attempt_identity import canonical, matches_attempt_details, validate_attempt
from .collaboration_protocol import STATUSES, strict_object, validate_plan


def _matches(record, expected):
    # JSON booleans and integers compare equal in Python. They are distinct
    # evidence types, including when nested in a database identity.
    return canonical({key: record[key] for key in expected}) == canonical(expected)


def _confirmed(db, job, call, agent, room, role, mid, *, clarifying=False):
    """Verify a historical producer, never consume a retry or a current grant."""
    attempt = validate_attempt(db, job_id=job, call_id=call, agent_id=agent,
                               conversation_id=room, role=role, message_id=mid,
                               planning_entry=role == 'entry')
    if db.execute("""SELECT count(*) FROM execution_runs
                     WHERE source_job_id=? AND source_call_id=?""", (job, call)).fetchone()[0] != 1:
        return False
    run = terminal_source(db, job, call, mid)
    snapshot = strict_object(run['config_snapshot'])
    start = snapshot['collaboration_startup']
    identity = snapshot['execution_identity']
    recovery = snapshot.get('recovery_result', {})
    fence, = db.execute('SELECT fence FROM execution_domains WHERE agent_id=? AND conversation_id=?',
                        (agent, room)).fetchone()
    # terminal_source verifies the physical database, unique message and
    # release. "not_started" also qualifies for release, not for this repair.
    if (run['exit_confirmed'] != 1 or snapshot['member_role'] != ('entry' if clarifying else role)
            or start.get('agent_id', agent) != agent or start.get('conversation_id', room) != room
            or type(fence) is not int or fence < start['fence']
            or recovery.get('dispatch_allowed', True) is not True
            or recovery.get('identity_rejected', False) is not False
            or any(type(start[k]) is not int for k in ('version', 'attempt_semantic_version',
                                                        'target_attempt', 'message_id'))):
        return False
    exit_fact = dict(exit_evidence='confirmed', outcome=run['state'], fence=start['fence'])
    if not _matches(start, exit_fact) or not _matches(identity, exit_fact):
        return False
    # Earlier "unknown" may have been followed by confirmation on this token.
    # Match the one final exit fact, not arbitrary progress or session history.
    (source, classification, raw), = db.execute("""SELECT source,classification,details_json
        FROM collab_attempt_evidence WHERE job_id=? AND logical_task_key=?
            AND target_attempt=1 AND stage='exit:confirmed'""",
        (job, attempt['logical_task_key'])).fetchall()
    if source != 'execution_tracking' or classification != run['state']:
        return False
    details = strict_object(raw)
    process = {key: start[key] for key in ('database_identity', 'instance_id', 'fence',
                                          'exit_evidence', 'pid', 'created_filetime', 'resume')}
    process['evidence_source'] = 'execution_runs.config_snapshot.collaboration_startup'
    return matches_attempt_details(attempt, details) and _matches(details['process'], process)


def clarification_plan(recipient):
    return dict(owner_id=recipient, final_responder_id=recipient, tasks=[
        dict(task_id='__clarify_entry__', agent_id=recipient,
             instruction='等待澄清后重新理解分工', depends_on=[])])


def clarifies(key, placeholder):
    value = json.loads(key)
    # continuation_key emits canonical JSON. Re-encoding also rejects keys
    # containing duplicate fields, before either role can be inferred.
    if (canonical(value) != key or not isinstance(value, list) or len(value) != 2
            or value[0] not in ('owner', 'clarify') or not isinstance(value[1], dict)):
        raise ValueError('Invalid owner continuation')
    kind, context = value
    if (context.keys() != {'plan', 'tasks', 'updates', 'targets'}
            or not isinstance(context['updates'], list) or not isinstance(context['targets'], list)
            or not all(isinstance(t, str) for t in context['targets'])
            or not all(isinstance(u, dict) and u.keys() == {'operation_id', 'content'}
                       and all(isinstance(v, str) for v in u.values()) for u in context['updates'])):
        raise ValueError('Invalid continuation context')
    if kind == 'owner':
        return False
    if (context['plan'] != placeholder or not context['updates']
            or context['tasks'] != [['__clarify_entry__', 'pending', '']]):
        raise ValueError('Invalid clarification context')
    return True


def _effective_plan(db, row, recipient, registered, original, registry):
    """Return the first business plan, or the verified system placeholder.

    User updates and later owner decisions can append work. A clarification
    replacing the system placeholder is the only change of registered roles.
    """
    plan = registered['plan']
    validate_plan(plan, registry)
    if original['status'] not in STATUSES or original['status'] != registered['status']:
        return None
    if 'plan' in original:
        validate_plan(original['plan'], registry)
        if original['plan'] != plan or any(t['task_id'] == '__clarify_entry__' for t in plan['tasks']):
            return None
        return plan

    placeholder = clarification_plan(recipient)
    if original['status'] not in ('waiting_user', 'blocked') or plan != placeholder:
        return None

    # replan() atomically records the accepted decision and its new plan.
    # A question without a plan leaves the placeholder for the next answer.
    job, room = row['job_id'], row['conversation_id']
    decisions = db.execute("""SELECT a.*,c.payload,c.agent_id AS producer,c.role AS producer_role,
        c.state,m.status,m.sender_id,m.recipient_id,m.conversation_id AS room,e.details_json
        FROM collab_attempt_evidence e
        LEFT JOIN collab_attempts a USING(job_id,logical_task_key,target_attempt)
        LEFT JOIN collab_calls c USING(job_id,call_id)
        LEFT JOIN workbench_messages m ON m.id=a.message_id
        WHERE e.job_id=? AND e.stage='reception' AND e.source='collaboration_replan'
          AND e.classification='accepted' ORDER BY a.message_id""", (job,))
    for attempt in decisions:
        if (plan != placeholder or attempt['producer'] != recipient or attempt['producer_role'] != 'owner'
                or attempt['state'] != 'completed' or attempt['status'] != 'completed'
                or attempt['sender_id'] != recipient or attempt['recipient_id'] != 'user'
                or attempt['room'] != room or attempt['message_id'] >= row['message_id']
                or not clarifies(attempt['logical_task_key'], placeholder)
                or not matches_attempt_details(attempt, strict_object(attempt['details_json']))
                or not _confirmed(db, job, attempt['call_id'], recipient, room, 'owner',
                                  attempt['message_id'], clarifying=True)):
            return None
        answer = strict_object(attempt['payload'])
        if answer['status'] not in STATUSES:
            return None
        if 'plan' not in answer:
            if answer['status'] not in ('waiting_user', 'blocked'):
                return None
            continue
        plan = answer['plan']
        direct = answer['status'] == 'completed'
        validate_plan(plan, registry, allow_empty=direct)
        if direct:
            if plan['owner_id'] != recipient or plan['tasks']:
                return None
            plan = dict(placeholder, final_responder_id=plan['final_responder_id'])
        elif any(t['task_id'] == '__clarify_entry__' for t in plan['tasks']):
            return None
    return plan


def _request(db, row):
    """Match the receipt to the actual initiating pair. The owner can differ."""
    audience = strict_object(row['audience'])
    receipt = strict_object(row['receipt'])
    members = audience['members']
    generations = audience['generations']
    if (audience['room_mode'] not in ('none', 'read', 'project')
            or type(audience['room_revision']) is not int or not 0 <= audience['room_revision'] < 2**63
            or (audience['room_revision'] == 0 and audience['room_mode'] != 'none')
            or not isinstance(audience['revision'], str) or not audience['revision']
            or not isinstance(members, list) or len(members) != len(set(members))
            or not isinstance(generations, list) or len(generations) != len(members)
            or not all(isinstance(v, str) and v for v in generations)
            or row['agent_id'] not in members):
        return False
    job, room = row['job_id'], row['conversation_id']
    (recipient, mid), = receipt['assistant_message_ids'].items()
    uid = receipt['user_message_id']
    if (receipt['status'] != 'accepted' or receipt['conversation_id'] != room
            or receipt['recipients'] != [recipient] or recipient not in members
            or type(mid) is not int or type(uid) is not int or not 0 < uid < mid
            or job != f'entry-{mid}'):
        return False
    # submit_message writes the user row and its sole planning recipient in
    # one transaction. Keep the full request, including all original mentions.
    pair = db.execute("""SELECT u.content,c.payload,r.payload_json FROM workbench_messages u
        JOIN workbench_messages e ON e.id=u.id+1 AND e.conversation_id=u.conversation_id
        JOIN collaboration_entry_results r ON r.message_id=e.id AND r.conversation_id=e.conversation_id
        JOIN collab_calls c ON c.job_id=? AND c.call_id='entry' AND c.role='entry'
        JOIN collab_attempts a ON a.job_id=c.job_id AND a.call_id=c.call_id
        WHERE u.id=? AND e.id=? AND u.conversation_id=? AND u.content=? AND a.instruction=u.content
          AND u.sender_id='user' AND u.recipient_id=? AND u.status='completed'
          AND e.sender_id=u.recipient_id AND e.recipient_id='user' AND e.status='completed'
          AND c.agent_id=e.sender_id AND c.state='completed' AND a.target_attempt=1""",
        (job, uid, mid, room, row['request'], recipient)).fetchone()
    if not pair:
        return False
    mentions, _ = member_scope.targets(pair[0])
    if not mentions or mentions[0] != recipient or not set(mentions) <= set(members):
        return False
    plan = strict_object(row['plan'])
    registry = member_scope.Scope(**audience).registry()
    if set(members) != {a.agent_id for a in registry.enabled_agents()}:
        return False
    validate_plan(plan, registry)
    base = _effective_plan(db, row, recipient, strict_object(pair[1]), strict_object(pair[2]), registry)
    if not base or any(plan[k] != base[k] for k in ('owner_id', 'final_responder_id')):
        return False
    tasks = {t['task_id']: t for t in plan['tasks']}
    if any(tasks.get(task['task_id']) != task for task in base['tasks']):
        return False
    role, agent = row['role'], row['agent_id']
    if role == 'collaborator':
        task = tasks[row['original_task_id']]
        if (task['agent_id'] != agent or task['instruction'] != row['instruction']
                or not db.execute("""SELECT 1 FROM collab_tasks WHERE job_id=? AND task_id=?
                    AND instruction=? AND state='cancelled' AND result=''""",
                    (job, task['task_id'], task['instruction'])).fetchone()):
            return False
    elif plan['owner_id' if role == 'owner' else 'final_responder_id'] != agent:
        return False
    clarifying = role == 'owner' and clarifies(row['logical_task_key'], base)
    if clarifying and (agent != recipient or '__clarify_entry__' not in tasks):
        return False
    return (_confirmed(db, job, 'entry', recipient, room, 'entry', mid)
            and _confirmed(db, job, row['call_id'], agent, room, role, row['message_id'],
                           clarifying=clarifying))


def close_interrupted_messages(db):
    """Called in the startup write transaction after resolving resumable cases."""
    columns = {r[1] for r in db.execute('PRAGMA table_info(shared_requests)')}
    if not {'job', 'room', 'audience', 'receipt'} <= columns:
        return
    candidates = db.execute("""SELECT m.id FROM workbench_messages m
        JOIN collab_attempts a ON a.message_id=m.id
        JOIN collab_calls c USING(job_id,call_id)
        JOIN collab_lifecycle l USING(job_id)
        JOIN collab_jobs j USING(job_id)
        JOIN execution_domains d ON d.agent_id=c.agent_id AND d.conversation_id=a.conversation_id
        WHERE m.status='pending' AND l.phase='interrupted' AND c.state='interrupted'
          AND c.role IN ('collaborator','owner','final') AND c.text='' AND c.payload IS NULL
          AND j.stopped=0 AND a.dispatch_stage='admitted' AND a.target_attempt=1 AND d.state='idle'
          AND NOT EXISTS (SELECT 1 FROM execution_runs other
              WHERE other.run_id!=a.run_id AND other.agent_id=c.agent_id
                AND other.conversation_id=a.conversation_id
                AND other.state NOT IN ('completed','failed','cancelled','recovery_closed'))
        """).fetchall()
    # Decode text per candidate. A damaged UTF-8 field is missing evidence,
    # while database errors must still propagate and roll back the transaction.
    factory = db.text_factory
    try:
        db.text_factory = bytes.decode
        for mid, in candidates:
            try:
                row, = db.execute("""SELECT a.job_id,a.call_id,c.agent_id,b.conversation_id,c.role,
                    a.message_id,a.logical_task_key,a.original_task_id,a.instruction,s.audience,s.receipt,j.plan,j.request
                    FROM collab_attempts a JOIN collab_calls c USING(job_id,call_id)
                    JOIN collab_jobs j USING(job_id)
                    JOIN collab_bindings b ON b.job_id=a.job_id AND b.conversation_id=a.conversation_id
                    JOIN shared_requests s ON s.job=a.job_id
                    WHERE a.message_id=? AND s.room=b.conversation_id
                      AND (SELECT count(*) FROM shared_requests WHERE job=a.job_id)=1""", (mid,)).fetchall()
                if not _request(db, row):
                    continue
            except (RecoveryConflict, ValueError, KeyError, IndexError, TypeError, AttributeError, RecursionError):
                continue
            # Do not run the cancellation or reception path on late duplicates.
            db.execute("""UPDATE workbench_messages SET status='failed',content=?
                          WHERE id=? AND status='pending'""",
                       ('协作回复接收前中断。请核对原运行和已有操作，避免重复执行。', mid))
    finally:
        db.text_factory = factory
