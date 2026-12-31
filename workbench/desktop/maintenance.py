"""Manual, per-user maintenance. Never open a conversation database or run a model."""
from contextlib import contextmanager, ExitStack
import ctypes
import os
from pathlib import Path
import subprocess
import sys
import time

from workbench.documents.common import checked_path, read_json
from .activation import SingleInstance, installation_gate
from .profile import executable
from .settings import local_path


# Allow for a cold native runtime on a slow Windows machine. This bounds
# only the child self-check, not copying, verification or rollback.
_CHECK_TIMEOUT_SECONDS = 180


def interpreter():
    path = executable().with_name("pythonw.exe")
    if not path.is_file() or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        raise ValueError("请使用含 pythonw.exe 的 Windows x64 Python 3.13。")
    return path


def _target(app):
    runtime = app / "runtime"
    return runtime / "pythonw.exe" if runtime.is_dir() else interpreter()


def _arguments(app):
    return subprocess.list2cmdline(["-I", "-B", "-X", "utf8", str(app / "desktop_client.pyw")])


def read_link(link, app):
    """Inspect the recorded shortcut without resolving or executing its target."""
    import pythoncom
    from win32com.shell import shell

    shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                           shell.IID_IShellLink)
    shortcut.QueryInterface(pythoncom.IID_IPersistFile).Load(str(link))
    target = Path(shortcut.GetPath(4)[0])  # SLGP_RAWPATH
    if (not target.is_absolute() or target.name.lower() != "pythonw.exe"
            or Path(shortcut.GetWorkingDirectory()) != app or shortcut.GetArguments() != _arguments(app)
            or Path(shortcut.GetIconLocation()[0]) != app / "workbench/desktop/coagent.ico"
            or not target.is_file() or not target.with_name("python.exe").is_file()):
        raise ValueError("开始菜单入口、原工作目录或原解释器发生变化。请先核对原版本。")
    return target.with_name("python.exe")


def make_link(link, app):
    import pythoncom
    from win32com.shell import shell

    shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                           shell.IID_IShellLink)
    shortcut.SetPath(str(_target(app)))
    shortcut.SetArguments(_arguments(app))
    shortcut.SetWorkingDirectory(str(app))
    shortcut.SetDescription("CoAgent · 本地工作台")
    shortcut.SetIconLocation(str(app / "workbench/desktop/coagent.ico"), 0)
    shortcut.QueryInterface(pythoncom.IID_IPersistFile).Save(str(link), 0)


def verify(app):
    command = [str(_target(app)), "-I", "-B", "-X", "utf8", str(app / "desktop_client.pyw"), "--check-install"]
    env = os.environ.copy()
    if (app / "runtime").is_dir():
        env["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    try:
        status = subprocess.run(command, cwd=app, env=env, timeout=_CHECK_TIMEOUT_SECONDS,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise ValueError(f"组件自检超时（{_CHECK_TIMEOUT_SECONDS} 秒），未切换程序。"
                         "请等系统空闲后再试。若再次超时，请保留此提示。") from None
    except OSError as exc:
        # Avoid disclosing paths, environment values or raw exception details.
        code = getattr(exc, "winerror", None) or exc.errno
        detail = f"（系统错误码 {code}）" if type(code) is int else ""
        raise ValueError(f"系统未能执行组件自检{detail}，未切换程序。请核对安装目录的访问权限。") from None
    if status.returncode:
        raise ValueError(f"组件自检未通过（退出码 {status.returncode}），未切换程序。"
                         "请核对安装包和 WebView2 运行环境。")


def _outside(root, path):
    path = checked_path(local_path(path))
    if path.is_relative_to(root) or root.is_relative_to(path):
        raise ValueError("安装目录与工作区或数据位置重叠，请先核对位置。")
    return path


def _check_binding(stack, directory, root):
    """Read only the selection and try the existing service lock, never create one."""
    path = directory / "startup.json"
    if not os.path.lexists(path):
        return
    data = read_json(path, max_bytes=65536)
    if type(data) is not dict or data.get("version") not in (2, 3, 4):
        raise ValueError("请核对已保存的工作台设置。")
    database = _outside(root, data.get("database"))
    _outside(root, data.get("project"))
    features = data.get("features") if data["version"] >= 3 else {}
    if data["version"] == 4:
        if data.get("origin") not in ("managed", "existing"):
            raise ValueError("无法确认工作区来源，请核对启动设置。")
        if features is None:
            features = {}
    if type(features) is not dict:
        raise ValueError("请核对已保存的功能设置。")
    for binding in (data.get("history"), features.get("docs_source"), features.get("docs_data")):
        if binding is not None:
            if type(binding) is not list or len(binding) != 3:
                raise ValueError("请先核对原有数据目录。")
            _outside(root, binding[0])
    if features.get("delivery") is not None:
        _outside(root, features["delivery"]["root"])
    for key in ("codex", "dsh", "grok"):
        if features.get(key):
            _outside(root, features[key])
    lock = checked_path(database.with_name(database.name + ".service.lock"))
    if not lock.is_file():
        raise ValueError("原服务锁无法核实。请在原入口核对状态，再正常退出。")
    import msvcrt
    try:
        handle = stack.enter_context(lock.open("r+b"))
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        raise ValueError("原工作台仍在使用或无法确认已退出，请稍后再试。") from None


@contextmanager
def idle(directory, root, *, namespace="CoAgentDesktop"):
    """Use the same lifetime barrier as the desktop, including its first-run dialog."""
    with SingleInstance(namespace) as slot, ExitStack() as stack:
        if not slot.primary:
            raise ValueError("桌面工作台或维护窗口正在运行，请先正常退出。不会停止任务。")
        stack.enter_context(installation_gate(root))
        _outside(root, str(directory))
        _check_binding(stack, directory, root)
        yield


def _installed_message(version, directory, *, updating):
    # Uninstall preserves settings and unfinished workspaces. These hints only
    # select the wording; the desktop still validates all bindings at startup.
    markers = (directory / "startup.json", directory / "workspace.json", directory / "opening.json",
               directory.parent / "workspaces")
    if updating or any(os.path.lexists(path) for path in markers):
        guide = "继续使用已有工作台时，请核对原工作区和数据库。"
    else:
        guide = ("首次使用请选择「新建工作台」，无需准备数据库。\n"
                 "已有项目和数据库可选「打开已有工作台」。")
    return (f"已安装 CoAgent {version}。请从开始菜单打开 CoAgent。\n"
            f"{guide}\n请保留离线包，以便后续更新或卸载。")


def manage(package):
    from win32com.shell import shell, shellcon
    from .install import install, uninstall

    def prompt(text, flags=0x40):
        return ctypes.windll.user32.MessageBoxW(None, text, "CoAgent · 本机安装与维护", flags | 0x10000)
    try:
        interpreter()
        local = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_LOCAL_APPDATA, 0, 0))
        if local != Path(os.environ["LOCALAPPDATA"]):
            raise ValueError("当前应用数据路径与 Windows 用户目录不一致，未执行维护。")
        root = local / "Programs" / "CoAgentDesktop"
        link = Path(shell.SHGetFolderPath(0, shellcon.CSIDL_PROGRAMS, 0, 0)) / "CoAgent.lnk"
        directory = local / "CoAgent" / "desktop"
        _outside(root, str(package))
        _outside(root, str(interpreter().parent))

        def active():
            return idle(directory, root)

        standalone = (package / "app/runtime/python313._pth").is_file()
        if standalone:
            from .upgrade import pending, restore
            if pending(root):
                if prompt("上次版本切换尚未完成。可先从开始菜单打开新版完成核对。\n\n"
                          "现在检查能否恢复之前的程序和入口？如可能已有业务写入，将保留现状。", 0x124) == 6:
                    with active():
                        restore(root, link, directory)
                    prompt("已核对并恢复切换前的程序状态。工作区与数据未变。")
                return 0
        updating = os.path.lexists(root)
        if updating:
            choice = prompt("已发现安装目录。请选择操作。\n\n是    手动更新\n否    卸载程序\n取消    保持原状\n\n"
                            "工作区、原数据库、历史和配置均保留。", 0x123)
            if choice == 2:
                return 0
            if choice == 7:
                if prompt("确定移除本机 CoAgent 程序与开始菜单图标？只移除能核实归属的项目。", 0x124) != 6:
                    return 0
                uninstall(root, link, active=active)
                note = ("\n安装目录中仍有保留内容。重新安装前请先备份并移出该目录。"
                        if os.path.lexists(root) else "")
                prompt("已移除已核实的程序和入口。工作区、历史、配置和外部依赖已保留。"
                       "已保存的凭据可在应用内单独删除。" + note)
                return 0
            if choice != 6:
                return 0
        runtime = "应用自带，安装到版本目录" if standalone else str(interpreter())
        if prompt("为当前用户安装或更新 CoAgent？\n\n" + str(root) + "\n解释器    " + runtime +
                  "\n\n将创建开始菜单入口。只使用自行构建或已核对来源的本地试用包。"
                  "\n未签名，不会自动启动服务或迁移数据。"
                  f"\n组件自检最多等待 {_CHECK_TIMEOUT_SECONDS} 秒。请等待结果，不要重复打开安装包。", 0x124) != 6:
            return 0
        if standalone:
            from .components import ensure_webview
            if not ensure_webview():
                return 1
        check_seconds = 0

        def check_candidate(app):
            nonlocal check_seconds
            start = time.monotonic()
            verify(app)
            check_seconds = time.monotonic() - start

        version = install(package, root, link, make_link=make_link, verify=check_candidate, active=active,
                          directory=directory)
        prompt(_installed_message(version, directory, updating=updating) +
               f"\n组件自检通过，用时 {check_seconds:.1f} 秒。")
        return 0
    except ValueError as exc:
        prompt(str(exc), 0x30)
    except Exception:
        prompt("未完成安装维护。请核对原入口、磁盘空间和目录权限，不要手动覆盖程序。", 0x30)
    return 1
