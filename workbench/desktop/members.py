"""Project-bound native Agent preferences, distinct from credentials and legacy CLI settings."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import mmap
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

from workbench.documents.common import atomic_json, checked_path, digest, read_json
from . import member_auth
from .activation import installation_gate
from .existing import _hold
from .member_command import CAPABILITIES
from .member_packages import MemberError, RELEASES, import_package, pin_program
from .settings import local_path, separate


_CLOSED = bytes(64)


def _publication(run):
    # Page-file backed, held open by the service for this one run only. If the
    # service is gone, a newly opened mapping contains zeros and grants nothing.
    return mmap.mmap(-1, len(_CLOSED), tagname="Local\\CoAgent.Members." + run)


def _nonce():
    return uuid.uuid4().hex


def _id(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{32}", value))


@dataclass(frozen=True)
class ProjectPolicy:
    files: str
    collaboration: bool
    revision: int
    confirmed: bool
    legacy: bool


def _checked_record(record):
    if (type(record) is not dict or set(record) != {
            "command", "stamp", "account", "verified", "generation", "files", "collaboration", "managed"}
            or not isinstance(record["stamp"], str) or not re.fullmatch("[a-f0-9]{64}", record["stamp"])
            or record["files"] not in ("none", "read", "write")
            or any(type(record[k]) is not bool for k in ("verified", "managed", "collaboration"))
            or any(record[k] is not None and not _id(record[k]) for k in ("account", "generation"))
            or (record["generation"] and not record["verified"])
            or (record["verified"] and not record["account"])):
        raise MemberError("成员记录异常，请核对工作区设置。")
    local_path(record["command"])
    return record


class MemberStore:
    """One parent UI and one server share this journal under the existing desktop/service locks.

    The service owns the live marker. Identity changes require the per-agent
    pin. Revocation only takes the short journal lock shared with each use.
    Readers require the exact published state digest.
    """
    def __init__(self, root, profile, *, publish=None):
        # The native UI delegates grant expansion to the service that owns
        # request admission. Revocation remains local even on a broken pipe.
        self._publish_change = publish
        self.profile = profile
        self.project = Path(profile.project)
        self.allow_files = not Path(profile.database).is_relative_to(self.project)
        self.binding = digest([os.path.normcase(str(self.project)), profile.project_id,
                               os.path.normcase(str(profile.database)), profile.database_id])
        self.root = checked_path(Path(root) / "members" / self.binding[:20])
        # DSH embeds the cwd in its session path. A compact, project-bound
        # generation avoids duplicating long project names and the full journal path.
        self.accounts = checked_path(Path(root) / "a")
        for location in (self.root, self.accounts):
            separate((str(location),), self.project, Path(profile.database))
        self.state = self.root / "members.json"
        self.marker = self.root / "run.json"
        self.enrollment = self.root / "managed.json"
        self._run = None
        self._published = None

    @contextmanager
    def _lock(self, name):
        if name != "journal" and name not in RELEASES:
            raise MemberError("不支持的 Agent。")
        with ExitStack() as stack:
            try:
                stack.enter_context(installation_gate(self.root / name))
            except ValueError:
                raise MemberError("该成员正在使用，请等待操作结束后再试。") from None
            yield

    def _read(self):
        if not self.state.exists():
            return dict(version=1, binding=self.binding, revision=0, managed=False, records={})
        state = read_json(self.state, max_bytes=65536)
        keys = {"version", "binding", "revision", "managed", "records"}
        if (type(state) is not dict or type(state.get("version")) is not int
                or state["version"] not in (1, 2)
                or set(state) != (keys | {"policy"} if state["version"] == 2 else keys)
                or state["binding"] != self.binding
                or type(state["revision"]) is not int or state["revision"] < 0
                or type(state["managed"]) is not bool or type(state["records"]) is not dict
                or set(state["records"]) - RELEASES.keys()):
            raise MemberError("项目成员设置无法核对。")
        for record in state["records"].values():
            _checked_record(record)
        if "policy" in state:
            policy = state["policy"]
            if type(policy) is not dict or set(policy) != {"files", "collaboration"}:
                raise MemberError("项目权限设置无法核对。")
            self._check_policy(**policy)
            if any(row["generation"] and any(row[k] != policy[k] for k in policy)
                   for row in state["records"].values()):
                raise MemberError("项目权限与已启用成员记录不符。")
        return state

    def _check_policy(self, files, collaboration):
        if type(collaboration) is not bool or not all(files in modes for modes in CAPABILITIES.values()):
            raise MemberError("当前程序不支持所选项目权限。")
        if files != "none" and not self.allow_files:
            raise MemberError("本项目内含工作台数据库，未开放文件操作。")

    def policy(self):
        state = self._read()
        self._live(state)
        settings = state.get("policy")
        legacy = settings is None and (state["managed"] or self.enrollment.exists())
        if not settings:
            # Only a preview. A first install can suggest development settings.
            # Unknown/legacy grants require an explicit decision before migration.
            settings = dict(files="write" if self.allow_files and not legacy else "none",
                            collaboration=not legacy)
        return ProjectPolicy(**settings, revision=state["revision"],
                             confirmed="policy" in state, legacy=legacy)

    @contextmanager
    def permission_gate(self):
        """Serialize one launch or tool operation against cross-process publication."""
        stop_at = time.monotonic() + 2
        with ExitStack() as stack:
            while True:
                try:
                    stack.enter_context(self._lock("journal"))
                    break
                except MemberError:
                    if time.monotonic() >= stop_at:
                        raise MemberError("仍有操作进行中，设置未更改，请稍后重试。") from None
                    time.sleep(.025)
            yield

    def set_policy(self, files, collaboration, *, expected):
        self._check_policy(files, collaboration)
        if self._publish_change is not None:
            prior = self.policy()
            if prior.revision != expected:
                raise MemberError("项目成员或权限已有变化，请重新打开设置。")
            levels = {"none": 0, "read": 1, "write": 2}
            if (levels[files] > (levels[prior.files] if prior.confirmed else 0)
                    or (collaboration and not (prior.confirmed and prior.collaboration))):
                return self._publish_change(agent=None, files=files, collaboration=collaboration,
                                            expected=expected, approval=self.approval(None))
        policy = dict(files=files, collaboration=collaboration)
        with self.permission_gate():
            state = self._read()
            run = self._live(state)
            if state["revision"] != expected:
                raise MemberError("项目成员或权限已有变化，请重新打开设置。")
            if state.get("policy") == policy:
                return False
            state.update(version=2, policy=policy)
            for agent, row in state["records"].items():
                if row["generation"]:
                    if files not in CAPABILITIES[agent]:
                        raise MemberError("已启用的成员不支持所选权限。")
                    row.update(policy)
            self._save(state, run)
            return True

    def _live(self, state):
        marker = read_json(self.marker, max_bytes=1024) if self.marker.exists() else {}
        if (not isinstance(marker, dict) or not _id(marker.get("run"))
                or marker.get("state") != digest(state) or (self._run and marker["run"] != self._run)):
            raise MemberError("成员设置尚未确认，请重新打开工作台核对。")
        with _publication(marker["run"]) as published:
            if published[:] != marker["state"].encode("ascii"):
                raise MemberError("本次成员授权未生效，请重新打开工作台核对。")
        return marker["run"]

    def _save(self, state, run, *, published=True):
        # Hold the journal lock throughout. Stop dispatch in the other process
        # *before* disk I/O, even if the first write fails or the UI crashes.
        with _publication(run) as live:
            live[:] = _CLOSED
            try:
                atomic_json(self.marker, {"run": run, "state": None})
            except OSError:
                # A full volume may still allow a same-directory rename. When
                # even that fails, the closed publication still wins over disk.
                if self.marker.exists():
                    self.marker.replace(self.root / "revoked.json")
                raise
            if published:
                state["revision"] += 1
            if state["managed"] and not self.enrollment.exists():
                atomic_json(self.enrollment, {"binding": self.binding})
            atomic_json(self.state, state, max_bytes=65536)
            fingerprint = digest(state)
            atomic_json(self.marker, {"run": run, "state": fingerprint})
            live[:] = fingerprint.encode("ascii")

    def configured(self):
        """Inspecting the management window or selecting a file cannot opt legacy users in."""
        return self.enrollment.exists() or self._read()["managed"]

    def preset_only(self):
        """Existing projects keep the legacy launch path until first explicit enable."""
        return getattr(self.profile, "origin", None) != "managed" and not self.configured()

    def begin_run(self):
        """Called only by the child after acquiring the exclusive database service lock."""
        with self._lock("journal"):
            state = self._read()
            self._run = _nonce()
            self._published = _publication(self._run)
            # An old or missing preference file cannot reactivate legacy discovery.
            state["managed"] |= self.enrollment.exists()
            # V6 builds do not report a stable account id across processes. Keep the
            # installation, but never reuse an uncertain identity after restart.
            for row in state["records"].values():
                row.update(generation=None, verified=False)
            self._save(state, self._run)

    def end_run(self):
        with self._lock("journal"):
            if self._run is None:
                raise MemberError("成员运行记录不一致。")
            try:
                # Leave an interrupted run unclean. Never republish its state.
                if self._published[:] == _CLOSED:
                    return
                state = self._read()
                self._live(state)
                self._published[:] = _CLOSED
                atomic_json(self.marker, {"run": None, "state": digest(state)})
            finally:
                self._published.close()
                self._published = self._run = None

    def _account(self, nonce):
        return checked_path(self.accounts / digest([self.binding, nonce])[:24])

    def _public(self, record):
        return dict(command=record["command"], home=str(self._account(record["account"])),
                    generation=record["generation"], files=record["files"],
                    collaboration=record["collaboration"])

    def snapshot(self):
        state = self._read()
        policy = state.get("policy", {})
        result = dict(revision=state["revision"], members={},
                      project_files=policy.get("files", "none"),
                      project_collaboration=policy.get("collaboration", False),
                      project_specs=policy.get("collaboration", False) and policy.get("files") != "none")
        if not state["managed"]:
            return result
        self._live(state)
        result["members"] = {agent: self._public(row) for agent, row in state["records"].items()
                             if row["generation"]}
        return result

    def details(self, agent):
        state = self._read()
        self._live(state)
        return state["records"].get(agent)

    def approval(self, agent):
        """Bind the native confirmation to one run, project revision and login.

        An inactive login can change without changing the dispatch revision.
        """
        state = self._read()
        return self._approval(state, agent, self._live(state))

    @staticmethod
    def _approval(state, agent, run):
        return digest([state["binding"], agent, run, state["revision"], state["records"].get(agent)])

    def _checked_run(self, state, agent, approval):
        run = self._live(state)
        if approval is not None and approval != self._approval(state, agent, run):
            raise MemberError("成员、登录或项目权限已有变化，请重新核对。")
        return run

    def _store(self, agent, record, run, *, expected=None, before_grant=None):
        with self._lock("journal"):
            state = self._read()
            if self._live(state) != run:
                raise MemberError("工作台已经重新启动，请重做本次操作。")
            if expected is not None and state["revision"] != expected:
                raise MemberError("项目权限已有变化，请重新核对。")
            before = state["records"].get(agent, {}).get("generation")
            if record is None:
                state["records"].pop(agent, None)
            else:
                state["records"][agent] = _checked_record(record)
                if record["generation"]:
                    selected = dict(files=record["files"], collaboration=record["collaboration"])
                    if "policy" in state and state["policy"] != selected:
                        raise MemberError("请按当前项目权限启用，或先调整项目权限。")
                    if "policy" not in state and any(row["generation"] and key != agent
                                                      for key, row in state["records"].items()):
                        raise MemberError("请先在项目权限控制中核对已有成员的权限。")
                    state.update(version=2, policy=selected)
                    state["managed"] = True
                    if before_grant is not None:
                        before_grant()
            # Inspecting or logging into a disabled member does not publish a new roster.
            self._save(state, run, published=before != (record or {}).get("generation"))

    @contextmanager
    def _changing(self, agent, busy, approval):
        with self._lock(agent), member_auth.identity_guard(self.root, agent):
            if busy(agent):
                raise MemberError("该成员有在途任务或退出未确认，请稍后再操作。")
            state = self._read()
            yield state["records"].get(agent), self._checked_run(state, agent, approval), state["revision"]

    def select(self, agent, selected, *, package=False, busy=lambda _: False, stop=lambda: False,
               approval=None):
        with self._changing(agent, busy, approval) as (old, run, revision):
            if old and old["generation"]:
                raise MemberError("请先停用此成员，再切换程序。")
            path = local_path(str(selected))
            if package:
                path = import_package(agent, path, self.root / "versions" / agent, stop)
            separate((str(path),), self.project, self.accounts)
            with pin_program(agent, path, cancelled=stop) as stamp:
                with tempfile.TemporaryDirectory(dir=self.root) as temp:
                    member_auth.probe(agent, path, Path(temp), stop)
                if stop():
                    raise MemberError("已取消。")
                if old and old["stamp"] == stamp and old["command"] == str(path):
                    return
                row = dict(command=str(path), stamp=stamp, account=None, verified=False,
                           generation=None, files="none", collaboration=False, managed=package)
                self._store(agent, row, run, expected=revision)

    @contextmanager
    def _program(self, agent, record, stop=lambda: False):
        if not record:
            raise MemberError("请先选择并检查程序。")
        with pin_program(agent, record["command"], record["stamp"], cancelled=stop):
            yield

    def login(self, agent, request, *, busy=lambda _: False, approval=None):
        with (self._changing(agent, busy, approval) as (row, run, revision),
              self._program(agent, row, request.stop.is_set)):
            if row["generation"]:
                raise MemberError("请先停用该成员并等待任务结束，再更换登录。")
            nonce = _nonce()
            home = self._account(nonce)
            member_auth.check_home(agent, home)
            home.mkdir(parents=True)
            row.update(verified=False, account=nonce)
            self._store(agent, row, run, expected=revision)
            if not request.authorize(agent, row["command"], home) or request.stop.is_set():
                raise MemberError("尚无可核实的账号登录回执，本次未启用。请检查厂商授权状态。")
            row["verified"] = True
            self._store(agent, row, run, expected=revision)

    def enable(self, agent, *, files=None, collaboration=None, expected=None,
               busy=lambda _: False, stop=lambda: False, approval=None):
        policy = self.policy()
        if files is None:
            files = policy.files if policy.confirmed else "none"
        if collaboration is None:
            collaboration = policy.collaboration if policy.confirmed else False
        self._check_policy(files, collaboration)
        with (self._changing(agent, busy, approval) as (row, run, revision),
              self._program(agent, row, stop)):
            if revision != policy.revision or (expected is not None and revision != expected):
                raise MemberError("项目权限已有变化，请重新核对。")
            if not row["verified"] or not self._account(row["account"]).is_dir():
                raise MemberError("账号未核实，请先登录。")
            if row["generation"]:
                if (row["files"], row["collaboration"]) == (files, collaboration):
                    return
                raise MemberError("请在项目权限控制中调整统一设置。")
            if stop():
                raise MemberError("已取消。")
            if self._publish_change is not None:
                # Keep the program and identity pinned until the service has
                # either refused the change or published the whole roster.
                self._publish_change(agent=agent, files=files, collaboration=collaboration,
                                     expected=revision, approval=approval or self.approval(agent))
                return
            row.update(generation=_nonce(), files=files, collaboration=collaboration)
            self._store(agent, row, run, expected=revision)

    def publish_approved(self, *, agent, files, collaboration, expected, approval, before_grant):
        """Service only, under the admission lock. Do not import identity data from the pipe."""
        if (not self._run or type(expected) is not int or (agent is not None and agent not in RELEASES)
                or not isinstance(approval, str) or not re.fullmatch("[a-f0-9]{64}", approval)):
            raise MemberError("无法核实成员授权。")
        self._check_policy(files, collaboration)
        state = self._read()
        run = self._checked_run(state, agent, approval)
        if state["revision"] != expected:
            raise MemberError("项目权限已有变化，请重新核对。")
        if agent is None:
            return self.set_policy(files, collaboration, expected=expected)
        row = state["records"].get(agent)
        if not row or row["generation"] or not row["verified"] or not self._account(row["account"]).is_dir():
            raise MemberError("本次登录或成员状态已有变化。")
        row.update(generation=_nonce(), files=files, collaboration=collaboration)
        self._store(agent, row, run, expected=expected, before_grant=before_grant)
        return True

    def _revoke(self, agent, approval, *, logout=False):
        # Never wait for a whole CLI run, a login callback, or the exit check
        # to stop new work. Keep identity files pinned by their original owner.
        if agent not in RELEASES:
            raise MemberError("不支持的 Agent。")
        with self.permission_gate():
            state = self._read()
            run = self._checked_run(state, agent, approval)
            row = state["records"].get(agent)
            if logout and (not row or not row["account"]):
                raise MemberError("未关联本次账号。")
            if not row:
                return None
            row["generation"] = None
            if logout:
                row["verified"] = False
            # Even a pending enable/login may still be holding the identity
            # lock. Invalidate its old approval before it can publish a grant.
            self._save(state, run)
            return self._approval(state, agent, run)

    @contextmanager
    def _after_revoke(self, agent, busy, approval, action):
        # Never take the long identity lock under the short journal lock.
        with ExitStack() as stack:
            try:
                change = stack.enter_context(self._changing(agent, busy, approval))
            except (MemberError, OSError, RuntimeError):
                raise MemberError(f"已请求停用，未{action}。请等待任务退出并重新核对成员状态。") from None
            yield change

    def disable(self, agent, *, forget=False, busy=lambda _: False, approval=None):
        revoked = self._revoke(agent, approval)
        if forget and revoked:
            with self._after_revoke(agent, busy, revoked, "解除关联") as (_, run, revision):
                self._store(agent, None, run, expected=revision)

    def logout(self, agent, *, busy=lambda _: False, stop=lambda: False, approval=None):
        revoked = self._revoke(agent, approval, logout=True)
        with self._after_revoke(agent, busy, revoked, "退出登录") as (row, run, revision):
            with self._program(agent, row, stop):
                home = self._account(row["account"])
                if not home.is_dir() or not member_auth.logout(agent, row["command"], home, stop):
                    raise MemberError("已停用，退出状态待确认。请在厂商账号管理中核对授权。")
                row["account"] = None
                self._store(agent, row, run, expected=revision)

    @contextmanager
    def pin(self, agent, generation):
        """Consumer must retain this context through confirmed process exit."""
        with self._lock(agent):
            row = self.details(agent)
            if not row or not generation or row["generation"] != generation:
                raise MemberError("成员未启用或授权已变化，请刷新后重新选择。")
            with self._program(agent, row), ExitStack() as stack:
                home = self._account(row["account"])
                for parent in (*reversed(home.parents), home, home / "client"):
                    _hold(stack, parent, True)
                yield self._public(row)
