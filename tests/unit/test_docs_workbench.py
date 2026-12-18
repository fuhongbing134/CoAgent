"""Real workbench restarts with only temporary Git, SQLite and user data."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest

from tests.unit import test_docs_catalog as fixtures


def _open_workbench():
    """Run in a fresh interpreter so no existing web/bridge globals can leak in."""
    from importlib.util import find_spec
    from types import SimpleNamespace
    from unittest.mock import patch

    if find_spec("mcp") is None:
        # The offline CI image has no MCP transport. Only replace decorator
        # registration. The real bridge still initializes its SQLite schema.
        registrar = SimpleNamespace(tool=lambda: lambda function: function)
        sys.modules["mcp.server.fastmcp"] = SimpleNamespace(FastMCP=lambda name: registrar)

    database = Path(os.environ["AGENT_BRIDGE_DB"])
    base = Path(os.environ["LOCALAPPDATA"]) / "CoAgent" / "docs-qa"
    project = Path(os.environ.pop("AGENT_DOCS_SOURCE_ROOT"))
    import web_chat as web
    from workbench.documents.generation import NativeBackend

    web.PROJECT_DIR = project
    if web.DB_PATH != database or "AGENT_DOCS_DATA_ROOT" in os.environ:
        raise RuntimeError("Unexpected workbench fixture configuration")
    with patch.object(NativeBackend, "generate", side_effect=AssertionError("unexpected model call")) as generate:
        with web.startup_server(0):
            lazy = web.DOCS_SERVICE is None and not base.exists()
            service = web.docs_service()
            state = service.prepare()
            chat = service.conversation(state["active_conversation_id"])
            print(json.dumps(dict(lazy=lazy, default_root=service.data_root.parent == base,
                                  startup=web.DOCS_STARTUP, source=chat["source_commit"], scope=chat["scope"],
                                  available=state["generation"]["available"], authorized=state["authorized"],
                                  snapshot=state["active_snapshot"], chats=state["conversations"])))
        generate.assert_not_called()


@unittest.skipUnless(shutil.which("git"), "Local Git required")
class DocsWorkbenchTests(unittest.TestCase):
    def test_lazy_default_storage_restores_original_snapshot_without_model(self):
        case = fixtures.CatalogTests()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.git("checkout", "-qb", "feature/guide")
        case.write("README.md", "First version")
        first = case.commit()
        root = case.root.resolve()
        env = {k: v for k, v in os.environ.items()
               if k.upper() in {"SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "LANG"}}
        env.update(TEMP=str(root), TMP=str(root), TMPDIR=str(root), HOME=str(root), USERPROFILE=str(root),
                   LOCALAPPDATA=str(root / "local"), APPDATA=str(root / "roaming"), CODEX_HOME=str(root / "codex"),
                   AGENT_BRIDGE_DB=str(root / "fixture.db"), AGENT_DOCS_SOURCE_ROOT=str(case.repo.resolve()),
                   AGENT_TEXT_CHAT_ROOT=str(root / "api"), AGENT_MODEL_SETTINGS_DIR=str(root / "settings"),
                   AGENT_DOCS_CODEX_EXE=str(root / "missing.exe"))

        def start():
            flags = ["-S"] if sys.flags.no_site else []
            run = subprocess.run([sys.executable, "-B", *flags, "-c",
                                  "from tests.unit.test_docs_workbench import _open_workbench; _open_workbench()"],
                                 cwd=Path(__file__).resolve().parents[2], env=env, timeout=45, capture_output=True)
            self.assertEqual(run.returncode, 0, run.stderr.decode("utf-8", "replace"))
            value = json.loads(run.stdout)
            self.assertTrue(value["default_root"])
            self.assertFalse(value["available"] or value["authorized"])
            self.assertEqual(value["source"], first)
            self.assertEqual(value["scope"], ["README.md"])
            self.assertEqual(len(value["chats"]), 1)
            return value

        original = start()
        self.assertTrue(original["lazy"])
        self.assertEqual(original["startup"], {"branch": "feature/guide", "source_commit": first})
        case.write("README.md", "Second version")
        second = case.commit()
        reopened = start()
        self.assertEqual(reopened["startup"], {"branch": "feature/guide", "source_commit": second})
        self.assertEqual(reopened["snapshot"], original["snapshot"])
        self.assertEqual(reopened["chats"], original["chats"])
