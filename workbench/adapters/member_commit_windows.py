"""Publish one managed edit on a local NTFS file, or refuse it before any direct write."""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
from functools import lru_cache, partial
import stat
import struct

from workbench.adapters import workspace_files_windows as win

_FIXED = 3
_TRANSACTIONS = 0x00200000  # FILE_SUPPORTS_TRANSACTIONS
_OPEN_EXISTING = 3
_WRITE_ATTRIBUTES = 0x100
_BACKUP_SEMANTICS = 0x02000000
_INVALID = C.c_void_p(-1).value
_PLAIN = (stat.FILE_ATTRIBUTE_NORMAL | stat.FILE_ATTRIBUTE_ARCHIVE
          | stat.FILE_ATTRIBUTE_NOT_CONTENT_INDEXED)

kernel = win.kernel
kernel.GetDriveTypeW.argtypes = [W.LPCWSTR]
kernel.GetVolumeInformationByHandleW.argtypes = [
    W.HANDLE, W.LPWSTR, W.DWORD, C.c_void_p, C.c_void_p, C.POINTER(W.DWORD), W.LPWSTR, W.DWORD,
]


def _require(value):
    if not value or value == _INVALID:
        raise C.WinError(C.get_last_error())
    return value


def _info(handle, kind, size):
    buf = C.create_string_buffer(size)
    _require(kernel.GetFileInformationByHandleEx(handle, kind, buf, size))
    return buf.raw


def identity(handle):
    """Keep volume and full file ID in memory. Unsupported queries must not break reads."""
    try:
        return _info(handle, 18, 24)  # FILE_ID_INFO
    except OSError:
        return None


def _volume(path, handle):
    flags = W.DWORD()
    fs = C.create_unicode_buffer(64)
    _require(kernel.GetVolumeInformationByHandleW(
        handle, None, 0, None, None, C.byref(flags), fs, len(fs)))
    if (kernel.GetDriveTypeW(path.anchor) != _FIXED or fs.value != 'NTFS'
            or not flags.value & _TRANSACTIONS):
        raise ValueError('Unsupported volume for protected edits')


def _plain(handle):
    attrs = int.from_bytes(_info(handle, 9, 8)[:4], 'little')  # FILE_ATTRIBUTE_TAG_INFO
    if not attrs or attrs & ~_PLAIN:
        raise ValueError('Unsupported file attributes')
    # FILE_STREAM_INFO: exactly one unnamed $DATA stream. More entries either
    # overflow the fixed buffer or give a nonzero NextEntryOffset.
    stream = _info(handle, 7, 40)
    next_entry, length = struct.unpack_from('<II', stream)
    unnamed = '::$DATA'.encode('utf-16-le')
    if next_entry or length != len(unnamed) or stream[24:24 + length] != unnamed:
        raise ValueError('Unsupported data streams')


@lru_cache(maxsize=1)
def _apis():
    # A missing optional API must not disable ordinary reads or exclusive creation.
    try:
        tm = C.WinDLL('ktmw32', use_last_error=True, winmode=0x800)  # system32 only
        tm.CreateTransaction.argtypes = [
            C.c_void_p, C.c_void_p, W.DWORD, W.DWORD, W.DWORD, W.DWORD, W.LPCWSTR,
        ]
        tm.CreateTransaction.restype = W.HANDLE
        tm.CommitTransaction.argtypes = tm.RollbackTransaction.argtypes = [W.HANDLE]
        create = kernel.CreateFileTransactedW
        create.argtypes = [*kernel.CreateFileW.argtypes, W.HANDLE, C.c_void_p, C.c_void_p]
        create.restype = W.HANDLE
    except AttributeError as error:
        raise OSError('File transactions unavailable') from error
    return tm, create


@contextmanager
def _view(create, tx, path, *, directory=False):
    # Enlist directory attributes in the same conflict set as the file. We
    # never set them. Read-only attribute access would permit late changes.
    access = win.READ_ATTRIBUTES | _WRITE_ATTRIBUTES if directory else 0x80000000 | win.GENERIC_WRITE
    share = win.SHARE_READ | win.SHARE_WRITE if directory else win.SHARE_READ
    flags = win.OPEN_REPARSE_POINT | (_BACKUP_SEMANTICS if directory else 0)
    handle = _require(create('\\\\?\\' + str(path), access, share, None, _OPEN_EXISTING,
                             flags, None, tx, None, None))
    try:
        yield handle
    finally:
        _require(kernel.CloseHandle(handle))


def commit(path, original, prepare):
    """Only an explicit, verified change may cross the synchronous commit boundary."""
    _volume(path, original)
    _plain(original)
    key = identity(original)
    if key is None:
        raise ValueError('Missing file identity')
    tm, create = _apis()
    tx = _require(tm.CreateTransaction(None, None, 0, 0, 0, 30000, None))
    attempting = False
    try:
        # The parent-relative guard stays open across this full-name API.
        # Validate both objects before passing the transactional handle to the writer.
        with _view(create, tx, path) as view:
            if identity(view) != key:
                raise ValueError('File changed before transaction')
            _plain(view)
            changed = prepare(view, partial(_view, create, tx, directory=True))
        # TxF retains the writer lock after the last file handle closes.
        if changed:
            attempting = True
            _require(tm.CommitTransaction(tx))
        return changed
    finally:
        try:
            if not attempting:
                _require(tm.RollbackTransaction(tx))
        finally:
            # Closing the last transaction handle also aborts an uncommitted
            # transaction. Never compensate by rewriting the visible pathname.
            kernel.CloseHandle(tx)
