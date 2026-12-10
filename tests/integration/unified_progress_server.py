"""Private native-process -> SQLite -> actual page fixture; never starts web_chat or a model."""
import argparse
from contextlib import closing
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import threading
import time
from urllib.parse import urlsplit


ROOT = Path(__file__).resolve().parents[2]
AGENTS = ('codex', 'grok', 'deepseek-harness')


def final_text(agent):
    return 'FINAL_' + agent + '_RESULT'


def controlled_child(directory, agent, exit_code):
    """Two finite barriers let the browser acknowledge each original live process."""
    def emit(event, split=False):
        wire = (json.dumps(event, ensure_ascii=False) + '\n').encode('utf-8')
        if split:
            cut = wire.find('中'.encode('utf-8')) + 1
            os.write(1, wire[:cut])
            time.sleep(.03)
            os.write(1, wire[cut:])
        else:
            os.write(1, wire)

    def wait(name):
        deadline = time.monotonic() + 40
        while not (directory / name).exists():
            if time.monotonic() > deadline:
                raise TimeoutError('Controlled child barrier timed out: ' + name)
            time.sleep(.01)

    first = 'PROCESS_' + agent + '_ONE 中文🙂 <b>literal</b>'
    second = ' / PROCESS_' + agent + '_TWO'
    sid, aid = 'fixture-session', 'fixture-attempt'
    def bridge(phase, index, **extra):
        emit(dict(type='coagent.progress', version=1, session_id=sid,
                  attempt_id=aid, phase=phase, index=index, **extra))

    if agent == 'codex':
        emit(dict(type='item.completed', item=dict(id='summary-1', type='reasoning', text=first)), True)
    elif agent == 'grok':
        emit(dict(type='thought', data=first), True)
    else:
        emit(dict(type='session', sessionId=sid))
        bridge('start', 0)
        bridge('chunk', 0, kind='reasoning', text=first)
    os.write(2, b'FIXTURE_STDERR_MUST_NOT_APPEAR\n')
    wait('advance')
    if agent == 'codex':
        emit(dict(type='item.completed', item=dict(id='summary-2', type='reasoning', text=second)))
        emit(dict(type='item.completed', item=dict(id='answer-1', type='agent_message', text=final_text(agent))))
    elif agent == 'grok':
        emit(dict(type='thought', data=second))
        emit(dict(type='text', data=final_text(agent)))
    else:
        bridge('chunk', 1, kind='reasoning', text=second)
        bridge('chunk', 2, kind='text', text=final_text(agent))
    wait('release')
    if agent == 'codex':
        (directory / 'last-answer.txt').write_text(final_text(agent), encoding='utf-8')
        emit(dict(type='turn.completed', usage={}))
    elif agent == 'grok':
        if exit_code:
            emit(dict(type='error', message='Controlled native failure'))
        emit(dict(type='end', sessionId=sid, stopReason='end_turn'))
    else:
        bridge('end', 3, state='committed')
        emit(dict(type='text', text=final_text(agent)))
        emit(dict(type='final', text=final_text(agent), sessionId=sid, reason=dict(kind='completed')))
    raise SystemExit(exit_code)


class Fixture:
    def __init__(self, directory):
        from workbench.storage.database_schema import ensure_schema
        self.directory = directory
        self.path = directory / 'private.db'
        if self.path.exists():
            raise ValueError('A new private fixture database is required')
        ensure_schema(self.path)
        self.token = secrets.token_urlsafe(24)
        self.current = None
        self.cases = []
        self.lock = threading.RLock()

    def database(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    def messages(self):
        from workbench.storage.web_store import fetch_messages
        messages = fetch_messages('default', 100, open_database=self.database)
        return [m for m in messages if self.current and m['id'] == self.current['message_id']]

    def start(self, agent, exit_code):
        from workbench.execution.execution_runtime import Execution
        if agent not in AGENTS or type(exit_code) is not int or exit_code not in (0, 73):
            raise ValueError('Only the controlled fixture cases are supported')
        with self.lock:
            if self.current and not self.current['done'].is_set():
                raise ValueError('The previous controlled process is still running')
            message_id = len(self.cases) + 1
            directory = self.directory / str(message_id)
            directory.mkdir()
            with closing(self.database()) as db, db:
                db.execute('''INSERT INTO workbench_messages
                    (id,conversation_id,sender_id,recipient_id,content,created_at,status)
                    VALUES (?,'default',?,'user','',?,'pending')''',
                    (message_id, agent, datetime.now(timezone.utc).isoformat()))
            execution = Execution(self.path, instance_id=self.token, agent_id=agent,
                conversation_id='default', working_directory=directory,
                source_kind='workbench', message_id=message_id)
            case = dict(message_id=message_id, agent=agent, exit_code=exit_code,
                        directory=directory, execution=execution, receipts=[], done=threading.Event(), error=None)
            self.current = case
            self.cases.append(case)
            case['thread'] = threading.Thread(target=self.run, args=(case,), daemon=True)
            case['thread'].start()
            return dict(message_id=message_id, run_id=execution.token.run_id, agent=agent)

    def run(self, case):
        execution, directory = case['execution'], case['directory']
        try:
            result = execution.launch([sys.executable, '-I', '-X', 'utf8', '-B', __file__, '--child',
                '--root', str(directory), '--agent', case['agent'], '--exit-code', str(case['exit_code'])],
                snapshot={'controlled_fixture': True}, cwd=directory, timeout=45, cleanup_timeout=2)
            if not execution.finish(result.outcome):
                raise AssertionError('Controlled original process exit was not confirmed')
            if result.outcome == 'completed':
                if case['agent'] == 'codex':
                    text = (directory / 'last-answer.txt').read_text(encoding='utf-8')
                elif case['agent'] == 'grok':
                    from workbench.adapters.grok_adapter import parse_output
                    text, _, errors, _ = parse_output(result.stdout.decode('utf-8'))
                    if errors:
                        raise AssertionError(errors)
                else:
                    events = [json.loads(line) for line in result.stdout.decode('utf-8').splitlines()]
                    text = next(event['text'] for event in reversed(events) if event.get('type') == 'final')
            else:
                text = 'CONTROLLED_' + result.outcome.upper() + '_' + str(result.returncode)
            assert 'PROCESS_' not in text
            assert not execution.tracker.record_progress(execution.token, 'LATE_AFTER_EXIT')
            with closing(self.database()) as db, db:
                db.execute('UPDATE workbench_messages SET content=?,status=? WHERE id=?',
                           (text, result.outcome, case['message_id']))
        except Exception as error:
            case['error'] = repr(error)
            execution.cancel()
            if not execution.done.is_set():
                execution.finish('failed')
        finally:
            case['done'].set()

    def seen(self, payload):
        case = self.current
        if (not case or payload.get('message_id') != case['message_id']
                or payload.get('run_id') != case['execution'].token.run_id):
            return False
        execution = case['execution']
        alive_ns = execution.process.alive_observation() if execution.process else None
        accepted = bool(alive_ns and execution.tracker.record_progress_visible(execution.token, payload.get('seq'), alive_ns))
        if accepted:
            with self.lock:
                case['receipts'].append(dict(run_id=execution.token.run_id, seq=payload['seq'], alive_ns=alive_ns))
        return accepted

    def state(self):
        case = self.current
        if not case:
            return dict(message=None)
        with closing(self.database()) as db:
            run = dict(db.execute('SELECT run_id,state,exit_confirmed,config_snapshot FROM execution_runs WHERE run_id=?',
                                  (case['execution'].token.run_id,)).fetchone())
        snapshot = json.loads(run.pop('config_snapshot'))
        return dict(message=self.messages()[0], run=run, progress=snapshot.get('r7_progress'),
                    timing=snapshot.get('r6_timing'), receipts=list(case['receipts']),
                    done=case['done'].is_set(), error=case['error'])

    def close(self):
        for case in self.cases:
            if not case['done'].is_set():
                case['execution'].cancel()
                case['thread'].join(timeout=10)
                if case['thread'].is_alive():
                    raise RuntimeError('Controlled worker did not stop')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--child', action='store_true')
    parser.add_argument('--agent', choices=AGENTS)
    parser.add_argument('--exit-code', type=int, default=0)
    args = parser.parse_args()
    if args.child:
        controlled_child(args.root, args.agent, args.exit_code)
    if os.name != 'nt':
        raise RuntimeError('This fixture requires real Windows Job API')
    sys.path.insert(0, str(ROOT))
    from workbench.web.page import PAGE
    fixture = Fixture(args.root)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def send_json(self, status, value):
            body = json.dumps(value, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            route = urlsplit(self.path).path
            if route == '/':
                body = PAGE.replace('__CAPABILITY_TOKEN__', fixture.token).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif route == '/api/messages':
                self.send_json(200, dict(messages=fixture.messages()))
            elif route == '/api/agents':
                self.send_json(200, dict(agents=[dict(agent_id=a, name=a) for a in AGENTS],
                    codex_cli_available=True, dsh_cli_available=True, grok_cli_available=True))
            elif route == '/api/conversations':
                self.send_json(200, dict(conversations=[dict(conversation_id='default', message_count=len(fixture.cases))]))
            elif route == '/api/runs':
                self.send_json(200, dict(runs=[] if not fixture.current or fixture.current['done'].is_set() else [dict(agent_id=fixture.current['agent'])]))
            elif route == '/api/collaboration/tasks':
                self.send_json(200, dict(tasks=[], server_now_ms=time.time_ns() // 1000000))
            elif route == '/test/state' and self.headers.get('X-Test-Token') == fixture.token:
                self.send_json(200, fixture.state())
            else:
                self.send_json(404, dict(error='Not a fixture route'))

        def do_POST(self):
            token = self.headers.get('X-Capability-Token' if self.path == '/api/progress/seen' else 'X-Test-Token')
            if token != fixture.token:
                self.send_json(403, dict(error='Private fixture token required'))
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 <= length <= 8192:
                    raise ValueError('Invalid fixture payload length')
                payload = json.loads(self.rfile.read(length) or b'{}')
                if self.path == '/api/progress/seen':
                    value = dict(accepted=fixture.seen(payload))
                elif self.path == '/test/start':
                    value = fixture.start(payload['agent'], payload.get('exit_code', 0))
                elif self.path in ('/test/advance', '/test/release'):
                    fixture.current['directory'].joinpath(self.path.rsplit('/', 1)[1]).touch()
                    value = dict(accepted=True)
                elif self.path == '/test/shutdown':
                    value = dict(shutdown=True)
                    threading.Thread(target=server.shutdown, daemon=True).start()
                else:
                    self.send_json(404, dict(error='Not a fixture route'))
                    return
                self.send_json(200, value)
            except Exception as error:
                self.send_json(500, dict(error=repr(error)))

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    server.daemon_threads = True
    print(json.dumps(dict(url='http://127.0.0.1:' + str(server.server_port), token=fixture.token)), flush=True)
    try:
        server.serve_forever(poll_interval=.05)
    finally:
        server.server_close()
        fixture.close()


if __name__ == '__main__':
    main()
