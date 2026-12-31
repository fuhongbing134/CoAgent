"""One reply contract for managed, on-demand collaboration. No model or tool calls."""
import hashlib
import json
import re
import secrets

from . import task_files
from .collaboration_entry import (
    PLACEHOLDER, RECEIPT_CODE, RECEIPT_PREFIX, RECEIPT_TAG, RECEIPT_TRACE, parse_entry_response,
)
from .collaboration_protocol import HANDOFF_FIELDS


_FENCE = '```agent-collaboration'
_ALTERNATE = re.compile(r'```(json)?[ \t]*\r?\n(.+?)\r?\n```[ \t]*', re.S)
_ACTION = {
    'entry': '仅分工，读取项目文件也要交由执行成员。示例为自任务，不邀请自己。',
    'collaborator': '仅交接当前执行结果，不能重新分工。',
    'owner': '仅在全部核对完毕且无需追加时按完成示例收尾，核对依据写入 evidence。',
    'final': '只汇总已有结果，说明未完成项，不新增任务。',
}


def attach(execution, agent, prompt):
    """Last part of the per-invocation prompt, after project material and user text."""
    role = execution.member_role
    marker = RECEIPT_PREFIX + RECEIPT_TAG + secrets.token_hex(8)
    execution.receipt_marker = marker
    execution.receipt_trace = dict(role=role, finals=None, marker='unchecked', conversion='none')
    handoff = dict.fromkeys(sorted(HANDOFF_FIELDS), '无')
    handoff.update(original_question=PLACEHOLDER + '实际要求', expected_action=PLACEHOLDER + '下一步',
                   response_or_changes=PLACEHOLDER + '本轮实际结果', evidence=PLACEHOLDER + '实际依据')
    example = dict(protocol_version=1, status='completed', questions=[], handoff=handoff)
    action = _ACTION[role]
    if getattr(execution, 'review_items', ()):
        action += ('本次复核只允许 completed 收尾。在协议顶层 reviewed_task_ids 数组列出'
                   '逐项核实采纳的候选原任务编号，未列入的视为未采纳。')
        example['reviewed_task_ids'] = []
    if role == 'entry':
        example.update(status='continue_work', plan=dict(
            owner_id=agent, final_responder_id=agent,
            tasks=[dict(task_id='task-1', agent_id=agent, instruction=PLACEHOLDER + '任务及目标', depends_on=[])]))
    elif role == 'owner' and execution.project_spec_fact.get('precheck'):
        action = '本轮先核对规范。仅在确认通过后照此继续，未通过应说明阻碍或等待。'
        example['status'] = 'continue_work'
        handoff['evidence'] = PLACEHOLDER + '实际核对依据\n规范确认：通过'
    return (prompt + '\n\n【本轮最终答复格式】' + action
            + '简答要求只约束正文。示例中的【示例待填】及说明须整体替换为本轮事实，不能照抄或编造完成。交接码'
            '下一行用专用标签 agent-collaboration，不能改成 json。协议只出现一次。'
            '其他状态、文件目标、项目规范和末行邀请遵守前述规则。'
            '先写可读答复，再原样复制以下两行（含中文标签），紧接着填写协议并闭合代码块。\n'
            + marker + '\n' + _FENCE + '\n'
            + json.dumps(example, ensure_ascii=False) + '\n```')


def _single_read(execution, reads):
    """Only a narrow, affirmative, single-path request can recover a new plan.

    A mention in an example, prohibition, or another filename is insufficient.
    These checks never grant access. The existing file broker remains mandatory.
    """
    if len(reads) != 1:
        return False
    name = execution.member_registry.require(execution.member_scope[0]).name
    request = execution.spec_invocation[3].strip().removeprefix('@' + name).strip()
    # Keep unfamiliar phrasing on the strict v1 path, without guessing intent.
    # Match an entire delimited target, never a substring inside prose.
    directive = (r'(?:请|麻烦)?(?:(?:安排|分配)(?:一个|一项)?(?:独立)?任务[，,：:]\s*)?'
                 r'(?:(?:只|仅)?(?:读取?|查阅|查看)(?:项目中?的)?|[Rr]ead)[ \t]+')
    match = re.fullmatch(directive + re.escape(reads[0]) + r'(?:[ \t]+一次)?([，,。].*)?', request)
    if not match:
        return False
    # A simple reporting request or explicit no-write constraint can follow.
    # Other clauses (including another target or a negation) are ambiguous.
    clauses = re.split('[，,。]', match[1] or '')
    return all(re.fullmatch(r'(?:报告|返回|告诉我|说明|列出|统计|概括|总结|复核后答复)[^不勿禁别否读写改删./\\]*'
                            r'|(?:不要|禁止|不得|请勿)(?:修改|写入|改动)(?:文件|原文)?', part.strip())
               for part in clauses if part.strip())


def _eligible(execution, payload):
    # No repair for re-planning, extensions, invitations, authority changes or closures.
    if execution.member_role != 'entry':
        return (payload['status'] == 'completed' and 'plan' not in payload
                and 'close_tasks' not in payload)
    if (execution.spec_invocation[1] != 'entry' or payload['status'] != 'continue_work'
            or 'close_tasks' in payload or len(execution.member_scope) != 1):
        return False
    plan = payload['plan']
    if len(plan['tasks']) != 1:
        return False
    task = plan['tasks'][0]
    writes, reads = task_files.targets(task['instruction'])
    return (plan['owner_id'] == plan['final_responder_id'] == task['agent_id'] == execution.member_scope[0]
            and not task['depends_on'] and not writes and _single_read(execution, reads))


def normalize(execution, text):
    """Only the current successful final reply can use its one-shot format hint.

    Never teach the general parser, stored history or authorization code to accept JSON.
    Rejection leaves the original evidence for the existing strict receiver.
    """
    marker = getattr(execution, 'receipt_marker', None)
    if not marker:
        return text
    execution.receipt_marker = None
    trace = execution.receipt_trace
    labels = text.count(RECEIPT_PREFIX)
    matches = text.count(marker[len(RECEIPT_PREFIX):])
    if labels != 1 or matches != 1:
        if labels > 1 or matches > 1:
            trace['marker'] = 'multiple'
        elif matches:
            trace['marker'] = 'current_without_label'
        elif RECEIPT_CODE.search(text):
            trace['marker'] = 'unmatched'
        elif RECEIPT_TAG in text or RECEIPT_TRACE.search(text):
            trace['marker'] = 'partial'
        else:
            trace['marker'] = 'absent'
        return text
    boundary = re.search(r'(?m)^' + re.escape(marker) + r'[ \t]*\r?\n', text)
    if not boundary:
        trace['marker'] = 'misplaced'
        return text
    trace['marker'] = 'current'
    before, body = text[:boundary.start()], text[boundary.end():]
    if body.startswith(_FENCE):
        trace['conversion'] = 'strip'
        return before + body
    trace['conversion'] = 'unrecognized'
    if (not before.strip() and execution.member_role != 'entry'
            or any(s in before for s in ('```', '{', '}', 'protocol_version'))
            or '~~~' in text or 'agent-collaboration' in text):
        return text
    body = body.rstrip(' \t\r\n')
    block = _ALTERNATE.fullmatch(body)
    if block:
        kind = block[1] or 'untagged'
        raw = block[2]
    elif body.startswith('{') and body.endswith('}'):
        kind, raw = 'object', body
    else:
        return text
    if '```' in raw:
        return text
    candidate = before + _FENCE + '\n' + raw + '\n```'
    role = execution.member_role
    try:
        _, payload = parse_entry_response(candidate, execution.member_registry, role=role,
            phase='final_delivery' if role == 'final' else 'collaboration')
        if not _eligible(execution, payload):
            trace['conversion'] = 'ineligible'
            return text
    except (ValueError, RecursionError):
        trace['conversion'] = 'invalid_candidate'
        return text
    # Evidence of representation only. The ordinary project checks, cancellation
    # and transaction still determine whether this invocation is accepted.
    execution.project_spec_fact['format_repair'] = dict(
        source=kind, original_sha256=hashlib.sha256(text.encode('utf-8')).hexdigest())
    trace['conversion'] = kind
    return candidate
