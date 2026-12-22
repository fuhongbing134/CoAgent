"""Small reusable HTTP boundary for user task operations."""

import secrets
import sqlite3


def public_task(task):
    """Expose the safe recovery instruction, not an exception from a rejected call."""
    if task.get('state', {}).get('phase') == 'stopped':
        return dict(task, state=dict(task['state'], reason=''))
    if task.get('failure_message'):
        return dict(task, state=dict(task['state'], reason=task['failure_message']))
    return task


def handle_action_request(handler, store, token, on_change=None):
    """POST only. Host, Origin and per-process token are mandatory."""
    host = handler.headers.get("Host", "")
    port = handler.server.server_port
    if (host not in {f"127.0.0.1:{port}", f"localhost:{port}"}
            or handler.headers.get("Origin") != "http://" + host
            or not secrets.compare_digest(handler.headers.get("X-Capability-Token", ""), token)):
        handler.send_json(403, {"error": "same-origin authorization required"})
        return
    try:
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= 100000:
            raise ValueError("invalid content length")
        from workbench.collaboration.collaboration_protocol import strict_object
        payload = strict_object(handler.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("JSON object required")
        allowed = {"job_id", "conversation_id", "operation_id", "action", "content",
                   "round_limit", "question_generation", "candidate_version"}
        if payload.keys() - allowed:
            raise ValueError("unknown request fields")
        job_id, conversation_id = payload.get("job_id"), payload.get("conversation_id")
        if any(not isinstance(v, str) or not v.strip() or len(v) > 200 for v in (job_id, conversation_id)):
            raise ValueError("job_id/conversation_id required")
        if payload.get("action") == "view":
            handler.send_json(200, public_task(store.view(job_id, conversation_id)))
        else:
            extra = ({'question_generation':payload['question_generation']}
                     if 'question_generation' in payload else {})
            if 'candidate_version' in payload:
                extra['candidate_version'] = payload['candidate_version']
            changed = store.operate(job_id, conversation_id, payload.get("operation_id"), payload.get("action"),
                                    payload.get("content", ""), payload.get("round_limit"), **extra)
            if changed and on_change:
                try:
                    on_change(job_id)
                except RuntimeError:
                    # The operation is already durable. Do not suggest retrying
                    # the user's submission when the background start failed.
                    handler.send_json(503, {"error": "操作已保存，后台交接失败。请核对任务记录，勿重复提交。"})
                    return
            handler.send_json(200, {"changed": changed, "task": public_task(store.view(job_id, conversation_id)),
                                    "dispatch_pending": True})
    except (ValueError, UnicodeDecodeError, TypeError) as error:
        from workbench.collaboration.correction import BudgetError
        code = {'code': 'insufficient_budget'} if isinstance(error, BudgetError) else {}
        handler.send_json(400, {"error": str(error), **code})
    except sqlite3.Error:
        handler.send_json(503, {"error": "task storage unavailable"})
