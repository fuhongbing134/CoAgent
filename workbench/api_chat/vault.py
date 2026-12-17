"""One non-roaming generic credential per local workbench, accessed only by name."""
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass, field
from functools import cache
import re
import sys

from .policy import valid_key


class VaultError(Exception):
    """Storage unavailable, unrecognized, or changed. Never expose native error data."""


@dataclass(frozen=True)
class SavedKey:
    version: str
    key: str = field(repr=False)


_GENERIC = 1
_LOCAL_MACHINE = 2  # Same user, same machine, across logon sessions.
_NOT_FOUND = 1168
_PREFIX = b'CoAgent1:'
_MAX_BLOB = len(_PREFIX) + 32 + 512


class _Credential(c.Structure):
    # CREDENTIALW (wincred.h). No attributes or alias are used.
    _fields_ = [
        ('Flags', w.DWORD), ('Type', w.DWORD), ('TargetName', w.LPWSTR),
        ('Comment', w.LPWSTR), ('LastWritten', w.FILETIME),
        ('CredentialBlobSize', w.DWORD), ('CredentialBlob', c.c_void_p),
        ('Persist', w.DWORD), ('AttributeCount', w.DWORD), ('Attributes', c.c_void_p),
        ('TargetAlias', w.LPWSTR), ('UserName', w.LPWSTR),
    ]


_PCred = c.POINTER(_Credential)


@cache
def _api():
    if sys.platform != 'win32':
        raise VaultError()
    try:
        dll = c.WinDLL('advapi32.dll', use_last_error=True, winmode=0x800)  # System32
        dll.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(_PCred)]
        dll.CredWriteW.argtypes = [_PCred, w.DWORD]
        dll.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
        dll.CredReadW.restype = dll.CredWriteW.restype = dll.CredDeleteW.restype = w.BOOL
        dll.CredFree.argtypes = [c.c_void_p]
        dll.CredFree.restype = None
        return dll
    except (AttributeError, OSError):
        raise VaultError() from None


def _decode(data):
    if not data.startswith(_PREFIX) or not data.isascii():
        raise VaultError()
    value = data[len(_PREFIX):].decode('ascii')
    version, key = value[:32], value[32:]
    if not re.fullmatch('[a-f0-9]{32}', version) or not valid_key(key):
        raise VaultError()
    return SavedKey(version, key)


@dataclass(frozen=True)
class WindowsVault:
    scope: str

    @property
    def _target(self):
        if type(self.scope) is not str or not re.fullmatch('[a-f0-9]{64}', self.scope):
            raise VaultError()
        return 'CoAgent/DeepSeek/' + self.scope

    def read(self):
        dll = _api()
        ptr = _PCred()
        if not dll.CredReadW(self._target, _GENERIC, 0, c.byref(ptr)):
            if c.get_last_error() == _NOT_FOUND:
                return None
            raise VaultError()
        try:
            item = ptr.contents
            size, blob = item.CredentialBlobSize, item.CredentialBlob
            if item.Persist != _LOCAL_MACHINE or not blob or not 0 < size <= _MAX_BLOB:
                raise VaultError()
            try:
                return _decode(c.string_at(blob, size))
            finally:
                c.memset(blob, 0, size)
        finally:
            dll.CredFree(ptr)

    def write(self, record):
        # The service supplies a freshly generated version and a validated ASCII key.
        dll = _api()
        target = self._target
        blob = c.create_string_buffer(_PREFIX + (record.version + record.key).encode('ascii'))
        try:
            item = _Credential(Type=_GENERIC, TargetName=target, UserName='DeepSeek',
                               CredentialBlobSize=c.sizeof(blob) - 1,
                               CredentialBlob=c.addressof(blob), Persist=_LOCAL_MACHINE)
            if not dll.CredWriteW(c.byref(item), 0):
                raise VaultError()
        finally:
            c.memset(blob, 0, c.sizeof(blob))

    def delete(self):
        if not _api().CredDeleteW(self._target, _GENERIC, 0):
            raise VaultError()
