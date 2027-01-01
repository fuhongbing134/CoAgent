"""Shared UI fixture. Loopback and temporary stores only, replace the CLI workers."""
from contextlib import closing, ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


def main():
    sys.path.insert(0, str(ROOT))
    from tests.integration.text_chat_server import Demo, DemoVault
    managed = '--web' not in sys.argv
    text_enabled = managed and '--no-api' not in sys.argv
    with ExitStack() as stack:
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix='ui020-'))).resolve()
        if tmp.is_relative_to(ROOT):
            raise SystemExit('Use a private temp folder outside the checkout.')
        for key in ('USERPROFILE', 'HOME', 'APPDATA', 'LOCALAPPDATA'):
            target = tmp / key
            target.mkdir()
            os.environ[key] = str(target)
        for key in list(os.environ):
            if key.startswith(('AGENT_', 'WORKBENCH_', 'DEEPSEEK_', 'GROK_', 'DSH_', 'CODEX_')):
                del os.environ[key]
        os.environ.update(AGENT_BRIDGE_DB=str(tmp / 'empty.db'), AGENT_TEXT_CHAT='1' if text_enabled else '0',
                          AGENT_TEXT_CHAT_ROOT=str(tmp / 'history'), AGENT_MODEL_SETTINGS_DIR=str(tmp / 'models'),
                          CODEX_HOME=str(tmp / 'codex'), GROK_HOME=str(tmp / 'grok'), DSH_HOME=str(tmp / 'dsh'))
        import web_chat as web
        assert web.DB_PATH.resolve() == tmp / 'empty.db'
        web.DESKTOP_WORKSPACE = tmp / 'project'
        web.DESKTOP_WORKSPACE.mkdir()

        def configure(name):
            c, d, g = web.AGENT_IDS
            if not managed:
                web.DESKTOP_MEMBERS = None
                return
            ids = [] if name == 'empty' else [c, d, g]
            mode = 'write' if name in ('full', 'all') else 'read'
            web.DESKTOP_MEMBERS = dict(
                revision=name, members=ids, collaboration=ids if name == 'all' else ([c, g] if ids else []),
                files={a: mode for a in ids}, project_files=mode,
                generations={a: 'second' if name in ('account', 'lost') and a == c else 'first' for a in ids})

        starts = []
        lock = threading.Lock()

        def respond(agent, room, prompt, mid, uid):
            with lock:
                starts.append((room, uid, mid, agent))
            # End the fixture at the admission boundary. No CLI, broker or model here.
            try:
                scope = web.active_run(mid).get('member_scope')
                mode = scope.files_mode if managed else 'web'
                marker = f'offline-{uid}-{agent}-{mode}'
                with closing(web.connect_workbench()) as db, db:
                    db.execute("UPDATE workbench_messages SET content=?,status='completed' WHERE id=? AND conversation_id=?",
                               (marker, mid, room))
            finally:
                web.unregister_active_run(mid)

        configure('all' if '--all' in sys.argv else 'empty')
        for agent in ('codex', 'grok', 'dsh'):
            resolver = 'resolve_' + agent + '_command'
            stack.enter_context(patch.object(web, resolver, return_value=sys.executable))
            stack.enter_context(patch.object(web.ChatHandler, resolver, staticmethod(lambda: sys.executable)))
        stack.enter_context(patch.object(web.ChatHandler, 'run_agent_task', staticmethod(respond)))
        stack.enter_context(patch.object(web.ChatHandler, 'log_message', lambda *_: None))
        stack.enter_context(patch('workbench.web.text_chat_http.WindowsVault', return_value=DemoVault()))
        stack.enter_context(patch('workbench.api_chat.service.DeepSeek', return_value=Demo()))
        server = stack.enter_context(web.startup_server(0, docs_enabled=False))
        assert (getattr(server, 'text_chat', None) is not None) == text_enabled
        with closing(web.connect_workbench()) as db, db:
            db.execute('INSERT INTO agents VALUES (?,?,?,?,?,?,?)',
                       ('deepseek-harness', 'DeepSeek Harness', 'demo', 'demo', 'demo', '2000-01-01', '2000-01-01'))
            if not managed:
                db.execute("""INSERT INTO workbench_messages
                    (conversation_id,sender_id,recipient_id,content,created_at,status)
                    VALUES ('Review-B','user','codex','seed','2026-01-01','completed')""")
                if '--three' in sys.argv:
                    db.execute("""INSERT INTO workbench_messages
                        (conversation_id,sender_id,recipient_id,content,created_at,status)
                        VALUES ('Review-C','user','codex','seed','2026-01-01','completed')""")
            first = db.execute('SELECT COALESCE(MAX(id),0) FROM workbench_messages').fetchone()[0]
        print('http://127.0.0.1:' + str(server.server_port), flush=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for line in sys.stdin:
                name = line.strip()
                if not name:
                    break
                if name == 'counts':
                    with closing(web.connect_workbench()) as db, lock:
                        rows = db.execute("""SELECT conversation_id,id,sender_id,status FROM workbench_messages
                                             WHERE id>? ORDER BY id""", (first,))
                        info = dict(rows=[list(row) for row in rows], starts=starts.copy())
                    print(json.dumps(info), flush=True)
                    continue
                assert name in ('full', 'revised', 'account', 'lost')
                configure(name)
                print(name, flush=True)
        finally:
            server.shutdown()
            thread.join()


if __name__ == '__main__':
    main()
