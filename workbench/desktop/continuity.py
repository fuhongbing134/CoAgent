"""Detect out-of-session changes without writing a desktop identifier into SQLite."""
import ctypes
import hashlib
from pathlib import Path
import stat


def _stamp(path, *, optional=False):
    # st_ctime on Windows can mean creation time. Use the NT change time too,
    # since ordinary copy/restore utilities can preserve the last-write time.
    from workbench.adapters import workspace_files_windows as win

    # FILE_READ_DATA enforces sharing. Metadata-only opens allow a rename.
    handle = win.kernel.CreateFileW(str(path), win.READ_ATTRIBUTES | 1,
                                    win.SHARE_READ | win.SHARE_WRITE, None, 3,
                                    win.OPEN_REPARSE_POINT, None)
    if handle == ctypes.c_void_p(-1).value:
        error = ctypes.get_last_error()
        if optional and error == 2:  # ERROR_FILE_NOT_FOUND, only at open.
            return None
        raise ctypes.WinError(error)
    try:
        # Keep the name pinned while checking the size, even for an empty WAL.
        info = path.lstat()
        if (win.check_handle(handle) != path or not stat.S_ISREG(info.st_mode)
                or info.st_nlink != 1 or not info.st_ino
                or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise ValueError("无法确认原库或日志文件身份。")
        # FILE_BASIC_INFO: creation, access, last write, change, attributes.
        basic = (ctypes.c_int64 * 5)()
        if not win.kernel.GetFileInformationByHandleEx(handle, 0, basic, ctypes.sizeof(basic)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not basic[3]:
            raise ValueError("无法核对原库的变更时间。")
        return info.st_dev, info.st_ino, info.st_size, basic[0], basic[2], basic[3]
    finally:
        win.kernel.CloseHandle(handle)


def checkpoints(database):
    """Return the current and pre-0.3.3 digests from a single observation."""
    path = Path(database)
    main = _stamp(path)
    wal = _stamp(path.with_name(path.name + "-wal"), optional=True)
    journal = _stamp(path.with_name(path.name + "-journal"), optional=True)

    def digest(log):
        return hashlib.sha256(repr([main, log, journal]).encode("ascii")).hexdigest()

    original = digest(wal)
    # A read-only SQLite connection may leave a WAL with no header or frames.
    # Only a verified zero-byte WAL is equivalent to absence, never a journal.
    if wal is not None and wal[2] == 0:
        return digest(None), original
    return original, original


def checkpoint(database):
    """Only compare across idle periods. Always persist the normalized form."""
    return checkpoints(database)[0]
