import json
from pathlib import Path
import tempfile
import unittest

from tools.ci.package_artifacts import package_artifacts


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'public'
        self.source.mkdir()
        (self.source / 'summary.json').write_text(json.dumps({'version': 1}), encoding='utf-8')
        (self.source / 'summary.md').write_text('No private source material.\n', encoding='utf-8')

    def test_whitelist_and_hashes(self):
        output = self.root / 'upload'
        result = package_artifacts(self.source, output)
        self.assertEqual(set(result), {'summary.json', 'summary.md'})
        self.assertEqual((output / 'summary.md').read_bytes(), (self.source / 'summary.md').read_bytes())
        self.assertEqual(json.loads((output / 'artifact-manifest.json').read_text())['files'], result)

    def test_reject_database_private_path_and_overwrite(self):
        output = self.root / 'upload'
        for name, contents in [('state.db', 'secret'), ('summary.md', r'C:\Users\private\output')]:
            with self.subTest(name=name):
                path = self.source / name
                path.write_text(contents, encoding='utf-8')
                with self.assertRaises(ValueError):
                    package_artifacts(self.source, output)
                self.assertFalse(output.exists())
                if name == 'state.db':
                    path.unlink()
        (self.source / 'summary.md').write_text('safe', encoding='utf-8')
        output.mkdir()
        with self.assertRaises(ValueError):
            package_artifacts(self.source, output)

    def test_reject_oversize_and_junction(self):
        from unittest.mock import patch
        with patch('tools.ci.package_artifacts.MAX_FILE_BYTES', 2):
            with self.assertRaisesRegex(ValueError, 'size'):
                package_artifacts(self.source, self.root / 'large')
        # Check the alias gate without requiring the host's symlink privileges.
        with patch.object(Path, 'is_junction', return_value=True):
            with self.assertRaisesRegex(ValueError, 'alias'):
                package_artifacts(self.source, self.root / 'alias')
