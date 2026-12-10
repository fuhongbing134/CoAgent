"""Assistant display data stays separate from CLI tools and formal replies."""
import hashlib
import json
import unittest

from workbench.execution.progress_stream import AssistantStream


def wire(event):
    return (json.dumps(event, ensure_ascii=False) + '\n').encode('utf-8')


class AssistantStreamTests(unittest.TestCase):
    def test_codex_filters_tools_raw_reasoning_and_stderr_with_split_utf8(self):
        emitted = []
        stream = AssistantStream('codex', emitted.append)
        stream.feed('stderr', b'RAW_STDERR_SECRET\n')
        data = b''.join(wire(event) for event in [
            {'type': 'item.completed', 'item': {'type': 'command_execution', 'aggregated_output': 'TOOL_SECRET'}},
            {'type': 'item.completed', 'item': {'type': 'raw_reasoning', 'text': 'REASONING_SECRET'}},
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

    def test_deepseek_blocks_keep_order_and_duplicates_with_split_utf8(self):
        emitted = []
        stream = AssistantStream('deepseek-harness', emitted.append)
        first = wire({'type': 'text', 'text': '中文🙂第一条'})
        stream.feed('stdout', first[:-1])
        self.assertEqual(emitted, [], 'a complete JSON value without a newline is not a committed line')
        stream.feed('stdout', first[-1:])
        data = wire({'type': 'text', 'text': '重复内容'}) * 2
        for byte in data:
            stream.feed('stdout', bytes([byte]))
        stream.finish()
        self.assertEqual(emitted, ['中文🙂第一条', '重复内容', '重复内容'])

    def test_deepseek_rejects_non_public_events_and_wrong_fields(self):
        emitted = []
        stream = AssistantStream('deepseek-harness', emitted.append)
        stream.feed('stderr', wire({'type': 'text', 'text': 'STDERR_ONLY'}))
        for kind in ('thinking', 'tool_call', 'tool_result', 'session', 'status', 'error', 'final', 'unknown'):
            stream.feed('stdout', wire({'type': kind, 'text': 'NON_PUBLIC_' + kind}))
        for event in ({'type': 'text', 'data': 'WRONG_FIELD'},
                      {'type': 'text', 'text': None}, {'type': 'text', 'text': ['NOT_A_STRING']},
                      {'type': 'text', 'text': '   '}):
            stream.feed('stdout', wire(event))
        for chunk in (b'not-json\n', b'[]\n', b'null\n'):
            stream.feed('stdout', chunk)
        stream.feed('stdout', wire({'type': 'text', 'text': '只是公开进度，不能决定任务完成'}))
        stream.finish()
        self.assertEqual(emitted, ['只是公开进度，不能决定任务完成'])
        alias = AssistantStream('deepseek', emitted.append)
        alias.feed('stdout', wire({'type': 'text', 'text': 'UNPROVEN_AGENT_ALIAS'}))
        self.assertEqual(emitted, ['只是公开进度，不能决定任务完成'])

    def test_deepseek_scrubs_one_complete_event_before_publishing(self):
        emitted = []
        stream = AssistantStream('deepseek-harness', emitted.append)
        text = ('中文🙂进度 token=FIXTURE_TOKEN password="fixture quoted value" '
                'Bearer FIXTURE_BEARER https://fixture-private.example/x \x1b[31m\x00\n'
                '```agent-collaboration\n{"status":"completed"}\n```\n@Grok')
        data = wire({'type': 'text', 'text': text})
        for offset in range(0, len(data) - 1, 7):
            stream.feed('stdout', data[offset:min(offset + 7, len(data) - 1)])
            self.assertEqual(emitted, [], 'network chunks cannot publish partially scrubbed text')
        stream.feed('stdout', data[-1:])
        self.assertEqual(len(emitted), 1)
        self.assertIn('中文🙂进度', emitted[0])
        self.assertIn('[redacted]', emitted[0])
        self.assertIn('[url]', emitted[0])
        for hidden in ('FIXTURE_TOKEN', 'fixture quoted value', 'FIXTURE_BEARER',
                       'fixture-private.example', '\x1b', '\x00', 'agent-collaboration', '@Grok'):
            self.assertNotIn(hidden, emitted[0])

    def test_deepseek_independent_blocks_do_not_accumulate_or_latch(self):
        emitted = []
        stream = AssistantStream('deepseek-harness', emitted.append)
        for text in ('alpha', 'beta', 'before\n```code\nhidden', 'next independent block'):
            stream.feed('stdout', wire({'type': 'text', 'text': text}))
        stream.finish()
        self.assertEqual(emitted, ['alpha', 'beta', 'before', 'next independent block'])

    def test_deepseek_oversize_lines_recover_and_finish_discards_tail(self):
        emitted = []
        stream = AssistantStream('deepseek-harness', emitted.append)
        oversized = wire({'type': 'text', 'text': 'x' * 65537})
        stream.feed('stdout', oversized[:65540])
        stream.feed('stdout', oversized[65540:] + wire({'type': 'text', 'text': 'after oversized line'}))
        self.assertEqual(emitted, ['after oversized line'])
        tail = wire({'type': 'text', 'text': 'UNFINISHED_TAIL'})
        stream.feed('stdout', tail[:-1])
        stream.finish()
        stream.feed('stdout', tail[-1:] + wire({'type': 'text', 'text': 'AFTER_FINISH'}))
        self.assertEqual(emitted, ['after oversized line'])

    def test_deepseek_source_and_truncation_belong_to_each_block(self):
        emitted, sources, fallback = [], [], []
        stream = AssistantStream('deepseek-harness', fallback.append,
            event_emit=lambda text, source: (emitted.append(text), sources.append(source)))
        cases = [
            ({'type': 'text', 'text': 'native truncated', 'truncated': True, 'id': 'claimed-id'},
             'native truncated', True),
            ({'type': 'text', 'text': 'false flag', 'truncated': False}, 'false flag', False),
            ({'type': 'text', 'text': 'integer flag', 'truncated': 1}, 'integer flag', False),
            ({'type': 'text', 'text': 'string flag', 'truncated': 'true'}, 'string flag', False),
            ({'type': 'text', 'text': 'x' * 4000}, 'x' * 4000, False),
            ({'type': 'text', 'text': 'y' * 4001}, 'y' * 4000, True),
            ({'type': 'text', 'text': 'url https://fixture.example/' + 'z' * 5000}, 'url [url]', False),
            ({'type': 'text', 'text': 'later short block'}, 'later short block', False),
        ]
        for event, expected, truncated in cases:
            with self.subTest(label=expected[:24]):
                raw = wire(event)
                stream.feed('stdout', raw)
                self.assertEqual(emitted[-1], expected)
                self.assertEqual(sources[-1], {
                    'source_type': 'text', 'source_id': None,
                    'source_sha256': hashlib.sha256(raw[:-1]).hexdigest(),
                    'preview_truncated': truncated,
                })
        self.assertEqual(len(emitted), len(cases))
        self.assertEqual(fallback, [])
