"""The desktop owns startup preferences, never action approvals or credentials."""
import json
import os
import re
import sys
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from workbench.collaboration.production_deadline import DEFAULT_WAIT_SECONDS, utc_ms, validate_wait_seconds
from workbench.documents.common import atomic_json, canonical, read_json
from .continuity import checkpoints
from .existing import identity
from .settings import Features, directory, local_path, recorded_directory, separate


class DesktopDeadlineConflict(RuntimeError):
    """Closing the scanner would abandon existing deadlines."""


class StartupConflict(ValueError):
    """A validated form candidate which still requires explicit confirmation."""

    def __init__(self, profile, reason):
        self.profile = profile
        super().__init__(reason)


class CheckpointConflict(StartupConflict):
    """Files still match their identities, but the database state may have changed."""


def executable():
    python = Path(sys.executable).resolve()
    return python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python


def _history_binding(project):
    if os.environ.get("AGENT_TEXT_CHAT") != "1":
        return None
    try:
        binding = directory(os.environ.get("AGENT_TEXT_CHAT_ROOT"), "API 历史")
        separate(binding, project, Path(__file__).resolve().parents[2])
        return binding
    except (OSError, ValueError, RuntimeError):
        return None


@dataclass(frozen=True)
class StartupOptions:
    recovery: bool = True
    deadline: bool = True
    wait_seconds: int = DEFAULT_WAIT_SECONDS

    def __post_init__(self):
        if type(self.recovery) is not bool or type(self.deadline) is not bool:
            raise ValueError("启动开关设置无效。")
        try:
            validate_wait_seconds(self.wait_seconds)
        except ValueError:
            raise ValueError("等待时长须为有效的正整数秒数。") from None
        if utc_ms() + self.wait_seconds * 1000 > (1 << 63) - 1:
            raise ValueError("等待时长过长，计算出的截止时间超出数据库范围。")

    def environment(self):
        return {"AGENT_EXECUTION_RECOVERY": "1" if self.recovery else "0",
                "AGENT_A4_DEADLINE": "1" if self.deadline else "0",
                "AGENT_A4_WAIT_SECONDS": str(self.wait_seconds)}

    def with_overrides(self):
        env = self.environment()
        for name in env:
            if name in os.environ:
                env[name] = os.environ[name].strip()
        recovery = env["AGENT_EXECUTION_RECOVERY"]
        deadline = env["AGENT_A4_DEADLINE"] or "1"
        if recovery not in ("0", "1") or deadline not in ("0", "1"):
            raise ValueError("请将 AGENT_EXECUTION_RECOVERY 和 AGENT_A4_DEADLINE 设为 0 或 1。")
        try:
            return StartupOptions(recovery == "1", deadline == "1", int(
                env["AGENT_A4_WAIT_SECONDS"] or DEFAULT_WAIT_SECONDS))
        except ValueError:
            raise ValueError("请核对 AGENT_A4_WAIT_SECONDS，须为能计算截止时间的正整数秒数。") from None


@dataclass(frozen=True)
class Profile:
    project: str
    database: str
    port: int
    python: str
    project_id: tuple
    database_id: tuple
    checkpoint: str
    options: StartupOptions
    history: tuple | None = None
    version: int = 2
    features: Features | None = None
    origin: str | None = None

    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535:
            raise ValueError("端口应为 1 至 65535 的整数。")
        if self.version == 4:
            if self.origin not in ("managed", "existing") or self.origin == "managed" and not self.features:
                raise ValueError("无法确认工作台来源。")
        elif self.origin is not None:
            raise ValueError("启动记录与版本不匹配。")
        if self.features:
            self.features.check_layout(self.project, self.database, self.history)

    @classmethod
    def bind(cls, project, database, port):
        root = local_path(project)
        profile, _ = cls._bind(root, local_path(database), port, StartupOptions().with_overrides(),
                               history=_history_binding(root))
        return profile

    @classmethod
    def _bind(cls, root, db, port, options, **settings):
        if not root.is_dir() or not all((root / p).is_file() for p in ("AGENTS.md", "specs/README.md")):
            raise ValueError("请选择含 AGENTS.md 和 specs/README.md 的工作台项目。")
        if not db.is_file() or not db.stat().st_size:
            raise ValueError("请选择已有的非空工作台数据库，不会创建新库。")
        project_id, database_id = identity(root), identity(db)
        current, legacy = checkpoints(db)
        return cls(str(root), str(db), port, str(executable()), project_id, database_id,
                   current, options, **settings), legacy

    @classmethod
    def parse(cls, obj, *, defer_checkpoint=False):
        if (type(obj) is not dict or type(obj.get("version")) is not int or obj["version"] not in (2, 3, 4)
                or type(obj.get("options")) is not dict):
            raise ValueError("无法识别启动设置，请重新核对。")
        try:
            options = StartupOptions(**obj["options"])
            features = (Features.parse(**obj.get("features")) if obj["version"] == 3
                        or obj["version"] == 4 and obj.get("features") is not None else None)
        except TypeError:
            raise ValueError("无法识别启动选项。") from None
        expected = obj.get("checkpoint")
        if type(expected) is not str or not re.fullmatch("[a-f0-9]{64}", expected):
            raise ValueError("无法识别原库核对记录。")
        current, legacy = cls._bind(local_path(obj.get("project")), local_path(obj.get("database")),
                                    obj.get("port"), options, history=recorded_directory(obj.get("history")),
                                    version=obj["version"], features=features, origin=obj.get("origin"))
        saved = replace(current, checkpoint=expected)
        expected_shape = asdict(saved)
        if obj["version"] < 4:
            del expected_shape["origin"]
        if canonical(expected_shape) != canonical({"features": None, **obj}):
            raise ValueError("启动设置、解释器或原文件身份已改变，请重新核对。")
        saved._check_size()
        if not defer_checkpoint and expected not in (current.checkpoint, legacy):
            notice = ("数据库或日志与上次保存时的记录不一致，可能在退出后被修改或还原。"
                      "请核对项目、原库和历史目录，确认无误后再启动。")
            try:
                saved._check_options()
            except StartupConflict as exc:
                notice += "\r\n\r\n" + str(exc)
            raise CheckpointConflict(saved, notice)
        saved._check_options()
        # The child must compare the parent's value under the service lock.
        # The desktop passes on the normalized value even on a legacy match.
        return saved if defer_checkpoint else current

    def _check_options(self):
        if self.origin == "managed":
            return
        try:
            requested = self.options.with_overrides()
        except ValueError as exc:
            raise StartupConflict(self, f"{exc}\r\n请取消启动，清除或修正对应的环境变量后重开。") from None
        if requested != self.options:
            old = self.options.environment()
            changes = [f"{name}    设置 {old[name]}，终端 {value}"
                       for name, value in requested.environment().items() if value != old[name]]
            raise StartupConflict(self, "启动设置和终端环境不一致（1 为开启，0 为关闭）。\r\n"
                                  + "\r\n".join(changes) + "\r\n请取消启动，清除这些环境变量后重开，"
                                  "或在「日常启动」中手动改成终端值并确认。")

    def _check_size(self):
        # The existing private control channel has a bounded ASCII hello line.
        if len(json.dumps(asdict(self))) > 32000:
            raise ValueError("启动路径总长度过长，请使用较短的本机路径。")

    def _payload(self):
        data = asdict(self)
        if self.version < 4:
            del data["origin"]
        if self.version == 2:
            del data["features"]
        return data

    @classmethod
    def load(cls, path):
        return cls.parse(read_json(path, max_bytes=65536))

    def save(self, path, *, expected=None):
        if path.resolve() == Path(self.database) or path.resolve().is_relative_to(Path(self.project)):
            raise ValueError("桌面配置不可覆盖原数据库或写入项目目录。")
        if expected and canonical(read_json(path, max_bytes=65536)) != canonical(expected._payload()):
            raise ValueError("设置文件已在其他位置更改，未覆盖。请退出后重新核对。")
        self._check_size()
        atomic_json(path, self._payload())

    def finish(self, path, value):
        """Called under Controller.lock with the last successfully saved profile."""
        if type(value) is not str or not re.fullmatch("[a-f0-9]{64}", value):
            raise ValueError("无法识别退出时的原库核对记录。")
        updated = replace(self, checkpoint=value)
        updated.save(path, expected=self)
        return updated

    def service_options(self, stack):
        if self.features:
            return self.features.service_options(stack)
        return {"docs_enabled": Path(os.environ["AGENT_DOCS_SOURCE_ROOT"]) == Path(self.project)}

    def environment(self):
        env = os.environ.copy()
        if self.origin != "managed" and env.get("AGENT_BRIDGE_DB") and Path(env["AGENT_BRIDGE_DB"]) != Path(self.database):
            raise ValueError("环境指定的数据库与当前设置不同，请先核对。")
        if self.origin == "managed":
            # A new workspace never opts into host CLI discovery or inherited plugins.
            for name in list(env):
                if name.upper().startswith(("CODEX_", "DSH_", "GROK_", "OPENAI_", "XAI_", "DEEPSEEK_", "AGENT_")):
                    env.pop(name)
            env.update(CODEX_CLI=os.devnull, DSH_CLI=os.devnull, GROK_CLI=os.devnull)
        env["AGENT_BRIDGE_DB"] = self.database
        if self.features:
            self.features.apply(env, self.history)
        else:
            # V2 still needs an explicit opt-in from the original environment.
            env.setdefault("AGENT_DOCS_SOURCE_ROOT", self.project)
            if not self.history or self.history != _history_binding(Path(self.project)):
                env.pop("AGENT_TEXT_CHAT", None)
        self._check_options()
        env.update(self.options.environment())
        for key in ("AGENT_R6_READONLY_PARALLEL", "AGENT_R3_SAFE_RETRY"):
            env.pop(key, None)
        return env
