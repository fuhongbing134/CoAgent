"""One settings model shared by first launch and the running Windows host."""
from dataclasses import replace
import os
from pathlib import Path
import shutil
import tempfile

from workbench.documents.common import checked_path
from .profile import CheckpointConflict, Profile, StartupConflict, StartupOptions, executable
from .settings import ACTIONS, CLI_NAMES, Delivery, Features, cli_available, cli_path, directory, local_path


def _candidate(name):
    """Use only displayable local path candidates, never arbitrary environment text."""
    try:
        raw = os.environ.get(name, "").strip().strip('"')
        if name in CLI_NAMES.values():
            return raw if cli_available(cli_path(raw)) else ""
        return str(local_path(raw))
    except ValueError:
        return ""


def fields(profile):
    options = profile.options if profile else StartupOptions().with_overrides()
    features = profile and profile.features
    delivery = features and features.delivery
    history = profile and profile.history
    api = bool(history) and (features is not None or os.environ.get("AGENT_TEXT_CHAT") == "1")
    if profile and profile.origin == "managed" and not history:
        history = (str(Path(profile.project).parent / "history"),)
    source = _candidate("AGENT_DOCS_SOURCE_ROOT") if not features else ""
    data = _candidate("AGENT_DOCS_DATA_ROOT") if not features else ""
    if features and features.docs_source:
        source = features.docs_source[0]
        if features.docs_data:
            data = features.docs_data[0]
    values = dict(project=profile.project if profile else "",
                  database=profile.database if profile else _candidate("AGENT_BRIDGE_DB"),
                  python=str(executable()), port=str(profile.port if profile else 8765),
                  recovery=options.recovery, deadline=options.deadline, wait_seconds=str(options.wait_seconds),
                  docs_enabled=bool(features.docs_source) if features else True,
                  docs_source=source, docs_data=data,
                  api_enabled=api, history=history[0] if history else (
                      "" if profile else _candidate("AGENT_TEXT_CHAT_ROOT")),
                  delivery_enabled=bool(delivery), root=delivery.root if delivery else "",
                  repo=delivery.repo if delivery else "", account=delivery.account if delivery else "",
                  merge_check=bool(delivery and delivery.merge_check), b1=bool(delivery and delivery.b1))
    for action in ACTIONS:
        values[action] = bool(delivery and action in delivery.actions)
    for key, variable in CLI_NAMES.items():
        values[key] = getattr(features, key) if features else _candidate(variable)
    return values


def _integer(value, label):
    if not value.isdecimal():
        raise ValueError(f"{label}请填写整数。")
    return int(value)


def selected(values, *, running=None):
    port = _integer(values["port"], "端口")
    # An active store may have changed since startup. Only the service can
    # refresh its checkpoint, after all writers have stopped and under its lock.
    base = running or Profile.bind(values["project"], values["database"], port)
    options = StartupOptions(values["recovery"], values["deadline"],
                             _integer(values["wait_seconds"], "等待时长"))
    source = data = history = delivery = None
    if values["docs_enabled"]:
        source = directory(values["docs_source"] or base.project, "资料源")
        if values["docs_data"]:
            data = directory(values["docs_data"], "资料数据")
    if values["api_enabled"]:
        if not values["history"]:
            raise ValueError("启用 API 前，请指定原有的独立文本历史目录。")
        history = directory(values["history"], "API 历史")
    if values["delivery_enabled"]:
        delivery = Delivery.select(values["root"], values["repo"], values["account"],
                                   [key for key in ACTIONS if values[key]],
                                   merge_check=values["merge_check"], b1=values["b1"])
    features = Features(source, data, delivery=delivery, **{key: values[key] for key in CLI_NAMES})
    result = replace(base, port=port, options=options, version=4 if base.version == 4 else 3,
                     features=features, history=history)
    if result.origin == "managed":
        if any(values[name] for name in CLI_NAMES):
            raise ValueError("请在「Agent 管理」中选择程序并确认当前项目。")
        from .first_run import check_workspace
        check_workspace(Path(os.environ["LOCALAPPDATA"]) / "CoAgent/desktop", result)
    env = result.environment()
    for key, variable in CLI_NAMES.items():
        if values[key] and env[variable] != values[key]:
            raise ValueError(f"请为 {variable} 选择已有的本机程序，不能使用链接。")
    if history and env.get("AGENT_TEXT_CHAT") != "1":
        raise ValueError("API 开关或历史目录与当前环境冲突，请先核对 AGENT_TEXT_CHAT 和 AGENT_TEXT_CHAT_ROOT。")
    return result


def summary(profile):
    v = fields(profile)
    lines = [f"项目    {profile.project}", f"原库    {profile.database}", f"Python    {profile.python}",
             f"端口    {profile.port}    遗留恢复    {'开启' if v['recovery'] else '关闭'}"
             f"    回答期限    {'开启' if v['deadline'] else '关闭'}    等待    {v['wait_seconds']} 秒"]
    if v["docs_enabled"]:
        lines.extend((f"资料源    {v['docs_source'] or profile.project}",
                      f"资料数据    {v['docs_data'] or '沿用原登记或默认分区'}"))
    else:
        lines.append("资料问答    关闭")
    lines.append("API 历史    " + (v["history"] if v["api_enabled"] else "关闭"))
    for key, name in CLI_NAMES.items():
        mode = "由 Agent 管理单独启用" if profile.origin == "managed" else v[key] or "沿用原查找方式"
        lines.append(f"{name}    {mode}")
    if v["delivery_enabled"]:
        actions = {**ACTIONS, "merge_check": "只读合入检查", "b1": "B1 关注"}
        enabled = "、".join(label for key, label in actions.items() if v[key])
        lines.extend((f"工作树    {v['root']}", f"GitHub    {v['repo']}    账号    {v['account']}",
                      "交付    逐条查询" + ("、" + enabled if enabled else "")))
    else:
        lines.append("GitHub 交付    关闭")
    return "\r\n".join(lines)


def effective_rows(owner) -> list[tuple[str, str, str]]:
    """Use the running profile and child readiness report, never editor or environment defaults."""
    profile = owner.profile
    options = profile.options
    features = getattr(profile, "features", None)
    preview = getattr(owner, "is_preview", False)
    rows = []
    if preview:
        rows.append(("运行", "当前模式", "隔离预览（只读）"))
    enabled = "已启用（只读样例）" if preview else "已启用"
    for name, active in (("资料问答", owner.docs_enabled), ("API 文本对话", owner.api_enabled),
                         ("GitHub 交付", owner.delivery_enabled)):
        rows.append(("服务入口", name, enabled if active else "未启用"))

    rows.extend((
        ("日常启动", "本机端口", str(profile.port)),
        ("日常启动", "遗留任务恢复", "开启" if options.recovery else "关闭"),
        ("日常启动", "回答期限", f"开启，等待 {options.wait_seconds} 秒" if options.deadline else "关闭"),
        ("工作台", "项目目录", profile.project),
        ("工作台", "原数据库", profile.database),
        ("工作台", "基础 Python", profile.python),
    ))
    if owner.docs_enabled:
        # V2 only enables the documents entry when its source matches the project.
        if features is None:
            rows.append(("资料问答", "Git 资料源", profile.project))
        elif features.docs_source:
            rows.append(("资料问答", "Git 资料源", features.docs_source[0]))
            data = features.docs_data[0] if features.docs_data else "沿用原登记或默认分区"
            rows.append(("资料问答", "资料数据目录", data))
    if owner.api_enabled and profile.history:
        rows.append(("文本对话", "历史目录", profile.history[0]))
    if preview:
        return rows

    delivery = features and features.delivery
    if owner.delivery_enabled and delivery:
        actions = ["逐条查询", *(ACTIONS[key] for key in delivery.actions)]
        if delivery.merge_check:
            actions.append("只读合入检查")
        if delivery.b1:
            actions.append("B1 关注原 PR")
        rows.extend((("GitHub", "本机工作树", delivery.root),
                     ("GitHub", "仓库", delivery.repo),
                     ("GitHub", "允许的账号", delivery.account),
                     ("GitHub", "登记能力", "、".join(actions))))
    for key, name in (("codex", "Codex"), ("dsh", "DeepSeek Harness"), ("grok", "Grok")):
        if profile.origin == "managed":
            rows.append(("成员管理", name, "请在 Agent 管理中查看本次授权"))
        else:
            rows.append(("查找偏好", name, getattr(features, key, "") or "沿用原查找顺序"))
    return rows


def save_pending(session, profile):
    owner = session.owner
    if not owner.lock.acquire(blocking=False):
        raise ValueError("服务正在核对状态，请稍后重试。")
    try:
        if (owner.clean or owner.disconnected.is_set() or session.done.is_set() or session.closing.locked()
                or not session.save_to or session.save_to != owner.settings_path):
            raise ValueError("当前不能写入启动设置，请等待启动完成或取消退出后再试。")
        profile.save(session.save_to, expected=owner.pending_profile or owner.profile)
        owner.pending_profile = profile
    finally:
        owner.lock.release()


def _recheck_targets(profile, notices):
    """A form rebuilds bindings on save. Never preselect a replacement directory."""
    def matches(binding):
        if not binding:
            return True
        try:
            return directory(binding[0], "目录") == binding
        except ValueError:
            return False

    if not matches(profile.history):
        notices.append("原文本历史目录已变化或不可用，请重新选择后再启用 API 对话。")
        profile = replace(profile, history=None)
    features = profile.features
    if features:
        if not matches(features.docs_source) or not matches(features.docs_data):
            notices.append("资料目录已变化或不可用，请重新选择后再启用资料问答。")
            features = replace(features, docs_source=None, docs_data=None)
        if features.delivery and not features.delivery.service_options():
            notices.append("工作树已变化或不可用，请重新登记 GitHub 交付。")
            features = replace(features, delivery=None)
        profile = replace(profile, features=features)
    return profile


def _selection(path, deadline_conflict):
    previous, damaged = None, False
    notices = []
    if deadline_conflict:
        notices.append("上次启动时，原库仍有未结束的回答期限。请在「日常启动」勾选「启用回答期限」，"
                       "处理完原任务后再关闭。已发布问题的截止时间不变。")
    if path and path.exists():
        try:
            previous = Profile.load(path)
        except StartupConflict as exc:
            notices.append(str(exc))
            damaged = isinstance(exc, CheckpointConflict)  # Keep a backup on explicit reconnect.
            previous = _recheck_targets(exc.profile, notices)
        except (ValueError, OSError, RuntimeError):
            damaged = True
    return previous, damaged, "\r\n\r\n".join(notices)


def choose(activate, path=None, *, deadline_conflict=False):
    """Use the same WinForms initialization as the subsequent WebView2 window."""
    import ctypes
    from webview.guilib import initialize

    ctypes.windll.user32.SetProcessDPIAware()
    initialize("edgechromium")
    from System.Threading import ApartmentState, Thread, ThreadStart
    from System.Windows.Forms import MessageBox, Timer
    from .settings_ui import build_form

    previous, damaged, notice = _selection(path, deadline_conflict)
    results, failures = [], []

    def accept(profile):
        if damaged:
            # Keep the original even when the user explicitly reconnects.
            with checked_path(path).open("rb") as source, tempfile.NamedTemporaryFile(
                    dir=path.parent, prefix="startup-", suffix=".bak", delete=False) as backup:
                shutil.copyfileobj(source, backup)
        if previous and previous.version == 4 and previous.project == profile.project and previous.database == profile.database:
            profile = replace(profile, version=4, origin=previous.origin)
        elif profile.version == 3:
            profile = replace(profile, version=4, origin="existing")
        from .first_run import check_workspace
        check_workspace(path.parent if path else Path(os.environ["LOCALAPPDATA"]) / "CoAgent/desktop", profile)
        results.append(profile)

    def run():
        try:
            form = build_form(previous, accept=accept, notice=notice)
            timer = Timer()

            def wake(*_):
                if activate.is_set():
                    activate.clear()
                    form.Activate()

            timer.Interval = 200
            timer.Tick += wake
            timer.Start()
            try:
                form.ShowDialog()
            finally:
                timer.Dispose()
                form.Dispose()
        except ValueError as exc:
            MessageBox.Show(str(exc), "请核对启动环境")
        except Exception as exc:
            failures.append(exc)

    thread = Thread(ThreadStart(run))
    thread.SetApartmentState(ApartmentState.STA)
    thread.Start()
    thread.Join()
    if failures:
        raise RuntimeError("启动设置窗口未能打开，请检查桌面依赖与启动环境。") from failures[0]
    return results[0] if results else None
