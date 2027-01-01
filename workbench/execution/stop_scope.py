"""Single-target stop authority. Tokens never enter the database or prompts."""
from __future__ import annotations

import hmac
import re
import secrets
import threading
import time
from collections import OrderedDict
from contextlib import closing, nullcontext
from dataclasses import dataclass, field

from workbench.collaboration.attempt_identity import (
    canonical, database_identity, protected_attempt_run, validate_attempt)
from workbench.execution.recovery import require_source_authority
from workbench.execution.stop_start_arbitration import JobArbitration, quarantine_abandoned


class StopConflict(ValueError):
    """The offered action cannot be proved to still name the same work."""


@dataclass(frozen=True)
class DispatchRegistration:
    """Frozen linkage plus its exact slot. Neither substitutes for a durable run."""
    message_id: int
    room: str
    agent: str
    pair: tuple | None
    source: tuple | None
    nonce: str | None
    token: tuple | None
    slot: dict = field(repr=False, compare=False)


class StopViews:
    """One short-lived signing key per tab, replaced on navigation, never per poll."""

    def __init__(self, identity, *, registrations):
        self.identity = identity
        self.registrations = registrations
        self._lock = threading.Lock()
        self._views = OrderedDict()

    def get(self, name, room=None):
        # Reads can advance this tab. A POST can only reuse its original view.
        match = re.fullmatch(r'([0-9a-f-]{32,36})\.([0-9]{1,12})', name)
        if not match or not self.identity:
            return None
        tab, generation = match[1], int(match[2])
        with self._lock:
            now = time.monotonic()
            while self._views and next(iter(self._views.values())).expires <= now:
                self._views.popitem(last=False)
            view = self._views.get(tab)
            if room is not None and (not view or generation > view.generation):
                view = _View(self.identity, room, generation, self.registrations)
                self._views[tab] = view
                if len(self._views) > 128:
                    self._views.popitem(last=False)
            if not view or generation != view.generation or (room is not None and room != view.room):
                return None
            view.expires = now + 180
            self._views.move_to_end(tab)
            return view


class _View:
    def __init__(self, identity, room, generation, registrations):
        self.identity = identity
        self.registrations = registrations
        self.room = room
        self.generation = generation
        self._key = secrets.token_bytes(32)

    def sign(self, *facts):
        return hmac.digest(self._key, canonical([self.room, *facts]).encode(), 'sha256').hex()

    def require_database(self, db):
        if database_identity(db) != self.identity:
            raise StopConflict('工作区已变化，请重新核对。')


def domain_released(db, run, fence):
    """A later occupant is valid only in a strictly later execution generation."""
    if type(fence) is not int or not 1 <= fence < 2**63:
        return False
    return bool(db.execute("""SELECT 1 FROM execution_domains d
        WHERE d.agent_id=? AND d.conversation_id=? AND typeof(d.fence)='integer'
          AND ((d.state='idle' AND d.fence>=? AND d.owner_run_id IS NULL)
            OR (d.state!='idle' AND d.fence>? AND d.owner_run_id<>? AND EXISTS (
                SELECT 1 FROM execution_runs r WHERE r.run_id=d.owner_run_id AND
                r.agent_id=d.agent_id AND r.conversation_id=d.conversation_id AND
                r.instance_id=d.instance_id AND r.state IN ('pending','running','quiescing'))))""",
        (run['agent_id'], run['conversation_id'], fence, fence, run['run_id'])).fetchone())


def single_control(view, run):
    """Only the original HTTP admission assigns this kind and nonce."""
    registration = run.get('single_stop')
    if (not registration or run.get('collaboration') or run['cancel_requested']
            or view.room != run['conversation_id'] or not run.get('creation_source')):
        return None
    kind, nonce = registration
    return dict(kind=kind, proof=view.sign(kind, nonce, run['message_id'], run['agent_id']))


def _check_source(db, run, execution, kind):
    mid = run['message_id']
    row = db.execute('SELECT conversation_id,sender_id,recipient_id,status FROM workbench_messages WHERE id=?',
                     (mid,)).fetchone()
    if not row or tuple(row) != (run['conversation_id'], run['agent_id'], 'user', 'pending'):
        raise StopConflict('原回答已结束或归属已变化。')
    producer = require_source_authority(db, mid, token=execution.token if execution else None,
        mode='running_write' if execution else 'admission_failure', source=run['creation_source'])
    if producer and producer['cancel_requested']:
        raise StopConflict('该运行已在停止。')
    if kind == 'entry':
        job = f'entry-{mid}'
        if (db.execute('SELECT 1 FROM collaboration_entry_results WHERE message_id=?', (mid,)).fetchone()
                or db.execute('SELECT 1 FROM collab_jobs WHERE job_id=?', (job,)).fetchone()):
            raise StopConflict('分工已经完成，请查看原任务卡。')
        attempt = validate_attempt(db, job_id=job, call_id='entry', message_id=mid,
            conversation_id=run['conversation_id'], agent_id=run['agent_id'], planning_entry=True)
        if execution and (attempt['run_id'] != execution.token.run_id or
                          protected_attempt_run(db, attempt)[1] is None):
            raise StopConflict('未核实原分工运行。')
    elif (kind != 'answer' or db.execute('SELECT 1 FROM collab_attempts WHERE message_id=?', (mid,)).fetchone()
          or (producer and (producer['source_kind'] != 'workbench' or producer['source_job_id'] is not None
                            or producer['source_call_id'] is not None))):
        raise StopConflict('无法核实为单条回答。')


def stop_message(view, proof, run, *, path, connect, now):
    """Use the captured registration all the way through notification.

    Admission, entry registration and delivery share state_lock. The execution
    lock serializes finish. Ordinary file I/O and resume use the short effect
    gate; a planning entry uses its normal cross-process job arbitration.
    """
    with run['state_lock']:
        control = single_control(view, run)
        if not control or not hmac.compare_digest(proof, control['proof']):
            raise StopConflict('原操作已失效，请核对当前对话和任务。')
        mid, execution = run['message_id'], run['execution']
        entry = control['kind'] == 'entry'
        arb = JobArbitration(path, f'entry-{mid}') if entry else None
        with execution.lock if execution else nullcontext():
            if execution and execution.done.is_set():
                raise StopConflict('原运行已结束。')
            guard = arb.hold() if arb else (execution.effect_gate if execution else nullcontext())
            with guard as abandoned:
                with closing(connect()) as db, db:
                    db.execute('BEGIN IMMEDIATE')
                    view.require_database(db)
                    if arb:
                        arb.check_identity()
                        if abandoned:
                            quarantine_abandoned(db, f'entry-{mid}', entry_message_id=mid)
                            db.commit()
                            raise StopConflict('分工状态待核实，请检查原任务。')
                    _check_source(db, run, execution, control['kind'])
                    if execution:
                        db.execute('UPDATE execution_runs SET cancel_requested=1 WHERE run_id=?',
                                   (execution.token.run_id,))
                    content = '已请求停止。' if execution else '已在启动前停止。'
                    db.execute("""UPDATE workbench_messages SET status='cancelled',content=?,created_at=?
                                  WHERE id=?""", (content, now(), mid))
                run['cancel_requested'] = True
                if execution:
                    try:
                        execution.signal_cancel()
                    except Exception as error:
                        # Even a transport fault must fence launch and file access.
                        execution.cancelled.set()
                        raise RuntimeError('停止已受理，退出待核。') from error
                return 'requested' if execution else 'before_start'
