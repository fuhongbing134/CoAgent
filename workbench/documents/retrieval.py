"""Deterministic, bounded lexical retrieval from verified Markdown snapshots."""
import re
import unicodedata
from collections import Counter

from .budgets import Limits
from .common import DocsError, digest
from .curated import question_purpose, source_role


_WORDS = re.compile(r"[a-z0-9_]+|[\u3400-\u9fff]+")
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_GENERIC = re.compile(
    r"为什么|什么|如何|是否|怎么|哪些|可以|能否|使用|当前|现在|配置|设置|默认|"
    r"用户|任务|工作台|项目|资料|功能|文档|说明|需求|架构|\b(?:agent|how|to|the|is)\b", re.I)


def _terms(text):
    tokens = []
    for word in _WORDS.findall(unicodedata.normalize("NFKC", text).lower()):
        if "\u3400" <= word[0] <= "\u9fff":
            tokens.extend(word[index:index + 2] for index in range(max(1, len(word) - 1)))
        else:
            tokens.append(word)
    return Counter(tokens)


def build_chunks(snapshot, limits=Limits()):
    """Index complete source lines; a long line remains one honest source line.

    `snapshot` is the verified result of Catalog.load_snapshot. Its validation
    is the persistence boundary and is not duplicated inside this indexer.
    """
    manifest = snapshot["manifest"]
    chunks = []
    for file in snapshot["files"]:
        lines = file["text"].split("\n")
        headings, sections, start, fence = [], [], 0, None
        for index, line in enumerate(lines):
            marker = _FENCE.match(line)
            if marker:
                value = marker.group(1)
                if fence is None:
                    fence = value
                elif value[0] == fence[0] and len(value) >= len(fence):
                    fence = None
                continue
            match = _HEADING.match(line) if fence is None else None
            if not match:
                continue
            if index > start:
                sections.append((start, index, " / ".join(value for _, value in headings)))
            level = len(match.group(1))
            headings = [(n, value) for n, value in headings if n < level]
            headings.append((level, match.group(2)))
            start = index
        sections.append((start, len(lines), " / ".join(value for _, value in headings)))
        for first, last, section in sections:
            position = first
            while position < last:
                end, length = position, 0
                while end < last:
                    addition = len(lines[end]) + (1 if end > position else 0)
                    if end > position and length + addition > limits.chunk_chars:
                        break
                    length += addition
                    end += 1
                text = "\n".join(lines[position:end])
                if text.strip():
                    item = dict(snapshot_id=manifest["snapshot_id"],
                                source_commit=manifest["source_commit"], file_id=file["file_id"],
                                path=file["path"], blob_id=file["blob_id"], section=section,
                                start_line=position + 1, end_line=end, text=text,
                                text_digest=digest(text.encode("utf-8")))
                    chunks.append(dict(item, chunk_id=digest(item)))
                if end == last:
                    break
                # Whole-line overlap, with at least one line of forward progress.
                next_start, overlap = end, 0
                while next_start > position + 1 and overlap < limits.overlap_chars:
                    next_start -= 1
                    overlap += len(lines[next_start]) + 1
                position = next_start
    return chunks


def retrieve(snapshot, question, *, context_terms=(), limits=Limits()):
    if not isinstance(question, str) or not question.strip() or len(question) > limits.question_chars:
        raise DocsError("invalid_question", "资料问题为空或超过长度预算")
    if (not isinstance(context_terms, (tuple, list))
            or any(not isinstance(value, str) for value in context_terms)
            or sum(map(len, context_terms)) > limits.history_chars + limits.summary_output_chars):
        raise DocsError("context_budget", "资料检索上下文不符合长度契约")
    query = _terms(question)
    supplemental = _terms(" ".join(context_terms))
    purpose = question_purpose(question)
    # Remove generic phrases *before* forming Chinese bigrams. Otherwise
    # “如何配置” contributes a spurious topical hit “何配”.
    topics = {term for term in _terms(_GENERIC.sub(" ", question)) if len(term) > 1}
    scored = []
    for chunk in build_chunks(snapshot, limits):
        title = _terms(chunk["section"])
        text = _terms(chunk["text"])
        # Distinct terms avoid rewarding repeated/injected keywords. The current
        # question dominates; context provides weaker topic/antecedent matches.
        direct = sum((4 if term in title else 1) for term in query if term in text or term in title)
        support = sum((4 if term in title else 1) for term in supplemental
                      if term not in query and (term in text or term in title))
        if direct or support:
            scored.append((direct, support, chunk))
    scored.sort(key=lambda value: (-value[0], -value[1], value[2]["path"], value[2]["start_line"]))
    # Promote one applicable passage before truncation. Leave the remaining
    # slots in the original order so contrary evidence can still be cited.
    for index, (direct, _, chunk) in enumerate(scored):
        if not direct or not topics or source_role(chunk) != purpose:
            continue
        first_line, _, rest = chunk["text"].partition("\n")
        body = rest if _HEADING.match(first_line) else chunk["text"]
        if topics.intersection(_terms(body)):
            scored.insert(0, scored.pop(index))
            break
    # Visit each matching section first, then other chunks, preserving rank
    # within each pass. This avoids one long file exhausting a six-chunk pack.
    first, rest, seen_sections = [], [], set()
    for _, _, chunk in scored:
        key = (chunk["path"], chunk["section"])
        (rest if key in seen_sections else first).append(chunk)
        seen_sections.add(key)
    selected, size = [], 0
    for chunk in first + rest:
        if len(selected) >= limits.evidence_chunks:
            break
        if size + len(chunk["text"]) > limits.evidence_chars:
            continue
        if any(chunk["file_id"] == previous["file_id"]
               and chunk["start_line"] >= previous["start_line"]
               and chunk["end_line"] <= previous["end_line"] for previous in selected):
            continue
        selected.append(chunk)
        size += len(chunk["text"])
    return selected
