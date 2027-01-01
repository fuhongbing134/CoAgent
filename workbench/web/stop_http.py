"""Loopback authorization and exact-target controls for shared chat."""

import re
import sqlite3

from workbench.collaboration.collaboration_protocol import strict_object
from workbench.execution.recovery import RecoveryConflict
from workbench.execution.stop_scope import StopConflict, single_control, stop_message


def _one(handler, name):
    values = handler.headers.get_all(name, [])
    return values[0] if len(values) == 1 else ''


def _authorized(handler):
    return (_one(handler, 'Host') and _one(handler, 'X-Capability-Token')
            and handler.delivery_authorized())


def read_view(handler, room):
    views = getattr(handler.server, 'stop_views', None)
    if views is not None and room and len(room) <= 200 and _authorized(handler):
        return views.get(_one(handler, 'X-Stop-View'), room)
    return None


def additional_cards(db, room):
    """Keep actionable, unsettled and recent stop results beyond the normal page."""
    # Rank by actual decision order. An old plan may have been stopped just now.
    rows = db.execute("""WITH latest AS (
            SELECT e.job_id FROM collab_events e JOIN collab_bindings b USING(job_id)
            WHERE b.conversation_id=? AND e.kind IN ('cancel_then_stop','cancel_then_cleanup')
              AND e.state!='cancelled' ORDER BY e.rowid DESC LIMIT 20)
        SELECT b.job_id FROM collab_bindings b JOIN collab_lifecycle l USING(job_id)
        JOIN collab_jobs j USING(job_id)
        WHERE b.conversation_id=? AND (
            (j.stopped=0 AND l.phase NOT IN ('completed','stopped','failed','interrupted'))
            OR b.job_id IN (SELECT job_id FROM latest)
            OR EXISTS (SELECT 1 FROM collab_events e WHERE e.job_id=b.job_id
                       AND e.kind IN ('cancel_then_stop','cancel_then_cleanup')
                       AND e.state IN ('pending','claimed'))
            OR EXISTS (SELECT 1 FROM collab_calls c WHERE c.job_id=b.job_id AND c.state='reserved')
            OR b.job_id IN (SELECT source_job_id FROM execution_runs
                            WHERE state IN ('pending','running','quiescing')))
        ORDER BY b.rowid DESC""", (room, room))
    return [row[0] for row in rows]


def present_messages(handler, data, view):
    if view is None:
        return
    data['stop_supported'] = True
    with handler.ACTIVE_RUNS_LOCK:
        for message in data['messages']:
            if (message['source'] != 'workbench' or message['status'] != 'pending'
                    or message['conversation_id'] != view.room):
                continue
            run = handler.ACTIVE_RUNS.get(message['id'])
            if (run and run['message_id'] == message['id']
                    and run['agent_id'] == message['sender_id'] and message['recipient_id'] == 'user'):
                control = single_control(view, run)
                if control:
                    message['stop_control'] = control


def require_headers(handler):
    if (not _authorized(handler) or _one(handler, 'Origin') != 'http://' + _one(handler, 'Host')):
        raise PermissionError
    if (handler.path not in ('/api/stop', '/api/collaboration/action')
            or not _one(handler, 'Content-Length') or handler.headers.get('Transfer-Encoding') is not None
            or _one(handler, 'Content-Type').partition(';')[0].strip().lower() != 'application/json'):
        raise ValueError('停止操作需要单一 JSON 请求。')


def credentials(handler, *, job=False):
    views = getattr(handler.server, 'stop_views', None)
    view = views.get(_one(handler, 'X-Stop-View')) if views else None
    proof = _one(handler, 'X-Stop-Proof')
    if not view or not re.fullmatch('[0-9a-f]{128}' if job else '[0-9a-f]{64}', proof):
        raise StopConflict('停止依据缺失或失效，请刷新原对话。')
    return view, proof


def handle_message(handler):
    try:
        require_headers(handler)
        length = int(_one(handler, 'Content-Length'))
        if not 0 < length <= 100_000:
            raise ValueError
        body = strict_object(handler.rfile.read(length).decode('utf-8'))
        mid = body.get('message_id')
        if set(body) != {'message_id'} or type(mid) is not int or not 0 < mid < 2**53:
            raise ValueError
    except PermissionError:
        handler.send_json(403, {'error': '请从本机工作台操作。'})
        return
    except ValueError:
        handler.send_json(400, {'error': '每次只能停止一条回答或一次分工。请刷新工作台。'})
        return
    try:
        view, proof = credentials(handler)
        with handler.ACTIVE_RUNS_LOCK:
            run = handler.ACTIVE_RUNS.get(mid)
        if not run or run['message_id'] != mid:
            raise StopConflict('原运行已不在当前登记中。')
        result = stop_message(view, proof, run, path=handler.model_database(),
                              connect=handler.connect_workbench, now=handler.utc_now)
    except (ValueError, RecoveryConflict):
        handler.send_json(409, {'error': '目标或依据已变化，本次未停止。请核对原消息或任务卡。'})
    except (sqlite3.Error, OSError, RuntimeError):
        handler.send_json(503, {'error': '停止结果待核，请查看原消息与退出状态，勿重复提交。'})
    else:
        handler.send_json(200, {'stopped': 1, 'message_id': mid, 'stop_outcome': result})
