"""User-only delivery. No MCP entry point and no dispatch based on conversation text."""
from dataclasses import dataclass
import json
import re
import secrets
import threading
import time
import weakref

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


def _link(target, url):
    require(isinstance(url, str) and re.fullmatch(
        r'https://github\.com/' + re.escape(target.repo) + r'/pull/[1-9][0-9]*', url), 'pr_unknown')
    return url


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
    return dict(message=f'已核实远端开发分支 {branch} 指向 {sha}，未新建 PR。')


def _history(target, row):
    evidence = json.loads(row['evidence'])
    status = evidence.get('result_status', 'legacy')
    result = dict(status=status, message=row['result'])
    if row['action'] == 'pr' and status in ('verified', 'observed'):
        number = evidence.get('pr_number' if status == 'verified' else 'observed_number')
        require(type(number) is int and number > 0, 'storage')
        result['url'] = _link(target, f'https://github.com/{target.repo}/pull/{number}')
    return result


class GitActions:
    """A closed set of adapters. Only the host constructs command arguments."""

    @staticmethod
    def inspect(target, current):
        from workbench.delivery.local import list_changes
        return list_changes(target, current)

    @staticmethod
    def preview(target, current, fields):
        if fields['action'] == 'commit':
            from workbench.delivery.local import preview_commit
            return preview_commit(target, current, fields['paths'], fields['message'])
        from workbench.delivery.remote import preview_remote
        return preview_remote(target, current, fields['action'], fields.get('title', ''), fields.get('body', ''))

    @staticmethod
    def execute(target, current, preview, started):
        if preview.action == 'commit':
            from workbench.delivery.local import execute_commit
            return execute_commit(target, current, preview.plan, started)
        from workbench.delivery.remote import execute_remote
        return execute_remote(target, current, preview.plan, started)

    @staticmethod
    def reconcile(target, current, action, evidence):
        if action == 'commit':
            from workbench.delivery.local import reconcile_commit
            if reconcile_commit(target, current, evidence):
                return {'commit': evidence['commit'], 'branch': evidence['branch']}
            return None
        from workbench.delivery.remote import reconcile_remote
        return reconcile_remote(target, current, action, evidence)


class Actions:
    def __init__(self, service, *, allowed, directory=None, merge_check=False):
        self.allowed = tuple(allowed)
        self.merge_check = merge_check is True
        require((self.allowed or self.merge_check) and set(self.allowed) <= {'commit', 'push', 'pr'}, 'registration')
        self.service = service
        self.target = service.target
        self.journal = Journal(self.target, directory=directory) if self.allowed else None
        self.backend = GitActions()
        self.lock = threading.Lock()
        self.previews = {}
        self.expiry_timer = None
        self.active = None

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
            if command != 'check':
                self.previews.pop(owner, None)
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
                result = MergeCheck(self.target, current).inspect()
                self.target.check(resolve(room))
                require(current(), 'expired')
                return result
            with self.journal.acquire() as db:
                latest = self.journal.last(db)
                pending = latest is not None and latest['verified'] is None
                if command == 'reconcile':
                    return self._reconcile(db, latest, current)
                if pending:
                    if command == 'inspect':
                        return dict(pending=_pending_note(self.journal, latest), files=[], branch='', head='',
                                    repo=self.target.repo)
                    raise Unavailable('pending')
                if command == 'inspect':
                    state = self.backend.inspect(self.target, current)
                    state['repo'] = self.target.repo
                    if latest and latest['binding'] == self.journal.binding:
                        record = _history(self.target, latest)
                        state.update(last_result=record['message'], last_status=record['status'])
                        if 'url' in record:
                            state['last_url'] = record['url']
                    return state
                revision = latest['id'] if latest else 0
                if command == 'preview':
                    return self._preview(owner, revision, data, current)
                require(command == 'confirm' and preview.revision == revision, 'stale')
                return self._execute(db, preview, current, lambda: self.target.check(resolve(room)))
        finally:
            self.service.release(room, stop)
            with self.lock:
                self.active = None

    def _preview(self, owner, revision, data, current):
        require(data['action'] in self.allowed, 'disabled')
        plan = self.backend.preview(self.target, current, data)
        summary = plan['summary']
        require(current() and isinstance(summary, str) and 0 < len(summary.encode()) <= 2 * 1024 * 1024, 'limit')
        if plan.get('existing_url'):
            return dict(summary=summary, existing_url=_link(self.target, plan['existing_url']))
        preview = Preview(secrets.token_hex(32), time.monotonic() + PREVIEW_SECONDS, revision, data['action'], plan)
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

    def _execute(self, db, preview, current, check):
        op = None

        def started(evidence):
            nonlocal op
            require(op is None and current() and time.monotonic() < preview.expires, 'expired')
            check()
            require(current() and time.monotonic() < preview.expires, 'expired')
            op = self.journal.start(db, preview.action, evidence)
            with self.lock:
                self.previews.clear()
            if preview.action == 'pr':
                return lambda number: self.journal.record_pr(db, op, number)

        try:
            result = self.backend.execute(self.target, current, preview, started)
            require(op is not None, 'unknown')
            return self._complete(db, op, preview.action, result)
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

    def _reconcile(self, db, latest, current):
        require(latest, 'stale')
        require(latest['binding'] == self.journal.binding, 'binding')
        if latest['verified'] is not None:
            return dict(_history(self.target, latest), historical=True)
        try:
            action = latest['action']
            evidence = json.loads(latest['evidence'])
            result = self.backend.reconcile(self.target, current, action, evidence)
            require(result, 'pending')
            observed = action == 'push' or (action == 'pr' and 'pr_number' not in evidence)
            return self._complete(db, latest['id'], action, result, observed=observed)
        except Exception:
            raise Unavailable('pending') from None
