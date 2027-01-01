"""Stage 4 durable invocation budget and delivery state (no implicit CLI calls)."""

import json
import uuid
from contextlib import closing
import sqlite3
from contextlib import nullcontext
from dataclasses import dataclass

from workbench.collaboration.attempt_identity import (
    attempt_for_call, canonical, continuation_key, current_attempt, material_snapshot,
    record_evidence, record_receipt_check, require_job_identity, settle_task)
from workbench.collaboration.collaboration_batches import BatchStore
from workbench.execution.stop_start_arbitration import collaboration_runs_released
from workbench.execution.preflight_evidence import record_u2_reception
from workbench.collaboration.collaboration_protocol import MISSING_PLAN, normalize_owner_plan, validate_payload
from workbench.collaboration import correction, production_deadline, recovery_closure, task_files
from workbench.collaboration import interrupted_receipts, review_results
from workbench.execution.recovery import require_job_open
from workbench.collaboration.waiting_scope import (
    ANSWER_REVIEW_REQUIRED, encode_questions, permitted, validate_independent_ids)


class OwnerReviewRequired(ValueError):
    """A user answer superseded work selected before the reservation."""


@dataclass(frozen=True)
class ReceptionResult:
    disposition: str
    reason: str = ''

    def __bool__(self):
        return self.disposition == 'accepted'


class LifecycleStore(BatchStore):
    def __init__(self, path, registry=None, *, finalize_message=None,
                 deadline_enabled=False, deadline_clock=None,
                 deadline_wait_seconds=production_deadline.DEFAULT_WAIT_SECONDS, existing_only=False):
        self.deadline_wait_seconds = production_deadline.validate_wait_seconds(deadline_wait_seconds)
        super().__init__(path, registry, existing_only=existing_only)
        self.finalize_message = finalize_message
        self.before_reserve = None
        self.correction_enabled = False
        self.correction_resume = ()
        self.correction_guard = self.approved_work = None
        self.deadline_enabled = deadline_enabled
        self.deadline_clock = deadline_clock or production_deadline.utc_ms

    def finalize(self, db, *, message_id, job_id, call_id, disposition, reason=''):
        if message_id is not None:
            if self.finalize_message is None:
                raise RuntimeError('Message finalizer required')
            return self.finalize_message(db, message_id=message_id, job_id=job_id,
                                  call_id=call_id, disposition=disposition, reason=reason)

    def initialize(self, job_id, *, round_limit=20, entry_rounds=1, entry_db=None):
        if type(round_limit) is not int or round_limit < 2 or type(entry_rounds) is not int or not 0 <= entry_rounds < round_limit:
            raise ValueError("invalid round budget")
        with self.registration_write(entry_db) as db:
            require_job_open(db, job_id)
            self._job(db, job_id)
            db.execute("INSERT OR IGNORE INTO collab_lifecycle(job_id,round_limit,used) VALUES (?,?,?)",
                       (job_id, round_limit, entry_rounds))

    def _life(self, db, job_id, *, allow_stopped=False):
        job = self._job(db, job_id)
        life = db.execute("SELECT * FROM collab_lifecycle WHERE job_id=?", (job_id,)).fetchone()
        if life is None:
            raise ValueError("lifecycle not initialized")
        if job["stopped"] and not allow_stopped:
            raise ValueError("job stopped")
        return job, life, json.loads(job["plan"])

    def reserve(self, job_id, calls):
        """Atomically budget a batch before transport starts; attempts always cost a round.

        calls: [(call_id, agent_id, role)], role owner/collaborator/final.
        One owner continuation is reserved in capacity calculations, not charged
        until actually requested. Final delivery always retains one slot.
        """
        if not calls or any(not isinstance(c, (list, tuple)) or len(c) != 3 for c in calls):
            raise ValueError("nonempty calls required")
        if any(not isinstance(v, str) or not v.strip() for c in calls for v in c) or len({c[0] for c in calls}) != len(calls):
            raise ValueError("invalid/duplicate call IDs")
        with self.job_transaction(job_id) as db:
            return self._reserve(db, job_id, calls)

    def clarification_source(self, db, job_id):
        """Verify system provenance from the original unmodified entry text."""
        from workbench.collaboration.collaboration_entry import parse_entry_response
        job = self._job(db, job_id)
        plan = json.loads(job["plan"])
        tasks = list(db.execute("SELECT * FROM collab_tasks WHERE job_id=?", (job_id,)))
        entry = db.execute("SELECT text,agent_id FROM collab_calls WHERE job_id=? AND call_id='entry' AND role='entry'", (job_id,)).fetchone()
        if not entry or len(tasks) != 1 or len(plan["tasks"]) != 1:
            return False
        try:
            _, original = parse_entry_response(entry["text"])
        except (ValueError, TypeError):
            return False
        expected = dict(task_id="__clarify_entry__",agent_id=entry["agent_id"],instruction="等待澄清后重新理解分工",depends_on=[])
        task = tasks[0]
        return (original["status"] in {"waiting_user", "blocked"} and "plan" not in original
                and plan["owner_id"] == entry["agent_id"] and plan["tasks"] == [expected]
                and task["task_id"] == expected["task_id"] and task["agent_id"] == expected["agent_id"]
                and task["instruction"] == expected["instruction"] and json.loads(task["deps"]) == []
                and task["state"] == "pending" and task["batch_id"] is None
                and not db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND role='collaborator'", (job_id,)).fetchone()
                and not db.execute("SELECT 1 FROM collab_batches WHERE job_id=?", (job_id,)).fetchone())

    def reserve_attempt(self, job_id, call_id, agent_id, role, instruction, *,
                        task_id=None, continuation_kind='owner'):
        'Claim attempt 1, its budget and frozen prompt context atomically.'
        if (role not in {'collaborator', 'owner', 'final'} or
                any(not isinstance(v, str) or not v.strip() for v in (call_id, agent_id, instruction))):
            raise ValueError('Valid production call, agent, role and instruction required')
        if continuation_kind not in {'owner', 'clarify'}:
            raise ValueError('Invalid continuation kind')
        with self.job_transaction(job_id) as db:
            require_job_identity(db, job_id)
            _, life, plan = self._life(db, job_id)
            if self.deadline_enabled and life['phase'] == 'waiting_user':
                deadline = production_deadline.question(db, job_id)
                if (deadline is not None and deadline['decision'] == 'pending'
                        and self.deadline_clock() >= deadline['deadline_ms']):
                    raise ValueError('A4 deadline reached; wait for expiration arbitration')
            binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job_id,)).fetchone()
            if binding is None:
                raise ValueError('Production attempt requires conversation binding')
            material = material_snapshot(db, job_id)
            if continuation_kind == 'clarify' and (role != 'owner' or not self.clarification_source(db, job_id)):
                raise ValueError('Unverified clarification placeholder at reservation')
            if role == 'collaborator':
                if not isinstance(task_id, str) or not task_id.strip():
                    raise ValueError('Original task_id required for collaborator attempt')
                task = db.execute('SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?', (job_id, task_id)).fetchone()
                if task is None or task['agent_id'] != agent_id or task['instruction'] != instruction:
                    raise ValueError('Original task identity/instruction mismatch')
                key = canonical(['task', task_id])
            else:
                if task_id is not None:
                    raise ValueError('Role continuation cannot impersonate a plan task')
                key = canonical(['final']) if role == 'final' else continuation_key(db, job_id, continuation_kind, material)
            prior = db.execute('''SELECT * FROM collab_attempts
                WHERE job_id=? AND logical_task_key=? AND target_attempt=1''', (job_id, key)).fetchone()
            if prior is not None:
                if any(prior[k] != v for k,v in dict(agent_id=agent_id, role=role,
                        conversation_id=binding[0], original_task_id=task_id, instruction=instruction,
                        semantic_version=1).items()):
                    raise ValueError('Attempt identity reused with different request')
                call = db.execute('SELECT * FROM collab_calls WHERE job_id=? AND call_id=?',
                                  (job_id, prior['call_id'])).fetchone()
                if (call is None or call['agent_id'] != agent_id or call['role'] != role
                        or not current_attempt(db, prior)):
                    raise ValueError('Original attempt call is missing, conflicting or obsolete; no repair or replay')
                return dict(created=False, attempt=dict(prior), call=dict(call), material=material)
            if role == 'collaborator':
                if life['phase'] != 'working' and not permitted(db, job_id, task_id):
                    raise ValueError('Waiting question does not permit this task')
                auth = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
                allowed = agent_id == plan['owner_id'] or (auth and agent_id in json.loads(auth[0]))
                done = {r[0] for r in db.execute("SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
                if not allowed or task['state'] != 'pending' or not set(json.loads(task['deps'])) <= done:
                    raise ValueError('Task not authorized, pending, or dependency-ready')
            elif role == 'owner' and life['used'] + 1 >= life['round_limit']:
                raise ValueError('insufficient budget; retain final delivery capacity')
            if not self._reserve(db, job_id, [(call_id, agent_id, role)],
                                 waiting_task_id=task_id if role == 'collaborator' else None):
                raise ValueError('Existing call has no original attempt association; no guessed repair')
            db.execute('''INSERT INTO collab_attempts
                (job_id,logical_task_key,target_attempt,call_id,original_task_id,role,
                 agent_id,conversation_id,instruction,semantic_version)
                VALUES (?,?,1,?,?,?,?,?,?,1)''',
                (job_id, key, call_id, task_id, role, agent_id, binding[0], instruction))
            if role == 'collaborator':
                db.execute("UPDATE collab_tasks SET state='running' WHERE job_id=? AND task_id=?", (job_id, task_id))
            return dict(created=True, attempt=dict(attempt_for_call(db, job_id, call_id)),
                        call=dict(db.execute('SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id, call_id)).fetchone()),
                        material=material_snapshot(db, job_id))

    def reserve_ready_group(self, job_id, task_ids):
        """One production transaction: two distinct Agents, original attempt 1.

        No transport runs here. Admission is rechecked independently of the
        scheduler's stale view; budget failure cannot reserve a partial group.
        """
        if len(task_ids) != 2 or len(set(task_ids)) != 2:
            raise ValueError('Exactly two distinct ready tasks required')
        with self.job_transaction(job_id) as db:
            require_job_identity(db, job_id)
            _, life, plan = self._life(db, job_id)
            if life['phase'] != 'working':
                raise ValueError('Parallel work requires working phase')
            binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job_id,)).fetchone()
            if binding is None:
                raise ValueError('Production conversation binding required')
            auth = db.execute('SELECT targets FROM collab_authorizations WHERE job_id=?', (job_id,)).fetchone()
            targets = set(json.loads(auth[0])) if auth else set()
            done = {r[0] for r in db.execute("SELECT task_id FROM collab_tasks WHERE job_id=? AND state='completed'", (job_id,))}
            tasks, agents = [], set()
            for task_id in task_ids:
                task = db.execute('SELECT * FROM collab_tasks WHERE job_id=? AND task_id=?', (job_id, task_id)).fetchone()
                if (task is None or task['state'] != 'pending' or task['agent_id'] in agents
                        or task['agent_id'] not in {'codex', 'grok'}
                        or not set(json.loads(task['deps'])) <= done
                        or (task['agent_id'] != plan['owner_id'] and task['agent_id'] not in targets)
                        or db.execute('SELECT 1 FROM collab_attempts WHERE job_id=? AND logical_task_key=?',
                                      (job_id, canonical(['task', task_id]))).fetchone()):
                    raise ValueError('Parallel task is unauthorized, dependent, active, unsupported or already attempted')
                agents.add(task['agent_id'])
                tasks.append(task)
            calls = [(uuid.uuid4().hex, task['agent_id'], 'collaborator') for task in tasks]
            self._reserve(db, job_id, calls)
            for task, (call_id, agent_id, role) in zip(tasks, calls):
                db.execute('''INSERT INTO collab_attempts
                    (job_id,logical_task_key,target_attempt,call_id,original_task_id,role,
                     agent_id,conversation_id,instruction,semantic_version)
                    VALUES (?,?,1,?,?,?,?,?,?,1)''',
                    (job_id, canonical(['task', task['task_id']]), call_id, task['task_id'],
                     role, agent_id, binding[0], task['instruction']))
                db.execute("UPDATE collab_tasks SET state='running' WHERE job_id=? AND task_id=?", (job_id, task['task_id']))
            material = material_snapshot(db, job_id)
            return [dict(created=True, attempt=dict(attempt_for_call(db, job_id, call_id)),
                         call=dict(db.execute('SELECT * FROM collab_calls WHERE job_id=? AND call_id=?',
                                              (job_id, call_id)).fetchone()), material=material)
                    for call_id, _, _ in calls]

    def _reserve(self, db, job_id, calls, *, waiting_task_id=None):
        require_job_identity(db, job_id)
        job, life, plan = self._life(db, job_id)
        existing = [db.execute("SELECT agent_id,role FROM collab_calls WHERE job_id=? AND call_id=?", (job_id,c[0])).fetchone() for c in calls]
        if any(existing):
            if not all(existing) or any(tuple(row) != tuple(c[1:]) for row,c in zip(existing,calls)):
                raise ValueError("call ID reused with different request")
            return False
        roles = {c[2] for c in calls}
        if not roles <= {"owner", "collaborator", "final"}:
            raise ValueError("invalid call role")
        if "collaborator" in roles and life['reason'] == ANSWER_REVIEW_REQUIRED:
            raise OwnerReviewRequired('Task dispatch requires owner answer review')
        if "owner" in roles and len(calls) != 1:
            raise ValueError("owner continuation must wait for the whole batch; use collaborator role for owner task work")
        for _, agent_id, role in calls:
            self.registry.require(agent_id)
            if role in {"owner", "final"} and agent_id != plan["owner_id" if role == "owner" else "final_responder_id"]:
                raise ValueError("call identity conflicts with plan")
        if db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone():
            raise ValueError("previous calls still active")
        if not collaboration_runs_released(db, job_id):
            raise ValueError("previous executions have not released their domains")
        if self.deadline_enabled and life['phase'] == 'waiting_user':
            deadline = production_deadline.question(db, job_id)
            if (deadline is not None and deadline['decision'] == 'pending'
                    and self.deadline_clock() >= deadline['deadline_ms']):
                raise ValueError('A4 deadline reached; new dispatch forbidden')
        scoped_wait = (life['phase'] == 'waiting_user' and roles == {'collaborator'}
                       and len(calls) == 1 and waiting_task_id is not None
                       and permitted(db, job_id, waiting_task_id))
        if roles == {"final"}:
            if len(calls) != 1 or life["phase"] != "final_ready":
                raise ValueError("final delivery not ready")
            spare = 0
        else:
            if "final" in roles or (life["phase"] != "working" and not scoped_wait) or sum(c[2] == "owner" for c in calls) > 1:
                raise ValueError("invalid phase or owner count")
            spare = 2 if "collaborator" in roles else (0 if plan["owner_id"] == plan["final_responder_id"] else 1)
        if life["used"] + len(calls) + spare > life["round_limit"]:
            raise ValueError("insufficient budget; enter final delivery using existing material")
        # Shared by serial, parallel, clarification, final and retry claims.
        # Admission may have changed while waiting for the job transaction.
        if self.before_reserve is not None:
            self.before_reserve()
        db.executemany("INSERT INTO collab_calls(job_id,call_id,agent_id,role) VALUES (?,?,?,?)",
                       [(job_id,*c) for c in calls])
        db.execute("UPDATE collab_lifecycle SET used=used+?,phase=? WHERE job_id=?",
                   (len(calls), "waiting_user" if scoped_wait else "final_delivery" if "final" in roles else "working", job_id))
        return True

    def accept(self, job_id, call_id, text, payload=None, *, invitation_ids=(), error=None, expected_updates=None):
        return bool(self.accept_result(job_id, call_id, text, payload,
                    invitation_ids=invitation_ids, error=error, expected_updates=expected_updates))

    def accept_result(self, job_id, call_id, text, payload=None, *, invitation_ids=(),
                      error=None, expected_updates=None, message_id=None, failure_stage='protocol', isolated=False,
                      receipt_trace=None, receipt_authority=None, review_claim=None):
        """Accept a transport outcome once. Invalid protocols fail, never complete."""
        if not isinstance(text, str):
            raise ValueError("result text required")
        if failure_stage not in {'protocol', 'transport', 'files'}:
            raise ValueError('Invalid failure evidence stage')
        if failure_stage == 'files' and error != correction.WORKER_FILES:
            raise ValueError('Missing file evidence must be a rejection')
        if receipt_authority and review_claim:
            raise ValueError('Conflicting result sources')
        authority = review_claim.authority if review_claim else receipt_authority
        guard = authority.hold() if authority else nullcontext()
        with guard as held, self.job_transaction(job_id) as db:
            from workbench.execution.recovery import require_job_open
            require_job_open(db, job_id)
            job = self._job(db, job_id)
            attempt = attempt_for_call(db, job_id, call_id)
            if attempt is not None and message_id is not None and attempt['message_id'] != message_id:
                raise ValueError('Reception attempt/message mismatch')
            if attempt is not None and not current_attempt(db, attempt):
                return ReceptionResult('rejected', 'Older attempt result ignored')
            def result(disposition, reason=''):
                if disposition == 'cancelled':
                    if attempt and attempt['role'] == 'owner':
                        review_results.expire(db, job_id)
                    settle_task(db, job_id, call_id, 'cancelled', reason)
                if disposition == 'accepted' and authority:
                    # Only the host file note was staged. Publish the answer atomically.
                    db.execute("""UPDATE workbench_messages SET content=content || ?
                               WHERE id=? AND status='pending'""", (text, message_id))
                self.finalize(db, message_id=message_id, job_id=job_id,
                              call_id=call_id, disposition=disposition, reason=reason)
                if disposition != 'duplicate':
                    pending = disposition == 'accepted' and review_claim and review_claim.kind == 'candidate'
                    record_evidence(db, job_id, call_id,
                        stage=failure_stage if disposition == 'rejected' else 'reception',
                        source='collaboration_lifecycle',
                        classification=(failure_stage + '_failed' if disposition == 'rejected' else
                                        'pending_review' if pending else disposition),
                        reason=reason)
                    if disposition == 'rejected':
                        # A parsed reply can still fail transaction-only checks,
                        # including replacement or repetition of existing work.
                        if receipt_trace is not None and payload is not None:
                            receipt_trace.setdefault('gate', 'lifecycle')
                        record_receipt_check(db, job_id, call_id, receipt_trace)
                    if disposition in {'rejected', 'cancelled'}:
                        record_u2_reception(db, job_id, call_id)
                return ReceptionResult(disposition, reason)
            if job['stopped']:
                return result('cancelled', 'Invocation cancelled')
            _, life, plan = self._life(db, job_id)
            call = db.execute("SELECT * FROM collab_calls WHERE job_id=? AND call_id=?", (job_id,call_id)).fetchone()
            if call is None:
                raise ValueError("unknown call")
            message_state = self.finalize(db, message_id=message_id, job_id=job_id,
                                          call_id=call_id, disposition='inspect')
            if message_state == 'cancelled':
                db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND call_id=? AND state='reserved'",
                           (job_id,call_id))
                return result('cancelled', 'Message cancelled before reception')
            if call['state'] == 'cancelled' or life['phase'] in {'quiescing', 'stopped'}:
                return result('cancelled', 'Invocation cancelled')
            if call["state"] != "reserved":
                same = call['text'] == text
                if not same:
                    # Reject the conflicting submission without rewriting the
                    # previously established call/message/lifecycle outcome.
                    return ReceptionResult('rejected', 'Conflicting late result ignored')
                return result('duplicate')
            require_job_identity(db, job_id)
            record = correction.read(db, job_id)
            repair = record and call_id == record['generation']
            if expected_updates is not None:
                updates = db.execute("SELECT count(*) FROM collab_user_updates WHERE job_id=?", (job_id,)).fetchone()[0]
                if updates != expected_updates:
                    db.execute("UPDATE collab_calls SET state='completed',text=? WHERE job_id=? AND call_id=?",
                               ('' if authority else text, job_id, call_id))
                    return result('superseded', 'User update superseded this reply')
            if authority and not (held and authority.permits(db, attempt)):
                failure_stage = 'authority'
                error = correction.AUTHORITY_CHANGED[call['role']]
                receipt_trace.setdefault('gate', 'authority_changed')
            try:
                if review_claim and failure_stage == 'protocol' and message_state == 'pending':
                    if (review_claim.kind == 'candidate' and error == correction.WORKER_BLOCK
                            and text == review_results.WAIT and not record and payload is None):
                        review_results.stage(db, attempt, life, plan, review_claim)
                        return result('accepted')
                if error is not None:
                    raise ValueError(str(error))
                if review_claim:
                    review_results.check(db, attempt, life, review_claim, message_state)
                validated = validate_payload(payload, registry=self.registry, invitation_ids=invitation_ids,
                                             review_ids=review_claim.ids if review_claim else (),
                                             role=call["role"], phase="final_delivery" if call["role"] == "final" else "collaboration")
                amended = (normalize_owner_plan(validated.get("plan", MISSING_PLAN), plan,
                                               status=validated["status"], registry=self.registry)
                           if call["role"] == "owner" else validated.get("plan", plan))
                if amended != plan:
                    if call["role"] != "owner" or life["phase"] != "working":
                        raise ValueError("only working owner may amend plan")
                    if any(amended[k] != plan[k] for k in ("owner_id", "final_responder_id")):
                        raise ValueError("cannot change roles")
                    old_tasks = {t["task_id"]: t for t in plan["tasks"]}
                    new_tasks = {t["task_id"]: t for t in amended["tasks"]}
                    if any(new_tasks.get(k) != v for k, v in old_tasks.items()):
                        raise ValueError("existing task definitions must not change")
                    # A rejected reply can follow a successful file operation. A new
                    # task ID cannot establish that running it again is safe.
                    if new_tasks.keys() - old_tasks.keys():
                        from .project_specs import managed_job
                        failed = db.execute("""SELECT 1 FROM collab_tasks WHERE job_id=?
                            AND state IN ('failed','cancelled','review') AND task_id!='__clarify_entry__'
                            LIMIT 1""", (job_id,)).fetchone()
                        if managed_job(db, job_id):
                            if failed:
                                raise ValueError(correction.REPLACEMENT_BLOCKED)
                            # IDs identify attempts, not new work. Compare additions
                            # in this same transaction, including sibling additions.
                            added = (new_tasks[k] for k in new_tasks.keys() - old_tasks.keys())
                            if task_files.duplicate_work(added, old_tasks.values()):
                                raise ValueError(correction.REPEATED_TASK)
                # A waiting decision may append work, but its independent scope
                # can only cover tasks persisted BEFORE this owner reply.
                validate_independent_ids(validated, plan=plan, db=db, job_id=job_id)
                closing_ids = recovery_closure.validate_decision(
                    db, job_id, call, validated, life, plan, amended, expected_updates)
                if repair:
                    correction.receive(self, db, job_id, record, attempt, text, validated,
                                       invitation_ids, amended, isolated)
                elif record and record['status'] in correction.APPLIED:
                    if not isolated or validated['status'] != 'completed' or amended != plan or closing_ids or invitation_ids:
                        raise ValueError(correction.FAILED)
                elif any(not any(t["agent_id"] == target for t in amended["tasks"]) for target in invitation_ids):
                    if (record or amended != plan or list(invitation_ids) != [correction.REVIEWER]
                            or not correction.reserve(self, db, job_id, attempt, text, validated, isolated)):
                        raise ValueError(correction.MISSING)
                    result('rejected', correction.MISSING)
                    return ReceptionResult('correcting')
                if review_claim and review_claim.kind == 'owner':
                    db.execute('SAVEPOINT accept_review')
                    try:
                        review_results.apply_decision(db, attempt, plan, review_claim, validated)
                        if len(validated.get('reviewed_task_ids', ())) != len(review_claim.ids):
                            text = review_results.accepted_only(db, job_id)
                            validated['handoff'] = dict.fromkeys(validated['handoff'], '无')
                            validated['handoff']['response_or_changes'] = text
                    except (ValueError, TypeError, KeyError) as exc:
                        db.execute('ROLLBACK TO accept_review')
                        raise ValueError(review_results.INVALID) from exc
                    finally:
                        db.execute('RELEASE accept_review')
                elif call['role'] in ('owner', 'final'):
                    review_results.expire(db, job_id)
            except (ValueError, TypeError) as exc:
                if repair:
                    record['failure_kind'] = ('transport' if failure_stage == 'transport'
                                              else 'format' if error else 'unsafe_plan')
                    correction.save(db, job_id, record, 'failed')
                    exc = ValueError(correction.FAILED)
                failure_text = str(exc) if authority else text
                db.execute("UPDATE collab_calls SET state='failed',text=? WHERE job_id=? AND call_id=?", (failure_text,job_id,call_id))
                settle_task(db, job_id, call_id, 'failed', failure_text)
                if (failure_stage == 'authority' or call["role"] != "collaborator"
                        or (record and record['status'] in correction.APPLIED)):
                    review_results.expire(db, job_id)
                    db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=?", (str(exc),job_id))
                return result('rejected', str(exc))
            if repair:
                return result('accepted')
            if amended != plan:
                old_ids = {t["task_id"] for t in plan["tasks"]}
                db.executemany("INSERT INTO collab_tasks(job_id,task_id,agent_id,instruction,deps) VALUES (?,?,?,?,?)",
                               [(job_id,t["task_id"],t["agent_id"],t["instruction"],json.dumps(t["depends_on"]))
                                for t in amended["tasks"] if t["task_id"] not in old_ids])
                db.execute("UPDATE collab_jobs SET plan=? WHERE job_id=?", (json.dumps(amended,sort_keys=True,ensure_ascii=False),job_id))
                plan = amended
            if call["role"] == "owner" and validated["status"] == "request_collaboration":
                db.execute("INSERT OR REPLACE INTO collab_authorizations VALUES (?,?)", (job_id,json.dumps(list(invitation_ids))))
            db.execute("UPDATE collab_calls SET state='completed',text=?,payload=? WHERE job_id=? AND call_id=?",
                       (text,json.dumps(validated,ensure_ascii=False),job_id,call_id))
            status = validated["status"]
            recovery_closure.apply_decision(db, job_id, call_id, closing_ids)
            if call["role"] == "collaborator":
                # The original task and its call settle together; a restart cannot
                # observe a completed call with a still-dispatchable task.
                settle_task(db, job_id, call_id, 'completed' if status == 'completed' else 'failed',
                            json.dumps(validated, ensure_ascii=False))
                return result('accepted')
            if call['role'] == 'owner' and life['reason'] == ANSWER_REVIEW_REQUIRED:
                # The review marker is consumed by the accepted owner decision,
                # not by one particular status. A completed decision still closes.
                db.execute("UPDATE collab_lifecycle SET reason='' WHERE job_id=?", (job_id,))
            if call["role"] == "final":
                partial = recovery_closure.summary(db, job_id)
                db.execute("UPDATE collab_lifecycle SET phase='completed',final_text=? WHERE job_id=?",
                           ((partial + '\n\n' if partial else '') + text,job_id))
            elif status in {"waiting_user", "blocked"}:
                encoded_questions = encode_questions(validated, call_id)
                db.execute("UPDATE collab_lifecycle SET phase=?,questions=?,reason=? WHERE job_id=?",
                           (status, encoded_questions, validated.get("blocked_reason", ""), job_id))
                if self.deadline_enabled and status == 'waiting_user':
                    production_deadline.publish(db, job_id, call_id, encoded_questions,
                                                self.deadline_clock(), wait_seconds=self.deadline_wait_seconds)
            elif status == "completed" or closing_ids:
                active = db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,)).fetchone()
                active = active or db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone()
                if active:
                    if status == 'completed':
                        db.execute("UPDATE collab_lifecycle SET phase='blocked',reason='unfinished planned tasks' WHERE job_id=?", (job_id,))
                else:
                    same = (plan["owner_id"] == plan["final_responder_id"]
                            and not recovery_closure.decisions(db, job_id))
                    db.execute("UPDATE collab_lifecycle SET phase=?,final_text=? WHERE job_id=?",
                               ("completed" if same else "final_ready",text if same else "",job_id))
            return result('accepted')

    def finish_partial_without_agent(self, job_id):
        """Honest system-only fallback; never fabricate, refund or replay a final attempt."""
        with self.job_transaction(job_id) as db:
            job, life, _ = self._life(db, job_id, allow_stopped=True)
            if job['stopped'] or not recovery_closure.decisions(db, job_id):
                return False
            require_job_identity(db, job_id)
            final = db.execute("SELECT state FROM collab_calls WHERE job_id=? AND role='final'", (job_id,)).fetchall()
            no_budget = life['phase'] == 'final_ready' and not final and life['used'] >= life['round_limit']
            failed_final = life['phase'] == 'failed' and len(final) == 1 and final[0]['state'] == 'failed'
            if not (no_budget or failed_final):
                return False
            if (db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone()
                    or db.execute("SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('pending','queued','running')", (job_id,)).fetchone()
                    or not collaboration_runs_released(db, job_id)):
                return False
            text = recovery_closure.summary(db, job_id) + '\n【系统收尾】' + (
                '没有剩余最终调用额度；未调用最终Agent。' if no_budget else
                '最终Agent调用失败，未获得有效最终答复；保留失败原件，未自动重试。')
            text += '\n\n【已有成果与未完成原因摘录】\n' + recovery_closure.fallback_material(db, job_id)
            db.execute("UPDATE collab_lifecycle SET phase='completed',final_text=?,reason=?,questions='[]' WHERE job_id=?",
                       (text, text, job_id))
            return True

    def recovery_ready_jobs(self):
        with self.transaction() as db:
            candidates = [r[0] for r in db.execute("""SELECT DISTINCT l.job_id
                FROM collab_lifecycle l JOIN collab_events e ON e.job_id=l.job_id
                WHERE e.kind='recovery_closed' AND e.state='done'
                AND l.phase IN ('final_ready','failed')""")]
            return [job_id for job_id in candidates if recovery_closure.decisions(db, job_id)]

    def prepare_final(self, job_id, reason):
        """Explicit early/quota delivery: abandon pending work only after active calls end."""
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("delivery reason required")
        with self.transaction() as db:
            require_job_open(db, job_id)
            require_job_identity(db, job_id)
            _, life, _ = self._life(db, job_id)
            if life["phase"] not in {"working", "waiting_user", "blocked"}:
                raise ValueError("cannot enter final delivery from current phase")
            if life["used"] >= life["round_limit"]:
                raise ValueError("no final delivery budget")
            if db.execute("SELECT 1 FROM collab_calls WHERE job_id=? AND state='reserved'", (job_id,)).fetchone() or db.execute(
                    "SELECT 1 FROM collab_tasks WHERE job_id=? AND state IN ('queued','running')", (job_id,)).fetchone():
                raise ValueError("active work must stop/finish before delivery")
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE job_id=? AND state='pending'", (job_id,))
            review_results.expire(db, job_id)
            db.execute("UPDATE collab_lifecycle SET phase='final_ready',reason=? WHERE job_id=?", (reason,job_id))

    def delivery_material(self, job_id):
        with self.transaction() as db:
            job, life, plan = self._life(db, job_id)
            if life["phase"] not in {"final_ready", "final_delivery"}:
                raise ValueError("not in final delivery")
            return dict(request=job["request"], plan=plan, reason=life["reason"],
                        tasks=[dict(r) for r in db.execute("SELECT * FROM collab_tasks WHERE job_id=? ORDER BY task_id", (job_id,))],
                        calls=[dict(r) for r in db.execute("SELECT * FROM collab_calls WHERE job_id=? ORDER BY rowid", (job_id,))])

    def snapshot(self, job_id):
        with self.transaction() as db:
            job = self._job(db, job_id)
            row = db.execute("SELECT * FROM collab_lifecycle WHERE job_id=?", (job_id,)).fetchone()
            if row is None:
                raise ValueError("lifecycle not initialized")
            result = dict(row)
            if job["stopped"]:
                result["phase"] = "stopped"
            return result

    def interrupt_running(self):
        """Explicit startup recovery, not called automatically by each constructor."""
        from workbench.execution.recovery import revoked
        with self.transaction() as db:
            resume = correction.restartable(self, db)
            preserved = [r[0] for r in db.execute("SELECT job_id FROM collab_lifecycle WHERE phase='final_ready'")
                         if not revoked(db, job_id=r[0]) and recovery_closure.ready(db, r[0])]
            db.execute("""UPDATE collab_lifecycle SET phase='interrupted'
                WHERE phase IN ('working','final_ready','final_delivery','quiescing')
                AND NOT EXISTS (SELECT 1 FROM collab_jobs j WHERE j.job_id=collab_lifecycle.job_id AND j.stopped=1)
                AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r WHERE r.source_job_id=collab_lifecycle.job_id)
                AND NOT (phase='quiescing' AND EXISTS (
                    SELECT 1 FROM collab_events e WHERE e.job_id=collab_lifecycle.job_id
                    AND e.operation_id LIKE '__a4_expire__:%' AND e.state='pending'))
                AND NOT (phase='final_ready' AND EXISTS (
                    SELECT 1 FROM collab_deadline_final d WHERE d.job_id=collab_lifecycle.job_id)
                    AND NOT EXISTS (SELECT 1 FROM collab_calls c WHERE c.job_id=collab_lifecycle.job_id
                                    AND c.role='final' AND c.state='reserved'))""")
            # A reservation can outlive a failed task. Retire it below without
            # rewriting that task's verdict or a different room's failure history.
            db.execute("""UPDATE collab_lifecycle SET phase='interrupted'
                WHERE phase NOT IN ('completed','failed','interrupted','stopped')
                AND job_id IN (SELECT job_id FROM collab_calls WHERE state='reserved')
                AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r
                                WHERE r.source_job_id=collab_lifecycle.job_id)""")
            db.execute("UPDATE collab_calls SET state='interrupted' WHERE state='reserved' AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r WHERE r.source_job_id=collab_calls.job_id)")
            db.execute("UPDATE collab_tasks SET state='cancelled' WHERE state IN ('queued','running') AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations r WHERE r.source_job_id=collab_tasks.job_id)")
            # Only a committed owner closure with no prior final reservation may
            # resume. Never resurrect a started/interrupted final or active run.
            db.executemany("UPDATE collab_lifecycle SET phase='final_ready' WHERE job_id=? AND phase='interrupted'",
                           [(job_id,) for job_id in preserved])
            db.executemany("UPDATE collab_lifecycle SET phase=? WHERE job_id=? AND phase='interrupted'", resume)
            for job, in db.execute("""SELECT DISTINCT c.job_id FROM collab_calls c JOIN collab_lifecycle l USING(job_id)
                                     WHERE c.state='review' AND l.phase='interrupted'""").fetchall():
                if not revoked(db, job_id=job):
                    review_results.expire(db, job)
            interrupted_receipts.close_interrupted_messages(db)
        self.correction_resume = tuple(job_id for _, job_id in resume)
