"""D16. Optional, explicit per-task file assignments within the accepted room grant."""
import json
import re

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


def notice(db, job):
    """Include effects even from a failed or interrupted collaborator invocation."""
    from .collaboration_protocol import strict_object
    changed, uncertain = False, False
    rows = db.execute("""SELECT a.instruction,s.fact FROM collab_attempts a
        LEFT JOIN collab_project_specs s ON a.job_id=s.job_id AND a.call_id=s.call_id AND a.run_id=s.run_id
        WHERE a.job_id=? AND a.role='collaborator' AND a.run_id IS NOT NULL""", (job,))
    for instruction, raw in rows:
        if not targets(instruction)[0]:
            continue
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
    return (('实际改动未自动回退。' if changed else '') +
            ('文件写入结果待核对。' if uncertain else ''))
