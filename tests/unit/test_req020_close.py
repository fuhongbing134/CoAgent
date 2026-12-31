"""R14 regressions. Only synthetic messages, file targets, and UI events."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS
import unittest
from unittest.mock import MagicMock, patch

from workbench.adapters.grok_adapter import parse_output
from workbench.collaboration import attempt_identity
from workbench.desktop import member_ui as ui
from workbench.desktop.project_access import file_instruction, file_outcome


class FileHandoff(unittest.TestCase):
    def test_only_explicit_worker_reads_require_a_tool(self):
        for mode in ('read', 'write'):
            ex = NS(member_files_mode=mode, member_role='collaborator', member_scope=('grok',),
                    member_file_targets=(), member_read_targets=(), member_files=[],
                    member_audience=NS(on_demand=True))
            self.assertIn('按用户要求', file_instruction(ex))
            self.assertEqual(file_outcome(ex, 'text', 'completed')[1], 'completed')
            ex.member_read_targets = ('one.txt', 'two.txt')
            prompt = file_instruction(ex)
            self.assertIn('每个指定读取目标调用 read_file', prompt)
            self.assertNotIn('普通问答', prompt)
            self.assertNotIn('search_tool', prompt)
            self.assertEqual('edit_file' in prompt, mode == 'write')
            for received in ([], [dict(status='read', path='one.txt')]):
                ex.member_files = received
                self.assertEqual(file_outcome(ex, 'text', 'completed')[1], 'failed')
            ex.member_role = 'ordinary'
            self.assertIn('普通问答', file_instruction(ex))
            ex.member_files_mode = 'none'
            self.assertNotIn('read_file', file_instruction(ex))
            ex.member_role = 'owner'
            self.assertEqual(file_instruction(ex), '')

    def test_discovery_marks_are_optional_bounded_and_never_file_proof(self):
        secret = 'SYNTHETIC-PRIVATE'
        events = [dict(type='tool_call', toolName='search_tool', rawInput=secret),
                  dict(type='tool_call_update', rawOutput=dict(type='SearchTool',
                       content=json.dumps(dict(status='partial', private=secret)))),
                  dict(type='tool_call', toolName='use_tool', rawInput=secret),
                  dict(type='text', data='ok'), dict(type='end', sessionId='S', stopReason='end_turn')]
        output = '\n'.join(map(json.dumps, events))
        trace = {}
        expected = parse_output(output)
        self.assertEqual(parse_output(output, completion_evidence={'file_events': trace}), expected)
        self.assertEqual(trace, dict(grok_search=True, grok_partial=True, grok_use=True))
        trace.update(gate='file_evidence', channel_ready=secret, raw=secret, reads=0)
        with patch.object(attempt_identity, 'record_evidence') as emit:
            attempt_identity.record_receipt_check(None, 'j', 't', trace)
            summary = json.loads(emit.call_args.kwargs['reason'])
            self.assertEqual(summary, dict(grok_search=True, grok_partial=True, grok_use=True,
                                           gate='file_evidence', reads=0))
            trace['channel_ready'] = True
            attempt_identity.record_receipt_check(None, 'j', 't', trace)
            self.assertIs(json.loads(emit.call_args.kwargs['reason'])['channel_ready'], True)
            trace['gate'] = 'owner_plan'
            attempt_identity.record_receipt_check(None, 'j', 't', trace)
            self.assertEqual(json.loads(emit.call_args.kwargs['reason']), dict(gate='owner_plan', reads=0))

    def test_search_signal_size_boundary_includes_only_the_limit(self):
        for length in (16384, 16385):
            raw = dict(type='SearchTool', content='{"status":"partial"}'.ljust(length))
            trace = {}
            parse_output(json.dumps(dict(type='tool_call_update', rawOutput=raw)),
                         completion_evidence={'file_events': trace})
            self.assertEqual(trace, {'grok_partial': True} if length == 16384 else {})

    def test_unrecognized_and_broken_events_are_not_diagnostics(self):
        bad = [None, [], {}, dict(type='UseTool', content='{"status":"partial"}')]
        bad.extend(dict(type='SearchTool', content=body) for body in (
            None, '[]', 'partial', '{"status":', '{"other":"partial"}', '['*1400+']'*1400, ' '*17000))
        events = [dict(type='tool_call_update', rawOutput=value) for value in bad]
        events += [dict(type='tool_call', toolName=['search_tool']), dict(type='text', data='partial')]
        trace = {}
        result = parse_output('\n'.join(map(json.dumps, events)), completion_evidence={'file_events': trace})
        self.assertEqual(trace, {})
        self.assertTrue(result[2])


class Event:
    def __iadd__(self, fn):
        self.fire = fn
        return self


class ProgramCheck(unittest.TestCase):
    def setUp(self):
        forms = MagicMock()
        system = MagicMock()
        system.Windows.Forms = forms
        self.forms = forms
        self.store = MagicMock()
        self.store.details.return_value = dict(command='fake.exe', generation=None, verified=False,
                                                files='none', account=None, managed=False, collaboration=False)
        buttons = []
        labels = []

        def control(items):
            widget = MagicMock()
            widget.Click = Event()
            items.append(widget)
            return widget

        forms.Button.side_effect = lambda: control(buttons)
        forms.Label.side_effect = lambda: control(labels)
        forms.TableLayoutPanel.side_effect = lambda: MagicMock(RowCount=0)
        forms.ComboBox.return_value.SelectedIndexChanged = Event()
        forms.Timer.return_value.Tick = Event()
        forms.Screen.FromPoint.return_value.WorkingArea = NS(Width=1200, Height=980)
        forms.MessageBox.Show.return_value = forms.DialogResult.Yes
        mocks = {'System': system, 'System.Windows': system.Windows, 'System.Windows.Forms': forms,
                 'System.Drawing': MagicMock()}
        with patch.dict(sys.modules, mocks), patch.object(ui, 'make_grid', return_value=(MagicMock(), MagicMock())), \
                patch.object(ui, 'pixel_scale', return_value=lambda n: n):
            ui.build_members(self.store)
        self.check = next(b for b in buttons if b.Name == 'check')
        self.status = labels[-1]

    def test_preview_stops_before_confirmation_for_all_three_agents(self):
        for index, _ in enumerate(ui.RELEASES):
            self.forms.ComboBox.return_value.SelectedIndex = index
            for error, word in [(FileNotFoundError, '未找到'), (PermissionError, '无法核实'),
                                (OSError, '无法核实')]:
                with patch.object(Path, 'stat', side_effect=error('private-name')):
                    self.check.Click.fire(self.check, None)
                self.assertIn(word, self.status.Text)
                self.assertNotIn('private-name', self.status.Text)
        self.forms.MessageBox.Show.assert_not_called()
        self.store.select.assert_not_called()

    def test_switch_does_not_attribute_previous_check_to_another_agent(self):
        initial = self.status.Text
        with patch.object(Path, 'stat', side_effect=FileNotFoundError()):
            self.check.Click.fire(self.check, None)
        self.assertIn('未找到', self.status.Text)
        pick = self.forms.ComboBox.return_value
        pick.SelectedIndex = 1
        pick.SelectedIndexChanged.fire(pick, None)
        self.assertEqual(self.status.Text, initial)
        self.store.select.assert_not_called()

    def test_missing_after_confirmation_permission_and_unsupported_remain_distinct(self):
        for error, word in [(PermissionError('private-name'), '无法核实'),
                            (FileNotFoundError('private-name'), '未找到'),
                            (OSError('private-name'), '无法核实'),
                            (ui.MemberError('版本不支持'), '版本不支持'), (None, '版本已核实')]:
            self.store.select.side_effect = error
            with patch.object(Path, 'stat', return_value=NS(st_size=100)), \
                    patch.object(ui.threading, 'Thread') as thread:
                self.check.Click.fire(self.check, None)
                thread.call_args.kwargs['target']()
                self.forms.Timer.return_value.Tick.fire()
            self.assertIn(word, self.status.Text)
            self.assertNotIn('private-name', self.status.Text)
        self.assertEqual(self.store.select.call_count, 5)
