"""One durable intent is sufficient to prohibit a second controlled run."""
from pathlib import Path
from types import SimpleNamespace
import sys,tempfile,unittest
from unittest.mock import Mock,patch

TOOLS=Path(__file__).resolve().parents[2]/'tools/r3_main_sync'


class IntegrationIntentTests(unittest.TestCase):
    def test_production_wrong_package_root_rejects_before_any_target_or_runtime_action(self):
        import json
        with tempfile.TemporaryDirectory() as directory,patch.object(sys,'path',[str(TOOLS),*sys.path]):
            import sync_core, sync_cli
            package=Path(directory);target=package/'must-not-be-created'
            (package/'manifest.json').write_text(json.dumps(dict(package_id=sync_core.ID,fixture_only=False)),encoding='utf-8')
            with patch.object(sync_core,'PACKAGE',package),patch.object(sync_core,'bind_target') as bind,\
                    patch.object(sync_core,'offline') as offline,patch.object(sys,'argv',['sync_cli','check','--target',str(target)]):
                with self.assertRaisesRegex(ValueError,'Wrong production package root'):
                    sync_cli.main()
                bind.assert_not_called();offline.assert_not_called()
            self.assertFalse(target.exists())
            self.assertEqual([p.name for p in package.iterdir()],['manifest.json'])

    def test_intent_without_result_never_starts_another_host_or_worker(self):
        with tempfile.TemporaryDirectory() as directory,patch.object(sys,'path',[str(TOOLS),*sys.path]):
            import integration
            run=Path(directory)
            (run/'startup-existing.json').write_text('{}',encoding='utf-8')
            (run/'integration-intent.json').write_text('{"nonce":"prior-unknown-outcome"}',encoding='utf-8')
            host=Mock(side_effect=AssertionError('A second integration must not start'))
            web=SimpleNamespace(startup_server=host)
            prepared=({},run,{},run,{},'180',[],web)
            before=sorted(p.name for p in run.iterdir())
            with patch.object(integration,'prepared',return_value=prepared):
                with self.assertRaisesRegex(ValueError,'never replay an unknown outcome'):
                    integration.integrate(run)
            host.assert_not_called()
            self.assertEqual(sorted(p.name for p in run.iterdir()),before)
