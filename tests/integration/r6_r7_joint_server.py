"""Finite private HTTP/DOM fixture. Native Python transports, never model CLIs."""
import argparse
from contextlib import closing
import hashlib
from unittest.mock import patch
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import time
import traceback
import uuid

REPO = Path(__file__).resolve().parents[2]
ARTIFACTS = Path(os.environ.get('COAGENT_JOINT_ARTIFACTS', REPO.parents[1] / 'outputs' / 'REQ004_R6_R7'))


def envelope(role, nonce):
    text = ('JOINT_FINAL_' if role == 'final' else 'JOINT_RESULT_') + nonce
    payload = dict(protocol_version=1, status='completed', questions=[], handoff={
        key: text for key in ('original_question', 'response_or_changes', 'evidence',
                              'rejected_alternatives', 'uncertainties', 'expected_action')})
    if role == 'entry':
        payload.update(status='request_collaboration', plan=dict(
            owner_id='codex', final_responder_id='grok', tasks=[dict(
                task_id='joint-' + agent, agent_id=agent,
                instruction='Controlled text-only native fixture ' + agent,
                depends_on=[]) for agent in ('codex', 'grok')]))
    return text + '\n```agent-collaboration\n' + json.dumps(payload) + '\n```' + ('\n@Grok' if role == 'entry' else '')


def child(args):
    answer = Path(args.answer)
    directory = Path.cwd().resolve()
    if answer.resolve().parent != directory or not (directory / '.joint-fixture').is_file():
        raise ValueError('Child requires its marked private workspace')
    response = sys.stdin.read()
    def emit(text):
        event = ({'type': 'item.completed', 'item': {'id': uuid.uuid4().hex,
                 'type': 'agent_message', 'text': text}} if args.agent == 'codex'
                 else {'type': 'text', 'data': text})
        print(json.dumps(event, ensure_ascii=False), flush=True)
    if args.role == 'collaborator':
        emit('JOINT_PREVIEW_' + args.agent + '_' + args.nonce + ' 中文🙂')
        print('RAW_STDERR_SECRET_' + args.agent, file=sys.stderr, flush=True)
        deadline = time.monotonic() + 90
        release = directory / 'release'
        while time.monotonic() < deadline:
            if release.exists() and release.read_text(encoding='ascii') == args.nonce:
                break
            time.sleep(.02)
        else:
            return 74
    emit(response)
    with answer.open('x', encoding='utf-8') as stream:
        stream.write(response)
    return 0


def host(stop_mode=False):
    nonce = uuid.uuid4().hex
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    case = ARTIFACTS / ('joint-dom-' + nonce)
    case.mkdir()
    workspace = case / 'workspace'
    workspace.mkdir()
    temporary = case / 'tmp'
    temporary.mkdir()
    (workspace / '.joint-fixture').write_text(nonce, encoding='ascii')
    os.environ.update(AGENT_BRIDGE_DB=str(case / 'private.db'),
                      AGENT_R6_READONLY_PARALLEL='1', AGENT_R6_PARALLEL_WIDTH='2',
                      AGENT_A4_DEADLINE='0', PYTHONDONTWRITEBYTECODE='1',
                      TMP=str(temporary), TEMP=str(temporary))
    tempfile.tempdir = str(temporary)
    sys.path.insert(0, str(REPO))
    import web_chat as web
    web.PROJECT_DIR = workspace
    executions = {}
    done = threading.Event()
    saved_release = {}

    def rows(sql):
        with closing(sqlite3.connect(web.DB_PATH)) as db:
            db.row_factory = sqlite3.Row
            return [dict(row) for row in db.execute(sql)]

    def state():
        jobs = rows('SELECT * FROM collab_jobs')
        return dict(jobs=jobs, events=rows('SELECT * FROM collab_events'),
                    views=[dict(job_id=job['job_id'], **web.collaboration_service().store.view(
                        job['job_id'], 'default')) for job in jobs],
                    runs=rows('SELECT * FROM execution_runs'),
                    attempts=rows('SELECT * FROM collab_attempts'),
                    calls=rows('SELECT * FROM collab_calls'),
                    tasks=rows('SELECT * FROM collab_tasks'),
                    lifecycle=rows('SELECT * FROM collab_lifecycle'),
                    domains=rows('SELECT * FROM execution_domains'),
                    messages=rows('SELECT * FROM workbench_messages'))

    def ordinary(snapshot):
        ids = {attempt['run_id'] for attempt in snapshot['attempts'] if attempt['role'] == 'collaborator'}
        return [run for run in snapshot['runs'] if run['run_id'] in ids]

    # The fixture only launches this Python module. It must not depend on
    # installed model CLIs or describe their permission policy as verified.
    script = Path(__file__).resolve()
    digest = hashlib.sha256(script.read_bytes()).digest()

    def fixture_status(enabled, codex, grok):
        if (enabled, codex, grok) != (True, sys.executable, sys.executable):
            raise AssertionError('Expected two fixture workers')
        return True, 'Controlled Python workers only'

    def check_child():
        if (workspace / '.joint-fixture').read_text(encoding='ascii') != nonce:
            raise RuntimeError('Fixture workspace changed')
        if hashlib.sha256(script.read_bytes()).digest() != digest:
            raise RuntimeError('Fixture source changed')

    def revalidate():
        check_child()
        return check_child

    def worker(conversation, prompt, message, user_message):
        execution = web.active_run(message)['execution']
        with closing(sqlite3.connect(web.DB_PATH)) as db:
            role = db.execute('SELECT role FROM collab_attempts WHERE run_id=?',
                              (execution.token.run_id,)).fetchone()[0]
        executions[execution.token.run_id] = execution
        answer = workspace / (execution.token.run_id + '.answer')
        result = execution.launch([sys.executable, '-I', '-X', 'utf8', '-B', str(script),
            '--child', '--agent', execution.agent_id, '--role', role, '--nonce', nonce,
            '--answer', str(answer)], input=envelope(role, nonce), cwd=workspace,
            parallel_revalidate=revalidate if role == 'collaborator' else None,
            snapshot={'transport': 'controlled-native-fixture', 'not_real_backend_policy': True}, timeout=100)
        (case / (execution.token.run_id + '.stdout')).write_bytes(result.stdout)
        (case / (execution.token.run_id + '.stderr')).write_bytes(result.stderr)
        if result.outcome == 'cancelled':
            return web.worker_reply(message, '已停止。', 'cancelled')
        if result.outcome != 'completed' or result.exit_evidence != 'confirmed' or result.returncode != 0:
            return web.worker_reply(message, 'Controlled native transport failed', 'failed')
        return web.worker_reply(message, answer.read_text(encoding='utf-8'), 'completed')

    web.agent_worker = lambda agent: worker

    def release():
        if saved_release:
            return saved_release
        snapshot = state()
        routes = ordinary(snapshot)
        assert len(routes) == 2 and all(run['state'] == 'running' for run in routes), 'Release requires two original running routes'
        assert len(snapshot['calls']) == 3, 'Release requires entry plus two reserved collaborators, no owner/final yet'
        assert all(call['state'] == 'reserved' and not call['text'] and not call['payload']
                   for call in snapshot['calls'] if call['role'] == 'collaborator'), 'Intermediate output was accepted as a formal call result'
        assert all(task['state'] == 'running' and not task['result'] for task in snapshot['tasks']), 'Tasks settled before controlled release'
        alive = []
        for run in routes:
            progress = json.loads(run['config_snapshot'])['r7_progress']
            assert progress.get('first_visible') and not progress.get('closed'), 'Missing live painted receipt: ' + run['run_id']
            observed = executions[run['run_id']].process.alive_observation()
            assert observed, 'Original process no longer alive at release: ' + run['run_id']
            alive.append(dict(run_id=run['run_id'], release_alive_ns=observed))
        (case / 'before_release.json').write_text(json.dumps(snapshot, indent=2), encoding='utf-8')
        saved_release.update(accepted=True, native_alive=alive, released_ns=time.monotonic_ns())
        (workspace / 'release').write_text(nonce, encoding='ascii')
        return saved_release

    def check():
        snapshot = state()
        assert len(snapshot['lifecycle']) == 1, 'Expected one lifecycle; got ' + str(len(snapshot['lifecycle']))
        life = snapshot['lifecycle'][0]
        assert life['phase'] == 'completed' and life['used'] == 5 and life['round_limit'] == 20, 'Expected completed 5/20; got ' + str((life['phase'], life['used'], life['round_limit']))
        assert len(snapshot['calls']) == len(snapshot['attempts']) == len(snapshot['runs']) == 5, 'Expected exactly five calls/attempts/runs; got ' + str(tuple(len(snapshot[key]) for key in ('calls', 'attempts', 'runs')))
        assert all(run['state'] == 'completed' and run['exit_confirmed'] for run in snapshot['runs']), 'Some native runs lack completed/confirmed exit'
        assert all(domain['state'] == 'idle' and not domain['owner_run_id'] for domain in snapshot['domains']), 'Native execution domain not released'
        assert len(snapshot['tasks']) == 2 and all(task['state'] == 'completed' for task in snapshot['tasks']), 'Expected two original completed tasks'
        assert sum(call['role'] == 'owner' for call in snapshot['calls']) == 1, 'Expected exactly one owner review'
        assert sum(call['role'] == 'final' for call in snapshot['calls']) == 1, 'Expected exactly one independent final'
        assert all(attempt['target_attempt'] == 1 for attempt in snapshot['attempts']), 'Unexpected retry attempt'
        intervals = []
        for run in ordinary(snapshot):
            observation = json.loads(run['config_snapshot'])
            timing, progress = observation['r6_timing'], observation['r7_progress']
            assert progress['first_visible']['alive_ns'] < timing['exit_observed_ns'], 'Painted receipt not before exit: ' + run['run_id']
            assert progress['closed'], 'Final run left preview open: ' + run['run_id']
            intervals.append((timing['resumed_after_ns'], timing['last_alive_ns']))
        assert min(end for start, end in intervals) > max(start for start, end in intervals), 'No conservative positive native overlap: ' + str(intervals)
        before = json.dumps(snapshot, sort_keys=True)
        assert all(not execution.tracker.record_progress(execution.token, 'LATE_MUST_NOT_APPEAR')
                   for execution in executions.values()), 'A terminal run accepted late preview text'
        assert json.dumps(state(), sort_keys=True) == before, 'Late preview probe mutated canonical/terminal state'
        assert 'JOINT_FINAL_' + nonce in life['final_text'], 'Independent final body marker missing'
        result = dict(passed=True, mode='controlled-native-http-real-DOM', case=nonce,
                      overlap_lower_bound_ns=min(e for s, e in intervals)-max(s for s, e in intervals),
                      used=5, calls=5, model_calls=0, native_processes=5,
                      intermediate_formal_receptions=0, late_terminal_mutations=0,
                      release=saved_release, final=snapshot,
                      limits='No genuine CLI backend permission/model assertion; no main DB or main service')
        (case / 'joint-check.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        return result

    def check_stop():
        assert stop_mode, 'Stop checker requires the explicit test --stop mode'
        snapshot = state()
        assert len(snapshot['lifecycle']) == 1, 'Expected one stopped lifecycle'
        life = snapshot['lifecycle'][0]
        assert len(snapshot['jobs']) == 1 and snapshot['jobs'][0]['job_id'] == life['job_id'] and snapshot['jobs'][0]['stopped'] == 1, 'Original job lacks the durable stopped flag'
        stop_events = [event for event in snapshot['events'] if event['job_id'] == life['job_id'] and event['kind'] == 'cancel_then_stop']
        assert len(stop_events) == 1 and stop_events[0]['state'] == 'done', 'Original cancellation event is not quiescent/done'
        assert life['phase'] in {'quiescing', 'stopped'} and life['used'] == 3, 'Expected stopped job at raw quiescing/stopped 3/20, without owner/final calls'
        assert len(snapshot['views']) == 1 and snapshot['views'][0]['job_id'] == life['job_id'] and snapshot['views'][0]['state']['phase'] == 'stopped', 'Product card view does not project the stopped job'
        assert life['round_limit'] == 20, 'Stop changed the original budget limit'
        assert len(snapshot['calls']) == len(snapshot['attempts']) == len(snapshot['runs']) == 3, 'Stop added a call/attempt/run'
        assert not any(call['role'] in {'owner', 'final'} for call in snapshot['calls']), 'Stop dispatched owner/final'
        assert len(snapshot['tasks']) == 2 and all(task['state'] == 'cancelled' for task in snapshot['tasks']), 'Original tasks not cancelled'
        routes = ordinary(snapshot)
        assert len(routes) == 2 and all(run['state'] == 'cancelled' and run['exit_confirmed'] for run in routes), 'Both original native runs must be cancelled with confirmed exits'
        assert all(domain['state'] == 'idle' and not domain['owner_run_id'] for domain in snapshot['domains']), 'Stopped native execution domain retained'
        assert all(attempt['target_attempt'] == 1 for attempt in snapshot['attempts']), 'Stop created a retry'
        assert not (workspace / 'release').exists(), 'Stop fixture must never release children normally'
        for run in routes:
            progress = json.loads(run['config_snapshot'])['r7_progress']
            assert progress.get('first_visible') and progress['closed'], 'Stopped preview missing live receipt or not closed'
        before = json.dumps(snapshot, sort_keys=True)
        assert all(not execution.tracker.record_progress(execution.token, 'LATE_AFTER_STOP')
                   for execution in executions.values()), 'Stopped run accepted late progress'
        assert json.dumps(state(), sort_keys=True) == before, 'Late stopped progress mutated SQL state'
        result = dict(passed=True, mode='controlled-native-http-real-DOM-stop', case=nonce,
                      used=3, calls=3, model_calls=0, owner_calls=0, final_calls=0,
                      late_terminal_mutations=0, final=snapshot,
                      limits='Affected parallel-stop evidence only; no genuine backend-policy/model assertion')
        (case / 'joint-stop-check.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
        return result

    class Handler(web.ChatHandler):
        cli_availability = staticmethod(lambda: dict(codex_cli_available=True,
                            dsh_cli_available=False, grok_cli_available=True))
        resolve_codex_command = staticmethod(lambda: sys.executable)
        resolve_grok_command = staticmethod(lambda: sys.executable)
        def do_GET(self):
            if self.path == '/test/state':
                self.send_json(200, state())
                return
            super().do_GET()
        def do_POST(self):
            if self.path in {'/test/release', '/test/check', '/test/check-stop', '/test/shutdown'}:
                if self.headers.get('X-Test-Token') != nonce:
                    self.send_json(403, {'error': 'Private fixture token required'})
                    return
                try:
                    result = (release() if self.path == '/test/release' else check()
                              if self.path == '/test/check' else check_stop()
                              if self.path == '/test/check-stop' else {'stopping': True})
                    self.send_json(200, result)
                    if self.path == '/test/shutdown':
                        done.set()
                except (AssertionError, KeyError, sqlite3.Error) as error:
                    failure = dict(endpoint=self.path, error=type(error).__name__ + ': ' + str(error),
                                   traceback=traceback.format_exc(), observed_ns=time.monotonic_ns())
                    try:
                        failure['state_before_shutdown'] = state()
                    except sqlite3.Error as capture_error:
                        failure['snapshot_error'] = str(capture_error)
                    location = case / ('check-failure-' + uuid.uuid4().hex + '.json')
                    location.write_text(json.dumps(failure, indent=2), encoding='utf-8')
                    self.send_json(409, {'error': failure['error'], 'failure_snapshot': str(location),
                                         'traceback': failure['traceback']})
                return
            super().do_POST()

    web.ChatHandler = Handler
    with (patch.object(web, 'resolve_codex_command', Handler.resolve_codex_command),
          patch.object(web, 'resolve_grok_command', Handler.resolve_grok_command),
          patch.object(web.chat_runtime, 'parallel_status', fixture_status),
          web.startup_server(0) as server):
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        print(json.dumps(dict(url='http://127.0.0.1:' + str(server.server_port),
                              case_dir=str(case), token=nonce, stop_mode=stop_mode)), flush=True)
        try:
            deadline = time.monotonic() + 120
            while not done.wait(.5) and time.monotonic() < deadline:
                if (case / 'stop-fixture').exists():
                    break
        finally:
            web.stop_all_active_runs()
            server.shutdown()
            thread.join(10)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--stop', action='store_true', help='Run only the controlled real-page Stop branch')
    for name in ('agent', 'role', 'nonce', 'answer'):
        parser.add_argument('--' + name)
    options = parser.parse_args()
    raise SystemExit(child(options) if options.child else host(options.stop))
