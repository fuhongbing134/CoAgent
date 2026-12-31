"""REQ-020 × C02. Only a live, successful reply can be normalized once."""
import hashlib
import itertools
import json
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from tools.build_desktop import program_files
from workbench.adapters.web_backends import _review_end, run_deepseek_harness
from workbench.collaboration import managed_receipts as receipts
from workbench.collaboration import project_specs
from workbench.collaboration.collaboration_entry import (
    entry_prompt, parse_entry_response, PLACEHOLDER, RECEIPT_PREFIX,
)
from workbench.collaboration.member_scope import Scope
from workbench.desktop.project_access import task_access
from workbench.execution.execution_runtime import Execution
from workbench.execution.execution_tracking import SessionValidation


AGENTS = ('codex', 'deepseek-harness', 'grok')
READ = '读取文件并报告内容\n本次读取：["d.txt"]'
FENCE = '```agent-collaboration'


def observe(ex, sid):
    # Emulate only the upstream native session announcement.
    ex.member_grant = object()
    ex.session_claim = object()
    Execution._remember_session(ex, SessionValidation('verified', sid, True, (sid,)))


def prepare(agent='deepseek-harness', role='entry', members=None, mode='read', precheck=False):
    names = members or (agent,)
    audience = Scope('rev', names, names, mode, mode, 1, True)
    request = '请只读取 d.txt，报告全文和字符数。不要修改文件。'
    actual = 'entry' if role == 'clarify' else role
    execution = SimpleNamespace(member_role=actual, member_registry=audience.registry(),
                                member_scope=names, member_audience=audience,
                                project_spec_fact=dict(precheck=precheck, rules={}, provided={}),
                                spec_invocation=('job', role, None, request))
    prompt = entry_prompt(request, execution.member_registry) if actual == 'entry' else request
    full = receipts.attach(execution, agent, prompt + '\n完整材料：本次项目资料')
    return execution, full


def example(prompt):
    template = prompt.rsplit(FENCE + '\n', 1)[1].split('\n```')[0]
    return json.loads(template.replace(PLACEHOLDER, '本轮确认的'))


def output(execution, payload, kind='json', prefix='真实答复\n'):
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    body = raw if kind == 'object' else '```' + kind + '\n' + raw + '\n```'
    return prefix + execution.receipt_marker + '\n' + body


def receive(execution, text):
    role = execution.member_role
    return parse_entry_response(text, execution.member_registry, role=role,
                                phase='final_delivery' if role == 'final' else 'collaboration')


class ManagedReceipts(unittest.TestCase):
    def test_three_clients_seven_rosters_five_stages(self):
        seen = set()
        for size in range(1, 4):
            for names in itertools.combinations(AGENTS, size):
                for agent, role in itertools.product(names, ('entry', 'clarify', 'owner', 'collaborator', 'final')):
                    with self.subTest(roster=names, agent=agent, role=role):
                        context, full = prepare(agent, role, names)
                        seen.add((names, agent, role))
                        self.assertEqual(full.count(FENCE + '\n'), 1)
                        self.assertGreater(full.index(context.receipt_marker), full.index('完整材料：'))
                        # Read the actual example, including the physical line after the marker.
                        sample = full[full.index(context.receipt_marker):]
                        self.assertTrue(sample.startswith(context.receipt_marker + '\n' + FENCE + '\n'))
                        self.assertEqual(json.loads(sample.splitlines()[2])['protocol_version'], 1)
                        wire = output(context, example(full), 'agent-collaboration')
                        accepted = receipts.normalize(context, wire)
                        self.assertNotIn(RECEIPT_PREFIX, accepted)
                        self.assertNotIn('format_repair', context.project_spec_fact)
                        _, data = receive(context, accepted)
                        if context.member_role == 'entry':
                            plan = data['plan']
                            self.assertEqual((plan['owner_id'], plan['final_responder_id'],
                                              plan['tasks'][0]['agent_id']), (agent,) * 3)
                        else:
                            self.assertEqual(data['status'], 'completed')
                            self.assertNotIn('plan', data)
                        self.assertEqual(receipts.normalize(context, accepted), accepted)
                        self.assertEqual(receive(prepare(agent, role, names)[0], accepted)[1], data)
        self.assertEqual(len(seen), 60)
        self.assertIn('workbench/collaboration/managed_receipts.py', set(program_files()))

    def test_rejected_reply_reports_the_first_gate_without_copying_values(self):
        for change, marker, gate, blocks in (
            (lambda s: s.replace('wb-receipt-', 'incomplete-'), 'partial', 'marker_residue', 1),
            (lambda s: s.replace(RECEIPT_PREFIX, 'x' + RECEIPT_PREFIX), 'misplaced', 'marker_residue', 1),
            (lambda s: 'no block', 'absent', 'block_count', 0),
            (lambda s: s.replace(RECEIPT_PREFIX, ''), 'current_without_label', 'marker_residue', 1),
            (lambda s: s.replace(RECEIPT_PREFIX, '').replace(FENCE, 'wrong'),
             'current_without_label', 'marker_residue', 0),
            (lambda s: s.replace('wb-receipt-', 'wb-receipt-aaaaaaaaaaaaaaaa'),
             'unmatched', 'marker_residue', 1),
            (lambda s: s.replace(FENCE, ' ' + FENCE), 'current', 'marker_residue', 0),
            (lambda s: s + '\n' + s, 'multiple', 'marker_residue', 2),
            (lambda s: s.replace(FENCE, FENCE + '  x'), 'current', 'block_count', 0),
            (lambda s: '{"protocol_version":1}\n' + s, 'current', 'multiple_candidates', 1),
            (lambda s: s + '\nprivate-tail', 'current', 'invitation', 1),
            (lambda s: s.replace('"status"', '"private-field"'), 'current', 'payload', 1),
            (lambda s: s.replace('真实答复', PLACEHOLDER), 'current', 'example', 1),
        ):
            ctx, full = prepare(role='collaborator')
            key = ctx.receipt_marker
            raw = change(output(ctx, example(full), 'agent-collaboration'))
            text = receipts.normalize(ctx, raw)
            with self.subTest(marker=marker, gate=gate), self.assertRaises(ValueError):
                parse_entry_response(text, ctx.member_registry, role='collaborator', trace=ctx.receipt_trace)
            trace = ctx.receipt_trace
            self.assertEqual((trace['marker'], trace['gate'], trace['blocks']), (marker, gate, blocks))
            self.assertNotIn(key[len(RECEIPT_PREFIX):], str(trace))
            self.assertNotIn('private-', str(trace))
            self.assertNotIn('真实答复', str(trace))

    def test_dsh_text_handoff_cannot_choose_between_two_finals(self):
        import web_chat as web

        for kind, fault in itertools.product(('legacy', 'agent-collaboration', 'json'), (
                'minimal', 'complete', 'multiple', 'other_session', 'other_progress', 'dual_session',
                'failed', 'cancelled', 'turn_failed', 'turn_twice', 'turn_after', 'broken_bytes',
                'start_twice', 'restart', 'new_step', 'turn_error', 'reported_error', 'final_error',
                'steps', 'different_turn', 'bad_final_text', 'tool_after', 'text_after')):
            with self.subTest(kind=kind, fault=fault):
                ex, prompt = prepare(mode='write')
                ex.working_directory = Path(__file__).parent
                observe(ex, 'one-session')
                plan = example(prompt)
                plan['plan']['tasks'][0]['instruction'] = READ
                text = output(ex, plan, 'agent-collaboration' if kind == 'legacy' else kind)
                if kind == 'legacy':
                    text = text.replace(ex.receipt_marker + '\n', '')
                events = [dict(type='session', sessionId='one-session')]
                turn = dict(type='status', phase='turn_end', reason=dict(kind='completed'))
                last = dict(type='final', text=text)
                if fault != 'minimal':
                    last.update(sessionId='one-session', reason=dict(kind='completed'))
                if fault == 'multiple':
                    events.append(dict(type='final', text='different-first-answer'))
                elif fault == 'other_session':
                    last['sessionId'] = 'other'
                elif fault == 'other_progress':
                    events.append(dict(turn, session_id='other'))
                elif fault == 'dual_session':
                    last['session_id'] = 'other'
                elif fault in ('failed', 'cancelled'):
                    last['reason'] = dict(kind=fault)
                elif fault == 'turn_failed':
                    events.append(dict(turn, reason=dict(kind='failed')))
                elif fault == 'turn_twice':
                    events.extend([turn, turn])
                elif fault == 'complete':
                    events.append(turn)
                elif fault == 'start_twice':
                    events.extend([dict(type='status', phase='turn_start')] * 2)
                elif fault in ('restart', 'new_step'):
                    events.extend([turn, dict(type='status', phase='turn_start' if fault == 'restart' else 'step_start')])
                elif fault == 'turn_error':
                    events.append(dict(turn, error='failed'))
                elif fault == 'reported_error':
                    last['isError'] = True
                elif fault == 'final_error':
                    last['error'] = 'failed'
                elif fault in ('steps', 'different_turn'):
                    events.append(dict(type='status', phase='turn_start', turn=12))
                    for step in (1, 2):
                        events.extend(dict(type='status', phase=phase, turn=12, step=step)
                                      for phase in ('step_start', 'step_end'))
                    events.append(dict(turn, turn=12 if fault == 'steps' else 13))
                elif fault == 'bad_final_text':
                    last['text'] = [text]
                elif fault in ('tool_after', 'text_after'):
                    events.extend([turn, dict(type='tool_call' if fault == 'tool_after' else 'text')])
                events.append(last)
                if fault == 'turn_after':
                    events.append(turn)
                raw = '\n'.join(json.dumps(e, ensure_ascii=False) for e in events).encode()
                if fault == 'broken_bytes':
                    raw = raw.replace('真实答复'.encode(), b'changed\xfftext')
                ex.result = SimpleNamespace(stdout=raw)
                transport = Mock(return_value=SimpleNamespace(
                    returncode=0, stderr='', stdout=raw.decode('utf-8', 'replace')))
                run = dict(execution=ex, collaboration=('job',))
                with (patch.object(web, 'DESKTOP_ACCESS', object()),
                      patch.object(web, 'active_run', return_value=run),
                      patch.object(web, 'stage_collaboration_reply') as stage,
                      patch.object(web, 'update_workbench_message') as update):
                    result = run_deepseek_harness(
                        'fixture', 'prompt', 1, 2, AGENT_DEEPSEEK_TIMEOUT_SECONDS=5,
                        DSH_AUTH_PATCH=Path(__file__), DSH_PROFILE='headless', DSH_SESSION_KEY='fixture',
                        active_run=web.active_run, build_agent_prompt=lambda *args: prompt,
                        is_run_cancelled=lambda _: False, prepare_execution_session=lambda *args: None,
                        resolve_dsh_command=lambda: 'fixture-dsh.exe', run_managed_process=transport,
                        save_agent_session_id=lambda *args: None, touch_agent_last_seen=lambda *args: None,
                        worker_reply=web.worker_reply)
                transport.assert_called_once()
                if fault not in ('minimal', 'complete', 'steps'):
                    self.assertFalse(ex.session_validation.normal_completion)
                    self.assertEqual(ex.receipt_trace['finals'], 2 if fault == 'multiple' else -1)
                    self.assertEqual(result.status, 'failed')
                    stage.assert_not_called()
                    update.assert_called_once_with(1, result.text, 'failed')
                    for secret in ('different-first-answer', '真实答复', 'protocol_version'):
                        self.assertNotIn(secret, result.text)
                    self.assertNotIn('format_repair', ex.project_spec_fact)
                else:
                    self.assertEqual(ex.receipt_trace['finals'], 1)
                    self.assertTrue(ex.session_validation.normal_completion)
                    self.assertEqual(result.status, 'completed')
                    stage.assert_called_once_with(1, 'job', result.text)
                    update.assert_not_called()
                    self.assertEqual(receive(ex, result.text), ('真实答复', plan))
                    self.assertEqual('format_repair' in ex.project_spec_fact, kind == 'json')

    def test_one_unambiguous_end_for_each_managed_text_transport(self):
        for kind in ('turn.completed', 'final', 'end'):
            for role in ('entry', 'collaborator', 'owner', 'final'):
                part = json.dumps(dict(type='item.completed' if kind == 'turn.completed' else 'text', data='part'))
                end = json.dumps(dict(type=kind))
                for lines, count in (
                    (['diagnostic', part, part, end], 1), ([part], 0), ([end, end], 2),
                    ([end, part], -1), (['{"type":"turn.cancelled"}', end], -1),
                    (['{"type":"ignored","type":"' + kind + '"}'], -1),
                    ([json.dumps(dict(type=kind, truncated=True))], -1),
                ):
                    with self.subTest(kind=kind, role=role, lines=lines):
                        ex, _ = prepare(role=role)
                        observe(ex, 'A')
                        ex.result = SimpleNamespace(stdout='\n'.join(lines).encode())
                        if count == 1:
                            _review_end(ex, '\n'.join(lines), kind, answer='part')
                        else:
                            with self.assertRaises(RuntimeError):
                                _review_end(ex, '\n'.join(lines), kind, answer='part')
                        self.assertEqual(ex.receipt_trace['finals'], count)
            # Ordinary chat has no managed handoff. Its adapter uses its own completion contract.
            _review_end(SimpleNamespace(), end + '\n' + end, kind)

    def test_explicit_conflicts_and_legal_process_content(self):
        item = dict(type='item.completed', item=dict(type='agent_message', text='answer'))
        codex = dict(type='turn.completed')
        text = dict(type='text', data='ans', sessionId='A')
        grok = dict(type='end', sessionId='A', stopReason='end_turn')
        for kind, events, valid in (
            ('turn.completed', [dict(item, item=dict(type='agent_message', text='draft')), item, codex], True),
            ('turn.completed', [dict(item, thread_id='B'), codex], False),
            ('turn.completed', [item, dict(codex, thread_id='B')], False),
            ('turn.completed', [item, dict(codex, error='failed')], False),
            ('turn.completed', [item, codex, dict(type='item.started')], False),
            ('turn.completed', [dict(type='turn.started')]*2 + [item, codex], False),
            ('turn.completed', [dict(item, item=dict(type='agent_message', text='other')), codex], False),
            ('end', [text, dict(text, data='wer\ufffd'), grok], True),
            ('end', [dict(text, sessionId='B'), grok], False),
            ('end', [dict(text, truncated=True), text, grok], False),
            ('end', [dict(text, data=None), text, grok], False),
            ('end', [text, dict(grok, structuredOutput={})], False),
            ('end', [text, dict(grok, structuredOutputError='failed')], False),
            ('end', [text, dict(grok, isError=True)], False),
            ('end', [text, grok, dict(type='tool_call')], False),
        ):
            with self.subTest(kind=kind, events=events):
                ex, _ = prepare()
                observe(ex, 'A')
                wire = '\n'.join(json.dumps(event, ensure_ascii=False) for event in events)
                ex.result = SimpleNamespace(stdout=wire.encode())
                if valid:
                    _review_end(ex, wire, kind, answer='answer')
                else:
                    with self.assertRaises(RuntimeError):
                        _review_end(ex, wire, kind, answer='answer')
                self.assertEqual(ex.session_validation.normal_completion, valid)

    def test_entry_repair_still_rejects_invalid_control_and_task_graph(self):
        for field in ('owner_id', 'final_responder_id', 'agent_id', 'unknown', 'cycle', 'close_tasks'):
            with self.subTest(field=field):
                ex, full = prepare()
                item = example(full)
                task = item['plan']['tasks'][0]
                task['instruction'] = READ
                if field == 'close_tasks':
                    item[field] = dict(task_ids=['task-1'], reason='recorded')
                elif field in ('cycle', 'unknown'):
                    task['depends_on'] = [task['task_id'] if field == 'cycle' else 'missing']
                elif field == 'agent_id':
                    task[field] = 'grok'
                else:
                    item['plan'][field] = 'grok'
                self.rejected(ex, output(ex, item))
                self.assertEqual(ex.receipt_trace['conversion'], 'invalid_candidate')

    def test_owner_precheck_is_not_a_delivery(self):
        context, full = prepare(role='owner', precheck=True)
        item = example(full)
        accepted = receipts.normalize(context, output(context, item, 'agent-collaboration'))
        _, payload = receive(context, accepted)
        self.assertEqual(payload['status'], 'continue_work')
        project_specs.check_decision(payload, context.project_spec_fact, 'owner')
        self.assertTrue(context.project_spec_fact['endorsed'])

    def test_format_only_byte_preserving_once_per_call(self):
        for agent, role, kind in itertools.product(AGENTS, ('entry', 'owner', 'collaborator', 'final'),
                                                    ('json', '', 'object')):
            with self.subTest(agent=agent, role=role, kind=kind):
                context, full = prepare(agent, role, mode='write')
                item = example(full)
                item['handoff']['evidence'] = '依据原文件'
                if role == 'entry':
                    item['plan']['tasks'][0]['instruction'] = READ
                    access = SimpleNamespace(member_file_targets=(), member_read_targets=('d.txt',))
                    self.assertEqual(task_access(context.member_audience, agent, 'collaborator', access),
                                     ('read', (), ('d.txt',)))
                raw = json.dumps(item, indent=2, ensure_ascii=False).replace('\n', '\r\n')
                wire = output(context, raw, kind) + '\r\n'
                accepted = receipts.normalize(context, wire)
                self.assertEqual(accepted, '真实答复\n' + FENCE + '\n' + raw + '\n```')
                self.assertEqual(receive(context, accepted), ('真实答复', item))
                self.assertEqual(project_specs.public_answer(accepted), '真实答复')
                self.assertEqual(context.project_spec_fact['format_repair'], dict(
                    source=kind or 'untagged', original_sha256=hashlib.sha256(wire.encode()).hexdigest()))
                self.assertEqual(receipts.normalize(context, wire), wire)
                with self.assertRaises(ValueError):
                    receive(context, wire)

    def rejected(self, context, wire):
        self.assertEqual(receipts.normalize(context, wire), wire)
        self.assertNotIn('format_repair', context.project_spec_fact)
        with self.assertRaises(ValueError):
            receive(context, wire)

    def test_wrong_source_duplicate_malformed_or_nested(self):
        for change in (
            lambda s, m: s.replace(m + '\n', ''),
            lambda s, m: s.replace(m, RECEIPT_PREFIX + 'stale'),
            lambda s, m: s.replace(m, m + '\n' + m),
            lambda s, m: s.replace(m, '正文 ' + m),
            lambda s, m: s.replace('```json', '```yaml'),
            lambda s, m: s + '\n@Grok',
            lambda s, m: s + '\n```json\n{}\n```',
            lambda s, m: s + '\n其他文字',
            lambda s, m: s.replace('"protocol_version": 1', '"protocol_version": 1, "protocol_version": 1'),
            lambda s, m: s.replace('"handoff"', '"invented"'),
            lambda s, m: s.replace('"handoff"', '"extra": 1, "handoff"'),
            lambda s, m: s.replace('真实答复', ''),
            lambda s, m: s[:-2],
            lambda s, m: '{}' + s,
            lambda s, m: '```\n{}\n```\n' + s,
            lambda s, m: s.replace('```json', '```json\n```'),
        ):
            context, full = prepare(role='collaborator')
            with self.subTest(line=change.__code__.co_firstlineno):
                self.rejected(context, change(output(context, example(full)), context.receipt_marker))
        for agent in AGENTS:
            first, full = prepare(agent, 'owner')
            second, _ = prepare(agent, 'owner')
            self.rejected(second, output(first, example(full), 'agent-collaboration'))

    def test_no_example_echo_second_protocol_or_marker_in_public_answer(self):
        for role, label in itertools.product(('entry', 'owner', 'collaborator', 'final'),
                                              ('agent-collaboration', 'json')):
            with self.subTest(role=role, label=label):
                context, prompt = prepare(role=role)
                template = json.loads(prompt.rsplit(FENCE + '\n', 1)[1].split('\n```')[0])
                wire = output(context, template, label)
                with self.assertRaises(ValueError):
                    receive(context, receipts.normalize(context, wire))
                if label == 'json':
                    self.assertEqual(context.receipt_trace['conversion'], 'invalid_candidate')
        for transform in (
            lambda text, nonce: text.replace(RECEIPT_PREFIX, '本轮交接码:'),
            lambda text, nonce: text.replace(RECEIPT_PREFIX, ''),
            lambda text, nonce: text.replace(RECEIPT_PREFIX, '交接码：'),
            lambda text, nonce: nonce + '\n' + text,
            lambda text, nonce: '```json\n{"protocol_version":1}\n```\n' + text,
        ):
            context, prompt = prepare(role='owner')
            wire = output(context, example(prompt), 'agent-collaboration')
            raw = transform(wire, context.receipt_marker.split('：')[1])
            with self.assertRaises(ValueError):
                receive(context, receipts.normalize(context, raw))
        context, prompt = prepare(role='collaborator')
        raw = output(context, example(prompt), 'agent-collaboration', '```json\n{"count":7}\n```\n')
        self.assertIn('"count":7', receive(context, receipts.normalize(context, raw))[0])
        context, prompt = prepare(role='owner')
        copied = json.dumps(example(prompt), sort_keys=True)
        wire = output(context, example(prompt), 'agent-collaboration', '```json\n' + copied + '\n```\n')
        with self.assertRaises(ValueError):
            receive(context, receipts.normalize(context, wire))

    def test_initial_and_clarification_standard_plans_reject_duplicates_before_dispatch(self):
        for role in ('entry', 'clarify'):
            context, full = prepare(role=role)
            data = example(full)
            first = data['plan']['tasks'][0]
            first['instruction'] = READ
            data['plan']['tasks'].append(dict(first, task_id='another-id'))
            raw = output(context, data, 'agent-collaboration')
            with self.assertRaisesRegex(ValueError, 'duplicate work'):
                receive(context, receipts.normalize(context, raw))

    def test_explicit_target_is_not_a_substring_or_a_negative_mention(self):
        for question in ('请只读 旧d.txt', '请只读 d.txt副本', '不要读 d.txt', '只读 a.txt，不要读 d.txt',
                         '举例，读取 d.txt', '只读 d.txt，还是不要读取', '读取 sub/d.txt', '读取 d.txt.bak'):
            with self.subTest(question=question):
                context, prompt = prepare()
                context.spec_invocation = ('job', 'entry', None, question)
                item = example(prompt)
                item['plan']['tasks'][0]['instruction'] = READ
                self.rejected(context, output(context, item))
                self.assertEqual(context.receipt_trace['conversion'], 'ineligible')
        context, prompt = prepare()
        context.spec_invocation = ('job', 'entry', None,
            '@DeepSeek Harness 请安排一个独立任务，只读取项目中的 资料/文档.txt，报告全文和字符数，复核后答复。不要修改文件。')
        item = example(prompt)
        item['plan']['tasks'][0]['instruction'] = READ.replace('d.txt', '资料/文档.txt')
        self.assertEqual(receive(context, receipts.normalize(context, output(context, item)))[1], item)

    def test_wrong_scope_controls_and_ambiguous_targets_stay_unaccepted(self):
        for stage, mode, names, instruction in (
            ('clarify', 'read', None, READ),
            ('entry', 'read', AGENTS, READ),
            ('entry', 'none', None, READ),
            ('entry', 'read', None, '只读 d.txt'),
            ('entry', 'read', None, READ.replace('d.txt', 'other.txt')),
            ('entry', 'read', None, READ.replace('d.txt', 'txt')),
            ('entry', 'read', None, READ.replace('d.txt', '../d.txt')),
            ('entry', 'write', None, READ + '\n本次写入：["d.txt"]'),
        ):
            context, full = prepare(role=stage, members=names, mode=mode)
            item = example(full)
            item['plan']['tasks'][0]['instruction'] = instruction
            with self.subTest(stage=stage, names=names, mode=mode, instruction=instruction):
                self.rejected(context, output(context, item))
        for change in ('other', 'multiple', 'waiting', 'independent', 'deps', 'invite', 'owner', 'close'):
            with self.subTest(change=change):
                context, full = prepare(role='owner' if change in ('owner', 'close') else 'entry')
                item = example(full)
                if change == 'owner':
                    item['plan'] = example(prepare()[1])['plan']
                elif change == 'close':
                    item['close_tasks'] = dict(task_ids=['old'], reason='结束')
                else:
                    task = item['plan']['tasks'][0]
                    task['instruction'] = READ
                    if change == 'other':
                        task['agent_id'] = 'grok'
                    elif change == 'multiple':
                        item['plan']['tasks'].append(dict(task, task_id='another'))
                    elif change == 'waiting':
                        item.update(status='waiting_user', questions=['继续吗'])
                    elif change == 'independent':
                        item['independent_task_ids'] = ['task-1']
                    elif change == 'deps':
                        task['depends_on'] = ['unknown']
                    elif change == 'invite':
                        item['status'] = 'request_collaboration'
                self.rejected(context, output(context, item))

    def test_no_marker_no_unwrapping_outside_this_call(self):
        text = '示例\n```json\n{}\n```'
        self.assertEqual(receipts.normalize(SimpleNamespace(), text), text)
        self.assertNotIn(RECEIPT_PREFIX, entry_prompt('测试'))


if __name__ == '__main__':
    unittest.main()
