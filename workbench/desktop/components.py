"""WebView2 bootstrap diagnostics, before there is a usable web surface."""
import ctypes
from importlib.util import find_spec
from pathlib import Path
import re

RUNTIME_PAGE = "https://developer.microsoft.com/microsoft-edge/webview2/#download"
_PRODUCT = r"SOFTWARE\Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def _registered():
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, _PRODUCT, 0, view | winreg.KEY_READ) as key:
                    version = winreg.QueryValueEx(key, "pv")[0]
                    if isinstance(version, str) and version not in ("", "0.0.0.0"):
                        return True
            except FileNotFoundError:
                continue
    return False


def check_webview():
    package = find_spec("webview")
    if not package or not package.origin:
        return "loader"
    library = Path(package.origin).parent / "lib/runtimes/win-x64/native/WebView2Loader.dll"
    try:
        api = ctypes.WinDLL(str(library), winmode=0x900)
        query = api.GetAvailableCoreWebView2BrowserVersionString
        query.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)]
        query.restype = ctypes.c_long
    except (OSError, AttributeError):
        return "loader"
    result = ctypes.c_void_p()
    try:
        status = query(None, ctypes.byref(result)) & 0xffffffff
        value = ctypes.wstring_at(result) if result.value else ""
        stable = _registered()
        if status == 0 and stable and re.fullmatch(r"\d+(\.\d+){3}", value):
            return "ready"
        if not stable and status in (0, 0x80070002):
            return "missing"
        return "runtime"
    except OSError:
        return "runtime"
    finally:
        if result.value:
            ctypes.windll.ole32.CoTaskMemFree(result)


def ensure_webview():
    import webbrowser
    from .shell import notify
    while True:
        result = check_webview()
        if result == "ready":
            return True
        if result == "loader":
            notify("WV-LOADER　无法加载桌面窗口组件（WebView2Loader），请修复 CoAgent 安装。")
            return False
        if result == "missing":
            if notify("WV-MISSING　未检测到稳定版 Microsoft Edge WebView2。它用于显示本地工作台。\n"
                      "是否打开微软官网下载页？联网安装请选择 Evergreen。\n"
                      "也可以选「否」，自行运行可信的离线安装包，或稍后再试。", question=True):
                webbrowser.open(RUNTIME_PAGE)
        if result == "runtime":
            notify("WV-RUNTIME　WebView2 已登记但无法正常加载，请先修复系统组件。")
        if not notify("请完成 WebView2 安装或修复后再继续。现在重新检查？\n"
                      "选择「否」将取消启动，不打开工作台数据库。", question=True):
            return False
