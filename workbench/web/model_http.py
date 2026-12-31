"""Authenticated chat-only model preferences and explicit per-agent session detachment."""
from contextlib import closing
import hmac
import json
import re
import secrets
import sqlite3
from urllib.parse import parse_qs

from workbench.adapters.model_selection import capability, client_menu
from workbench.agents import model_settings as settings
from workbench.documents.source import reserved

PREFERENCES = '/api/model-settings'
RESET = '/api/model-session-reset'


def _room(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or reserved(value):
        raise ValueError('请选择共享对话。')
    return value


def _idle(db, room):
    queries = (
        "SELECT 1 FROM workbench_messages WHERE conversation_id=? AND status='pending'",
        "SELECT 1 FROM execution_domains WHERE conversation_id=? AND (state!='idle' OR fresh_required=1)",
        "SELECT 1 FROM execution_runs WHERE conversation_id=? AND state IN ('pending','running','quiescing')",
        "SELECT 1 FROM execution_sessions WHERE conversation_id=? AND owner_run_id IS NOT NULL",
        """SELECT 1 FROM collab_bindings b LEFT JOIN collab_jobs j USING(job_id)
           LEFT JOIN collab_lifecycle l USING(job_id) WHERE b.conversation_id=?
           AND (j.stopped IS NULL OR (j.stopped=0 AND
                COALESCE(l.phase,'') NOT IN ('completed','stopped','failed','interrupted')))""",
    )
    return not any(db.execute(query + ' LIMIT 1', (room,)).fetchone() for query in queries)


def _binding_token(handler, db, room, agent):
    # A revision protects the preferences, not the binding. Include the last
    # invocation so even a re-used ID receives a new confirmation boundary.
    if agent == 'codex':
        row = db.execute('SELECT codex_thread_id,updated_at FROM workbench_sessions WHERE conversation_id=?',
                         (room,)).fetchone()
    else:
        row = db.execute('SELECT session_id,updated_at FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id=?',
                         (room, handler.model_session_keys[agent])).fetchone()
    if not row:
        return None
    run = db.execute('SELECT run_id FROM execution_runs WHERE conversation_id=? AND agent_id=? ORDER BY rowid DESC LIMIT 1',
                     (room, agent)).fetchone()
    content = json.dumps([room, agent, tuple(row), run[0] if run else None])
    return hmac.digest(handler.CAPABILITY_TOKEN.encode(), content.encode(), 'sha256').hex()


def _reset(handler, payload):
    if not isinstance(payload, dict) or set(payload) != {'agent_id', 'conversation_id', 'revision', 'binding_token'}:
        raise ValueError('开启新上下文的参数不正确。')
    agent = payload['agent_id']
    room = _room(payload['conversation_id'])
    if not isinstance(agent, str) or agent not in settings.MODELS:
        raise ValueError('请选择有效的 Agent。')
    with handler.ACTIVE_RUNS_LOCK:
        if not handler.legacy_model_sessions() or any(
                item['conversation_id'] == room for item in handler.ACTIVE_RUNS.values()):
            raise settings.SettingsConflict('对话正在使用或会话由独立服务管理，原绑定未变。')
    with settings.current_revision(handler.model_database(), payload['revision']):
        with closing(handler.connect_workbench(timeout=0)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if not _idle(db, room):
                raise settings.SettingsConflict('请在任务结束、执行占用和恢复处理完成后再开启新上下文。')
            token = payload['binding_token']
            current = _binding_token(handler, db, room, agent)
            if (not current or not isinstance(token, str) or not token.isascii()
                    or not secrets.compare_digest(token, current)):
                raise settings.SettingsConflict('会话已变化，请重新加载并确认。原绑定未变。')
            # Only release the local legacy reference. Never delete remote sessions or page history.
            if agent == 'codex':
                db.execute('DELETE FROM workbench_sessions WHERE conversation_id=?', (room,))
            else:
                key = handler.model_session_keys[agent]
                db.execute('DELETE FROM workbench_agent_sessions WHERE conversation_id=? AND agent_id=?', (room, key))
    return {'ok': True}


def _client(handler, agent):
    members = getattr(handler, 'desktop_members', lambda: None)()
    if isinstance(members, dict):
        from workbench.adapters.model_catalog import unavailable
        from workbench.desktop.member_packages import RELEASES
        version = RELEASES[agent].version if agent in members['members'] else '未启用'
        return version, False, unavailable("独立程序使用默认模型，请在 Agent 管理中核对启用状态。")
    resolve = {'codex': handler.resolve_codex_command, 'grok': handler.resolve_grok_command,
               'deepseek-harness': handler.resolve_dsh_command}
    command = resolve[agent]()
    version, available = capability(agent, command)
    return version, available, client_menu(agent, command, version, available)


def _last(db, room, agent):
    row = db.execute("""SELECT config_snapshot FROM execution_runs WHERE conversation_id=?
                        AND agent_id=? ORDER BY rowid DESC LIMIT 1""", (room, agent)).fetchone()
    if row:
        try:
            snapshot = json.loads(row[0])
            last = settings.validate_choice(agent, {
                'model': snapshot['model_requested'], 'effort': snapshot['effort_requested']})
            observed = snapshot.get('model_observed')
            last['observed'] = observed if (agent == 'grok' and isinstance(observed, str)
                and re.fullmatch(r'grok-[0-9]+\.[0-9]+(?:-build(?:-fast)?)?', observed)) else None
            return last
        except (TypeError, ValueError, KeyError, RecursionError):
            pass
    return None


def describe(handler, room):
    result = settings.load(handler.model_database())
    options = {}
    with closing(handler.connect_workbench(timeout=5)) as db:
        result['reset_allowed'] = handler.legacy_model_sessions() and _idle(db, room)
        for agent in settings.MODELS:
            version, available, catalog = _client(handler, agent)
            options[agent] = dict(**catalog.public(),
                                  version=version, available=available, last=_last(db, room, agent),
                                  binding_token=_binding_token(handler, db, room, agent))
    result.update(options=options, parallel_notice=handler.model_parallel_notice())
    return result


def handle_models(handler, parsed, method):
    if parsed.path != PREFERENCES and not (parsed.path == RESET and method == 'POST'):
        return False
    headers = handler.headers
    token = headers.get('X-Capability-Token', '')
    if (not handler.capability_host_allowed() or not token.isascii()
            or not secrets.compare_digest(token, handler.CAPABILITY_TOKEN)
            or (method == 'POST' and headers.get('Origin') != 'http://' + headers.get('Host', ''))):
        handler.send_json(403, {'error': '仅允许在本机工作台页面操作，请刷新页面后重试。'})
        return True
    try:
        if method == 'GET':
            room = _room(parse_qs(parsed.query, keep_blank_values=True).get('conversation_id', ['default'])[0])
            result = describe(handler, room)
        else:
            length = headers.get('Content-Length', '')
            if (headers.get_content_type() != 'application/json' or headers.get('Transfer-Encoding')
                    or not re.fullmatch('[0-9]{1,4}', length) or not 0 < int(length) <= 4096):
                raise ValueError('请提交有效的模型设置。')
            try:
                payload = json.loads(handler.rfile.read(int(length)).decode('utf-8'),
                                     object_pairs_hook=settings.unique_keys)
            except (ValueError, RecursionError):
                raise ValueError('设置内容必须为有效的 JSON，字段不可重复。') from None
            if parsed.path == RESET:
                result = _reset(handler, payload)
            else:
                result = settings.save(handler.model_database(), payload,
                                       catalog_for=lambda agent: _client(handler, agent)[2])
    except settings.SettingsConflict as error:
        handler.send_json(409, {'error': str(error)})
    except ValueError as error:
        handler.send_json(400, {'error': str(error)})
    except (OSError, sqlite3.Error):
        handler.send_json(503, {'error': '模型设置或会话记录暂时不可用，请检查本机存储。'})
    else:
        handler.send_json(200, result)
    return True
