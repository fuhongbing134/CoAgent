"""Pure C2 conversation transitions; callers own locks and atomic persistence."""

from copy import deepcopy
import uuid

from .answers import ANSWER_STATUSES, parse_result
from .budgets import Limits
from .common import DocsError, canonical, digest


def _identifier(value):
    return isinstance(value, str) and bool(value) and len(value) <= 200


def _answer_text(answer):
    if (not isinstance(answer, dict) or not isinstance(answer.get("status"), str)
            or answer["status"] not in ANSWER_STATUSES
            or not isinstance(answer.get("statements"), list)
            or not isinstance(answer.get("limitations"), list)
            or not all(isinstance(item, str) for item in answer["limitations"])):
        raise DocsError("conversation_corrupt", "资料问答记录不是已校验回答", 503)
    texts = []
    for statement in answer["statements"]:
        if not isinstance(statement, dict) or not isinstance(statement.get("text"), str):
            raise DocsError("conversation_corrupt", "资料问答正文损坏", 503)
        texts.append(statement["text"])
    texts.extend("限制：" + item for item in answer["limitations"])
    return "\n".join(texts)


def _eligible_turns(state):
    required = {"schema_version", "conversation_id", "snapshot_id", "scope_digest",
                "revision", "readonly", "active_request_id", "turns", "summary", "summary_history"}
    if (not isinstance(state, dict) or not required.issubset(state)
            or type(state["schema_version"]) is not int or state["schema_version"] != 1
            or not all(_identifier(state[key]) for key in ("conversation_id", "snapshot_id", "scope_digest"))
            or type(state["revision"]) is not int or state["revision"] < 0
            or type(state["readonly"]) is not bool or not isinstance(state["turns"], list)
            or not isinstance(state["summary_history"], list)
            or (state["active_request_id"] is not None and not _identifier(state["active_request_id"]))):
        raise DocsError("conversation_corrupt", "资料会话身份或状态损坏", 503)
    eligible = []
    seen = set()
    for turn in state["turns"]:
        if (not isinstance(turn, dict) or not _identifier(turn.get("turn_id"))
                or turn["turn_id"] in seen or not isinstance(turn.get("question"), str)
                or turn.get("snapshot_id") != state["snapshot_id"]
                or turn.get("scope_digest") != state["scope_digest"]
                or type(turn.get("validated")) is not bool):
            raise DocsError("conversation_corrupt", "资料问答轮次身份损坏", 503)
        seen.add(turn["turn_id"])
        if turn["validated"]:
            text = _answer_text(turn.get("answer"))
            if turn.get("status") != turn["answer"]["status"]:
                raise DocsError("conversation_corrupt", "资料问答终态不一致", 503)
            eligible.append({"turn_id": turn["turn_id"], "question": turn["question"], "answer": text})
        elif (not isinstance(turn.get("status"), str)
              or turn["status"] not in {"failed", "cancelled"} or turn.get("answer") is not None):
            raise DocsError("conversation_corrupt", "未校验问答不能作为历史事实", 503)
    summary = state["summary"]
    if summary is not None:
        ids = [turn["turn_id"] for turn in eligible]
        covered = summary.get("covered_turn_ids") if isinstance(summary, dict) else None
        if (not isinstance(summary, dict) or type(summary.get("schema_version")) is not int
                or summary["schema_version"] != 1
                or summary.get("conversation_id") != state["conversation_id"]
                or summary.get("snapshot_id") != state["snapshot_id"]
                or summary.get("scope_digest") != state["scope_digest"]
                or not _identifier(summary.get("summary_id"))
                or not isinstance(summary.get("text"), str) or not summary["text"].strip()
                or not isinstance(covered, list) or not covered
                or covered != ids[:len(covered)]
                or type(summary.get("revision")) is not int
                or not 0 < summary["revision"] <= state["revision"]
                or not _identifier(summary.get("input_digest"))):
            raise DocsError("conversation_corrupt", "历史摘要的版本或覆盖范围损坏", 503)
    return eligible


def new_conversation(snapshot_id, scope_digest):
    if not _identifier(snapshot_id) or not _identifier(scope_digest):
        raise DocsError("conversation_invalid", "资料版本和授权范围不能为空")
    return {"schema_version": 1, "conversation_id": uuid.uuid4().hex,
            "snapshot_id": snapshot_id, "scope_digest": scope_digest, "revision": 0,
            "readonly": False, "active_request_id": None, "turns": [],
            "summary": None, "summary_history": []}


def _summary_payload(plan):
    return {"prior_summary": plan["prior_summary"], "turns": plan["turns"],
            "newly_covered_turn_ids": plan["newly_covered_turn_ids"]}


def plan_context(state, limits=Limits()):
    eligible = _eligible_turns(state)
    summary = state["summary"]
    covered = summary["covered_turn_ids"] if summary else []
    prior = {"summary_id": summary["summary_id"], "text": summary["text"]} if summary else None
    uncompressed = eligible[len(covered):]
    recent = []
    for turn in reversed(uncompressed):
        candidate = [turn, *recent]
        if len(candidate) > limits.history_turns or len(canonical(candidate)) > limits.history_chars:
            break
        recent = candidate
    moved = uncompressed[:len(uncompressed) - len(recent)]
    plan = {"conversation_id": state["conversation_id"], "snapshot_id": state["snapshot_id"],
            "scope_digest": state["scope_digest"], "request_id": state["active_request_id"],
            "expected_revision": state["revision"],
            "expected_summary_id": summary["summary_id"] if summary else None,
            "recent_turns": recent, "summary": prior, "summary_plan": None, "warnings": []}
    if moved:
        new_ids = [turn["turn_id"] for turn in moved]
        request = {key: plan[key] for key in ("conversation_id", "snapshot_id", "scope_digest",
                                              "request_id", "expected_revision", "expected_summary_id")}
        request.update(prior_summary=prior, turns=moved, covered_turn_ids=[*covered, *new_ids],
                       newly_covered_turn_ids=new_ids)
        payload = _summary_payload(request)
        request["input_digest"] = digest(payload)
        if len(canonical(payload)) > limits.summary_input_chars:
            plan["summary"] = None
            plan["warnings"].append("summary_input_limit: 早期上下文未使用，请按需重述")
        elif prior and len(prior["text"]) > limits.summary_output_chars:
            plan["summary"] = None
            plan["warnings"].append("summary_output_limit: 原摘要超过当前预算，早期上下文未使用")
        else:
            plan["summary_plan"] = request
    elif prior and len(prior["text"]) > limits.summary_output_chars:
        plan["summary"] = None
        plan["warnings"].append("summary_output_limit: 原摘要超过当前预算，早期上下文未使用")
    if len(recent) < min(len(uncompressed), limits.history_turns):
        plan["warnings"].append("history_limit: 已按完整问答轮缩小近期上下文")
    plan["input_digest"] = digest({key: value for key, value in plan.items() if key != "input_digest"})
    return plan


def validate_summary(raw, plan, limits=Limits()):
    result = parse_result(raw, limits.result_bytes, "summary_invalid")
    expected = plan["newly_covered_turn_ids"]
    if (set(result) != {"schema_version", "covered_turn_ids", "text"}
            or type(result["schema_version"]) is not int or result["schema_version"] != 1
            or result["covered_turn_ids"] != expected
            or not isinstance(result["text"], str) or not result["text"].strip()
            or len(canonical(result)) > limits.summary_output_chars
            or digest(_summary_payload(plan)) != plan["input_digest"]):
        raise DocsError("summary_invalid", "摘要结构、覆盖轮次或长度无效", 422)
    normalized = {key: plan[key] for key in ("conversation_id", "snapshot_id", "scope_digest", "input_digest")}
    normalized.update(schema_version=1, revision=plan["expected_revision"] + 1,
                      covered_turn_ids=list(plan["covered_turn_ids"]), text=result["text"])
    normalized["summary_id"] = digest(normalized)
    return normalized


def _active_request(state, request_id, *, allow_readonly=False):
    _eligible_turns(state)
    if (not _identifier(request_id) or state["active_request_id"] != request_id
            or any(turn["turn_id"] == request_id for turn in state["turns"])
            or (state["readonly"] and not allow_readonly)):
        raise DocsError("request_stale", "资料问答已停止、结束或会话只读", 409)


def apply_summary(state, plan, summary, *, request_id):
    _active_request(state, request_id)
    old = state["summary"]
    if (plan.get("request_id") != request_id or state["revision"] != plan["expected_revision"]
            or (old["summary_id"] if old else None) != plan["expected_summary_id"]
            or any(state[key] != plan[key] or summary.get(key) != plan[key]
                   for key in ("conversation_id", "snapshot_id", "scope_digest"))
            or summary.get("covered_turn_ids") != plan["covered_turn_ids"]
            or summary.get("input_digest") != plan["input_digest"]
            or summary.get("revision") != state["revision"] + 1):
        raise DocsError("summary_stale", "摘要版本已变化，未发布迟到结果", 409)
    result = deepcopy(state)
    if old:
        result["summary_history"].append(deepcopy(old))
    result["summary"] = deepcopy(summary)
    result["revision"] += 1
    _eligible_turns(result)
    return result


def append_turn(state, request_id, question, answer, *, allow_readonly=False):
    _active_request(state, request_id, allow_readonly=allow_readonly)
    if not isinstance(question, str) or not question.strip():
        raise DocsError("question_invalid", "问题不能为空")
    _answer_text(answer)
    result = deepcopy(state)
    result["turns"].append({"turn_id": request_id, "request_id": request_id,
                            "snapshot_id": state["snapshot_id"], "scope_digest": state["scope_digest"],
                            "question": question, "answer": deepcopy(answer),
                            "status": answer["status"], "validated": True})
    result["active_request_id"] = None
    result["revision"] += 1
    _eligible_turns(result)
    return result


def mark_failed(state, request_id, status, *, question=""):
    _active_request(state, request_id, allow_readonly=True)
    if not isinstance(status, str) or status not in {"failed", "cancelled"} or not isinstance(question, str):
        raise DocsError("failure_invalid", "问答失败终态无效")
    result = deepcopy(state)
    result["turns"].append({"turn_id": request_id, "request_id": request_id,
                            "snapshot_id": state["snapshot_id"], "scope_digest": state["scope_digest"],
                            "question": question, "answer": None, "status": status, "validated": False})
    result["active_request_id"] = None
    result["revision"] += 1
    _eligible_turns(result)
    return result
