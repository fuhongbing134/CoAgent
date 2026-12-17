"""Run the model settings panel against synthetic responses and a local DOM."""
from pathlib import Path
import shutil
import subprocess
import unittest

from workbench.web.page import PAGE


class ModelSettingsPanelTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('node'), 'Node.js required for frontend regression checks')
    def test_model_settings_and_session_reset(self):
        result = subprocess.run(
            ['node', str(Path(__file__).with_suffix('.cjs'))],
            input=PAGE, text=True, encoding='utf-8', capture_output=True, timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
