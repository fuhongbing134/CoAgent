import unittest
from pathlib import Path
from unittest.mock import patch
from workbench.adapters import chat_runtime as rt


class Selection(unittest.TestCase):
    @patch('workbench.adapters.parallel_policy.verified_binary',return_value=True)
    @patch.object(rt, 'desktop_candidate', return_value='desktop.exe')
    def test_only_chat_is_pinned(self, _, verify):
        env={'PATH':'independent-doc-backend'}
        rt.pin_chat_cli(lambda:'old.exe',env)
        self.assertEqual(env,{'PATH':'independent-doc-backend','CODEX_CLI':str(Path('desktop.exe').resolve())})
        verify.assert_called_once_with('codex','desktop.exe')

    @patch.object(rt, 'desktop_candidate', side_effect=AssertionError)
    def test_user_override(self,_):
        env={'CODEX_CLI':'existing.exe'}
        self.assertEqual(rt.pin_chat_cli(lambda:'existing.exe',env),'existing.exe')
        self.assertEqual(env['CODEX_CLI'],'existing.exe')

    @patch('workbench.adapters.parallel_policy.verified_binary',return_value=False)
    @patch.object(rt,'desktop_candidate',return_value='unverified.exe')
    def test_unknown_candidate_not_promoted(self,_,verify):
        env={}
        rt.pin_chat_cli(lambda:'current.exe',env)
        self.assertEqual(env['CODEX_CLI'],str(Path('current.exe').resolve()))
        self.assertFalse(rt.parallel_status(True,'current.exe','grok.exe')[0])
        self.assertIn('串行',rt.parallel_status(True,'current.exe','grok.exe')[1])

    @patch('workbench.adapters.parallel_policy.verified_binary',return_value=True)
    def test_pair_required(self,verify):
        self.assertFalse(rt.parallel_status(False,'c','g')[0])
        verify.assert_not_called()
        self.assertFalse(rt.parallel_status(True,None,'g')[0])
        self.assertTrue(rt.parallel_status(True,'c','g')[0])
