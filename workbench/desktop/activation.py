"""A single desktop per interactive Windows logon. Never elect on timeout.

Connecting to the outbound-only local pipe requests that the existing window
be shown. No arguments, paths or executable data go from caller to owner.
"""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import logging
import os
import threading
import time

if os.name == "nt":
    import _winapi as win

    kernel = C.WinDLL("kernel32", use_last_error=True)
    advapi = C.WinDLL("advapi32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (W.LPVOID, W.BOOL, W.LPCWSTR)
    kernel.CreateMutexW.restype = W.HANDLE

_TOKEN_LOGON_SID = 28
_TOKEN_QUERY = 8
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_ERROR_ALREADY_EXISTS = 183
_PIPE_ACCESS_OUTBOUND = 2
_PIPE_REJECT_REMOTE_CLIENTS = 8
_SECURITY_SQOS_PRESENT = 0x100000  # SECURITY_ANONYMOUS


class _LogonGroup(C.Structure):
    _fields_ = [("count", W.DWORD), ("sid", W.LPVOID), ("attributes", W.DWORD)]


class _Attributes(C.Structure):
    _fields_ = [("length", W.DWORD), ("descriptor", W.LPVOID), ("inherit", W.BOOL)]


def _logon_sid(process):
    token = W.HANDLE()
    if not advapi.OpenProcessToken(W.HANDLE(process), _TOKEN_QUERY, C.byref(token)):
        raise C.WinError(C.get_last_error())
    try:
        # TokenLogonSid returns one SID_AND_ATTRIBUTES and its variable-size SID.
        buf = C.create_string_buffer(C.sizeof(_LogonGroup) + 68)  # SECURITY_MAX_SID_SIZE
        size = W.DWORD()
        if not advapi.GetTokenInformation(token, _TOKEN_LOGON_SID, buf, len(buf), C.byref(size)):
            raise C.WinError(C.get_last_error())
        group = _LogonGroup.from_buffer(buf)
        if group.count != 1 or not group.sid:
            raise OSError("无法确定桌面登录会话。")
        sid = W.LPWSTR()
        if not advapi.ConvertSidToStringSidW(W.LPVOID(group.sid), C.byref(sid)):
            raise C.WinError(C.get_last_error())
        try:
            return sid.value
        finally:
            kernel.LocalFree(sid)
    finally:
        win.CloseHandle(token.value)


@contextmanager
def _private_objects(sid):
    # ACL applies exclusively to these new, non-inheritable kernel objects.
    descriptor = W.LPVOID()
    if not advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            f"D:P(A;;GA;;;{sid})", 1, C.byref(descriptor), None):
        raise C.WinError(C.get_last_error())
    try:
        yield _Attributes(C.sizeof(_Attributes), descriptor, False)
    finally:
        kernel.LocalFree(descriptor)


def _complete(operation, *, stop=None, timeout=None):
    handles = [operation.event] if stop is None else [stop, operation.event]
    done = False
    try:
        ms = win.INFINITE if timeout is None else timeout
        done = win.WaitForMultipleObjects(handles, False, ms) == len(handles) - 1
    finally:
        # Keep the handle and OVERLAPPED alive until completion or cancellation.
        if not done:
            operation.cancel()
        _, error = operation.GetOverlappedResult(True)
    return done and not error


@contextmanager
def installation_gate(root):
    """Exclude maintenance across Windows logons, even before the first profile.

    A version's parent is the common installation root. The global object has
    no messaging capability. Only the local logon pipe may wake a window.
    """
    location = os.path.normcase(str(root.resolve()))
    name = "Global\\CoAgent.Install." + sha256(location.encode()).hexdigest()
    C.set_last_error(0)
    handle = kernel.CreateMutexW(None, False, name)
    error = C.get_last_error()
    if not handle:
        raise C.WinError(error)
    try:
        if error == _ERROR_ALREADY_EXISTS:
            raise ValueError("该安装目录正由另一桌面窗口或维护程序使用，请先正常退出。")
        yield
    finally:
        win.CloseHandle(handle)


class SingleInstance:
    """Use a fixed product namespace. Tests supply their own random namespace."""

    def __init__(self, namespace="CoAgent.Desktop"):
        self._sid = _logon_sid(-1)  # GetCurrentProcess pseudo handle
        key = sha256((self._sid + ":" + namespace).encode()).hexdigest()
        self._name = "CoAgent.Desktop." + key
        self._pipe = "\\\\.\\pipe\\" + self._name
        self._resources = ExitStack()
        self._listener = None

    def __enter__(self):
        self._acl = self._resources.enter_context(_private_objects(self._sid))
        try:
            C.set_last_error(0)
            mutex = kernel.CreateMutexW(C.byref(self._acl), False, "Local\\" + self._name)
            error = C.get_last_error()
            if not mutex:
                raise C.WinError(error)
            self._resources.callback(win.CloseHandle, mutex)
            self.primary = error != _ERROR_ALREADY_EXISTS
            return self
        except BaseException:
            self._resources.close()
            raise

    def listen(self, callback):
        """callback must enqueue a show request and return True without waiting on UI."""
        if not self.primary or self._listener is not None:
            raise RuntimeError("只有主窗口可以启动一次唤醒监听。")
        self._stop = win.CreateEventW(0, True, False, None)
        self._resources.callback(win.CloseHandle, self._stop)
        pipe = self._new_pipe(first=True)
        listener = threading.Thread(target=self._serve, args=(pipe, callback),
                                    name="CoAgent activation", daemon=True)
        try:
            listener.start()
        except BaseException:
            win.CloseHandle(pipe)
            raise
        self._listener = listener

    def _new_pipe(self, *, first=False):
        flags = win.FILE_FLAG_OVERLAPPED | _PIPE_ACCESS_OUTBOUND
        if first:
            flags |= win.FILE_FLAG_FIRST_PIPE_INSTANCE
        return win.CreateNamedPipe(self._pipe, flags, _PIPE_REJECT_REMOTE_CLIENTS,
                                   win.PIPE_UNLIMITED_INSTANCES, 1, 0, 0,
                                   C.addressof(self._acl))

    def _serve(self, pipe, callback):
        try:
            while True:
                try:
                    connected = win.ConnectNamedPipe(pipe, overlapped=True)
                    if not _complete(connected, stop=self._stop):
                        return
                    try:
                        accepted = callback() is True
                    except Exception:
                        logging.warning("桌面唤醒请求未能排队")
                        accepted = False
                    write, _ = win.WriteFile(pipe, b"Y" if accepted else b"N", overlapped=True)
                    _complete(write, stop=self._stop)
                except OSError as error:
                    if error.winerror not in (109, 232, 233):  # caller disconnected
                        raise
                # Keep a server handle open across handoff. Never reuse an old ACK.
                old, pipe = pipe, self._new_pipe()
                win.CloseHandle(old)
        finally:
            win.CloseHandle(pipe)

    def activate(self, timeout=5):
        """One request, one bounded ACK wait. Failure does not confer ownership."""
        if self.primary:
            raise RuntimeError("主窗口不能向自己请求唤醒。")
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                pipe = win.CreateFile(self._pipe, win.GENERIC_READ, 0, 0, win.OPEN_EXISTING,
                                      win.FILE_FLAG_OVERLAPPED | _SECURITY_SQOS_PRESENT, 0)
            except OSError as error:
                if error.winerror not in (2, win.ERROR_PIPE_BUSY):
                    return False
                time.sleep(min(.025, max(0, end - time.monotonic())))
                continue
            try:
                pid = W.DWORD()
                if not kernel.GetNamedPipeServerProcessId(W.HANDLE(pipe), C.byref(pid)):
                    return False
                proc = win.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
                try:
                    if _logon_sid(proc) != self._sid:
                        return False
                finally:
                    win.CloseHandle(proc)
                read, _ = win.ReadFile(pipe, 1, overlapped=True)
                ms = max(0, int(1000 * (end - time.monotonic())))
                return _complete(read, timeout=ms) and read.getbuffer() == b"Y"
            except OSError:
                return False
            finally:
                win.CloseHandle(pipe)
        return False

    def __exit__(self, *exc):
        if self._listener is not None:
            win.SetEvent(self._stop)
            self._listener.join()
        self._resources.close()
