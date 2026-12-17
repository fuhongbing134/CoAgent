"""Run the manual L1 safeguards offline. No key or upstream network required."""
from unittest.mock import patch
import os
import tempfile
import unittest

from tests.integration.text_chat_server import FIRST, SECOND, LimitedLive
from tests.unit import test_req013_models as cli
from workbench.api_chat.provider import ProviderError


class HandoffTests(unittest.TestCase):
    def setUp(self):
        factory = self.enterContext(patch('workbench.api_chat.provider.DeepSeek'))
        self.fake = factory.return_value
        self.fake.catalog.return_value = {
            'deepseek-flash': {'levels': ['off', 'high'], 'max_tokens': 2048}}
        self.live = LimitedLive()

    def generate(self, messages, effort='off', model='deepseek-flash', limit=512):
        return self.live.generate('synthetic', model, effort, messages, limit, lambda *_: None, None)

    def test_exact_l1_only(self):
        options = self.live.catalog('synthetic')
        self.assertEqual(options, {'deepseek-flash': {'levels': ['off'], 'max_tokens': 512}})
        self.assertRaises(ProviderError, self.live.catalog, 'synthetic')
        one = [{'role':'user', 'content':FIRST}]
        self.assertRaises(ProviderError, self.generate, [{'role':'user', 'content':'other'}])
        self.assertRaises(ProviderError, self.generate, one, 'high')
        self.assertRaises(ProviderError, self.generate, one, model='deepseek-v4-pro')
        self.assertRaises(ProviderError, self.generate, one, limit=513)
        self.fake.generate.assert_not_called()
        self.fake.generate.side_effect = lambda *args: args[5]('answer', '已记住')
        self.generate(one)
        self.assertRaises(ProviderError, self.generate, one)
        two = one + [{'role':'assistant', 'content':'已记住'}, {'role':'user', 'content':SECOND}]
        self.assertRaises(ProviderError, self.generate, two[1:])
        self.generate(two)
        self.assertRaises(ProviderError, self.generate, two)
        self.assertEqual((self.fake.catalog.call_count, self.fake.generate.call_count), (1, 2))
        self.assertEqual((self.live.catalogs, self.live.sends), (1, 2))

    def test_failed_l1_not_replayed(self):
        self.live.catalog('synthetic')
        self.fake.generate.side_effect = ProviderError('network')
        for _ in range(2):
            self.assertRaises(ProviderError, self.generate, [{'role':'user', 'content':FIRST}])
        self.fake.generate.assert_called_once()

    def test_enabled_chat_does_not_receive_cli_broadcast_or_direct(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch('workbench.api_chat.service.DeepSeek', return_value=self.fake))
        self.enterContext(patch.dict(os.environ, AGENT_TEXT_CHAT='1', AGENT_TEXT_CHAT_ROOT=root))
        fixture = cli.ModelHTTPTests()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.assertIsNotNone(fixture.server.text_chat)
        fixture.call('/api/text-chat/create', {'title':'default'})
        fixture.call('/api/text-chat/connect', {'key':'synthetic'})
        self.enterContext(patch.object(cli.ManagedProcess, 'run',
            lambda owner, args, **kw: fixture.native(owner, args, **kw)))
        state = cli.settings.defaults()
        for agent in cli.settings.MODELS:
            state['agents'][agent]['model'] = cli.settings.MODELS[agent][0]
        fixture.call(cli.API, state)
        fixture.send(list(cli.settings.MODELS))
        fixture.send(['codex'])
        self.assertEqual(len(fixture.commands), 4)
        self.fake.catalog.assert_called_once()
        self.fake.generate.assert_not_called()
        self.assertEqual(fixture.call('/api/text-chat/list', {})['chats'][0]['count'], 0)
