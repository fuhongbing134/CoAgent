"""Single-selection Windows Common Item Dialog on the settings form's STA."""
from contextlib import ExitStack
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
from uuid import UUID

from workbench.execution.local_directory import local_scope
from .settings import cli_path, local_path


_FILE_OPEN_DIALOG = UUID("dc1c5a9c-e88a-4dde-a5a1-60f82a20aef7").bytes_le
_IID_OPEN = UUID("d57c7288-d4ad-4768-be02-9d969532d960").bytes_le
_IID_ITEM = UUID("43826d1e-e718-42ee-bc55-a1e261c37bfe").bytes_le
_THIS_PC = "::{20D04FE0-3AEA-1069-A2D8-08002B30309D}"
_CANCELLED = -2147023673  # HRESULT_FROM_WIN32(ERROR_CANCELLED)
_SIGDN_FILESYSPATH = 0x80058000
_FOS_NOCHANGEDIR, _FOS_PICKFOLDERS, _FOS_FORCEFILESYSTEM = 0x8, 0x20, 0x40
_FOS_PATHMUSTEXIST, _FOS_FILEMUSTEXIST = 0x800, 0x1000
_FOS_NODEREFERENCELINKS, _FOS_DONTADDTORECENT = 0x100000, 0x2000000


class _Filter(C.Structure):
    _fields_ = [("name", W.LPCWSTR), ("pattern", W.LPCWSTR)]


if os.name == "nt":
    # pywin32 311 has IShellItem but no IFileOpenDialog wrapper. Use the
    # Windows SDK vtable slots directly, with HRESULT checking except on Show.
    _out = C.POINTER(W.LPVOID)
    _create = C.WinDLL("ole32").CoCreateInstance
    _create.argtypes = W.LPCVOID, W.LPVOID, W.DWORD, W.LPCVOID, _out
    _create.restype = C.HRESULT
    _parse = C.WinDLL("shell32").SHCreateItemFromParsingName
    _parse.argtypes = W.LPCWSTR, W.LPVOID, W.LPCVOID, _out
    _parse.restype = C.HRESULT
    _free = C.WinDLL("ole32").CoTaskMemFree
    _free.argtypes, _free.restype = (W.LPVOID,), None

    _release = C.WINFUNCTYPE(W.ULONG)(2, "Release")
    _show = C.WINFUNCTYPE(W.LONG, W.HWND)(3, "Show")
    _types = C.WINFUNCTYPE(C.HRESULT, W.UINT, C.POINTER(_Filter))(4, "SetFileTypes")
    _options = C.WINFUNCTYPE(C.HRESULT, W.DWORD)(9, "SetOptions")
    _folder = C.WINFUNCTYPE(C.HRESULT, W.LPVOID)(12, "SetFolder")
    _result = C.WINFUNCTYPE(C.HRESULT, _out)(20, "GetResult")
    _name = C.WINFUNCTYPE(C.HRESULT, W.DWORD, C.POINTER(W.LPWSTR))(5, "GetDisplayName")


def choose_path(form, mode: str, initial: str) -> str | None:
    """Only a confirmed selection changes the field. Let the caller report failures."""
    if mode not in ("folder", "file", "cli"):
        raise ValueError("未知的选择类型。")
    start = str(Path(initial) if mode == "folder" else Path(initial).parent)
    # SetFolder overrides remembered locations. This PC cannot itself be selected.
    location = start if local_scope(start) else _THIS_PC
    flags = (_FOS_NOCHANGEDIR | _FOS_FORCEFILESYSTEM | _FOS_PATHMUSTEXIST |
             _FOS_NODEREFERENCELINKS | _FOS_DONTADDTORECENT)
    flags |= _FOS_PICKFOLDERS if mode == "folder" else _FOS_FILEMUSTEXIST

    with ExitStack() as stack:
        dialog, folder, item = W.LPVOID(), W.LPVOID(), W.LPVOID()
        _create(_FILE_OPEN_DIALOG, None, 1, _IID_OPEN, C.byref(dialog))  # CLSCTX_INPROC_SERVER
        stack.callback(_release, dialog)
        _options(dialog, flags)
        if mode == "cli":
            programs = _Filter("本机命令程序", "*.exe;*.cmd;*.bat")
            _types(dialog, 1, C.byref(programs))
        _parse(location, None, _IID_ITEM, C.byref(folder))
        stack.callback(_release, folder)
        _folder(dialog, folder)
        status = _show(dialog, form.Handle.ToInt64())
        if status == _CANCELLED:
            return None
        if status != 0:
            raise C.WinError(status)
        _result(dialog, C.byref(item))
        stack.callback(_release, item)
        path = W.LPWSTR()
        _name(item, _SIGDN_FILESYSPATH, C.byref(path))
        stack.callback(_free, path)
        return str(cli_path(path.value) if mode == "cli" else local_path(path.value))
