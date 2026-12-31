"""Version 1 collaboration payload validation (no scheduling or semantic inference)."""

import copy
import json

from workbench.agents.agent_registry import default_registry

STATUSES = {"continue_work", "request_collaboration", "completed", "waiting_user", "blocked"}
PLAN_FIELDS = frozenset({"owner_id", "final_responder_id", "tasks"})
TASK_FIELDS = frozenset({"task_id", "agent_id", "instruction"})
OPTIONAL_TASK_FIELDS = frozenset({"depends_on"})
OWNER_EMPTY_PLAN_STATUSES = frozenset({"completed", "waiting_user", "blocked"})
HANDOFF_FIELDS = {"original_question", "response_or_changes", "evidence", "rejected_alternatives", "uncertainties", "expected_action"}
MISSING_PLAN = object()
PROTOCOL_FIELDS = frozenset({'protocol_version', 'status', 'handoff', 'questions'})
OPTIONAL_PROTOCOL_FIELDS = frozenset({'plan', 'blocked_reason', 'independent_task_ids', 'close_tasks'})


def _keys(value, path, required, optional=()):
    if not isinstance(value, dict):
        raise ValueError(f"{path} must be an object")
    missing = required - value.keys()
    extra = value.keys() - required - set(optional)
    if missing or extra:
        raise ValueError(f"{path}: supply missing fields {sorted(missing)} and remove unexpected fields {sorted(extra, key=str)}")


def _text(value, path):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{path} must be nonempty text")


def _validate_plan_structure(plan, registry, allow_empty=False):
    """Validate fields and normalize dependencies, without resolving their IDs."""
    _keys(plan, "plan", PLAN_FIELDS)
    registry.require(plan["owner_id"])
    registry.require(plan["final_responder_id"])
    tasks = plan["tasks"]
    if not isinstance(tasks, list) or (not tasks and not allow_empty):
        raise ValueError("tasks must be a nonempty list")
    graph = {}
    for index, task in enumerate(tasks):
        path = f"plan.tasks[{index}]"
        _keys(task, path, TASK_FIELDS, OPTIONAL_TASK_FIELDS)
        _text(task["task_id"], f"{path}.task_id")
        _text(task["instruction"], f"{path}.instruction")
        registry.require(task["agent_id"])
        deps = task.setdefault("depends_on", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) or not d.strip() for d in deps):
            raise ValueError("depends_on must be a list of task IDs")
        if task["task_id"] in graph:
            raise ValueError(f"{path}.task_id duplicates an earlier task in this plan")
        if len(set(deps)) != len(deps):
            raise ValueError(f"{path}.depends_on contains duplicate task IDs")
        graph[task["task_id"]] = deps
    return graph


def validate_plan(plan, registry, allow_empty=False):
    """Validate a complete plan, normalizing omitted dependencies in place."""
    graph = _validate_plan_structure(plan, registry, allow_empty)
    visited, active = set(), set()

    def visit(task_id):
        if task_id not in graph:
            raise ValueError(f"unknown dependency {task_id!r}; use a task_id in this job's plan")
        if task_id in active:
            raise ValueError(f"cyclic dependency through {task_id!r}; remove the cycle in depends_on")
        if task_id in visited:
            return
        active.add(task_id)
        for dep in graph[task_id]:
            visit(dep)
        active.remove(task_id)
        visited.add(task_id)

    for task_id in graph:
        visit(task_id)


def normalize_owner_plan(raw_plan, current_plan, *, status, registry=None):
    """Return a complete append-only plan without mutating either input.

    MISSING_PLAN distinguishes omission from an invalid explicit null. Callers
    must retain the raw input for revalidation against the transactional plan.
    """
    registry = registry or default_registry()
    merged = copy.deepcopy(current_plan)
    validate_plan(merged, registry)
    if raw_plan is MISSING_PLAN:
        return merged
    incoming = copy.deepcopy(raw_plan)
    _validate_plan_structure(incoming, registry, allow_empty=status in OWNER_EMPTY_PLAN_STATUSES)
    if any(incoming[k] != merged[k] for k in ("owner_id", "final_responder_id")):
        raise ValueError("cannot change roles")
    old_tasks = {t["task_id"]: t for t in merged["tasks"]}
    for task in incoming["tasks"]:
        old = old_tasks.get(task["task_id"])
        if old is not None:
            if old != task:
                raise ValueError("existing task definitions must not change")
        else:
            merged["tasks"].append(task)
    validate_plan(merged, registry)
    return merged


def validate_payload(payload, *, registry=None, require_plan=False, invitation_ids=(), role="owner", phase="collaboration",
                     review_ids=()):
    """invitation_ids are supplied by the later terminal-mention parser, not inferred here."""
    payload = copy.deepcopy(payload)
    registry = registry or default_registry()
    if role not in {"entry", "owner", "collaborator", "final"} or phase not in {"collaboration", "final_delivery"}:
        raise ValueError("invalid invocation context")
    optional = set(OPTIONAL_PROTOCOL_FIELDS)
    if review_ids and role == "owner" and phase == "collaboration":
        optional.add("reviewed_task_ids")
    _keys(payload, "protocol", PROTOCOL_FIELDS, optional)
    if review_ids:
        from .review_results import validate_decision
        validate_decision(payload, review_ids, invitation_ids)
    if type(payload["protocol_version"]) is not int or payload["protocol_version"] != 1:
        raise ValueError("unsupported protocol version")
    status = payload["status"]
    if not isinstance(status, str) or status not in STATUSES:
        raise ValueError("invalid status")
    if role == "entry" and status == "completed":
        plan = payload.get("plan")
        tasks = plan.get("tasks", []) if isinstance(plan, dict) else []
        if tasks:
            raise ValueError("Protocol incompatible: entry is planning-only; legacy completed reply with tasks preserved; do not automatically execute/retry. Verify prior effects first.")
    if role in {"collaborator", "final"} and (status == "continue_work" or "plan" in payload):
        raise ValueError("collaborator/final cannot continue or amend the plan")
    if require_plan and "plan" not in payload:
        raise ValueError("initial plan required")
    if "plan" in payload:
        if (role == "entry" and status == "waiting_user" and isinstance(payload["plan"], dict)
                and payload["plan"].get("tasks") == []):
            raise ValueError("waiting_user without business tasks must omit plan; do not invent tasks")
        if role == "owner":
            # Dependencies can reference persisted tasks omitted from this input.
            # Full validation is mandatory after normalization at acceptance.
            _validate_plan_structure(payload["plan"], registry, allow_empty=status in OWNER_EMPTY_PLAN_STATUSES)
        else:
            validate_plan(payload["plan"], registry, allow_empty=(role == "entry" and status == "completed"))
        if any(t["task_id"] == "__clarify_entry__" for t in payload["plan"]["tasks"]):
            raise ValueError("reserved system task ID: __clarify_entry__")
    _keys(payload["handoff"], "handoff", HANDOFF_FIELDS)
    for field, value in payload["handoff"].items():
        _text(value, f"handoff.{field}")
    questions = payload["questions"]
    if not isinstance(questions, list):
        raise ValueError("questions must be a list")
    for index, question in enumerate(questions):
        _text(question, f"questions[{index}]")
    if bool(questions) != (status == "waiting_user"):
        raise ValueError("questions required only for waiting_user")
    if 'close_tasks' in payload:
        if role != 'owner' or phase != 'collaboration' or status not in {'continue_work', 'completed'}:
            raise ValueError('close_tasks only allowed for owner continue_work/completed')
        close = payload['close_tasks']
        _keys(close, 'close_tasks', {'task_ids', 'reason'})
        _text(close['reason'], 'close_tasks.reason')
        ids = close['task_ids']
        if (not isinstance(ids, list) or not ids
                or any(not isinstance(t, str) or not t.strip() or t == '__clarify_entry__' for t in ids)
                or len(set(ids)) != len(ids)):
            raise ValueError('close_tasks requires distinct nonempty ordinary task IDs')
    if "independent_task_ids" in payload:
        if status != "waiting_user" or role not in {"entry", "owner"} or phase != "collaboration":
            raise ValueError("independent_task_ids only allowed for entry/owner waiting_user")
        ids = payload["independent_task_ids"]
        if (not isinstance(ids, list) or any(not isinstance(t, str) or not t.strip() for t in ids)
                or len(set(ids)) != len(ids) or "__clarify_entry__" in ids):
            raise ValueError("independent_task_ids must be distinct nonempty ordinary task IDs")
        if ids and "plan" not in payload and role == "entry":
            raise ValueError("entry independent task scope requires a plan")
        if ids and role == "entry" and any(t not in {item["task_id"] for item in payload["plan"]["tasks"]} for t in ids):
            raise ValueError("entry independent task scope must reference planned tasks")
    if status == "blocked":
        _text(payload.get("blocked_reason"), "blocked_reason")
    elif "blocked_reason" in payload:
        raise ValueError("blocked_reason only allowed for blocked")
    if not isinstance(invitation_ids, (list, tuple)):
        raise ValueError("invitation_ids must be a sequence")
    for target in invitation_ids:
        registry.require(target)
    if bool(invitation_ids) != (status == "request_collaboration"):
        raise ValueError("status/invitation conflict: request_collaboration requires a final @ invitation line; "
                         "all other statuses forbid it")
    if status == "request_collaboration" and role not in {"entry", "owner"}:
        raise ValueError("only entry/owner may invite")
    if phase == "final_delivery" and status != "completed":
        raise ValueError("final delivery must complete without further collaboration")
    return payload


_DIAGNOSTIC_KEYS = PLAN_FIELDS | TASK_FIELDS | OPTIONAL_TASK_FIELDS | HANDOFF_FIELDS | {
    "protocol_version", "status", "handoff", "questions", "plan", "blocked_reason",
    "independent_task_ids", "close_tasks", "task_ids", "reason",
}


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            # Unknown names may be sensitive or even impossible to UTF-8 encode.
            suffix = f": {key}" if key in _DIAGNOSTIC_KEYS else ""
            raise ValueError("duplicate JSON key" + suffix)
        result[key] = value
    return result


def _reject_constant(_):
    raise ValueError("invalid JSON number")


def strict_object(raw):
    """Decode one JSON object before duplicate keys can be overwritten."""
    try:
        value = json.loads(raw, object_pairs_hook=_unique_pairs, parse_constant=_reject_constant)
        if not isinstance(value, dict):
            raise ValueError("expected one object")
        # Escaped lone surrogates and non-finite floats cannot enter a UTF-8 receipt.
        json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
        return value
    except (RecursionError, TypeError) as exc:
        raise ValueError("invalid JSON object") from exc


def loads_payload(text, **kwargs):
    try:
        return validate_payload(strict_object(text), **kwargs)
    except RecursionError as exc:
        raise ValueError("protocol nesting too deep") from exc
