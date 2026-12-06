"""Real Windows Job/output evidence, without a DB, HTTP service or model.

This is the capture/timing layer only. It does not certify scheduler admission,
backend permissions, durable output publication or browser visibility.
"""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
import uuid

from workbench.execution.managed_process import ManagedProcess


FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'r6_r7_native_output.py'


@unittest.skipUnless(os.name == 'nt', 'Real Windows Job API required')
class NativeJointStreamTests(unittest.TestCase):
    def run_pair(self, grok_exit):
        with tempfile.TemporaryDirectory(prefix='r6-r7-native-') as temporary:
            directory = Path(temporary)
            (directory / '.r6-r7-native-fixture').write_text('owned', encoding='ascii')
            release = directory / 'release'
            token = uuid.uuid4().hex
            lock = threading.Lock()
            processes = {agent: ManagedProcess() for agent in ('codex', 'grok')}
            captured = {agent: {'stdout': bytearray(), 'stderr': bytearray()}
                        for agent in processes}
            observed = {agent: [] for agent in processes}
            seen_at = {}
            violations = []

            def output(agent, stream, chunk):
                with lock:
                    if stream not in captured[agent] or not isinstance(chunk, bytes):
                        violations.append((agent, stream, type(chunk).__name__))
                        return
                    captured[agent][stream].extend(chunk)
                    expected = f'{agent}/{token}: 中文🙂中间输出'.encode('utf-8')
                    if stream == 'stdout' and expected in captured[agent][stream]:
                        seen_at.setdefault(agent, time.monotonic_ns())

            def observation(agent, kind, instant):
                with lock:
                    if type(instant) is not int:
                        violations.append((agent, kind, type(instant).__name__))
                    observed[agent].append((kind, instant))

            def launch(agent):
                return processes[agent].run(
                    [sys.executable, '-I', '-B', str(FIXTURE), '--adapter', agent,
                     '--token', token, '--ready', str(directory / (agent + '.ready')),
                     '--release', str(release), '--exit-code', str(grok_exit if agent == 'grok' else 0)],
                    cwd=directory, timeout=20, cleanup_timeout=2,
                    on_output=lambda stream, chunk: output(agent, stream, chunk),
                    on_observation=lambda kind, instant: observation(agent, kind, instant),
                )

            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = {agent: pool.submit(launch, agent) for agent in processes}
                try:
                    deadline = time.monotonic() + 12
                    intervals = None
                    while time.monotonic() < deadline:
                        with lock:
                            snapshots = {agent: list(events) for agent, events in observed.items()}
                            both_texts = len(seen_at) == 2
                        bounds = {}
                        for agent, events in snapshots.items():
                            starts = [instant for kind, instant in events if kind == 'resumed_after']
                            alive = [instant for kind, instant in events if kind == 'alive']
                            if starts and alive:
                                bounds[agent] = (starts[0], alive[-1])
                        if (both_texts and all((directory / (agent + '.ready')).is_file()
                                              for agent in processes) and len(bounds) == 2
                                and min(end for start, end in bounds.values())
                                > max(start for start, end in bounds.values())):
                            intervals = bounds
                            break
                        if any(future.done() for future in futures.values()):
                            self.fail('A native child finished before the shared release barrier')
                        time.sleep(.01)

                    self.assertIsNotNone(intervals, 'Two live output streams/positive conservative overlap absent')
                    self.assertTrue(all(not future.done() for future in futures.values()))
                    self.assertFalse(release.exists())
                    self.assertEqual(violations, [])
                    for agent in processes:
                        ready = json.loads((directory / (agent + '.ready')).read_text(encoding='utf-8'))
                        self.assertEqual(ready['pid'], processes[agent].pid)
                        self.assertEqual(ready['adapter'], agent)
                    released_at = time.monotonic_ns()
                    self.assertTrue(all(instant < released_at for instant in seen_at.values()))
                finally:
                    # Every failure also releases the owned fixtures; no orphaned test wait.
                    release.write_text(token, encoding='ascii')

                results = {agent: future.result(timeout=8) for agent, future in futures.items()}

            for agent, result in results.items():
                expected_exit = grok_exit if agent == 'grok' else 0
                self.assertEqual((result.returncode, result.exit_evidence), (expected_exit, 'confirmed'))
                self.assertEqual(result.outcome, 'completed' if expected_exit == 0 else 'failed')
                # Live callbacks contain only observations made while the original
                # process was alive. Fast final tail is captured independently.
                self.assertTrue(result.stdout.startswith(bytes(captured[agent]['stdout'])))
                self.assertTrue(result.stderr.startswith(bytes(captured[agent]['stderr'])))
                self.assertIn(f'FINAL_PROOF/{agent}/{token}\n'.encode('ascii'), result.stdout)
                self.assertNotIn(b'RAW_STDERR_SECRET', result.stdout)
                self.assertIn(b'RAW_STDERR_SECRET/' + agent.encode('ascii'), result.stderr)
                event = json.loads(result.stdout.decode('utf-8').splitlines()[0])
                text = event['item']['text'] if agent == 'codex' else event['data']
                self.assertEqual(text, f'{agent}/{token}: 中文🙂中间输出')
                exits = [instant for kind, instant in observed[agent] if kind == 'exit_observed']
                self.assertEqual(len(exits), 1)
                self.assertGreaterEqual(exits[0], released_at)
                self.assertGreaterEqual(exits[0], intervals[agent][1])

    def test_two_native_outputs_precede_exit_with_positive_conservative_overlap(self):
        self.run_pair(0)

    def test_one_native_failure_preserves_other_output_and_exit_evidence(self):
        self.run_pair(73)
