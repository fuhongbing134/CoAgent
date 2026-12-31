"""Local directory identity shared by admission and Codex startup policy."""
import ctypes
import ntpath
import os
from pathlib import Path
import stat


def local_scope(raw, *, report_errors=False):
    """Read a fixed local chain without resolving aliases. Only file checks need OS errors."""
    if os.name != 'nt' or not isinstance(raw, str) or '%' in raw or '~' in raw:
        return None
    drive, tail = ntpath.splitdrive(raw)
    if (len(drive) != 2 or not drive[0].isalpha() or drive[1] != ':' or not tail.startswith(('\\', '/'))
            or any(part in {'.', '..'} for part in raw.replace('/', '\\').split('\\'))):
        return None
    get_type = ctypes.WinDLL('kernel32', use_last_error=True).GetDriveTypeW
    get_type.argtypes, get_type.restype = [ctypes.c_wchar_p], ctypes.c_uint
    if get_type(drive + '\\') != 3:  # DRIVE_FIXED; mapped network drives are excluded.
        return None
    entries = []
    path = Path(drive + '\\')
    try:
        # Without the drive, doubled separators can turn the next two components into a UNC anchor.
        for part in (None, *Path(raw).parts[1:]):
            if part is not None:
                path = path / part
            info = path.lstat()
            if (not stat.S_ISDIR(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400
                    or not info.st_ino):
                return None
            entries.append([str(path), info.st_dev, info.st_ino])
    except OSError:
        if report_errors:
            raise
        return None
    return dict(raw=raw, path=os.path.normcase(str(path)), directories=entries)
