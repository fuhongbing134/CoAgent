"""Policy preparation and real prompt assembly, without a CLI or service."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tools import timeout_test_environment as environment
from workbench.prompts.context import build_agent_prompt


class TestWorkspacePolicy(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()

    def test_three_backend_prompts_read_policy_from_isolated_directory(self):
        database = self.root / 'context.db'
        with closing(sqlite3.connect(database)) as db:
            db.executescript('''
                CREATE TABLE agents(agent_id TEXT, name TEXT);
                CREATE TABLE workbench_messages(sender_id TEXT, recipient_id TEXT,
                    content TEXT, created_at TEXT, id INTEGER, conversation_id TEXT, status TEXT);
                CREATE TABLE messages(sender_id TEXT, recipient_id TEXT,
                    content TEXT, created_at TEXT, id INTEGER, conversation_id TEXT);
            ''')
        def opened():
            db = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True)
            db.row_factory = sqlite3.Row
            return db
        with self.assertRaises(FileNotFoundError):
            build_agent_prompt('test', 'codex', 1, 'hello', self.workspace,
                               open_database=opened, max_messages=30, max_message_chars=3000)
        environment.prepare_workspace_policy(self.workspace)
        for agent in ('codex', 'deepseek-harness', 'grok'):
            with self.subTest(agent=agent):
                prompt = build_agent_prompt('test', agent, 1, 'hello', self.workspace,
                    open_database=opened, max_messages=30, max_message_chars=3000)
                self.assertIn(str(self.workspace), prompt)
                self.assertIn('requirements-analysis-spec', prompt)
                self.assertIn((environment.SOURCE / 'specs' / 'CODE_WRITING_SPEC.md').as_posix(), prompt)
        self.assertEqual(len(list((self.workspace / 'specs').glob('*.md'))), 8)

    def fixture_source(self):
        source = self.root / 'source'
        (source / 'specs').mkdir(parents=True)
        (source / 'AGENTS.md').write_text('[index](specs/README.md)', encoding='utf-8')
        (source / 'specs' / 'README.md').write_text('[entry](../AGENTS.md#heading)', encoding='utf-8')
        return source

    def test_repeat_and_source_refresh_preserve_task_files(self):
        source = self.fixture_source()
        user = self.workspace / 'user.txt'
        user.write_text('keep', encoding='utf-8')
        with patch.object(environment, 'SOURCE', source):
            environment.prepare_workspace_policy(self.workspace)
            first = (self.workspace / 'AGENTS.md').read_bytes()
            environment.prepare_workspace_policy(self.workspace)
            self.assertEqual((self.workspace / 'AGENTS.md').read_bytes(), first)
            (source / 'AGENTS.md').write_text('updated', encoding='utf-8')
            environment.prepare_workspace_policy(self.workspace)
        self.assertIn('updated', (self.workspace / 'AGENTS.md').read_text(encoding='utf-8'))
        self.assertEqual(user.read_text(encoding='utf-8'), 'keep')
        self.assertIn(source.as_posix() + '/AGENTS.md#heading',
                      (self.workspace / 'specs' / 'README.md').read_text(encoding='utf-8'))

    def test_modified_policy_refuses_before_updating_other_files(self):
        source = self.fixture_source()
        with patch.object(environment, 'SOURCE', source):
            environment.prepare_workspace_policy(self.workspace)
            agents = self.workspace / 'AGENTS.md'
            agents.write_text('user policy', encoding='utf-8')
            index = self.workspace / 'specs' / 'README.md'
            original = index.read_bytes()
            (source / 'specs' / 'README.md').write_text('new index', encoding='utf-8')
            with self.assertRaisesRegex(RuntimeError, 'overwrite user policy'):
                environment.prepare_workspace_policy(self.workspace)
            self.assertEqual(agents.read_text(encoding='utf-8'), 'user policy')
            self.assertEqual(index.read_bytes(), original)

    def test_existing_unmanaged_policy_is_not_overwritten(self):
        agents = self.workspace / 'AGENTS.md'
        agents.write_text('custom entry', encoding='utf-8')
        with self.assertRaisesRegex(RuntimeError, 'overwrite user policy'):
            environment.prepare_workspace_policy(self.workspace)
        self.assertEqual(agents.read_text(encoding='utf-8'), 'custom entry')

    def test_hardlinked_policy_is_rejected_without_changing_original(self):
        original = self.root / 'original.md'
        original.write_text('keep original', encoding='utf-8')
        try:
            os.link(original, self.workspace / 'AGENTS.md')
        except PermissionError:
            self.skipTest('Host denies hard-link creation')
        with self.assertRaisesRegex(RuntimeError, 'share storage'):
            environment.prepare_workspace_policy(self.workspace)
        self.assertEqual(original.read_text(encoding='utf-8'), 'keep original')


if __name__ == '__main__':
    unittest.main()
