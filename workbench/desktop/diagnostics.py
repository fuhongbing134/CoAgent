"""Manual version checks for optional tools. No account or connectivity tests."""
from contextlib import ExitStack
import ctypes as C
import importlib.metadata
import os
import platform
from pathlib import Path
import re
import tempfile

from workbench.adapters.deepseek_command import resolve_dsh_desktop_runtime
from workbench.adapters.model_selection import capability
from workbench.adapters.parallel_policy import verified_binary
from workbench.execution.local_directory import local_scope
from workbench.execution.managed_process import ManagedProcess
from .existing import _hold
from .settings import CLI_NAMES, cli_available, cli_path


_TOOLS = {"codex": "Codex CLI", "dsh": "DeepSeek Harness", "grok": "Grok CLI",
          "git": "Git", "gh": "GitHub CLI (gh)"}
_DELIVERY = {"git": "Git/cmd/git.exe", "gh": "GitHub CLI/gh.exe"}
_CORE = r"[0-9]{1,5}(?:\.[0-9]{1,5}){2}"
_VERSION = "(" + _CORE + r"(?:-(?:alpha|beta|rc)(?:\.[0-9]{1,5}){1,3})?)"
_FORMATS = {
    "codex": "codex-cli " + _VERSION,
    "grok": r"(?:grok(?: cli)? )?v?" + _VERSION + r"(?: \([0-9a-f]{12}\))?",
    "dsh": r"(?:(?:dsh|deepseek harness) )?v?" + _VERSION,
    "git": "git version (" + _CORE + r"(?:\.windows\.[0-9]{1,5})?)",
    "gh": "gh version " + _VERSION + r"(?: \([0-9]{4}-[0-9]{2}-[0-9]{2}\))?"
          r"(?:\r?\nhttps://github\.com/cli/cli/releases/tag/v\1)?",
}
_MISSING = "未找到，请核对安装位置"
_UNKNOWN = "无法确认服务选中的程序，未执行"
_UNVERIFIED = "程序来源未核实，未执行版本检查。请核对安装路径"
_UNAVAILABLE = "版本检查当前不可用，请稍后再试"


def _folder(csidl):
    # Ignore inherited ProgramFiles/SystemRoot overrides for trusted locations.
    buffer = C.create_unicode_buffer(260)
    if C.WinDLL("shell32").SHGetFolderPathW(None, csidl, None, 0, buffer):
        raise OSError("Folder unavailable")
    return Path(buffer.value)


def _selection(value):
    # Keep three JSON-escaped paths well within the private ready message limit.
    if type(value) is not str or len(value.encode("utf-16-le")) > 1536:
        raise ValueError("Unknown service selection")
    return cli_path(value)


def _local_search(variable):
    # The service's PATH resolver can stat candidates before returning a path.
    # Don't start such a search on a UNC share or a mapped drive at startup.
    configured = os.environ.get(variable, "").strip().strip('"')
    if Path(configured).is_absolute():
        return cli_available(cli_path(configured))
    locations = [configured, *os.get_exec_path(), os.environ.get("LOCALAPPDATA", ""),
                 os.environ.get("USERPROFILE", "")]
    drives = {Path(item.strip('"')).drive for item in locations}
    return all(len(drive) == 2 and local_scope(drive + "\\") for drive in drives if drive)


def service_candidates(web):
    """Child only, after pin_chat_cli. Private snapshot, never display or log it.

    Use the service's read-only command resolvers. No version checks or account
    lookups here. Empty means no selection, None means an unconfirmed selection.
    """
    choices = dict.fromkeys(CLI_NAMES)
    # Delivery resolves tools relative to the service's ProgramFiles. Compare
    # with the system directory before any probe, never launch from an override.
    root = os.environ.get("ProgramFiles", "")
    choices["program_files"] = root if len(root) <= 260 else ""
    for name, variable in CLI_NAMES.items():
        try:
            if not _local_search(variable):
                continue
            command = getattr(web, f"resolve_{name}_command")()
            choices[name] = "" if command is None else str(_selection(command))
        except Exception:
            # An optional resolver must not abort service startup.
            continue
    return choices


def _pin(stack, path):
    """Hold only local, ordinary files against replacement during verification and launch."""
    from workbench.adapters import workspace_files_windows as win

    # An excluded or unverified directory is not evidence of a missing file.
    if not local_scope(str(path.parent), report_errors=True):
        raise OSError("Tool directory could not be verified")
    for parent in reversed(path.parents):
        _hold(stack, parent, True)
    # FILE_READ_DATA makes Windows enforce sharing even for a metadata-only probe.
    handle = win.kernel.CreateFileW(str(path), win.READ_ATTRIBUTES | 1, win.SHARE_READ, None, 3,
                                    win.OPEN_REPARSE_POINT, None)
    if handle == C.c_void_p(-1).value:
        raise C.WinError(C.get_last_error())
    stack.callback(win.kernel.CloseHandle, handle)
    if win.check_handle(handle) != path or path.lstat().st_nlink != 1:
        raise ValueError("Unexpected tool identity")


def _command(stack, name, path):
    _pin(stack, path)
    if name == "dsh":
        # Never execute a batch script. Check the actual Electron/ASAR pair.
        if not path.match("resources/runtime/cli/bin/dsh.cmd"):
            return None
        resources = path.parents[3]
        _pin(stack, resources.parent / "DeepSeek Harness.exe")
        _pin(stack, resources / "app.asar")
        runtime = resolve_dsh_desktop_runtime(str(path))
        if runtime and capability("deepseek-harness", str(path))[1]:
            executable, entry = runtime
            return [executable, "--expose-internals", entry, "--version"]
        return None
    if name not in _DELIVERY and (
            path.name.lower() != name + ".exe" or not verified_binary(name, str(path))):
        return None
    return [str(path), "--version"]


def _probe(name, candidates, stop=None):
    if name in _DELIVERY:
        root = _folder(0x26)
        selected = candidates.get("program_files") if type(candidates) is dict else None
        if type(selected) is not str or Path(selected) != root:
            return _UNKNOWN
        path = root / _DELIVERY[name]
    else:
        value = candidates.get(name) if type(candidates) is dict else None
        if value == "":
            return _MISSING
        try:
            path = _selection(value)
        except ValueError:
            return _UNKNOWN
    with ExitStack() as stack:
        try:
            command = _command(stack, name, path)
        except FileNotFoundError:
            return _MISSING
        except (OSError, ValueError, RuntimeError):
            # No process ran. A protected directory or a second hard link can
            # prevent us from pinning even a functioning local installation.
            return _UNVERIFIED
        if not command:
            return _UNVERIFIED
        if stop and stop():  # The window may close during binary verification.
            return None
        home = stack.enter_context(tempfile.TemporaryDirectory(prefix="coagent-version-"))
        windows = _folder(0x24)
        env = dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
                             "CODEX_HOME", "GH_CONFIG_DIR", "XDG_CONFIG_HOME"), home)
        env.update(SYSTEMROOT=str(windows), WINDIR=str(windows), PATH=str(windows / "System32"),
                   GH_NO_UPDATE_NOTIFIER="1", GH_NO_EXTENSION_UPDATE_NOTIFIER="1",
                   GH_PROMPT_DISABLED="1", GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                   NO_COLOR="1", DO_NOT_TRACK="1")
        if name == "dsh":
            env["ELECTRON_RUN_AS_NODE"] = "1"
        result = ManagedProcess().run(command, cwd=home, env=env, cancelled=stop, timeout=4, settle_timeout=1,
                                      cleanup_timeout=1, capture_limit=4096)

    if result.exit_evidence == "unknown":
        return "检查进程退出未确认，请核对后再试"
    if result.outcome == "timeout":
        return "检查超时，请稍后再试"
    if result.exit_evidence != "confirmed" or result.outcome != "completed" or result.returncode != 0:
        return _UNAVAILABLE
    version = re.fullmatch(_FORMATS[name], result.stdout.decode("ascii").strip(), re.I | re.ASCII)
    if not version:
        return "版本格式未识别，无法确认版本号"
    suffix = "" if name == "git" else " · 登录未核实"
    return "版本 " + version[1] + suffix


def inspect_tools(profile, *, candidates=None, cancelled=None) -> list[tuple[str, str]]:
    """Return safe display rows, or no rows after cancellation.

    A profile describes preferences. Only the service knows which CLI it chose.
    """
    stop = cancelled.is_set if cancelled is not None else None
    if stop and stop():
        return []
    rows = []
    for name, label in _TOOLS.items():
        try:
            status = _probe(name, candidates, stop)
        except FileNotFoundError:
            status = _MISSING
        except (OSError, ValueError, RuntimeError):
            status = _UNAVAILABLE
        if stop and stop():
            return []
        rows.append((label, status))
    return rows


REPORT_HEADERS = ("分组", "检查项", "状态或版本")


def _version(value):
    # Only release numbers are safe for the diagnostic view and its export.
    number = str(value).split(" ", 1)[0]
    return number if re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}", number) else "未核实"


def status_rows(workspace, tools=None):
    """A local snapshot. Never include paths, credentials or raw tool output."""
    owner = workspace.session.owner
    preview = getattr(owner, "is_preview", False)
    disconnected = owner.disconnected.is_set()
    section = "启动时入口" if disconnected else "服务入口"
    enabled = "已启用（只读样例）" if preview else "已启用"
    try:
        runtime = _version(workspace.form.webview.CoreWebView2.Environment.BrowserVersionString)
    except Exception:
        runtime = "未核实"  # The browser may already be disconnected.
    rows = [
        ("工作台", "本地服务", "已断开，请核对任务" if disconnected else "已连接"),
        ("工作台", "工作区及数据", "仅隔离样例" if preview else "启动时已核对"),
        (section, "资料问答", enabled if owner.docs_enabled else "未启用"),
        (section, "API 文本对话", enabled if owner.api_enabled else "未启用"),
        (section, "GitHub 交付", enabled if owner.delivery_enabled else "未启用"),
        ("桌面", "隐藏到托盘", "可用" if workspace.can_hide() else "不可用，请保留窗口"),
        ("桌面", "系统通知", "已允许，显示取决于系统" if workspace.prefs.alerts else "已关闭"),
        ("运行环境", "基础 Python", _version(platform.python_version())),
        ("运行环境", "WebView2", runtime),
    ]
    for module in ("pywebview", "pythonnet"):
        try:
            value = _version(importlib.metadata.version(module))
        except (OSError, ValueError, importlib.metadata.PackageNotFoundError):
            value = "未核实"
        rows.append(("运行环境", module, value))
    if tools is None:
        hint = "可查看样例，不检测本机程序" if preview else "尚未检查，点击下方按钮查看版本"
        rows.append(("可选工具", "工具版本", hint))
    else:
        group = "工具样例" if preview else "可选工具"
        rows.extend((group, name, status) for name, status in tools)
    return tuple(rows)


def report_text(rows):
    return "\r\n".join("\t".join(row) for row in (REPORT_HEADERS, *rows))


def export_status(path, rows):
    """Write the exact table snapshot to a new file, without probing again."""
    with path.open("x", encoding="utf-8-sig", newline="") as dest:
        dest.write(report_text(rows))
