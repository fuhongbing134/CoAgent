"""Manual, per-user maintenance. Never open a conversation database or run a model."""
from contextlib import contextmanager, ExitStack
import ctypes
import os
from pathlib import Path
import subprocess
import sys

from workbench.documents.common import checked_path, read_json
from .activation import SingleInstance, installation_gate
from .profile import executable
from .settings import local_path


def interpreter():
    path = executable().with_name("pythonw.exe")
    if not path.is_file() or sys.version_info[:2] != (3, 13) or sys.maxsize < 2**32:
        raise ValueError("请使用含 pythonw.exe 的 Windows x64 Python 3.13。")
    return path


def make_link(link, app):
    import pythoncom
    from win32com.shell import shell

    shortcut = pythoncom.CoCreateInstance(shell.CLSID_ShellLink, None, pythoncom.CLSCTX_INPROC_SERVER,
                                           shell.IID_IShellLink)
    shortcut.SetPath(str(interpreter()))
    shortcut.SetArguments(subprocess.list2cmdline(["-I", "-B", "-X", "utf8", str(app / "desktop_client.pyw")]))
    shortcut.SetWorkingDirectory(str(app))
    shortcut.SetDescription("CoAgent · 本地工作台")
    shortcut.SetIconLocation(str(app / "workbench/desktop/coagent.ico"), 0)
    shortcut.QueryInterface(pythoncom.IID_IPersistFile).Save(str(link), 0)


def verify(app):
    command = [str(interpreter()), "-I", "-B", "-X", "utf8", str(app / "desktop_client.pyw"), "--check-install"]
    try:
        status = subprocess.run(command, cwd=app, timeout=30, creationflags=subprocess.CREATE_NO_WINDOW,
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("新程序依赖检查未完成，请检查 Python 及 WebView2。") from None
    if status.returncode:
        raise ValueError("新程序未能加载桌面或工作台组件，请检查 WebView2、Python 及工作台依赖。")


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
    if type(data) is not dict or data.get("version") not in (2, 3):
        raise ValueError("请核对已保存的工作台设置。")
    database = _outside(root, data.get("database"))
    _outside(root, data.get("project"))
    features = data.get("features") if data["version"] == 3 else {}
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

        if os.path.lexists(root):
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
                prompt("已移除已核实的 CoAgent 程序和入口。工作区、历史、配置和外部依赖已保留。" + note)
                return 0
            if choice != 6:
                return 0
        if prompt("为当前用户安装或更新 CoAgent？\n\n" + str(root) + "\n解释器    " + str(interpreter()) +
                  "\n\n将创建开始菜单入口。只使用自行构建或已核对来源的本地试用包。"
                  "\n未签名，不会自动启动服务或迁移数据。", 0x124) != 6:
            return 0
        version = install(package, root, link, make_link=make_link, verify=verify, active=active)
        prompt(f"已安装 CoAgent {version}。从开始菜单打开，首次连接请核对原工作区和数据库。"
               "\n请保留离线包，以便后续更新或卸载。")
        return 0
    except ValueError as exc:
        prompt(str(exc), 0x30)
    except Exception:
        prompt("未完成安装维护。请核对原入口、磁盘空间和目录权限，不要手动覆盖程序。", 0x30)
    return 1
