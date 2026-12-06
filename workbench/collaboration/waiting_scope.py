"""Fail-closed, source-bound scope for independent work during a user question.

Legacy questions remain JSON lists; only an accepted entry/owner reply can
install a versioned scope in the same existing lifecycle JSON field.
"""

import json

VERSION = 1
ANSWER_REVIEW_REQUIRED = '已收到回答，等待负责人复核分工'


def validate_independent_ids(payload, *, plan, db, job_id):
    """Validate the explicit positive allow-list against persisted task identities."""
    ids = payload.get('independent_task_ids', [])
    if not ids:
        return []
    planned = {t['task_id']: t for t in plan['tasks']}
    if any(task_id not in planned or task_id == '__clarify_entry__' for task_id in ids):
        raise ValueError('independent_task_ids must name existing ordinary tasks')
    for task_id in ids:
        row = db.execute('SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?',
                         (job_id, task_id)).fetchone()
        task = planned[task_id]
        if row is None:
            raise ValueError('independent task definition must be persisted')
        if (row['agent_id'] != task['agent_id']
                or row['instruction'] != task['instruction']
                or json.loads(row['deps']) != task['depends_on']):
            raise ValueError('independent task definition is not persisted unchanged')
    return ids


def encode_questions(payload, source_call_id):
    """Preserve legacy shape unless there is an explicit nonempty scope."""
    questions = payload['questions']
    ids = payload.get('independent_task_ids', [])
    if not ids:
        return json.dumps(questions, ensure_ascii=False)
    return json.dumps(dict(version=VERSION, questions=questions,
                           independent_task_ids=ids, source_call_id=source_call_id),
                      sort_keys=True, ensure_ascii=False)


def decode_questions(encoded):
    """Return (visible questions, scope); corrupt/old data has no permission."""
    try:
        data = json.loads(encoded)
    except (TypeError, ValueError):
        return [], None
    if isinstance(data, list):
        if all(isinstance(item, str) for item in data):
            return data, None
        return [], None
    if (not isinstance(data, dict) or set(data) !=
            {'version', 'questions', 'independent_task_ids', 'source_call_id'}
            or type(data['version']) is not int or data['version'] != VERSION
            or not isinstance(data['questions'], list) or not data['questions']
            or any(not isinstance(q, str) or not q.strip() for q in data['questions'])
            or not isinstance(data['independent_task_ids'], list)
            or not data['independent_task_ids']
            or any(not isinstance(t, str) or not t.strip() for t in data['independent_task_ids'])
            or len(data['independent_task_ids']) != len(set(data['independent_task_ids']))
            or not isinstance(data['source_call_id'], str) or not data['source_call_id']):
        return [], None
    return data['questions'], data


def permitted(db, job_id, task_id):
    """Revalidate source, scope and original plan at each protected dispatch gate."""
    life = db.execute('SELECT phase,questions FROM collab_lifecycle WHERE job_id=?', (job_id,)).fetchone()
    if life is None or life['phase'] != 'waiting_user':
        return False
    _, scope = decode_questions(life['questions'])
    if scope is None or task_id not in scope['independent_task_ids']:
        return False
    job = db.execute('SELECT plan,stopped FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    source = db.execute('''SELECT agent_id,role,state,payload FROM collab_calls
        WHERE job_id=? AND call_id=?''', (job_id, scope['source_call_id'])).fetchone()
    if job is None or job['stopped'] or source is None or source['state'] != 'completed' or source['role'] not in {'entry', 'owner'}:
        return False
    try:
        original = json.loads(source['payload'])
        plan = json.loads(job['plan'])
        tasks = {t['task_id']: t for t in plan['tasks']}
        saved = db.execute('SELECT agent_id,instruction,deps FROM collab_tasks WHERE job_id=? AND task_id=?',
                           (job_id, task_id)).fetchone()
        if (original['status'] != 'waiting_user' or original['questions'] != scope['questions']
                or original.get('independent_task_ids') != scope['independent_task_ids']
                or (source['role'] == 'owner' and source['agent_id'] != plan['owner_id'])
                or task_id not in tasks or saved is None or task_id == '__clarify_entry__'):
            return False
        task = tasks[task_id]
        return (saved['agent_id'] == task['agent_id'] and saved['instruction'] == task['instruction']
                and json.loads(saved['deps']) == task['depends_on'])
    except (TypeError, ValueError, KeyError):
        return False
