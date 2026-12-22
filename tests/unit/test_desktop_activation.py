"""Desktop activation uses ephemeral kernel objects only, no app or database."""
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import uuid

from workbench.desktop.activation import SingleInstance

_CHILD = """
import sys
from workbench.desktop.activation import SingleInstance
with SingleInstance(sys.argv[1]) as instance:
    print(instance.primary, instance.activate(timeout=3), flush=True)
"""


@unittest.skipUnless(os.name == "nt", "Windows logon activation")
class ActivationTest(unittest.TestCase):
    def setUp(self):
        self.namespace = "CoAgent.Unit." + uuid.uuid4().hex

    def test_other_process_can_only_show_and_release_allows_restart(self):
        calls = []
        with SingleInstance(self.namespace) as owner:
            self.assertTrue(owner.primary)
            owner.listen(lambda: calls.append("show") is None)
            child = subprocess.run(
                [sys.executable, "-B", "-c", _CHILD, self.namespace],
                cwd=Path(__file__).resolve().parents[2], check=True, timeout=10,
                capture_output=True, text=True)
            self.assertEqual("False True", child.stdout.strip())
            self.assertEqual(["show"], calls)
        with SingleInstance(self.namespace) as fresh:
            self.assertTrue(fresh.primary)
            fresh.listen(lambda: True)

    def test_no_listener_does_not_give_second_instance_ownership(self):
        with SingleInstance(self.namespace) as owner, SingleInstance(self.namespace) as other:
            self.assertFalse(other.activate(timeout=.05))
            self.assertFalse(other.primary)
            with self.assertRaises(RuntimeError):
                other.listen(lambda: True)
            with self.assertRaises(RuntimeError):
                owner.activate()
            with SingleInstance(self.namespace + "other") as separate:
                self.assertTrue(separate.primary)

    def test_simultaneous_clicks_during_startup(self):
        def launch():
            with SingleInstance(self.namespace) as item:
                return not item.primary and item.activate(timeout=3)

        with SingleInstance(self.namespace) as owner, ThreadPoolExecutor(4) as pool:
            pending = [pool.submit(launch) for _ in range(8)]
            show = threading.Event()
            owner.listen(lambda: show.set() is None)
            self.assertTrue(all(f.result(timeout=5) for f in pending))
            self.assertTrue(show.is_set())
            with self.assertRaises(RuntimeError):
                owner.listen(lambda: True)

    def test_refused_request_and_mismatched_logon(self):
        with SingleInstance(self.namespace) as owner, SingleInstance(self.namespace) as other:
            answers = iter([False, True, True])
            owner.listen(lambda: next(answers))
            self.assertFalse(other.activate())
            with patch("workbench.desktop.activation._logon_sid", return_value="another logon"):
                self.assertFalse(other.activate())
            self.assertTrue(other.activate())

    def test_client_cannot_write_commands_or_paths(self):
        import _winapi as win
        with SingleInstance(self.namespace) as owner:
            owner.listen(lambda: True)
            with self.assertRaises(PermissionError):
                handle = win.CreateFile(owner._pipe, win.GENERIC_WRITE, 0, 0, win.OPEN_EXISTING,
                                        win.FILE_FLAG_OVERLAPPED, 0)
                win.CloseHandle(handle)

    def test_callback_error_is_not_an_ack_and_next_request_works(self):
        attempts = iter([False, True])

        def show():
            if not next(attempts):
                raise RuntimeError("simulated window teardown")
            return True

        with SingleInstance(self.namespace) as owner, SingleInstance(self.namespace) as other:
            owner.listen(show)
            with self.assertLogs(level="WARNING"):
                self.assertFalse(other.activate())
            self.assertTrue(other.activate())

    def test_late_ack_does_not_satisfy_another_request(self):
        allow = threading.Event()
        count = []

        def show():
            count.append(1)
            return len(count) == 1 and allow.wait(timeout=2)

        with SingleInstance(self.namespace) as owner, SingleInstance(self.namespace) as other:
            owner.listen(show)
            self.assertFalse(other.activate(timeout=.15))
            allow.set()
            self.assertFalse(other.activate(timeout=2))
            self.assertEqual(2, len(count))
