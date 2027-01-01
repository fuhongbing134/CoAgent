"""Local multi-agent workbench backed by the agent_bridge SQLite database."""

import argparse
import hashlib
import uuid
import json
import logging
import os
import secrets
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path


from workbench.storage import send_facts, web_store
from workbench.execution import web_runs
from workbench.adapters import web_backends
from workbench.adapters.cli_permissions import codex_root_notice
from workbench.adapters.codex_git_root import CodexGitRoot
from workbench.workers import dispatch
from workbench.web.routes import ChatHandler as WorkbenchRoutes
from workbench.workers.result import WorkerResult, structured_worker
from workbench.web.page import PAGE
from workbench.prompts.routing import clean_mention_segment, clean_message_prompt, resolve_message_recipients
from workbench.prompts.context import build_agent_prompt as assemble_agent_prompt, truncate_head_tail
from workbench.adapters.deepseek_command import resolve_dsh_desktop_runtime, build_dsh_command
from workbench.agents.agent_registry import default_registry
from workbench.adapters.grok_adapter import command as grok_command_args, parse_output as grok_parse_output, diagnostic as grok_diagnostic
from workbench.storage.database_schema import ensure_schema, require_current
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.execution.service_instance import ServiceInstanceLock
from workbench.agents.capability_probe import ProbeManager
from workbench.collaboration.collaboration_entry import route_message, entry_prompt, parse_entry_response
from workbench.collaboration.collaboration_batches import BatchStore
from workbench.collaboration.collaboration_lifecycle import LifecycleStore
from workbench.collaboration.collaboration_actions import ActionStore
from workbench.collaboration.collaboration_service import CollaborationService, InvocationResult
from workbench.collaboration import managed_receipts, production_deadline, member_scope
from workbench.adapters import chat_runtime
from workbench.execution.execution_runtime import Execution, ExecutionAdmissionError, format_execution_error
from workbench.execution.execution_inspection import InspectionQueryError, read_occupancy_snapshot
from workbench.execution.execution_tracking import DomainBusy, invalidate_sessions
from workbench.execution.recovery import RecoveryCoordinator, REGISTRY, one


CODEX_SANDBOX = "workspace-write"
CODEX_GIT_ROOT = None
DSH_PROFILE = "headless"
CAPABILITY_TOKEN = secrets.token_urlsafe(32)
CAPABILITY_PROBES = ProbeManager()
CLI_CACHE_TTL_SECONDS = 300
CLI_AVAILABILITY_LOCK = threading.Lock()
CLI_AVAILABILITY_CACHE = None
DOCS_SERVICE = None
DOCS_SERVICE_LOCK = threading.RLock()
DOCS_SOURCE = None
DOCS_STARTUP = None


def docs_service():
    """Only authorized local requests may open a catalog or acquire its lock."""
    global DOCS_SERVICE
    from workbench.documents.common import DocsError
    with DOCS_SERVICE_LOCK:
        if DOCS_SERVICE is None:
            if not SERVICE_INSTANCE_ID or DOCS_STARTUP is None:
                raise DocsError('docs_not_started', '请通过工作台启动入口使用资料问答', 503)
            from workbench.documents.budgets import Limits
            from workbench.documents.generation import NativeBackend
            from workbench.documents.service import DocsService
            from workbench.documents.startup import resolve
            settings = resolve(PROJECT_DIR, DOCS_SOURCE, DB_PATH, SERVICE_DATABASE_IDENTITY)
            limits = Limits.from_env(os.environ)
            backend = NativeBackend(DB_PATH, SERVICE_INSTANCE_ID, connect_workbench, settings.root,
                                    limits=limits, executable=settings.executable,
                                    recovery_enabled=os.environ.get('AGENT_EXECUTION_RECOVERY') == '1')
            DOCS_SERVICE = DocsService(settings.source, settings.root, backend=backend, limits=limits,
                                       workbench_id=settings.workbench_id, allow_legacy=settings.allow_legacy,
                                       startup=DOCS_STARTUP)
        return DOCS_SERVICE


def cli_availability() -> dict:
    """Cache discovery for display only; execution still resolves the actual CLI."""
    global CLI_AVAILABILITY_CACHE
    if DESKTOP_MEMBERS is not None:
        active = DESKTOP_MEMBERS['members']
        return dict(codex_cli_available='codex' in active, dsh_cli_available='deepseek-harness' in active,
                    grok_cli_available='grok' in active)
    with CLI_AVAILABILITY_LOCK:
        now = time.monotonic()
        if CLI_AVAILABILITY_CACHE is None or now - CLI_AVAILABILITY_CACHE[0] >= CLI_CACHE_TTL_SECONDS:
            CLI_AVAILABILITY_CACHE = (now, {
                "codex_cli_available": resolve_codex_command() is not None,
                "dsh_cli_available": resolve_dsh_command() is not None,
                "grok_cli_available": resolve_grok_command() is not None,
            })
        return dict(CLI_AVAILABILITY_CACHE[1])

PROJECT_DIR = Path(__file__).resolve().parent
# Only the desktop child opts into a separate default workspace.
DESKTOP_WORKSPACE = None
DESKTOP_MEMBERS = None
DESKTOP_ACCESS = None
DB_PATH = Path(os.environ.get("AGENT_BRIDGE_DB", PROJECT_DIR / "agent_bridge.db")).expanduser()
DSH_AUTH_PATCH = Path(os.environ.get("DSH_HEADLESS_PATCH", PROJECT_DIR / "dsh-headless-auth.patch.yml")).expanduser()
MAX_MESSAGES = 1000
MAX_MESSAGE_LENGTH = 20_000
AGENT_IDS = ("codex", "deepseek-harness", "grok")
DSH_SESSION_KEY = "deepseek-harness-headless"
GROK_SESSION_KEY = "grok-headless"
AGENT_LABELS = {"codex": "Codex", "deepseek-harness": "DeepSeek Harness", "grok": "Grok"}


def _env_cli_timeout(name: str) -> int | None:
    """Read the optional total runtime limit for a business CLI."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        seconds = int(raw)
        if seconds >= 0:
            return seconds or None
    except ValueError:
        pass
    print(f"[Warning] {name} must be a nonnegative integer. CLI timeout disabled.", file=sys.stderr)
    return None


def _env_positive_int(name: str, default: int) -> int:
    """Read a positive-integer environment variable, warning and falling back on invalid input."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        print(f"[警告] 环境变量 {name}={raw!r} 不是整数，使用默认值 {default}。", file=sys.stderr)
        return default
    if value < 1:
        print(f"[警告] 环境变量 {name}={raw!r} 必须是正整数，使用默认值 {default}。", file=sys.stderr)
        return default
    return value


# 上下文注入配置：仅控制「保留的正文」长度与条数，省略提示不占用这些上限。
AGENT_CONTEXT_MAX_MESSAGES = _env_positive_int("AGENT_CONTEXT_MAX_MESSAGES", 30)
AGENT_CONTEXT_MAX_MESSAGE_CHARS = _env_positive_int("AGENT_CONTEXT_MAX_MESSAGE_CHARS", 3000)
AGENT_CODEX_TIMEOUT_SECONDS = _env_cli_timeout("AGENT_CODEX_TIMEOUT_SECONDS")
AGENT_DEEPSEEK_TIMEOUT_SECONDS = _env_cli_timeout("AGENT_DEEPSEEK_TIMEOUT_SECONDS")
AGENT_GROK_TIMEOUT_SECONDS = _env_cli_timeout("AGENT_GROK_TIMEOUT_SECONDS")
AGENT_A4_WAIT_SECONDS = production_deadline.validate_wait_seconds(
    _env_positive_int("AGENT_A4_WAIT_SECONDS", production_deadline.DEFAULT_WAIT_SECONDS)
)
ACTIVE_RUNS_LOCK = threading.RLock()
# Serialize branch changes with new agent registrations. Never hold the
# active-run registry itself across a Git process or a database read.
_BRANCH_GATE = threading.Lock()
# Lock discipline: never nest the registry gate with per-run locks. Execution
# order is state_lock -> Execution.lock -> MigrationBarrier -> BEGIN IMMEDIATE.
# Settings alone uses registry -> barrier -> SQLite with timeout=0. No DB holder
# acquires registry/run locks; waits for Job exit hold none of these locks.
ACTIVE_RUNS: dict[int, dict] = {}
SERVICE_INSTANCE_ID = None
SERVICE_DATABASE_IDENTITY = None
# No automatic production cutover: independently reviewed backend evidence is required.
# Resolver: (agent_id, cwd, executable, environment) -> immutable resolved configuration.
SESSION_CONFIGURATION_RESOLVER = None
COLLAB_SERVICE = None
COLLAB_SERVICE_LOCK = threading.Lock()
COLLAB_AGENT_LOCKS = {agent_id: threading.Lock() for agent_id in AGENT_IDS}
COLLAB_MESSAGES = {}


def _correction_enabled():
    """Only permit looking up the pinned combination. Never implies approval."""
    return os.environ.get('AGENT_C02_CORRECTION', '1').strip() == '1'


def _correction_probe(store, job):
    """Outside write transactions. Validate the whole combination before changing owner mode."""
    import tempfile
    from workbench.adapters import corrected_text, dsh_planning
    from workbench.adapters.parallel_policy import prepare_text_policy
    from workbench.execution.execution_tracking import _job_model_settings
    if SESSION_CONFIGURATION_RESOLVER is not None or not _correction_enabled():
        return False
    with store.transaction() as db:
        binding = db.execute('SELECT conversation_id FROM collab_bindings WHERE job_id=?', (job,)).fetchone()
        settings = binding and _job_model_settings(db, job, binding[0])
    grok = resolve_grok_command()
    if (not settings or not corrected_text.guard_signature(resolve_codex_command(), grok, settings)
            or not dsh_planning.guard_signature(resolve_dsh_command(), settings['agents'][dsh_planning.AGENT])):
        return False
    with tempfile.TemporaryDirectory(prefix='c02-check-') as empty:
        env = corrected_text.minimal_environment(os.environ, 'grok')
        prepare_text_policy('grok', grok, Path(empty), env, **settings['agents']['grok'])
    return True


def _correction_guard(db, job, attempt):
    """Use host-owned evidence, never a protocol field, to admit the exception."""
    from workbench.adapters import corrected_text, dsh_planning
    from workbench.collaboration.attempt_identity import protected_attempt_run
    from workbench.collaboration import correction
    from workbench.execution.execution_tracking import _job_model_settings
    if (SESSION_CONFIGURATION_RESOLVER is not None or not _correction_enabled()
            or attempt['agent_id'] != correction.OWNER or attempt['role'] != 'owner'):
        return None
    try:
        run, start = protected_attempt_run(db, attempt)
        if (not start or run['state'] != 'completed' or run['exit_confirmed'] != 1
                or start.get('exit_evidence') != 'confirmed'):
            return None
        settings = _job_model_settings(db, job, attempt['conversation_id'])
        snapshot = json.loads(run['config_snapshot'])
        observation = snapshot.get('session_observation') or {}
        program = resolve_dsh_command()
        home = Path(os.environ.get('DSH_HOME') or Path.home() / '.dsh').resolve(strict=True)
        import hashlib
        scope = hashlib.sha256(os.path.normcase(str(home)).encode()).hexdigest()
        kind = (correction.REPAIR if 'correction_for' in json.loads(attempt['logical_task_key'])[1]
                else correction.PLAN)
        if (not settings or not dsh_planning.supported(program, settings['agents'][correction.OWNER])
                or snapshot.get('c02_policy') != kind or snapshot.get('dsh_isolated') != 'dsh_no_tools_v1'
                or snapshot.get('dsh_account_scope') != scope or snapshot.get('tools_denied') is not True
                or snapshot.get('launch_mode') != 'new' or observation.get('status') != 'verified'
                or not observation.get('actual_id') or not snapshot.get('c02_cwd_sha256')
                or not resolve_codex_command() or not resolve_grok_command()):
            return None
        dsh = dsh_planning.guard_signature(program, settings['agents'][correction.OWNER])
        other = corrected_text.guard_signature(resolve_codex_command(), resolve_grok_command(), settings)
        if dsh and other:
            return correction.signature([dsh, scope, settings, other])
        return None
    except (KeyError, IndexError, OSError, RuntimeError, ValueError, TypeError):
        return None


def _members():
    return globals().get('DESKTOP_MEMBERS')


def _check_desktop_scope(audience):
    if DESKTOP_ACCESS is None:
        return
    for who in audience.members:
        try:
            row = DESKTOP_ACCESS.current(who, audience.revision)
            if Path(row['command']).is_file():
                continue
        except (ValueError, OSError):
            pass
        raise ValueError(f"{AGENT_LABELS[who]} 程序或授权已变化，请在 Agent 管理中重新核对。")


def _check_launch(db, members):
    if ('deepseek-harness' in members and not db.execute(
            "SELECT 1 FROM agents WHERE agent_id='deepseek-harness'").fetchone()):
        raise ValueError('DeepSeek Harness 尚未登记，已停止派发。')
    checks = {'codex': resolve_codex_command, 'grok': resolve_grok_command,
              'deepseek-harness': resolve_dsh_command}
    if any(not checks[a]() for a in members):
        raise ValueError('成员程序不可用，已停止派发。')


def _job_scope(job_id):
    with closing(connect_workbench()) as db:
        audience = member_scope.for_job(db, _members(), job_id)
        _check_launch(db, audience.members)
    _check_desktop_scope(audience)
    return audience


def collaboration_service():
    global COLLAB_SERVICE
    with COLLAB_SERVICE_LOCK:
        if COLLAB_SERVICE is None:
            requested = os.environ.get('AGENT_R6_READONLY_PARALLEL') == '1'
            enabled, notice = chat_runtime.parallel_status(
                requested, resolve_codex_command() if requested else None,
                resolve_grok_command() if requested else None)
            COLLAB_SERVICE = CollaborationService(DB_PATH, invoke_collaboration, cancel_collaboration,
                                                  existing_only=DESKTOP_WORKSPACE is not None,
                                                  finalize_message=finalize_message,
                                                  deadline_enabled=(os.environ.get('AGENT_A4_DEADLINE', '').strip() or '1') == '1',
                                                  deadline_wait_seconds=AGENT_A4_WAIT_SECONDS,
                                                  correction_probe=_correction_probe,
                                                  correction_guard=(_correction_guard if _correction_enabled() else None),
                                                  readonly_parallel=enabled,
                                                  parallel_width=_env_positive_int('AGENT_R6_PARALLEL_WIDTH', 2),
                                                  retry_epoch=SERVICE_INSTANCE_ID if os.environ.get('AGENT_R3_SAFE_RETRY') == '1' else None,
                                                  retry_contexts=retry_admission_context)
            COLLAB_SERVICE.parallel_notice = notice
            COLLAB_SERVICE.registry_for_job = lambda job: _job_scope(job).registry() if _members() is not None else None
        else:
            epoch = SERVICE_INSTANCE_ID if os.environ.get('AGENT_R3_SAFE_RETRY') == '1' else None
            previous = COLLAB_SERVICE.retry.epoch if COLLAB_SERVICE.retry is not None else None
            if previous != epoch:
                from workbench.collaboration.retry_coordinator import NaturalRetryCoordinator
                COLLAB_SERVICE.retry = (NaturalRetryCoordinator(COLLAB_SERVICE.store, epoch=epoch,
                    contexts=retry_admission_context) if epoch is not None else None)
        return COLLAB_SERVICE


def cancel_collaboration(job_id, *, originals=None):
    return dispatch.cancel_collaboration(
        job_id, service_identity=SERVICE_DATABASE_IDENTITY, originals=originals,
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
        connect_workbench=connect_workbench,
    )


def invoke_collaboration(job_id, agent_id, role, prompt, *, call_id, entry_mode=False,
                         preflight_control=None, retry_permit=None, execution_policy=None, launch_group=None):
    try:
        return dispatch.invoke_collaboration(
            job_id,
            agent_id,
            role,
            prompt,
            call_id=call_id,
            entry_mode=entry_mode,
            preflight_control=preflight_control,
            retry_permit=retry_permit,
            execution_policy=execution_policy,
            launch_group=launch_group,
            ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
            COLLAB_AGENT_LOCKS=COLLAB_AGENT_LOCKS,
            COLLAB_CONTEXT=COLLAB_CONTEXT,
            COLLAB_MESSAGES=COLLAB_MESSAGES,
            active_run=active_run,
            agent_worker=agent_worker,
            begin_execution=begin_execution,
            collaboration_service=collaboration_service,
            connect_workbench=connect_workbench,
            finish_execution=finish_execution,
            register_active_run=register_active_run,
            unregister_active_run=unregister_active_run,
            update_workbench_message=update_workbench_message,
            utc_now=utc_now,
        )
    finally:
        with ACTIVE_RUNS_LOCK:
            messages = list(COLLAB_MESSAGES.get(job_id, ()))
        # Dispatch unregisters its message; registry retains the fixed original association.
        with REGISTRY.lock:
            messages += [item['message_id'] for (path, _), item in REGISTRY.runs.items()
                         if path == str(Path(DB_PATH).resolve()) and item['job_id'] == job_id]
        for message_id in messages:
            REGISTRY.detach_message(DB_PATH, message_id)


COLLAB_CONTEXT = threading.local()


AgentRunCancelled = web_runs.AgentRunCancelled


utc_now = web_store.utc_now


_WorkbenchConnection = web_store._WorkbenchConnection


def connect_workbench(timeout=10):
    return web_store.connect_workbench(
        timeout,
        DB_PATH=DB_PATH,
    )


def initialize_workbench_tables() -> None:
    return web_store.initialize_workbench_tables(
        DB_PATH=DB_PATH,
        connect_workbench=connect_workbench,
    )


def open_database() -> sqlite3.Connection:
    return web_store.open_database(
        DB_PATH=DB_PATH,
    )


def get_working_directory_text(conversation_id: str) -> str:
    return web_store.get_working_directory_text(
        conversation_id,
        PROJECT_DIR=DESKTOP_WORKSPACE or PROJECT_DIR,
        open_database=open_database,
    )


def resolve_working_directory(conversation_id: str) -> Path:
    return web_store.resolve_working_directory(
        conversation_id,
        get_working_directory_text=get_working_directory_text,
    )


_R3_PATH_READERS = (get_working_directory_text, resolve_working_directory,
                    web_store.get_working_directory_text, web_store.resolve_working_directory,
                    open_database, web_store.open_database)


def retry_admission_context(conversation_id):
    from workbench.execution.admission_retry import AdmissionContext, local_scope, owner_snapshot
    if (os.environ.get('AGENT_R3_SAFE_RETRY') != '1' or not SERVICE_INSTANCE_ID
            or _R3_PATH_READERS != (get_working_directory_text, resolve_working_directory,
                                    web_store.get_working_directory_text, web_store.resolve_working_directory,
                                    open_database, web_store.open_database)):
        return None
    # Reject remote/alias raw configurations before calling the path resolver.
    try:
        scope = local_scope(get_working_directory_text(conversation_id))
    except OSError:
        return None
    if scope is None:
        return None
    with ACTIVE_RUNS_LOCK:
        runs = list(ACTIVE_RUNS.values())
    return AdmissionContext(SERVICE_INSTANCE_ID, scope, owner_snapshot(runs))


normalize_working_directory = web_store.normalize_working_directory


def save_working_directory(conversation_id: str, working_directory: str) -> bool:
    return web_store.save_working_directory(
        conversation_id,
        working_directory,
        PROJECT_DIR=DESKTOP_WORKSPACE or PROJECT_DIR,
        SESSION_CONFIGURATION_RESOLVER=SESSION_CONFIGURATION_RESOLVER,
        connect_workbench=connect_workbench,
    )


def fetch_agents() -> list[dict]:
    return web_store.fetch_agents(
        open_database=open_database,
    )


def fetch_conversations() -> list[dict]:
    return web_store.fetch_conversations(
        open_database=open_database,
    )


def stop_registrations(job_id, messages):
    """Read immutable links only. Never wait for the registry inside a job transaction."""
    from workbench.execution.stop_scope import DispatchRegistration, StopConflict
    if not ACTIVE_RUNS_LOCK.acquire(blocking=False):
        raise StopConflict('原执行登记忙，请刷新后重新核对。')
    try:
        result = {}
        for mid, run in ACTIVE_RUNS.items():
            pair = run.get('collaboration')
            if mid not in messages and not (pair and pair[0] == job_id):
                continue
            token = getattr(run.get('execution'), 'token', None)
            result[mid] = DispatchRegistration(
                run['message_id'], run['conversation_id'], run['agent_id'], pair,
                run.get('creation_source'), run.get('dispatch_nonce'),
                (token.run_id, token.instance_id, token.fence) if token else None, run)
        return result
    finally:
        ACTIVE_RUNS_LOCK.release()


def fetch_messages(conversation_id: str, limit: int, *, stop_history=False, reader=None) -> list[dict]:
    stop_ids = None
    if stop_history:
        with ACTIVE_RUNS_LOCK:
            stop_ids = {mid for mid, run in ACTIVE_RUNS.items() if run['conversation_id'] == conversation_id}
    messages = web_store.fetch_messages(
        conversation_id, limit, stop_ids=stop_ids, open_database=open_database, reader=reader,
    )

    coordinator = recovery_coordinator()
    for message in messages:
        message['recovery_available'] = (message['status'] == 'pending' and
            coordinator.pending_source(message['sender_id'], conversation_id) == message['id'])
    return messages


def get_codex_thread_id(conversation_id: str) -> str | None:
    return web_store.get_codex_thread_id(
        conversation_id,
        open_database=open_database,
    )


def save_codex_thread_id(conversation_id: str, thread_id: str) -> None:
    return web_store.save_codex_thread_id(
        conversation_id,
        thread_id,
        SESSION_CONFIGURATION_RESOLVER=SESSION_CONFIGURATION_RESOLVER,
        connect_workbench=connect_workbench,
    )


def get_agent_session_id(conversation_id: str, agent_id: str) -> str | None:
    return web_store.get_agent_session_id(
        conversation_id,
        agent_id,
        open_database=open_database,
    )


def save_agent_session_id(conversation_id: str, agent_id: str, session_id: str) -> None:
    return web_store.save_agent_session_id(
        conversation_id,
        agent_id,
        session_id,
        SESSION_CONFIGURATION_RESOLVER=SESSION_CONFIGURATION_RESOLVER,
        connect_workbench=connect_workbench,
    )


def resolve_dsh_command():
    if DESKTOP_ACCESS is not None:
        return DESKTOP_ACCESS.rows.get('deepseek-harness', {}).get('command')
    return web_backends.resolve_dsh_command()


def resolve_grok_command():
    if DESKTOP_ACCESS is not None:
        return DESKTOP_ACCESS.rows.get('grok', {}).get('command')
    return web_backends.resolve_grok_command()


def resolve_codex_command():
    if DESKTOP_ACCESS is not None:
        return DESKTOP_ACCESS.rows.get('codex', {}).get('command')
    return web_backends.resolve_codex_command()


def update_codex_message(message_id: int, content: str, status: str) -> None:
    update_workbench_message(message_id, content, status)


def update_workbench_message(message_id: int, content: str, status: str) -> None:
    run = active_run(message_id)
    if not run:
        raise RuntimeError('Original active source is unavailable')
    execution = run.get('execution')

    def write_message():
        return web_store.update_workbench_message(
            message_id,
            content,
            status,
            COLLAB_CONTEXT=COLLAB_CONTEXT,
            connect_workbench=connect_workbench,
            token=execution.token if execution else None, source=run.get('creation_source'),
            mode='terminal_receive' if execution and execution.done.is_set() and execution.released else 'running_write',
        )

    if status == 'completed' and run.get('delivery') is not None:
        return run['delivery'].receive(write_message)
    return write_message()


def stage_collaboration_reply(message_id, job_id, call_id, text):
    return web_store.stage_collaboration_reply(
        message_id,
        job_id,
        call_id,
        text,
        connect_workbench=connect_workbench,
        token=active_run(message_id)['execution'].token,
    )


finalize_message = web_store.finalize_message


def worker_reply(message_id, text, status):
    if DESKTOP_ACCESS is not None:
        from workbench.desktop.project_access import file_outcome
        execution = active_run(message_id)['execution']
        if getattr(execution,'c_slot',None) is not None:
            text='本轮提交尚待核对。' if status=='completed' else '本轮未收到有效的结果。'
        text, status = file_outcome(execution, text, status)
        if status == 'completed':
            if getattr(execution, 'c_slot', None) is not None:
                from workbench.collaboration import result_slot
                text = result_slot.normalize(execution, text)
            else:
                from workbench.collaboration.review_results import adapt
                text = managed_receipts.normalize(execution, adapt(execution, text))
    return dispatch.worker_reply(
        message_id,
        text,
        status,
        active_run=active_run,
        stage_collaboration_reply=stage_collaboration_reply,
        update_workbench_message=update_workbench_message,
    )


def active_run(message_id):
    return web_runs.active_run(
        message_id,
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
    )


def begin_execution(message_id, *, source_kind, job_id=None, call_id=None, planning_entry=False):
    # Production Web jobs always originate from a persisted entry message.
    # Standalone clients of the low-level scheduler have no Web preferences.
    if (source_kind == 'collaboration' and SERVICE_DATABASE_IDENTITY is not None
            and (not isinstance(job_id, str) or not job_id.startswith('entry-'))):
        from workbench.execution.execution_tracking import ModelSettingsUnavailable
        raise ExecutionAdmissionError(ModelSettingsUnavailable())
    context = retry_admission_context(active_run(message_id)['conversation_id']) if (
        source_kind == 'collaboration' and not planning_entry and active_run(message_id)) else None
    current = _members()
    run = active_run(message_id)
    initial = run and run.get('initial_send')
    if initial:
        if ('member_scope' in run) != (current is not None):
            raise ValueError('发送入口已变化，已停止派发。')
        if current is None:
            with closing(connect_workbench()) as db:
                _check_launch(db, run['launch_members'])
    audience = None
    role = 'ordinary'
    if current is not None:
        if source_kind == 'collaboration':
            audience = _job_scope(job_id)
            if initial and audience != run['member_scope']:
                raise ValueError('原协作范围已变化，已停止派发。')
            role = 'entry' if planning_entry else getattr(COLLAB_CONTEXT, 'member_role', None)
            if role not in {'entry', 'owner', 'collaborator', 'final'}:
                raise ValueError('协作身份未确认。')
        else:
            audience = run.get('member_scope') if run else None
            if not audience:
                raise ValueError('本次发送权限尚未确认。')
            if initial:
                _check_desktop_scope(audience)
        if not run or run['agent_id'] not in audience.members:
            raise ValueError('派发成员不在本次授权范围内。')
        with closing(connect_workbench()) as db:
            if role == 'ordinary':
                member_scope.recheck(db, run['conversation_id'], current, audience)
                if initial:
                    _check_launch(db, run['launch_members'])
            history_confirmed = member_scope.history_confirmed(
                db, run['conversation_id'], run['agent_id'], audience)
        from workbench.desktop.project_access import task_access
        mode, writes, reads = task_access(audience, run['agent_id'], role, COLLAB_CONTEXT)
    execution = web_runs.begin_execution(
        message_id,
        source_kind=source_kind,
        job_id=job_id,
        call_id=call_id,
        planning_entry=planning_entry,
        DB_PATH=DB_PATH,
        SERVICE_INSTANCE_ID=SERVICE_INSTANCE_ID,
        active_run=active_run,
        resolve_working_directory=resolve_working_directory,
        admission_context=context,
    )
    if audience:
        execution.member_role = role
        execution.member_history_confirmed = history_confirmed
        execution.member_audience = audience
        execution.member_files_mode = mode
        execution.member_file_targets = writes
        execution.member_read_targets = reads
        execution.member_revision = audience.revision
        execution.member_scope = audience.members
        execution.member_registry = audience.registry()
    return execution


def finish_execution(message_id, *, outcome=None):
    return web_runs.finish_execution(
        message_id,
        outcome=outcome,
        active_run=active_run,
        connect_workbench=connect_workbench,
    )


@contextmanager
def _branch_guard():
    from workbench.delivery.reader import Unavailable
    with _BRANCH_GATE:
        with ACTIVE_RUNS_LOCK:
            if ACTIVE_RUNS:
                raise Unavailable('branch_busy')
        try:
            occupancy = read_occupancy_snapshot(DB_PATH, current_instance_id=SERVICE_INSTANCE_ID)
        except InspectionQueryError:
            raise Unavailable('branch_busy') from None
        if any(row['blocked'] for row in occupancy):
            raise Unavailable('branch_busy')
        yield


def register_active_run(message_id: int, conversation_id: str, agent_id: str, *, collaboration=None) -> None:
    with closing(connect_workbench()) as db:
        row = db.execute('SELECT conversation_id,sender_id,recipient_id,created_at FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
    with _BRANCH_GATE:
        web_runs.register_active_run(
            message_id,
            conversation_id,
            agent_id,
            collaboration=collaboration,
            ACTIVE_RUNS=ACTIVE_RUNS,
            ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
            utc_now=utc_now,
        )
    active_run(message_id)['creation_source'] = tuple(row)


def unregister_active_run(message_id: int, *, expected=None) -> None:
    return web_runs.unregister_active_run(
        message_id, expected=expected,
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
    )


def is_run_cancelled(message_id: int) -> bool:
    return web_runs.is_run_cancelled(
        message_id,
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
    )


def list_active_runs() -> list[dict]:
    return web_runs.list_active_runs(
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
    )


terminate_process_tree = web_runs.terminate_process_tree


def stop_active_run(message_id: int) -> bool:
    return web_runs.stop_active_run(
        message_id, DB_PATH=DB_PATH,
        active_run=active_run,
        connect_workbench=connect_workbench,
        utc_now=utc_now,
    )


def stop_all_active_runs() -> int:
    return web_runs.stop_all_active_runs(
        ACTIVE_RUNS=ACTIVE_RUNS,
        ACTIVE_RUNS_LOCK=ACTIVE_RUNS_LOCK,
        stop_active_run=stop_active_run,
    )


def prepare_execution_session(message_id, agent_id, executable, environment, *, fresh=False):
    resolver = SESSION_CONFIGURATION_RESOLVER
    if DESKTOP_ACCESS is not None:
        resolver = active_run(message_id)['execution'].member_grant.configure
    return web_runs.prepare_execution_session(
        message_id,
        agent_id,
        executable,
        environment,
        DSH_SESSION_KEY=DSH_SESSION_KEY,
        GROK_SESSION_KEY=GROK_SESSION_KEY,
        SESSION_CONFIGURATION_RESOLVER=resolver,
        active_run=active_run,
        fresh=fresh,
    )


def run_managed_process(message_id: int, command: list[str], **kwargs) -> subprocess.CompletedProcess:
    if DESKTOP_ACCESS is not None:
        with DESKTOP_ACCESS.command(active_run(message_id), command, kwargs) as args:
            return web_runs.run_managed_process(message_id, args, active_run=active_run, **kwargs)
    return web_runs.run_managed_process(
        message_id,
        command,
        active_run=active_run,
        **kwargs,
    )


def touch_agent_last_seen(agent_id: str) -> None:
    return web_store.touch_agent_last_seen(
        agent_id,
        connect_workbench=connect_workbench,
    )


def build_agent_prompt(conversation_id: str, agent_id: str, user_message_id: int,
                       prompt: str, working_directory: Path) -> str:
    return assemble_agent_prompt(
        conversation_id, agent_id, user_message_id, prompt, working_directory,
        include_bridge=_members() is None, include_project=_members() is None,
        open_database=open_database, max_messages=AGENT_CONTEXT_MAX_MESSAGES,
        max_message_chars=AGENT_CONTEXT_MAX_MESSAGE_CHARS,
    )


def _member_worker(fn):
    def invoke(conversation, prompt, message_id, user_id):
        if DESKTOP_ACCESS is None:
            return fn(conversation, prompt, message_id, user_id)
        from workbench.desktop.project_access import file_instruction, MemberError
        from workbench.collaboration import project_specs
        try:
            run = active_run(message_id)
            with DESKTOP_ACCESS.worker(run):
                execution = run['execution']
                if execution.member_audience.on_demand and execution.member_role != 'ordinary':
                    with DESKTOP_ACCESS.permission(run):
                        prepared = project_specs.prepare(execution, prompt, connect_workbench)
                        from workbench.desktop import result_trial
                        selected = result_trial.select(execution, run, connect_workbench)
                        if selected is None:
                            from workbench.collaboration.review_results import prepare
                            prepared = prepare(execution, prepared, connect_workbench)
                    if selected is None:
                        prompt = managed_receipts.attach(execution, run['agent_id'], prepared)
                    else:
                        contract, request_id = selected
                        prompt = result_trial.attach(execution, contract, prompt, prepared, request_id)
                prompt = file_instruction(execution) + prompt
                return fn(conversation, prompt, message_id, user_id)
        except MemberError as error:
            return worker_reply(message_id, str(error), 'failed')
    return invoke


@structured_worker
@_member_worker
def run_codex(
    conversation_id: str,
    prompt: str,
    assistant_message_id: int,
    user_message_id: int,
) -> WorkerResult:
    return web_backends.run_codex(
        conversation_id,
        prompt,
        assistant_message_id,
        user_message_id,
        AGENT_CODEX_TIMEOUT_SECONDS=AGENT_CODEX_TIMEOUT_SECONDS,
        CODEX_SANDBOX=CODEX_SANDBOX,
        COLLAB_CONTEXT=COLLAB_CONTEXT,
        active_run=active_run,
        build_agent_prompt=build_agent_prompt,
        is_run_cancelled=is_run_cancelled,
        prepare_execution_session=prepare_execution_session,
        resolve_codex_command=resolve_codex_command,
        run_managed_process=run_managed_process,
        codex_git_root=CODEX_GIT_ROOT,
        touch_agent_last_seen=touch_agent_last_seen,
        worker_reply=worker_reply,
    )


@structured_worker
@_member_worker
def run_deepseek_harness(
    conversation_id: str,
    prompt: str,
    assistant_message_id: int,
    user_message_id: int,
) -> WorkerResult:
    from workbench.adapters import dsh_planning
    isolated = dsh_planning.run_if_isolated(assistant_message_id, prompt, active_run=active_run,
        resolve_dsh_command=resolve_dsh_command, prepare_execution_session=prepare_execution_session,
        run_managed_process=run_managed_process, touch_agent_last_seen=touch_agent_last_seen,
        worker_reply=worker_reply, timeout=AGENT_DEEPSEEK_TIMEOUT_SECONDS,
        resolver=SESSION_CONFIGURATION_RESOLVER)
    if isolated is not None:
        return isolated
    return web_backends.run_deepseek_harness(
        conversation_id,
        prompt,
        assistant_message_id,
        user_message_id,
        AGENT_DEEPSEEK_TIMEOUT_SECONDS=AGENT_DEEPSEEK_TIMEOUT_SECONDS,
        DSH_AUTH_PATCH=DSH_AUTH_PATCH,
        DSH_PROFILE=DSH_PROFILE,
        DSH_SESSION_KEY=DSH_SESSION_KEY,
        active_run=active_run,
        build_agent_prompt=build_agent_prompt,
        is_run_cancelled=is_run_cancelled,
        prepare_execution_session=prepare_execution_session,
        resolve_dsh_command=resolve_dsh_command,
        run_managed_process=run_managed_process,
        save_agent_session_id=save_agent_session_id,
        touch_agent_last_seen=touch_agent_last_seen,
        worker_reply=worker_reply,
    )


build_grok_command = web_backends.build_grok_command


parse_grok_output = web_backends.parse_grok_output


@structured_worker
@_member_worker
def run_grok(
    conversation_id: str,
    prompt: str,
    assistant_message_id: int,
    user_message_id: int,
) -> WorkerResult:
    return web_backends.run_grok(
        conversation_id,
        prompt,
        assistant_message_id,
        user_message_id,
        AGENT_GROK_TIMEOUT_SECONDS=AGENT_GROK_TIMEOUT_SECONDS,
        COLLAB_CONTEXT=COLLAB_CONTEXT,
        GROK_SESSION_KEY=GROK_SESSION_KEY,
        active_run=active_run,
        build_agent_prompt=build_agent_prompt,
        build_grok_command=build_grok_command,
        is_run_cancelled=is_run_cancelled,
        parse_grok_output=parse_grok_output,
        prepare_execution_session=prepare_execution_session,
        resolve_grok_command=resolve_grok_command,
        run_managed_process=run_managed_process,
        save_agent_session_id=save_agent_session_id,
        touch_agent_last_seen=touch_agent_last_seen,
        worker_reply=worker_reply,
    )


def agent_worker(agent_id: str):
    return dispatch.agent_worker(
        agent_id,
        run_codex=run_codex,
        run_deepseek_harness=run_deepseek_harness,
        run_grok=run_grok,
    )


def run_agent_task(
    agent_id: str,
    conversation_id: str,
    prompt: str,
    assistant_message_id: int,
    user_message_id: int,
) -> None:
    try:
        return dispatch.run_agent_task(
            agent_id,
            conversation_id,
            prompt,
            assistant_message_id,
            user_message_id,
            COLLAB_CONTEXT=COLLAB_CONTEXT,
            active_run=active_run,
            agent_worker=agent_worker,
            begin_execution=begin_execution,
            collaboration_service=collaboration_service,
            connect_workbench=connect_workbench,
            fail_entry_message=fail_entry_message,
            finish_execution=finish_execution,
            is_run_cancelled=is_run_cancelled,
            unregister_active_run=unregister_active_run,
        )
    finally:
        REGISTRY.detach_message(DB_PATH, assistant_message_id)


def fail_entry_message(message_id, stage, error):
    return dispatch.fail_entry_message(
        message_id,
        stage,
        error,
        active_run=active_run,
        connect_workbench=connect_workbench,
    )


def recovery_coordinator():
    return RecoveryCoordinator(DB_PATH, SERVICE_INSTANCE_ID,
        enabled=os.environ.get('AGENT_EXECUTION_RECOVERY') == '1',
        event_lock=COLLAB_SERVICE.event_lock_for if COLLAB_SERVICE is not None else None,
        database_identity=SERVICE_DATABASE_IDENTITY)


class ChatHandler(WorkbenchRoutes):
    """Bind the HTTP routes to the local workbench services."""

    desktop_members = staticmethod(_members)
    check_desktop_scope = staticmethod(_check_desktop_scope)
    model_database = staticmethod(lambda: DB_PATH)
    model_session_keys = {'grok': GROK_SESSION_KEY, 'deepseek-harness': DSH_SESSION_KEY}
    legacy_model_sessions = staticmethod(lambda: SESSION_CONFIGURATION_RESOLVER is None)
    model_parallel_notice = staticmethod(lambda: getattr(COLLAB_SERVICE, 'parallel_notice', ''))
    recovery_coordinator = staticmethod(recovery_coordinator)
    docs_service = staticmethod(docs_service)
    ACTIVE_RUNS = ACTIVE_RUNS
    ACTIVE_RUNS_LOCK = ACTIVE_RUNS_LOCK
    AGENT_LABELS = AGENT_LABELS
    CAPABILITY_PROBES = CAPABILITY_PROBES
    CAPABILITY_TOKEN = CAPABILITY_TOKEN
    CODEX_SANDBOX = CODEX_SANDBOX
    DSH_PROFILE = DSH_PROFILE
    MAX_MESSAGES = MAX_MESSAGES
    MAX_MESSAGE_LENGTH = MAX_MESSAGE_LENGTH
    cli_availability = staticmethod(cli_availability)
    collaboration_service = staticmethod(collaboration_service)
    connect_workbench = staticmethod(connect_workbench)
    fetch_agents = staticmethod(fetch_agents)
    fetch_conversations = staticmethod(fetch_conversations)
    def fetch_messages(self, conversation_id, limit, *, stop_history=False):
        return fetch_messages(conversation_id, limit, stop_history=stop_history,
                              reader=getattr(self.server, 'history_reader', None))

    get_working_directory_text = staticmethod(get_working_directory_text)
    list_active_runs = staticmethod(list_active_runs)
    normalize_working_directory = staticmethod(normalize_working_directory)
    register_active_run = staticmethod(register_active_run)
    resolve_codex_command = staticmethod(resolve_codex_command)
    resolve_dsh_command = staticmethod(resolve_dsh_command)
    resolve_grok_command = staticmethod(resolve_grok_command)
    resolve_message_recipients = staticmethod(resolve_message_recipients)
    resolve_working_directory = staticmethod(resolve_working_directory)
    run_agent_task = staticmethod(run_agent_task)
    save_working_directory = staticmethod(save_working_directory)
    utc_now = staticmethod(utc_now)


def _close_delivery(server):
    if getattr(server, 'delivery', None) is not None:
        server.delivery.closed.set()
        watch = getattr(getattr(server, 'delivery_actions', None), 'watch', None)
        if watch:
            watch.shutdown()


@contextmanager
def startup_server(port, *, allow_legacy=False, docs_enabled=True, codex_git_root=None,
                   delivery=None, delivery_actions=(), merge_check=False, delivery_b1=False, _startup_check=None, desktop=None):
    """Lock the database before binding or performing any persistent changes."""
    global DB_PATH, SERVICE_INSTANCE_ID, SERVICE_DATABASE_IDENTITY, DOCS_SERVICE, CODEX_GIT_ROOT
    global DOCS_SOURCE, DOCS_STARTUP
    if delivery_b1 and not (merge_check and {'commit', 'push'} <= set(delivery_actions)):
        raise ValueError('B1 requires merge check and manual commit and push')
    if (delivery_actions or merge_check) and delivery is None:
        raise ValueError("Git 交付面板需要完整的仓库登记。")
    with ServiceInstanceLock(DB_PATH) as instance:
        DB_PATH = instance.database_path
        SERVICE_INSTANCE_ID = uuid.uuid4().hex
        # Construct without binding so every failure path can close the socket.
        server = None
        try:
            if _startup_check is not None:
                _startup_check('before_initialize', instance)
            server_type = desktop.server_type if desktop else ThreadingHTTPServer
            handler = desktop.handler(ChatHandler) if desktop else ChatHandler
            server = server_type(("127.0.0.1", port), handler, bind_and_activate=False)
            CODEX_GIT_ROOT = CodexGitRoot.capture(SERVICE_INSTANCE_ID, codex_git_root)
            server.codex_root_status = CODEX_GIT_ROOT.status
            server.docs_enabled = docs_enabled
            server.server_bind()
            server.server_activate()
            if desktop:
                desktop.initialize(DB_PATH)
                # ActionStore is the authority for unfinished deadlines. Run its
                # rollback check under the service lock, before legacy cleanup.
                try:
                    service = collaboration_service()
                except RuntimeError as exc:
                    if str(exc) != "Unfinished A4 deadline records require AGENT_A4_DEADLINE=1":
                        raise
                    from workbench.desktop.profile import DesktopDeadlineConflict
                    raise DesktopDeadlineConflict("原任务的回答期限尚未结束。") from exc
            else:
                import agent_bridge
                agent_bridge.initialize_db(allow_legacy=allow_legacy, db_path=DB_PATH)
            from workbench.collaboration.attempt_identity import database_identity
            with closing(connect_workbench()) as db:
                SERVICE_DATABASE_IDENTITY = database_identity(db)
                from workbench.execution.stop_scope import StopViews
                server.stop_views = StopViews(SERVICE_DATABASE_IDENTITY, registrations=stop_registrations)
            if delivery is not None:
                from workbench.delivery.reader import Unavailable
                from workbench.delivery.service import DeliveryService
                try:
                    server.delivery = DeliveryService(delivery, SERVICE_INSTANCE_ID, SERVICE_DATABASE_IDENTITY)
                    if delivery_actions or merge_check:
                        from workbench.delivery.actions import Actions
                        server.delivery_actions = Actions(server.delivery, allowed=delivery_actions,
                                                          merge_check=merge_check, branch_guard=_branch_guard)
                        if delivery_b1:
                            server.delivery_actions.enable_watch(
                                DB_PATH, runs=(register_active_run, active_run, unregister_active_run))
                except (OSError, Unavailable):
                    if not desktop:
                        raise
                    # Never substitute a new journal, target or lesser grant.
                    _close_delivery(server)
                    server.delivery = server.delivery_actions = None
            if os.environ.get('AGENT_R3_SAFE_RETRY') == '1':
                # Natural no-run messages must fail honestly before generic old-message cleanup.
                collaboration_service().retry.recover(instance)
            if _startup_check is not None:
                _startup_check('after_retry_recovery', instance)
            if desktop:
                web_store.initialize_workbench_tables(
                    DB_PATH=DB_PATH, connect_workbench=connect_workbench, existing_only=True)
            else:
                initialize_workbench_tables()
            from workbench.web.text_chat_http import setup_text_chat
            setup_text_chat(server, DB_PATH, SERVICE_DATABASE_IDENTITY, PROJECT_DIR, connect_workbench)
            if server.docs_enabled:
                from workbench.documents.startup import capture
                DOCS_SOURCE = os.environ.get('AGENT_DOCS_SOURCE_ROOT', str(PROJECT_DIR))
                DOCS_STARTUP = capture(DOCS_SOURCE)
            if not desktop:
                service = collaboration_service()
            service.store.interrupt_running()
            try:
                occupancy = read_occupancy_snapshot(DB_PATH, current_instance_id=SERVICE_INSTANCE_ID)
            except InspectionQueryError:
                # A failed diagnostic is not an empty/safe snapshot. Admission
                # remains transactionally checked on every execution request.
                logging.error('[查询失败] 启动占用摘要不可用；请检查数据库及迁移状态，未判定为无占用。')
            else:
                blocked = sum(item['blocked'] for item in occupancy)
                reviews = sum(item['classification'] == 'session_needs_validation' for item in occupancy)
                logging.log(logging.WARNING if blocked else logging.INFO,
                            '6A启动只读摘要：记录阻断域=%s，会话待校验=%s；退出情况未知；摘要不用于准入。',
                            blocked, reviews)
            # This snapshot is local diagnostics only, never an admission cache.
            if desktop:
                service.desktop_gate = desktop.gate
            service.start_deadline_scanner()
            server.history_reader = send_facts.HistoryReader(DB_PATH)
            yield server
        finally:
            CODEX_GIT_ROOT = None
            _close_delivery(server)
            if getattr(server, 'text_chat', None) is not None:
                server.text_chat.close()
            with DOCS_SERVICE_LOCK:
                DOCS_SOURCE = DOCS_STARTUP = None
                if DOCS_SERVICE is not None:
                    DOCS_SERVICE.close()
                    DOCS_SERVICE = None
            if COLLAB_SERVICE is not None:
                COLLAB_SERVICE.stop_deadline_scanner()
            SERVICE_INSTANCE_ID = None
            SERVICE_DATABASE_IDENTITY = None
            if server is not None:
                server.server_close()
                if getattr(server, 'history_reader', None) is not None:
                    server.history_reader.close()
        if desktop:
            # All service writers have stopped, but the service lock is still ours.
            desktop.finished(DB_PATH)


def main() -> None:
    parser = argparse.ArgumentParser(allow_abbrev=False, description="启动本地 Agent 工作台并接入 Codex CLI 与 DeepSeek Harness")
    parser.add_argument("--port", type=int, default=8765, help="本地网页端口（默认：8765）")
    parser.add_argument("--allow-legacy-upgrade", action="store_true", help="Confirm all legacy writers are stopped before upgrading")
    parser.add_argument("--codex-git-root", action="append", metavar="DIR",
                        help="仅在此 Windows 本机目录请求已有的 step1-git 配置，默认不指定")
    parser.add_argument("--delivery-root", help="本次允许查询的 Windows 工作树绝对路径")
    parser.add_argument("--delivery-repo", help="本次允许查询的 GitHub.com 仓库 owner/name")
    parser.add_argument("--delivery-account", help="本机 gh 已登录的允许账号")
    parser.add_argument("--delivery-b1", action="store_true", help="允许逐项授权关注原 PR 和有限修复，提交和推送仍须各自确认")
    parser.add_argument("--merge-check", action="store_true", help="在交付面板只读检查当前分支的合入条件")
    parser.add_argument("--delivery-actions", nargs="?", const="commit,push,pr", metavar="ACTIONS",
                        help="启用逐项确认，默认 commit,push,pr。显式增加 branch 可从 main 新建开发分支，须同时启用 commit")
    args = parser.parse_args()
    from workbench.delivery.reader import Registration, Unavailable
    try:
        delivery = Registration.create(args.delivery_root, args.delivery_repo, args.delivery_account)
        if args.merge_check and delivery:
            from workbench.delivery.local_guard import check_text
            check_text(delivery.repo.encode())
    except (Unavailable, ValueError, OSError):
        parser.error("只读查询需要同时指定有效的固定盘工作树、GitHub.com 仓库和允许账号。")
    if args.merge_check and not delivery:
        parser.error("合入条件检查需要完整的仓库登记。")
    allowed = args.delivery_actions.split(',') if args.delivery_actions is not None else []
    if allowed and (not delivery or len(set(allowed)) != len(allowed)
                    or not set(allowed) <= {'commit', 'push', 'pr', 'branch'}):
        parser.error("交付须完整登记仓库，且仅允许 branch,commit,push,pr，不能重复。")
    if 'branch' in allowed and 'commit' not in allowed:
        parser.error("创建开发分支须同时启用 branch 和 commit。")
    if args.delivery_b1 and not (args.merge_check and {'commit', 'push'} <= set(allowed)):
        parser.error("--delivery-b1 须同时启用 --merge-check 和 --delivery-actions commit,push。")
    roots = args.codex_git_root or []
    if len(roots) > 1:
        parser.error("--codex-git-root 只能指定一次")
    chat_runtime.pin_chat_cli(resolve_codex_command, os.environ)
    with startup_server(args.port, allow_legacy=args.allow_legacy_upgrade,
                        codex_git_root=roots[0] if roots else None, delivery=delivery,
                        delivery_actions=allowed, merge_check=args.merge_check, delivery_b1=args.delivery_b1) as server:
        if delivery:
            print(f"Codex 本次只读查询已登记 {delivery.repo}，仅在逐条选中时生效。")
        if args.merge_check:
            print("合入条件检查已启用，仅在面板点选时读取，不执行合入。")
        if args.delivery_b1:
            print("已开放原 PR 关注。须在本机另行授权，关闭面板不中止任务，提交和推送须分别确认。")
        if allowed:
            print(f"本机 Git 交付面板已启用 {', '.join(allowed)}，请逐项核对并确认。仅在可信环境使用。")
        serve(server, args.port)


def serve(server, port):
    print(f"Agent 工作台已启动：http://127.0.0.1:{port}")
    print(f"共享数据库：{DB_PATH}")
    print(codex_root_notice(getattr(server, 'codex_root_status', 'unset')))
    deadline_state = '已启用' if collaboration_service().store.deadline_enabled else '已关闭'
    print(f"A4 回答期限：{deadline_state}；等待配置：{AGENT_A4_WAIT_SECONDS} 秒（用于新发布的问题）")
    print(getattr(collaboration_service(), 'parallel_notice', ''))
    print("按 Ctrl+C 停止。")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n正在关闭 Agent 工作台……")
    finally:
        stop_all_active_runs()


if __name__ == "__main__":
    main()
