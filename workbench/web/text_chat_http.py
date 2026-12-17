"""Narrow, local-only HTTP boundary for API text conversations."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import secrets
import sqlite3

from workbench.api_chat.history import History, HistoryError
from workbench.api_chat.policy import ChatError, api_id, unavailable
from workbench.api_chat.service import TextChat
from workbench.api_chat.vault import WindowsVault

PREFIX = '/api/text-chat/'


def start_text_chat(database, identity, project, directory, *, provider=None):
    """Fail closed for ambiguous storage. No fallback to user or project data."""
    if not directory or not identity:
        raise unavailable()
    root = Path(directory)
    project = Path(project).resolve()
    if not root.is_absolute() or root.resolve().is_relative_to(project):
        raise unavailable()
    db = Path(database).resolve()
    partition = hashlib.sha256(os.path.normcase(str(db)).encode()).hexdigest()
    target = root / partition
    if target.resolve().is_relative_to(project):
        raise unavailable()

    def matches():
        try:
            info = db.lstat()
            return ((info.st_dev, info.st_ino) == identity and info.st_nlink == 1
                    and not db.is_symlink() and not getattr(info, 'st_file_attributes', 0) & 0x400)
        except OSError:
            return False

    if not matches():
        raise unavailable()
    history = History(target, identity)
    try:
        # Restrict credentials to the same installation, database and history partition.
        scope = hashlib.sha256(json.dumps(
            [partition, identity, os.path.normcase(str(target.resolve()))],
            separators=(',', ':')).encode('ascii')).hexdigest()
        return TextChat(history, str(target), provider=provider, check=matches,
                        vault=WindowsVault(scope))
    except Exception:
        history.close()
        raise


def setup_text_chat(server, database, identity, project, connect):
    if os.environ.get('AGENT_TEXT_CHAT') != '1':
        return
    try:
        # Do not shadow an existing CLI conversation with a reserved API identifier.
        from contextlib import closing
        with closing(connect()) as db:
            for table in ('messages', 'workbench_messages'):
                rows = db.execute(f"SELECT DISTINCT conversation_id FROM {table} WHERE conversation_id GLOB 'api:*'")
                if any(api_id(row[0]) for row in rows):
                    raise unavailable()
        server.text_chat = start_text_chat(
            database, identity, project, os.environ.get('AGENT_TEXT_CHAT_ROOT'))
    except (ChatError, HistoryError, OSError, ValueError, sqlite3.Error, RuntimeError):
        logging.warning('API 文本对话未启用，请核对独立存储、工作台身份、锁和会话标识。')


def _distinct(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError
        result[name] = value
    return result


def _read(handler):
    headers = handler.headers
    for name in ('Host', 'Origin', 'X-Capability-Token', 'X-Chat-Connection',
                 'Content-Length', 'Content-Type'):
        if len(headers.get_all(name, [])) > 1:
            raise ValueError
    token = headers.get('X-Capability-Token', '')
    if (handler.client_address[0] != '127.0.0.1'
            or handler.server.server_address[0] != '127.0.0.1'
            or not handler.capability_host_allowed()
            or headers.get('Origin') != 'http://' + headers['Host']
            or not token or not token.isascii()
            or not secrets.compare_digest(token, handler.CAPABILITY_TOKEN)):
        raise ChatError('请从本机工作台页面操作。', 'origin', 403)
    length = headers.get('Content-Length', '')
    if (headers.get_content_type() != 'application/json' or 'Transfer-Encoding' in headers
            or not re.fullmatch('[0-9]{1,5}', length) or not 0 < int(length) <= 65536):
        raise ValueError
    owner = headers.get('X-Chat-Connection', '')
    if owner and not re.fullmatch('[a-zA-Z0-9_-]{43}', owner):
        raise ValueError
    body = handler.rfile.read(int(length))
    if len(body) != int(length):
        raise ValueError
    return json.loads(body.decode('utf-8'), object_pairs_hook=_distinct), owner


def handle_text_chat(handler, parsed):
    service = getattr(handler.server, 'text_chat', None)
    if not service or parsed.path != handler.path:
        handler.send_json(404, {'error': 'API 文本对话未启用。'})
        return
    try:
        payload, owner = _read(handler)
        result = service.handle(parsed.path[len(PREFIX):], payload, owner)
    except (ValueError, RecursionError):
        handler.send_json(400, {'code': 'invalid', 'error': '请输入有效的对话参数。'})
    except ChatError as exc:
        handler.send_json(exc.status, {'code': exc.code, 'error': str(exc)})
    except Exception:
        # Never echo arbitrary adapter messages, headers, or the submitted body.
        handler.send_json(503, {'code': 'service', 'error': '本地对话暂不可用，请检查历史。'})
    else:
        handler.send_json(200, result)
