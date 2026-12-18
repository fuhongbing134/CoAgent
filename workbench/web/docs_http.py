"""Same-origin, capability-authorized C2 endpoints, separate from chat dispatch."""
import secrets

from workbench.documents.answers import parse_result
from workbench.documents.common import DocsError
from workbench.web.docs_page import DOCS_PAGE


def handle_docs(handler, parsed, method):
    path = parsed.path
    if path != "/docs" and not path.startswith("/api/docs/"):
        return False
    if not handler.capability_host_allowed():
        handler.send_json(403, {"error": "Invalid Host"})
        return True
    if path != "/docs":
        host = "http://" + handler.headers.get("Host", "")
        origin = handler.headers.get("Origin")
        if (not secrets.compare_digest(handler.headers.get("X-Capability-Token", ""), handler.CAPABILITY_TOKEN)
                or (method == "POST" and origin != host) or (origin is not None and origin != host)):
            handler.send_json(403, {"error": "资料接口要求同源授权"})
            return True
    if not getattr(handler.server, "docs_enabled", True):
        handler.send_json(404, {"error": "当前实例未启用资料问答"})
        return True
    if path == "/docs":
        if method == "GET":
            handler.send_bytes(200, "text/html; charset=utf-8", DOCS_PAGE.replace(
                "__CAPABILITY_TOKEN__", handler.CAPABILITY_TOKEN).encode("utf-8"))
        else:
            handler.send_json(405, {"error": "Method not allowed"})
        return True
    try:
        service = handler.docs_service()
        if method == "GET":
            if path == "/api/docs/collection":
                value = service.collection()
            elif path == "/api/docs/recommendation":
                value = service.recommendation()
            elif path.startswith("/api/docs/conversations/"):
                value = service.conversation(path.removeprefix("/api/docs/conversations/"))
            elif path.startswith("/api/docs/questions/"):
                value = service.request(path.removeprefix("/api/docs/questions/"))
            elif path.startswith("/api/docs/citations/"):
                value = service.citation(path.removeprefix("/api/docs/citations/"))
            else:
                raise DocsError("not_found", "未知资料接口", 404)
            handler.send_json(200, value)
            return True
        if handler.headers.get_content_type() != "application/json" or handler.headers.get("Transfer-Encoding"):
            raise DocsError("request_format", "资料接口要求定长JSON请求")
        try:
            length = int(handler.headers.get("Content-Length", "0"))
        except ValueError as error:
            raise DocsError("request_length", "请求长度无效") from error
        if not 0 < length <= 65536:
            raise DocsError("request_length", "资料请求为空或超过预算", 413)
        payload = parse_result(handler.rfile.read(length), 65536, "request_format")

        def fields(required):
            if set(payload) != set(required):
                raise DocsError("request_fields", "资料请求字段不匹配")

        if "expected_revision" in payload and type(payload["expected_revision"]) is not int:
            raise DocsError("revision", "无效的资料状态序号")
        status = 200
        if path == "/api/docs/collection":
            fields({"commit", "paths", "authorize_generation"})
            if payload["authorize_generation"] is not False:
                raise DocsError("authorization", "请先确认所选资料，再在首次发送时授权", 403)
            value = service.create_collection(payload["commit"], payload["paths"])
        elif path == "/api/docs/prepare":
            fields(set())
            value = service.prepare()
        elif path == "/api/docs/authorization":
            fields({"authorize_generation", "expected_revision"})
            value = service.authorize(**payload)
        elif path == "/api/docs/preview":
            fields({"mode", "commit", "paths", "expected_revision"})
            value = service.preview(**payload)
        elif path == "/api/docs/refresh":
            fields({"mode", "commit", "paths", "expected_revision", "preview_id"})
            value = service.apply_preview(**payload)
        elif path == "/api/docs/conversations":
            fields({"expected_revision"})
            value = service.create_conversation(**payload)
        elif path == "/api/docs/questions":
            fields({"question", "conversation_id", "snapshot_id", "request_id", "expected_revision"})
            value = service.ask(**payload)
            status = 202
        elif path.startswith("/api/docs/questions/") and path.endswith("/stop"):
            fields(set())
            value = service.stop(path.removeprefix("/api/docs/questions/").removesuffix("/stop"))
        else:
            raise DocsError("not_found", "未知资料接口", 404)
        handler.send_json(status, value)
    except DocsError as error:
        handler.send_json(error.status, {"error": str(error), "code": error.code})
    except (OSError, ValueError, TypeError, KeyError):
        handler.send_json(503, {"error": "资料状态或配置不可用，未派发新任务", "code": "docs_unavailable"})
    return True
