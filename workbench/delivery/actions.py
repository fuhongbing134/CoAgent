"""User-only delivery. No MCP entry point and no dispatch based on conversation text."""
from dataclasses import dataclass
import json
import re
import secrets
import threading
import time
import weakref

from workbench.delivery import watch_store
from workbench.delivery.journal import Journal
from workbench.delivery.reader import BRANCH, SHA, Unavailable, require

PREVIEW_SECONDS = 300
REQUEST_SECONDS = 120
MAX_PREVIEWS = 16
PENDING = '上次操作可能已生效，发布内容可能已公开。请先核对结果，不要重新执行。'
_DENIED = {'local_denied': ('commit', '本地分支更新已中止，未新增分支提交。可能留下未引用的 Git 对象。'),
           'push_denied': ('push', '本次推送未发出或目标分支明确拒绝。请核对分支和权限。'),
           'remote_denied': ('pr', '本次创建 PR 已明确拒绝或未发出。请核对权限、参数及最新 PR。')}


@dataclass
class Preview:
    key: str
    expires: float
    revision: int
    action: str
    plan: dict
    watch_ticket: tuple | None = None


def _link(target, url):
    require(isinstance(url, str) and re.fullmatch(
        r'https://github\.com/' + re.escape(target.repo) + r'/pull/[1-9][0-9]*', url), 'pr_unknown')
    return url


def _backup(row):
    if row and row['action'] == 'branch':
        key = json.loads(row['evidence']).get('backup_id')
        if key is not None:
            require(isinstance(key, str) and re.fullmatch('[a-f0-9]{32}', key), 'storage')
            return dict(backup_id=key)
    return {}


def _pending_note(journal, latest):
    if latest['binding'] != journal.binding:
        return '原登记环境还有待核对交付，请回到原工作树、仓库及账号核对。'
    evidence = json.loads(latest['evidence'])
    branch = evidence.get('branch')
    action = latest['action']
    sha = evidence.get('commit' if action == 'commit' else 'head')
    if not (isinstance(branch, str) and re.fullmatch(BRANCH, branch)
            and isinstance(sha, str) and re.fullmatch(SHA, sha)):
        return PENDING
    if action == 'apply':
        return f"操作 #{latest['id']} · {branch} · {sha}。本地写回未确认，请核对原操作和文件，勿重复写入。"
    if action == 'branch':
        note = '请核对本机备份和清理结果。' if _backup(latest) else ''
        return f"操作 #{latest['id']} · main → {branch} · {sha}。创建或切换结果待核对，请勿重复创建。" + note
    detail = {'commit': '本地提交可能已生成，请核对提交及暂存区。',
              'push': '分支可能已经推送，请核对远端版本。',
              'pr': 'PR 可能已公开，请核对源分支和目标 main。'}[action]
    number = evidence.get('pr_number')
    if action == 'pr' and type(number) is int and number > 0:
        detail = f'创建回执为 PR #{number}。' + detail
    return f"操作 #{latest['id']} · {branch} · {sha}。{detail}请勿重复执行。"


def _receipt(target, action, result):
    branch = result.get('branch')
    sha = result.get('commit' if action == 'commit' else 'head')
    require(isinstance(branch, str) and re.fullmatch(BRANCH, branch)
            and isinstance(sha, str) and re.fullmatch(SHA, sha), 'unknown')
    if action == 'pr':
        url = _link(target, result.get('url'))
        return dict(message=f'已核实 PR #{url.rsplit("/", 1)[1]}，{branch} → main，源提交 {sha}。', url=url)
    if action == 'commit':
        return dict(message=f'已核实本地分支 {branch} 的提交 {sha}，未推送。')
    if action == 'branch':
        backup = result.get('backup_id')
        message = f'当前本地分支为 {branch}，起点 {sha}。未提交或推送。'
        if backup:
            return dict(message=message + '本机备份已核对，工作区干净。', backup_id=backup)
        return dict(message=message)
    return dict(message=f'已核实远端开发分支 {branch} 指向 {sha}，未新建 PR。')


def _history(target, row):
    evidence = json.loads(row['evidence'])
    status = evidence.get('result_status', 'legacy')
    result = dict(status=status, message=row['result'], **_backup(row))
    if row['action'] == 'pr' and status in ('verified', 'observed'):
        number = evidence.get('pr_number' if status == 'verified' else 'observed_number')
        require(type(number) is int and number > 0, 'storage')
        result['url'] = _link(target, f'https://github.com/{target.repo}/pull/{number}')
    return result


class GitActions:
    """A closed set of adapters. Only the host constructs command arguments."""

    def __init__(self, journal=None):
        self.journal = journal

    @staticmethod
    def inspect(target, current):
        from workbench.delivery.local import list_changes
        return list_changes(target, current)

    @staticmethod
    def preview(target, current, fields):
        if fields['action'] == 'branch':
            from workbench.delivery.branch import preview_branch
            return preview_branch(target, current, fields['name'], fields['head'], fields.get('mode', 'keep'))
        if fields['action'] == 'commit':
            from workbench.delivery.local import preview_commit
            return preview_commit(target, current, fields['paths'], fields['message'])
        from workbench.delivery.remote import preview_remote
        return preview_remote(target, current, fields['action'], fields.get('title', ''), fields.get('body', ''))

    def execute(self, target, current, preview, started):
        if preview.action == 'branch':
            from workbench.delivery.branch import execute_branch
            return execute_branch(target, current, preview.plan, started, self.journal)
        if preview.action == 'commit':
            from workbench.delivery.local import execute_commit
            return execute_commit(target, current, preview.plan, started)
        from workbench.delivery.remote import execute_remote
        return execute_remote(target, current, preview.plan, started)

    def reconcile(self, target, current, action, evidence):
        if action == 'branch':
            from workbench.delivery.branch import reconcile_branch
            return reconcile_branch(target, current, evidence, self.journal)
        if action == 'commit':
            from workbench.delivery.local import reconcile_commit
            if reconcile_commit(target, current, evidence):
                return {'commit': evidence['commit'], 'branch': evidence['branch']}
            return None
        from workbench.delivery.remote import reconcile_remote
        return reconcile_remote(target, current, action, evidence)


class Actions:
    def __init__(self, service, *, allowed, directory=None, merge_check=False, branch_guard=None):
        self.allowed = tuple(allowed)
        self.merge_check = merge_check is True
        require((self.allowed or self.merge_check) and set(self.allowed) <= {'commit', 'push', 'pr', 'branch'}, 'registration')
        require('branch' not in self.allowed or ('commit' in self.allowed and branch_guard), 'registration')
        self.branch_guard = branch_guard
        self.service = service
        self.target = service.target
        self.journal = Journal(self.target, directory=directory) if self.allowed else None
        self.backend = GitActions(self.journal)
        self.lock = threading.Lock()
        self.previews = {}
        self.expiry_timer = None
        self.active = None
        self.watch = None

    def enable_watch(self, database, *, runs=None):
        from workbench.delivery.repair_agent import RepairAgent
        from workbench.delivery.watch import Watch
        require(self.merge_check and {'commit', 'push'} <= set(self.allowed) and not self.watch, 'registration')
        self.watch = Watch(self, RepairAgent(self.service, database, runs=runs))

    def _prune(self):
        now = time.monotonic()
        for owner in list(self.previews):
            if self.previews[owner].expires <= now:
                del self.previews[owner]

    @staticmethod
    def _expire(reference):
        obj = reference()
        if obj:
            with obj.lock:
                obj.expiry_timer = None
                obj._prune()
                if obj.previews:
                    obj._schedule_expiry(min(p.expires for p in obj.previews.values()))

    def _schedule_expiry(self, deadline):
        if self.expiry_timer is None:
            timer = threading.Timer(max(0, deadline - time.monotonic()), self._expire, (weakref.ref(self),))
            timer.daemon = True
            timer.start()
            self.expiry_timer = timer

    def change_directory(self, room, save):
        # A settings POST may race a preview. Never hold this lock over Git or HTTP.
        with self.lock:
            require(not self.active or self.active[0][0] != room, 'busy')
            changed = save()
            if changed:
                if self.watch:
                    self.watch.invalidate(room)
                for owner in list(self.previews):
                    if owner[0] == room:
                        del self.previews[owner]
            return changed

    def _cancel(self, owner, key):
        with self.lock:
            if self.active and self.active[:2] == (owner, key):
                self.active[2].set()
                return {'ok': True, 'stopping': True}
            preview = self.previews.get(owner)
            require(preview and preview.key == key, 'stale')
            del self.previews[owner]
            return {'ok': True}

    def handle(self, command, data, resolve):
        require(self.merge_check if command == 'check' else self.allowed, 'disabled')
        room, version = data['conversation_id'], data['delivery_version']
        owner = (room, version, data['panel_id'])
        if command.startswith('watch-'):
            require(self.watch, 'disabled')
            if command in ('watch-status', 'watch-stop', 'watch-approve', 'watch-apply', 'watch-reject'):
                with self.service.lock:
                    require(self.service.cards.get(room, {}).get('version') == version, 'stale')
                if command not in ('watch-stop', 'watch-reject'):
                    self.target.check(resolve(room))
                return self.watch.control(owner, command, data)
        key = data.get('preview_id')
        if command == 'cancel':
            return self._cancel(owner, key)
        stop = threading.Event()
        with self.lock:
            self._prune()
            require(self.active is None, 'busy')
            preview = self.previews.get(owner)
            if command == 'confirm':
                require(preview and preview.key == key, 'stale')
            if command != 'check' and not command.startswith('watch-'):
                self.previews.pop(owner, None)
            admission = None
            if self.watch and command in ('preview', 'confirm', 'inspect'):
                admission = self.watch.manual(owner, command, preview.action if command == 'confirm' else data.get('action'))
                if command == 'confirm':
                    require(admission == preview.watch_ticket, 'stale')
            self.active = (owner, key, stop)

        deadline = time.monotonic() + REQUEST_SECONDS

        def current():
            return not (self.service.closed.is_set() or stop.is_set()) and time.monotonic() < deadline

        try:
            with self.service.lock:
                card = self.service.cards.get(room)
                require(card and current() and card['version'] == version and room not in self.service.busy,
                        'stale')
                # Hold the card without starting a model grant or changing its read-only version.
                self.service.busy[room] = stop
            self.target.check(resolve(room))
            if command == 'check':
                from workbench.delivery.merge_check import MergeCheck
                reader = MergeCheck(self.target, current)
                result = reader.inspect()
                self.target.check(resolve(room))
                require(current(), 'expired')
                if self.watch:
                    self.watch.remember(owner, getattr(reader, 'watch_pin', None))
                return result
            if command.startswith('watch-'):
                return self.watch.handle(owner, command, data, current)
            with self.journal.acquire() as db:
                run = watch_store.pending_run(self.journal, db)
                if run:
                    if command == 'inspect':
                        return dict(pending='模型运行尚未确认退出。请在原工作台核对结果，确认前暂停相关写入。',
                                    files=[], branch='', head='', repo=self.target.repo)
                    require(command == 'reconcile' and self.watch, 'exit_unknown')
                    return self.watch.reconcile_run(db, run)
                latest = self.journal.last(db)
                pending = latest is not None and latest['verified'] is None
                if command == 'reconcile':
                    return self._reconcile(db, latest, current)
                if pending:
                    if command == 'inspect':
                        return dict(pending=_pending_note(self.journal, latest), files=[], branch='', head='',
                                    repo=self.target.repo,
                                    **(_backup(latest) if latest['binding'] == self.journal.binding else {}))
                    raise Unavailable('pending')
                if command == 'inspect':
                    state = self.backend.inspect(self.target, current)
                    state['repo'] = self.target.repo
                    if state.get('branch') == 'main':
                        state['can_create_branch'] = 'branch' in self.allowed
                    if latest and latest['binding'] == self.journal.binding:
                        record = _history(self.target, latest)
                        state.update(last_result=record['message'], last_status=record['status'])
                        state.update(_backup(latest))
                        if 'url' in record:
                            state['last_url'] = record['url']
                    return state
                revision = latest['id'] if latest else 0
                if command == 'preview':
                    if data['action'] == 'branch' and 'branch' in self.allowed:
                        with self.branch_guard():
                            return self._preview(owner, revision, data, current, admission)
                    return self._preview(owner, revision, data, current, admission)
                require(command == 'confirm' and preview.revision == revision, 'stale')
                watch_task = None
                if not self.watch and (self.journal.directory / ('watch-' + self.journal.repo + '.service.lock')).exists():
                    # Another workbench can have a different DB and no B1 flag.
                    # Check its repository lease under the same operation lock.
                    from workbench.delivery.watch_store import lease
                    with_lock = lease(self.journal)
                    with_lock.__exit__(None, None, None)
                if self.watch:
                    ticket = self.watch.ticket(owner, preview.action, preview.plan, current, confirmed=True)
                    require(ticket == preview.watch_ticket, 'stale')
                    if ticket:
                        watch_task = self.watch.begin(ticket)
                def check():
                    self.target.check(resolve(room))

                if preview.action == 'branch':
                    with self.branch_guard():
                        return self._execute(db, preview, current, check)
                return self._execute(db, preview, current, check, watch_task)
        finally:
            self.service.release(room, stop)
            with self.lock:
                self.active = None

    def _preview(self, owner, revision, data, current, admission):
        require(data['action'] in self.allowed, 'disabled')
        plan = self.backend.preview(self.target, current, data)
        ticket = self.watch.ticket(owner, data['action'], plan, current) if self.watch else None
        # Never reinterpret a revoked B1 request as an ordinary manual preview.
        require(ticket == admission, 'stale')
        summary = plan['summary']
        require(current() and isinstance(summary, str) and 0 < len(summary.encode()) <= 2 * 1024 * 1024, 'limit')
        if plan.get('existing_url'):
            return dict(summary=summary, existing_url=_link(self.target, plan['existing_url']))
        preview = Preview(secrets.token_hex(32), time.monotonic() + PREVIEW_SECONDS, revision, data['action'], plan, ticket)
        with self.lock:
            require(len(self.previews) < MAX_PREVIEWS, 'busy')
            self._schedule_expiry(preview.expires)
            self.previews[owner] = preview
        return dict(summary=summary, preview_id=preview.key, expires_in=PREVIEW_SECONDS)

    def _complete(self, db, op, action, result, *, observed=False):
        receipt = _receipt(self.target, action, result)
        number = int(receipt['url'].rsplit('/', 1)[1]) if 'url' in receipt else None
        receipt['status'] = 'observed' if observed else 'verified'
        prefix = '已查到目标状态，无法确认是否由本次操作产生。' if observed else ''
        receipt['message'] = f'操作 #{op} · ' + prefix + receipt['message']
        self.journal.finish(db, op, receipt['message'], status=receipt['status'], number=number)
        return receipt

    def _execute(self, db, preview, current, check, watch_task=None):
        op = verified = None
        if watch_task:
            original = current

            def current():
                return original() and self.watch._live(watch_task)

        def started(evidence):
            nonlocal op
            require(op is None and current() and time.monotonic() < preview.expires, 'expired')
            check()
            require(current() and time.monotonic() < preview.expires, 'expired')
            op = self.journal.start(db, preview.action, evidence)
            if watch_task:
                self.watch.dispatched(watch_task, db, op)
            with self.lock:
                self.previews.clear()
            if preview.action == 'pr':
                return lambda number: self.journal.record_pr(db, op, number)

        try:
            result = self.backend.execute(self.target, current, preview, started)
            require(op is not None, 'unknown')
            receipt = self._complete(db, op, preview.action, result)
            verified = result
            return receipt
        except Exception as exc:
            if op is not None:
                if isinstance(exc, Unavailable):
                    if str(exc) == 'index_pending':
                        raise
                    denied = _DENIED.get(str(exc))
                    if denied and preview.action == denied[0]:
                        try:
                            self.journal.finish(db, op, f'操作 #{op} · ' + denied[1], status='denied')
                        except Exception:
                            raise Unavailable('pending') from None
                        raise
                # Do not retry an effect whose acknowledgement or final database write was lost.
                raise Unavailable('pending') from None
            raise
        finally:
            if watch_task:
                self.watch.settled(watch_task, db, op, verified)

    def _reconcile(self, db, latest, current):
        require(latest, 'stale')
        require(latest['binding'] == self.journal.binding, 'binding')
        if latest['verified'] is not None:
            return dict(_history(self.target, latest), historical=True)
        try:
            action = latest['action']
            evidence = json.loads(latest['evidence'])
            if action == 'apply':
                from workbench.delivery.watch_recovery import reconcile
                return reconcile(self.journal, db, self.target, current, latest)
            result = self.backend.reconcile(self.target, current, action, evidence)
            require(result, 'pending')
            if action == 'branch' and result.get('incomplete'):
                message = f"操作 #{latest['id']} · " + result['incomplete']
                self.journal.finish(db, latest['id'], message, status='denied')
                return dict(message=message, status='denied', **_backup(latest))
            observed = action in ('push', 'branch') or (action == 'pr' and 'pr_number' not in evidence)
            return self._complete(db, latest['id'], action, result, observed=observed)
        except Exception:
            raise Unavailable('pending') from None
