"""Format 2 bounds and namespace. Format 1 retains its original restrictions."""
import os
from pathlib import PurePosixPath
import re

MIB = 1024 * 1024
# maximum number, individual bytes, combined bytes
LIMITS = {
    "application": (700, 12 * MIB, 40 * MIB),
    "runtime": (64, 20 * MIB, 60 * MIB),
    "dependency": (2200, 20 * MIB, 110 * MIB),
    "template": (20, 256 * 1024, 2 * MIB),
}
CATEGORIES = {"deps": "dependency", "runtime": "runtime"}
RUNTIME = frozenset("""
    python.exe pythonw.exe python313.dll python3.dll vcruntime140.dll vcruntime140_1.dll
    LICENSE.txt pyexpat.pyd select.pyd unicodedata.pyd winsound.pyd _asyncio.pyd _bz2.pyd
    _ctypes.pyd _decimal.pyd _elementtree.pyd _hashlib.pyd _lzma.pyd _multiprocessing.pyd
    _overlapped.pyd _queue.pyd _socket.pyd _sqlite3.pyd _ssl.pyd _uuid.pyd _wmi.pyd _zoneinfo.pyd
    libcrypto-3.dll libffi-8.dll libssl-3.dll sqlite3.dll python313.zip python313._pth python.cat
    components.json
""".split())
DEPENDENCIES = frozenset("""
    annotated_types anyio attr attrs bottle.py certifi cffi click clr.py clr_loader cryptography
    _cffi_backend.cp313-win_amd64.pyd h11 httpcore httpx httpx_sse idna jsonschema
    jsonschema_specifications mcp proxy_tools pycparser pydantic pydantic_core pydantic_settings
    jwt pythoncom.py pythonnet dotenv python_multipart multipart pywin32_system32 win32 win32com
    win32comext referencing rpds sniffio sse_starlette starlette typing_extensions.py
    typing_inspection uvicorn webview
""".split())
REQUIRED = {"desktop_client.pyw", "workbench/desktop/child.py", "workbench/desktop/coagent.ico",
            "workbench/desktop/first_run.py", "workbench/desktop/shell.py", "workbench/desktop/welcome.py",
            "workbench/desktop/maintenance.py", "workbench/desktop/upgrade.py", "workbench/desktop/install.py",
            "workbench/desktop/embedded.py", "deps/win32/win32api.pyd", "deps/win32/win32process.pyd",
            "deps/mcp/__init__.py", "deps/webview/__init__.py", "deps/pywin32_system32/pywintypes313.dll",
            "deps/pywin32_system32/pythoncom313.dll", "web_chat.py", "agent_bridge.py"}
INVALID = "无法核实独立安装清单。请核对安装文件。"


def category(name):
    if name == "workbench/desktop/first_run.py":  # Includes both first-use text templates.
        return "template"
    return CATEGORIES.get(name.split("/")[0], "application")


def _allowed(name, group):
    parts = name.split("/")
    path = PurePosixPath(name)
    if group == "runtime":
        return len(parts) == 2 and parts[1] in RUNTIME
    if group == "template":
        return name == "workbench/desktop/first_run.py"
    if group == "dependency":
        if len(parts) < 2:
            return False
        if re.fullmatch(r"[a-z_0-9]+-[a-z0-9.]+\.dist-info", parts[1]):
            return ((len(parts) == 3 and (parts[2] == "METADATA" or parts[2].startswith("LICENSE")))
                    or (len(parts) == 4 and parts[2] == "licenses"
                        and parts[3].startswith(("LICENSE", "COPYING", "AUTHORS"))))
        return parts[1] in DEPENDENCIES and (
            path.suffix in {".py", ".js", ".json", ".dll", ".pyd", ".h", ".cfg", ".pem", ".txt"}
            or name.startswith("deps/jsonschema_specifications/schemas/") and not path.suffix)
    return (name in {"THIRD_PARTY_NOTICES.txt", "desktop_client.pyw", "agent_bridge.py", "web_chat.py", "dsh-headless-auth.patch.yml",
                     "workbench/adapters/dsh_progress.patch.json", "workbench/adapters/dsh_progress_bridge.mjs",
                     "workbench/desktop/coagent.ico", "workbench/web/mermaid/render.js",
                     "workbench/web/mermaid/frame.html", "workbench/web/mermaid/mermaid-11.12.2.min.js",
                     "workbench/web/mermaid/LICENSE"}
            or parts[0] == "workbench" and path.suffix == ".py")


def validate(files):
    if (type(files) is not dict or not REQUIRED <= files.keys()
            or not all("runtime/" + name in files for name in RUNTIME)):
        raise ValueError(INVALID)
    totals = dict.fromkeys(LIMITS, 0)
    counts = dict.fromkeys(LIMITS, 0)
    seen = {}
    for name, meta in files.items():
        group = category(name)
        if (type(meta) is not dict or meta.keys() != {"category", "size", "sha256"}
                or meta["category"] != group or type(meta["size"]) is not int
                or type(meta["sha256"]) is not str or not re.fullmatch("[0-9a-f]{64}", meta["sha256"])):
            raise ValueError(INVALID)
        count, maximum, total = LIMITS[group]
        counts[group] += 1
        totals[group] += meta["size"]
        if counts[group] > count or not 0 <= meta["size"] <= maximum or totals[group] > total:
            raise ValueError(INVALID)
        parts = name.split("/")
        if len(name) > 190 or len(parts) > 16:
            raise ValueError(INVALID)
        for index, part in enumerate(parts, 1):
            if (not re.fullmatch(r"[A-Za-z0-9_+\-][A-Za-z0-9_.+\-]*", part)
                    or part.endswith(".") or part.casefold() == "__pycache__"
                    or (os.name == "nt" and os.path.isreserved(part))):
                raise ValueError(INVALID)
            prefix = "/".join(parts[:index])
            entry = (prefix, index == len(parts))
            if seen.setdefault(prefix.casefold(), entry) != entry:
                raise ValueError(INVALID)
        if not _allowed(name, group):
            raise ValueError(INVALID)
