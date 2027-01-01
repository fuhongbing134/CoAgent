"""Small reusable HTTP boundary for user task operations."""

import json
import secrets
import sqlite3

from workbench.collaboration.collaboration_actions import UnreadablePlan


def public_task(task):
    """Expose the safe recovery instruction, not an exception from a rejected call."""
    if 'spec_summary' in task and isinstance(task.get('plan'), dict):
        from .project_specs import delivery_answer, public_answer, public_instruction
        tasks = [dict(t, instruction=public_instruction(t['instruction'])) for t in task['plan'].get('tasks', [])
                 if isinstance(t, dict) and isinstance(t.get('instruction'), str)]
        task = dict(task, plan=dict(task['plan'], tasks=tasks))
        state = task.get('state', {})
        if state.get('final_text'):
            answer = state['final_text']
            counts = task.get('incomplete_delivery')
            if counts and state.get('reason') == answer:
                # Older system closeouts duplicated raw failure extracts in both fields.
                answer = answer.partition('【已有成果与未完成原因摘录】')[0].rstrip()
                notice = '最终答复未完成，工作台已按已有成果收尾。'
                if answer.endswith('【系统收尾】没有剩余最终调用额度；未调用最终Agent。'):
                    notice = '已用完调用额度，工作台未调用最终答复者，已按已有成果收尾。'
                elif answer.endswith('【系统收尾】最终Agent调用失败，未获得有效最终答复；保留失败原件，未自动重试。'):
                    notice = '最终答复调用失败，工作台已按已有成果收尾，未自动重试。'
                state = dict(state, reason=notice)
            task['state'] = dict(state, final_text=delivery_answer(public_answer(answer), counts))
    if task.get('state', {}).get('phase') == 'stopped':
        return dict(task, state=dict(task['state'], reason=''))
    if task.get('failure_message'):
        return dict(task, state=dict(task['state'], reason=task['failure_message']))
    return task


def read_public_task(store, job_id, conversation_id, *, stop_view=None):
    """Older card adapters already provide a read-only view without a saved plan."""
    read = getattr(store, "view_for_display", store.view)
    if stop_view is not None and hasattr(store, "view_for_display"):
        return public_task(read(job_id, conversation_id, stop_view=stop_view))
    return public_task(read(job_id, conversation_id))


def handle_action_request(handler, store, token, on_change=None, on_cancel=None):
    """POST only. Host, Origin and per-process token are mandatory."""
    host = handler.headers.get("Host", "")
    port = handler.server.server_port
    if (host not in {f"127.0.0.1:{port}", f"localhost:{port}"}
            or handler.headers.get("Origin") != "http://" + host
            or not handler.headers.get("X-Capability-Token", "").isascii()
            or not secrets.compare_digest(handler.headers.get("X-Capability-Token", ""), token)):
        handler.send_json(403, {"error": "same-origin authorization required"})
        return
    cancelling = False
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
        viewing = payload.get("action") == "view"
        if not viewing:
            extra = ({'question_generation':payload['question_generation']}
                     if 'question_generation' in payload else {})
            if 'candidate_version' in payload:
                extra['candidate_version'] = payload['candidate_version']
            cancelling = payload.get('action') in ('stop', 'cleanup')
            if cancelling:
                if set(payload) != {'job_id', 'conversation_id', 'operation_id', 'action'}:
                    raise ValueError('仅允许对一个原任务提交一次操作。')
                from workbench.web.stop_http import credentials, require_headers
                require_headers(handler)
                from workbench.collaboration.stop_impact import StopDecision
                extra['expected_stop'] = StopDecision(*credentials(handler, job=True))
            changed = store.operate(job_id, conversation_id, payload.get("operation_id"), payload.get("action"),
                                    payload.get("content", ""), payload.get("round_limit"), **extra)
            notify = on_cancel if cancelling else on_change
            if changed and notify:
                try:
                    if cancelling and extra['expected_stop'].originals:
                        notify(job_id, handoff=(payload['operation_id'], extra['expected_stop'].originals))
                    else:
                        notify(job_id)
                except Exception:
                    # The operation is already durable. Do not suggest retrying
                    # the user's submission when the background start failed.
                    handler.send_json(503, {"error": "操作已保存，后台交接失败。请核对任务记录，勿重复提交。"})
                    return
        try:
            task = read_public_task(store, job_id, conversation_id,
                                    stop_view=extra['expected_stop'].view if cancelling else None)
        except (UnreadablePlan, json.JSONDecodeError, UnicodeDecodeError, RecursionError):
            # A stored plan may be unreadable even after a committed operation.
            handler.send_json(503, {"error": "任务记录无法核实。请检查原运行和已有成果，勿重复提交。"})
            return
        except (ValueError, TypeError, PermissionError):
            if not cancelling:
                raise
            handler.send_json(503, {"error": "操作已保存，任务状态待核。请核对原任务，勿重复提交。"})
            return
        handler.send_json(200, task if viewing else {"changed": changed, "task": task, "dispatch_pending": True})
    except PermissionError:
        handler.send_json(403, {"error": "请从本机工作台操作。"})
    except (ValueError, UnicodeDecodeError, TypeError) as error:
        from workbench.execution.stop_scope import StopConflict
        if isinstance(error, StopConflict) or (cancelling and 'expected_stop' in extra):
            handler.send_json(409, {'error': '协作或确认范围已变化，请重新核对原任务。'})
            return
        from workbench.collaboration.correction import BudgetError
        code = {'code': 'insufficient_budget'} if isinstance(error, BudgetError) else {}
        handler.send_json(400, {"error": str(error), **code})
    except (sqlite3.Error, OSError, RuntimeError):
        handler.send_json(503, {"error": "任务状态待核，请查看原记录，勿重复提交。"})
