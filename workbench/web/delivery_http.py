"""Private, same-origin Git panel. Never exposed on the model tool or message routes."""
import json
import re
import sqlite3

from workbench.agents.model_settings import unique_keys
from workbench.api_chat.policy import api_id
from workbench.delivery.actions import PENDING
from workbench.delivery.reader import Unavailable, require
from workbench.documents.source import reserved

PREFIX = '/api/delivery/actions/'
_COMMON = {'conversation_id', 'delivery_version', 'panel_id'}
_FIELDS = {'commit': {'paths', 'message'}, 'push': set(), 'pr': {'title', 'body'}, 'branch': {'name', 'head'}}
_WATCH_TASK = {'watch-stop', 'watch-apply', 'watch-approve', 'watch-reject', 'watch-result'}
_WATCH_PR = {'watch-pin', 'watch-plan'}
_WATCH = _WATCH_TASK | _WATCH_PR | {'watch-start', 'watch-status'}
_ERRORS = {
    'stale': '本次预览、对话或授权已失效，请重新打开面板并核对。',
    'expired': '预览已过期或已停止，请重新核对。',
    'busy': '有其他操作正在进行。请稍后刷新并核对结果。',
    'storage': '无法可靠读写本机交付记录，已暂停操作。',
    'binding': '上次操作使用的仓库、目录或账号不同，请在原登记环境核对。',
    'root': '当前工作目录与登记不符，请重新核对。',
    'limit': '完整预览超出限制，无法确认。请缩小范围。',
    'pending': PENDING,
    'exit_unknown': '进程退出未确认。请在原工作台核对结果。若涉及模型，确认前暂停相关写入。',
    'not_started': '本次操作未启动，请检查本机程序和权限。',
    'remote_denied': '本次创建 PR 已明确拒绝或未发出。请核对权限、参数及最新 PR，重新预览。',
    'push_denied': '本次推送未发出或目标分支明确拒绝。请核对最新分支和权限，重新预览。',
    'local_denied': '本地分支未新增提交，可能留下未引用的 Git 对象。请核对后重新预览。',
    'index_pending': '提交已生成，索引待核对。请检查暂存区，不要重新提交。',
    'disabled': '启动时未开放该动作，未执行。',
    'branch_name': '请输入有效的新分支名，不能使用 main、HEAD、保留名称或特殊路径。',
    'branch_exists': '同名分支已存在或与已有名称冲突。请更换名称，不会覆盖或切换已有分支。',
    'branch_busy': '有 Agent 正在运行或占用尚未解除，请等任务结束后重新核对。',
    'branch_source': '当前分支或提交已变化。请重新打开交付面板，仅能从本地 main 创建开发分支。',
    'branch_backup': '无法完整备份这些变更。请检查文件类型、大小和目录，或选择保留改动。',
    'backup_empty': '当前没有需要备份的改动，请刷新状态后再创建分支。',
    'branch_stream': '部分文件可能含有额外数据流，无法完整备份。请保留改动或先在本地处理。',
    'backup_failed': '备份或登记未完成，尚未切换和清理。请检查本机 branch-backups 目录，勿使用不完整的副本。',
    'git_missing': '未找到受信任的 Git 程序。',
    'gh_missing': '未找到受信任的 GitHub CLI。',
    'login': '无法确认 GitHub 登录身份，检查现有登录后再预览。',
    'origin': '远端与登记仓库不一致，请检查 origin。',
    'changed': '预览后的文件、分支或远端已变化，请重新预览。',
    'network': '无法核实远端状态，请检查连接并刷新。',
    'check_changed': '核对期间账号、仓库、分支或 PR 发生变化，已丢弃旧结果。请重新核对。',
    'check_unknown': '无法完整核实 PR 身份或当前版本。请稍后重新核对。',
    'watch_changed': '原 PR、修复内容或处理记录已变化。请刷新记录并重新核对。',
    'watch_blocked': '当前条件不允许这项操作。请核对原 PR、修复范围及复核状态。',
    'watch_unknown': '无法确认处理结果。请先核对原操作，勿重复执行。',
    'rate_limit': '读取已达到服务限额，请稍后再核对原 PR。',
    'timeout': '核对超时，请重新读取状态。',
    'access': '无法确认仓库访问权限。',
}


def _text(value, limit, *, empty=False):
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()):
        raise ValueError
    if any(ord(ch) < 32 and ch not in '\n\r\t' for ch in value):
        raise ValueError
    value.encode('utf-8')


def _paths(paths):
    if not isinstance(paths, list) or not 1 <= len(paths) <= 100:
        raise ValueError
    for path in paths:
        _text(path, 1024)
    if len(set(paths)) != len(paths):
        raise ValueError


def _payload(handler, command):
    headers = handler.headers
    if not handler.delivery_authorized() or any(len(headers.get_all(name, [])) != 1 for name in (
            'Host', 'Origin', 'X-Capability-Token', 'Content-Length', 'Content-Type')):
        raise PermissionError
    if (headers['Origin'] != 'http://' + headers['Host']
            or headers.get('Sec-Fetch-Site', 'same-origin') != 'same-origin'
            or headers.get_content_type() != 'application/json'
            or 'Transfer-Encoding' in headers or 'Content-Encoding' in headers):
        raise PermissionError
    if not re.fullmatch(r'[1-9][0-9]{0,5}', headers['Content-Length']):
        raise ValueError
    length = int(headers['Content-Length'])
    if length > 131072:
        raise ValueError
    body = handler.rfile.read(length)
    if len(body) != length:
        raise ValueError
    data = json.loads(body.decode('utf-8'), object_pairs_hook=unique_keys)
    if not isinstance(data, dict):
        raise ValueError
    room = data['conversation_id']
    _text(room, 200)
    if api_id(room) or reserved(room):
        raise PermissionError
    for name in ('panel_id', 'delivery_version'):
        if not re.fullmatch('[0-9a-f]{32}', data[name]):
            raise ValueError
    expected = _COMMON
    if command == 'preview':
        action = data['action']
        expected = _COMMON | {'action'} | _FIELDS[action]
        if action == 'commit':
            _text(data['message'], 2000)
            _paths(data['paths'])
        elif action == 'branch':
            _text(data['name'], 160)
            if 'mode' in data:
                expected = expected | {'mode'}
                if data['mode'] != 'backup':
                    raise ValueError
            if not re.fullmatch('[0-9a-f]{40}', data['head']):
                raise ValueError
        elif action == 'pr':
            _text(data['title'], 180)
            _text(data['body'], 8000, empty=True)
            if '\n' in data['title'] or '\r' in data['title']:
                raise ValueError
    elif command in ('confirm', 'cancel'):
        expected = _COMMON | {'preview_id'}
        if not re.fullmatch('[0-9a-f]{64}', data['preview_id']):
            raise ValueError
    elif command in _WATCH_PR:
        expected = _COMMON | {'number'}
        if type(data['number']) is not int or not 0 < data['number'] < 2**53:
            raise ValueError
    elif command == 'watch-start':
        expected = _COMMON | {'plan_id', 'paths', 'reviewer', 'writeback'}
        if (not re.fullmatch('[0-9a-f]{32}', data['plan_id']) or type(data['writeback']) is not bool
                or data['reviewer'] not in ('human', 'grok')):
            raise ValueError
        _paths(data['paths'])
    elif command in _WATCH_TASK:
        expected = _COMMON | {'task_id', 'revision'}
        if (not re.fullmatch('[0-9a-f]{32}', data['task_id']) or type(data['revision']) is not int
                or not 0 <= data['revision'] < 2**53):
            raise ValueError
    if set(data) != expected:
        raise ValueError
    return data


def _reason(code):
    if code in _ERRORS:
        return _ERRORS[code]
    from workbench.delivery import local, remote
    return local.ERRORS.get(code) or remote.ERRORS.get(code) or '无法核实本次交付，请先刷新并核对。'


def _enabled(actions, command):
    if command in _WATCH:
        return bool(getattr(actions, 'watch', None))
    if command == 'check':
        return actions.merge_check
    return actions.allowed and command in ('inspect', 'preview', 'confirm', 'cancel', 'reconcile')


def handle_actions(handler):
    actions = getattr(handler.server, 'delivery_actions', None)
    command = handler.path[len(PREFIX):]
    if actions is None or not _enabled(actions, command):
        handler.send_json(404, {'error': '此交付操作未启用。'})
        return
    try:
        data = _payload(handler, command)
    except PermissionError:
        handler.send_json(403, {'error': '仅允许从本机工作台共享对话使用交付面板。'})
        return
    except (ValueError, TypeError, KeyError, RecursionError, OSError):
        handler.send_json(400, {'error': '操作参数无效，请重新打开交付面板。'})
        return
    try:
        result = actions.handle(command, data, handler.resolve_working_directory)
    except Unavailable as exc:
        code = str(exc)
        handler.send_json(409, {'error': _reason(code), 'pending': code in ('pending', 'binding', 'index_pending', 'exit_unknown')})
    except (OSError, sqlite3.Error):
        handler.send_json(503, {'error': '目录或交付记录不可用，请核对状态，勿重复执行。'})
    except Exception:
        # Never echo a command, environment, file contents or credential through HTTP/logging.
        handler.send_json(503, {'error': '交付状态无法确认，请重新打开面板核对。'})
    else:
        handler.send_json(200, result)
