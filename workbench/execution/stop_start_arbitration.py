"""Same-host collaboration stop/start arbitration, outside every DB transaction.

Windows uses a named kernel mutex keyed by the database file identity and job.
The POSIX file-lock implementation supports controlled tests; it does not supply
Windows abandoned-mutex or account/session ACL evidence. No lease/TTL takeover.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
import time


from workbench.collaboration.attempt_identity import attempt_for_call, require_job_identity, validate_attempt
from workbench.collaboration.waiting_scope import permitted
from workbench.collaboration import production_deadline

STARTUP_KEY = 'collaboration_startup'
_held = threading.local()


class CollaborationStopped(ValueError):
    """The original invocation is no longer permitted to start."""


class JobArbitration:
    def __init__(self, path, job_id):
        if not isinstance(job_id, str) or not job_id.strip():
            raise ValueError('Original collaboration job required')
        self.path = Path(os.path.normcase(str(Path(path).expanduser().resolve(strict=True))))
        self.job_id = job_id
        self.identity = self._identity()
        self.key = hashlib.sha256(repr((self.identity, job_id)).encode()).hexdigest()
        self.name = 'Global\\AgentLab.StopStart.' + self.key

    def _identity(self):
        info = self.path.stat()
        if not self.path.is_file() or info.st_nlink != 1 or not info.st_ino:
            raise RuntimeError('Stable single-link database file identity required')
        return info.st_dev, info.st_ino

    def require_held(self):
        if self.key not in getattr(_held, 'keys', set()):
            raise RuntimeError('Actual resume receipt requires held job arbitration')

    def check_identity(self):
        if self._identity() != self.identity:
            raise RuntimeError('Database identity changed; execution requires review')

    def _lock_path(self):
        return Path(tempfile.gettempdir()) / ('agent-lab-stop-start-' + str(os.getuid())) / self.key

    def resource_descriptor(self):
        """Describe this existing arbitration resource without acquiring it."""
        if os.name == 'nt':
            return dict(kind='windows_named_mutex', name=self.name)
        if os.name == 'posix':
            return dict(kind='posix_file_lock', path=str(self._lock_path()))
        raise RuntimeError('Unsupported OS for job arbitration')

    @contextmanager
    def hold(self):
        keys = getattr(_held, 'keys', set())
        if self.key in keys:
            raise RuntimeError('Job arbitration must not be acquired recursively')
        with self._native() as abandoned:
            self.check_identity()
            _held.keys = keys | {self.key}
            try:
                yield abandoned
            finally:
                _held.keys = keys

    @contextmanager
    def _native(self):
        if os.name == 'nt':
            import ctypes as C
            from ctypes import wintypes as W
            kernel = C.WinDLL('kernel32', use_last_error=True)
            for name, args, result in (
                    ('CreateMutexW', [W.LPVOID, W.BOOL, W.LPCWSTR], W.HANDLE),
                    ('WaitForSingleObject', [W.HANDLE, W.DWORD], W.DWORD),
                    ('ReleaseMutex', [W.HANDLE], W.BOOL),
                    ('CloseHandle', [W.HANDLE], W.BOOL)):
                function = getattr(kernel, name)
                function.argtypes, function.restype = args, result
            handle = kernel.CreateMutexW(None, False, self.name)
            if not handle:
                raise C.WinError(C.get_last_error())
            try:
                result = kernel.WaitForSingleObject(handle, 5000)
                if result == 258:
                    raise TimeoutError('Job arbitration unavailable')
                if result not in (0, 128):
                    raise C.WinError(C.get_last_error())
                try:
                    yield result == 128
                finally:
                    if not kernel.ReleaseMutex(handle):
                        raise C.WinError(C.get_last_error())
            finally:
                kernel.CloseHandle(handle)
        elif os.name == 'posix':
            import fcntl
            path = self._lock_path()
            directory = path.parent
            directory.mkdir(mode=0o700, exist_ok=True)
            fd = os.open(path, os.O_CREAT | os.O_RDWR, 0o600)
            try:
                os.set_inheritable(fd, False)
                deadline = time.monotonic() + 5
                while True:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            raise TimeoutError('Job arbitration unavailable')
                        time.sleep(0.01)
                yield False
            finally:
                os.close(fd)  # Never unlink a lock inode while waiters can exist.
        else:
            raise RuntimeError('Unsupported OS for job arbitration')


def validate_call(db, job_id, call_id, agent_id, conversation_id, *, role=None):
    """Recheck mutable admission facts under the caller's job lock/write transaction."""
    from workbench.execution.recovery import require_job_open
    require_job_open(db, job_id)
    require_job_identity(db, job_id)
    job = db.execute('SELECT stopped,plan FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    life = db.execute('SELECT phase FROM collab_lifecycle WHERE job_id=?', (job_id,)).fetchone()
    binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job_id,)).fetchone()
    call = db.execute('SELECT * FROM collab_calls WHERE job_id=? AND call_id=?',
                      (job_id, call_id)).fetchone()
    if job is None or life is None or binding is None or call is None:
        raise ValueError('Original collaboration call and binding required')
    if job['stopped'] or life['phase'] in {'quiescing', 'stopped'} or call['state'] == 'cancelled':
        raise CollaborationStopped('Collaboration stopped before startup')
    if binding[0] != conversation_id or call['agent_id'] != agent_id or (role is not None and call['role'] != role):
        raise ValueError('Collaboration invocation identity mismatch')
    if call['state'] != 'reserved':
        raise ValueError('Original collaboration call must remain reserved')
    phase = 'final_delivery' if call['role'] == 'final' else 'working'
    if call['role'] not in {'owner', 'collaborator', 'final'}:
        raise ValueError('Collaboration role cannot start in this phase')
    if life['phase'] == 'waiting_user':
        deadline = production_deadline.question(db, job_id)
        if (deadline is not None and deadline['decision'] == 'pending'
                and production_deadline.utc_ms() >= deadline['deadline_ms']):
            raise CollaborationStopped('A4 authorization deadline reached before launch')
    if life['phase'] != phase:
        attempt = attempt_for_call(db, job_id, call_id)
        if (life['phase'] != 'waiting_user' or call['role'] != 'collaborator'
                or attempt is None or attempt['role'] != 'collaborator'
                or attempt['agent_id'] != agent_id or attempt['conversation_id'] != conversation_id
                or not permitted(db, job_id, attempt['original_task_id'])):
            raise ValueError('Collaboration role cannot start in this phase')
    plan = json.loads(job['plan'])
    if call['role'] in {'owner', 'final'} and agent_id != plan[
            'owner_id' if call['role'] == 'owner' else 'final_responder_id']:
        raise ValueError('Collaboration role identity conflicts with plan')
    return call


def validate_source(db, *, job_id, call_id, message_id, agent_id, conversation_id,
                    planning_entry=False, check_duplicate=True):
    from workbench.execution.recovery import require_job_open
    require_job_open(db, job_id)
    if (not isinstance(job_id, str) or not job_id.strip() or
            not isinstance(call_id, str) or not call_id.strip() or
            type(message_id) is not int or message_id <= 0):
        raise ValueError('Original job, call and message required')
    message = db.execute('SELECT * FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
    if (message is None or message['conversation_id'] != conversation_id or
            message['sender_id'] != agent_id or message['recipient_id'] != 'user'):
        raise ValueError('Original collaboration message identity mismatch')
    if message['status'] != 'pending':
        raise CollaborationStopped('Original message no longer pending')
    if planning_entry:
        if job_id != f'entry-{message_id}' or call_id != 'entry':
            raise ValueError('Invalid planning entry identity')
        if (db.execute('SELECT 1 FROM collaboration_entry_results WHERE message_id=?', (message_id,)).fetchone()
                or db.execute('SELECT 1 FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
                or db.execute('SELECT 1 FROM collab_calls WHERE job_id=?', (job_id,)).fetchone()):
            raise ValueError('Planning entry already registered')
    else:
        validate_call(db, job_id, call_id, agent_id, conversation_id)
    attempt = validate_attempt(db, job_id=job_id, call_id=call_id, agent_id=agent_id,
        conversation_id=conversation_id, message_id=message_id, planning_entry=planning_entry)
    if check_duplicate and attempt['run_id'] is not None:
        raise ValueError('Original attempt already admitted; replay forbidden')
    if check_duplicate and db.execute('''SELECT 1 FROM execution_runs
            WHERE (source_job_id=? AND source_call_id=?) OR source_message_id=? LIMIT 1''',
            (job_id, call_id, message_id)).fetchone():
        raise ValueError('Original collaboration invocation already admitted; replay forbidden')
    return attempt


def collaboration_runs_released(db, job_id, call_id=None):
    """Read release evidence independently of the call's cancellation/result state.

    A terminal run must have released its original domain and carry confirmed
    exit or protected not_started evidence. Missing legacy evidence is not an
    invitation to infer exit, recover a process, or replay an invocation.
    """
    rows = db.execute("""SELECT r.run_id,r.state,r.exit_confirmed,CAST(r.config_snapshot AS BLOB),
               d.state,d.owner_run_id
        FROM execution_runs r LEFT JOIN execution_domains d
          ON r.agent_id=d.agent_id AND r.conversation_id=d.conversation_id
        WHERE r.source_kind='collaboration' AND r.source_job_id=?
          AND (? IS NULL OR r.source_call_id=?)""", (job_id, call_id, call_id))
    for run_id, state, exit_confirmed, snapshot, domain_state, domain_owner in rows:
        if (state not in {'completed', 'failed', 'cancelled'} or
                domain_state is None or domain_owner == run_id):
            return False
        # An undecodable row cannot establish release. Decode here so a single
        # corrupt snapshot leaves the task pending instead of breaking its view.
        try:
            snapshot = snapshot.decode('utf-8')
        except UnicodeDecodeError:
            return False
        if exit_confirmed:
            continue
        try:
            evidence = json.loads(snapshot).get(STARTUP_KEY)
        except (ValueError, AttributeError):
            return False
        if (not isinstance(evidence, dict) or evidence.get('version') != 1 or
                evidence.get('run_id') != run_id or
                evidence.get('exit_evidence') != 'not_started' or
                evidence.get('pid') is not None or evidence.get('created_filetime') is not None or
                evidence.get('resume') != 'not_requested' or state == 'completed'):
            return False
    return True


def cancel_job_runs(db, job_id):
    """Same stop transaction; preserve terminal records, budget and exit evidence."""
    db.execute("""UPDATE execution_runs SET cancel_requested=1 WHERE source_kind='collaboration'
        AND source_job_id=? AND state IN ('pending','running','quiescing')""", (job_id,))


def quarantine_abandoned(db, job_id, *, entry_message_id=None):
    """Persist a pause before releasing the one-shot WAIT_ABANDONED notification.

    The caller commits this transaction BEFORE raising. No budget/result/exit
    claim is rewritten, and this does not attempt PID-based recovery.
    """
    reason = 'Abandoned startup arbitration; original execution requires review. No replay.'
    db.execute("""UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=?
        AND phase NOT IN ('completed','failed','interrupted','quiescing','stopped')""", (reason, job_id))
    # All existing dispatch primitives already reject stopped. A one-shot lock
    # notification therefore cannot be lost on the next ordinary acquisition.
    db.execute("""UPDATE collab_jobs SET stopped=1 WHERE job_id=? AND NOT EXISTS
        (SELECT 1 FROM collab_lifecycle WHERE job_id=? AND phase='completed')""", (job_id, job_id))
    db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND state='reserved'", (job_id,))
    cancel_job_runs(db, job_id)
    if entry_message_id is not None:
        db.execute("UPDATE execution_runs SET cancel_requested=1 WHERE source_message_id=? AND source_job_id=? AND source_call_id='entry' AND state IN ('pending','running','quiescing')", (entry_message_id,job_id))
        db.execute("""UPDATE workbench_messages SET status='failed',content=content || ?
            WHERE id=? AND status='pending'""", ('\n[' + reason + ']', entry_message_id))
