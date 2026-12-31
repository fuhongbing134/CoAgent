"""R5 explicit owner decisions, within existing caller transactions only.

Task failure, prose and elapsed time do not imply that recovery is closed.
No function here starts a process, retries work or changes the schema.
"""

import json

from workbench.collaboration.attempt_identity import attempt_for_call, current_attempt
from workbench.collaboration.collaboration_protocol import normalize_owner_plan, MISSING_PLAN, validate_payload
from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED, decode_questions
from workbench.execution.stop_start_arbitration import collaboration_runs_released

OPERATION_PREFIX = '__r5_close__:'
ANSWER_PREFIX = '__r5_answer__:'


def _review_source(db, job_id, questions, blocked_reason):
    """A synthetic block cannot inherit an earlier question or block."""
    source = db.execute("""SELECT call_id,role,agent_id,payload FROM collab_calls WHERE job_id=?
        AND role IN ('entry','owner') AND state='completed' AND payload IS NOT NULL
        ORDER BY rowid DESC LIMIT 1""", (job_id,)).fetchone()
    if source is None:
        return None
    try:
        original = json.loads(source['payload'])
    except (ValueError, TypeError):
        return None
    status = 'blocked' if blocked_reason else 'waiting_user'
    if (not isinstance(original, dict) or original.get('status') != status
            or original.get('blocked_reason') != blocked_reason or original.get('questions') != questions):
        return None
    return source, original


def record_answer_source(db, job_id, operation_id, encoded_questions, source_call_id=None, *, blocked_reason=None):
    """Bind the accepted decision before its lifecycle fields are cleared."""
    questions, scope = decode_questions(encoded_questions)
    source_call_id = source_call_id or (scope and scope['source_call_id'])
    decision = _review_source(db, job_id, questions, blocked_reason)
    if decision is None or (source_call_id and source_call_id != decision[0]['call_id']):
        return
    body = json.dumps(dict(kind='r5_answer_source', answer_operation_id=operation_id,
                           source_call_id=decision[0]['call_id'], questions=questions,
                           blocked_reason=blocked_reason), ensure_ascii=False, sort_keys=True)
    db.execute('INSERT INTO collab_operations(job_id,operation_id,body) VALUES (?,?,?)',
               (job_id, ANSWER_PREFIX + operation_id, body))


def _answer_affected(db, job_id, life, plan):
    try:
        return _bound_answer_affected(db, job_id, life, plan)
    except (ValueError, TypeError, KeyError, IndexError):
        return set()  # Missing or corrupt provenance never grants cancellation.


def _bound_answer_affected(db, job_id, life, plan):
    if life['reason'] != ANSWER_REVIEW_REQUIRED:
        return set()
    # Find the current answer first, even if it lacks a source. A later
    # append or historical deadline receipt does not resume the owner.
    links = db.execute('''SELECT e.operation_id, o.body, a.body AS answer, u.content FROM collab_events e
        LEFT JOIN collab_user_updates u ON u.job_id=e.job_id AND u.operation_id=e.operation_id
        LEFT JOIN collab_operations a ON a.job_id=u.job_id AND a.operation_id=u.operation_id
        LEFT JOIN collab_operations o ON o.job_id=u.job_id AND o.operation_id=? || u.operation_id
        WHERE e.job_id=? AND e.kind='resume_owner' ORDER BY e.rowid DESC LIMIT 2''',
        (ANSWER_PREFIX, job_id)).fetchall()
    if not links or links[0]['body'] is None:
        return set()
    bound = json.loads(links[0]['body'])
    answer = json.loads(links[0]['answer'])
    if (bound['kind'] != 'r5_answer_source' or bound['answer_operation_id'] != links[0]['operation_id']
            or answer['action'] != 'answer' or answer['content'] != links[0]['content']
            or answer.get('question_generation', bound['source_call_id']) != bound['source_call_id']):
        return set()
    decision = _review_source(db, job_id, bound['questions'], bound.get('blocked_reason'))
    if decision is not None:
        source, original = decision
        if source['call_id'] != bound['source_call_id']:
            return set()
        # Repeated decisions may have identical text. The source must
        # postdate the previous answer even when a newer call went missing.
        if source['role'] == 'entry':
            if len(links) > 1:
                return set()
            original_plan = original.get('plan')
        else:
            attempt = attempt_for_call(db, job_id, source['call_id'])
            if attempt is None or not current_attempt(db, attempt):
                return set()
            key = json.loads(attempt['logical_task_key'])
            if len(links) > 1 and not any(u['operation_id'] == links[1]['operation_id']
                                          for u in key[1]['updates']):
                return set()
            if key[0] == 'clarify':
                # Accepted clarification replaces the sole system placeholder;
                # its explicit new plan may assign a different owner.
                prior = key[1]['plan']
                if (prior['owner_id'] != source['agent_id']
                        or len(prior['tasks']) != 1
                        or prior['tasks'][0]['task_id'] != '__clarify_entry__'):
                    return set()
                original_plan = original.get('plan')
            elif key[0] == 'owner' and source['agent_id'] == plan['owner_id']:
                original_plan = normalize_owner_plan(original.get('plan', MISSING_PLAN),
                                                      key[1]['plan'], status=original['status'])
            else:
                return set()
        if not original_plan or any(original_plan[k] != plan[k] for k in ('owner_id', 'final_responder_id')):
            return set()
        current = {t['task_id']: t for t in plan['tasks']}
        return {t['task_id'] for t in original_plan['tasks']
                if t['task_id'] != '__clarify_entry__' and current.get(t['task_id']) == t
                and t['task_id'] not in original.get('independent_task_ids', [])}
    return set()


def validate_decision(db, job_id, call, payload, life, plan, amended, expected_updates):
    """Return explicit targets, or fail before any task/call outcome changes."""
    close = payload.get('close_tasks')
    if close is None:
        return []
    attempt = attempt_for_call(db, job_id, call['call_id'])
    if (call['role'] != 'owner' or call['agent_id'] != plan['owner_id']
            or life['phase'] != 'working' or amended != plan or attempt is None
            or not current_attempt(db, attempt)):
        raise ValueError('R5 closure requires the current working owner and unchanged plan')
    updates = [dict(r) for r in db.execute('''SELECT operation_id,content
        FROM collab_user_updates WHERE job_id=? ORDER BY rowid''', (job_id,))]
    frozen = json.loads(attempt['logical_task_key'])
    if (type(expected_updates) is not int or expected_updates != len(updates)
            or frozen[0] != 'owner' or frozen[1]['updates'] != updates
            or frozen[1]['plan'] != plan):
        raise ValueError('R5 closure requires the original owner review of current user updates')
    if (db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND call_id!=? AND state='reserved'",
                   (job_id, call['call_id'])).fetchone()
            or db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('queued','running')",
                          (job_id,)).fetchone()
            or not collaboration_runs_released(db, job_id)):
        raise ValueError('R5 closure waits for original run exit and domain release')
    tasks = [dict(r) for r in db.execute('SELECT * FROM collab_tasks WHERE job_id=?', (job_id,))]
    pending = {t['task_id'] for t in tasks if t['state'] == 'pending' and t['task_id'] != '__clarify_entry__'}
    unreachable = {t['task_id'] for t in tasks if t['state'] in {'failed', 'cancelled'}}
    while True:
        expanded = unreachable | {t['task_id'] for t in tasks if t['task_id'] in pending
                                  and set(json.loads(t['deps'])) & unreachable}
        if expanded == unreachable:
            break
        unreachable = expanded
    eligible = unreachable | _answer_affected(db, job_id, life, plan)
    targets = close['task_ids']
    if not set(targets) <= pending & eligible:
        raise ValueError('R5 targets must be original pending tasks blocked by failure or the reviewed question')
    if payload['status'] == 'completed' and set(targets) != pending:
        raise ValueError('R5 completed must account for all pending tasks; use continue_work for independent work')
    return targets


def apply_decision(db, job_id, call_id, targets):
    if not targets:
        return
    db.executemany("UPDATE collab_tasks SET state='cancelled' WHERE job_id=? AND task_id=? AND state='pending'",
                   [(job_id, task_id) for task_id in targets])
    db.execute("INSERT INTO collab_events(job_id,operation_id,kind,state) VALUES (?,?,'recovery_closed','done')",
               (job_id, OPERATION_PREFIX + call_id))


def decisions(db, job_id):
    """Revalidate durable source; reason strings and user operation IDs confer nothing."""
    job = db.execute('SELECT plan,stopped FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    if job is None or job['stopped']:
        return []
    plan = json.loads(job['plan'])
    result = []
    for row in db.execute("""SELECT c.* FROM collab_events e JOIN collab_calls c
        ON c.job_id=e.job_id AND e.operation_id=? || c.call_id
        WHERE e.job_id=? AND e.kind='recovery_closed' AND e.state='done'
        AND c.state='completed' AND c.role='owner' ORDER BY c.rowid""", (OPERATION_PREFIX, job_id)):
        try:
            payload = validate_payload(json.loads(row['payload']), role='owner')
            close = payload['close_tasks']
            attempt = attempt_for_call(db, job_id, row['call_id'])
            if row['agent_id'] != plan['owner_id'] or attempt is None or not current_attempt(db, attempt):
                continue
            if any(not db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND task_id=? AND state='cancelled'",
                                  (job_id, t)).fetchone() for t in close['task_ids']):
                continue
            result.append(dict(call_id=row['call_id'], **close))
        except (ValueError, TypeError, KeyError):
            continue
    return result


def ready(db, job_id):
    life = db.execute('SELECT phase FROM collab_lifecycle WHERE job_id=?', (job_id,)).fetchone()
    return bool(life and life['phase'] == 'final_ready' and decisions(db, job_id)
                and not db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,)).fetchone()
                and not db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND (role='final' OR state='reserved')", (job_id,)).fetchone()
                and collaboration_runs_released(db, job_id))


def summary(db, job_id):
    closed = decisions(db, job_id)
    if not closed:
        return ''
    tasks = list(db.execute('SELECT task_id,state FROM collab_tasks WHERE job_id=? ORDER BY task_id', (job_id,)))
    lines = ['【系统部分成果核对】本次为部分交付，原失败与取消记录均保留；已有改动未自动回退。']
    for state, label in [('completed', '已完成'), ('failed', '失败'), ('cancelled', '未完成／已取消')]:
        lines.append(label + '：' + json.dumps([t['task_id'] for t in tasks if t['state'] == state], ensure_ascii=False))
    lines.extend('负责人关闭恢复：' + json.dumps(c, ensure_ascii=False) for c in closed)
    lines.append('详细成果、失败及副作用不确定性以原调用材料为准。')
    return '\n'.join(lines)


def fallback_material(db, job_id):
    """Bounded readable extracts, with durable IDs for the complete originals."""
    from .project_specs import managed_job
    managed = managed_job(db, job_id)
    lines = []
    for task in db.execute('SELECT task_id,state,result FROM collab_tasks WHERE job_id=? ORDER BY task_id', (job_id,)):
        original = task['result'] or '未执行；负责人关闭原因见上。'
        if managed and task['state'] != 'completed':
            original = '未取得已验收的任务成果。'
        try:
            handoff = json.loads(original)['handoff']
            detail = '\n'.join(k + '：' + handoff[k] for k in ('response_or_changes', 'evidence', 'uncertainties'))
        except (ValueError, TypeError, KeyError):
            detail = original
        lines.append(json.dumps(dict(task_id=task['task_id'], state=task['state']), ensure_ascii=False)
                     + '\n' + detail[:1500] + ('\n（摘录截断，完整原件保留于该任务result）' if len(detail) > 1500 else ''))
    return '\n\n'.join(lines)
