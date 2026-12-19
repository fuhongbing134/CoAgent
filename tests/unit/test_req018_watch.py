"""B1 orchestration against synthetic PRs. No native client or Git writes."""
from contextlib import closing
import json
from pathlib import Path
import secrets
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from workbench.collaboration.attempt_identity import database_identity
from workbench.delivery import repair_files, watch, watch_store
from workbench.delivery.actions import Actions
from workbench.delivery.reader import Unavailable
from workbench.delivery.service import DeliveryService

P = 'workbench/execution/managed_process.py'
DEF = 'def add(a, b): return a + b\nvalue = add'
BASE, BAD, FIXED = [DEF + args + '\n' for args in ('(1, 0)', '(1)', '(1, 2)')]
H, B, M, TREE, C = [s * 40 for s in 'abcde']


class WatchFlow(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.target = SimpleNamespace(root=str(self.root / 'repo'), repo='owner/repo', account='owner',
                                      identity=(123, 456), check=Mock())
        self.pr = dict(account_id=101, repo_id=102, visibility='private', number=24, branch='feat/example',
                       head=H, source=H, base=B, candidate=M, tree=TREE, state='open', ci='failed',
                       run_id=601, attempt=1, job_id=201, failure_step='offline', safe=True, review='reviews',
                       match='unknown', reason='检查未通过。')
        self.snapshot = SimpleNamespace(target=self.target, files={P: BAD}, base={P: BASE}, eligible=[P], branch=self.pr['branch'],
                                        head=H, sources={P: SimpleNamespace(checkout_eol='\n', identity=(1, 22))})
        self.agent = Mock()
        self.agent.fix.side_effect = self.fix
        self.agent.review.return_value = True
        self.observe = self.enterContext(patch.object(watch.WatchReader, 'observe', side_effect=lambda p: dict(self.pr)))
        self.capture = self.enterContext(patch.object(repair_files, 'capture', return_value=self.snapshot))
        self.apply = self.enterContext(patch.object(repair_files, 'apply_files'))
        for name in ('verify_plan', 'verify_commit', 'verify_files'):
            self.enterContext(patch.object(repair_files, name))
        self.imports = self.enterContext(patch('workbench.delivery.repair_imports.require_import'))
        self.backend = Mock()
        self.backend.preview.side_effect = self.preview
        self.backend.execute.side_effect = self.execute
        self.events = []
        self.boot()

    def boot(self):
        self.service = DeliveryService(self.target, 'instance', (1, 2))
        self.actions = Actions(self.service, allowed=['commit', 'push'], merge_check=True,
                               directory=self.root / 'journal')
        self.actions.enable_watch(self.root / 'unused.db')
        self.actions.backend = self.backend
        self.watch = self.actions.watch
        self.addCleanup(self.watch.shutdown)
        self.watch.agent = self.agent
        self.owner = ('room', self.service.view('room')['version'], secrets.token_hex(16))
        self.watch.remember(self.owner, self.pr)

    def preview(self, target, current, data):
        p = self.pr
        return dict(summary='manual preview', branch=p['branch'], head=p['head'],
                    state=dict(old=H, main=B, pr=dict(number=24, draft=False),
                               account_id=101, repo_id=102, visibility='private'))

    def execute(self, target, current, preview, started):
        action = preview.action
        result = dict(branch=self.pr['branch'], commit=C, head=C)
        started(result)
        self.events.append(action)
        if action == 'commit':
            self.pr['head'] = C
        else:
            self.pr.update(source=C, candidate='f' * 40, ci='passed', failure_step=None, run_id=602,
                           reason='Windows 作业成功。实际检出和独立检视仍需核对。')
        return result

    def fix(self, room, files, hint, current, started):
        started()
        return {P: FIXED}

    def send(self, command, **fields):
        room, version, panel = self.owner
        return self.actions.handle(command, dict(conversation_id=room, delivery_version=version, panel_id=panel,
                                                 **fields), lambda r: self.target.root)

    def start(self, reviewer='human', writeback=False):
        plan = self.send('watch-plan', number=24)
        self.assertEqual(plan['review_files'], [P])
        return self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer=reviewer, writeback=writeback)

    def wait(self, phase, *, progress=None):
        end = time.monotonic() + 4
        while time.monotonic() < end:
            state = self.send('watch-status')
            if state['phase'] == phase and (progress is None or state['message'].startswith(progress)):
                if phase == 'commit':
                    # The UI notice can precede release of the journal lock.
                    # Wait for the read-only receipt, never repeat a confirmation.
                    with watch_store._database(self.watch.journal) as db:
                        receipt = self.watch.journal.last(db)
                        self.assertEqual(receipt['action'], 'apply')
                        self.assertIsNotNone(receipt['verified'])
                return state
            if state['phase'] in watch_store.TERMINAL:
                break
            time.sleep(.01)
        self.fail(state)

    def decide(self, command, state):
        return self.send('watch-' + command, task_id=state['task_id'], revision=state['revision'])

    def dispatch(self, action):
        plan = self.send('preview', action=action, paths=[P], message='manual')
        return self.send('confirm', preview_id=plan['preview_id'])

    def test_manual_gates_delivery_and_original_pr_recheck(self):
        self.start()
        review = self.wait('review')
        self.assertIn('add(1, 0)', review['diff'])
        self.assertIn('add(1, 2)', review['diff'])
        self.assertIn(P, review['message'])
        self.assertNotIn('previous_diagnosis', review)
        self.assertTrue(review['notice'])
        self.assertFalse(self.send('watch-status')['notice'])
        self.assertEqual(review['rounds'], 1)
        self.decide('approve', review)
        with self.assertRaises(Unavailable):
            self.decide('approve', review)
        stage = self.wait('apply')
        self.apply.assert_not_called()
        self.decide('apply', stage)
        self.wait('commit')
        self.apply.assert_called_once()
        self.assertEqual(self.events, [])
        with self.assertRaises(Unavailable):
            self.dispatch('push')
        self.dispatch('commit')
        self.wait('push')
        self.assertEqual(self.events, ['commit'])
        self.dispatch('push')
        final = self.wait('done')
        self.assertEqual(final['message'].splitlines(), [
            '当前状态 · ' + self.pr['reason'], f'操作 #3 已推送 {C}。'])
        self.assertIn(P, final['previous_diagnosis'])
        self.assertIn('仍需核对', final['message'])
        self.assertNotIn('diff', final)
        self.assertEqual(self.events, ['commit', 'push'])
        self.watch.thread.join(3)
        self.boot()
        restored = self.send('watch-status')
        self.assertEqual(restored['task_id'], final['task_id'])
        self.assertFalse(restored['notice'])
        self.assertNotIn('diff', restored)
        self.assertNotIn('previous_diagnosis', restored)
        self.decide('result', restored)
        self.assertEqual(self.observe.call_args.args[0]['number'], 24)
        self.assertEqual(self.observe.call_args.args[0]['source'], C)
        with closing(sqlite3.connect(self.actions.journal.path)) as db:
            raw = str(db.execute('SELECT * FROM delivery_watch').fetchall())
            for private in (P, DEF, self.owner[1], 'manual preview'):
                self.assertNotIn(private, raw)

    def test_waiting_after_push_keeps_old_diagnosis_out_of_current_result(self):
        def publish(*args):
            result = self.execute(*args)
            self.pr.update(ci='wait', reason='Windows 检查执行中。')
            return result

        self.enterContext(patch.object(watch, 'POLL', .01))
        self.start('grok', True)
        self.wait('commit')
        self.dispatch('commit')
        self.wait('push')
        self.backend.execute.side_effect = publish
        self.dispatch('push')
        # The PR recheck and the Windows check share a phase, even after the run ID arrives.
        waiting = self.wait('waiting', progress='当前状态 · Windows 检查执行中。')
        self.assertEqual(waiting['run_id'], 602)
        self.assertEqual(waiting['message'].splitlines(), [
            '当前状态 · Windows 检查执行中。', f'操作 #3 已推送 {C}。'])
        self.assertIn(P, waiting['previous_diagnosis'])
        self.assertNotIn('previous_diagnosis', self.watch.task.status(material=False))

        # A new confirmed failure must be prominent even on the same file.
        self.snapshot.head = C
        self.pr.update(ci='failed', job_id=202, failure_step='offline', reason='检查未通过。')
        again = self.wait('commit')
        self.assertEqual(again['rounds'], 2)
        self.assertIn(P, again['message'])
        self.assertNotIn('previous_diagnosis', again)

    def test_reject_and_unchanged_refresh(self):
        self.start()
        state = self.wait('review')
        self.owner = (*self.owner[:2], secrets.token_hex(16))
        self.assertEqual(state['task_id'], self.send('watch-status')['task_id'])
        self.decide('reject', state)
        self.wait('stopped')
        self.agent.fix.assert_called_once()
        self.apply.assert_not_called()

    def test_stop_before_commit_invalidates_preview(self):
        self.start('grok', True)
        state = self.wait('commit')
        plan = self.send('preview', action='commit')
        self.decide('stop', state)
        self.wait('stopped')
        with self.assertRaises(Unavailable):
            self.send('confirm', preview_id=plan['preview_id'])
        self.assertEqual(self.events, [])
        self.agent.review.assert_called_once()
        self.apply.assert_called_once()

    def test_stop_after_commit_preserves_local(self):
        self.start('grok', True)
        self.wait('commit')
        self.dispatch('commit')
        self.decide('stop', self.wait('push'))
        self.assertIn('已提交', self.wait('stopped')['message'])
        self.assertEqual(self.events, ['commit'])

    def test_push_loss_has_durable_pending_and_no_replay(self):
        self.start('grok', True)
        self.wait('commit')
        self.dispatch('commit')
        self.wait('push')

        def lost(*args):
            self.execute(*args)
            raise RuntimeError('lost')

        self.backend.execute.side_effect = lost
        with self.assertRaisesRegex(Unavailable, 'pending'):
            self.dispatch('push')
        self.wait('unknown')
        self.watch.thread.join(3)
        self.boot()
        with self.assertRaisesRegex(Unavailable, 'pending'):
            self.dispatch('push')
        self.assertEqual(self.events, ['commit', 'push'])

    def test_new_pr_in_actual_preview_stops_the_task(self):
        self.start('grok', True)
        self.wait('commit')
        self.dispatch('commit')
        self.wait('push')
        plan = self.preview(None, None, None)
        plan['state']['pr']['number'] = 25
        self.backend.preview.side_effect = None
        self.backend.preview.return_value = plan
        with self.assertRaisesRegex(Unavailable, 'watch_changed'):
            self.dispatch('push')
        self.wait('stopped')
        self.assertEqual(self.events, ['commit'])

    def test_old_revision_can_revoke_this_task_only(self):
        first = self.start()
        self.wait('review')
        with self.assertRaises(Unavailable):
            self.decide('stop', dict(first, task_id='0' * 32))
        self.decide('stop', first)
        self.wait('stopped')
        self.apply.assert_not_called()

    def test_final_pr_change_never_redirects(self):
        self.start('grok', True)
        self.wait('commit')
        self.dispatch('commit')
        self.wait('push')
        self.pr.update(number=25)
        with self.assertRaisesRegex(Unavailable, 'watch_changed'):
            self.dispatch('push')
        self.wait('stopped')
        self.assertEqual(self.events, ['commit'])

    def test_local_edit_after_review_or_failed_review(self):
        self.start()
        self.decide('approve', self.wait('review'))
        state = self.wait('apply')
        self.capture.side_effect = Unavailable('changed')
        self.decide('apply', state)
        self.assertIn('add(1, 2)', self.wait('stopped')['retained'])
        self.apply.assert_not_called()

    def test_unknown_reviewer_no_write(self):
        self.agent.review.return_value = False
        self.start('grok', True)
        self.wait('stopped')
        self.apply.assert_not_called()

    def test_workflow_must_import_broken_file(self):
        self.imports.side_effect = Unavailable('diagnosis')
        self.start()
        self.assertIn('未在试合版本复现', self.wait('stopped')['message'])
        self.agent.fix.assert_not_called()

    def test_unselected_file_or_fabricated_output(self):
        def fabricated(room, files, hint, current, started):
            started()
            return {'tests/injected.py': FIXED}

        self.agent.fix.side_effect = fabricated
        self.start('grok', True)
        state = self.wait('stopped')
        self.assertEqual(state['rounds'], 1)
        self.assertIn('候选未通过', state['message'])
        self.apply.assert_not_called()
        self.agent.review.assert_not_called()

    def test_temporary_read_fault_exhausted(self):
        plan = self.send('watch-plan', number=24)
        self.observe.reset_mock()
        self.observe.side_effect = Unavailable('network')
        with patch.object(watch, 'POLL', 0), patch('workbench.delivery.watch.RETRIES', (0, 0, 0, 0)):
            self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer='human', writeback=False)
            self.assertEqual(self.wait('stopped')['rounds'], 0)
        self.assertEqual(self.observe.call_count, 4)
        self.agent.fix.assert_not_called()

    def test_identical_error_stops_after_two_real_runs(self):
        def ineffective(room, files, hint, current, started):
            started()
            return {P: BAD.replace('add(1)', 'add(9)')}
        self.agent.fix.side_effect = ineffective
        self.start()
        self.assertEqual(self.wait('stopped')['rounds'], 2)
        self.agent.review.assert_not_called()
        self.apply.assert_not_called()

    def test_max_three_runs_even_when_diagnosis_changes(self):
        attempts = iter(['(1,2,3)', '(9)', '(1,2,3)'])

        def ineffective(room, files, hint, current, started):
            started()
            return {P: DEF + next(attempts) + '\n'}

        self.agent.fix.side_effect = ineffective
        self.start()
        state = self.wait('stopped')
        self.assertEqual(state['rounds'], 3)
        self.assertIn('3 轮修复上限', state['message'])
        self.assertEqual(self.agent.fix.call_count, 3)
        self.assertEqual(self.imports.call_count, 3)
        self.apply.assert_not_called()

    def test_new_diagnosis_outside_the_original_line_never_restarts(self):
        self.snapshot.base[P] = 'def f(x):\n    return x\n'
        self.snapshot.files[P] = 'def f(x)\n    return x\nreturn x\n'

        def partial(room, files, hint, current, started):
            started()
            return {P: 'def f(x):\n    return x\nreturn x\n'}

        self.agent.fix.side_effect = partial
        self.start('grok', True)
        state = self.wait('stopped')
        self.assertIn('未在试合版本复现', state['message'])
        self.assertEqual(state['rounds'], 1)
        self.agent.fix.assert_called_once()
        self.agent.review.assert_not_called()
        self.apply.assert_not_called()

    def test_waiting_deadline_and_stale_authority(self):
        self.pr.update(ci='wait', reason='排队')
        with patch.object(watch, 'POLL', .01):
            self.start()
            self.watch.task.end = 0
            stopped = self.wait('stopped')
        self.assertIn('30 分钟', stopped['message'])
        self.assertEqual(stopped['rounds'], 0)
        self.agent.fix.assert_not_called()

    def test_no_authorization_when_wrong_room_or_replayed(self):
        plan = self.send('watch-plan', number=24)
        owner = self.owner
        self.owner = ('other', self.service.view('other')['version'], owner[2])
        with self.assertRaisesRegex(Unavailable, 'stale'):
            self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer='human', writeback=False)
        self.owner = owner
        self.agent.fix.assert_not_called()
        with self.assertRaisesRegex(Unavailable, 'selection'):
            self.send('watch-start', plan_id=plan['plan_id'], paths=['tests/check.py'],
                      reviewer='human', writeback=False)
        with self.assertRaises(Unavailable):
            self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer='human', writeback=False)

    def test_plain_read_and_changed_number(self):
        self.pr.update(state='closed', reason='原 PR 已关闭，未合入。')
        self.assertIn('未合入', self.send('watch-pin', number=24)['message'])
        with self.assertRaises(Unavailable):
            self.send('watch-pin', number=25)
        self.agent.fix.assert_not_called()
        self.apply.assert_not_called()

    def test_second_host_without_b1_cannot_publish_during_review(self):
        other = Actions(self.service, allowed=['commit'], directory=self.root / 'journal')
        other.backend = self.backend
        ctx = dict(zip(('conversation_id', 'delivery_version', 'panel_id'), self.owner))
        lookup = lambda _: self.target.root
        plan = other.handle('preview', dict(ctx, action='commit'), lookup)
        self.start()
        stage = self.wait('review')
        with self.assertRaisesRegex(Unavailable, 'busy'):
            other.handle('confirm', dict(ctx, preview_id=plan['preview_id']), lookup)
        self.decide('stop', stage)
        self.wait('stopped')
        self.assertFalse(self.events)

    def test_unknown_writeback_requires_reconcile(self):
        self.apply.side_effect = repair_files.WriteInterrupted([], P, [P])
        self.start('grok', True)
        state = self.wait('unknown')
        self.assertIn(P, state['message'])
        self.assertEqual(self.events, [])
        self.watch.thread.join(3)
        self.assertIn('写回未确认', self.send('inspect')['pending'])
        self.backend.execute.assert_not_called()

    def _race_preview(self, action):
        self.start('grok', True)
        state = self.wait('commit')
        if action == 'push':
            self.dispatch('commit')
            state = self.wait('push')

        def race(*args):
            self.decide('stop', state)
            self.watch.thread.join(2)
            self.assertFalse(self.watch.thread.is_alive())
            plan = self.preview(*args)
            plan['state']['pr']['number'] = 25
            return plan

        self.backend.preview.side_effect = race
        with self.assertRaisesRegex(Unavailable, 'stale'):
            self.send('preview', action=action)
        self.assertNotIn(self.owner, self.actions.previews)
        self.assertEqual(self.events, [] if action == 'commit' else ['commit'])

    def test_revocation_inside_commit_preview_cannot_fall_back(self):
        self._race_preview('commit')

    def test_revocation_inside_push_preview_cannot_retarget(self):
        self._race_preview('push')

    def test_stale_card_can_revoke_but_cannot_read_material(self):
        self.start()
        state = self.wait('review')
        self.assertTrue(state['diff'])
        room, version, panel = self.owner
        new = self.service.consume(room, version)
        self.service.release(room, new)
        self.owner = room, new, panel
        self.assertNotIn('diff', self.send('watch-status'))
        self.target.check.side_effect = Unavailable('root')
        result = self.decide('stop', state)
        self.assertNotIn('diff', result)
        self.assertNotIn('retained', result)
        self.assertTrue(self.watch.task.stop.is_set())
        self.apply.assert_not_called()

    def test_reject_does_not_echo_material(self):
        self.start()
        result = self.decide('reject', self.wait('review'))
        self.assertNotIn('diff', result)
        self.assertNotIn('retained', result)

    def test_busy_writer_keeps_only_an_authorized_read_only_copy(self):
        self.start()
        self.decide('approve', self.wait('review'))
        state = self.wait('apply')
        self.capture.side_effect = Unavailable('busy')
        self.decide('apply', state)
        stopped = self.wait('stopped')
        self.assertIn('占用', stopped['message'])
        self.assertIn('add(1, 2)', stopped['retained'])
        self.watch.task.end = 0
        self.assertNotIn('retained', self.send('watch-status'))
        self.apply.assert_not_called()

    def _lost_ack(self, action):
        self.start('grok', True)
        self.wait('commit')
        if action == 'push':
            self.dispatch('commit')
            self.wait('push')

        def lost(*args):
            self.execute(*args)
            raise RuntimeError('lost')

        self.backend.execute.side_effect = lost
        with self.assertRaisesRegex(Unavailable, 'pending'):
            self.dispatch(action)
        self.watch.thread.join(2)
        state = self.wait('unknown')
        self.assertNotIn('尚未', state['message'])
        op = '#2' if action == 'commit' else '#3'
        self.assertIn(op, state['message'])
        self.assertIn('待核对', state['message'])
        self.assertIn(op, self.send('inspect')['pending'])
        self.backend.reconcile.return_value = dict(branch=self.pr['branch'], head=C, commit=C)
        receipt = self.send('reconcile')
        self.assertEqual(receipt['status'], 'verified' if action == 'commit' else 'observed')
        current = self.send('watch-status')
        self.assertEqual((current['phase'], current['message']), ('stopped', receipt['message']))
        self.boot()
        restored = self.send('watch-status')
        self.assertEqual(restored['phase'], 'stopped')
        self.assertIn(receipt['message'], restored['message'])
        self.assertEqual(self.events.count(action), 1)

    def test_lost_push_receipt_follows_original_operation(self):
        self._lost_ack('push')

    def test_lost_commit_receipt_follows_original_operation(self):
        self._lost_ack('commit')

    def test_unidentified_exit_never_unlocks_by_restart(self):
        def interrupted(room, files, hint, current, started):
            started()
            raise Unavailable('exit_unknown')

        self.agent.fix.side_effect = interrupted
        self.start()
        self.wait('unknown')
        self.watch.thread.join(2)
        self.assertIn('退出', self.send('inspect')['pending'])
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            self.dispatch('commit')
        self.boot()
        for action in ('push', 'commit'):
            with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
                self.dispatch(action)
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            self.send('reconcile')
        self.assertFalse(self.events)

    def test_exit_fence_needs_original_execution_and_database_across_hosts(self):
        original = self.watch.database
        run_id = '9' * 32
        with closing(sqlite3.connect(original)) as db, db:
            db.execute('''CREATE TABLE execution_runs(run_id TEXT, instance_id TEXT, conversation_id TEXT,
                          state TEXT, exit_confirmed INTEGER, config_snapshot TEXT, source_kind TEXT)''')
            identity = self.service.identity = database_identity(db)
            snapshot = json.dumps(dict(delivery_b1=True, execution_identity=dict(exit_evidence='confirmed')))
            db.execute("INSERT INTO execution_runs VALUES (?, 'instance', 'room', 'quiescing', 0, ?, 'workbench')",
                       (run_id, snapshot))

        other = Actions(self.service, allowed=['push'], directory=self.root / 'journal')
        other.backend = self.backend
        ctx = dict(zip(('conversation_id', 'delivery_version', 'panel_id'), self.owner))
        lookup = lambda _: self.target.root
        plan = other.handle('preview', dict(ctx, action='push'), lookup)

        def interrupted(room, files, hint, current, started):
            self.watch._bind_run(run_id)
            started()
            raise Unavailable('exit_unknown')

        self.agent.fix.side_effect = interrupted
        self.start()
        self.wait('unknown')
        self.watch.thread.join(2)
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            other.handle('confirm', dict(ctx, preview_id=plan['preview_id']), lookup)
        self.boot()
        self.service.identity = identity
        self.service.instance = 'next-instance'
        self.assertIn('退出', self.send('watch-status')['message'])
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            self.start()
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            self.send('reconcile')
        self.assertFalse(self.events)
        with closing(sqlite3.connect(original)) as db, db:
            db.execute("UPDATE execution_runs SET state='failed', exit_confirmed=1")
        self.watch.database = self.root / 'copy.db'
        self.watch.database.write_bytes(original.read_bytes())
        with self.assertRaisesRegex(Unavailable, 'binding'):
            self.send('reconcile')
        self.watch.database = original
        result = self.send('reconcile')
        self.assertIn('已核实', result['message'])
        self.assertFalse(self.events)
        self.boot()
        restored = self.send('watch-status')
        self.assertEqual(restored['phase'], 'stopped')
        self.assertIn(result['message'], restored['message'])
        self.dispatch('commit')
        self.assertEqual(self.events, ['commit'])

    def test_interrupted_apply_tracks_original_operation_after_reconcile(self):
        self.apply.side_effect = repair_files.WriteInterrupted([], P, [P])
        self.start('grok', True)
        self.watch.thread.join(3)
        pending = self.wait('unknown')
        self.assertIn(P, pending['message'])
        self.assertIn('#1', pending['message'])
        self.assertIn('待核对', pending['message'])
        with patch('workbench.delivery.watch_recovery.Git'), \
                patch('workbench.delivery.watch_recovery._observe', return_value=(1, 1)):
            receipt = self.send('reconcile')
        self.assertEqual(receipt['status'], 'observed')
        self.assertIn('核准', receipt['message'])
        current = self.send('watch-status')
        self.assertEqual((current['phase'], current['message']), ('stopped', receipt['message']))
        self.boot()
        history = self.send('watch-status')
        self.assertEqual(history['phase'], 'stopped')
        self.assertIn(receipt['message'], history['message'])
        self.apply.assert_called_once()
        self.assertFalse(self.events)

    def test_lost_apply_response_can_be_checked_after_restart_without_replay(self):
        self.apply.side_effect = OSError('synthetic')
        self.start('grok', True)
        self.watch.thread.join(3)
        self.assertIn('#1', self.wait('unknown')['message'])
        self.boot()
        self.assertEqual(self.send('watch-status')['phase'], 'unknown')
        with patch('workbench.delivery.watch_recovery.Git'), \
                patch('workbench.delivery.watch_recovery._observe', return_value=(0, 1)):
            result = self.send('reconcile')
        self.assertIn('原内容一致', result['message'])
        history = self.send('watch-status')
        self.assertEqual(history['phase'], 'stopped')
        self.assertIn(result['message'], history['message'])
        self.apply.assert_called_once()
        self.assertFalse(self.events)

    def test_read_not_started_is_not_an_unidentified_model(self):
        plan = self.send('watch-plan', number=24)
        self.observe.side_effect = lambda pin: watch.WatchReader(self.target, lambda: True)._registered_head()
        folder = self.root / 'Git/cmd'
        folder.mkdir(parents=True)
        (folder / 'git.exe').touch()
        process = SimpleNamespace(exit_evidence='not_started')
        with patch('workbench.delivery.reader.ManagedProcess.run', return_value=process) as run, \
                patch('workbench.delivery.reader._environment', return_value={}), \
                patch.dict('os.environ', ProgramFiles=str(self.root)):
            self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer='human', writeback=False)
            self.watch.thread.join(3)
            state = self.wait('stopped')
            run.assert_called_once()
        self.assertIn('未启动', state['message'])
        self.assertNotIn('模型', state['message'])
        self.agent.fix.assert_not_called()
        self.boot()
        self.dispatch('commit')
        self.assertEqual(self.events, ['commit'])

    def test_unconfirmed_reader_stops_watch_without_creating_a_model_fence(self):
        plan = self.send('watch-plan', number=24)
        self.observe.side_effect = Unavailable('exit_unknown')
        self.send('watch-start', plan_id=plan['plan_id'], paths=[P], reviewer='human', writeback=False)
        self.watch.thread.join(3)
        state = self.wait('stopped')
        self.assertIn('只读查询退出未确认', state['message'])
        self.agent.fix.assert_not_called()
        self.agent.review.assert_not_called()
        self.apply.assert_not_called()
        with self.watch.journal.acquire() as db:
            self.assertIsNone(watch_store.pending_run(self.watch.journal, db))
        self.boot()
        self.send('preview', action='commit', paths=[P], message='manual')
        self.assertFalse(self.events)

    def test_unconfirmed_reviewer_keeps_model_fence(self):
        self.agent.review.side_effect = Unavailable('exit_unknown')
        self.start('grok', True)
        self.watch.thread.join(3)
        self.assertIn('模型退出未确认', self.wait('unknown')['message'])
        self.apply.assert_not_called()
        self.boot()
        with self.assertRaisesRegex(Unavailable, 'exit_unknown'):
            self.send('preview', action='commit', paths=[P], message='manual')
        self.assertFalse(self.events)

    def test_partial_apply_checked_without_another_write(self):
        self.apply.side_effect = repair_files.WriteInterrupted([P], None, [P, 'workbench/b.py'])
        self.start('grok', True)
        self.watch.thread.join(3)
        self.assertIn('未写入 workbench/b.py', self.wait('unknown')['message'])
        with patch('workbench.delivery.watch_recovery.Git'), \
                patch('workbench.delivery.watch_recovery._observe', return_value=(1, 2)):
            receipt = self.send('reconcile')
        self.assertIn('部分写回', receipt['message'])
        self.assertEqual(self.wait('stopped')['message'], receipt['message'])
        self.boot()
        self.assertIn(receipt['message'], self.wait('stopped')['message'])
        self.apply.assert_called_once()
        self.assertFalse(self.events)
