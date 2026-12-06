import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tests.unit.test_collaboration_foundation import payload
from workbench.collaboration.isolated_retry import IsolatedRetryService, TemporaryResourceFailure


class IsolatedRetryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "isolated.db"
        self.now = 0
        self.invocations = []
        self.failures = 2
        self.clean = True
        self.service = IsolatedRetryService.create(self.path, self.script, self.clock,
                                                    fixture_version="test-v1")
        entry = dict(payload(), status="request_collaboration")
        self.service.register_entry("job", "conversation", "codex", "Request",
                                    entry, "Plan\n@DeepSeek Harness")

    def clock(self):
        return self.now

    def reopen(self):
        return IsolatedRetryService(self.path, self.script, self.clock, fixture_version="test-v1")

    def script(self, attempt, agent, instruction):
        self.invocations.append(attempt)
        if attempt.task_id == "research" and attempt.number < self.failures:
            return TemporaryResourceFailure(attempt, True, self.clean, True, True)
        reply = payload()
        del reply["plan"]
        return "Done\n```agent-collaboration\n" + json.dumps(reply) + "\n```"

    def drive(self):
        self.service.drive("job")

    def used(self):
        return self.service.store.snapshot("job")["used"]

    def test_concurrent_claim_after_restart_and_dependency_release(self):
        self.drive()
        self.now = 999
        self.reopen().drive("job")
        self.assertEqual(self.used(), 2)
        self.now = 1000
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda _: self.reopen().drive("job"), range(2)))
        self.assertEqual(self.used(), 3)
        self.now = 2999
        self.drive()
        self.assertEqual(self.used(), 3)
        self.now = 3000
        self.reopen().drive("job")
        self.drive()
        self.drive()
        self.assertEqual([(a.task_id, a.number) for a in self.invocations],
                         [("research", 0), ("research", 1), ("research", 2), ("review", 0)])
        self.assertEqual(self.used(), 5)

    def test_retry_limit(self):
        self.failures = 3
        for self.now in (0, 1000, 3000, 10000):
            self.drive()
        self.assertEqual([a.number for a in self.invocations], [0, 1, 2])
        self.assertEqual(self.used(), 4)

    def test_residual_or_unknown_files_are_preserved(self):
        marker = self.path.with_suffix(".txt")
        marker.write_text("preserve", encoding="utf-8")
        self.clean = False
        self.drive()
        self.now = 5000
        self.drive()
        self.assertEqual(len(self.invocations), 1)
        self.assertEqual(marker.read_text(encoding="utf-8"), "preserve")
        self.assertEqual(self.used(), 2)

    def test_unknown_transport_failure_is_not_retried(self):
        def lost(*args):
            raise TimeoutError("lost")

        self.service.invoke = lost
        self.drive()
        self.now = 5000
        self.drive()
        self.assertEqual(self.used(), 2)

    def test_budget_is_rechecked_at_claim(self):
        self.drive()
        self.service.store.operate("job", "conversation", "limit", "set_limit", round_limit=4)
        self.now = 1000
        self.drive()
        self.assertEqual(self.used(), 2)
        self.assertEqual(len(self.invocations), 1)

    def test_authorization_is_rechecked_after_backoff(self):
        # Make the authorized collaborator fail so its retry needs a live grant.
        self.failures = 0
        original = self.script

        def script(attempt, agent, instruction):
            if attempt.task_id == "review":
                self.invocations.append(attempt)
                return TemporaryResourceFailure(attempt, True, True, True, True)
            return original(attempt, agent, instruction)

        self.service.invoke = script
        self.drive()
        self.drive()
        with self.service.store.transaction() as db:
            db.execute("UPDATE collab_authorizations SET targets='[]' WHERE job_id='job'")
        self.now = 1000
        self.drive()
        self.assertEqual(self.used(), 3)
        self.assertEqual(len(self.invocations), 2)

    def test_stop_prevents_claimed_dispatch_and_preserves_charge(self):
        self.service._claim("job")
        self.service.store.operate("job", "conversation", "stop", "stop")
        self.reopen().drive("job")
        self.assertEqual(self.used(), 2)
        self.assertEqual(self.invocations, [])

    def test_started_attempt_without_result_is_never_replayed(self):
        self.service._claim("job")
        with self.service.store.transaction() as db:
            db.execute("UPDATE isolated_retry_attempts SET state='started'")
        self.reopen().drive("job")
        self.assertEqual(self.used(), 2)
        self.assertEqual(self.invocations, [])

    def test_unstarted_claim_resumes_without_extra_charge(self):
        _, attempt = self.service._claim("job")
        self.reopen().drive("job")
        self.assertEqual(self.invocations, [attempt])
        self.assertEqual(self.used(), 2)
