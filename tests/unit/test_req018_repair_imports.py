"""REQ-018 A16/A22. Verify the reviewed import edges without executing any entry."""
import ast
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.delivery import local, repair_checks, repair_imports as imports
from workbench.delivery.reader import Unavailable

ROOT = Path(__file__).resolve().parents[2]
DIRECT = 'workbench/execution/managed_process.py'
PRODUCT = 'workbench/collaboration/collaboration_entry.py'
DOCS = 'workbench/documents/answers.py'
HEAD = 'a' * 40
TREE = 'b' * 40
BROKEN = 'def add(a,b): return a+b\nvalue = add(1)\n'
BASE = 'def add(a,b): return a+b\nvalue = add(1,0)\n'


def source(path):
    # These two objects have CRLF in Git. The others may have CRLF only
    # in the Windows checkout. Compare the actual repository representation.
    data = (ROOT / path).read_bytes().replace(b'\r\n', b'\n')
    if path in ('tests/unit/test_collaboration_entry.py', 'tests/unit/test_execution_tracking.py'):
        return data.replace(b'\n', b'\r\n')
    return data


class PinnedImportTests(unittest.TestCase):
    def setUp(self):
        self.target = object()
        self.git = Mock()
        self.git.head.return_value = ('feature', HEAD)
        self.git.run.side_effect = self.reply
        self.enterContext(patch.object(imports, 'Git', return_value=self.git))

    def reply(self, *args, **kwargs):
        if args == ('rev-parse', '--verify', HEAD + '^{tree}'):
            return TREE.encode() + b'\n'
        self.assertEqual(args, ('ls-tree', '-rz', HEAD))
        return b''.join(f'100644 blob {oid}\t{path}\0'.encode() for path, oid in self.entries.items())

    def fixture(self, path, step):
        pins = imports._pinned(step, path)
        self.entries = {p: local._blob(source(p)) for p in pins}
        self.entries[path] = local._blob(BROKEN.encode())
        return SimpleNamespace(target=self.target, head=HEAD, branch='feature', tree=TREE,
                               files={path: BROKEN}, base={path: BASE}, eligible=[path],
                               sources={path: SimpleNamespace(mode='100644', blob_eol='\n')})

    def assert_stops(self, snapshot, step, path):
        with self.assertRaisesRegex(Unavailable, '^diagnosis$'):
            imports.require_import(self.target, lambda: True, snapshot, step, path)

    def test_live_workflow_and_manifest_match_the_fixed_unconditional_edges(self):
        workflow = source(imports.WORKFLOW)
        self.assertIn(b'python -B tools/ci/run_offline.py', workflow)
        self.assertIn(b"unittest discover -s tests/unit -p 'test_docs_*.py'", workflow)
        manifest = source('tools/ci/manifest.py').decode()
        for step, routes in imports._IMPORTS.items():
            for entry, oid, modules in routes:
                with self.subTest(step=step, entry=entry):
                    body = source(entry)
                    self.assertEqual(local._blob(body), oid)
                    if step == 'docs':
                        self.assertTrue(Path(entry).match('tests/unit/test_docs_*.py'))
                    elif entry != imports._RUNNER:
                        self.assertIn('"' + Path(entry).stem + '.', manifest)
                    top = {node.module for node in ast.parse(body).body
                           if isinstance(node, ast.ImportFrom) and node.level == 0}
                    for module in modules:
                        self.assertIn('workbench.' + module.replace('/', '.'), top)
                        self.assertTrue((ROOT / ('workbench/' + module + '.py')).is_file())

    def test_real_entry_digests_and_synthetic_failing_module_in_pinned_tree(self):
        for path, step in [(DIRECT, 'offline'), (PRODUCT, 'offline'), (DOCS, 'docs')]:
            with self.subTest(step=step, path=path):
                snapshot = self.fixture(path, step)
                issue = repair_checks.issue_path(snapshot, (path,))
                self.assertEqual(issue, path)
                imports.require_import(self.target, lambda: True, snapshot, step, issue)
        self.assertEqual(self.git.recheck.call_count, 3)

    def test_absent_edge_wrong_step_script_change_or_unbound_module_stop(self):
        snapshot = self.fixture(PRODUCT, 'offline')
        self.assert_stops(snapshot, 'docs', PRODUCT)
        self.assert_stops(snapshot, 'other', PRODUCT)
        snapshot.eligible.append('workbench/mathx.py')
        self.assert_stops(snapshot, 'offline', 'workbench/mathx.py')
        for name in tuple(self.entries):
            with self.subTest(changed=name), patch.dict(self.entries, {name: 'f' * 40}):
                self.assert_stops(snapshot, 'offline', PRODUCT)
        snapshot.tree = 'f' * 40
        self.assert_stops(snapshot, 'offline', PRODUCT)
        self.git.recheck.assert_not_called()

    def test_shadow_ambiguous_parent_and_alternate_sources_stop(self):
        snapshot = self.fixture(DIRECT, 'offline')
        for name in ('tools/__init__.py', 'tools/ci/workbench/__init__.py', 'tools/ci/workbench.py',
                     'tools/ci/manifest/__init__.py',
                     'workbench/execution/managed_process/__init__.py', 'workbench/execution/managed_process.pyc',
                     'workbench/execution/managed_process.cp313-win_amd64.pyd'):
            with self.subTest(shadow=name), patch.dict(self.entries, {name: 'c' * 40}):
                self.assert_stops(snapshot, 'offline', DIRECT)
        self.git.head.return_value = ('other', HEAD)
        self.assert_stops(snapshot, 'offline', DIRECT)

    def test_unsupported_error_cannot_trigger_a_worker(self):
        snapshot = self.fixture(DIRECT, 'offline')
        for text in (BASE, BROKEN.replace('add(1)', 'add(side_effect())'), 'raise SystemExit\n' + BROKEN,
                     'exit()\n' + BROKEN, BROKEN.replace('add(a,b)', 'add(a=exit(), *, b)'),
                     BROKEN.replace('add(1)', 'add(\n1)'), 'assert False)\n', 'value = x( # comment\n'):
            snapshot.files[DIRECT] = text
            with self.assertRaisesRegex(Unavailable, 'diagnosis'):
                repair_checks.issue_path(snapshot, (DIRECT,))
        snapshot.files[DIRECT] = 'def broken(a)\n    return a\n'
        self.assertEqual(repair_checks.issue_path(snapshot, (DIRECT,)), DIRECT)
