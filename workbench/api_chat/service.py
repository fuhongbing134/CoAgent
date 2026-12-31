"""Per-workbench, single-flight text chat. Saved keys stay on the server."""
from collections import OrderedDict
from dataclasses import dataclass, field
import secrets
import sqlite3
import threading
import time

from .history import HistoryError
from .policy import ChatError, conflict, context, unavailable, validate
from .provider import DeepSeek, ProviderError
from .vault import SavedKey, VaultError

IDLE_SECONDS = 1800
PREVIEW_SECONDS = 120
GENERATION_SECONDS = 180
_CHECK_BEFORE_RESEND = '本次用量可能未知。请检查对话历史和平台用量，重新发送可能再次计费。'
_STORAGE_ERRORS = (HistoryError, OSError, sqlite3.Error, ChatError)


@dataclass
class Connection:
    key: str = field(repr=False)
    models: dict
    touched: float
    version: str = ''
    grants: dict = field(default_factory=dict)
    previews: dict = field(default_factory=dict)
    last_send: tuple | None = None


@dataclass
class Run:
    cid: str
    rid: str
    owner: str = field(repr=False)
    deadline: float
    cancel: threading.Event = field(default_factory=threading.Event)
    done: bool = False
    status: str = 'accepted'
    reason: str = ''
    code: str = ''
    answer: str = field(default='', repr=False)
    process: str = field(default='', repr=False)
    seq: int = 0
    reported_model: str | None = None
    usage: dict | None = None

    def snapshot(self, owner):
        return dict(status=self.status, reason=self.reason, code=self.code, seq=self.seq,
                    process=self.process if self.owner == owner else '',
                    answer=self.answer if self.owner == owner or self.status == 'completed' else '',
                    reported_model=self.reported_model, usage=self.usage)


class TextChat:
    def __init__(self, history, storage, *, provider=None, clock=time.monotonic, check=None, vault=None):
        self.history = history
        self.storage = storage
        self.provider = provider or DeepSeek()
        self.vault = vault
        self.clock = clock
        self.check = check
        self.lock = threading.RLock()
        self.catalog_lock = threading.Lock()
        self.connections = {}
        self.active = None
        self.finished = OrderedDict()
        self.desktop_terminals = None
        self.unsaved = None
        self.faulted = False
        self.closed = threading.Event()
        self.sweeper = threading.Thread(target=self._sweep, daemon=True)
        self.sweeper.start()

    def _sweep(self):
        while not self.closed.wait(1):
            with self.lock:
                self._expire()
                if self.active:
                    self._timeout(self.active)

    def _expire(self):
        now = self.clock()
        for token, conn in list(self.connections.items()):
            if now - conn.touched >= IDLE_SECONDS:
                self._forget(token)
                continue
            for cid, preview in list(conn.previews.items()):
                if now >= preview['until']:
                    del conn.previews[cid]

    def _forget(self, owner):
        self.connections.pop(owner, None)
        for rid, run in list(self.finished.items()):
            if run.owner == owner:
                del self.finished[rid]

    def _require(self, owner, *, renew=True):
        conn = self.connections.get(owner)
        if conn and conn.version and renew:
            # An external delete must also stop the next paid send or model refresh.
            self._saved()
            conn = self.connections.get(owner)
        if not conn:
            raise ChatError('请重新连接 DeepSeek API，已存对话仍可查阅。', 'connection', 401)
        if renew:
            conn.touched = self.clock()
        return conn

    def _available(self):
        if self.closed.is_set() or (self.check and not self.check()):
            raise unavailable()

    def handle(self, action, data, owner=''):
        validate(action, data)
        try:
            if action in ('connect', 'models', 'remember', 'reuse', 'forget'):
                return self._catalog(action, data, owner)
            with self.lock:
                self._available()
                self._expire()
                return self._local(action, data, owner)
        except VaultError:
            raise ChatError('无法确认 Windows 凭据状态，请检查系统凭据管理器或仅临时连接。',
                            'vault', 503) from None
        except HistoryError as exc:
            raise conflict(str(exc)) from None
        except (sqlite3.Error, OSError):
            raise unavailable() from None

    def _saved(self, expected=None):
        if self.vault is None:
            raise VaultError()
        saved = self.vault.read()
        version = saved.version if saved else ''
        for token, conn in list(self.connections.items()):
            if conn.version and (conn.version != version or conn.key != saved.key):
                self._forget(token)
        if expected is not None and expected != version:
            raise ChatError('已保存的密钥已变化，请重新查看后再操作。', 'stale', 409)
        return saved

    def _change_saved(self, previous, replacement):
        if self.active:
            raise conflict('请等当前回答及清理结束后再管理密钥。')
        if replacement:
            self.vault.write(replacement)
        else:
            self.vault.delete()
        if previous:
            for token, conn in list(self.connections.items()):
                if conn.key == previous.key:
                    self._forget(token)

    def _catalog(self, action, data, owner):
        if not self.catalog_lock.acquire(blocking=False):
            raise conflict('正在核对模型目录，请稍后再试。')
        try:
            with self.lock:
                self._available()
                self._expire()
                if action == 'models':
                    conn = self._require(owner)
                    if self.active and self.active.owner == owner:
                        raise conflict('请等本次回答结束后再刷新目录。')
                    key = conn.key
                    conn.models = {}
                    conn.previews.clear()
                else:
                    if owner in self.connections:
                        raise conflict('请先断开当前连接，再更换密钥。')
                    saved = self._saved(data['version']) if action != 'connect' else None
                    if action == 'forget':
                        self._change_saved(saved, None)
                        return {'version': ''}
                    if action == 'remember' and self.active:
                        raise conflict('请等当前回答及清理结束后再管理密钥。')
                    replacing = action == 'remember' and saved and any(
                        conn.key == saved.key for conn in self.connections.values())
                    if len(self.connections) >= 4 and not replacing:
                        raise conflict('本机连接已满，请断开不用的连接。')
                    key = saved.key if action == 'reuse' else data['key']
            try:
                models = self.provider.catalog(key)
            except ProviderError as exc:
                if exc.code == 'auth' and action == 'models':
                    with self.lock:
                        self._forget(owner)
                    raise ChatError(str(exc), 'connection', 401) from None
                if exc.code == 'cleanup':
                    with self.lock:
                        self.faulted = True
                reason = str(exc)
                if exc.code in ('network', 'timeout'):
                    reason += '请检查网络连接后重新查询模型目录。'
                raise ChatError(reason, exc.code, 502) from None
            with self.lock:
                self._available()
                if action == 'models':
                    conn = self._require(owner)
                    conn.models = models
                    conn.previews.clear()
                    return {'models': models}
                version = ''
                if action in ('remember', 'reuse'):
                    # A catalog call can outlive the page, an OS edit or a concurrent send.
                    if self._saved(data['version']) != saved:
                        raise ChatError('本机密钥已改变，请重新核对。', 'stale', 409)
                    if action == 'remember':
                        if not models:
                            raise conflict('未找到支持的文本模型，未保存新密钥。')
                        replacement = SavedKey(secrets.token_hex(16), key)
                        self._change_saved(saved, replacement)
                        version = replacement.version
                    else:
                        version = saved.version
                token = secrets.token_urlsafe(32)
                self.connections[token] = Connection(key, models, self.clock(), version)
                result = {'connection': token, 'models': models}
                if version:
                    result['version'] = version
                return result
        finally:
            self.catalog_lock.release()

    def _local(self, action, data, owner):
        cid = data.get('id')
        if action == 'credentials':
            saved = self._saved()
            return {'version': saved.version if saved else ''}
        if action == 'list':
            return {'chats': self.history.list_chats(), 'storage': self.storage}
        if action == 'history':
            turns = self.history.turns(cid, before=data.get('before'), limit=50)
            for row in turns:
                self._overlay_interruption(cid, row)
            return {'chat': self.history.chat(cid), 'turns': turns,
                    'more': bool(turns and turns[0]['seq'] > 1)}
        if action in ('disconnect', 'detach'):
            if (action == 'disconnect' and self.active and not self.active.done
                    and self.active.owner == owner):
                raise conflict('请先停止本次回答或等待结束。')
            self._forget(owner)
            return {'ok': True}
        if action in ('status', 'stop'):
            return self._status(cid, data['request_id'], owner, action == 'stop')
        if self.faulted:
            raise unavailable()
        if action == 'create':
            return {'chat': self.history.create(data['title'].strip())}
        if action == 'delete':
            if self.active and self.active.cid == cid:
                raise conflict('请等本次回答结束后再删除。')
            self.history.delete(cid, data['revision'])
            for conn in self.connections.values():
                conn.grants.pop(cid, None)
                conn.previews.pop(cid, None)
                if conn.last_send and conn.last_send[0] == cid:
                    conn.last_send = None
            for rid, run in list(self.finished.items()):
                if run.cid == cid:
                    del self.finished[rid]
            return {'ok': True}

        # An unattended tab must not keep an API key alive with previews.
        conn = self._require(owner, renew=action == 'send')
        if action == 'preview':
            return self._preview(conn, cid, data)
        return self._send(owner, conn, cid, data)

    def _preview(self, conn, cid, data):
        chat = self.history.chat(cid)
        if data['revision'] != chat['revision']:
            raise conflict('历史已变化，请重新加载后预览。')
        option = conn.models.get(data['model'])
        if not option or data['effort'] not in option['levels']:
            raise ChatError('当前目录不支持该组合，请主动刷新目录并重选。', 'model')
        previous = conn.previews.get(cid)
        if previous and previous['input']['draft'] > data['draft']:
            raise conflict('草稿已更新。')
        messages, included = context(self.history.recent(cid, limit=5), data['question'])
        confirm = bool(included - conn.grants.get(cid, set())) or (not included and chat['count'] > 0)
        result = dict(request_id=secrets.token_hex(16), token=secrets.token_urlsafe(32),
                      messages=messages, rounds=len(included), omitted=chat['count']-len(included),
                      max_tokens=min(2048, option['max_tokens']), confirm=confirm)
        if len(conn.previews) >= 16 and cid not in conn.previews:
            conn.previews.pop(next(iter(conn.previews)))
        conn.previews[cid] = {'input': data.copy(), 'result': result, 'included': included,
                              'until': self.clock() + PREVIEW_SECONDS}
        return result

    def _send(self, owner, conn, cid, data):
        rid = data['request_id']
        if conn.last_send == (cid, data):
            turn = self.history.turn(cid, rid)
            if turn:
                return {'request_id': rid, 'status': turn['status']}
        preview = conn.previews.get(cid)
        if (not preview or preview['result']['request_id'] != rid
                or not secrets.compare_digest(preview['result']['token'], data['token'])
                or any(data[k] != v for k, v in preview['input'].items())):
            raise conflict('预览已过期或内容已改变，请重新预览。')
        result = preview['result']
        if result['confirm'] and not data['confirmed']:
            raise conflict('请核对本次发送的历史内容并明确确认。')
        if self.active:
            raise conflict('工作台已有 API 回答正在生成或清理，请稍候。')
        self.history.begin(cid, data['revision'], rid, data['question'], data['model'], data['effort'])
        del conn.previews[cid]
        conn.last_send = (cid, data.copy())
        conn.grants[cid] = preview['included']
        run = Run(cid, rid, owner, self.clock() + GENERATION_SECONDS)
        self.active = run
        worker = threading.Thread(target=self._generate, daemon=True,
                                  args=(run, conn.key, data['model'], data['effort'],
                                        result['messages'], result['max_tokens']))
        try:
            worker.start()
        except RuntimeError:
            self._finish(run, 'failed', '无法启动生成，请检查本机资源。')
            self.active = None
        return {'request_id': rid, 'status': run.status}

    def _timeout(self, run):
        if not run.done and self.clock() >= run.deadline:
            self._finish(run, 'incomplete', '回答超时，未自动重发。' + _CHECK_BEFORE_RESEND)

    def _overlay_interruption(self, cid, row):
        if self.unsaved and (cid, row['request_id']) == self.unsaved[:2]:
            row.update(status='interrupted', code='storage', reason=self.unsaved[2])

    def _status(self, cid, rid, owner, stop):
        run = self.active if self.active and self.active.rid == rid else self.finished.get(rid)
        if run and run.cid == cid:
            self._timeout(run)
            if stop:
                self._finish(run, 'stopped', '已停止本机接收，服务端可能仍在处理并计费。')
            return run.snapshot(owner if owner in self.connections else None)
        row = self.history.turn(cid, rid)
        if not row:
            raise ChatError('上次结果未知，重新发送可能再次计费。', 'unknown', 404)
        self._overlay_interruption(cid, row)
        return {**row, 'process': ''}

    def _finish(self, run, status, reason='', *, reported_model=None, usage=None):
        # Called under the short local lock. Never publish success before SQLite commits it.
        if run.done:
            return
        run.cancel.set()
        try:
            self._available()
            saved = self.history.finish(
                run.cid, run.rid, status, answer=run.answer if status == 'completed' else '',
                reported_model=reported_model, usage=usage, reason=reason)
        except _STORAGE_ERRORS:
            saved = False
        if not saved:
            self.faulted = True
            run.code = 'storage'
            status = 'interrupted'
            reason = '结果未能保存，请复制已有文字。请检查本地存储并重启工作台，不会自动重发。'
            self.unsaved = (run.cid, run.rid, reason)
        run.status, run.reason, run.done = status, reason, True
        if self.desktop_terminals is not None:
            # Same lock as deletion and polling. Never retain a Run or its content.
            self.desktop_terminals.append((run.cid, run.rid, status))
        run.reported_model, run.usage = reported_model, usage
        run.seq += 1
        conn = self.connections.get(run.owner)
        if status == 'completed' and conn:
            conn.grants.setdefault(run.cid, set()).add(run.rid)

    def _emit(self, run, lane, text):
        with self.lock:
            self._timeout(run)
            if run.done:
                return
            if lane == 'process':
                if len(run.process) > 8000:
                    return
                run.process += text
                if len(run.process) > 8000:
                    run.process = run.process[:8000] + '…（过程已截断）'
            else:
                run.answer += text
            run.seq += 1

    def _generate(self, run, key, model, effort, messages, limit):
        try:
            with self.lock:
                self._timeout(run)
                if run.done:
                    return
                self._available()
                if not self.history.mark_sending(run.cid, run.rid):
                    raise unavailable()
                run.status = 'running'
                run.seq += 1
            result = self.provider.generate(
                key, model, effort, messages, limit,
                lambda lane, text: self._emit(run, lane, text), run.cancel)
            with self.lock:
                self._timeout(run)
                self._finish(run, 'completed', reported_model=result['model'], usage=result['usage'])
        except ProviderError as exc:
            with self.lock:
                if exc.code == 'auth':
                    self._forget(run.owner)
                if exc.code == 'cleanup':
                    self.faulted = True
                if not run.done:
                    run.code = exc.code
                    conn = self.connections.get(run.owner)
                    if conn and exc.code == 'model':
                        conn.models.pop(model, None)
                        conn.previews.clear()
                    status = 'incomplete' if run.answer or exc.code in ('timeout', 'length', 'incomplete') else 'failed'
                    if exc.code in ('network', 'timeout', 'incomplete'):
                        reason = str(exc) + _CHECK_BEFORE_RESEND
                    else:
                        reason = str(exc) + ' 本次用量可能未知，不会自动重发。'
                    self._finish(run, status, reason)
        except Exception:
            # An adapter exception can contain prompt data or headers. No raw traceback.
            with self.lock:
                self._finish(run, 'interrupted', '本次请求中断，结果未知。请检查历史，重新发送可能再次计费。')
        finally:
            with self.lock:
                # Polling still needs the rejection code after revoking the connection.
                if run.code == 'auth':
                    run.owner = run.process = run.answer = ''
                if not self.closed.is_set() and (run.owner in self.connections or run.code == 'auth'):
                    self.finished[run.rid] = run
                    if len(self.finished) > 8:
                        self.finished.popitem(last=False)
                self.active = None

    def close(self):
        with self.lock:
            if self.closed.is_set():
                return
            if self.active and not self.active.done:
                self._finish(self.active, 'interrupted', '工作台已退出，费用未知，未自动重发。')
            self.closed.set()
            self.connections.clear()
            self.finished.clear()
            self.history.close()
