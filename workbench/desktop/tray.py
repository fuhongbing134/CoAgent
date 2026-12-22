"""Windows notification area. Create, use and dispose on the WinForms UI thread."""
from contextlib import ExitStack
import ctypes as C
from ctypes import wintypes as W
import logging


_NIM_ADD, _NIM_MODIFY, _NIM_DELETE, _NIM_SETVERSION = 0, 1, 2, 4
_NIF_MESSAGE, _NIF_ICON, _NIF_TIP, _NIF_INFO, _NIF_SHOWTIP = 1, 2, 4, 16, 128
_NOTIFY = 0x8001  # WM_APP + 1 on a private window
_WM_CONTEXTMENU = 0x007B
_NIN_SELECT, _NIN_KEYSELECT, _NIN_BALLOONUSERCLICK = 0x400, 0x401, 0x405
_TIP = "CoAgent · 本地工作台"
_MENU = (("打开工作台", "show"), ("通知", "notices"), ("运行状态", "diagnostics"),
         ("设置", "settings"), ("退出工作台", "exit"))
_TEXT = {"question": "有问题等待你回答", "done": "任务已完成", "failed": "任务需要处理",
         "confirmation": "分工待确认，请查看任务卡", "partial": "补充分工未执行，仅保留已有成果"}
_AMBIGUOUS = object()


class _IconData(C.Structure):
    """NOTIFYICONDATAW with uVersion in the timeout/version union."""
    _fields_ = [
        ("cbSize", W.DWORD), ("hWnd", W.HWND), ("uID", W.UINT),
        ("uFlags", W.UINT), ("uCallbackMessage", W.UINT), ("hIcon", W.HICON),
        ("szTip", W.WCHAR * 128), ("dwState", W.DWORD), ("dwStateMask", W.DWORD),
        ("szInfo", W.WCHAR * 256), ("uVersion", W.UINT), ("szInfoTitle", W.WCHAR * 64),
        ("dwInfoFlags", W.DWORD), ("guidItem", C.c_byte * 16), ("hBalloonIcon", W.HICON),
    ]


class Tray:
    """The host owns background/preference checks, deduplication and navigation."""

    def __init__(self, form, callback):
        self._callback = callback
        self._closed = self._registered = False
        self._pending = None
        self._uid = 0
        self._resources = ExitStack()
        try:
            self._attach(form)
            self._refresh()
        except Exception:
            self.close()
            raise

    def _attach(self, form):
        from System import Action
        from System.Windows.Forms import ContextMenuStrip, CreateParams, NativeWindow, Timer

        self._icon = form.Icon.Handle.ToInt64()  # Borrow the host's icon.
        self._notify = C.WinDLL("shell32").Shell_NotifyIconW
        self._notify.argtypes = (W.DWORD, C.POINTER(_IconData))
        self._notify.restype = W.BOOL

        # Receive TaskbarCreated even while the form is hidden. Keep native
        # subclassing local to this invisible window, away from the WebView.
        window = NativeWindow()
        window.CreateHandle(CreateParams())
        self._resources.callback(window.DestroyHandle)
        self._hwnd = window.Handle.ToInt64()
        user = C.WinDLL("user32")
        restart = user.RegisterWindowMessageW("TaskbarCreated")
        common = C.WinDLL("comctl32", use_last_error=True)
        common.DefSubclassProc.argtypes = (W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        common.DefSubclassProc.restype = W.LPARAM

        @C.WINFUNCTYPE(W.LPARAM, W.HWND, W.UINT, W.WPARAM, W.LPARAM, W.WPARAM, W.WPARAM)
        def receive(hwnd, message, wparam, lparam, subclass, data):
            if message == _NOTIFY or (restart and message == restart):
                try:
                    form.BeginInvoke(Action(lambda: self._dispatch(message, wparam, lparam)))
                except Exception:
                    # Never unwind through a ctypes callback when the form closes.
                    logging.warning("托盘消息未能送达窗口。")
                return 0
            return common.DefSubclassProc(hwnd, message, wparam, lparam)

        if not common.SetWindowSubclass(W.HWND(self._hwnd), receive, 1, 0):
            raise C.WinError(C.get_last_error())
        # ExitStack also keeps the Python callback alive until unhooked.
        self._resources.callback(common.RemoveWindowSubclass, W.HWND(self._hwnd), receive, 1)
        menu = self._menu = ContextMenuStrip()
        self._resources.callback(menu.Dispose)
        for label, action in _MENU:
            item = menu.Items.Add(label)
            item.Click += lambda sender, args, key=action: self._callback(key, None)

        timer = Timer()
        self._resources.callback(timer.Dispose)
        timer.Interval = 2500
        timer.Tick += self._refresh
        timer.Start()

    def _send(self, operation, **fields):
        data = _IconData(cbSize=C.sizeof(_IconData), hWnd=self._hwnd, uID=self._uid, **fields)
        try:
            return bool(self._notify(operation, C.byref(data)))
        except OSError:
            return False

    def _remove(self):
        self._registered = False
        self._pending = None
        self._send(_NIM_DELETE)

    def _lost(self):
        self._remove()
        self._callback("lost", None)

    def available(self):
        """Recheck the actual shell entry before allowing the form to hide."""
        if self._registered and not self._send(
                _NIM_MODIFY, uFlags=_NIF_TIP | _NIF_SHOWTIP, szTip=_TIP):
            self._lost()
        return self._registered

    def _refresh(self, *_):
        # Timer also covers lost icons without a TaskbarCreated broadcast.
        if self.available() or self._closed:
            return
        self._uid = self._uid % 0xffff + 1
        if self._send(_NIM_ADD, uFlags=_NIF_ICON | _NIF_MESSAGE | _NIF_TIP | _NIF_SHOWTIP,
                      hIcon=self._icon, uCallbackMessage=_NOTIFY, szTip=_TIP):
            self._registered = self._send(_NIM_SETVERSION, uVersion=4)
            if not self._registered:
                self._remove()

    def alert(self, event):
        """Return only Shell acceptance. Display and delivery remain unknown."""
        text = _TEXT.get(event["kind"])
        if not text or not self._registered:
            return False
        if not self._send(_NIM_MODIFY, uFlags=_NIF_INFO, szInfoTitle="CoAgent", szInfo=text):
            self.available()  # Distinguish a lost icon from a rejected notification.
            return False
        # Windows reports only the icon ID. Even a timed-out balloon can be
        # retained in notification history. Never guess the latest target.
        self._pending = event.copy() if self._pending is None else _AMBIGUOUS
        return True

    def _dispatch(self, message, position, detail):
        if self._closed:
            return
        if message != _NOTIFY:  # TaskbarCreated
            if self._registered:
                self._lost()
            self._refresh()
            return
        # NOTIFYICON_VERSION_4 puts the ID in HIWORD(lParam).
        if not self._registered or (detail >> 16) & 0xffff != self._uid:
            return
        code = detail & 0xffff
        if code in (_NIN_SELECT, _NIN_KEYSELECT):
            self._callback("show", None)
        elif code == _WM_CONTEXTMENU:
            C.windll.user32.SetForegroundWindow(W.HWND(self._hwnd))
            self._menu.Show(C.c_short(position).value, C.c_short(position >> 16).value)
        elif code == _NIN_BALLOONUSERCLICK:
            if self._pending is None or self._pending is _AMBIGUOUS:
                self._callback("notices", None)
            else:
                target, self._pending = self._pending, None
                self._callback("click", target)

    def close(self):
        if not self._closed:
            self._closed = True
            if self._registered:
                self._remove()
            self._resources.close()
