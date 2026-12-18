"""Local document selection. Previewing a candidate never publishes a snapshot."""
from .common import DocsError, digest
from .curated import DEFAULT_PATHS


def inspect_selection(catalog, mode, commit, paths, current, *, startup=None):
    """Resolve each mutable ref once. Only the resulting object ID may be built."""
    if mode == "manual" and (not isinstance(commit, str) or not commit.strip()):
        raise DocsError("invalid_commit", "自选资料需要指定提交、分支或标签")
    if (mode not in ("current", "curated", "manual", "starter")
            or not isinstance(commit, str) or not isinstance(paths, list)
            or (mode != "manual" and paths) or (mode == "starter" and commit)):
        raise DocsError("selection", "请核对资料选择方式和版本")
    if mode == "starter":
        return catalog.recommendation()
    if mode == "current":
        if not current:
            raise DocsError("no_collection", "当前没有可比较的资料", 409)
        paths = current["scope"]
    elif mode == "curated":
        paths = DEFAULT_PATHS
    if startup is not None:
        head = startup
    elif not commit:
        head = catalog.head()
    else:
        head = {"source_commit": commit, "branch": None}
    candidate = catalog.inspect(head["source_commit"], paths, allow_missing=mode in ("curated", "current"))
    if mode == "current":
        if candidate["missing_paths"]:
            raise DocsError("source_missing", "原资料清单缺少 " + "、".join(candidate["missing_paths"])
                            + "。可继续使用原版，或在高级设置中重新选择资料。", 409)
        # The original scope is fixed. New recommendations require a separate opt-in.
        candidate["missing_paths"] = current["missing_paths"][:]
    if not candidate["paths"]:
        raise DocsError("recommendation_empty", "该版本没有可用的推荐资料，请在高级设置中选择文件")
    candidate["branch"] = head["branch"]
    candidate["mode"] = current["mode"] if mode == "current" else mode
    return candidate


def difference(catalog, current, target, revision, selection):
    source = catalog.load_snapshot(current["active_snapshot"])["manifest"]
    before = {item["path"]: item["raw_sha256"] for item in source["files"]}
    after = target["hashes"]
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    modified = sorted(path for path in before.keys() & after.keys() if before[path] != after[path])
    return {**{k: v for k, v in target.items() if k != "hashes"},
            "added": added, "removed": removed, "modified": modified,
            "changed": bool(added or removed or modified),
            "preview_id": digest([source["snapshot_id"], revision, selection, target])}


def grant_for(state):
    """A grant is never a portable boolean. Bind it to the exact active scope."""
    if not state["authorized"]:
        return None
    collection = state["collection"]
    if not collection or not {"collection_id", "active_snapshot", "scope"}.issubset(collection):
        raise DocsError("state_corrupt", "资料许可缺少对应的版本", 503)
    return digest([state["workbench_id"], collection["collection_id"], collection["active_snapshot"],
                   collection["scope"], state["revision"]])


def advance(state):
    # Call only under the DocsService state lock. A later save publishes the
    # pointer, the grant and its generation together, or rolls them all back.
    state["revision"] += 1
    state["grant"] = grant_for(state)


def check_sources(snapshot, citations):
    """Validate stored quotes against this conversation's bytes, even after a scope change."""
    manifest = snapshot["manifest"]
    files = {item["file_id"]: item for item in snapshot["files"]}
    lines = {}
    for item in citations:
        error = DocsError("state_corrupt", "历史引用与原资料不符，未改写原记录", 503)
        if not isinstance(item, dict) or not isinstance(item.get("file_id"), str):
            raise error
        key = item["file_id"]
        file = files.get(key)
        first, last, quote = item.get("start_line"), item.get("end_line"), item.get("quote")
        if (not file or any(item.get(k) != file[k] for k in ("path", "blob_id"))
                or any(item.get(k) != manifest[k] for k in ("source_commit", "snapshot_id"))
                or type(first) is not int or type(last) is not int or not 1 <= first <= last <= file["line_count"]
                or not isinstance(quote, str) or not quote.strip()
                or digest(quote.encode("utf-8")) != item.get("quote_digest")):
            raise error
        if key not in lines:
            lines[key] = file["text"].split("\n")
        text = quote.removesuffix("\n")
        if text.count("\n") != last - first or text not in "\n".join(lines[key][first - 1:last]):
            raise error
