"""Desktop startup selections. No CLI invocation, database writes or action grants."""
from dataclasses import asdict, dataclass
import os
from pathlib import Path
import re
import stat

from workbench.delivery.local_guard import check_text
from workbench.delivery.reader import LOGIN, Registration, Unavailable
from workbench.documents.common import digest
from workbench.execution.local_directory import local_scope
from .existing import guard_history, identity


CLI_NAMES = {"codex": "CODEX_CLI", "dsh": "DSH_CLI", "grok": "GROK_CLI"}
ACTIONS = {"branch": "创建开发分支", "commit": "本地提交", "push": "推送", "pr": "创建 PR"}


def _public_text(value):
    if type(value) is not str or not value.isprintable():
        raise ValueError("请填写单行设置。")
    try:
        check_text(value.encode())
    except Unavailable:
        raise ValueError("启动设置不能包含密钥或凭据。") from None


def local_path(value):
    _public_text(value)
    path = Path(value)
    if (not path.is_absolute() or len(path.drive) != 2 or ".." in path.parts
            or ":" in value[2:] or '"' in value):
        raise ValueError("请选择本机绝对路径。")
    return path


def cli_path(value):
    """Only a file chosen on a fixed local drive, never a command line."""
    path = local_path(value)
    if path.suffix.lower() not in (".exe", ".cmd", ".bat") or any(c in value for c in '%&|^<>'):
        raise ValueError("只接受本机程序路径，请勿输入命令参数。")
    return path


def cli_available(path):
    if not local_scope(str(path.parent)):
        return False
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
    except OSError:
        return False


def directory(value, label):
    path = local_path(value)
    try:
        key = identity(path)
        if path.is_dir():
            return (str(path), *key)
    except (OSError, ValueError):
        pass
    raise ValueError(f"请为{label}选择已有的本机目录，不能使用链接。")


def recorded_directory(value):
    if value is None:
        return None
    if (type(value) not in (list, tuple) or len(value) != 3
            or not all(type(n) is int and n >= 0 for n in value[1:])):
        raise ValueError("无法识别目录身份。")
    local_path(value[0])
    return tuple(value)


def separate(root, *others):
    if not root:
        return
    path = Path(root[0])
    for other in others:
        if other and (path.is_relative_to(other) or Path(other).is_relative_to(path)):
            raise ValueError("请为资料数据和 API 历史选择各自独立的目录，避开项目、程序及工作台数据。")


def _registration(root, repo, account):
    try:
        return Registration.create(root, repo, account)
    except (Unavailable, OSError, ValueError):
        raise ValueError("请核对本机 Git 工作树、GitHub 仓库（所有者/仓库名）和账号。") from None


@dataclass(frozen=True)
class Delivery:
    root: str
    repo: str
    account: str
    actions: tuple
    merge_check: bool
    b1: bool
    target: str

    def __post_init__(self):
        local_path(self.root)
        _public_text(self.repo)
        _public_text(self.account)
        if (not re.fullmatch(LOGIN, self.account)
                or not re.fullmatch(LOGIN + r"/[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,99}", self.repo)):
            raise ValueError("请填写 GitHub 仓库（所有者/仓库名）和账号。")
        if (type(self.actions) is not tuple or any(type(a) is not str or a not in ACTIONS for a in self.actions)
                or len(set(self.actions)) != len(self.actions)
                or type(self.merge_check) is not bool or type(self.b1) is not bool
                or type(self.target) is not str or not re.fullmatch("[0-9a-f]{64}", self.target)):
            raise ValueError("无法识别 GitHub 登记或交付能力。")
        missing = []
        if "branch" in self.actions and "commit" not in self.actions:
            missing.append("创建开发分支还需要本地提交")
        if self.b1:
            required = [ACTIONS[a] for a in ("commit", "push") if a not in self.actions]
            if not self.merge_check:
                required.append("只读合入检查")
            if required:
                missing.append("B1 还需要" + "、".join(required))
        if missing:
            raise ValueError("。".join(missing) + "。请自行勾选或取消相关能力。")

    @classmethod
    def select(cls, root, repo, account, actions=(), *, merge_check=False, b1=False):
        if not (root and repo and account):
            raise ValueError("请完整填写工作树、仓库和账号。")
        registration = _registration(str(local_path(root)), repo, account)
        return cls(registration.root, repo, account, tuple(actions), merge_check, b1,
                   digest(asdict(registration)))

    def service_options(self):
        # A new directory or Git metadata tree must be explicitly reconfirmed.
        # Account, remote and per-action checks stay with the delivery service.
        try:
            registration = _registration(self.root, self.repo, self.account)
        except ValueError:
            return {}
        if digest(asdict(registration)) != self.target:
            return {}
        return dict(delivery=registration, delivery_actions=self.actions,
                    merge_check=self.merge_check, delivery_b1=self.b1)


@dataclass(frozen=True)
class Features:
    docs_source: tuple | None = None
    docs_data: tuple | None = None
    codex: str = ""
    dsh: str = ""
    grok: str = ""
    delivery: Delivery | None = None

    def __post_init__(self):
        if self.docs_data and not self.docs_source:
            raise ValueError("资料数据缺少对应的资料源。")
        for name in CLI_NAMES:
            value = getattr(self, name)
            if value != "":
                cli_path(value)

    @classmethod
    def parse(cls, docs_source, docs_data, codex, dsh, grok, delivery):
        if delivery is not None:
            if type(delivery) is not dict or type(delivery.get("actions")) not in (list, tuple):
                raise ValueError("无法识别 GitHub 登记。")
            delivery = Delivery(**dict(delivery, actions=tuple(delivery["actions"])))
        return cls(recorded_directory(docs_source), recorded_directory(docs_data), codex, dsh, grok, delivery)

    def check_layout(self, project, database, history):
        protected = [project, database, Path(__file__).resolve().parents[2],
                     self.docs_source and self.docs_source[0], self.delivery and self.delivery.root]
        if os.environ.get("LOCALAPPDATA"):
            local = Path(os.environ["LOCALAPPDATA"])
            protected.extend((local / "CoAgent" / "desktop", local / "CoAgent-Delivery"))
        separate(self.docs_data, *protected)
        separate(history, *protected, self.docs_data and self.docs_data[0])

    def apply(self, env, history):
        for name, variable in CLI_NAMES.items():
            selected = getattr(self, name)
            if selected:
                # An invalid explicit choice must not fall through to PATH or a
                # replacement link. NUL is a Windows device, never a CLI file.
                env[variable] = selected if cli_available(Path(selected)) else os.devnull
        env.pop("AGENT_DOCS_CREATE", None)
        for variable, binding in (("AGENT_DOCS_SOURCE_ROOT", self.docs_source),
                                  ("AGENT_DOCS_DATA_ROOT", self.docs_data)):
            if binding:
                env[variable] = binding[0]
            else:
                env.pop(variable, None)

        # Explicit terminal opt-outs and mismatched partitions cannot enable API.
        requested = env.get("AGENT_TEXT_CHAT", "1")
        # Preserve a disabled root for the documents service's overlap checks.
        previous = env.get("AGENT_TEXT_CHAT_ROOT")
        env["AGENT_TEXT_CHAT"] = "0"
        if history and requested == "1" and (not previous or Path(previous) == Path(history[0])):
            try:
                if identity(history[0]) == history[1:]:
                    env["AGENT_TEXT_CHAT_ROOT"] = history[0]
                    env["AGENT_TEXT_CHAT"] = "1"
            except (OSError, ValueError):
                pass  # Unavailable history disables only the optional API.

    def service_options(self, stack):
        docs = bool(self.docs_source) and all(
            stack.enter_context(guard_history(binding))
            for binding in (self.docs_source, self.docs_data) if binding)
        result = {"docs_enabled": docs}
        if self.delivery:
            result.update(self.delivery.service_options())
        return result
