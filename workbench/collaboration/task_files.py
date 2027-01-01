"""D16. Optional, explicit per-task file assignments within the accepted room grant."""
import json
import re
import sqlite3

from workbench.adapters import member_files


def planning_rule(registry):
    modes = json.dumps(registry.member_file_targets, ensure_ascii=False)
    return (
        f"按需使用项目文件。以下是每个成员当前的权限上限，不能从任务说明取得额外授权：{modes}。"
        "入口和负责人仅做分工与规范核对，不执行业务文件操作。问答、总结无须指定目标或使用工具。"
        "有明确文件任务须安排执行，不能在入口直接完成。每项任务在 instruction 末尾另起一行，"
        '明确读取用 本次读取：["资料.txt"]，创建或修改用 本次写入：["结果.txt"]。'
        "可同时使用两行。均须使用项目相对路径和 JSON 数组。列明目标后仅可访问所列文件，编辑前必读和写后复读不必另列。"
        "写入只能分给一名获权的执行者，不重复安排同一目标。遵从用户的禁止和只读要求。"
        "不明确时先澄清，禁止把引用、举例或讨论当作写入要求。\n"
    )


def targets(instruction):
    """A plain instruction confers no write access. Never infer a path from prose."""
    found = {}
    for line in instruction.splitlines():
        match = re.fullmatch(r'\s*本次(写入|读取)\s*[:：]\s*(.*)', line)
        if not match:
            continue
        action, raw = match.groups()
        try:
            paths = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError('文件目标须为明确的相对路径列表。') from None
        if action in found or not isinstance(paths, list) or not paths:
            raise ValueError('请将同一操作的文件目标合并为一份非空列表。')
        found[action] = member_files.checked_targets(paths)
    return found.get('写入', ()), found.get('读取', ())


def duplicate_work(additions, existing=()):
    """A different task ID or a reordered dependency list cannot make work new."""
    def key(task):
        return (task['agent_id'], task['instruction'].strip(), frozenset(task['depends_on']))

    assigned = {key(task) for task in existing}
    for task in additions:
        current = key(task)
        if current in assigned:
            return True
        assigned.add(current)
    return False


def check_plan(registry, plan):
    if not getattr(registry, 'on_demand', False):
        return
    writes = []
    for task in plan['tasks']:
        change, read = targets(task['instruction'])
        mode = registry.member_file_targets.get(task['agent_id'])
        if change and mode != 'write' or read and mode not in ('read', 'write'):
            raise ValueError('该成员没有任务所需的文件权限，请核对项目和对话设置。')
        writes.extend(change)
    if writes:
        # Also check the cumulative plan. A later task cannot repeat a former write.
        member_files.checked_targets(writes)


_DENIED_EDIT = '工作台拒绝了覆盖操作。' + member_files.EDIT_CONDITION
_PENDING_WRITE = '文件写入结果待核对。' + member_files.WRITE_CHECK


def _verified_refusal(db, attempt, files, evidence, check, summary):
    """Match the host's operation log, admission and exit, never a member's text."""
    from .attempt_identity import canonical, matches_attempt_details, protected_attempt_run
    from .collaboration_protocol import strict_object

    run, start = protected_attempt_run(db, attempt)
    if (not start or run['state'] != 'failed' or run['exit_confirmed'] != 1
            or start['exit_evidence'] != 'confirmed' or start['outcome'] != 'failed'):
        return False
    keys = ('instance_id', 'database_identity', 'fence', 'exit_evidence')
    origin = canonical([start[k] for k in keys])
    for raw in (evidence, check):
        details = strict_object(raw)
        if (not matches_attempt_details(attempt, details)
                or canonical([details['process'][k] for k in keys]) != origin):
            return False
    counts = [item['status'] for item in files]
    expected = dict(role='collaborator', gate='file_evidence', channel_ready=True,
                    files_unknown=False, refused=counts.count('refused'), reads=counts.count('read'),
                    writes=counts.count('created') + counts.count('edited'))
    trace = strict_object(summary)
    return canonical({key: trace[key] for key in expected}) == canonical(expected)


def failure_notice(db, job, mid, agent):
    """Refine a files-stage failure for display only. Do not change its disposition."""
    from . import correction
    from .attempt_identity import attempt_for_call
    from .collaboration_protocol import strict_object

    try:
        row = db.execute("""SELECT call_id, instruction FROM collab_attempts WHERE job_id=?
            AND message_id=? AND agent_id=? AND role='collaborator'""", (job, mid, agent)).fetchone()
        if not row or not (writes := targets(row[1])[0]):
            return ''
        attempt = attempt_for_call(db, job, row[0])
        binding = db.execute("""SELECT s.fact, e.details_json, t.details_json, t.reason
            FROM collab_attempts a JOIN collab_attempt_evidence e USING(job_id,logical_task_key,target_attempt)
            JOIN collab_attempt_evidence t USING(job_id,logical_task_key,target_attempt)
            JOIN collab_project_specs s USING(job_id,call_id,run_id)
            JOIN collab_calls c ON c.job_id=a.job_id AND c.call_id=a.call_id
            JOIN workbench_messages m ON m.id=a.message_id AND m.conversation_id=a.conversation_id
            WHERE a.job_id=? AND a.call_id=? AND c.agent_id=a.agent_id AND c.role=a.role AND c.state='failed'
              AND m.status='failed' AND m.sender_id=a.agent_id AND m.recipient_id='user'
              AND e.stage='files' AND e.source='collaboration_lifecycle'
              AND e.classification='files_failed' AND e.reason=?
              AND t.stage='receipt_check' AND t.source='managed.v1' AND t.classification='file_evidence'""",
            (job, row[0], correction.WORKER_FILES)).fetchone()
        if not binding:
            return _PENDING_WRITE
        fact_raw, error, check, summary = binding
        fact = strict_object(fact_raw)
        files = fact['files']
        if (type(fact['version']) is not int or fact['version'] != 1
                or fact['files_unknown'] is not False or not isinstance(files, list)):
            return _PENDING_WRITE
        for item in files:
            member_files._check_receipt(item)
            if item['status'] == 'unknown':
                return _PENDING_WRITE
        # The journal stops at the first refusal. Later calls do not explain the failure.
        first = next((r for r in files if r['status'] == 'refused'), None)
        if not first or first['operation'] != 'edit_file':
            return ''
        if ((not first['path'] or first['path'] in writes)
                and _verified_refusal(db, attempt, files, error, check, summary)):
            return _DENIED_EDIT
    except (ValueError, KeyError, TypeError, RecursionError, sqlite3.DatabaseError):
        pass
    return _PENDING_WRITE


def notice(db, job):
    """Include effects even from a failed or interrupted collaborator invocation."""
    from .collaboration_protocol import strict_object
    changed, uncertain = False, False
    hints = set()
    rows = db.execute("""SELECT a.instruction,s.fact,a.message_id,a.agent_id,e.stage FROM collab_attempts a
        LEFT JOIN collab_attempt_evidence e ON a.job_id=e.job_id AND a.logical_task_key=e.logical_task_key
            AND a.target_attempt=e.target_attempt AND e.stage='files'
        LEFT JOIN collab_project_specs s ON a.job_id=s.job_id AND a.call_id=s.call_id AND a.run_id=s.run_id
        WHERE a.job_id=? AND a.role='collaborator' AND a.run_id IS NOT NULL""", (job,))
    for instruction, raw, mid, agent, failure in rows:
        if not targets(instruction)[0]:
            continue
        if failure:
            hints.add(failure_notice(db, job, mid, agent))
        try:
            fact = strict_object(raw)
            if fact['version'] != 1 or fact.get('files_unknown'):
                uncertain = True
            for item in fact['files']:
                member_files._check_receipt(item)
                changed |= item['status'] in ('created', 'edited')
                uncertain |= item['status'] == 'unknown'
        except (ValueError, KeyError, TypeError):
            uncertain = True
    pending = _PENDING_WRITE if _PENDING_WRITE in hints else ('文件写入结果待核对。' if uncertain else '')
    return (('实际改动未自动回退。' if changed else '') + pending +
            (_DENIED_EDIT if _DENIED_EDIT in hints else ''))
