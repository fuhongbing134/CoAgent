"""Strict model-result boundary and host-owned C2 citation metadata."""

from .budgets import Limits
from .common import DocsError, canonical, digest, strict_json
from .curated import source_role


ANSWER_STATUSES = frozenset({"answered", "insufficient_evidence", "conflicting_evidence"})


def parse_result(raw, max_bytes, code="answer_invalid"):
    """Reject partial/ambiguous JSON before any result becomes application state."""
    try:
        if isinstance(raw, bytes):
            encoded = raw
            text = raw.decode("utf-8")
        elif isinstance(raw, str):
            text = raw
            encoded = raw.encode("utf-8")
        else:
            raise ValueError("Text result required")
        if len(encoded) > max_bytes:
            raise ValueError("Result exceeds byte budget")
        value = strict_json(text)
        if not isinstance(value, dict):
            raise ValueError("Object result required")
        return value
    except (ValueError, UnicodeError, RecursionError) as error:
        raise DocsError(code, "模型结果不是预算内的唯一、完整JSON对象", 422) from error


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _evidence_index(chunks, snapshot_id):
    """The caller supplies the current host-verified packet, never model paths."""
    if not isinstance(chunks, list):
        raise DocsError("evidence_invalid", "本轮证据包无效", 503)
    indexed = {}
    required = {"chunk_id", "snapshot_id", "source_commit", "file_id", "path",
                "blob_id", "section", "start_line", "end_line", "text", "text_digest"}
    for chunk in chunks:
        if (not isinstance(chunk, dict) or not required.issubset(chunk)
                or chunk["snapshot_id"] != snapshot_id
                or not all(isinstance(chunk[key], str) for key in required
                           - {"start_line", "end_line"})
                or not chunk["chunk_id"] or chunk["chunk_id"] in indexed
                or type(chunk["start_line"]) is not int or chunk["start_line"] < 1
                or type(chunk["end_line"]) is not int
                or chunk["end_line"] < chunk["start_line"]):
            raise DocsError("evidence_invalid", "本轮证据身份或行范围无效", 503)
        indexed[chunk["chunk_id"]] = chunk
    return indexed


def _citation(chunk, quote):
    position = chunk["text"].find(quote)
    if position < 0:
        raise DocsError("citation_invalid", "引用引文不在本轮原文片段中", 422)
    first = chunk["start_line"] + chunk["text"].count("\n", 0, position)
    last = first + quote.count("\n") - int(quote.endswith("\n"))
    if first > chunk["end_line"] or last > chunk["end_line"]:
        raise DocsError("citation_invalid", "引用超过本轮片段行范围", 422)
    citation = {key: chunk[key] for key in (
        "chunk_id", "snapshot_id", "source_commit", "file_id", "path",
        "blob_id", "section", "text_digest")}
    citation.update(start_line=first, end_line=last, quote=quote,
                    quote_digest=digest(quote.encode("utf-8")))
    return citation


def validate_answer(raw, evidence_chunks, snapshot_id, limits=Limits(), *, purpose=None):
    """Check references, not the semantic truth of a model's interpretation."""
    result = parse_result(raw, limits.result_bytes)
    fields = {"schema_version", "status", "statements", "limitations"}
    if (set(result) != fields or type(result["schema_version"]) is not int
            or result["schema_version"] != 1
            or not isinstance(result["status"], str)
            or result["status"] not in ANSWER_STATUSES
            or not isinstance(result["statements"], list)
            or not isinstance(result["limitations"], list)
            or not all(_text(item) for item in result["limitations"])):
        raise DocsError("answer_invalid", "回答字段、状态或说明无效", 422)
    if ((result["status"] != "insufficient_evidence" and not result["statements"])
            or (result["status"] == "insufficient_evidence" and not result["limitations"])):
        raise DocsError("answer_invalid", "回答缺少事实或资料不足说明", 422)
    indexed = _evidence_index(evidence_chunks, snapshot_id)
    citations = []
    seen = set()
    for statement in result["statements"]:
        if (not isinstance(statement, dict)
                or set(statement) != {"text", "evidence_refs"}
                or not _text(statement["text"])
                or not isinstance(statement["evidence_refs"], list)
                or not statement["evidence_refs"]):
            raise DocsError("answer_invalid", "每条事实必须提供本轮原文引用", 422)
        for reference in statement["evidence_refs"]:
            if (not isinstance(reference, dict)
                    or set(reference) != {"chunk_id", "quote"}
                    or not _text(reference["chunk_id"]) or not _text(reference["quote"])
                    or reference["chunk_id"] not in indexed):
                raise DocsError("citation_invalid", "引用身份或字段不属于本轮证据包", 422)
            key = (reference["chunk_id"], reference["quote"])
            citation = _citation(indexed[reference["chunk_id"]], reference["quote"])
            if key not in seen:
                seen.add(key)
                citations.append(citation)
    normalized = {"schema_version": 1, "status": result["status"],
                  "statements": result["statements"], "limitations": result["limitations"], "citations": citations}
    if len(canonical(normalized).encode("utf-8")) > 4 * limits.result_bytes:
        raise DocsError("answer_invalid", "回答及宿主引用元数据超过规范化结果预算", 422)
    # Check every reference and size limit first. Invalid model output must
    # still fail, never become a valid "insufficient evidence" answer.
    limitation = None
    if purpose == "live":
        limitation = "资料只能说明所选版本的文档内容，不能证明本机实际运行状态或配置。"
    elif purpose == "usage" and citations and all(
            source_role(indexed[item["chunk_id"]]) == "requirement" for item in citations):
        limitation = "本次引用只有需求或提案，尚不能确认功能已上线或当前可用。"
    if limitation and result["status"] != "conflicting_evidence":
        return {"schema_version": 1, "status": "insufficient_evidence", "statements": [],
                "limitations": [limitation], "citations": []}
    return normalized
