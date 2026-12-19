"""Service-scoped cards and per-message, single-use read grants."""
from collections import OrderedDict
from contextlib import closing, contextmanager
import json
import secrets
import sqlite3
import threading
import time

from workbench.collaboration.attempt_identity import database_identity
from workbench.delivery import channel, policy
from workbench.delivery.reader import Reader, require

MAX_ROOMS = 128
AUTH_SECONDS = 150


class DeliveryService:
    def __init__(self, registration, instance, identity):
        require(instance and identity, 'registration')
        self.target = registration
        self.instance = instance
        self.identity = identity
        self.lock = threading.Lock()
        self.cards = OrderedDict()
        self.busy = {}
        self.closed = threading.Event()
        self.refresh_lock = threading.Lock()

    def view(self, room):
        with self.lock:
            if room not in self.cards:
                if len(self.cards) >= MAX_ROOMS:
                    oldest = next((key for key in self.cards if key not in self.busy), None)
                    if oldest is None:
                        return None
                    self.cards.pop(oldest)
                self.cards[room] = dict(version=secrets.token_hex(16))
            self.cards.move_to_end(room)
            return dict(repo=self.target.repo, **self.cards[room])

    def consume(self, room, version, *, refresh=False):
        with self.lock:
            card = self.cards.get(room)
            require(not self.closed.is_set() and room not in self.busy and card and version == card['version']
                    and (not refresh or 'snapshot' in card), 'stale')
            card['version'] = secrets.token_hex(16)
            self.busy[room] = card['version']
            return card['version']

    def current(self, room, version):
        with self.lock:
            return self.busy.get(room) == version and not self.closed.is_set()

    def release(self, room, version):
        with self.lock:
            if self.busy.get(room) == version:
                del self.busy[room]

    def publish(self, room, version, snapshot, mid=None):
        with self.lock:
            card = self.cards.get(room)
            require(not self.closed.is_set() and card and version == card['version'] == self.busy.get(room), 'stale')
            card.update(snapshot=snapshot, message_id=mid, observed=int(time.time()))

    def refresh(self, room, version, directory):
        self.target.check(directory)
        require(self.refresh_lock.acquire(blocking=False), 'busy')
        try:
            current = self.consume(room, version, refresh=True)
            try:
                snapshot = Reader(self.target, lambda: self.current(room, current)).snapshot()
                self.publish(room, current, snapshot)
            finally:
                self.release(room, current)
        finally:
            self.refresh_lock.release()


class Grant:
    def __init__(self, service, version, room, user_id, message_id):
        self.service = service
        self.version = version
        self.room = room
        self.user_id = user_id
        self.mid = message_id
        self.end = time.monotonic() + AUTH_SECONDS
        self.closed = threading.Event()
        self.lock = threading.Lock()
        self.used = False
        self.verified = False
        self.receipt = self.snapshot = None
        self.execution = None
        self.thread_seen = threading.Event()
        self.buffer = b''
        self.failure = '本次只读查询未核实，请查看工作目录、客户端版本及工具配置。'

    def bind(self, execution, active_run, room, user_id, mid, *, parallel, final, effort):
        require((room, user_id, mid) == (self.room, self.user_id, self.mid)
                and not parallel and not final and effort != 'ultra' and self.execution is None, 'source')
        self.execution = execution
        self.token = execution.token
        self.active_run = active_run
        require(self.valid(running=False), 'source')

    def live(self):
        x = self.execution
        return (not self.closed.is_set() and not self.service.closed.is_set()
                and time.monotonic() < self.end and not x.cancelled.is_set()
                and not x.done.is_set() and not x.released)

    @contextmanager
    def guard(self):
        # The registry lock must be released before acquiring the same lock
        # used by stop_active_run. Never wait for a process or network here.
        active = self.active_run(self.mid)
        if not active:
            yield False
            return
        with active['state_lock']:
            yield self.valid(active=active)

    def valid(self, *, running=True, active=None):
        x = self.execution
        if active is None:
            active = self.active_run(self.mid)
        if (not self.live() or not self.service.current(self.room, self.version) or not active or active.get('delivery') is not self
                or active.get('execution') is not x or active.get('message_id') != self.mid
                or active.get('agent_id') != 'codex' or active.get('conversation_id') != self.room
                or active.get('collaboration') is not None or active.get('cancel_requested')
                or x.token != self.token or self.token.instance_id != self.service.instance
                or x.agent_id != 'codex' or x.planning_entry or x.parallel_launch_gate is not None
                or getattr(x, 'fresh_after_recovery', False)):
            return False
        try:
            self.service.target.check(x.working_directory)
            with closing(sqlite3.connect(x.tracker.path.as_uri() + '?mode=ro', uri=True, timeout=0.5)) as db:
                db.row_factory = sqlite3.Row
                db.execute('BEGIN')
                if database_identity(db) != self.service.identity:
                    return False
                run, domain = x.tracker._owned(db, self.token)
                messages = db.execute(
                    'SELECT id,sender_id,recipient_id,status FROM workbench_messages '
                    'WHERE conversation_id=? AND id IN (?,?) ORDER BY id',
                    (self.room, self.user_id, self.mid)).fetchall()
                return (run['agent_id'] == 'codex' and run['conversation_id'] == self.room
                        and not run['cancel_requested'] and run['source_kind'] == 'workbench'
                        and run['source_message_id'] == self.mid and run['source_job_id'] is None
                        and run['source_call_id'] is None
                        and (run['state'], domain['state']) == (
                            ('running', 'running') if running else ('pending', 'reserved'))
                        and [tuple(m) for m in messages] == [(self.user_id, 'user', 'codex', 'completed'),
                                                            (self.mid, 'codex', 'user', 'pending')])
        except Exception:
            return False

    def close(self):
        self.closed.set()
        self.service.release(self.room, self.version)

    def observe(self, name, chunk):
        if name != 'stdout' or self.closed.is_set():
            return
        parts = (self.buffer + chunk).split(b'\n')
        self.buffer = parts.pop()
        if len(self.buffer) > 1024 * 1024:
            self.closed.set()
        for line in parts:
            try:
                event = json.loads(line)
                if event.get('type') == 'thread.started':
                    from workbench.adapters.model_selection import check_session
                    check_session(line, self.execution.selected_session_id, 'thread.started', 'thread_id')
                    if self.thread_seen.is_set():
                        self.closed.set()
                    self.thread_seen.set()
            except (ValueError, AttributeError, RuntimeError):
                self.closed.set()

    def query(self, present):
        def current():
            return present() and self.valid()

        require(self.thread_seen.wait(2), 'session')
        with self.lock:
            require(not self.used and current(), 'stale')
            self.used = True

        @contextmanager
        def allow_resume():
            with self.guard() as allowed:
                yield allowed and present()

        snapshot = Reader(self.service.target, current, resume_guard=allow_resume).snapshot()
        require(current(), 'stale')
        self.receipt = secrets.token_hex(12)
        self.snapshot = snapshot
        local = snapshot['local']
        # Branch names, repository identity, commit IDs and filenames stay on the host.
        public = ('remote', 'repo_verified', 'pr', 'draft', 'matches', 'ci', 'error')
        counts = ('staged', 'unstaged', 'untracked', 'conflicts')
        return dict({k: snapshot[k] for k in public if k in snapshot},
                    local={k: local[k] for k in counts} if local else None, receipt=self.receipt)

    def launch(self, launch, mid, command, *, policy_dir, model, effort, **kwargs):
        require(mid == self.mid and command[1] == 'exec' and self.valid(running=False), 'source')
        cwd, env = kwargs['cwd'], kwargs['env']
        self.failure = '无法核实本次 Codex 的只读工具配置，未开放查询。普通聊天仍可使用。'
        args = policy.arguments(command[0], cwd, env, lambda: not self.live(),
                                policy_dir=policy_dir, model=model, effort=effort)
        require(self.valid(running=False), 'stale')
        self.failure = '本次未取得可核对的只读回执。请检查客户端及工具连接，未自动重试。'
        kwargs['on_output'] = self.observe
        try:
            with channel.serve(self.execution, self.query, self.guard) as locator:
                env.update(locator)
                policy.check_instructions(env)
                result = launch(mid, [command[0], *args, 'exec', *policy.EXEC_FLAGS, *command[2:]], **kwargs)
                require(result.returncode == 0 and self.valid() and policy.verified(result.stdout, self.receipt),
                        'unverified')
                self.verified = True
                return result
        except BaseException:
            self.closed.set()
            raise

    def receive(self, write_message):
        # A successful transport alone is not a terminal message. A cancelled
        # or rejected receive must never replace the last verified card.
        with self.guard() as allowed:
            require(allowed and self.verified and self.snapshot is not None, 'unverified')
            require(write_message() is not False, 'stale')
            self.service.publish(self.room, self.version, self.snapshot, self.mid)
            self.closed.set()
