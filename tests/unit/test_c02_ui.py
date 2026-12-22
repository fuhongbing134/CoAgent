"""Exercise the shipped page script against controlled task snapshots and responses."""
import shutil
import subprocess
import unittest
from pathlib import Path

from workbench.web.page import PAGE


class CorrectionCardTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node.js required for UI checks")
    def test_confirmation_and_deadline(self):
        script = PAGE.split("<script>", 1)[1].split("</script>", 1)[0]
        result = subprocess.run(
            ["node", str(Path(__file__).with_suffix(".cjs"))],
            input=script, encoding="utf-8", capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS correction", result.stdout)
