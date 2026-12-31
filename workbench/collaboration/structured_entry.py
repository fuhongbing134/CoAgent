"""Structured first planning replies cross into the existing v1 entry contract here."""

import json
import re

from workbench.agents.agent_registry import default_registry
from workbench.collaboration.collaboration_entry import parse_entry_response
from workbench.collaboration.collaboration_invitation import terminal_invitation
from workbench.collaboration.collaboration_protocol import (
    HANDOFF_FIELDS, OPTIONAL_TASK_FIELDS, PLAN_FIELDS, STATUSES, TASK_FIELDS, strict_object,
)


SCHEMA_VERSION = 1

# Internal field syntax can occur in readable text as well as in a typed
# process event. Do not infer a protocol from ordinary mentions or JSON alone.
_FIELDS = HANDOFF_FIELDS | PLAN_FIELDS | TASK_FIELDS | OPTIONAL_TASK_FIELDS | {
    'reply', 'protocol_version', 'status', 'handoff', 'questions', 'plan', 'blocked_reason',
    'independent_task_ids', 'invitations', 'structuredOutput', 'structuredOutputError',
    'close_tasks', 'task_ids', 'reason',
}
_FIELD = re.compile(r'''```|~~~|\\?["'](?:''' + '|'.join(sorted(_FIELDS)) + r''')\\?["']\s*[:：]''')
_ESCAPED_ASCII = re.compile(r'\\u00([0-7][0-9a-fA-F])')
_PENDING_KEY = re.compile(r'''\\?["']([a-zA-Z_]*)(?:\\?["']\s*)?$''')


def readable_prefix(text, *, partial=False):
    # Check the full accumulated block before clipping it. Withhold an
    # unfinished field name across thought deltas until it is unambiguous.
    check = _ESCAPED_ASCII.sub(lambda match: chr(int(match[1], 16)), text)
    marker = _FIELD.search(check)
    if marker:
        if check != text:
            return ''
        return text[:marker.start()].rstrip(' \t\r\n{[')
    if partial:
        pending = _PENDING_KEY.search(check)
        if pending and any(key.startswith(pending[1]) for key in _FIELDS):
            if check != text:
                return ''
            text = text[:pending.start()]
        return text.rstrip(' \t\r\n{[~')
    return text


def _object(**fields):
    return dict(type="object", properties=fields, required=list(fields), additionalProperties=False)


def _array(item):
    return dict(type="array", items=item)


def _nullable(field):
    return {"anyOf": [field, {"type": "null"}]}


def entry_schema(registry=None):
    """All fields are required in native mode, including nullable v1 options."""
    registry = registry or default_registry()
    text = dict(type="string")
    agent = dict(type="string", enum=[a.agent_id for a in registry.enabled_agents()])
    task = _object(task_id=text, agent_id=agent, instruction=text, depends_on=_array(text))
    plan = _object(owner_id=agent, final_responder_id=agent, tasks=_array(task))
    return _object(
        reply=text, protocol_version=dict(type="integer", enum=[1]),
        status=dict(type="string", enum=sorted(STATUSES)),
        handoff=_object(**{key: text for key in sorted(HANDOFF_FIELDS)}),
        questions=_array(text), plan=_nullable(plan), blocked_reason=_nullable(text),
        independent_task_ids=_nullable(_array(text)), invitations=_array(agent),
    )


def structured_prompt(content, registry=None):
    from workbench.collaboration.collaboration_entry import file_plan_rule
    registry = registry or default_registry()
    names = {a.agent_id: a.name for a in registry.enabled_agents()}
    return (
        "你是协作入口。只规划或直接答复，不执行任务、调用业务工具或联系其他 Agent。"
        "读取完整原文，按明确委派确定负责人、最终答复者和任务，不能按提及顺序推断。"
        "引用、举例或被排除的姓名不据此分配任务。未指定最终答复者时默认最初承接者。\n"
        "可用身份（ID 与姓名）：" + json.dumps(names, ensure_ascii=False) + "\n"
        "只按给定结构提交一次结果。reply 为非空可读答复，不附协议、围栏或邀请行。"
        "protocol_version 为整数 1，handoff 每项均填非空文本，无内容写“无”。"
        "不要把尚未启动的任务说成已开始或已完成。\n"
        "plan 填 owner_id、final_responder_id、tasks。只列真实业务工作，常规验收与最终汇总不建任务。"
        "若另有明确前置工作则须建任务。每项给出唯一 task_id、agent_id、完整 instruction 和 depends_on。"
        "依赖只用本计划任务编号，无依赖填 []。复用旧成果时在说明中列明可核对的来源和版本。\n"
        "纯问答用 completed 并给出含空 tasks 的计划。仅自任务用 continue_work。"
        "需要授权其他普通协作者用 request_collaboration，invitations 列出本轮明确授权的协作者 ID，"
        "不得重复，每人都须有实际任务。只汇总不邀请。其他状态 invitations=[]。\n"
        "例如负责人先计算、另一人复核、第三人只汇总时，列计算和复核两项，复核依赖计算，"
        "只邀请复核者。仅负责人自行计算时只列计算任务，无邀请。\n"
        "等待真实决定用 waiting_user，questions 列具体问题，其他状态 questions=[]。"
        "等待时仅将已确定且不受任何问题影响的任务编号列入 independent_task_ids，"
        "未明确独立性或其他状态填 null。受阻用 blocked 并填 blocked_reason，其他状态填 null。"
        "等待或受阻且无业务任务时 plan=null，不虚构任务。其余情况提供计划。\n"
        + file_plan_rule(registry) + "原始用户消息（完整）：\n" + content
    )


def compatible_receipt(value, registry=None):
    """Keep the original receipt (including plan omission) for durable v1 re-reading."""
    registry = registry or default_registry()
    data = strict_object(value) if isinstance(value, str) else value
    if not isinstance(data, dict) or data.keys() != set(entry_schema(registry)["required"]):
        raise ValueError("invalid entry fields")
    payload = data.copy()
    reply = payload.pop("reply")
    if not isinstance(reply, str) or not reply.strip() or readable_prefix(reply) != reply:
        raise ValueError("expected readable text only")
    reply = reply.strip()
    invitations = payload.pop("invitations")
    if not isinstance(invitations, list):
        raise ValueError("expected invitation ids")
    names = ["@" + registry.require(agent).name for agent in invitations]
    if len(set(invitations)) != len(invitations):
        raise ValueError("duplicate invitation")
    for key in ("plan", "blocked_reason", "independent_task_ids"):
        if payload[key] is None:
            del payload[key]

    # The v1 parser owns all task, status, role and scope validation. Its
    # dependency normalization would change a missing native depends_on.
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False)
    receipt = reply + "\n```agent-collaboration\n" + encoded + "\n```"
    if names:
        receipt += "\n" + " ".join(names)
    receipt.encode("utf-8")  # Reject escaped lone surrogates before persistence.
    readable, parsed = parse_entry_response(receipt, registry)
    if (readable != reply or parsed != payload
            or terminal_invitation(receipt, registry) != tuple(invitations)):
        raise ValueError("lossy entry conversion")
    return receipt
