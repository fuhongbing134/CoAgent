"""Real metadata-only source events, separate from ordinary chat authority."""
import re

from .answers import parse_result
from .common import DocsError, canonical, digest

SOURCE_FIELDS = frozenset({"type", "version", "request_id", "purpose", "child_id", "conversation_id",
                           "collection_id", "snapshot_id", "scope_digest", "input_digest"})


def reserved(conversation_id):
    return isinstance(conversation_id, str) and conversation_id.startswith("docs:")


def source_payload(context, purpose):
    value = {key: context[key] for key in SOURCE_FIELDS - {"type", "version", "purpose"}}
    return dict(value, type="docs_qa_source", version=1, purpose=purpose)


def validate_source_event(message, run=None):
    value = parse_result(message["content"], 4096, "source_invalid")
    if (set(value) != SOURCE_FIELDS or value["type"] != "docs_qa_source"
            or type(value["version"]) is not int or value["version"] != 1
            or not isinstance(value["purpose"], str) or value["purpose"] not in {"summary", "answer"}
            or any(not isinstance(value[key], str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", value[key])
                   for key in SOURCE_FIELDS - {"type", "version", "purpose"})
            or any(not re.fullmatch(r"[a-f0-9]{64}", value[key])
                   for key in ("child_id", "snapshot_id", "scope_digest", "input_digest"))
            or message["conversation_id"] != "docs:" + value["collection_id"]
            or (message["sender_id"], message["recipient_id"]) != ("codex", "user")
            or canonical(value) != message["content"]
            or digest([value["request_id"], value["purpose"], value["input_digest"]]) != value["child_id"]):
        raise DocsError("source_invalid", "资料调用来源身份无效", 409)
    if run is not None and (run["source_kind"] != "docs_qa"
                            or run["source_job_id"] is not None or run["source_call_id"] is not None
                            or run["source_message_id"] != message["id"]
                            or run["conversation_id"] != message["conversation_id"] or run["agent_id"] != "codex"):
        raise DocsError("source_invalid", "资料来源与原执行身份不一致", 409)
    if run is not None:
        snapshot = parse_result(run["config_snapshot"], 1024 * 1024, "source_invalid")
        if snapshot.get("docs_source_sha256") != digest(value) or snapshot.get("docs_purpose") != value["purpose"]:
            raise DocsError("source_invalid", "资料来源已偏离原准入时冻结的身份", 409)
    return value
