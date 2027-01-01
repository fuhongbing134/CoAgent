"""Production A4 deadline decisions, using the existing job arbitration transaction.

This module never constructs an isolated store and never performs DDL.  Schema
changes are the separately acknowledged migration to version 4. Existing v3
waiting cards are not retroactively assigned a guessed publication time.
"""

import json
import time

from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED, decode_questions

DEFAULT_WAIT_SECONDS = 180
_SQLITE_MAX_INTEGER = (1 << 63) - 1
EXPIRY_OPERATION_PREFIX = '__a4_expire__:'


def utc_ms():
    return time.time_ns() // 1_000_000


def validate_wait_seconds(value):
    if type(value) is not int or not 0 < value <= _SQLITE_MAX_INTEGER // 1000:
        raise ValueError('A4 wait duration must be a positive integer number of seconds within SQLite timestamp range')
    return value


def wait_duration_seconds(q):
    """Use the duration fixed when this particular question was published."""
    return (q['deadline_ms'] - q['issued_ms']) // 1000


def publish(db, job_id, generation, questions, now_ms, *, wait_seconds=DEFAULT_WAIT_SECONDS):
    """Bind an authoritative server issue timestamp to a question generation.

    Plan B uses the server time persisted in this issuing transaction, rather
    than an unobservable physical 'first readable' SQLite commit timestamp.
    The clock is sampled inside the write transaction; the publication takes
    effect only if that transaction commits. Its deadline never changes upon
    a later publication observation or server restart.
    """
    if not generation or not isinstance(generation, str):
        raise ValueError('Original question generation required')
    shown, _ = decode_questions(questions)
    if not shown:
        raise ValueError('A4 publication requires actual waiting questions')
    binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?',
                         (job_id,)).fetchone()
    if binding is None:
        raise ValueError('Question must belong to a bound conversation')
    before = db.execute('''SELECT question_json,conversation_id FROM collab_deadline_questions
        WHERE job_id=? AND generation=?''', (job_id, generation)).fetchone()
    if before:
        if before['question_json'] != questions or before['conversation_id'] != binding[0]:
            raise ValueError('Question generation cannot be republished with new content')
        return False
    deadline_ms = now_ms + validate_wait_seconds(wait_seconds) * 1000
    if deadline_ms > _SQLITE_MAX_INTEGER:
        raise ValueError('A4 deadline exceeds SQLite timestamp range')
    db.execute('''INSERT INTO collab_deadline_questions
        (job_id,generation,conversation_id,question_json,issued_ms,deadline_ms)
        VALUES (?,?,?,?,?,?)''',
        (job_id, generation, binding[0], questions, now_ms, deadline_ms))
    return True


def observe_publication(db, job_id, generation, observed_ms):
    """Record a diagnostic observation after the issue transaction committed.

    The observation detects clock anomalies but cannot extend or reset the
    fixed authoritative issued_ms/deadline_ms pair.
    """
    q = question(db, job_id, generation)
    if q is None:
        return False
    if q['issued_upper_ms'] is not None:
        return False
    if observed_ms < q['issued_ms']:
        db.execute('''UPDATE collab_deadline_questions SET clock_untrusted=1
            WHERE job_id=? AND generation=?''', (job_id, generation))
        return False  # Recheck later; clock rollback forbids auto-authorization.
    changed = db.execute('''UPDATE collab_deadline_questions SET issued_upper_ms=?
        WHERE job_id=? AND generation=? AND issued_upper_ms IS NULL''',
        (observed_ms, job_id, generation))
    return changed.rowcount == 1


def expiration_proven(q, now_ms):
    """Plan B: expire at the original persisted server-authoritative deadline.

    A backwards server-clock change can delay reaching this wall-clock time;
    it never moves the persisted deadline or creates new user authorization.
    """
    return now_ms >= q['deadline_ms']


def question(db, job_id, generation=None):
    if generation is None:
        return db.execute('''SELECT * FROM collab_deadline_questions WHERE job_id=?
            ORDER BY rowid DESC LIMIT 1''', (job_id,)).fetchone()
    return db.execute('''SELECT * FROM collab_deadline_questions
        WHERE job_id=? AND generation=?''', (job_id, generation)).fetchone()


def view(db, job_id):
    q = question(db, job_id)
    if q is None:
        return None  # pre-v4 jobs deliberately have no invented start time
    receipts = [dict(r) for r in db.execute('''SELECT operation_id,generation,lower_ms,upper_ms,timing,answer
        FROM collab_deadline_receipts WHERE job_id=? ORDER BY rowid''', (job_id,))]
    final = db.execute('SELECT * FROM collab_deadline_final WHERE job_id=?', (job_id,)).fetchone()
    return dict(generation=q['generation'],issued_ms=q['issued_ms'],deadline_ms=q['deadline_ms'],
                issued_upper_ms=q['issued_upper_ms'], clock_untrusted=bool(q['clock_untrusted']),
                deadline_policy='server_persisted_issue_v1',
                decision=q['decision'], questions=decode_questions(q['question_json'])[0],
                receipts=receipts, final_snapshot=json.loads(final['snapshot_json']) if final else None)


def _consistent_clock(db, q, now_ms):
    """Read-only so a card refresh cannot change deadline evidence."""
    if q['clock_untrusted']:
        return False
    receipt_times = db.execute('''SELECT max(lower_ms),max(upper_ms)
        FROM collab_deadline_receipts WHERE job_id=? AND generation=?''',
        (q['job_id'], q['generation'])).fetchone()
    observations = (q['issued_ms'], q['issued_upper_ms'], *receipt_times)
    latest = max(value for value in observations if value is not None)
    return now_ms >= latest


def _clock_is_trusted(db, q, now_ms):
    """Persist rollback evidence from clock samples taken under the job lock."""
    if not _consistent_clock(db, q, now_ms):
        if q['clock_untrusted']:
            return False
        db.execute('''UPDATE collab_deadline_questions SET clock_untrusted=1
            WHERE job_id=? AND generation=?''', (q['job_id'], q['generation']))
        return False
    return True


def record_receipt(db, job_id, generation, operation_id, answer, now_ms):
    """First transaction: durable receipt with no claim of being on time."""
    q = question(db, job_id, generation)
    if q is None:
        raise ValueError('Unknown A4 question generation')
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError('Nonempty answer required')
    prior = db.execute('''SELECT generation,answer FROM collab_deadline_receipts
        WHERE job_id=? AND operation_id=?''', (job_id, operation_id)).fetchone()
    if prior:
        if (prior['generation'], prior['answer']) != (generation, answer):
            raise ValueError('Operation ID reused with different deadline answer')
        return False
    _clock_is_trusted(db, q, now_ms)
    db.execute('''INSERT INTO collab_deadline_receipts(job_id,operation_id,generation,answer,lower_ms)
        VALUES (?,?,?,?,?)''', (job_id,operation_id,generation,answer,now_ms))
    return True


def observe_receipt(db, job_id, operation_id, now_ms):
    """Second transaction: only the observation AFTER commit may prove timeliness."""
    receipt = db.execute('''SELECT * FROM collab_deadline_receipts
        WHERE job_id=? AND operation_id=?''', (job_id, operation_id)).fetchone()
    if receipt is None:
        raise ValueError('Unknown A4 receipt')
    if receipt['upper_ms'] is not None:
        return False
    q = question(db, job_id, receipt['generation'])
    upper = now_ms
    # Plan B: only a successful post-commit observation STRICTLY before the
    # fixed deadline is sufficient to authorize an answer. Recording a receipt
    # before the cutoff without confirmation before it is not authorization;
    # preserve its text and disclose 'unproven' rather than silently drop it.
    clock_trusted = _clock_is_trusted(db, q, now_ms)
    timing = ('on_time' if clock_trusted and upper >= receipt['lower_ms']
              and upper < q['deadline_ms']
              else 'late' if clock_trusted
              and receipt['lower_ms'] >= q['deadline_ms'] and upper >= receipt['lower_ms']
              else 'unproven')
    db.execute('''UPDATE collab_deadline_receipts SET upper_ms=?,timing=?
        WHERE job_id=? AND operation_id=? AND upper_ms IS NULL''',
        (upper,timing,job_id,operation_id))
    return True


def _first_on_time(db, job_id, generation):
    return db.execute('''SELECT * FROM collab_deadline_receipts
        WHERE job_id=? AND generation=? AND timing='on_time'
        ORDER BY rowid LIMIT 1''', (job_id, generation)).fetchone()


def _reserved(db, job_id):
    return bool(db.execute("""SELECT 1 FROM collab_calls WHERE job_id=?
        AND state='reserved' LIMIT 1""", (job_id,)).fetchone())


def pending_answer(db, q, now_ms):
    """Return (confirmed reply, expiry deferred) without observing or authorizing."""
    job = q['job_id']
    receipt = _first_on_time(db, job, q['generation'])
    if not receipt or not _consistent_clock(db, q, now_ms):
        return False, False
    from workbench.collaboration import correction
    record = correction.read(db, job)
    if record and record['generation'] == q['generation']:
        return False, False  # Correction choices have their own arbitration.
    if (receipt['upper_ms'] is None or not
            q['issued_ms'] <= receipt['lower_ms'] <= receipt['upper_ms'] < q['deadline_ms']):
        return False, False
    # A budget hold also retains the answer. Only a reserved call defers expiry.
    return True, _reserved(db, job)


def _resume(db, job_id, q, receipt):
    job = db.execute('SELECT plan FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    plan = json.loads(job['plan'])
    has_ordinary = any(t['task_id'] != '__clarify_entry__' for t in plan['tasks'])
    _, scope = decode_questions(q['question_json'])
    require_review = bool(scope) or has_ordinary
    # Keep the R4 budget invariant. A provably timely answer is retained, not
    # authorization to overspend. A limit increase can resume this same reply.
    life = db.execute('SELECT used,round_limit FROM collab_lifecycle WHERE job_id=?',
                      (job_id,)).fetchone()
    required = 1 if plan['owner_id'] == plan['final_responder_id'] else 2
    if life['used'] + required > life['round_limit']:
        db.execute('''UPDATE collab_lifecycle SET reason=?
            WHERE job_id=? AND phase='waiting_user' ''',
            ('准时答复已经保存，但剩余调用预算不足以恢复负责人复核；'
             + ('请提高轮次上限或使用剩余的一轮按当前成果收尾。'
                if life['used'] < life['round_limit'] else
                '已无剩余调用预算；请在允许的范围内提高轮次上限，当前不会自动派发。'),
             job_id))
        return False
    if require_review:
        from workbench.collaboration.recovery_closure import record_answer_source
        record_answer_source(db, job_id, receipt['operation_id'], q['question_json'], q['generation'])
    db.execute('''UPDATE collab_lifecycle SET phase='working', questions='[]',reason=?
        WHERE job_id=? AND phase='waiting_user' ''',
        (ANSWER_REVIEW_REQUIRED if require_review else '',job_id))
    db.execute('''UPDATE collab_deadline_questions SET decision='answered'
        WHERE job_id=? AND generation=? AND decision='pending' ''',
        (job_id, q['generation']))
    db.execute('''INSERT INTO collab_events(job_id,operation_id,kind)
        VALUES (?,?,?)''', (job_id,receipt['operation_id'],'resume_owner'))
    return True


def arbitrate(db, job_id, now_ms, *, store=None, approval_probe=None):
    """Decide due/answered questions under the caller's production job lock.

    A previously committed timely receipt takes priority over expiration. If an
    independent call is still reserved, retain the timely receipt and defer its
    owner continuation until the original call is resolved, never replay it.
    """
    q = db.execute('''SELECT * FROM collab_deadline_questions WHERE job_id=?
        AND decision='pending' ORDER BY deadline_ms,rowid LIMIT 1''', (job_id,)).fetchone()
    if q is None:
        return None
    job = db.execute('SELECT stopped FROM collab_jobs WHERE job_id=?', (job_id,)).fetchone()
    life = db.execute('SELECT phase,used,round_limit,questions FROM collab_lifecycle WHERE job_id=?',
                      (job_id,)).fetchone()
    if job is None or life is None:
        return None
    if job['stopped'] or life['phase'] != 'waiting_user':
        db.execute('''UPDATE collab_deadline_questions SET decision='stopped'
            WHERE job_id=? AND generation=?''', (job_id,q['generation']))
        return 'stopped'
    _clock_is_trusted(db, q, now_ms)
    # Recover the optional post-commit diagnostic. It never delays expiration
    # or changes the authoritative publication timestamp.
    if q['issued_upper_ms'] is None:
        observe_publication(db, job_id, q['generation'], now_ms)
        q = question(db, job_id, q['generation'])
    # Crash recovery: receipt T1 may have committed even if the post-commit
    # observation T2 did not. Re-observe under the production job lock.
    # A recovery observation is only an upper bound; the earlier lower bound
    # cannot be used to invent timely consent.
    unobserved = list(db.execute('''SELECT operation_id FROM collab_deadline_receipts
        WHERE job_id=? AND generation=? AND upper_ms IS NULL ORDER BY rowid''',
        (job_id,q['generation'])))
    for receipt in unobserved:
        observe_receipt(db, job_id, receipt['operation_id'], now_ms)
    q = question(db, job_id, q['generation'])
    timely = (None if q['clock_untrusted'] else
              _first_on_time(db,job_id,q['generation']))
    from workbench.collaboration import correction
    record = correction.read(db, job_id)
    if record and record['generation'] == q['generation']:
        choice = record.get('choice')
        if not choice or not timely or timely['operation_id'] != choice[0]:
            timely = (None if not choice or q['clock_untrusted'] else db.execute(
                """SELECT * FROM collab_deadline_receipts WHERE job_id=? AND generation=?
                   AND operation_id=? AND timing='on_time'""", (job_id, q['generation'], choice[0])).fetchone())
        return correction.arbitrate(store, db, job_id, record, q, timely, now_ms, approval_probe)
    if timely is not None:
        if _reserved(db, job_id):
            return None
        if _resume(db,job_id,q,timely):
            return 'answered'
        # An on-time answer without capacity must not authorize work.
        # Let the user raise the limit before the deadline. At expiry,
        # finalize with accurate disclosure instead of waiting forever.
        if not expiration_proven(q, now_ms):
            return 'budget_blocked'
    if not expiration_proven(q, now_ms):
        return None
    # The first due decision freezes progress before releasing the job lock.
    # No implicit grant/rejection of user consent is made.
    tasks = [dict(r) for r in db.execute('SELECT * FROM collab_tasks WHERE job_id=? ORDER BY rowid',(job_id,))]
    calls = [dict(r) for r in db.execute('SELECT * FROM collab_calls WHERE job_id=? ORDER BY rowid',(job_id,))]
    receipts = [dict(r) for r in db.execute('SELECT * FROM collab_deadline_receipts WHERE job_id=? ORDER BY rowid',(job_id,))]
    pending = list(db.execute("""SELECT question_json FROM collab_deadline_questions
        WHERE job_id=? AND decision='pending' ORDER BY deadline_ms,rowid""", (job_id,)))
    all_questions = [question_text for pending_row in pending
                     for question_text in decode_questions(pending_row['question_json'])[0]]
    snapshot = dict(questions=all_questions, tasks=tasks,
                    calls=calls,receipts=receipts,budget=dict(used=life['used'],round_limit=life['round_limit']))
    db.execute('''INSERT INTO collab_deadline_final(job_id,generation,decided_ms,snapshot_json)
        VALUES (?,?,?,?)''', (job_id,q['generation'],now_ms,json.dumps(snapshot,ensure_ascii=False)))
    db.execute('''UPDATE collab_deadline_questions SET decision='expired'
        WHERE job_id=? AND decision='pending' ''', (job_id,))
    detail = '；'.join(snapshot['questions'])
    uncertain = sum(r['timing'] == 'unproven' for r in receipts)
    receipt_note = (f'已保存{uncertain}条准时性未获证实的答复；不会静默丢弃，'
                    '但不能用作截止前授权证据。' if uncertain else '')
    if timely is not None:
        reason = ('已收到可证明准时的答复，但剩余调用预算不足以完成负责人复核；'
                  '等待到期仍未提升预算，按已有成果和已收答复收尾。'
                  + receipt_note + '原问题：' + detail + '。'
                  '请明确披露答复已收到、未执行后续决策，禁止继续普通派发。')
    else:
        reason = (('检测到服务端时钟回拨；截止时间可信度不足，系统保守收尾；' if q['clock_untrusted']
                   else f'等待用户答复满{wait_duration_seconds(q)}秒；') + '没有可证明在截止前持久受理的有效答复。'
                  + receipt_note + '未得到用户同意或拒绝；未答问题：' + detail + '。'
                  '请仅依据已完成成果与冻结快照交付，列明未完成任务及事实，禁止继续普通派发。')
    db.execute('''UPDATE collab_events SET state='cancelled' WHERE job_id=?
        AND state IN ('pending','claimed')''', (job_id,))
    db.execute('''UPDATE collab_calls SET state='cancelled' WHERE job_id=?
        AND state='reserved' ''', (job_id,))
    db.execute('''UPDATE collab_tasks SET state='cancelled' WHERE job_id=?
        AND state IN ('pending','queued','running')''', (job_id,))
    db.execute('''UPDATE collab_lifecycle SET phase='quiescing',reason=? WHERE job_id=?''', (reason,job_id))
    from workbench.execution.stop_start_arbitration import cancel_job_runs
    cancel_job_runs(db, job_id)
    db.execute('''INSERT INTO collab_events(job_id,operation_id,kind)
        VALUES (?,?, 'cancel_then_finalize')''',
        (job_id, EXPIRY_OPERATION_PREFIX + q['generation']))
    return 'expired'


def awaiting(db, now_ms):
    """Find fixed-deadline jobs and unfinished receipt/publication observations."""
    return [r[0] for r in db.execute('''SELECT job_id FROM (
        SELECT q.job_id FROM collab_deadline_questions q
        WHERE q.decision='pending' AND (q.issued_upper_ms IS NULL
            OR q.deadline_ms <=? OR EXISTS
            (SELECT 1 FROM collab_deadline_receipts r WHERE r.job_id=q.job_id
             AND r.generation=q.generation
             AND (r.timing='on_time' OR r.upper_ms IS NULL)))
        UNION
        SELECT e.job_id FROM collab_events e
        WHERE e.operation_id LIKE '__a4_expire__:%' AND e.state='pending'
        UNION
        SELECT f.job_id FROM collab_deadline_final f
        JOIN collab_lifecycle l ON l.job_id=f.job_id
        WHERE l.phase='final_ready' AND NOT EXISTS
            (SELECT 1 FROM collab_calls c WHERE c.job_id=f.job_id
             AND c.role='final' AND c.state='reserved')
        ) AS candidates WHERE NOT EXISTS (SELECT 1 FROM execution_recovery_operations recovery
            WHERE recovery.source_job_id=candidates.job_id) LIMIT 100''', (now_ms,))]


def no_budget_text(db, job_id):
    row = db.execute('''SELECT f.snapshot_json,q.issued_ms,q.deadline_ms
        FROM collab_deadline_final f JOIN collab_deadline_questions q
          ON f.job_id=q.job_id AND f.generation=q.generation
        WHERE f.job_id=?''', (job_id,)).fetchone()
    if row is None:
        return None
    snapshot = json.loads(row[0])
    done = [t['task_id'] for t in snapshot['tasks'] if t['state']=='completed']
    incomplete = [t['task_id'] for t in snapshot['tasks'] if t['state']!='completed']
    timely = [r for r in snapshot['receipts'] if r['timing'] == 'on_time']
    lead = ('已记录准时答复，但预算不足以继续负责人复核；超时按已有成果收尾。'
            if timely else f'等待用户答复{wait_duration_seconds(row)}秒已到期，未得到足以证明截止前持久受理的有效答复。')
    return (lead + '原问题：'+'；'.join(snapshot['questions'])+'。'
            '已完成任务：'+('、'.join(done) or '无')+'。'
            '未完成任务：'+('、'.join(incomplete) or '无')+'。'
            '预算不足以继续调用最终答复Agent；这是系统根据持久快照生成的状态说明，'
            '并非Agent新完成的工作。已有文件改动没有自动回退。')
