"""Dispatch and finalize workbench tasks."""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import closing

from workbench.agents.agent_registry import default_registry
from workbench.collaboration.collaboration_entry import entry_prompt
from workbench.collaboration.collaboration_entry import parse_entry_response
from workbench.collaboration.collaboration_entry import route_message
from workbench.collaboration.collaboration_service import InvocationResult
from workbench.collaboration.attempt_identity import (
    attempt_for_call, bind_message, record_evidence, validate_attempt)
from workbench.execution.execution_runtime import format_execution_error
from workbench.execution.web_runs import AgentRunCancelled
from workbench.execution.stop_start_arbitration import (
    CollaborationStopped, collaboration_runs_released, validate_call)
from workbench.workers.result import WorkerResult
from workbench.execution.recovery import require_source_authority, require_job_open, revoked


def cancel_collaboration(
    job_id,
    *,
    ACTIVE_RUNS,
    ACTIVE_RUNS_LOCK,
    COLLAB_MESSAGES,
    connect_workbench,
    stop_active_run,
):
    with ACTIVE_RUNS_LOCK:
        runs = [ACTIVE_RUNS[i] for i in COLLAB_MESSAGES.get(job_id, ()) if i in ACTIVE_RUNS]
    for run in runs:
        stop_active_run(run['message_id'])
    deadline = time.monotonic() + 12
    for run in runs:
        execution = run.get('execution')
        if execution and (not execution.done.wait(max(0, deadline - time.monotonic()))
                          or not execution.released):
            return False
    # Also include runs whose registry entry disappeared, e.g. a release failure.
    with closing(connect_workbench()) as db:
        return not db.execute("SELECT 1 FROM execution_runs WHERE source_job_id=? AND state IN ('pending','running','quiescing')", (job_id,)).fetchone()


def invoke_collaboration(job_id, agent_id, role, prompt, *, call_id, entry_mode=False,
    ACTIVE_RUNS_LOCK,
    COLLAB_AGENT_LOCKS,
    COLLAB_CONTEXT,
    COLLAB_MESSAGES,
    active_run,
    agent_worker,
    begin_execution,
    collaboration_service,
    connect_workbench,
    finish_execution,
    register_active_run,
    unregister_active_run,
    update_workbench_message,
    utc_now,
    preflight_control=None,
    retry_permit=None,
    execution_policy=None,
    launch_group=None,
):
    from workbench.collaboration import correction
    if execution_policy not in {None, 'readonly_parallel_v1', *correction.POLICIES}:
        raise ValueError('Unknown execution policy')
    if execution_policy in correction.PLANNERS and (role != 'owner' or agent_id != correction.OWNER):
        raise ValueError('Invalid correction owner')
    if execution_policy == 'readonly_parallel_v1' and (role != 'collaborator' or agent_id not in {'codex', 'grok'}):
        raise ValueError('Readonly parallel policy requires a supported collaborator')
    service = collaboration_service()
    with COLLAB_AGENT_LOCKS[agent_id]:
        service.require_dispatch()  # A previous call can hold this lock across host loss.
        consumed_retry = None
        try:
            # Message creation and its immutable association are one write.
            # A second process must see the original even before run admission.
            with service.store.job_transaction(job_id) as db:
                binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job_id,)).fetchone()
                if binding is None:
                    raise ValueError('Missing collaboration conversation')
                conversation = binding[0]
                attempt = validate_attempt(db, job_id=job_id, call_id=call_id, agent_id=agent_id,
                                           conversation_id=conversation, role=role,
                                           retry_permit=retry_permit)
                consumed_retry = attempt.pop('_retry_consumption', None)
                call = db.execute('SELECT * FROM collab_calls WHERE job_id=? AND call_id=?', (job_id,call_id)).fetchone()
                if call is None or call['agent_id'] != agent_id or call['role'] != role:
                    raise ValueError('Missing real collaboration call')
                if call['state'] != 'reserved':
                    return InvocationResult(call['state'], call['text'] or '',
                        bool(attempt['run_id']) and collaboration_runs_released(db, job_id, call_id),
                        attempt['message_id'])
                validate_call(db, job_id, call_id, agent_id, conversation, role=role)
                correction.check_launch(service.store, db, job_id, attempt, execution_policy)
                if attempt['message_id'] is not None:
                    message_id = attempt['message_id']
                    message = db.execute('SELECT content FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
                    previous = db.execute("""SELECT state FROM execution_runs WHERE run_id=?
                        AND source_job_id=? AND source_call_id=? AND source_message_id=?""",
                        (attempt['run_id'],job_id,call_id,message_id)).fetchone()
                    if previous is None:
                        reason = 'Original dispatch message exists without verified run admission; no replay.'
                        record_evidence(db, job_id, call_id, stage='dispatch', source='dispatch',
                                        classification='unresolved_dispatch', reason=reason)
                        return InvocationResult('failed', reason, False, message_id)
                    return InvocationResult(previous[0], message[0] if message and message[0] else
                        'Original reply unavailable; no replay.', collaboration_runs_released(db, job_id, call_id), message_id)
                message_id = db.execute("INSERT INTO workbench_messages(conversation_id,sender_id,recipient_id,content,created_at,status) VALUES (?,?,'user','',?,'pending')",
                                        (conversation,agent_id,utc_now())).lastrowid
                bind_message(db, job_id, call_id, message_id)
        except CollaborationStopped:
            return InvocationResult('cancelled', 'Cancelled before CLI start', False)
        except Exception as error:
            if consumed_retry is not None:
                from workbench.collaboration.retry_coordinator import retire_dispatch_failure, RetryDispatchFailure
                try:
                    failure = retire_dispatch_failure(service.store, job_id, call_id, consumed_retry,
                                                      type(error).__name__ + ': ' + str(error))
                except Exception:
                    logging.exception('Could not persist retry dispatch disposition; original failure retained')
                else:
                    if failure is not None:
                        raise RetryDispatchFailure(failure) from error
            raise
        register_active_run(message_id,conversation,agent_id, collaboration=(job_id, call_id))
        with ACTIVE_RUNS_LOCK:
            COLLAB_MESSAGES.setdefault(job_id,set()).add(message_id)
        allowed = False
        execution = None
        admission_refusal = None
        reply = WorkerResult('cancelled', 'Cancelled before CLI start')
        previous_final = getattr(COLLAB_CONTEXT, 'final_delivery', False)
        previous_policy = getattr(COLLAB_CONTEXT, 'execution_policy', None)
        try:
            # Recheck the actual call/plan/stop gate, not just the global phase:
            # one explicitly scoped collaborator may run during waiting_user.
            with service.store.job_transaction(job_id) as db:
                validate_call(db, job_id, call_id, agent_id, conversation, role=role)
            if service.desktop_gate is not None and service.desktop_gate.stopped.is_set():
                raise AgentRunCancelled()
            execution = begin_execution(message_id, source_kind='collaboration', job_id=job_id, call_id=call_id)
            if service.desktop_gate is not None:
                execution.host_stopped = service.desktop_gate.stopped
            execution.parallel_launch_gate = launch_group
            execution.execution_policy = execution_policy
            execution.before_adapter(preflight_control)
            COLLAB_CONTEXT.final_delivery = role == 'final'
            COLLAB_CONTEXT.execution_policy = execution_policy
            worker = agent_worker(agent_id)
            if service.desktop_gate is not None and service.desktop_gate.stopped.is_set():
                raise AgentRunCancelled()
            reply = worker(conversation,prompt,message_id,message_id)
            if not isinstance(reply, WorkerResult):
                raise RuntimeError('Worker returned no structured result')
        except (CollaborationStopped, AgentRunCancelled):
            reply = WorkerResult('cancelled', 'Cancelled before CLI start')
            update_workbench_message(message_id, reply.text, 'cancelled')
        except Exception as error:
            admission_refusal = getattr(error, 'admission_refusal', None)
            active_run(message_id)['failed'] = True
            reply = WorkerResult('failed', '执行失败：' + format_execution_error(error)[:2000])
            update_workbench_message(message_id, reply.text, 'failed')
            with service.store.transaction() as db:
                require_job_open(db, job_id)
                attempt = attempt_for_call(db, job_id, call_id)
                stage = 'admission' if attempt['run_id'] is None else 'transport'
                record_evidence(db, job_id, call_id, stage=stage, source='dispatch',
                                classification=type(error).__name__, reason=reply.text)
        finally:
            if launch_group is not None:
                launch_group.abort()
            COLLAB_CONTEXT.final_delivery = previous_final
            COLLAB_CONTEXT.execution_policy = previous_policy
            allowed = finish_execution(message_id, outcome=reply.status)
            unregister_active_run(message_id)
            with ACTIVE_RUNS_LOCK:
                COLLAB_MESSAGES.get(job_id,set()).discard(message_id)
        return InvocationResult(reply.status, reply.text, allowed, message_id, admission_refusal,
                                isolated=bool(allowed and getattr(execution, 'c02_isolated', False)))


def worker_reply(
    message_id, text, status,
    *,
    active_run,
    stage_collaboration_reply,
    update_workbench_message,
):
    run = active_run(message_id)
    execution = run.get('execution') if run else None
    result = WorkerResult(status, text, execution.result if execution else None,
                          execution.session_validation if execution else None)
    if status == 'completed' and run and run.get('collaboration'):
        if getattr(execution, 'execution_policy', None) == 'c02_repair_v1':
            text = '已收到一次分工补充，是否生效请查看任务卡。'
        stage_collaboration_reply(message_id, *run['collaboration'], text)
    else:
        staged = (status == 'completed' and execution is not None
                  and execution.fresh_after_recovery and not execution.planning_entry)
        update_workbench_message(message_id, text, 'pending' if staged else status)
    return result


def agent_worker(
    agent_id: str,
    *,
    run_codex,
    run_deepseek_harness,
    run_grok,
):
    adapter = default_registry().require(agent_id).adapter
    return {'codex': run_codex, 'dsh': run_deepseek_harness, 'grok': run_grok}[adapter]


def run_agent_task(
    agent_id: str,
    conversation_id: str,
    prompt: str,
    assistant_message_id: int,
    user_message_id: int,
    *,
    COLLAB_CONTEXT,
    active_run,
    agent_worker,
    begin_execution,
    collaboration_service,
    connect_workbench,
    fail_entry_message,
    finish_execution,
    is_run_cancelled,
    unregister_active_run,
) -> None:
    previous_validation = getattr(COLLAB_CONTEXT, "validating_entry", False)
    previous_received = getattr(COLLAB_CONTEXT, "entry_reply_received", False)
    owns_execution = False
    pending_kick = None
    entry_stage = 'admission'
    worker_outcome = None
    execution = None
    try:
        _recipients, collaboration = route_message(prompt)
        COLLAB_CONTEXT.validating_entry = collaboration
        COLLAB_CONTEXT.entry_reply_received = False
        run = active_run(assistant_message_id)
        if not run:
            return  # A concurrent completion may already have unregistered it.
        with closing(connect_workbench()) as check:
            row = check.execute('SELECT status FROM workbench_messages WHERE id=?', (assistant_message_id,)).fetchone()
        if row and row[0] == 'cancelled':
            # Stop may commit while the HTTP thread is still sending its ACK.
            # Claim only cleanup, without nesting the registry and run locks.
            with run['state_lock']:
                if (run['claimed'] or not run['cancel_requested'] or run['execution'] is not None
                        or run['process'] is not None or run.get('collaboration')
                        or run['conversation_id'] != conversation_id or run['agent_id'] != agent_id):
                    return
                run['claimed'] = True
            unregister_active_run(assistant_message_id, expected=run)
            return
        if not row or row[0] != 'pending':
            return
        if collaboration:
            with closing(connect_workbench(timeout=10)) as connection:
                if connection.execute("SELECT 1 FROM collaboration_entry_results WHERE message_id=?", (assistant_message_id,)).fetchone():
                    return  # Already processed: never invoke the Agent again.
                attempt = attempt_for_call(connection, f'entry-{assistant_message_id}', 'entry')
                if (attempt is None or attempt['instruction'] != prompt or attempt['agent_id'] != agent_id
                        or attempt['conversation_id'] != conversation_id):
                    raise ValueError('Original entry request identity mismatch; no replacement input or replay')
        with run['state_lock']:
            if run['claimed']:
                return
            owns_execution = True
            execution = begin_execution(assistant_message_id, source_kind='collaboration' if collaboration else 'workbench',
                            job_id=f'entry-{assistant_message_id}' if collaboration else None,
                            call_id='entry' if collaboration else None, planning_entry=collaboration)
        entry_stage = 'transport'
        if collaboration:
            execution.entry_request = prompt
            execution.before_adapter()
        worker = agent_worker(agent_id)
        reply = worker(conversation_id, entry_prompt(prompt) if collaboration else prompt,
               assistant_message_id, user_message_id)
        if not isinstance(reply, WorkerResult):
            raise RuntimeError("Worker returned no structured result")
        worker_outcome = reply.status
        if collaboration:
            if reply.status != 'completed':
                with closing(connect_workbench()) as connection, connection:
                    record_evidence(connection, f'entry-{assistant_message_id}', 'entry',
                        stage='transport', source='entry_dispatch', classification=reply.status, reason=reply.text)
            entry_stage = 'protocol'
            # Persist validated entry material; scheduling is a later stage.
            with closing(connect_workbench(timeout=10)) as connection:
                row = connection.execute(
                    "SELECT content, status FROM workbench_messages WHERE id = ?",
                    (assistant_message_id,),
                ).fetchone()
            if row and row[1] == "pending" and COLLAB_CONTEXT.entry_reply_received:
                try:
                    _readable, payload = parse_entry_response(row[0])
                except ValueError as error:
                    fail_entry_message(assistant_message_id, "protocol incompatible", error)
                else:
                    if execution.fresh_after_recovery and not finish_execution(assistant_message_id, outcome=reply.status):
                        return
                    entry_stage = 'persistence'
                    # Stop and commit share this lock; DB state is checked under
                    # the write transaction as well. A late result cannot undo stop.
                    with run['state_lock']:
                        if run["cancel_requested"]:
                            return
                        with closing(connect_workbench(timeout=10)) as connection, connection:
                            connection.execute("BEGIN IMMEDIATE")
                            require_source_authority(connection, assistant_message_id, token=execution.token,
                                mode='terminal_receive' if execution.done.is_set() and execution.released else 'running_write')
                            updated = connection.execute("UPDATE workbench_messages SET status='completed' WHERE id=? AND status='pending'",
                                                         (assistant_message_id,)).rowcount
                            if not updated:
                                return
                            connection.execute("INSERT INTO collaboration_entry_results VALUES (?, ?, ?)",
                                (assistant_message_id, conversation_id, json.dumps(payload, ensure_ascii=False)))
                            record_evidence(connection, f'entry-{assistant_message_id}', 'entry',
                                stage='entry_protocol', source='entry_dispatch', classification='validated')
                    if payload["status"] == "completed" and payload["plan"]["tasks"] == []:
                        return
                    job_id = f"entry-{assistant_message_id}"
                    service = None
                    try:
                        service = collaboration_service()
                        entry_stage = 'registration'
                        service.register_entry(job_id,conversation_id,agent_id,prompt,payload,row[0], entry_message_id=assistant_message_id)
                        if is_run_cancelled(assistant_message_id):
                            service.store.stop(job_id)
                        else:
                            pending_kick = (service, job_id)
                    except Exception as error:
                        if service is not None:
                            try:
                                with service.store.transaction() as db:
                                    require_job_open(db, job_id)
                                    db.execute("UPDATE collab_lifecycle SET phase='failed',reason=? WHERE job_id=? AND phase NOT IN ('completed','quiescing')",
                                               ("registration/dispatch failed: " + str(error),job_id))
                            except Exception:
                                logging.exception("Could not persist collaboration registration failure")
                        fail_entry_message(assistant_message_id, "registration/dispatch failed", error)
            elif row and row[1] == "pending":
                fail_entry_message(assistant_message_id, "transport failed", "worker returned without a successful reply")
    except Exception as error:
        fail_entry_message(assistant_message_id, entry_stage + " failed", error)
    finally:
        COLLAB_CONTEXT.validating_entry = previous_validation
        COLLAB_CONTEXT.entry_reply_received = previous_received
        if owns_execution:
            allowed = finish_execution(assistant_message_id, outcome=(worker_outcome
                if execution is not None and execution.fresh_after_recovery and not collaboration else None))
            unregister_active_run(assistant_message_id)
            if pending_kick:
                service, job_id = pending_kick
                if allowed and not run['cancel_requested']:
                    service.kick(job_id)
                else:
                    with service.store.transaction() as db:
                        require_job_open(db, job_id)
                        db.execute("UPDATE collab_lifecycle SET phase='failed',reason='Execution domain not released' WHERE job_id=? AND phase NOT IN ('completed','quiescing','stopped')", (job_id,))


def fail_entry_message(
    message_id, stage, error,
    *,
    active_run,
    connect_workbench,
):
    """Preserve the Agent's raw reply and never overwrite cancellation."""
    logging.error("Entry %s: %s: %s", message_id, stage, error)
    try:
        run = active_run(message_id)
        lock = run['state_lock'] if run else threading.RLock()
        with lock:
            if run and run['cancel_requested']:
                return
            with closing(connect_workbench(timeout=10)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                if run is None:
                    return
                execution = run.get('execution')
                require_source_authority(db, message_id, token=execution.token if execution else None,
                    source=run.get('creation_source'), mode=('terminal_receive' if execution.done.is_set() and execution.released
                        else 'running_write') if execution else 'admission_failure')
                record_evidence(db, f'entry-{message_id}', 'entry', stage=stage.split()[0],
                    source='entry_dispatch', classification=stage, reason=format_execution_error(error))
                db.execute("UPDATE workbench_messages SET status='failed',content=content || ? WHERE id=? AND status IN ('pending','completed')",
                           ("\n\n[Collaboration " + stage + "] " + format_execution_error(error)[:4000],message_id))
    except Exception:
        logging.exception("Could not persist entry failure for message %s", message_id)
