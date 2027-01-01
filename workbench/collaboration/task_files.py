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
_PENDING = '文件写入结果待核对。'
_PENDING_WRITE = _PENDING + member_files.WRITE_CHECK


def _receipts(files, writes, reads, failure):
    """Check the order the journal and the assignment guard can actually produce."""
    assigned = set(writes) | set(reads)
    seen = {}
    written = set()
    stopped = False
    for item in files:
        member_files._check_receipt(item)
        if not failure or item['status'] == 'unknown':
            yield item
            continue
        op, path, state = item['operation'], item['path'], item['status']
        if stopped or not path:
            # Authorization can deny before resolving a path. Once denied, the
            # journal rejects all later calls without touching any target.
            if state != 'refused' or path or item['before'] is not None:
                raise ValueError()
        elif op == 'read_file':
            if path not in assigned or (state == 'refused' and item['before'] is not None):
                raise ValueError()
            seen[path] = item['after']
        else:
            if path not in writes or path in written:
                raise ValueError()
            written.add(path)
            if op == 'edit_file':
                # A refused edit may have observed different bytes on conflict.
                if path not in seen or (state != 'refused' and item['before'] != seen[path]):
                    raise ValueError()
            elif state != 'created':
                raise ValueError()
        stopped = state == 'refused'
        yield item


def _failure_hint(db, job, call, files):
    from . import correction
    from .attempt_identity import attempt_for_call, canonical, verified_failure_exit
    from .collaboration_protocol import strict_object

    binding = db.execute("""SELECT e.details_json, t.details_json, t.reason
        FROM collab_attempts a JOIN collab_attempt_evidence e USING(job_id,logical_task_key,target_attempt)
        JOIN collab_attempt_evidence t USING(job_id,logical_task_key,target_attempt)
        JOIN collab_tasks k ON k.job_id=a.job_id AND k.task_id=a.original_task_id
            AND k.agent_id=a.agent_id AND k.instruction=a.instruction
        JOIN collab_calls c ON c.job_id=a.job_id AND c.call_id=a.call_id
        JOIN workbench_messages m ON m.id=a.message_id AND m.conversation_id=a.conversation_id
        WHERE a.job_id=? AND a.call_id=? AND c.agent_id=a.agent_id AND c.role=a.role AND c.state='failed'
          AND m.status='failed' AND m.sender_id=a.agent_id AND m.recipient_id='user'
          AND e.stage='files' AND e.source='collaboration_lifecycle'
          AND e.classification='files_failed' AND e.reason=?
          AND t.stage='receipt_check' AND t.source='managed.v1' AND t.classification='file_evidence'""",
        (job, call, correction.WORKER_FILES)).fetchone()
    if not binding:
        return _PENDING_WRITE
    error, check, summary = binding
    trace = strict_object(summary)
    counts = [item['status'] for item in files]
    expected = dict(role='collaborator', gate='file_evidence', files_unknown=False,
                    refused=counts.count('refused'), reads=counts.count('read'),
                    writes=counts.count('created') + counts.count('edited'))
    if files or 'channel_ready' in trace:  # Lazy clients may issue no calls and never connect.
        expected['channel_ready'] = True
    if canonical({key: trace[key] for key in expected}) != canonical(expected):
        return _PENDING_WRITE
    attempt = attempt_for_call(db, job, call)
    if (attempt['logical_task_key'] != canonical(['task', attempt['original_task_id']])
            or not verified_failure_exit(db, attempt, [strict_object(error), strict_object(check)], mode='write')):
        return _PENDING_WRITE
    first = next((row['operation'] for row in files if row['status'] == 'refused'), None)
    return _DENIED_EDIT if first == 'edit_file' else ''


# Both displays must see the attempted and originally assigned work before
# excluding non-writers. Either stage can reveal a missing file receipt, but
# only the pair checked by _failure_hint can establish a specific refusal.
_FILE_ATTEMPTS = """SELECT a.call_id,CAST(a.instruction AS BLOB),CAST(k.instruction AS BLOB),
        CAST(s.fact AS BLOB), EXISTS(
            SELECT 1 FROM collab_attempt_evidence e
            WHERE e.job_id=a.job_id AND e.logical_task_key=a.logical_task_key
              AND e.target_attempt=a.target_attempt AND (e.stage='files' OR
                (e.stage='receipt_check' AND e.source='managed.v1' AND e.classification='file_evidence')))
    FROM collab_attempts a
    LEFT JOIN collab_tasks k ON k.job_id=a.job_id AND k.task_id=a.original_task_id AND k.agent_id=a.agent_id
    LEFT JOIN collab_project_specs s ON s.job_id=a.job_id AND s.call_id=a.call_id AND s.run_id=a.run_id
    WHERE a.job_id=? AND a.role='collaborator'"""


def _file_result(db, job, call, instruction, assigned, raw, failure):
    """Reads never change disposition. Preserve known effects even when later evidence is missing."""
    from workbench.execution.recovery import RecoveryConflict
    from .collaboration_protocol import strict_object

    changed = False
    pending = _PENDING_WRITE if failure else _PENDING
    try:
        writes, reads = targets(instruction.decode())
        # Outside a file failure, a complete result can stand alone without
        # a task row. An actual conflict or a failed write needs both records.
        mismatch = (failure or assigned is not None) and instruction != assigned
        if not writes and mismatch and assigned:
            # A truncated attempt may have lost its write line. Consult the
            # task only to preserve prior effects, never to infer permission.
            writes, reads = targets(assigned.decode())
        if not writes:
            return False, ''
        fact = strict_object(raw)
        files = fact['files']
        if type(fact['version']) is not int or fact['version'] != 1 or not isinstance(files, list):
            return False, pending
        uncertain = mismatch or fact.get('files_unknown') is not False
        for item in _receipts(files, writes, reads, failure):
            changed |= item['status'] in ('created', 'edited')
            uncertain |= item['status'] == 'unknown'
        if uncertain:
            return changed, pending
        return changed, _failure_hint(db, job, call, files) if failure else ''
    except (RecoveryConflict, ValueError, KeyError, TypeError, AttributeError, RecursionError, sqlite3.DatabaseError):
        return changed, pending


def failure_notice(db, job, mid, agent):
    """Refine only a failed collaborator's files-stage message."""
    row = db.execute(_FILE_ATTEMPTS + ' AND a.message_id=? AND a.agent_id=?',
                     (job, mid, agent)).fetchone()
    return _file_result(db, job, *row)[1] if row else ''


def notice(db, job):
    """Include effects even from a failed or interrupted collaborator invocation."""
    changed = False
    hints = set()
    rows = db.execute(_FILE_ATTEMPTS + ' AND a.run_id IS NOT NULL', (job,))
    for row in rows:
        effect, hint = _file_result(db, job, *row)
        changed |= effect
        hints.add(hint)
    pending = _PENDING_WRITE if _PENDING_WRITE in hints else (_PENDING if _PENDING in hints else '')
    return (('实际改动未自动回退。' if changed else '') + pending +
            (_DENIED_EDIT if _DENIED_EDIT in hints else ''))
