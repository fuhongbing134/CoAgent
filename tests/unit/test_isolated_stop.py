import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path

from workbench.collaboration.isolated_stop import IsolatedStop


@unittest.skipUnless(os.name == "nt", "requires Windows managed processes")
class IsolatedStopTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(directory) / "arbitration.db"
        self.runner = IsolatedStop.create(self.path)
        self.other = IsolatedStop(self.path)
        self.command = [sys.executable, "-c", "import time; time.sleep(10)"]

    def test_stop_at_either_side_of_os_resume(self):
        for stage, resumed in (("before_resume", 0), ("after_resume", 1)):
            with self.subTest(stage=stage):
                self.runner.add_job(stage, 2)
                run_id = self.runner.claim(stage)
                observed = []

                def stop(name, process):
                    if name == stage:
                        observed.append((process.pid, process.creation_filetime()))
                        subprocess.run(
                            [sys.executable, "-B", "-c",
                             "import sys; from workbench.collaboration.isolated_stop import IsolatedStop; "
                             "IsolatedStop(sys.argv[1]).stop(sys.argv[2])", str(self.path), stage],
                            check=True, timeout=5,
                        )

                result = self.runner.dispatch(stage, run_id, self.command, on_stage=stop)
                row = self.other.recover(stage)
                self.assertEqual(result.exit_evidence, "confirmed")
                self.assertEqual(observed, [(row["pid"], row["created"])])
                self.assertEqual((row["run_id"], row["outcome"], row["resumed"], row["used"]),
                                 (run_id, "cancelled", resumed, 1))
                self.assertEqual(row["resume_intent"], resumed)
                self.assertIsNone(self.other.claim(stage))
                self.assertIsNone(self.other.dispatch(stage, run_id, self.command))

    def test_stop_before_claim_or_dispatch_and_last_round(self):
        for job, limit in (("stopped", 2), ("last_round", 1), ("claimed", 2)):
            self.runner.add_job(job, limit)
        run_id = self.runner.claim("claimed")
        self.other.stop("stopped")
        self.other.stop("claimed")
        self.assertIsNone(self.runner.claim("stopped"))
        self.assertIsNone(self.runner.claim("last_round"))
        self.assertIsNone(self.runner.dispatch("claimed", run_id, self.command))
        self.assertEqual(self.other.recover("claimed")["used"], 1)

    def test_persisted_resume_intent_is_never_replayed(self):
        self.runner.add_job("job", 3)
        run_id = self.runner.claim("job")
        with self.runner._lock("job"), self.runner._connect() as db:
            db.execute("UPDATE isolated_stop_jobs SET state='resume_intent' WHERE job_id='job'")
        reopened = IsolatedStop(self.path)
        self.assertIsNone(reopened.claim("job"))
        self.assertIsNone(reopened.dispatch("job", run_id, self.command))
        row = reopened.recover("job")
        self.assertEqual((row["run_id"], row["state"], row["used"], row["exit_evidence"]),
                         (run_id, "resume_intent", 1, None))

    def test_abandoned_job_mutex_blocks_dispatch_on_acquisition(self):
        self.runner.add_job("job", 2)
        run_id = self.runner.claim("job")
        guard = self.runner._lock("job")
        acquired = []

        def abandon():
            acquired.append(guard.__enter__())
            # Keep the handle open while its owning thread exits.

        worker = threading.Thread(target=abandon)
        worker.start()
        worker.join(timeout=5)
        self.assertFalse(worker.is_alive())
        self.assertEqual(acquired, [False])
        try:
            self.assertIsNone(self.other.dispatch("job", run_id, self.command))
            row = self.other.recover("job")
            self.assertEqual((row["state"], row["used"], row["pid"]), ("claimed", 1, None))
        finally:
            guard.__exit__(None, None, None)
