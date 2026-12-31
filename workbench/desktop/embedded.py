"""Initialize only the private Windows runtime. Keep native directory handles alive."""
import os
from pathlib import Path
import sys

_HANDLES = []


def activate():
    if _HANDLES:
        return True
    app = Path(__file__).resolve().parents[2]
    runtime = app / "runtime"
    if Path(sys.executable).resolve().parent != runtime:
        if (runtime / "python313._pth").is_file():
            raise ValueError("安装版必须由开始菜单中的专用程序启动。")
        return False
    if not sys.flags.isolated or not sys.dont_write_bytecode or sys.flags.no_site != 1:
        raise ValueError("专用运行环境不完整。请使用原安装程序核对。")
    if not all(Path(p).resolve().is_relative_to(app) for p in sys.path):
        raise ValueError("运行环境包含外部目录，已停止。")
    _HANDLES.extend(os.add_dll_directory(str(path)) for path in
                    (runtime, app / "deps" / "pywin32_system32"))
    return True


def self_check():
    """Exercise the native imports first, without starting a service or opening user data."""
    import win32api
    import win32process
    import pythoncom
    from win32com.shell import shell
    from importlib.util import find_spec
    # pythonnet replaces clr.py with a virtual module whose __file__ is "unknown".
    # Resolve its entry before loading it and check the actual managed assembly below.
    clr_entry = find_spec("clr").origin
    import _sqlite3
    import ssl
    import mcp
    import web_chat
    from workbench.adapters import member_files
    from . import first_run, member_ui, project_access, setup, shell as desktop_shell, welcome
    import clr
    from System import AppDomain
    import webview
    import pythonnet
    from webview.guilib import initialize

    ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if initialize("edgechromium").renderer != "edgechromium":
        raise ValueError("请先安装 Microsoft Edge WebView2。")
    if activate():
        app = Path(__file__).resolve().parents[2]
        runtime = [assembly.Location for assembly in AppDomain.CurrentDomain.GetAssemblies()
                   if assembly.GetName().Name == "Python.Runtime"]
        if len(runtime) != 1:
            raise ValueError("无法核对桌面运行环境。")
        modules = (win32api, win32process, pythoncom, shell, _sqlite3, ssl, mcp, web_chat, pythonnet,
                   webview, first_run, member_ui, member_files, project_access, setup, desktop_shell, welcome)
        for path in [clr_entry, runtime[0], *(module.__file__ for module in modules)]:
            if not path or not Path(path).is_absolute() or not Path(path).resolve().is_relative_to(app):
                raise ValueError("加载了外部模块，已停止。")
