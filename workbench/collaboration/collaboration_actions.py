"""Durable user operations and outbox; consumers must confirm real cancellation."""

import json
import sqlite3
import logging
from contextlib import closing

from workbench.collaboration.collaboration_lifecycle import LifecycleStore
from workbench.collaboration.collaboration_protocol import strict_object
from workbench.collaboration.attempt_identity import require_job_identity
from workbench.execution.recovery import require_job_open
from workbench.collaboration import correction, production_deadline, recovery_closure
from workbench.collaboration.waiting_scope import ANSWER_REVIEW_REQUIRED, decode_questions
from workbench.execution.stop_start_arbitration import cancel_job_runs, collaboration_runs_released


class UnreadablePlan(ValueError):
    """An authorized task has no safely displayable plan."""


def _display_plan(raw):
    # Historical cards need readable fields, not today's dispatch permissions or a new DAG.
    def described(item, *fields):
        return isinstance(item, dict) and all(
            isinstance(item.get(key), str) and item[key].strip() for key in fields)

    try:
        plan = strict_object(raw.decode("utf-8"))
    except ValueError as error:
        raise UnreadablePlan from error
    if (not described(plan, "owner_id", "final_responder_id")
            or not isinstance(plan.get("tasks"), list)
            or not all(described(step, "task_id", "agent_id", "instruction") for step in plan["tasks"])):
        raise UnreadablePlan
    return plan


class ActionStore(LifecycleStore):
    def __init__(self, path, registry=None, *, finalize_message=None,
                 deadline_enabled=False, deadline_clock=None,
                 deadline_wait_seconds=production_deadline.DEFAULT_WAIT_SECONDS, existing_only=False):
        super().__init__(path, registry, finalize_message=finalize_message,
                         deadline_enabled=deadline_enabled, deadline_clock=deadline_clock,
                         deadline_wait_seconds=deadline_wait_seconds, existing_only=existing_only)
        if not self.deadline_enabled:
            # Feature rollback cannot silently bypass the deadline of a job
            # already issued under A4.  The operator must keep the scanner
            # enabled until the previous jobs are terminal.
            with self.transaction() as db:
                active = db.execute("""SELECT 1 FROM collab_deadline_questions q
                    JOIN collab_lifecycle l ON l.job_id=q.job_id
                    WHERE (q.decision='pending' OR
                    (q.decision='expired' AND l.phase IN ('quiescing','final_ready','final_delivery')))
                    AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r WHERE r.source_job_id=q.job_id)
                    LIMIT 1""").fetchone()
                if active:
                    raise RuntimeError('Unfinished A4 deadline records require AGENT_A4_DEADLINE=1')

    def bind(self, job_id, conversation_id, *, entry_db=None):
        if not isinstance(conversation_id, str) or not conversation_id.strip():
            raise ValueError("conversation_id required")
        with self.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            self._job(db, job_id)
            prior = db.execute("SELECT conversation_id FROM collab_bindings WHERE job_id=?", (job_id,)).fetchone()
            if prior and prior[0] != conversation_id:
                raise ValueError("job already belongs to another conversation")
            db.execute("INSERT OR IGNORE INTO collab_bindings VALUES (?,?)", (job_id,conversation_id))

    def _authorize(self, db, job_id, conversation_id):
        binding = db.execute("SELECT conversation_id FROM collab_bindings WHERE job_id=?", (job_id,)).fetchone()
        if binding is None or binding[0] != conversation_id:
            raise ValueError("job does not belong to conversation")

    def operate(self, job_id, conversation_id, operation_id, action, content="", round_limit=None,
                *, question_generation=None, candidate_version=None):
        if not isinstance(operation_id, str) or not operation_id.strip() or len(operation_id) > 200:
            raise ValueError("operation_id required (max 200 chars)")
        if operation_id.startswith((correction.PREFIX, production_deadline.EXPIRY_OPERATION_PREFIX,
                                    recovery_closure.OPERATION_PREFIX, recovery_closure.ANSWER_PREFIX)):
            raise ValueError('Reserved system operation ID')
        if action in correction.CHOICES:
            if content != '' or round_limit is not None:
                raise ValueError('分工确认不接受附加内容。')
            return correction.choose(self, job_id, conversation_id, operation_id, action,
                                     question_generation, candidate_version)
        if candidate_version is not None:
            raise ValueError('unexpected candidate_version')
        if action not in {"answer", "append", "finalize", "stop", "set_limit"}:
            raise ValueError("unknown user action")
        if not isinstance(content, str) or len(content) > 20000:
            raise ValueError("invalid user content")
        if action in {"answer", "append"} and not content.strip():
            raise ValueError("nonempty answer/update required")
        if action == "set_limit" and (type(round_limit) is not int or not 2 <= round_limit <= 100):
            raise ValueError("round_limit must be integer 2..100")
        if action != "set_limit" and round_limit is not None:
            raise ValueError("round_limit only allowed for set_limit")
        if question_generation is not None:
            if self.deadline_enabled and action == 'answer':
                return self._deadline_answer(job_id, conversation_id, operation_id,
                                             content, question_generation)
            raise ValueError('Question generation not supported for this action')
        body = json.dumps(dict(action=action,content=content,round_limit=round_limit),sort_keys=True)
        with self.job_transaction(job_id, allow_abandoned=action == 'stop') as db:
            self._authorize(db, job_id, conversation_id)
            prior = db.execute("SELECT body FROM collab_operations WHERE job_id=? AND operation_id=?", (job_id,operation_id)).fetchone()
            if prior:
                if prior[0] != body:
                    raise ValueError("operation_id reused with different action")
                return False
            if action != 'stop':
                require_job_identity(db, job_id)
            # A quarantined job can finish explicit stop cleanup, never resume.
            job, life, plan = self._life(db, job_id, allow_stopped=action == 'stop')
            phase = life["phase"]
            if phase in {"completed", "failed", "interrupted", "quiescing"} and action != "stop":
                raise ValueError("task cannot accept this action in current phase")
            correction.actions(db, job_id, action, life, round_limit)
            if action in ('stop', 'finalize', 'append', 'answer'):
                from .review_results import expire
                expire(db, job_id)
            event = None
            if phase == 'waiting_user' and action in {'answer', 'append'}:
                _, active_scope = decode_questions(life['questions'])
                if (active_scope is not None and db.execute(
                        "SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved' LIMIT 1",
                        (job_id,)).fetchone()):
                    # Do not invalidate a reserved, possibly not-yet-admitted
                    # attempt or let its old approval survive a user update.
                    raise ValueError('Independent work is still active; wait for its original result or stop')
            if action == "answer":
                if phase not in {"waiting_user", "blocked"}:
                    raise ValueError("task is not waiting for user")
                # Historical question generations do not govern a later block.
                if (phase == 'waiting_user' and self.deadline_enabled
                        and production_deadline.question(db, job_id) is not None):
                    raise ValueError('A4 answer requires original question_generation')
                # Only the sole clarification placeholder bypasses plan review.
                require_review = any(t['task_id'] != '__clarify_entry__' for t in plan['tasks'])
                blocked_review = phase == 'blocked' and require_review
                needed = 2 if blocked_review or plan["owner_id"] != plan["final_responder_id"] else 1
                if life["used"] + needed > life["round_limit"]:
                    raise ValueError("insufficient continuation budget; finalize or raise limit")
                if require_review:
                    recovery_closure.record_answer_source(
                        db, job_id, operation_id, life['questions'],
                        blocked_reason=life['reason'] if blocked_review else None)
                db.execute("UPDATE collab_lifecycle SET phase='working',questions='[]',reason=? WHERE job_id=?",
                           (ANSWER_REVIEW_REQUIRED if require_review else '', job_id))
                event = "resume_owner"
            elif action == "append":
                if phase not in {"working", "waiting_user", "blocked"}:
                    raise ValueError("cannot update during delivery")
                if phase == 'waiting_user':
                    questions, scope = decode_questions(life['questions'])
                    if scope:
                        # New context invalidates the original positive scope.
                        db.execute('UPDATE collab_lifecycle SET questions=? WHERE job_id=?',
                                   (json.dumps(questions, ensure_ascii=False), job_id))
            elif action == "set_limit":
                if round_limit <= life["used"]:
                    raise ValueError("limit must leave delivery capacity")
                if (phase == 'working' and life['reason'] == ANSWER_REVIEW_REQUIRED
                        and round_limit == life['used'] + 1 < life['round_limit']
                        and not db.execute("""SELECT 1 FROM collab_calls WHERE job_id=?
                            AND role='owner' AND state='reserved'""", (job_id,)).fetchone()):
                    raise ValueError('limit must leave owner answer review and delivery capacity')
                db.execute("UPDATE collab_lifecycle SET round_limit=? WHERE job_id=?", (round_limit,job_id))
            elif action in {"stop", "finalize"}:
                if action == "finalize" and (phase not in {"working", "waiting_user", "blocked", "final_ready"} or life["used"] >= life["round_limit"]):
                    raise ValueError("cannot finalize in current phase/budget")
                db.execute("UPDATE collab_events SET state='cancelled' WHERE job_id=? AND state IN ('pending','claimed')", (job_id,))
                db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND state='reserved'", (job_id,))
                db.execute("UPDATE collab_tasks SET state='cancelled' WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,))
                if not job["stopped"] and phase not in {"completed", "failed", "interrupted", "stopped"}:
                    db.execute("UPDATE collab_lifecycle SET phase='quiescing',reason=? WHERE job_id=?", (content or action,job_id))
                if action == "stop" and phase != "completed":
                    db.execute("UPDATE collab_jobs SET stopped=1 WHERE job_id=?", (job_id,))
                cancel_job_runs(db, job_id)
                event = "cancel_then_stop" if action == "stop" else "cancel_then_finalize"
            if action in {"answer", "append"}:
                db.execute("INSERT INTO collab_user_updates VALUES (?,?,?)", (job_id,operation_id,content))
            db.execute("INSERT INTO collab_operations VALUES (?,?,?)", (job_id,operation_id,body))
            if event:
                db.execute("INSERT INTO collab_events(job_id,operation_id,kind) VALUES (?,?,?)", (job_id,operation_id,event))
            return True

    def confirm_deadline_publication(self, job_id, generation):
        """Capture a post-commit diagnostic; NEVER extend the Plan B deadline.

        Caller must invoke after the outer issuing transaction commits. The
        scanner may restore a lost observation, but issued_ms/deadline_ms are
        immutable and were already persisted in the original transaction.
        """
        if not self.deadline_enabled:
            return False
        observed_ms = self.deadline_clock()
        try:
            with self.job_transaction(job_id) as db:
                return production_deadline.observe_publication(db, job_id, generation, observed_ms)
        except (sqlite3.Error, OSError, RuntimeError):
            # The issue already committed; do not replay the Agent result.
            # Scanner may restore diagnostic evidence, never the deadline.
            logging.exception('A4 post-commit publication upper bound not persisted; scanner will retry')
            return False

    def accept_result(self, job_id, call_id, text, payload=None, **kwargs):
        # The base method commits its issuing transaction before returning.
        result = super().accept_result(job_id, call_id, text, payload, **kwargs)
        if (self.deadline_enabled and result.disposition == 'accepted'
                and isinstance(payload, dict) and payload.get('status') == 'waiting_user'):
            self.confirm_deadline_publication(job_id, call_id)
        return result

    def _deadline_answer(self, job_id, conversation_id, operation_id, content, generation):
        """Persist the actual answer BEFORE observing whether its commit was on time.

        Expired answers are retained on the original job but never resurrect it.
        A retransmission uses the same operation ID and never creates an extra
        owner continuation or task release.
        """
        if not isinstance(generation, str) or not generation:
            raise ValueError('A4 answer requires original question_generation')
        body = json.dumps(dict(action='answer', content=content, round_limit=None,
                               question_generation=generation), sort_keys=True)
        created = False
        with self.job_transaction(job_id) as db:
            self._authorize(db, job_id, conversation_id)
            record = correction.read(db, job_id)
            if record and generation == record['generation']:
                raise ValueError('请使用分工卡上的确认或拒绝按钮。')
            q = production_deadline.question(db, job_id, generation)
            if q is None or q['conversation_id'] != conversation_id:
                raise ValueError('Unknown question in this conversation')
            prior = db.execute('SELECT body FROM collab_operations WHERE job_id=? AND operation_id=?',
                               (job_id, operation_id)).fetchone()
            if prior is not None:
                if prior['body'] != body:
                    raise ValueError('Operation ID reused with different action')
            else:
                # Do not turn an interrupted or manually stopped collaboration
                # into a source of new authorization.
                job = self._job(db, job_id)
                if job['stopped'] and q['decision'] != 'expired':
                    raise ValueError('Stopped job cannot accept a new answer')
                created = production_deadline.record_receipt(
                    db, job_id, generation, operation_id, content, self.deadline_clock())
                db.execute('INSERT INTO collab_operations VALUES (?,?,?)', (job_id, operation_id, body))
                # Older A4 receipts stay auditable without changing a frozen proposal or approved inputs.
                if not record:
                    db.execute('INSERT INTO collab_user_updates VALUES (?,?,?)', (job_id, operation_id, content))
        # This observation is performed only after SQLite commits the receipt.
        # Failure between transactions leaves a durable unproven receipt; the
        # deadline scanner will not invent evidence of an on-time submission.
        with self.job_transaction(job_id) as db:
            production_deadline.observe_receipt(db, job_id, operation_id, self.deadline_clock())
            decision = production_deadline.arbitrate(db, job_id, self.deadline_clock(), store=self)
        return bool(created or decision in {'answered', 'expired'})

    def process_deadline(self, job_id):
        if not self.deadline_enabled:
            return None
        probe = correction.approval_probe(self, job_id)
        with self.job_transaction(job_id) as db:
            return production_deadline.arbitrate(db, job_id, self.deadline_clock(), store=self,
                                                 approval_probe=probe)

    def due_deadline_jobs(self):
        if not self.deadline_enabled:
            return []
        with self.transaction() as db:
            now_ms = self.deadline_clock()
            correction.note_deadlines(db, now_ms)
            return production_deadline.awaiting(db, now_ms)

    def presentation_clock(self):
        with self.transaction() as db:
            now_ms = self.deadline_clock()
            if self.deadline_enabled:
                correction.note_deadlines(db, now_ms)
            return now_ms

    def deadline_resume_final_ready(self, job_id):
        with self.transaction() as db:
            return db.execute("""SELECT 1 FROM collab_deadline_final f
                JOIN collab_lifecycle l ON l.job_id=f.job_id
                WHERE f.job_id=? AND l.phase='final_ready' AND NOT EXISTS
                (SELECT 1 FROM collab_calls c WHERE c.job_id=f.job_id
                 AND c.role='final' AND c.state='reserved')""",
                (job_id,)).fetchone() is not None

    def deadline_cancellation_pending(self, job_id):
        with self.transaction() as db:
            return db.execute("""SELECT 1 FROM collab_events WHERE job_id=?
                AND operation_id LIKE '__a4_expire__:%' AND state='pending' LIMIT 1""",
                (job_id,)).fetchone() is not None

    def finish_expired_without_budget(self, job_id):
        """A deterministic last resort: never claim an unaffordable model call."""
        with self.job_transaction(job_id) as db:
            text = production_deadline.no_budget_text(db, job_id)
            if text is None:
                return False
            row = db.execute('SELECT phase,used,round_limit FROM collab_lifecycle WHERE job_id=?',
                             (job_id,)).fetchone()
            if row['phase'] != 'final_ready' or row['used'] < row['round_limit']:
                return False
            db.execute("UPDATE collab_lifecycle SET phase='completed',final_text=? WHERE job_id=?",
                       (text,job_id))
            return True

    def view(self, job_id, conversation_id):
        return self._view(job_id, conversation_id, for_display=False)

    def view_for_display(self, job_id, conversation_id):
        return self._view(job_id, conversation_id, for_display=True)

    def _view(self, job_id, conversation_id, *, for_display):
        with self.transaction() as db:
            self._authorize(db, job_id, conversation_id)
            if for_display:
                # Decode only after checking the binding. Keep storage and authorization
                # errors distinct from a single unreadable plan in the room list.
                job = db.execute("""SELECT request, stopped, CAST(plan AS BLOB) AS plan
                                   FROM collab_jobs WHERE job_id=?""", (job_id,)).fetchone()
                if job is None:
                    raise ValueError("unknown job")
                plan = _display_plan(job["plan"])
            else:
                job = self._job(db, job_id)
                plan = json.loads(job["plan"])
            life = db.execute("""SELECT job_id,phase,round_limit,used,questions,final_text,
                                 CAST(reason AS BLOB) AS reason FROM collab_lifecycle WHERE job_id=?""",
                              (job_id,)).fetchone()
            if life is None:
                raise ValueError("lifecycle not initialized")
            state = dict(life)
            # Keep a damaged reason local to this view without replacing the stored decision.
            try:
                state["reason"] = state["reason"].decode("utf-8")
            except UnicodeDecodeError:
                state["reason"] = correction.UNVERIFIED
            if job["stopped"]:
                state["phase"] = "stopped"
            result = dict(state=state,
                        request=job["request"], plan=plan,
                        updates=[dict(r) for r in db.execute("SELECT operation_id,content FROM collab_user_updates WHERE job_id=? ORDER BY rowid", (job_id,))],
                        events=[dict(r) for r in db.execute("SELECT operation_id,kind,state FROM collab_events WHERE job_id=? ORDER BY rowid", (job_id,))])
            if self.deadline_enabled:
                result['deadline'] = production_deadline.view(db, job_id)
            from workbench.execution.admission_retry import summary
            result['retry_summary'] = summary(db, job_id)
            from workbench.execution.recovery import revoked
            result['management_closed'] = revoked(db, job_id=job_id)
            if result['state']['phase'] == 'failed':
                result['cleanup_pending'] = (
                    not collaboration_runs_released(db, job_id)
                    or db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved' LIMIT 1",
                                  (job_id,)).fetchone() is not None
                    or any(event['kind'].startswith('cancel_then_') and event['state'] in {'pending', 'claimed'}
                           for event in result['events']))
            correction.present(self, db, job_id, result)
            from . import project_specs
            project_specs.present(db, job_id, result, for_display=for_display)
            return result

    def delivery_material(self, job_id):
        material = super().delivery_material(job_id)
        with self.transaction() as db:
            material["user_updates"] = [dict(r) for r in db.execute(
                "SELECT operation_id,content FROM collab_user_updates WHERE job_id=? ORDER BY rowid", (job_id,))]
        return material

    def confirm_quiescent(self, job_id, operation_id):
        """Internal only: invoke after transport confirms no process can write further.

        This is not an HTTP user action. It does not kill processes itself.
        """
        with self.transaction() as db:
            from workbench.execution.recovery import require_job_open
            require_job_open(db, job_id)
            job = self._job(db, job_id)
            event = db.execute("SELECT * FROM collab_events WHERE job_id=? AND operation_id=?", (job_id,operation_id)).fetchone()
            if event is None or event["kind"] not in {"cancel_then_stop", "cancel_then_finalize"}:
                raise ValueError("unknown cancellation event")
            if event["state"] in {"done", "cancelled"}:
                return False
            db.execute("UPDATE collab_events SET state='done' WHERE job_id=? AND operation_id=?", (job_id,operation_id))
            if job["stopped"] or not db.execute("SELECT 1 FROM collab_job_identity WHERE job_id=? AND semantic_version=1", (job_id,)).fetchone():
                return True  # Legacy cancellation may clean up; it cannot resume delivery.
            db.execute("UPDATE collab_lifecycle SET phase='final_ready' WHERE job_id=? AND phase='quiescing'", (job_id,))
            return True
