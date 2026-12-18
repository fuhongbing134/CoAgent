"""A local pipe name is a locator, never proof of authority.

One instance, owner-only DACL, no remote clients, no unbounded blocking I/O.
The kernel-authenticated peer must remain inside this execution's live Job.
"""
from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import json
import os
import secrets
import threading
import time

from workbench.delivery.reader import require

ADDRESS = 'COAGENT_DELIVERY_PIPE'
PREFIX = r'\\.\pipe\coagent-delivery-'
MAX_BYTES = 4096
REQUEST = b'snapshot-v1'


class _Security(c.Structure):
    _fields_ = [('size', w.DWORD), ('descriptor', w.LPVOID), ('inherit', w.BOOL)]


def _kernel():
    k = c.WinDLL('kernel32', use_last_error=True)
    for name, ret, args in (
        ('CreateNamedPipeW', w.HANDLE, [w.LPCWSTR, *([w.DWORD] * 6), c.POINTER(_Security)]),
        ('ConnectNamedPipe', w.BOOL, [w.HANDLE, w.LPVOID]),
        ('GetNamedPipeClientProcessId', w.BOOL, [w.HANDLE, c.POINTER(w.DWORD)]),
        ('OpenProcess', w.HANDLE, [w.DWORD, w.BOOL, w.DWORD]),
        ('ReadFile', w.BOOL, [w.HANDLE, w.LPVOID, w.DWORD, c.POINTER(w.DWORD), w.LPVOID]),
        ('WriteFile', w.BOOL, [w.HANDLE, w.LPVOID, w.DWORD, c.POINTER(w.DWORD), w.LPVOID]),
        ('CloseHandle', w.BOOL, [w.HANDLE]),
        ('LocalFree', w.LPVOID, [w.LPVOID]),
    ):
        f = getattr(k, name)
        f.restype, f.argtypes = ret, args
    return k


def _create(k, name):
    convert = c.WinDLL('advapi32', use_last_error=True).ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [w.LPCWSTR, w.DWORD, c.POINTER(w.LPVOID), w.LPVOID]
    sd = w.LPVOID()
    require(convert('D:P(A;;GA;;;OW)', 1, c.byref(sd), None), 'pipe')
    try:
        security = _Security(c.sizeof(_Security), sd, False)
        # DUPLEX | FIRST_PIPE_INSTANCE, BYTE | NOWAIT | REJECT_REMOTE_CLIENTS
        pipe = k.CreateNamedPipeW(name, 0x80003, 0x09, 1, MAX_BYTES, MAX_BYTES, 0, c.byref(security))
        require(pipe and pipe != w.HANDLE(-1).value, 'pipe')
        return pipe
    finally:
        k.LocalFree(sd)


def _member(process, handle):
    if not process:
        return False
    with process._liveness_lock:
        if not process.job_handle or not process.info.hProcess or process._poll() is not None:
            return False
        k = process.api.k
        inside = w.BOOL()
        return bool(k.WaitForSingleObject(handle, 0) == 258 and
                    k.IsProcessInJob(handle, process.job_handle, c.byref(inside)) and inside.value)


def _receive(k, pipe, stop, timeout):
    until = time.monotonic() + timeout
    size = w.DWORD()
    data = c.create_string_buffer(64)
    while not stop.is_set() and time.monotonic() < until:
        if k.ReadFile(pipe, data, len(data), c.byref(size), None):
            return data.raw[:size.value]
        if c.get_last_error() != 232:  # ERROR_NO_DATA
            break
        stop.wait(0.02)
    return b''


def _serve(k, pipe, stop, execution, query, guard):
    peer = None
    try:
        while not stop.is_set():
            if k.ConnectNamedPipe(pipe, None) or c.get_last_error() == 535:
                break
            if c.get_last_error() != 536:  # ERROR_PIPE_LISTENING
                return
            stop.wait(0.04)
        if stop.is_set():
            return
        pid = w.DWORD()
        require(k.GetNamedPipeClientProcessId(pipe, c.byref(pid)), 'peer')
        peer = k.OpenProcess(0x101000, False, pid.value)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        process = execution.process

        def present():
            return (not stop.is_set() and execution.process is process and bool(peer)
                    and _member(process, peer))

        if not present() or _receive(k, pipe, stop, 2) != REQUEST:
            return
        reply = json.dumps(query(present), separators=(',', ':')).encode('ascii') + b'\n'
        if len(reply) > MAX_BYTES:
            return
        # The pipe uses NOWAIT. Only the nonblocking write shares the stop
        # boundary, never the query or the acknowledgement wait.
        with guard() as allowed:
            if not allowed or not present():
                return
            size = w.DWORD()
            if not k.WriteFile(pipe, reply, len(reply), c.byref(size), None) or size.value != len(reply):
                return
        _receive(k, pipe, stop, 2)
    except Exception:
        # The caller gets a fixed failure. Never log request bytes or pipe names.
        return
    finally:
        if peer:
            k.CloseHandle(peer)
        k.CloseHandle(pipe)


@contextmanager
def serve(execution, query, guard):
    k = _kernel()
    name = PREFIX + secrets.token_hex(16)
    pipe = _create(k, name)
    stop = threading.Event()
    worker = threading.Thread(target=_serve, args=(k, pipe, stop, execution, query, guard), daemon=True)
    try:
        worker.start()
        yield {ADDRESS: name, ADDRESS + '_PID': str(os.getpid())}
    finally:
        stop.set()
        if worker.ident is None:
            k.CloseHandle(pipe)
        else:
            worker.join(5)
