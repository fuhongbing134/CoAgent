"""Desktop-only adapter between native member grants and the existing execution ledger."""
from contextlib import closing, contextmanager, ExitStack
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
import sqlite3
import sys
import tempfile

from workbench.documents.common import digest, strict_json
from workbench.execution.execution_tracking import SessionIdentity
from .activation import installation_gate
from .existing import identity
from .members import MemberStore, MemberError
from .member_auth import environment

_ADAPTERS = {"codex": "codex", "deepseek-harness": "dsh", "grok": "grok"}
_VENDORS = {"codex": "OpenAI", "deepseek-harness": "DeepSeek", "grok": "xAI"}


def task_access(audience, agent, role, context):
    """Resolve capabilities separately from mandatory evidence for planned work."""
    from workbench.adapters.member_files import checked_targets
    if role not in ('ordinary', 'collaborator'):
        return 'none', (), ()
    mode = audience.mode_for(agent)
    if role == 'ordinary':
        if len(audience.members) > 1 and mode == 'write':
            mode = 'read'
        return mode, (), ()
    if not audience.on_demand:
        return mode, (), ()
    writes = checked_targets(getattr(context, 'member_file_targets', ()))
    reads = checked_targets(getattr(context, 'member_read_targets', ()))
    if (writes and mode != 'write') or (reads and mode == 'none'):
        raise MemberError('分工超出当前项目或对话文件权限。')
    return ('read' if mode == 'write' and not writes else mode), writes, reads


def file_instruction(execution):
    mode = execution.member_files_mode
    if not execution.member_audience.on_demand:
        if mode == 'none':
            return ''
        required = ('本轮需 read_file 读取原文，禁止修改。' if mode == 'read' else
                    '本轮需 create_file 新建或先 read_file 再 edit_file 写入完整内容。')
    elif execution.member_role in ('entry', 'owner', 'final'):
        return ''  # Project rules have their own purpose and instructions.
    elif mode == 'none':
        return '没有项目文件工具，可以讨论用户提供的文字。不能声称已访问或修改文件。\n'
    else:
        required = ('按用户要求和上下文决定是否需要文件工具，普通问答不用工具。'
                    '遵守用户要求的不读、只分析、不修改等限制。目标不明确时先澄清。')
        if execution.member_role == 'collaborator' and getattr(execution, 'member_read_targets', ()):
            required = ('当前分工的「本次读取」尚待执行。仅在用户允许且目标明确时，'
                        '对每个指定读取目标调用 read_file，参数 path 使用分工中的原相对路径。'
                        '请核对返回的原文。历史、工具列表和自己推测的内容均不能代替本次读取。'
                        '如有冲突、工具不可用或未读到，请如实报告受阻。')
        if mode == 'read':
            required += '只能读取，不能修改。'
            if execution.member_role == 'ordinary' and len(execution.member_scope) > 1:
                required += '多人普通发送不能写入，如需改动请提示单选一人或发起协作。'
        else:
            required += ('文件名、替换范围或新内容有歧义时，先问清楚，不能猜测后写入。'
                         '需要时用 create_file 新建，修改前先 read_file，再 edit_file 写完整内容。')
    return ('仅使用 workbench_files 的项目内相对路径。' + required +
            '仅执行获准的操作，失败时立即停止，不得编造文件结果。\n')


def _matches_registration(db, agent, *, required=False):
    row = db.execute("SELECT name,vendor FROM agents WHERE agent_id=?", (agent,)).fetchone()
    if required and row is None:
        raise MemberError("已有成员登记缺失，请等待任务结束后重新核对。")
    if row is not None:
        name = {"codex": "Codex", "deepseek-harness": "DeepSeek Harness", "grok": "Grok"}[agent]
        if any(not isinstance(value, str) or value.strip().casefold() != expected.casefold()
               for value, expected in zip(row, (name, _VENDORS[agent]))):
            raise MemberError("已有同一成员标识的名称或厂商与本次不符。请核对原登记，未覆盖原记录。")


def verify_registration(profile, agent):
    """Check the original registration before the settings surface records a grant."""
    path = Path(profile.database)
    try:
        if identity(path) != profile.database_id:
            raise MemberError("无法核对原库身份，未启用成员。")
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            _matches_registration(db, agent)
    except (OSError, sqlite3.Error):
        raise MemberError("无法读取原有成员登记，请确认数据库可用后再试。") from None


@dataclass
class Grant:
    access: object
    agent: str
    revision: str
    row: dict
    temp: Path
    room_revision: int | None = None
    session_scope: tuple = ()

    def bind_session(self, execution):
        """Freeze the effective permissions before resolving a native thread."""
        if execution.member_audience.on_demand:
            self.room_revision = execution.member_audience.room_revision
            role = execution.member_role
            # Collaborators receive only the material prepared for their call.
            invocation = None if role == 'ordinary' else execution.token.run_id
            self.session_scope = (role, execution.member_files_mode, invocation)

    @property
    def identity(self):
        config = self.row if self.room_revision is None else [
            self.row, self.revision, self.room_revision, self.session_scope]
        return SessionIdentity(_ADAPTERS[self.agent], self.row["generation"],
                               digest(config), self.access.store.binding)

    @property
    def evidence_reference(self):
        return self.row["generation"]

    def verify(self, program, cwd):
        access = self.access
        if (Path(cwd) != access.project or identity(access.project) != access.profile.project_id
                or Path(program) != Path(self.row["command"])
                or access.current(self.agent, self.revision) != self.row):
            raise MemberError("项目、成员程序或授权已变化，本次已停止。")

    def configure(self, agent, cwd, program, env):
        if agent != self.agent:
            raise MemberError("本次成员与会话不匹配。")
        self.verify(program, cwd)
        env.clear()
        env.update(environment(agent, Path(self.row["home"])))
        for key in ("TEMP", "TMP", "TMPDIR"):
            env[key] = str(self.temp)
        self.expected = dict(env)
        return self

    @property
    def working_folder(self):
        if self.agent in ("deepseek-harness", "grok"):
            return Path(self.row["home"]) / "work"
        return self.temp / "work"

    def check_launch(self, command, cwd, env):
        self.verify(command[0], self.access.project)
        if Path(cwd) != self.working_folder:
            raise MemberError("命令目录与本次隔离环境不符。")
        if self.expected != env or tuple(command) != self.arguments:
            raise MemberError("本次运行参数发生变化。")


@dataclass(frozen=True)
class ReceiptAuthority:
    """Host-only identity retained until the business receiver commits."""
    grant: Grant
    audience: object
    room: str
    run_id: str
    invocation: tuple
    role: str
    stopped: Callable[[], bool]

    @contextmanager
    def hold(self):
        # Same order as permission(). Never wait for publication under SQLite.
        from workbench.storage.shared_rooms import permission_lock
        with permission_lock, ExitStack() as stack:
            try:
                stack.enter_context(self.grant.access.store.permission_gate())
            except (OSError, MemberError):
                # Only rejection can commit when the journal is unavailable.
                yield False
            else:
                yield True

    def permits(self, db, attempt):
        from workbench.collaboration import member_scope
        if (not attempt or self.stopped() or self.room != attempt['conversation_id']
                or self.run_id != attempt['run_id'] or self.role != attempt['role']
                or self.grant.agent != attempt['agent_id']
                or self.invocation != (attempt['job_id'], attempt['call_id'], attempt['original_task_id'])):
            return False
        access = self.grant.access
        try:
            # Re-read the published project generation even if the UI cache is stale.
            self.grant.verify(self.grant.row['command'], access.project)
            return self.audience == member_scope.for_job(
                db, access.w.DESKTOP_MEMBERS, attempt['job_id'], expected_room=self.room)
        except (ValueError, OSError, sqlite3.Error, TypeError, KeyError):
            return False


class ProjectAccess:
    def __init__(self, directory, profile, workbench):
        self.profile = profile
        self.project = Path(profile.project)
        self.store = MemberStore(directory, profile)
        self.w = workbench
        self.rows = {}
        self._published_snapshot = None

    def begin(self):
        self.store.begin_run()
        self.refresh()

    def end(self):
        self.store.end_run()

    @contextmanager
    def writer(self, execution):
        # The OS releases the mutex after an abrupt exit. Keep a separate
        # on-disk marker until we also have positive process-tree evidence.
        parent = self.store.root.parents[1] / "writers"
        from workbench.documents.common import checked_path
        checked_path(parent).mkdir(exist_ok=True)
        marker = parent / digest(self.profile.project_id)
        with ExitStack() as stack:
            try:
                stack.enter_context(installation_gate(self.project))
                with marker.open("x", encoding="ascii") as out:
                    out.write(execution.token.run_id)
            except (OSError, ValueError):
                raise MemberError("本项目有其他写入或上次退出待核实，未继续修改文件。") from None
            try:
                yield
            finally:
                if (not getattr(execution, "member_write_uncertain", False)
                        and (execution.process is None or getattr(execution.result, "exit_evidence", None) == "confirmed")):
                    marker.unlink()

    def _version(self, snapshot):
        return digest([self.store.binding, snapshot])

    def _suspend_dispatch(self):
        """Close legacy discovery before the first durable change, including failed writes."""
        w = self.w
        w.DESKTOP_MEMBERS = dict(revision="pending", members=[], generations={}, collaboration=[])
        w.DESKTOP_ACCESS = self
        from workbench.storage import shared_rooms
        shared_rooms.bind(self.store.binding)
        w.SESSION_CONFIGURATION_RESOLVER = _reject_unbound
        self.rows = {}
        self._published_snapshot = None

    def publication_target(self, change):
        """Limit retained-owner checks only for a member joining an existing policy.

        First enrollment and policy changes affect the whole project. The
        journal rechecks the approval and revision again at publication.
        """
        previous = self._published_snapshot
        current = self.w.DESKTOP_MEMBERS
        if (change["agent"] is None or previous is None or self.w.DESKTOP_ACCESS is not self
                or not current or current["revision"] != self._version(previous)
                or previous["revision"] != change["expected"] or not self.store.configured()):
            return None
        policy = self.store.policy()
        published = previous["project_files"], previous["project_collaboration"]
        if (not policy.confirmed or policy.revision != previous["revision"]
                or (policy.files, policy.collaboration) != published
                or (change["files"], change["collaboration"]) != published):
            return None
        return change["agent"]

    def publish_member(self, change):
        """Commit an approved expansion and refresh before admitting any new request."""
        if change["agent"] is not None:
            verify_registration(self.profile, change["agent"])
        changed = self.store.publish_approved(**change, before_grant=self._suspend_dispatch)
        self.refresh()
        return changed

    def refresh(self):
        """Called only before opening admission or with the desktop admission gate held."""
        w = self.w
        if w.DESKTOP_MEMBERS is None and self.store.preset_only():
            return
        self._suspend_dispatch()
        snapshot = self.store.snapshot()
        rows = snapshot["members"]
        if rows:
            path = Path(self.profile.database)
            if identity(path) != self.profile.database_id:
                raise MemberError("原库身份发生变化。")
            with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True, timeout=1)) as db, db:
                when = datetime.now(timezone.utc).isoformat()
                for key in rows:
                    db.execute("""INSERT INTO agents (agent_id,name,vendor,model,role,registered_at,last_seen)
                                  VALUES (?,?,?,?,?,?,?) ON CONFLICT(agent_id) DO NOTHING""",
                               (key, w.AGENT_LABELS[key], _VENDORS[key], "default", "assistant", when, when))
                    _matches_registration(db, key)
        self._publish(snapshot)

    @staticmethod
    def _restricted(before, after):
        # Compare the full policy and each retained identity. A matching name
        # alone cannot authorize re-enrollment or a new login during execution.
        levels = {"none": 0, "read": 1, "write": 2}
        if after["revision"] <= before["revision"]:
            return after == before
        if (levels[after["project_files"]] > levels[before["project_files"]]
                or after["project_collaboration"] > before["project_collaboration"]
                or after["project_specs"] > before["project_specs"]):
            return False
        for agent, row in after["members"].items():
            old = before["members"].get(agent)
            if (not old or levels[row["files"]] > levels[old["files"]]
                    or row["collaboration"] > old["collaboration"]
                    or row != dict(old, files=row["files"], collaboration=row["collaboration"])):
                return False
        return True

    def refresh_restrictions(self):
        """Busy service: publish a non-expanding roster, without registering anyone."""
        previous = self._published_snapshot
        current = self.w.DESKTOP_MEMBERS
        if (previous is None or self.w.DESKTOP_ACCESS is not self
                or not current or current["revision"] != self._version(previous)):
            return False
        with self.store.permission_gate():
            snapshot = self.store.snapshot()
            if not self._restricted(previous, snapshot):
                return False
            path = Path(self.profile.database)
            if identity(path) != self.profile.database_id or identity(self.project) != self.profile.project_id:
                return False
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=.25)) as db:
                db.execute("BEGIN")
                for agent in snapshot["members"]:
                    _matches_registration(db, agent, required=True)
            self._publish(snapshot)
            return True

    def _publish(self, snapshot):
        from .member_command import CAPABILITIES
        rows = snapshot["members"]
        allowed = not Path(self.profile.database).is_relative_to(self.project)
        files = {a: r["files"] if allowed and r["files"] in CAPABILITIES[a] else "none"
                 for a, r in rows.items()}
        self.rows = rows
        self._published_snapshot = snapshot
        self.w.DESKTOP_MEMBERS = dict(
            revision=self._version(snapshot), files=files,
            project_files=snapshot.get('project_files', 'none'),
            project_collaboration=snapshot.get('project_collaboration', False),
            project_specs=snapshot.get('project_specs', False),
            members=[agent for agent in _ADAPTERS if agent in rows],
            generations={a: r["generation"] for a, r in rows.items()},
            collaboration=[a for a, r in rows.items() if r["collaboration"]])

    def current(self, agent, revision):
        snapshot = self.store.snapshot()
        row = snapshot["members"].get(agent)
        if not row or revision != self._version(snapshot) or row != self.rows.get(agent):
            raise MemberError("本次授权或成员名单已变化，请在 Agent 管理中核对后再发送。")
        return row

    @contextmanager
    def worker(self, run):
        execution, agent = run["execution"], run["agent_id"]
        revision = getattr(execution, "member_revision", None)
        row = self.current(agent, revision)
        if run.get("delivery") or execution.parallel_launch_gate is not None:
            raise MemberError("本次成员授权不包含 GitHub 交付或受限并行。")
        with self.store.pin(agent, row["generation"]) as held, tempfile.TemporaryDirectory(
                dir=self.store.root, prefix="call-") as temp:
            if held != row:
                raise MemberError("成员授权已变化。")
            grant = Grant(self, agent, revision, row, Path(temp))
            grant.bind_session(execution)
            grant.verify(row["command"], execution.working_directory)
            execution.member_grant = grant
            try:
                yield
            finally:
                execution.member_grant = None

    @contextmanager
    def permission(self, run):
        """Synchronize a single operation with room changes and native publication."""
        from workbench.collaboration import member_scope
        from workbench.storage.shared_rooms import permission_lock
        execution = run['execution']
        grant = execution.member_grant
        with permission_lock, self.store.permission_gate():
            grant.verify(grant.row['command'], execution.working_directory)
            try:
                with closing(self.w.connect_workbench(timeout=1)) as db:
                    member_scope.recheck(db, run['conversation_id'], self.w.DESKTOP_MEMBERS,
                                         execution.member_audience)
            except sqlite3.Error:
                raise MemberError('无法核对对话权限，本次未操作。') from None
            if execution._stop_requested():
                raise MemberError('任务已停止，本次未操作。')
            yield

    def _authorize(self, run, stack):
        from workbench.adapters.member_files import checked_targets
        execution = run['execution']
        specs = execution.member_spec_targets
        writes = execution.member_file_targets
        assigned = set(writes) | set(execution.member_read_targets)
        pending = set()

        @contextmanager
        def authorize(operation, args):
            path, = checked_targets([args.get('path') if isinstance(args, dict) else None])
            if specs and path not in specs:
                raise MemberError('只能查阅本次授权的项目规范。')
            if assigned and path not in assigned:
                raise MemberError('目标不在本次分工内。')
            if operation != 'read_file':
                if (execution.member_files_mode != 'write'
                        or (writes and path not in writes) or path.casefold() in pending):
                    raise MemberError('未授权或重复写入。')
                if not pending:
                    # A stop can arrive before the claim or while acquiring it.
                    # permission() rechecks after the claim for every operation.
                    if execution._stop_requested():
                        raise MemberError('本次写入已取消。')
                    stack.enter_context(self.writer(execution))
                pending.add(path.casefold())
            with self.permission(run), ExitStack() as gate:
                if execution.member_role == 'ordinary':
                    # Permission may have been checked before a concurrent stop
                    # won the same effect gate. Hold it through the file action.
                    gate.enter_context(execution.effect_gate)
                    if execution._stop_requested():
                        raise MemberError('任务已停止，本次未操作。')
                else:
                    # The durable stop can precede the async process cancellation.
                    # Lock order matches native resume. Never consume a second resume.
                    try:
                        gate.enter_context(execution.tracker.collaboration_file_guard(execution.token))
                    except (sqlite3.Error, RuntimeError, ValueError, OSError):
                        raise MemberError('无法确认协作仍可执行，本次未操作。') from None
                try:
                    yield
                except (OSError, ValueError):
                    # Only the actual read, after the target, grant and stop checks.
                    # The broker also rejects malformed arguments inside this scope.
                    if specs and operation == 'read_file' and set(args) == {'path'}:
                        execution.spec_read_failed = path
                    raise
        return authorize

    @contextmanager
    def command(self, run, command, opts):
        from .member_command import restrict, CAPABILITIES
        from . import member_channel
        from workbench.adapters import member_files
        execution, agent = run["execution"], run["agent_id"]
        grant = execution.member_grant
        if grant is None or grant is not getattr(execution, "session_configuration", None):
            raise MemberError("身份待核实，禁止启动。")
        role = getattr(execution, "member_role", None)
        files = getattr(execution, "member_files_mode", "none")
        specs = member_files.checked_targets(getattr(execution, "project_spec_paths", ()))
        if specs:
            if (role not in ("entry", "owner") or not execution.member_audience.project_specs
                    or any(not p.startswith('specs/') or not p.lower().endswith('.md') for p in specs)):
                raise MemberError("规范文件范围不符，未开放工具。")
            files = execution.member_files_mode = "read"
        execution.member_spec_targets = specs
        allowed = execution.member_audience.mode_for(agent) if specs or role in ("ordinary", "collaborator") else "none"
        if (files not in CAPABILITIES[agent] or files != "none"
                and not (allowed == files or allowed == "write" and files == "read")):
            raise MemberError("该版本无法核实文件权限，请先停用并调整授权。")
        with ExitStack() as writers, ExitStack() as channel:
            broker = None
            slot = getattr(execution, 'c_slot', None)
            if (slot is None and getattr(execution, 'receipt_trace', None)
                    and (role == 'collaborator' or getattr(execution, 'review_items', ()))):
                from workbench.collaboration.review_results import Review
                authority = ReceiptAuthority(
                    grant, execution.member_audience, run['conversation_id'], execution.token.run_id,
                    execution.spec_invocation[:3], role, execution._stop_requested)
                if role == 'owner':
                    opts['private_output'] = True
                    execution.review_claim = Review(authority, 'owner', candidates=execution.review_items)
                else:
                    execution.review_authority = authority
            if slot is not None or files != "none":
                if Path(self.profile.database).is_relative_to(self.project):
                    raise MemberError("项目内含工作台数据库，不能启用文件工具。")
                target = grant.temp / "receipts"
                if slot is not None:
                    from .result_trial import broker_command
                    slot.current()
                    if specs or agent != slot.contract.agent:
                        raise MemberError('本次交接身份或权限不符。')
                    opts['private_output'] = True
                    execution.receipt_authority = ReceiptAuthority(
                        grant, execution.member_audience, run['conversation_id'], execution.token.run_id,
                        execution.spec_invocation[:3], role, execution._stop_requested)
                    slot.authorize = lambda: self.permission(run)
                if files != 'none':
                    target.mkdir()
                address = channel.enter_context(member_channel.serve(
                    execution, self.project, target, files, self._authorize(run, writers)))
                if slot is not None:
                    broker = broker_command(address, slot.contract)
                else:
                    broker = [sys.executable, "-I", "-B", str(Path(member_files.__file__).resolve()),
                              address, str(self.project), str(target), files]
            if grant.expected != opts["env"]:
                raise MemberError("本次成员运行环境已变化。")
            extra = {'contract': slot.contract} if slot is not None else {}
            command = restrict(agent, list(command), opts["env"], self.project, files, broker, **extra)
            if agent == "grok":
                # Grok resumes in the initial session folder. A discarded
                # per-request folder makes even a correctly bound ID unusable.
                from workbench.documents.common import checked_path
                work = checked_path(grant.working_folder)
                work.mkdir(exist_ok=True)
                if any(work.iterdir()) or work.is_relative_to(self.project):
                    raise MemberError("原生会话工作目录已变化。")
                command[command.index("--cwd") + 1] = str(work)
            grant.expected = dict(opts["env"])
            opts["cwd"] = grant.working_folder
            grant.arguments = tuple(command)
            with self.permission(run):
                grant.check_launch(command, opts["cwd"], opts["env"])
            # Creation and native resume are separate. Revalidate after
            # creation, immediately around the actual Windows resume call.
            execution.member_resume_gate = lambda: self.permission(run)
            try:
                yield command
            finally:
                execution.member_resume_gate = None
                # An interrupted close or receipt check must not release a claimed writer.
                if files == 'write':
                    execution.member_write_uncertain = True
                if broker:
                    channel.close()
                if slot is not None:
                    slot.close()
                if files != "none":
                    try:
                        rows = member_files.receipts(target)
                        if role == 'ordinary' or files == 'write':
                            observed = vars(execution).pop('member_tool_events', None)
                            if observed != rows:
                                raise ValueError('Inconsistent file journal')
                    except ValueError:
                        rows = [{"status": "unknown"}]
                    if (getattr(execution.result, "exit_evidence", None) != "confirmed"
                            or getattr(execution, 'member_channel_failed', False)):
                        rows.append({"status": "unknown"})
                    execution.member_write_uncertain = any(r["status"] == "unknown" for r in rows)
                    if role == 'ordinary' and not execution.member_write_uncertain:
                        execution.member_verified_events = tuple((r['operation'], r['status']) for r in rows)
                    if specs:
                        execution.project_spec_reads = tuple((r["path"], r["after"]) for r in rows
                                                             if r["status"] == "read")
                        rows = [r for r in rows if r["status"] != "read"]
                    execution.member_files = rows


# Diagnostic parsing is optional. Oversized streams retain the generic advice.
_MAX_ERROR_STREAM_BYTES = 1024 * 1024


def _client_error_kind(result):
    """Accept only a terminal, typed client error. Never search prose or stderr."""
    # Some clients emit intermediate errors and then recover. An error buried
    # in a successful stream, or text supplied by a model, proves no cause.
    if result.outcome != "failed" or not result.returncode or result.error_type:
        return None
    raw = result.stdout
    if len(raw) > _MAX_ERROR_STREAM_BYTES:
        return None
    try:
        event = strict_json(raw.rstrip(b"\r\n").rsplit(b"\n", 1)[-1].decode("utf-8"))
    except (ValueError, RecursionError):
        return None
    if not isinstance(event, dict) or event.get("type") not in ("error", "turn.failed"):
        return None
    # Treat ambiguous or differently scoped events (e.g. tool failures)
    # as unknown, even if they contain a familiar code somewhere.
    if "error" in event:
        error = event["error"]
        if (event.keys() - {"type", "error", "message"} or not isinstance(error, dict)
                or error.keys() - {"code", "message"}):
            return None
    elif event.keys() <= {"type", "code", "message"}:
        error = event
    else:
        return None
    code = error.get("code")
    if code in ("authentication_error", "invalid_token", "token_expired"):
        return "auth"
    if code in ("network_error", "connection_error", "connection_timeout"):
        return "network"
    return None


def _ordinary_failure(execution):
    """A failed answer is local to one member and never authorizes a replay."""
    result = getattr(execution, "result", None)
    if ((result is None and getattr(execution, "process", None) is not None)
            or (result is not None and result.exit_evidence not in ("not_started", "confirmed"))):
        return ("该成员退出未确认。工作台未自动重发。请等待任务结束，核对已有答复、文件变动和用量。"
                "若提示持续，请保留现场并核对运行状态，勿重复发送。")

    validation = getattr(execution, "session_validation", None)
    conflict = getattr(validation, "status", None) == "invalid"
    review = conflict or getattr(execution, "session_review_required", False)
    kind = None
    if review:
        reason = "该成员的会话不一致。" if conflict else "该成员的会话待核对，暂不能继续使用。"
    elif result is None:
        reason = "未能确认本次调用。请核对成员名单和对话权限，并在「Agent 管理」检查程序、登录及项目授权。"
    elif result.exit_evidence == "not_started":
        reason = ("该成员程序启动失败。请等在途任务结束并确认退出，在「Agent 管理」停用该成员，"
                  "再点「重新检查」。核对程序和登录后可点「在此项目启用」。")
    elif getattr(execution, "dispatch_error", None):
        reason = "该成员的运行配置或会话未通过核对。请检查项目授权、程序和原对话。"
    elif result.outcome == "timeout":
        reason = "该成员执行超时。请核对网络和服务状态。"
    else:
        kind = _client_error_kind(result)
        if kind == "auth":
            reason = "客户端报告认证异常。"
        elif kind == "network":
            reason = "客户端报告连接异常。请检查网络和服务状态，等待连接恢复。"
        else:
            reason = "该成员未返回可确认的答复，原因未确定。请检查网络和「Agent 管理」中的官方登录状态。"

    reason += "工作台未自动重发。请先核对已有答复、文件变动和用量。"
    if review or kind == "auth":
        reason += ("请核对原账号。如登录已失效，等在途任务结束后，在「Agent 管理」停用该成员，"
                   "完成「官方登录」并在此项目启用。")
    # Even the first failed call can leave an observed ID awaiting validation.
    existing = getattr(getattr(execution, "session_claim", None), "expected_id", None)
    observed = getattr(validation, "actual_id", None)
    if review or ((existing or observed) and not validation.normal_completion):
        reason += "如需继续，请新建共享对话，确认成员后只发送仍需处理的内容。"
    return reason


def file_outcome(execution, text, status):
    """A successful process is not evidence that a requested file operation happened."""
    if status == "failed" and getattr(execution, "member_role", None) == "ordinary":
        text = _ordinary_failure(execution)
    mode = getattr(execution, "member_files_mode", "none")
    rows = getattr(execution, "member_files", None)
    optional = getattr(getattr(execution, 'member_audience', None), 'on_demand', False)
    if mode == "none" and not rows:
        return text, status
    if rows is None:
        rows = [{"status": "unknown"}]
    labels = {"read": "已读取", "created": "已创建并复读", "edited": "已修改并复读",
              "unchanged": "内容相同，未写入", "refused": "拒绝操作", "unknown": "结果待核对"}
    observed = {row["status"] for row in rows}
    successful = {"created", "edited", "unchanged"}
    if optional:
        reads = {r['path'] for r in rows if r['status'] == 'read'}
        writes = {r['path'] for r in rows if r['status'] in successful}
        required = set(execution.member_file_targets)
        sufficient = (observed <= successful | {'read'} and (not writes or mode == 'write')
                      and set(execution.member_read_targets) <= reads and required <= writes
                      and (execution.member_role != 'collaborator' or writes == required))
        if sufficient and not rows:
            return text, status
    else:
        sufficient = ((mode == "read" and observed == {"read"})
                      or (mode == "write" and bool(successful & observed)
                          and observed <= successful | {"read"}))
    notes = [labels.get(r["status"], "结果待核对") + " " + r.get("path", "") for r in rows]
    if len(notes) > 20:
        notes = notes[:20] + [f"另有 {len(notes)-20} 项操作"]
    if observed & {'created', 'edited'}:
        notes.append('实际改动未自动回退')
    guidance = ''
    if not sufficient:
        from workbench.adapters.member_files import EDIT_CONDITION, WRITE_CHECK
        if mode == 'write' and 'unknown' in observed:
            guidance = '不能确认任务完成。' + WRITE_CHECK
        elif any(r['status'] == 'refused' and r.get('operation') == 'edit_file' for r in rows):
            guidance = '不能确认任务完成。' + EDIT_CONDITION
        else:
            guidance = "未取得本次所需的完整文件回执，不能确认任务完成。请核对原文件。"
        if status == "completed":
            # journal stops at the first refusal. Successful spec reads have
            # already been separated; a second denial or unknown is ambiguous.
            failed = getattr(execution, 'spec_read_failed', None)
            if (failed and len(rows) == 1 and observed == {'refused'}
                    and rows[0]['operation'] == 'read_file' and rows[0]['path'] in ('', failed)):
                execution.spec_read_rejected = True
            if optional and execution.member_role == "collaborator":
                execution.member_file_evidence_missing = True
            status = "failed"
    note = "工作台文件核对　" + "、".join(notes)
    if guidance:
        note += "\n" + guidance
    if execution.member_role == "collaborator" and status == "completed":
        # The presentation layer adds this before the visible text only; preserve
        # the original protocol bytes consumed by the collaboration service.
        execution.member_file_note = note
    else:
        text += "\n\n" + note
    return text, status


def _reject_unbound(*args, **kwargs):
    raise MemberError("缺少本次成员授权。")
