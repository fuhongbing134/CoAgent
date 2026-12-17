"""No real profile access by default. Native test uses only its own random target."""
import ctypes as c
import os
import secrets
import sys
import unittest
from unittest.mock import patch

from workbench.api_chat import vault


def synthetic():
    return vault.SavedKey(secrets.token_hex(16), 'test-' + secrets.token_hex(24))


class VaultTests(unittest.TestCase):
    def setUp(self):
        self.dll = self.enterContext(patch.object(vault, '_api')).return_value
        self.store = vault.WindowsVault('a' * 64)
        self.item = synthetic()

    def provide(self, data, persist=2):
        buf = c.create_string_buffer(data)
        entry = vault._Credential(CredentialBlobSize=len(data), CredentialBlob=c.cast(buf, c.c_void_p),
                                  Type=1, Persist=persist)

        def read(target, kind, flags, out):
            self.assertEqual((target, kind, flags), ('CoAgent/DeepSeek/' + 'a' * 64, 1, 0))
            c.cast(out, c.POINTER(vault._PCred))[0] = c.pointer(entry)
            return True

        self.dll.CredReadW.side_effect = read
        return buf

    def test_round_trip_and_exact_native_arguments(self):
        def write(ptr, flags):
            item = c.cast(ptr, vault._PCred).contents
            self.assertEqual((item.Type, item.Persist, flags), (1, 2, 0))
            self.assertEqual(item.TargetName, 'CoAgent/DeepSeek/' + 'a' * 64)
            self.data = c.string_at(item.CredentialBlob, item.CredentialBlobSize)
            return True

        self.dll.CredWriteW.side_effect = write
        self.store.write(self.item)
        self.assertNotIn(self.item.key, repr(self.item))
        buf = self.provide(self.data)
        self.assertEqual(self.store.read(), self.item)
        self.assertFalse(any(buf.raw))
        self.dll.CredFree.assert_called_once()
        self.store.delete()
        self.dll.CredDeleteW.assert_called_once_with('CoAgent/DeepSeek/' + 'a' * 64, 1, 0)

    def test_refuse_unknown_formats_and_release_all_allocations(self):
        good = vault._PREFIX + b'a' * 32
        cases = [(b'invalid', 2), (good + b'x' * 513, 2), (good + b'bad key\n', 2),
                 (good + b'x' * 8, 3), (good + b'\xff' * 8, 2), (good + b'xs', 2)]
        for data, persist in cases:
            self.provide(data, persist)
            self.assertRaises(vault.VaultError, self.store.read)
        self.assertEqual(self.dll.CredFree.call_count, len(cases))

    def test_absence_is_distinct_from_read_or_write_failure(self):
        self.dll.CredReadW.return_value = False
        with patch.object(c, 'get_last_error', side_effect=[1168, 5], create=True):
            self.assertIsNone(self.store.read())
            self.assertRaises(vault.VaultError, self.store.read)
        self.dll.CredFree.assert_not_called()
        self.dll.CredWriteW.return_value = False
        self.assertRaises(vault.VaultError, self.store.write, self.item)
        self.dll.CredDeleteW.assert_not_called()
        self.dll.CredDeleteW.return_value = False
        self.assertRaises(vault.VaultError, self.store.delete)

    def test_scope_is_not_an_arbitrary_credential_name(self):
        store = vault.WindowsVault('anything/else')
        self.assertRaises(vault.VaultError, store.read)
        self.assertRaises(vault.VaultError, store.write, self.item)
        self.assertRaises(vault.VaultError, store.delete)
        self.assertFalse(self.dll.method_calls)


class PlatformTests(unittest.TestCase):
    def test_no_credentials_backend_on_unsupported_platform(self):
        with patch.object(sys, 'platform', 'linux'):
            self.assertRaises(vault.VaultError, vault._api.__wrapped__)

    @unittest.skipUnless(sys.platform == 'win32' and os.getenv('REQ015_NATIVE_VAULT_TEST') == '1',
                         'requires explicit Windows synthetic credential test')
    def test_native_temporary_item(self):
        scope = secrets.token_hex(32)
        store = vault.WindowsVault(scope)
        first, second = synthetic(), synthetic()
        self.assertIsNone(store.read())
        try:
            store.write(first)
            self.assertEqual(vault.WindowsVault(scope).read(), first)
            store.write(second)
            self.assertEqual(store.read(), second)
        finally:
            if store.read() in (first, second):
                store.delete()
        self.assertIsNone(store.read())
