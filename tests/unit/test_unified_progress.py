"""Typed process/answer contracts; synthetic events only, no model calls."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest

from workbench.execution.progress_stream import AssistantStream


class UnifiedProgressTests(unittest.TestCase):
    def stream(self, agent):
        self.events = []
        return AssistantStream(agent, lambda _: self.fail('typed callback required'),
            event_emit=lambda text, source: self.events.append(dict(text=text, **source)))

    @staticmethod
    def feed(stream, *events):
        stream.feed('stdout', ''.join(json.dumps(e, ensure_ascii=False) + '\n' for e in events).encode())

    def latest(self, lane):
        return next(e for e in reversed(self.events) if e.get('lane') == lane)

    def bridge(self, stream, phase, index, *, attempt='s:1', session='s', **extra):
        self.feed(stream, dict(type='coagent.progress', version=1, phase=phase,
            session_id=session, attempt_id=attempt, index=index, **extra))

    def test_codex_summaries_are_complete_blocks_separate_from_latest_answer(self):
        stream = self.stream('codex')
        for identity, kind, text in [('r1', 'reasoning', '先核对'), ('a1', 'agent_message', '候选说明'),
                                     ('r2', 'reasoning', '再验证'), ('r3', 'reasoning', '再验证'),
                                     ('a2', 'agent_message', '最终候选')]:
            self.feed(stream, dict(type='item.completed', item=dict(id=identity, type=kind, text=text)))
        self.assertEqual(self.latest('process')['text'], '先核对\n再验证\n再验证')
        self.assertEqual(self.latest('process')['content_kind'], 'summary')
        self.assertEqual(self.latest('answer_preview')['text'], '最终候选')
        before = list(self.events)
        self.feed(stream, dict(type='item.updated', item=dict(id='r1', type='reasoning', text='unknown delta')),
                  dict(type='item.completed', item=dict(type='raw_reasoning', text='private')))
        self.assertEqual(self.events, before)
        # Malformed upstream identity must not become an unhashable block key.
        self.feed(stream, dict(type='item.completed', item=dict(id={}, type='reasoning', text='valid summary')))
        self.assertIsNone(self.latest('process')['source_id'])

    def test_grok_lanes_scrub_independently_and_batch_a_spool_read(self):
        stream = self.stream('grok')
        self.feed(stream, dict(type='thought', data='检查中文🙂 '), dict(type='text', data='结论 '))
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.latest('process')['content_kind'], 'reasoning')
        self.feed(stream, dict(type='thought', data='token="TOP_'))
        self.feed(stream, dict(type='text', data='```agent-collaboration\nSECRET_PROTOCOL'),
                  dict(type='thought', data='SECRET"\n继续检查'))
        self.assertNotIn('TOP_', self.latest('process')['text'])
        self.assertNotIn('SECRET', self.latest('process')['text'])
        self.assertIn('继续检查', self.latest('process')['text'])
        self.assertNotIn('SECRET_PROTOCOL', self.latest('answer_preview')['text'])
        self.assertNotIn('结论', self.latest('process')['text'])
        before = len(self.events)
        self.feed(stream, *[dict(type='thought', data='a') for _ in range(1000)])
        self.assertEqual(len(self.events), before + 1)

    def test_independent_codex_summaries_after_fenced_content_remain_visible(self):
        stream = self.stream('codex')
        self.feed(stream, dict(type='item.completed', item=dict(id='r1', type='reasoning',
                  text='第一步\n```code\nNEVER_SHOW')))
        self.feed(stream, dict(type='item.completed', item=dict(id='r2', type='reasoning', text='第二步')))
        self.assertEqual(self.latest('process')['text'], '第一步\n第二步')
        self.assertNotIn('NEVER_SHOW', self.latest('process')['text'])

    def test_new_deepseek_attempt_after_fence_is_not_hidden_by_previous_attempt(self):
        stream = self.stream('deepseek-harness')
        self.bridge(stream, 'start', 0)
        self.bridge(stream, 'chunk', 0, kind='reasoning', text='第一步\n``')
        self.bridge(stream, 'chunk', 1, kind='reasoning', text='`code\nNEVER_SHOW')
        self.bridge(stream, 'end', 2, state='committed')
        self.bridge(stream, 'start', 0, attempt='s:2')
        self.bridge(stream, 'chunk', 0, attempt='s:2', kind='reasoning', text='第二步')
        self.assertEqual(self.latest('process')['text'], '第一步\n第二步')

    def test_new_grok_response_after_fence_remains_visible(self):
        stream = self.stream('grok')
        self.feed(stream, dict(type='thought', data='第一步\n```code\nNEVER_SHOW'),
                  dict(type='usage', messageId='m1', stopReason='tool_use'))
        self.feed(stream, dict(type='thought', data='第二步'))
        self.assertEqual(self.latest('process')['text'], '第一步\n第二步')

    def test_split_utf8_json_and_terminal_tail(self):
        stream = self.stream('grok')
        raw = (json.dumps(dict(type='thought', data='中文🙂'), ensure_ascii=False) + '\n').encode()
        for byte in raw[:-1]:
            stream.feed('stdout', bytes([byte]))
        self.assertEqual(self.events, [])
        stream.feed('stdout', raw[-1:])
        self.assertEqual(self.latest('process')['text'], '中文🙂')
        stream.feed('stderr', raw)
        before = list(self.events)
        stream.feed('stdout', raw[:-1])
        stream.finish()
        stream.feed('stdout', raw)
        self.assertEqual(self.events, before)

    def test_deepseek_live_bridge_suppresses_later_committed_text(self):
        stream = self.stream('deepseek-harness')
        self.bridge(stream, 'start', 0)
        self.bridge(stream, 'chunk', 0, kind='reasoning', text='先检查')
        self.bridge(stream, 'chunk', 1, kind='text', text='答复')
        self.bridge(stream, 'chunk', 2, kind='reasoning', text='再核对')
        self.bridge(stream, 'end', 3, state='committed')
        before = list(self.events)
        self.feed(stream, dict(type='text', text='答复'), dict(type='thinking', text='duplicate reasoning'),
                  dict(type='final', text='正式答复不进入观察'))
        self.assertEqual(self.events, before)
        self.assertEqual(self.latest('process')['text'], '先检查再核对')
        self.assertEqual(self.latest('answer_preview')['text'], '答复')

    def test_deepseek_abandoned_attempt_clears_both_lanes_and_rejects_late_chunks(self):
        stream = self.stream('deepseek-harness')
        self.bridge(stream, 'start', 0)
        self.bridge(stream, 'chunk', 0, kind='reasoning', text='废弃推理')
        self.bridge(stream, 'chunk', 1, kind='text', text='废弃答复')
        self.bridge(stream, 'end', 2, state='abandoned')
        self.assertEqual(self.latest('process')['text'], '')
        self.assertEqual(self.latest('answer_preview')['text'], '')
        self.bridge(stream, 'chunk', 2, kind='reasoning', text='late')
        self.bridge(stream, 'start', 0, attempt='s:2')
        self.bridge(stream, 'chunk', 0, attempt='s:2', kind='reasoning', text='新的检查')
        self.assertEqual(self.latest('process')['text'], '新的检查')
        self.assertNotIn('废弃', self.latest('process')['text'])

    def test_deepseek_gap_and_foreign_session_cannot_merge_into_live_attempt(self):
        stream = self.stream('deepseek-harness')
        self.bridge(stream, 'start', 0)
        self.bridge(stream, 'chunk', 0, kind='reasoning', text='before gap')
        self.bridge(stream, 'chunk', 1, session='foreign', kind='reasoning', text='foreign')
        self.assertEqual(self.latest('process')['text'], 'before gap')
        self.bridge(stream, 'chunk', 2, kind='reasoning', text='gap')
        self.assertEqual(self.latest('process')['text'], '')
        self.bridge(stream, 'chunk', 1, kind='reasoning', text='late recovery')
        self.assertEqual(self.latest('process')['text'], '')

    def test_size_cap_is_per_lane_and_new_run_has_no_previous_cache(self):
        stream = self.stream('grok')
        self.feed(stream, dict(type='thought', data='p' * 33000), dict(type='thought', data='p' * 33000))
        self.assertLessEqual(len(self.latest('process')['text']), 4000)
        self.assertTrue(self.latest('process')['preview_truncated'])
        self.feed(stream, dict(type='text', data='small answer'))
        self.assertEqual(self.latest('answer_preview')['text'], 'small answer')
        self.assertFalse(self.latest('answer_preview')['preview_truncated'])
        fresh = self.stream('grok')
        self.feed(fresh, dict(type='thought', data='fresh'))
        self.assertEqual(self.latest('process')['text'], 'fresh')

    def test_empty_unknown_and_wrong_fields_do_not_fabricate_process(self):
        stream = self.stream('grok')
        self.feed(stream, dict(type='thought', data='   '), dict(type='thought', data=[]),
                  dict(type='thought', text='wrong field'), dict(type='tool', data='not process'),
                  dict(type='end', sessionId='owned', stopReason='end_turn'))
        self.assertEqual(self.events, [])


class DeepseekBridgeWiringTests(unittest.TestCase):
    def test_patch_order_and_formal_result_remain_independent_for_new_and_resumed_sessions(self):
        from workbench.adapters.web_backends import run_deepseek_harness
        for session in (None, 'existing-session'):
            with self.subTest(session=session), tempfile.TemporaryDirectory(prefix='dsh-wiring-') as temp:
                root = Path(temp)
                auth = root / 'fixture-auth.yml'
                auth.write_text('fixture only', encoding='utf-8')
                def transport(message_id, command, **kwargs):
                    patches = [command[i+1] for i, arg in enumerate(command) if arg == '--patch']
                    self.assertEqual(patches[0], str(auth))
                    bridge = Path(patches[1])
                    self.assertEqual(bridge.name, 'dsh_progress.patch.json')
                    self.assertEqual(json.loads(bridge.read_text()) [0]['insert'][0]['name'], './dsh_progress_bridge.mjs')
                    self.assertLess(command.index(patches[-1]), command.index('--json'))
                    if session:
                        self.assertEqual(command[-3:], ['--session-id', session, '-'])
                    else:
                        self.assertNotIn('--session-id', command)
                    lines = [dict(type='session', sessionId=session or 'fresh-session'),
                             dict(type='coagent.progress', text='UPSTREAM_REASONING'),
                             dict(type='text', text='COMMITTED_PREVIEW'),
                             dict(type='final', text='FORMAL_RESULT')]
                    return SimpleNamespace(returncode=0, stderr='', stdout='\n'.join(map(json.dumps, lines)))
                result = run_deepseek_harness('fixture', 'prompt', 1, 2,
                    AGENT_DEEPSEEK_TIMEOUT_SECONDS=5, DSH_AUTH_PATCH=auth, DSH_PROFILE='headless',
                    DSH_SESSION_KEY='fixture', active_run=lambda _: {'execution':SimpleNamespace(working_directory=root)},
                    build_agent_prompt=lambda *args:'fixture prompt', is_run_cancelled=lambda _:False,
                    prepare_execution_session=lambda *args:session, resolve_dsh_command=lambda:'fixture-dsh.exe',
                    run_managed_process=transport, save_agent_session_id=lambda *args:None,
                    touch_agent_last_seen=lambda *args:None, worker_reply=lambda *args:args)
                self.assertEqual(result, (1, 'FORMAL_RESULT', 'completed'))
