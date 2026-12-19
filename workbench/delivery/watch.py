"""One explicitly authorized repair task. Only normal manual Actions can publish."""
from dataclasses import dataclass, field
import secrets
import sqlite3
import threading
import time

from workbench.delivery import repair_files, repair_checks, repair_imports, watch_store
from workbench.delivery.journal import _fingerprint
from workbench.delivery.reader import Unavailable, require
from workbench.delivery.watch_reader import WatchReader
from workbench.delivery.watch_store import TERMINAL

SECONDS = 1800
MAX_ROUNDS = 3
POLL = 45
RETRIES = (0, 2, 5, 12)
_VERSION = ('account_id', 'repo_id', 'visibility', 'number', 'branch', 'source', 'base')
_EVENT = ('run_id', 'attempt', 'job_id', 'failure_step')
_MESSAGES = {
    'review': '非作者未批准当前完整版本。未写回，请人工核对。',
    'watch_changed': '分支、原 PR、检查或评审发生变化，请重新核对。',
    'changed': '本地文件或版本有变化，未继续处理。请检查工作区。',
    'watch_blocked': '原 PR 的检查条件或权限不足，请手动核对。',
    'diagnosis': '未在试合版本复现唯一可修复的错误，请人工查看失败检查。',
    'sensitive': '材料可能含凭据，已停止。请在本机核对源码和基线，不要在对话里发送凭据。',
    'busy': '文件或交付记录被占用，已停止。请检查编辑器和本地状态。',
    'agent': '受限的模型运行、输出或复核无法确认，已停止。请检查客户端与文件范围。',
    'candidate': '候选未通过范围或安全检查，请人工处理。',
    'limit': '已达 3 轮修复上限，请核对最近一次失败。',
    'same': '同一问题连续两轮未解决，请人工核对。',
    'expired': '处理已停止或授权已失效。已完成的操作不会自动撤销。',
    'denied': '本次操作已明确中止或被拒绝。请核对交付记录。',
    'pending': '操作结果待核对。请在交付面板核对原操作，勿重复执行。',
    'model_exit': '模型退出未确认，相关写入暂停。请在原工作台交付面板核对结果。',
    'not_started': '本次查询未启动，已停止处理。请检查本机程序及权限。',
    'exit_unknown': '只读查询退出未确认，已停止本次处理。请核对本机状态。',
    'rate_limit': 'GitHub 限流，已停止。请按服务端提示稍后再核对。',
    'storage': '本机记录无法可靠保存，请先核对本地及远端状态。',
}


def _same(a, b, keys):
    return all(a[k] == b[k] for k in keys)


def _version(pin, observed, *, head=None):
    require(_same(pin, observed, _VERSION) and observed['head'] == (head or pin['head'])
            and (not pin.get('candidate') or pin['candidate'] == observed['candidate'])
            and (not pin.get('tree') or pin['tree'] == observed['tree']), 'watch_changed')


def _pending(journal, db, *, model_error='exit_unknown'):
    require(not watch_store.pending_run(journal, db), model_error)
    latest = journal.last(db)
    require(not latest or latest['verified'] is not None, 'pending')


@dataclass(repr=False)
class Task:
    room: str
    version: str
    pin: dict
    paths: tuple
    review_files: tuple
    reviewer: str
    writeback: bool
    snapshot: object
    lease: object
    id: str = field(default_factory=lambda: secrets.token_hex(16))
    deadline: int = field(default_factory=lambda: int(time.time()) + SECONDS)
    end: float = field(default_factory=lambda: time.monotonic() + SECONDS)
    stop: threading.Event = field(default_factory=threading.Event)
    wake: threading.Event = field(default_factory=threading.Event)
    operations: list = field(default_factory=list)
    edits: dict = field(default_factory=dict)
    seen: set = field(default_factory=set)
    rounds: int = 0
    revision: int = 1
    phase: str = 'waiting'
    message: str = '正在核对原 PR 和 Windows 检查。'
    commit: str = ''
    diff: str = ''
    notice: bool = False
    publishing: bool = False
    pushed: bool = False
    decision: str = ''
    unresolved: int | None = None
    interruption: str = ''
    outcome: str = ''
    failure: str = ''
    reviews: list = field(default_factory=list)
    retained: str = ''
    diagnosis: str = ''
    previous_diagnosis: str = ''

    @property
    def scope(self):
        return _fingerprint([self.paths, self.review_files, self.reviewer, self.writeback])

    def status(self, *, material=True):
        progress = f'当前状态 · {self.message}' if self.previous_diagnosis else self.message
        message = '\n'.join(filter(None, (progress, self.outcome, self.diagnosis)))
        result = dict(number=self.pin['number'], task_id=self.id, revision=self.revision, phase=self.phase,
                      message=message, deadline=self.deadline, rounds=self.rounds,
                      paths=list(self.paths), run_id=self.pin.get('run_id'), notice=self.notice)
        if material and self.previous_diagnosis:
            result['previous_diagnosis'] = self.previous_diagnosis
        if material and self.retained and time.monotonic() < self.end and time.time() < self.deadline:
            result['retained'] = self.retained
        if material and self.phase in ('review', 'apply'):
            result['diff'] = self.diff
        self.notice = False
        return result


class Watch:
    def __init__(self, actions, agent):
        self.actions, self.agent = actions, agent
        self.target, self.service, self.journal = actions.target, actions.service, actions.journal
        self.lock = threading.RLock()
        self.agent.launch_lock = self.lock
        self.agent.bind_run = self._bind_run
        self.agent.release_run = self._release_run
        self.database = agent.database
        self.pins = {}
        self.expiry = None
        self.plans = {}
        self.task = self.thread = None

    def _bind_run(self, run_id):
        # One worker per Watch. The lease spans every attempt and review.
        try:
            watch_store.bind_run(self.journal, self.task, self.service.identity, self.service.instance, run_id)
        except (Unavailable, sqlite3.Error, OSError):
            raise Unavailable('storage') from None

    def _release_run(self, run_id):
        try:
            watch_store.release_run(self.journal, self.task, run_id)
        except (Unavailable, sqlite3.Error, OSError):
            raise Unavailable('storage') from None

    def reconcile_run(self, db, row):
        receipt = watch_store.reconcile_run(self.journal, db, row, self.database, self.service.identity)
        with self.lock:
            if self.task and self.task.id == row['task']:
                self.task.phase, self.task.message = 'stopped', receipt['message']
        return receipt

    def remember(self, owner, pin):
        with self.lock:
            self.plans.pop(owner, None)
            self.pins.pop(owner, None)
            if pin:
                if len(self.pins) >= 32:
                    del self.pins[next(iter(self.pins))]
                self.pins[owner] = dict(pin)

    def _expire(self):
        with self.lock:
            now = time.monotonic()
            self.plans = {k: v for k, v in self.plans.items() if v[1] > now}
            deadlines = [v[1] for v in self.plans.values()]
            if self.task and self.task.retained:
                if self.task.end <= now:
                    self.task.retained = ''
                else:
                    deadlines.append(self.task.end)
            if self.expiry:
                self.expiry.cancel()
            if deadlines and not self.service.closed.is_set():
                self.expiry = threading.Timer(max(0, min(deadlines) - now), self._expire)
                self.expiry.daemon = True
                self.expiry.start()

    def _live(self, t):
        if t.stop.is_set() or self.service.closed.is_set() or time.monotonic() >= t.end or time.time() >= t.deadline:
            return False
        with self.service.lock:
            return self.service.cards.get(t.room, {}).get('version') == t.version

    def invalidate(self, room):
        with self.lock:
            for entries in (self.pins, self.plans):
                for key in list(entries):
                    if key[0] == room:
                        del entries[key]
            if self.task and self.task.room == room:
                self.task.stop.set()
                self.task.wake.set()
                self.task.retained = ''

    def shutdown(self):
        if self.task:
            self.invalidate(self.task.room)
        if self.thread and self.thread.is_alive():
            self.thread.join(10)
        with self.lock:
            self.plans.clear()
            if self.expiry:
                self.expiry.cancel()
            if self.task:
                self.task.retained = ''

    def _stage(self, t, phase, message, *, diff='', db=None):
        with self.lock:
            if phase not in TERMINAL:
                require(self._live(t), 'expired')
            if t.phase == phase and message == t.message and diff == t.diff:
                return
            t.decision = ''
            t.phase, t.message, t.diff = phase, message, diff
            t.revision += 1
            t.notice = phase not in ('waiting', 'repairing')
        watch_store.save(self.journal, t, db)

    def _plan(self, owner, pin, current):
        fresh = WatchReader(self.target, current).observe(pin)
        _version(pin, fresh)
        files, scope = [], []
        reason = fresh['reason']
        key = secrets.token_hex(16)
        if fresh['safe'] and fresh['ci'] in ('wait', 'failed'):
            try:
                snapshot = repair_files.capture(self.target, current, fresh)
            except Unavailable as exc:
                reason = {'loose_ref': '当前分支缺少可保护的独立引用文件，暂不支持自动修复，请手动核对。',
                          'sensitive': _MESSAGES['sensitive']}.get(
                    str(exc), '需要干净的原分支、已包含 main 的源版本及范围内的既有 Python 文件。请核对本地变更。')
            else:
                supported = repair_imports.supported(fresh.get('failure_step'))
                files = [p for p in snapshot.eligible if p in supported]
                scope = sorted(snapshot.files)
                if not files:
                    reason = '本次变更没有与固定检查直接关联的可修复文件。请手动核对。'
                with self.lock:
                    self.plans = {k: v for k, v in self.plans.items() if v[1] > time.monotonic()}
                    require(len(self.plans) < 8 and current() and self.pins.get(owner) == pin, 'stale')
                    if files:
                        self.plans[owner] = (key, time.monotonic() + 300, fresh, snapshot, tuple(files))
                        self._expire()
        return dict(plan_id=key, number=pin['number'], branch=pin['branch'], source=pin['source'],
                    base=pin['base'], files=files, review_files=scope, reason=reason,
                    account=self.target.account, root=str(self.target.root), visibility=pin['visibility'])

    def _start(self, owner, data, current):
        with self.lock:
            plan = self.plans.pop(owner, None)
            require(plan and plan[0] == data['plan_id'] and time.monotonic() < plan[1], 'stale')
        _, _, pin, snapshot, eligible = plan
        paths = tuple(data['paths'])
        require(paths and len(paths) == len(set(paths)) and set(paths) <= set(eligible)
                and data['reviewer'] in ('human', 'grok') and type(data['writeback']) is bool, 'selection')
        with self.journal.acquire() as db:
            _pending(self.journal, db)
            with self.lock:
                require(current() and (not self.thread or not self.thread.is_alive()), 'busy')
                lease = watch_store.lease(self.journal)
                try:
                    t = Task(owner[0], owner[1], pin, paths, tuple(sorted(snapshot.files)), data['reviewer'],
                             data['writeback'], snapshot, lease)
                    watch_store.save(self.journal, t, db)
                    self.task = t
                    self.plans.clear()
                    self.thread = threading.Thread(target=self._work, args=(t,), daemon=True, name='delivery-b1')
                    self.thread.start()
                    return t.status()
                except Exception:
                    lease.__exit__(None, None, None)
                    raise

    def _status(self, owner):
        with self.lock:
            t = self.task
            if t and t.room == owner[0]:
                result = t.status(material=t.version == owner[1] and self._live(t))
                op = t.unresolved if t.phase in TERMINAL else None
                if t.unresolved and not op:
                    result['message'] = f'操作 #{t.unresolved} 正在核对结果，请勿重复执行。'
            else:
                t = None
        # Never acquire the journal with the controller lock held. Confirm and
        # reconcile take the journal first. A different host may have settled it.
        if not t:
            history = watch_store.last(self.journal, owner[0])
            return history[1] if history else {}
        if op:
            result['phase'], note = watch_store.pending_note(self.journal, op)
            # Preserve per-file evidence while pending, never after the user
            # has already checked this operation against the current files.
            result['message'] = (t.interruption if result['phase'] == 'unknown' else '') + note
        return result

    def control(self, owner, command, data):
        if command == 'watch-status':
            return self._status(owner)
        with self.lock:
            t = self.task
            if t and t.room == owner[0]:
                require(data['task_id'] == t.id and t.phase not in TERMINAL and not t.stop.is_set(), 'stale')
                # A stale status can always revoke this task, never a subsequent task.
                require(command == 'watch-stop' or data['revision'] == t.revision, 'stale')
                if command == 'watch-stop' or (command == 'watch-reject' and t.phase in ('apply', 'review')):
                    t.stop.set()
                    t.wake.set()
                    return dict(t.status(material=False), message='正在停止。请核对在途操作，已完成的操作会保留。')
                require(t.version == owner[1] and self._live(t) and not t.decision
                        and (command, t.phase) in (('watch-approve', 'review'), ('watch-apply', 'apply')), 'stale')
                t.decision = t.phase
                t.wake.set()
                return dict(t.status(material=False), message='已收到本次决定，正在重新核对版本。')
        raise Unavailable('stale')

    def handle(self, owner, command, data, current):
        if command == 'watch-start':
            with self.actions.lock:
                self.actions.previews.clear()
            return self._start(owner, data, current)
        if command == 'watch-result':
            with self.lock:
                t = self.task
                if t and t.room == owner[0]:
                    require((t.id, t.revision) == (data['task_id'], data['revision']), 'stale')
                    pin = t.pin
                else:
                    pin = None
            if not pin:
                history = watch_store.last(self.journal, owner[0])
                require(history and history[1]['task_id'] == data['task_id']
                        and history[1]['revision'] == data['revision'], 'stale')
                pin = history[0]
        else:
            with self.lock:
                pin = self.pins.get(owner)
                require(pin and pin['number'] == data['number'], 'stale')
            if command == 'watch-plan':
                return self._plan(owner, pin, current)
            require(command == 'watch-pin', 'disabled')
        fresh = WatchReader(self.target, current).observe(pin)
        message = fresh['reason']
        if fresh['state'] == 'open':
            changed = not _same(pin, fresh, ('source', 'base', 'candidate'))
            message = '原 PR 仍开放。' + ('版本已变化，请重新核对。' if changed else '') + message
        return dict(number=pin['number'], message=message)

    def _read(self, t):
        for attempt, wait in enumerate(RETRIES):
            if wait:
                t.stop.wait(min(wait, max(0, t.end - time.monotonic())))
            require(self._live(t), 'expired')
            try:
                return WatchReader(self.target, lambda: self._live(t)).observe(t.pin)
            except Unavailable as exc:
                if str(exc) not in ('network', 'timeout') or attempt == len(RETRIES) - 1:
                    raise

    def _confirm(self, t, fresh):
        _version(t.pin, fresh, head=t.commit or t.pin['head'])
        require(fresh['safe'] and fresh['ci'] == 'failed'
                and _same(t.pin, fresh, (*_EVENT, 'review')), 'watch_changed')

    def _clean(self, t):
        self._confirm(t, self._read(t))
        require(repair_files.capture(self.target, lambda: self._live(t), t.pin) == t.snapshot, 'changed')

    def _wait(self, t, phase):
        while self._live(t):
            with self.lock:
                if t.phase != phase:
                    return
                if t.decision == phase:
                    break
            t.wake.wait(1)
            t.wake.clear()
        else:
            raise Unavailable('expired')
        self._stage(t, 'repairing', '正在核对本次决定和文件版本。')

    def _model(self, t, method, *args):
        # Only a model adapter can leave a model run without an identity.
        # A failed read-only Git/gh process never grants or consumes this fence.
        try:
            return method(t.room, *args)
        except Unavailable as exc:
            if str(exc) != 'exit_unknown':
                raise
            try:
                watch_store.retain_unknown(self.journal, t, self.service)
            except (Unavailable, sqlite3.Error, OSError):
                raise Unavailable('storage') from None
            raise Unavailable('model_exit') from None

    def _repair(self, t):
        source = t.snapshot
        try:
            cause = repair_checks.diagnose(source, {}, t.paths)
        except Unavailable:
            raise Unavailable('diagnosis') from None
        require(cause, 'diagnosis')
        consecutive = 0
        while True:
            require(t.rounds < MAX_ROUNDS, 'limit')
            self._clean(t)
            path = repair_checks.issue_path(source, t.paths, t.edits)
            repair_imports.require_import(self.target, lambda: self._live(t), source, t.pin['failure_step'], path)
            hint = repair_checks.hint(source, t.edits, t.paths)
            material = {p: t.edits.get(p, source.files[p]) for p in t.paths}
            repair_files.check_material(source.base, source.files, material, hint)
            t.diagnosis, t.previous_diagnosis = hint + '。', ''
            self._stage(t, 'repairing', '在试合文件中复现问题。正在隔离修复，未确认远端实际检出版本。')

            def started():
                with self.lock:
                    t.rounds += 1
                    t.revision += 1
                watch_store.save(self.journal, t)

            before = t.rounds
            edits = self._model(t, self.agent.fix, material, hint, lambda: self._live(t), started)
            require(t.rounds == before + 1, 'agent')
            require(self._live(t), 'expired')
            try:
                require(edits, 'candidate')
                after = repair_checks.diagnose(source, edits, t.paths)
                if not after:
                    diff = repair_checks.candidate(source, edits, t.paths)
            except Unavailable:
                raise Unavailable('candidate') from None
            t.edits = edits
            if not after:
                break
            consecutive = consecutive + 1 if after == cause else 0
            require(consecutive < 2, 'same')
            cause = after

        self._clean(t)
        proof = '本地编译和参数静态检查已通过。远端检出及完整回归未证实。'
        changes = repair_checks.changes(source, edits)
        stamp = dict(source=t.pin['source'], base=t.pin['base'], tree=t.pin['tree'],
                     candidate=_fingerprint(source.files | edits), reviewer=t.reviewer, run=t.pin['run_id'],
                     attempt=t.pin['attempt'], job=t.pin['job_id'], round=t.rounds, approved=False)
        t.reviews.append(stamp)
        if t.reviewer == 'human':
            self._stage(t, 'review', proof + '请由非作者核对累计差异和写回范围。',
                        diff=diff + '\n\n本次写回相对源分支的差异\n' + changes)
            self._wait(t, 'review')
        else:
            candidate = source.files | edits
            repair_files.check_material(source.base, candidate, changes)
            require(t.reviewer == 'grok' and self._model(
                t, self.agent.review, source.base, candidate, changes, lambda: self._live(t)) is True, 'review')
        stamp['approved'] = True
        if not t.writeback:
            self._stage(t, 'apply', proof + '独立复核已通过。请决定是否应用到原目录。', diff=changes)
            self._wait(t, 'apply')
        self._clean(t)
        require(stamp['candidate'] == _fingerprint(source.files | edits)
                and not repair_checks.diagnose(source, edits, t.paths)
                and repair_checks.candidate(source, edits, t.paths) == diff, 'candidate')
        self._install(t)

    def _install(self, t):
        from workbench.delivery.watch_recovery import install
        self._stage(t, 'repairing', '正在核对并写回已批准的修复。')
        with self.journal.acquire() as db:
            _pending(self.journal, db, model_error='model_exit')
            require(self._live(t), 'expired')
            try:
                op = install(self.journal, db, self.target, lambda: self._live(t), t.snapshot, t.edits,
                             started=lambda op: self.dispatched(t, db, op))
            except Unavailable:
                last = self.journal.last(db)
                if last and last['id'] == t.unresolved and last['verified'] is not None:
                    t.unresolved = None
                raise
            t.unresolved = None
            t.outcome = f'操作 #{op} 已写回原目录，尚未提交。'
            self._stage(t, 'commit', '请逐项预览并确认本次修复。', db=db)
        self._wait(t, 'commit')
        self._wait(t, 'push')

    def _observe(self, t):
        fresh = self._read(t)
        if fresh['state'] != 'open':
            if t.pushed:
                t.outcome += '原 PR 已不再开放，同分支的新 PR 可能受影响。'
            self._stage(t, 'done' if fresh['state'] == 'merged' else 'stopped', fresh['reason'])
            return False
        _version(t.pin, fresh)
        if not fresh['safe']:
            if fresh.get('computing') and not t.pin['candidate']:
                self._stage(t, 'waiting', fresh['reason'])
                if t.pushed:
                    t.stop.wait(min(POLL, max(0, t.end - time.monotonic())))
                return True
            self._stage(t, 'stopped', fresh['reason'])
            return False
        require(t.pin['review'] == fresh['review'], 'watch_changed')
        t.pin = fresh
        if t.pushed:
            t.pushed = False
            watch_store.save(self.journal, t)
        if fresh['ci'] == 'wait':
            self._stage(t, 'waiting', fresh['reason'])
            return True
        if fresh['ci'] != 'failed':
            self._stage(t, 'done' if fresh['ci'] == 'passed' else 'stopped', fresh['reason'])
            return False
        event = tuple(fresh[key] for key in ('source', 'base', *_EVENT))
        require(all(event) and event not in t.seen, 'watch_changed')
        t.seen.add(event)
        snapshot = repair_files.capture(self.target, lambda: self._live(t), fresh)
        require(tuple(sorted(snapshot.files)) == t.review_files and set(t.paths) <= set(snapshot.eligible)
                and (not t.snapshot or snapshot == t.snapshot), 'changed')
        t.snapshot = snapshot
        self._repair(t)
        return True

    def _work(self, t):
        try:
            while self._live(t):
                if not self._observe(t):
                    return
                if not t.pushed:
                    t.stop.wait(min(POLL, max(0, t.end - time.monotonic())))
            raise Unavailable('expired')
        except Exception as exc:
            while t.publishing:
                t.wake.wait(0.2)
                t.wake.clear()
            code = t.failure or (str(exc) if isinstance(exc, Unavailable) else '')
            message = _MESSAGES.get(code, '无法核实本次处理条件。请检查原 PR、权限和本地状态。')
            if (code in ('changed', 'busy') and t.edits and t.snapshot and self._live(t)
                    and not t.commit and t.reviews and t.reviews[-1]['approved']
                    and t.reviews[-1]['candidate'] == _fingerprint(t.snapshot.files | t.edits)):
                try:
                    t.retained = repair_checks.changes(t.snapshot, t.edits)
                    self._expire()
                except Unavailable:
                    t.retained = ''
                if t.retained:
                    message += '本次候选差异仅保留到截止时间，不能直接应用。'
            if code == 'expired' and (time.monotonic() >= t.end or time.time() >= t.deadline):
                message = '已到 30 分钟上限。未继续派发，已完成的操作会保留。'
            if isinstance(exc, repair_files.WriteInterrupted):
                message = ('写回中断。已写入 ' + ('、'.join(exc.written) or '无')
                           + '。未写入 ' + ('、'.join(exc.unwritten) or '无')
                           + '。结果未知 ' + ('、'.join(exc.unknown) or '无') + '。请核对原操作。')
                t.interruption = message
            phase = 'unknown' if code in ('write_interrupted', 'pending', 'model_exit', 'storage') else 'stopped'
            try:
                self._stage(t, phase, message)
            except Exception:
                with self.lock:
                    t.phase, t.message, t.notice = 'unknown', message + _MESSAGES['storage'], True
                    t.revision += 1
        finally:
            with self.lock:
                t.edits, t.snapshot, t.diff = {}, None, ''
                t.lease.__exit__(None, None, None)

    # B1 hands a reviewed candidate to the existing two manual confirmation steps.
    # No model or background worker may call GitActions.execute.
    def manual(self, owner, command, action):
        # Avoid holding the journal across unrelated Git/HTTP work while the
        # worker is saving a repair result. Revocation uses a different path.
        with self.lock:
            t = self.task
            if not t or t.phase in TERMINAL:
                return
            require(owner[:2] == (t.room, t.version) and t.phase in ('commit', 'push')
                    and (command == 'inspect' or t.phase == action) and self._live(t), 'watch_blocked')
            return t.id, t.revision, t.phase

    def ticket(self, owner, action, plan, current, *, confirmed=False):
        with self.lock:
            t = self.task
            if not t or t.phase in TERMINAL:
                lock = watch_store.lease(self.journal)
                lock.__exit__(None, None, None)
                return None
            require(owner[:2] == (t.room, t.version) and t.phase == action and action in ('commit', 'push')
                    and not t.publishing and self._live(t), 'watch_blocked')
            stamp = (t.id, t.revision, t.phase)
        valid = lambda: current() and self._live(t)
        if action == 'commit':
            # A mistaken file selection can be corrected in the next preview.
            repair_files.verify_plan(t.snapshot, t.edits, plan)
        try:
            require(t.reviews and t.reviews[-1]['approved']
                    and t.reviews[-1]['candidate'] == _fingerprint(t.snapshot.files | t.edits), 'watch_changed')
            if action == 'commit':
                repair_files.verify_files(self.target, valid, t.snapshot, t.edits)
            else:
                state = plan['state']
                require(plan['head'] == t.commit and plan['branch'] == t.pin['branch'] and state['pr']
                        and state['pr']['number'] == t.pin['number'] and not state['pr']['draft']
                        and state['old'] == t.pin['source'] and state['main'] == t.pin['base']
                        and _same(state, t.pin, ('account_id', 'repo_id', 'visibility')), 'watch_changed')
                repair_files.verify_commit(self.target, valid, t.snapshot, t.edits, t.commit)
            if confirmed:
                self._confirm(t, WatchReader(self.target, valid).observe(t.pin))
        except Exception:
            with self.lock:
                t.failure = 'watch_changed'
                t.stop.set()
                t.wake.set()
            raise
        require(valid(), 'expired')
        return stamp

    def begin(self, stamp):
        with self.lock:
            t = self.task
            require(t and stamp == (t.id, t.revision, t.phase) and self._live(t), 'stale')
            t.publishing = True
            return t

    def dispatched(self, t, db, op):
        # A committed intent supersedes "not submitted/pushed" immediately.
        with self.lock:
            t.operations.append(op)
            t.unresolved = op
            t.outcome = ''
        watch_store.save(self.journal, t, db)

    def settled(self, t, db, op, result):
        try:
            if not result:
                if op is not None:
                    row = self.journal.last(db)
                    t.failure = 'denied' if row and row['id'] == op and row['verified'] is not None else 'pending'
                    t.stop.set()
                return
            t.unresolved = None
            if t.phase == 'commit':
                t.commit = result['commit']
                t.outcome = f'操作 #{op} 已提交 {t.commit}，尚未推送。'
                self._stage(t, 'push', '请核对本次提交和原 PR，再单独确认推送。', db=db)
            else:
                t.outcome = f'操作 #{op} 已推送 {t.commit}。'
                t.previous_diagnosis, t.diagnosis = t.diagnosis, ''
                t.pin = dict(t.pin, head=t.commit, source=t.commit, candidate=None, tree=None,
                             run_id=None, attempt=None, job_id=None, failure_step=None)
                t.commit, t.edits, t.snapshot, t.pushed = '', {}, None, True
                self._stage(t, 'waiting', '正在核对原 PR 和新版本。', db=db)
        except Exception:
            t.failure = 'expired' if not self._live(t) else 'storage'
            t.stop.set()
        finally:
            t.publishing = False
            t.wake.set()
