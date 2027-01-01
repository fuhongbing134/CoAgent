"""One private, local file channel for one running Windows execution.

Only bounded JSON bytes cross the pipe. The stdio frontend cannot supply the
project, conversation, caller identity, authority, or a destination for receipts.
"""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import os
import re
import secrets
import threading

from workbench.adapters.member_files import journal
from workbench.delivery.channel import _member
from . import activation

_PREFIX = r'\\.\pipe\coagent-files-'
_LIMIT = 7 * 1024 * 1024  # 1 MiB of text even with six-byte JSON escapes


@contextmanager
def connect(address):
    import _winapi as win
    from multiprocessing.connection import PipeConnection

    if not re.fullmatch(r'[0-9]+-[a-f0-9]{32}', address):
        raise ValueError('Invalid desktop endpoint')
    handle = win.CreateFile(_PREFIX + address, win.GENERIC_READ | win.GENERIC_WRITE, 0, 0,
                            win.OPEN_EXISTING, win.FILE_FLAG_OVERLAPPED | activation._SECURITY_SQOS_PRESENT, 0)
    with PipeConnection(handle) as conn:
        pid = w.DWORD()
        if (not activation.kernel.GetNamedPipeServerProcessId(w.HANDLE(handle), c.byref(pid))
                or str(pid.value) != address.split('-')[0]):
            raise ValueError('Desktop process changed')
        win.SetNamedPipeHandleState(handle, win.PIPE_READMODE_MESSAGE, None, None)
        if conn.recv_bytes(5) != b'ready':
            raise ValueError('Desktop did not confirm the operation journal')

        def call(params):
            conn.send_bytes(json.dumps(params).encode('ascii'))
            return json.loads(conn.recv_bytes(_LIMIT))

        yield call


@contextmanager
def serve(execution, project, folder, mode, authorize):
    import _winapi as win
    from multiprocessing.connection import PipeConnection

    address = str(os.getpid()) + '-' + secrets.token_hex(16)
    flags = win.PIPE_ACCESS_DUPLEX | win.FILE_FLAG_OVERLAPPED | win.FILE_FLAG_FIRST_PIPE_INSTANCE
    kind = win.PIPE_TYPE_MESSAGE | win.PIPE_READMODE_MESSAGE | activation._PIPE_REJECT_REMOTE_CLIENTS
    with activation._private_objects(activation._logon_sid(-1)) as acl:
        handle = win.CreateNamedPipe(_PREFIX + address, flags, kind, 1, 65536, 65536, 0, c.addressof(acl))

    def send(data):
        # A client that stopped reading cannot block shutdown of the desktop.
        write, _ = win.WriteFile(handle, data, overlapped=True)
        if not activation._complete(write, stop=stop, timeout=10000):
            raise OSError('File response was not delivered')

    def listen():
        try:
            if not activation._complete(win.ConnectNamedPipe(handle, overlapped=True), stop=stop):
                return
            pid = w.DWORD()
            if not activation.kernel.GetNamedPipeClientProcessId(w.HANDLE(handle), c.byref(pid)):
                raise ValueError('File caller identity unavailable')
            peer = win.OpenProcess(0x101000, False, pid.value)
            try:
                if not _member(execution.process, peer):
                    raise ValueError('Unexpected file caller')
                send(b'ready')
                execution.member_channel_ready = True
                while win.WaitForSingleObject(stop, 0) == 258:
                    try:
                        if not conn.poll(0.1):
                            continue
                        params = json.loads(conn.recv_bytes(_LIMIT))
                    except (EOFError, BrokenPipeError):
                        # PeekNamedPipe reports ERROR_BROKEN_PIPE when the
                        # idle client has already closed between requests.
                        return
                    if not _member(execution.process, peer):
                        raise ValueError('File caller has exited')
                    send(json.dumps(call(params)).encode('ascii'))
            finally:
                win.CloseHandle(peer)
        except (OSError, ValueError, RuntimeError):
            execution.member_channel_failed = True
        finally:
            conn.close()

    # A lazy client may never start its stdio frontend. Record zero in the host
    # before launch so that this is distinguishable from a missing journal.
    if getattr(execution, 'c_slot', None) is not None:
        from workbench.collaboration import result_slot
        handler = result_slot.journal(execution, journal, project, folder, mode, authorize)
    else:
        observed = None
        if getattr(execution, 'member_role', None) == 'ordinary' or mode == 'write':
            execution.member_tool_events = observed = []
        handler = journal(project, folder, mode, authorize, observed=observed)
    with PipeConnection(handle) as conn, handler as call:
        stop = win.CreateEventW(0, True, False, None)
        try:
            thread = threading.Thread(target=listen, daemon=True, name='CoAgent file access')
            thread.start()
            try:
                yield address
            finally:
                win.SetEvent(stop)
                thread.join()
        finally:
            win.CloseHandle(stop)
