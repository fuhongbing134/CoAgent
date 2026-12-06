"""Assistant display data stays separate from CLI tools and formal replies."""
import json
import unittest

from workbench.execution.progress_stream import AssistantStream


def wire(event):
    return (json.dumps(event, ensure_ascii=False) + '\n').encode('utf-8')


class AssistantStreamTests(unittest.TestCase):
    def test_codex_filters_tool_reasoning_and_stderr_with_split_utf8(self):
        emitted = []
        stream = AssistantStream('codex', emitted.append)
        stream.feed('stderr', b'RAW_STDERR_SECRET\n')
        data = b''.join(wire(event) for event in [
            {'type': 'item.completed', 'item': {'type': 'command_execution', 'aggregated_output': 'TOOL_SECRET'}},
            {'type': 'item.completed', 'item': {'type': 'reasoning', 'text': 'REASONING_SECRET'}},
            {'type': 'item.completed', 'item': {'id': 'a', 'type': 'agent_message', 'text': '中文🙂进度'}},
        ])
        for byte in data:
            stream.feed('stdout', bytes([byte]))
        stream.finish()
        self.assertEqual(''.join(emitted), '中文🙂进度')

    def test_grok_only_known_text_is_displayed(self):
        emitted = []
        stream = AssistantStream('grok', emitted.append)
        for event in [{'type': 'tool', 'data': 'TOOL_SECRET'},
                      {'type': 'text', 'data': '已完成第一步'},
                      {'type': 'end', 'sessionId': 'owned', 'stopReason': 'end_turn'}]:
            stream.feed('stdout', wire(event))
        stream.finish()
        self.assertEqual(''.join(emitted), '已完成第一步')

    def test_split_protocol_fence_and_invitation_are_not_preview(self):
        emitted = []
        stream = AssistantStream('grok', emitted.append)
        for text in ['可见说明\n``', '`agent-collaboration\n',
                     '{"protocol_version":1,"status":"completed"}\n```\n@Grok']:
            stream.feed('stdout', wire({'type': 'text', 'data': text}))
        stream.finish()
        shown = ''.join(emitted)
        self.assertIn('可见说明', shown)
        for hidden in ['agent-collaboration', 'protocol_version', '@Grok']:
            self.assertNotIn(hidden, shown)

    def test_obvious_credentials_controls_and_urls_are_scrubbed(self):
        emitted = []
        stream = AssistantStream('grok', emitted.append)
        stream.feed('stdout', wire({'type': 'text', 'data':
            '进度 token=do-not-display password="quoted secret" https://private.example/x \x1b[31m'}))
        stream.finish()
        shown = ''.join(emitted)
        self.assertIn('进度', shown)
        for hidden in ['do-not-display', 'quoted secret', 'private.example', '\x1b']:
            self.assertNotIn(hidden, shown)

    def test_unknown_and_malformed_events_do_not_become_assistant_text(self):
        emitted = []
        stream = AssistantStream('codex', emitted.append)
        for chunk in [b'not-json\n', b'[]\n', wire({'type': 'unknown', 'text': 'UNKNOWN_SECRET'})]:
            stream.feed('stdout', chunk)
        stream.finish()
        self.assertEqual(emitted, [])
