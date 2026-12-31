"""Stage 2: whole-message routing and semantic entry planning contract."""

import json
import re

from workbench.agents.agent_registry import default_registry
from workbench.collaboration import task_files
from workbench.collaboration.collaboration_protocol import (
    HANDOFF_FIELDS, OPTIONAL_TASK_FIELDS, PLAN_FIELDS, TASK_FIELDS, loads_payload,
)
from workbench.collaboration.collaboration_invitation import terminal_invitation


REPLY_CONTRACT = (
    "协议必填 protocol_version=1、status、handoff、questions。每个 JSON 键只写一次，不加自定义字段。"
    f"handoff 只含 {', '.join(sorted(HANDOFF_FIELDS))}，每项均为非空文本，无内容写无。"
    "仅 waiting_user 的 questions 为非空问题列表，其他状态的 questions 必须为 []。"
    "仅 blocked 提供非空 blocked_reason。\n"
)

PLANNING_ROLE_CONTRACT = REPLY_CONTRACT + (
    f"提交 plan 时只含 {', '.join(sorted(PLAN_FIELDS))}。"
    f"每个任务必填 {', '.join(sorted(TASK_FIELDS))}，可选 {', '.join(sorted(OPTIONAL_TASK_FIELDS))}。"
    "task_id 不重复，depends_on 是不重复的任务编号数组，无依赖用 []。\n"
    "plan.tasks 只列实际执行工作，不是所有参与身份或生命周期阶段的清单。"
    "owner 对已有成果的常规验收由负责人回合承担，不为该决策重复建立核对任务。"
    "仅承担最终汇总的身份只填 final_responder_id，不为最终答复另建普通任务，也不发普通协作邀请；"
    "负责人完成后，工作台按 final_responder_id 安排最终交付。"
    "若 owner 或最终答复者还被明确委派独立的前置业务工作，该工作仍可列为普通任务，保留实际依赖。"
)

INVITATION_CONTRACT = (
    "仅入口和负责人能邀请。只继续自任务用 continue_work，不写邀请。"
    "需要授权其他普通协作者时，即使同时有自任务，也用 request_collaboration，末行只邀请需要授权的协作者。"
    "status=request_collaboration 时，协议块闭合围栏后只能有一个邀请行；"
    "多个普通协作者必须写在同一行，以空格连接，例如 @DeepSeek Harness @Grok。"
    "不得每人一行，不得在尾部添加解释。每个邀请对象都必须在当前合并计划中有实际任务，"
    "只邀请本轮需要授权的普通协作者，每人只写一次。只承担最终汇总的身份不因此获得普通邀请。"
    "其他状态不写邀请行。实际身份只能使用当前可用身份。\n"
    "已有成果后的负责人决定：先对照已登记任务的编号、执行者、状态和依赖。"
    "受邀人已有对应待办时可以沿用，不重复登记。没有对应任务时必须在 plan.tasks 中补上，"
    "不能只在正文说明或末行邀请。例：old 已完成，用户选定排队时间，要求负责人计算、另一人复核。"
    "仅新增负责人执行的 calc（depends_on=[\"old\"]）和受邀人执行的 review（depends_on=[\"calc\"]），"
    "末行仅邀请复核人。按实际要求和编号填写，不照抄示例。"
)


def route_message(content, registry=None):
    registry = registry or default_registry()
    # Mask fenced/inline code and URLs without changing offsets.
    masked = re.sub(r"```[\s\S]*?(?:```|$)|`[^`\r\n]*`|https?://\S+",
                    lambda m: " " * len(m.group()), content)
    found = []
    broadcast = re.compile(r"(?<![\w@\\])@(?:all|everyone|所有|全部)(?![A-Za-z0-9_])", re.I)
    if broadcast.search(masked):
        return [a.agent_id for a in registry.enabled_agents()], False
    for agent in registry.enabled_agents():
        names = sorted({agent.agent_id, agent.name, *agent.aliases}, key=len, reverse=True)
        pattern = r"(?<![A-Za-z0-9_@\\])@(?:" + "|".join(re.escape(n) for n in names) + r")(?![A-Za-z0-9_]|\.[A-Za-z])"
        found.extend((m.start(), agent.agent_id) for m in re.finditer(pattern, masked, re.I))
    if found:
        return [min(found)[1]], True
    return [a.agent_id for a in registry.enabled_agents()], False


def file_plan_rule(registry):
    if getattr(registry, 'on_demand', False):
        return task_files.planning_rule(registry)
    mode = getattr(registry, "member_files_mode", "none")
    if mode == "none":
        return ("普通共享对话无文件工具，请勿代拟文件操作成功回执，需文件时请提示选择文件模式。\n"
                if hasattr(registry, "member_files_mode") else "")
    kind = "读取原文" if mode == "read" else "创建或修改文件（内容一致可如实说明）"
    return ("用户已选择项目文件模式。每项实际任务均须通过工作台文件工具" + kind +
            "，入口、负责人验收和最终汇总无工具。不可直接 completed，无需执行或范围不符时请澄清或说明受阻。\n")


RECEIPT_PREFIX = '本轮交接码：'
RECEIPT_TAG = 'wb-receipt-'
RECEIPT_CODE = re.compile(re.escape(RECEIPT_TAG) + r'[0-9a-f]{16}', re.I)
RECEIPT_TRACE = re.compile(r'交接码\s*[:：]|' + RECEIPT_CODE.pattern, re.I)
PLACEHOLDER = '【示例待填】'


def entry_prompt(content, registry=None):
    registry = registry or default_registry()
    example = dict(protocol_version=1, status="continue_work", questions=[],
                   handoff={k: "无／具体内容" for k in sorted(HANDOFF_FIELDS)},
                   plan=dict(owner_id="codex", final_responder_id="codex", tasks=[
                       dict(task_id="task-1", agent_id="codex", instruction="具体任务", depends_on=[])]))
    direct = dict(protocol_version=1, status="completed", questions=[],
                  handoff={k: "无／具体答复" for k in sorted(HANDOFF_FIELDS)},
                  plan=dict(owner_id="codex", final_responder_id="codex", tasks=[]))
    if getattr(registry, 'on_demand', False):
        direct['handoff']['evidence'] = '仅交流'
    waiting = dict(protocol_version=1, status="waiting_user", questions=["请选择 A 或 B。"],
                   handoff={k: "仅等待用户真实选择；尚未收到回答" for k in sorted(HANDOFF_FIELDS)})
    final_only = dict(protocol_version=1, status="request_collaboration", questions=[],
                      handoff={k: "仅结构示例；实际输出填写对应事实" for k in sorted(HANDOFF_FIELDS)},
                      plan=dict(owner_id="codex", final_responder_id="grok", tasks=[
                          dict(task_id="read-title", agent_id="deepseek-harness",
                               instruction="只读指定文件并报告首个一级标题", depends_on=[])]))
    multi_target = dict(final_only, plan=dict(owner_id="codex", final_responder_id="codex", tasks=[
        dict(task_id="read-title", agent_id="deepseek-harness", instruction="只读文件并提取标题", depends_on=[]),
        dict(task_id="read-count", agent_id="grok", instruction="独立只读文件并统计行数", depends_on=[])]))
    mixed = dict(final_only, plan=dict(owner_id="codex", final_responder_id="codex", tasks=[
        dict(task_id="inspect", agent_id="codex", instruction="核对原始记录", depends_on=[]),
        dict(task_id="review", agent_id="grok", instruction="复核核对结果", depends_on=["inspect"])]))

    enabled = registry.enabled_agents()
    managed = getattr(registry, 'on_demand', False)
    partial = {a.agent_id for a in enabled} != {"codex", "deepseek-harness", "grok"}
    if partial:
        if not enabled:
            raise ValueError("No available collaboration agent")
        for item in (example, direct):
            item["plan"].update(owner_id=enabled[0].agent_id, final_responder_id=enabled[0].agent_id)
        example["plan"]["tasks"][0]["agent_id"] = enabled[0].agent_id

    def render(item, invitation):
        return "```agent-collaboration\n" + json.dumps(item, ensure_ascii=False, indent=2) + "\n```\n" + invitation

    return (
        "你是本次协作的入口。请读取完整用户原文，按语义确定负责人、最终答复者和任务依赖，"
        "不要按提及顺序确定角色。未指定最终答复者时默认最初承接任务者。\n"
        "首个路由对象只负责解读原文。按明确委派分别填 owner_id、final_responder_id 和各任务的 agent_id，"
        "用 depends_on 表达实际先后条件。引用、举例或被否定的姓名不据此生成任务或邀请。\n"
        "新协作只定义当前任务。复用旧协作成果时，在当前任务的 instruction 中保留可核对的来源和版本。"
        "depends_on 只填写当前计划内的 task_id。来源或版本缺失时按现有材料说明缺口，不编造。\n"
        "可用身份：" + json.dumps([dict(id=a.agent_id, name=a.name) for a in registry.enabled_agents()], ensure_ascii=False) + "\n"
        "入口只规划，不执行计划中的修改或命令。实际工作任务交给调度器执行。\n"
        + PLANNING_ROLE_CONTRACT + "\n"
        + (INVITATION_CONTRACT.replace("，例如 @DeepSeek Harness @Grok", "") if partial else INVITATION_CONTRACT) + "\n"
        + "读文件、查数据库、独立审核、改文件、跑命令等均为实际工作，按上述邀请规则选择状态。\n"
        + ("纯问答、没有要执行的实际工作时" if managed else "纯问答、无任何要执行的修改或命令时")
        + "，直接答复并返回 completed，plan 的 tasks 用空数组 []，不要挂任务。\n"
        "尚需用户真实决定时不是 completed。没有实际业务任务的 waiting_user 必须省略整个 plan，"
        "即使负责人已明确也不提交 tasks: []；不要为通过校验虚构任务。只在收到有效回答后继续，不从示例推定选择。\n"
        "角色有实质歧义时，先排入角色和依赖均已明确、可独立执行的任务，"
        "暂不排入依赖待澄清角色的任务。需要用户真实决定时返回 waiting_user，并在 questions 列出具体问题。"
        "如当前计划中已有已确定可独立推进的任务，仍可以返回 waiting_user，同时显式给出 independent_task_ids（任务ID数组）；"
        "列入的每一项必须能明确证明不受 questions 任何一项影响，未列入的保持等待，不从任务描述猜测。"
        "缺乏明确独立性时省略 independent_task_ids，仍全局等待。等待中不得新增对其他Agent的邀请或改变现有授权。"
        "若负责人仍未确定，省略 plan 和邀请，待用户回答后重做入口分工。"
        "blocked 且无任务时同样省略 plan。有任务时必须提供 plan。\n"
        "工作台负责后续调度：通过本次结果/计划及末行邀请组织协作，不自行通过工具启动其他 Agent。"
        "不要声称尚未执行的任务已经完成。\n"
        + ("只提交一个专用协议块。仅交流时 handoff.evidence 填“仅交流”。格式示范见材料之后。"
           if managed else "可读答复之后输出且仅输出一个 ```agent-collaboration JSON 协议块，结构参考：\n"
        + json.dumps(example, ensure_ascii=False) + "\n纯问答直接答复示例：\n"
        + json.dumps(direct, ensure_ascii=False)
        + "\n无业务任务、仅等待用户选择的示例（省略 plan）：\n"
        + json.dumps(waiting, ensure_ascii=False)
        + ("" if partial else "\n以下完整示例只展示合同；按用户原文及可用身份填写，不复制示例任务。\n"
        "示例一：Codex 负责验收，DSH 执行唯一任务，Grok 只作最终答复；只邀请 DSH：\n"
        + render(final_only, "@DeepSeek Harness")
        + "\n示例二：DSH 与 Grok 各有一项普通任务，Codex 负责并最终汇总；两个邀请同一行：\n"
        + render(multi_target, "@DeepSeek Harness @Grok")
        + "\n示例三：负责人自查和授权他人并存，只邀请负责复核的 Grok：\n"
        + render(mixed, "@Grok")))
        + "\n" + file_plan_rule(registry) + "原始用户消息（完整）：\n" + content
    )


class ProtocolBlockError(ValueError):
    """The reply does not contain exactly one recognizable protocol block."""


def worker_reply_contract():
    return (
        "你是本次执行成员。只执行当前任务，不重复执行已有工作，不自行启动其他 Agent。"
        "不提交 plan，不邀请成员。只读任务和简答也须在可读正文后附上唯一完整的协议块。\n"
        + REPLY_CONTRACT
        + "遇到阻碍如实说明，使用 blocked。仅在确已完成时交接，逐项填写实际成果、依据和缺口。\n")


def parse_entry_response(text, registry=None, *, role="entry", phase="collaboration", trace=None, review_ids=()):
    registry = registry or default_registry()
    # The worker consumes exactly one current marker before staging. A residual
    # marker belongs to a different reply or to an ambiguous, unaccepted wrapper.
    managed = getattr(registry, 'on_demand', False)
    # Only host-owned categories enter diagnostics. Never copy exception messages.
    check = trace if trace is not None else {}
    blocks = list(re.finditer(r"^```agent-collaboration[ \t]*\r?\n(.*?)\r?\n```[ \t]*\r?$", text, re.M | re.S))
    check['blocks'] = len(blocks)
    if managed and RECEIPT_TRACE.search(text):
        check['gate'] = 'marker_residue'
        raise ProtocolBlockError("unexpected collaboration receipt marker")
    if len(blocks) != 1:
        check['gate'] = 'block_count'
        raise ProtocolBlockError("expected exactly one agent-collaboration block")
    block = blocks[0]
    before = text[:block.start()]
    # A candidate may contain nested fields before the version in any key order.
    if managed and '{' in before and re.search(r'"protocol_version"\s*:', before):
        check['gate'] = 'multiple_candidates'
        raise ProtocolBlockError("multiple possible collaboration replies")
    check['gate'] = 'invitation'
    tail = text[block.end():].strip("\r\n \t")
    if len(tail.splitlines()) > 1:
        raise ValueError("Put all invitations on a single line after the protocol block")
    targets = terminal_invitation(text, registry) if tail else ()
    if tail and not targets:
        raise ValueError("After the protocol block use one @Name invitation line, or remove the tail")
    check['gate'] = 'payload'
    payload = loads_payload(block.group(1), registry=registry, role=role, phase=phase,
                            invitation_ids=targets, review_ids=review_ids)
    if managed and (PLACEHOLDER in text or PLACEHOLDER in json.dumps(payload, ensure_ascii=False)):
        check['gate'] = 'example'
        raise ValueError("unfilled collaboration example")
    check['gate'] = 'plan'
    if role == "entry" and payload["status"] not in {"waiting_user", "blocked"} and "plan" not in payload:
        raise ValueError("initial plan required unless asking user or blocked")
    if role in ("entry", "owner") and "plan" in payload:
        task_files.check_plan(registry, payload["plan"])
        if role == "entry" and managed and task_files.duplicate_work(payload["plan"]["tasks"]):
            raise ValueError("duplicate work under different task IDs")
    if (role == "entry" and payload["status"] == "completed"
            and not getattr(registry, "on_demand", False)
            and getattr(registry, "member_files_mode", "none") != "none"):
        raise ValueError("本次文件任务尚未实际执行，不能在入口直接完成。")
    if targets and role == "entry" and "plan" in payload:
        tasks = payload.get("plan", {}).get("tasks", [])
        if any(not any(t["agent_id"] == target for t in tasks) for target in targets):
            raise ValueError("Each invited agent needs an assigned task in plan.tasks")
    check.pop('gate', None)
    return text[:block.start()].strip(), payload
