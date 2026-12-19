"""Standalone stdio adapter. No repository or credential access."""
import ctypes
from ctypes import wintypes
import json
import msvcrt
import os
import re

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

class ReadOnlyServer(FastMCP):
    async def call_tool(self, name, arguments):
        # FastMCP's default argument model silently drops unknown keys.
        if name != 'read_delivery_snapshot' or arguments != {}:
            raise ValueError('Expected one no-argument read')
        return await super().call_tool(name, arguments)


mcp = ReadOnlyServer('delivery_probe', log_level='ERROR')


def read_once():
    path = os.environ.pop('COAGENT_DELIVERY_PIPE', '')
    expected = os.environ.pop('COAGENT_DELIVERY_PIPE_PID', '')
    if not re.fullmatch(re.escape(r'\\.\pipe\coagent-delivery-') + '[a-f0-9]{32}', path):
        return 'UNAVAILABLE'
    get_pid = ctypes.WinDLL('kernel32').GetNamedPipeServerProcessId
    get_pid.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    pid = wintypes.DWORD()
    with open(path, 'r+b', buffering=0) as pipe:
        if not get_pid(msvcrt.get_osfhandle(pipe.fileno()), ctypes.byref(pid)) or str(pid.value) != expected:
            return 'UNAVAILABLE'
        pipe.write(b'snapshot-v1')
        reply = pipe.read(4096)
        if reply.endswith(b'\n'):
            pipe.write(b'ok')
            return json.dumps(json.loads(reply), separators=(',', ':'))
    return 'UNAVAILABLE'


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                      idempotentHint=False, openWorldHint=True))
def read_delivery_snapshot() -> str:
    """Read the registered Git workspace counts, matching GitHub PR and Windows CI status once."""
    try:
        return read_once()
    except Exception:
        return 'UNAVAILABLE'


if __name__ == '__main__':
    mcp.run(transport='stdio')
