"""Execution and cancellation for the Web workbench."""

import hashlib
import logging
import os
import secrets
import shutil
import signal
import sqlite3
import subprocess
import threading
from contextlib import closing, nullcontext
from pathlib import Path

from workbench.execution.execution_runtime import Execution
from workbench.execution.execution_runtime import ExecutionAdmissionError
from workbench.execution.execution_runtime import format_execution_error
from workbench.execution.execution_tracking import DomainBusy, ModelSettingsUnavailable, StaleRun
from workbench.execution.stop_start_arbitration import CollaborationStopped, JobArbitration, quarantine_abandoned


class AgentRunCancelled(Exception):
    """Raised when the user stops an active Agent CLI process."""


def process_diagnostic(run, result):
    """Bounded failure context; never include prompts, commands or raw stdout."""
    from workbench.adapters.grok_adapter import diagnostic, parse_output

    details = (
        f"agent={run['agent_id']}, run_id={run['execution'].token.run_id}, "
        f"outcome={result.outcome}, returncode={result.returncode}, "
        f"exit_evidence={result.exit_evidence}, "
        f"error_type={result.error_type or 'none'}, winerror={result.winerror}"
    )
    if run['agent_id'] == 'grok':
        completion = {}
        try:
            parse_output(result.stdout.decode('utf-8', errors='replace'),
                         completion_evidence=completion)
        except RecursionError:
            # A malformed backend event must not hide the original process failure.
            completion['end_evidence'] = 'unavailable'
        details += f", end_evidence={completion['end_evidence']}"
    stderr = diagnostic(result.stderr.decode('utf-8', errors='replace').strip())
    return f"({details}; stderr={stderr or '<empty>'})"


def active_run(message_id, *, ACTIVE_RUNS, ACTIVE_RUNS_LOCK):
    # Never retain the registry lock when taking a per-run lock or entering DB.
    with ACTIVE_RUNS_LOCK:
        return ACTIVE_RUNS.get(message_id)


def begin_execution(message_id, *, source_kind, job_id=None, call_id=None, planning_entry=False, DB_PATH, SERVICE_INSTANCE_ID, active_run, resolve_working_directory, admission_context=None):
    run = active_run(message_id)
    if not run:
        raise RuntimeError('Missing active execution')
    with run['state_lock']:
        if run['claimed']:
            raise RuntimeError('Duplicate execution entry')
        run['claimed'] = True
        if run['cancel_requested']:
            raise AgentRunCancelled()
        try:
            from workbench.execution.admission_retry import AdmissionContext
            if run.get('model_settings_required') and run.get('model_settings') is None:
                raise ModelSettingsUnavailable()
            directory = (Path(admission_context.scope['raw']) if isinstance(admission_context, AdmissionContext)
                         else resolve_working_directory(run['conversation_id']))
            run['execution'] = Execution(DB_PATH, instance_id=SERVICE_INSTANCE_ID,
                agent_id=run['agent_id'], conversation_id=run['conversation_id'],
                working_directory=directory, source_kind=source_kind, message_id=message_id,
                job_id=job_id, call_id=call_id, planning_entry=planning_entry,
                admission_context=admission_context, model_settings=run.get('model_settings'))
        except (DomainBusy, CollaborationStopped):
            # DomainBusy is an established admission contract; keep it catchable.
            raise
        except Exception as error:
            # Assignment only happens after successful reservation; no tokenless finish.
            raise ExecutionAdmissionError(error) from error
        return run['execution']


def finish_execution(message_id, *, outcome=None, active_run, connect_workbench):
    run = active_run(message_id)
    if not run or not run.get('execution'):
        return False
    execution = run['execution']
    try:
        row = None
        status_error = None
        try:
            if outcome is None:
                with closing(connect_workbench()) as db:
                    row = db.execute('SELECT status FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
        except Exception as error:
            # A failed message read must not bypass not_started finalization.
            status_error = error
        outcome = ('failed' if run.get('failed') else outcome if outcome is not None else
                   row[0] if row and row[0] in {'completed', 'cancelled'} else 'failed')
        if not execution.finish(outcome):
            raise RuntimeError('退出未确认；保留执行域占用，已停止后续派发，需人工核验恢复。')
        if status_error is not None:
            raise ExecutionAdmissionError(status_error) from status_error
        if execution.dispatch_error:
            # A known unstarted/finished process may release its domain, while a
            # session conflict still stops this collaboration drive (no replay).
            return False
        return True
    except Exception as error:
        ordinary = getattr(execution, 'member_role', None) == 'ordinary'
        logging.error('Execution release failed for message %s', message_id, exc_info=not ordinary)
        # A release fault is visible even when a reply was already written.
        try:
            notice = ('\n[本次执行已收尾，但状态读取失败，停止派发] ' if execution.released else
                      '\n[执行域未释放，停止派发；需人工核验] ')
            with closing(connect_workbench()) as db, db:
                from workbench.execution.recovery import require_source_authority
                db.execute('BEGIN IMMEDIATE')
                producer = require_source_authority(db, message_id, token=execution.token,
                    mode='terminal_receive' if execution.released else 'running_write')
                # The run cancellation may already be committed while the stop
                # handler is waiting for this transaction. Keep its file notice
                # and the release warning without replacing an earlier reply.
                if producer['source_kind'] == 'workbench' and producer['cancel_requested']:
                    db.execute("UPDATE workbench_messages SET status='cancelled',content='已停止。' "
                               "WHERE id=? AND status='pending'", (message_id,))
                db.execute("UPDATE workbench_messages SET status=CASE WHEN status='cancelled' THEN status ELSE 'failed' END,content=content || ? WHERE id=?",
                           (notice + ('请核对运行状态和文件变动，勿重复发送。' if ordinary else
                                      format_execution_error(error)[:1000]), message_id))
        except Exception:
            logging.error('Could not persist execution release fault', exc_info=not ordinary)
        return False


def register_active_run(message_id: int, conversation_id: str, agent_id: str, *, collaboration=None, ACTIVE_RUNS, ACTIVE_RUNS_LOCK, utc_now) -> None:
    with ACTIVE_RUNS_LOCK:
        if message_id in ACTIVE_RUNS:
            return
        ACTIVE_RUNS[message_id] = {
            "message_id": message_id,
            "conversation_id": conversation_id,
            "agent_id": agent_id,
            "process": None,
            "state_lock": threading.RLock(),
            "claimed": False,
            "execution": None,
            "cancel_requested": False,
            "started_at": utc_now(),
            **({'collaboration': collaboration, 'dispatch_nonce': secrets.token_hex(16)}
               if collaboration is not None else {}),
        }


def unregister_active_run(message_id: int, *, ACTIVE_RUNS, ACTIVE_RUNS_LOCK, expected=None) -> None:
    with ACTIVE_RUNS_LOCK:
        original = ACTIVE_RUNS.get(message_id)
        if original is None or (expected is not None and original is not expected):
            return
    # A handler may have taken this reference just before our removal. Retire
    # the authority under the same lock as acceptance, never under the map lock.
    with original['state_lock']:
        original.pop('single_stop', None)
        if 'dispatch_nonce' in original:
            original['dispatch_nonce'] = None
    with ACTIVE_RUNS_LOCK:
        if ACTIVE_RUNS.get(message_id) is original:
            del ACTIVE_RUNS[message_id]


def is_run_cancelled(message_id: int, *, ACTIVE_RUNS, ACTIVE_RUNS_LOCK) -> bool:
    with ACTIVE_RUNS_LOCK:
        run = ACTIVE_RUNS.get(message_id)
        return bool(run and run["cancel_requested"])


def list_active_runs(*, ACTIVE_RUNS, ACTIVE_RUNS_LOCK) -> list[dict]:
    with ACTIVE_RUNS_LOCK:
        return [
            {key: run[key] for key in ("message_id", "conversation_id", "agent_id", "started_at")}
            for run in ACTIVE_RUNS.values()
            if not run["cancel_requested"]
        ]


def terminate_process_tree(process: subprocess.Popen) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        taskkill = shutil.which("taskkill")
        if taskkill:
            try:
                subprocess.run(
                    [taskkill, "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=8,
                    check=False,
                )
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            try:
                process.kill()
            except OSError:
                pass
        return

    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        try:
            process.terminate()
        except OSError:
            return
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        pass
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        try:
            process.kill()
        except OSError:
            pass


def stop_active_run(message_id: int, *, DB_PATH, active_run, connect_workbench, utc_now) -> bool:
    from workbench.collaboration.attempt_identity import settle_task
    run = active_run(message_id)
    if not run:
        return False
    with run['state_lock']:
        execution = run.get('execution')
        if execution and execution.done.is_set():
            return False
        run['cancel_requested'] = True
        try:
            if execution:
                execution.cancel()
        except Exception:
            logging.exception('Cancel intent persistence failed; process cancellation remains active')
        # Before Execution exists, planning entry already has this canonical key.
        # Retain state_lock until its persistent message cancellation commits.
        gate = (execution.arbitration if execution else JobArbitration(
            DB_PATH, run.get('collaboration', (f'entry-{message_id}',))[0]))
        with (gate.hold() if gate else nullcontext(False)) as abandoned, closing(connect_workbench()) as db, db:
            if gate:
                gate.check_identity()  # connect_workbench retains MigrationBarrier.
            db.execute('BEGIN IMMEDIATE')
            if abandoned:
                quarantine_abandoned(db, gate.job_id)
            association = run.get('collaboration')
            if association:
                # The persistent original call/run association, not the local
                # Execution object, decides whether admission already occurred.
                db.execute("""UPDATE execution_runs SET cancel_requested=1
                    WHERE source_kind='collaboration' AND source_job_id=? AND source_call_id=?
                      AND state IN ('pending','running','quiescing')""", association)
                admitted = db.execute("""SELECT 1 FROM execution_runs
                    WHERE source_job_id=? AND source_call_id=? LIMIT 1""", association).fetchone()
                if not admitted:
                    # Before admission, close the call to prevent another process
                    # from issuing it with a replacement message. Once admitted,
                    # keep reception pending until original execution release.
                    db.execute("UPDATE collab_calls SET state='cancelled' WHERE job_id=? AND call_id=? AND state='reserved'",
                               association)
                    settle_task(db, *association, 'cancelled', 'Message cancelled before admission')
            db.execute("""UPDATE workbench_messages SET content='已停止。',status='cancelled',created_at=?
                WHERE id=? AND conversation_id=? AND sender_id=? AND status='pending'""",
                (utc_now(), message_id, run['conversation_id'], run['agent_id']))
    return True


def stop_all_active_runs(*, ACTIVE_RUNS, ACTIVE_RUNS_LOCK, stop_active_run) -> int:
    with ACTIVE_RUNS_LOCK:
        message_ids = [
            message_id for message_id, run in ACTIVE_RUNS.items()
            if not run["cancel_requested"]
        ]
    stopped = 0
    for message_id in message_ids:
        try:
            if stop_active_run(message_id):
                stopped += 1
        except sqlite3.Error:
            # Cancellation has already been signalled before persistence errors.
            stopped += 1
    return stopped


def prepare_execution_session(message_id, agent_id, executable, environment, *, DSH_SESSION_KEY, GROK_SESSION_KEY, SESSION_CONFIGURATION_RESOLVER, active_run, fresh=False):
    """One-way authority selection, frozen for this invocation. Never dual-write."""
    execution = active_run(message_id)['execution']
    try:
        execution.before_adapter()  # Before the resolver and its first effect.
    except CollaborationStopped as error:
        raise AgentRunCancelled() from error
    resolver = SESSION_CONFIGURATION_RESOLVER
    policy = getattr(execution, 'execution_policy', None)
    if not fresh and policy in ('c02_repair_v1', 'corrected_text_v1'):
        raise RuntimeError('本次调用必须使用独立会话。')
    if fresh:
        parallel = policy == 'readonly_parallel_v1' and agent_id == 'codex'
        isolated = (policy == 'corrected_text_v1' and agent_id in ('codex', 'grok', 'deepseek-harness')
                    or policy in ('c02_owner_v1', 'c02_repair_v1') and agent_id == 'deepseek-harness')
        if resolver is not None or not (parallel or isolated):
            raise RuntimeError('Fresh native policy is not available for this session resolver')
        execution.session_configuration = None
        try:
            if agent_id == 'codex':
                selected = execution.select_legacy_session('codex', fresh=True)
            elif agent_id == 'grok':
                selected = execution.select_legacy_session('grok', GROK_SESSION_KEY, fresh=True)
            else:
                selected = execution.select_legacy_session('dsh', DSH_SESSION_KEY, fresh=True)
        except CollaborationStopped as error:
            raise AgentRunCancelled() from error
        if isolated:
            if selected is not None:
                raise RuntimeError('未能取得独立会话。')
            execution.c02_fresh = policy
        return selected
    if resolver is None:
        try:
            execution.session_configuration = None
            if agent_id == 'grok':
                return execution.select_legacy_session('grok', GROK_SESSION_KEY)
            return execution.select_legacy_session('codex' if agent_id == 'codex' else 'dsh',
                                                   None if agent_id == 'codex' else DSH_SESSION_KEY)
        except CollaborationStopped as error:
            raise AgentRunCancelled() from error
    try:
        config = resolver(agent_id, execution.working_directory, executable, environment)
        if config is None or not config.evidence_reference:
            raise RuntimeError('Session namespace evidence missing; refusing production cutover')
        expected_adapter = 'codex' if agent_id == 'codex' else 'grok' if agent_id == 'grok' else 'dsh'
        if config.identity.adapter_id != expected_adapter:
            raise RuntimeError('Session adapter mismatch')
    except Exception as error:
        failure = ExecutionAdmissionError(error)
        execution.dispatch_error = str(failure)
        raise failure from error
    execution.session_configuration = config
    try:
        if getattr(execution, 'member_grant', None) is config:
            return execution.claim_session(
                config.identity, new_member_session=execution.member_history_confirmed,
                room_permissions=execution.member_audience.on_demand)
        return execution.claim_session(config.identity)
    except CollaborationStopped as error:
        raise AgentRunCancelled() from error


def _check_fresh_identity(execution):
    """The native session must differ from ordinary bindings and all earlier calls on the same adapter."""
    from workbench.execution.recovery import canonical_adapter, quarantined, session_inventory
    observed = execution.legacy_validation
    if observed.status != 'verified' or not observed.normal_completion:
        raise RuntimeError('未核实本次独立会话的身份和完成状态。')
    tracker, token = execution.tracker, execution.token
    with tracker._run_guard(token), tracker._transaction() as db:
        run, _ = tracker._owned(db, token)
        adapter, sid = canonical_adapter(run['agent_id']), observed.actual_id
        if (quarantined(db, adapter, sid)
                or any(x['adapter'] == adapter and x['sid'] == sid for x in session_inventory(db))
                or db.execute("""SELECT 1 FROM execution_runs
                    WHERE agent_id=? AND run_id!=?
                    AND json_extract(config_snapshot,'$.session_observation.actual_id')=? LIMIT 1""",
                    (run['agent_id'], token.run_id, sid)).fetchone()):
            raise RuntimeError('独立会话的身份与已知会话冲突。')


def run_managed_process(message_id: int, command: list[str], active_run, **kwargs) -> subprocess.CompletedProcess:
    run = active_run(message_id)
    if not run or not run.get('execution'):
        raise RuntimeError('CLI requires an admitted execution domain')
    execution = run['execution']
    try:
        execution.before_adapter()  # Before CLI probes or configuration callbacks.
    except CollaborationStopped as error:
        raise AgentRunCancelled() from error
    metadata = kwargs.pop('diagnostic_metadata', None) or {}
    native_policy = kwargs.pop('native_text_policy', None)
    dsh_policy = kwargs.pop('dsh_policy', None)
    policy = getattr(execution, 'execution_policy', None)
    isolated = getattr(execution, 'c02_fresh', None)
    if not isolated and (dsh_policy is not None or policy in ('c02_repair_v1', 'corrected_text_v1')):
        raise RuntimeError('缺少本次独立会话的准入记录。')
    if 'parallel_revalidate' in kwargs:
        raise ValueError('R6 verification belongs to the managed launch boundary')
    cwd, environment = kwargs.get('cwd'), kwargs.get('env', os.environ)
    kwargs.pop('text', None)
    kwargs.pop('encoding', None)
    kwargs.pop('errors', None)
    if kwargs.pop('shell', False):
        raise ValueError('Managed execution does not allow shell=True')
    command = list(command)
    if not Path(command[0]).is_absolute():
        resolved = shutil.which(command[0])
        if not resolved:
            raise FileNotFoundError('Launch executable not found')
        command[0] = resolved
    snapshot = dict(agent_id=run['agent_id'], executable=command[0],
                    working_directory=str(execution.working_directory), workspace_version=0,
                    launch_mode=metadata.get('session_mode', 'resume' if '--session-id' in command or 'resume' in command else 'new'))
    if isolated:
        if (isolated != policy or execution.parallel_launch_gate is not None
                or snapshot['launch_mode'] != 'new' or {'--resume', 'resume', '--session-id'}.intersection(command)
                or not run.get('collaboration') or cwd is None):
            raise RuntimeError('本次独立会话的运行条件已变化。')
        if run['agent_id'] == 'deepseek-harness':
            from workbench.adapters.dsh_planning import IsolatedDsh
            if not isinstance(dsh_policy, IsolatedDsh) or native_policy is not None:
                raise RuntimeError('缺少 DeepSeek Harness 的禁工具策略。')
            snapshot.update(dsh_policy.evidence())
        else:
            if native_policy is None or dsh_policy is not None or policy != 'corrected_text_v1':
                raise RuntimeError('缺少本次业务执行的禁工具策略。')
        execution.c02_hide_preview = True
        snapshot.update(c02_policy=isolated,
                        c02_cwd_sha256=hashlib.sha256(str(Path(cwd).resolve(strict=True)).encode()).hexdigest())
    if native_policy is not None:
        gate = execution.parallel_launch_gate
        if gate is None and not isolated:
            raise RuntimeError('R6 native launch group missing')
        if 'env' not in kwargs or cwd is None:
            raise RuntimeError('R6 native environment and working directory required')

        def verify_native():
            if (execution.parallel_launch_gate is not gate or native_policy.agent_id != run['agent_id']
                    or native_policy.executable != str(Path(command[0]).resolve())):
                raise RuntimeError('R6 native policy identity mismatch')
            if environment != native_policy.environment or str(Path(cwd).resolve(strict=True)) != native_policy.cwd:
                raise RuntimeError('R6 native environment or working directory changed')
            native_policy.check()
            return native_policy.check_command(command)

        snapshot.update(r6_policy=isolated or 'readonly_parallel_v1', r6_policy_fingerprint=native_policy.fingerprint,
                        r6_command_sha256=verify_native())
    if run['agent_id'] == 'codex':
        from workbench.adapters.codex_diagnostics import MxcProcessObservation, cli_version, select_backend

        snapshot.update(
            permission_mode=metadata.get('permission_mode', 'default'),
            codex_git_root_decision=metadata.get('codex_git_root_decision', 'unknown'),
            permission_profile=metadata.get('permission_profile_requested'),
            observed_backend='unknown',
            backend_evidence_source='unknown',
        )
        if '--sandbox' in command:
            snapshot['sandbox'] = command[command.index('--sandbox') + 1]
        else:
            snapshot['permission_profile_requested'] = metadata.get('permission_profile_requested')
    elif run['agent_id'] == 'grok':
        snapshot['permission_mode'] = command[command.index('--permission-mode') + 1]
        snapshot['tools_denied'] = '--deny' in command and command[command.index('--deny') + 1] == '*'
        allowed = {command[i + 1] for i, arg in enumerate(command[:-1]) if arg == '--allow'}
        snapshot['bash_allow_requested'] = 'Bash' in allowed
        snapshot['file_tools_allow_requested'] = 'MCPTool(workbench_files__*)' in allowed
    else:
        snapshot['profile'] = command[command.index('--profile') + 1]
        patch = command[command.index('--patch') + 1]
        snapshot['configuration_id'] = hashlib.sha256(patch.encode('utf-8')).hexdigest()
    config = getattr(execution, 'session_configuration', None)

    def verify_session():
        if config is not None:
            try:
                config.check_launch(command, cwd, environment)
            except Exception:
                execution.dispatch_error = 'Resolved backend configuration changed before startup'
                raise

    def verify_picker():
        # The CLI catalog can change during session setup or while waiting for
        # a peer. Recheck only the frozen selection, never current preferences.
        from workbench.adapters.model_selection import selection
        entry = command[2] if run['agent_id'] == 'deepseek-harness' and command[1] == '--expose-internals' else None
        catalog = native_policy.check_files() if native_policy is not None else None
        choice = selection(execution, run['agent_id'], command[0], env=environment, launch_entry=entry,
                           restricted_catalog=catalog)
        if dsh_policy is not None:
            dsh_policy.verify(command, cwd, environment, choice)
        elif isolated:
            from workbench.adapters.parallel_policy import model_arguments
            if native_policy.model_args != model_arguments(run['agent_id'], **choice):
                raise RuntimeError('本次独立会话指定的模型或强度已变化。')

    if native_policy is not None:
        def revalidate():
            if verify_native() != snapshot['r6_command_sha256']:
                raise RuntimeError('R6 command changed during parallel preparation')
            verify_session()
            # Defer the local catalog check until both slow CLI probes finish.
            return verify_picker

        if not isolated:
            kwargs['parallel_revalidate'] = revalidate

    def before_launch():
        if native_policy is None:
            verify_picker()
        elif isolated:
            revalidate()()
    if config is not None:
        verify_session()
        snapshot['configuration_id'] = config.identity.config_fingerprint
        snapshot['session_identity'] = dict(zip(
            ('adapter_id','backend_scope','config_fingerprint','workspace_id','workspace_version'),
            config.identity.values()))
    # Delivery already checked the CLI image. Its auxiliary diagnostics would
    # otherwise run outside the filtered environment (including on a cache miss).
    if run.get('delivery') is not None:
        from workbench.delivery.policy import CLI_VERSION
        snapshot['cli_version'] = CLI_VERSION
    if getattr(execution, 'member_grant', None) is not None:
        from workbench.desktop.member_packages import RELEASES
        snapshot['cli_version'] = RELEASES[run['agent_id']].version
        mode = execution.member_files_mode
        snapshot.update(member_files_mode=mode, member_role=execution.member_role,
                        permission_mode='member_' + mode, permission_profile=None)
        if run['agent_id'] == 'grok':
            snapshot['file_tools_allow_requested'] = any(
                arg.startswith('MCPTool(workbench_files__') for arg in allowed)
    if (run['agent_id'] == 'codex' and run.get('delivery') is None
            and getattr(execution, 'member_grant', None) is None):
        # The restricted policy already verifies the image. Do not probe outside its environment.
        snapshot['cli_version'] = '0.179.0' if isolated else cli_version(command[0])
        previous_stage = kwargs.pop('on_stage', None)
        with MxcProcessObservation(command[0], **({'isolated': True} if isolated else {})) as observer:
            def observe_stage(stage, process):
                if previous_stage is not None:
                    previous_stage(stage, process)
                observer.on_stage(stage, process)

            try:
                before_launch()
                result = execution.launch(command, snapshot=snapshot, on_stage=observe_stage, **kwargs)
            except CollaborationStopped as error:
                raise AgentRunCancelled() from error
            process_evidence = observer.collect()
        backend, source = select_backend(result.stderr.decode('utf-8', errors='replace'), process_evidence)
        if backend != 'unknown':
            try:
                execution.tracker.record_codex_backend(
                    execution.token, backend, source, process_evidence=process_evidence)
            except (StaleRun, OSError, sqlite3.Error):
                logging.getLogger(__name__).warning('Unable to store Codex backend observation')
        if isolated and process_evidence:
            raise RuntimeError('受限文字任务观察到工具进程，拒绝接收结果。')
    else:
        try:
            before_launch()
            result = execution.launch(command, snapshot=snapshot, **kwargs)
        except CollaborationStopped as error:
            raise AgentRunCancelled() from error
    adapter = (config.identity.adapter_id if config is not None else
               run['agent_id'] if run['agent_id'] in ('codex', 'grok') else 'dsh')
    validation = execution.observe_session(
        adapter, result.stdout.decode('utf-8', errors='replace'),
        normal_completion=result.outcome == 'completed' and result.returncode == 0)
    if config is not None:
        try:
            config.check_launch(command, cwd, environment)
        except Exception:
            from workbench.execution.execution_tracking import SessionValidation
            execution.session_validation = SessionValidation('unverified', validation.actual_id, False, validation.observed_ids)
            execution.dispatch_error = 'Resolved backend configuration changed during execution'
            raise
        if result.outcome == 'completed' and validation.status != 'verified':
            execution.session_review_required = True
            execution.dispatch_error = 'Session ID missing or inconsistent'
            raise RuntimeError('Session ID missing or inconsistent; binding retained for review '
                               + process_diagnostic(run, result))
    if native_policy is not None and result.exit_evidence == 'confirmed' and not execution.cancelled.is_set():
        native_policy.check()
    if result.outcome == 'cancelled':
        raise AgentRunCancelled()
    if result.outcome == 'timeout':
        raise subprocess.TimeoutExpired(command, kwargs.get('timeout'))
    if result.outcome != 'completed' or result.exit_evidence != 'confirmed':
        if isolated:
            raise RuntimeError('未确认独立调用正常退出，本次结果未采用。')
        message = 'Managed process failed: ' + (result.error_type or result.outcome)
        raise RuntimeError(message + ' ' + process_diagnostic(run, result))
    if getattr(execution, 'receipt_marker', None) and not validation.normal_completion:
        raise RuntimeError('未确认本轮客户端正常完成，不接收协作回复。')
    if isolated:
        _check_fresh_identity(execution)
    return subprocess.CompletedProcess(command, result.returncode,
        result.stdout.decode('utf-8', errors='replace'), result.stderr.decode('utf-8', errors='replace'))
