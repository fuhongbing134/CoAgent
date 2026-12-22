"""SQLite access for the Web workbench."""

import os
import json
import sqlite3
from contextlib import closing
from datetime import datetime
from datetime import timezone
from pathlib import Path

from workbench.execution.execution_tracking import invalidate_sessions
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.storage.database_schema import ensure_schema
from workbench.storage.database_schema import require_current
from workbench.execution.recovery import require_source_authority, revoked, terminal_source, RecoveryConflict


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class _WorkbenchConnection(sqlite3.Connection):
    def close(self):
        try:
            super().close()
        finally:
            permit = getattr(self, '_permit', None)
            if permit is not None:
                self._permit = None
                permit.__exit__(None, None, None)


def connect_workbench(timeout=10, *, DB_PATH):
    permit = MigrationBarrier(DB_PATH)
    permit.__enter__()
    db = None
    try:
        db = sqlite3.connect(Path(DB_PATH).resolve().as_uri() + '?mode=rw', uri=True, timeout=timeout, factory=_WorkbenchConnection)
        db._permit = permit
        require_current(db)
        return db
    except BaseException:
        if db is not None:
            db.close()
        else:
            permit.__exit__(None, None, None)
        raise


def initialize_workbench_tables(*, DB_PATH, connect_workbench, existing_only=False) -> None:
    if not existing_only:
        ensure_schema(DB_PATH)
    # A committed request may outlive the service before begin_run. Interrupt
    # only that unadmitted message; occupied runs need their original lifecycle.
    with closing(connect_workbench(timeout=10)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        db.execute("""UPDATE workbench_messages SET status='cancelled',
            content=content || ? WHERE status='pending' AND NOT EXISTS (
                SELECT 1 FROM execution_runs r WHERE r.source_message_id=workbench_messages.id)
            AND NOT EXISTS (SELECT 1 FROM execution_recovery_operations o
                WHERE o.source_message_id=workbench_messages.id)""",
            ('\n\n[启动中断] 本次请求尚未建立执行记录，未自动续跑；旧进程退出情况不由此确认。',))


def open_database(*, DB_PATH) -> sqlite3.Connection:
    if not DB_PATH.is_file():
        raise FileNotFoundError(f"找不到桥接数据库：{DB_PATH}")
    connection = sqlite3.connect(DB_PATH.resolve().as_uri() + "?mode=ro", uri=True, timeout=5)
    connection.row_factory = sqlite3.Row
    return connection


def get_working_directory_text(conversation_id: str, *, PROJECT_DIR, open_database) -> str:
    with closing(open_database()) as connection:
        row = connection.execute(
            "SELECT working_directory FROM workbench_conversation_settings WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
    return row["working_directory"] if row else str(PROJECT_DIR)


def resolve_working_directory(conversation_id: str, *, get_working_directory_text) -> Path:
    configured = Path(get_working_directory_text(conversation_id)).expanduser()
    try:
        resolved = configured.resolve(strict=True)
    except OSError as error:
        raise FileNotFoundError(f"工作目录不存在或无法访问：{configured}") from error
    if not resolved.is_dir():
        raise NotADirectoryError(f"工作目录不是文件夹：{resolved}")
    return resolved


def normalize_working_directory(value: str) -> str:
    value = os.path.expandvars(value.strip().strip('"'))
    if not value:
        raise ValueError("请输入工作目录的绝对路径")
    candidate = Path(value).expanduser()
    if not candidate.is_absolute():
        raise ValueError("工作目录必须使用绝对路径")
    try:
        resolved = candidate.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise ValueError(f"工作目录不存在或无法访问：{candidate}") from error
    if not resolved.is_dir():
        raise ValueError(f"指定路径不是文件夹：{resolved}")
    return str(resolved)


def save_working_directory(conversation_id: str, working_directory: str, *, PROJECT_DIR, SESSION_CONFIGURATION_RESOLVER, connect_workbench) -> bool:
    # Settings holds the short registry gate: fail fast on DB contention.
    connection = connect_workbench(timeout=0)
    try:
        with connection:
            row = connection.execute(
                "SELECT working_directory FROM workbench_conversation_settings WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            old_value = row[0] if row else str(PROJECT_DIR)
            if old_value == working_directory:
                return False
            connection.execute(
                """INSERT INTO workbench_conversation_settings
                   (conversation_id, working_directory, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(conversation_id) DO UPDATE SET
                       working_directory = excluded.working_directory,
                       updated_at = excluded.updated_at""",
                (conversation_id, working_directory, utc_now()),
            )
            # CLI sessions are tied to the directory where they were created.
            # Keep the transcript; enabled task-5 bindings require explicit validation/adoption.
            if SESSION_CONFIGURATION_RESOLVER is not None:
                invalidate_sessions(connection, conversation_id)
            else:
                # Pre-cutover 4B compatibility only; never used by the enabled task-5 path.
                connection.execute("DELETE FROM workbench_sessions WHERE conversation_id = ?", (conversation_id,))
                connection.execute("DELETE FROM workbench_agent_sessions WHERE conversation_id = ?", (conversation_id,))
            return True
    finally:
        connection.close()


def fetch_agents(*, open_database) -> list[dict]:
    with closing(open_database()) as connection:
        rows = connection.execute(
            """SELECT agent_id, name, vendor, model, role, registered_at, last_seen
               FROM agents ORDER BY registered_at, agent_id"""
        ).fetchall()
    return [dict(row) for row in rows]


def fetch_conversations(*, open_database) -> list[dict]:
    with closing(open_database()) as connection:
        bridge_rows = connection.execute(
            """SELECT conversation_id, COUNT(*) AS message_count, MAX(created_at) AS latest_at
               FROM messages WHERE conversation_id NOT GLOB 'docs:*' GROUP BY conversation_id"""
        ).fetchall()
        workbench_rows = connection.execute(
            """SELECT conversation_id, COUNT(*) AS message_count, MAX(created_at) AS latest_at
               FROM workbench_messages WHERE conversation_id NOT GLOB 'docs:*' GROUP BY conversation_id"""
        ).fetchall()
    conversations: dict[str, dict] = {}
    for row in [*bridge_rows, *workbench_rows]:
        item = conversations.setdefault(row["conversation_id"], {
            "conversation_id": row["conversation_id"],
            "message_count": 0,
            "latest_at": "",
        })
        item["message_count"] += row["message_count"]
        item["latest_at"] = max(item["latest_at"], row["latest_at"] or "")
    return sorted(conversations.values(), key=lambda item: item["latest_at"], reverse=True)


_MISSING_ASSIGNMENT = '邀请缺少对应任务，未按此回复派发。请查看任务卡。'


def protect_history(db, messages, *, runs=None):
    """Only expose accepted collaboration replies. Leave stored evidence untouched."""
    from workbench.collaboration import correction

    # Only the repair call's placeholder represents the system closeout. An
    # ordinary message or earlier owner reply can contain the very same words.
    completed = {m['id']: m for m in messages
                 if m['sender_id'] == correction.OWNER and m['status'] == 'completed'}
    if completed:
        marks = ','.join('?' for _ in completed)
        for mid, summary in db.execute(f'''
                SELECT a.message_id, l.final_text FROM collab_attempts a
                JOIN collab_operations o USING(job_id)
                JOIN collab_lifecycle l USING(job_id)
                WHERE a.message_id IN ({marks}) AND a.role='owner' AND l.phase='completed'
                  AND o.operation_id=? AND json_extract(o.body,'$.kind')=o.operation_id
                  AND json_extract(o.body,'$.generation')=a.call_id
                  AND json_extract(o.body,'$.status') IN ('rejected','expired')''',
                (*completed, correction.KEY)):
            completed[mid]['content'] = summary

    unresolved = {m['id']: m for m in messages if m['sender_id'] != 'user' and m['status'] != 'completed'}
    if not unresolved:
        return
    # Attempts also cover failures before admission. Older runs predate attempts.
    ids = list(unresolved)
    marks = ','.join('?' for _ in ids)
    known = {row[0] for row in db.execute(
        f'SELECT message_id FROM collab_attempts WHERE message_id IN ({marks})', ids)}
    if runs is None and known != set(ids):
        runs = db.execute(f'''SELECT source_kind,source_message_id FROM execution_runs
                              WHERE source_message_id IN ({marks})''', ids)
    known.update(r['source_message_id'] for r in runs or () if r['source_kind'] == 'collaboration')
    for mid in known.intersection(unresolved):
        message = unresolved[mid]
        if message['status'] == 'pending':
            message['content'] = ''
            continue
        if message['status'] == 'cancelled':
            message['content'] = '协作回复已停止或失效。请核对原运行和已有成果。'
        elif message['content'] not in (_MISSING_ASSIGNMENT, correction.FAILED):
            message['content'] = '协作回复未接收。请核对原运行和已有成果，确认后只补充剩余工作。'
        progress = message.get('execution_progress')
        if progress:
            progress['events'] = [e for e in progress['events'] if e.get('lane') == 'process']


def fetch_messages(conversation_id: str, limit: int, *, open_database) -> list[dict]:
    with closing(open_database()) as connection:
        bridge_rows = connection.execute(
            """SELECT m.id, m.conversation_id, m.sender_id,
                      COALESCE(sender.name, m.sender_id) AS sender_name,
                      m.recipient_id,
                      COALESCE(recipient.name, m.recipient_id) AS recipient_name,
                      m.content, m.created_at, 'completed' AS status, 'bridge' AS source
               FROM messages AS m
               LEFT JOIN agents AS sender ON sender.agent_id = m.sender_id
               LEFT JOIN agents AS recipient ON recipient.agent_id = m.recipient_id
               WHERE m.conversation_id = ?
               ORDER BY m.id DESC LIMIT ?""",
            (conversation_id, limit),
        ).fetchall()
        workbench_rows = connection.execute(
            """SELECT m.id, m.conversation_id, m.sender_id,
                      CASE WHEN m.sender_id = 'user' THEN '你'
                           ELSE COALESCE(sender.name, m.sender_id) END AS sender_name,
                      m.recipient_id,
                      CASE WHEN m.recipient_id = 'user' THEN '你'
                           WHEN m.recipient_id = 'all' THEN '所有 Agent'
                           ELSE COALESCE(recipient.name, m.recipient_id) END AS recipient_name,
                      m.content, m.created_at, m.status, 'workbench' AS source
               FROM workbench_messages AS m
               LEFT JOIN agents AS sender ON sender.agent_id = m.sender_id
               LEFT JOIN agents AS recipient ON recipient.agent_id = m.recipient_id
               WHERE m.conversation_id = ?
               ORDER BY m.id DESC LIMIT ?""",
            (conversation_id, limit),
        ).fetchall()
        # A preview is execution observation, not message content or prompt context.
        previews = {}
        run_ids = {}
        runs = []
        ids = [row['id'] for row in workbench_rows]
        if ids:
            marks = ','.join('?' for _ in ids)
            runs = connection.execute(f'''SELECT r.*,a.original_task_id,a.target_attempt
                FROM execution_runs r LEFT JOIN collab_attempts a ON a.run_id=r.run_id
                WHERE r.source_message_id IN ({marks}) ORDER BY r.rowid''', ids).fetchall()
            for run in runs:
                run_ids[run['source_message_id']] = run['run_id']
                progress = json.loads(run['config_snapshot']).get('r7_progress')
                if progress:
                    if progress.get('format_version') != 2:
                        # Old rows stored Grok cumulative snapshots and other
                        # backends' complete blocks. Normalize only on reading.
                        progress['events'] = [dict(event, lane='legacy',
                            display_mode='replace' if run['agent_id'] == 'grok' else 'append',
                            content_kind='legacy') for event in progress['events']]
                    previews[run['source_message_id']] = dict(
                        run_id=run['run_id'], job_id=run['source_job_id'], call_id=run['source_call_id'],
                        agent_id=run['agent_id'], task_id=run['original_task_id'], attempt=run['target_attempt'],
                        **progress)
        management = {}
        triggered = {}
        if ids:
            for operation in connection.execute(f'SELECT source_message_id,trigger_message_id,result_json FROM execution_recovery_operations WHERE source_message_id IN ({marks}) OR trigger_message_id IN ({marks})', ids + ids):
                management[operation[0]] = json.loads(operation[2])
                triggered[operation[1]] = json.loads(operation[2])
        messages = [dict(row, execution_progress=previews.get(row['id']),
                         management_recovery=management.get(row['id']), recovery_trigger=triggered.get(row['id']),
                         execution_run_id=run_ids.get(row['id'])) for row in workbench_rows]
        protect_history(connection, messages, runs=runs)
    messages.extend(dict(row) for row in bridge_rows)
    messages.sort(key=lambda item: (item["created_at"], item["source"], item["id"]))
    return messages[-limit:]


def get_codex_thread_id(conversation_id: str, *, open_database) -> str | None:
    with closing(open_database()) as connection:
        row = connection.execute(
            "SELECT codex_thread_id FROM workbench_sessions WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()
    return row["codex_thread_id"] if row else None


def save_codex_thread_id(conversation_id: str, thread_id: str, *, SESSION_CONFIGURATION_RESOLVER, connect_workbench) -> None:
    raise RuntimeError('Legacy session writes require the original execution finish transaction')


def get_agent_session_id(conversation_id: str, agent_id: str, *, open_database) -> str | None:
    with closing(open_database()) as connection:
        row = connection.execute(
            """SELECT session_id FROM workbench_agent_sessions
               WHERE conversation_id = ? AND agent_id = ?""",
            (conversation_id, agent_id),
        ).fetchone()
    return row["session_id"] if row else None


def save_agent_session_id(conversation_id: str, agent_id: str, session_id: str, *, SESSION_CONFIGURATION_RESOLVER, connect_workbench) -> None:
    raise RuntimeError('Legacy session writes require the original execution finish transaction')


def update_workbench_message(message_id: int, content: str, status: str, *, COLLAB_CONTEXT, connect_workbench, token, source=None, mode='running_write') -> None:
    validating = getattr(COLLAB_CONTEXT, "validating_entry", False)
    received = status == "completed"
    if validating:
        COLLAB_CONTEXT.entry_reply_received = False
        if received:
            # Use the existing durable state; transport success is tracked
            # separately so an untouched pending row cannot be accepted.
            status = "pending"
    connection = connect_workbench(timeout=10)
    try:
        with connection:
            connection.execute('BEGIN IMMEDIATE')
            if revoked(connection, message_id=message_id):
                raise RecoveryConflict('Closed original message cannot receive a late write')
            current = connection.execute('SELECT status FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
            if current and current[0] != 'pending':
                return False  # A normal cancellation/terminal duplicate cannot be rewritten.
            require_source_authority(connection, message_id, token=token, source=source,
                mode=mode if token else 'admission_failure')
            cursor = connection.execute(
                "UPDATE workbench_messages SET content = ?, status = ?, created_at = ? WHERE id = ?"
                + " AND status='pending'",
                (content, status, utc_now(), message_id),
            )
        if validating:
            COLLAB_CONTEXT.entry_reply_received = received and cursor.rowcount == 1
    finally:
        connection.close()


def stage_collaboration_reply(message_id, job_id, call_id, text, *, connect_workbench, token):
    with closing(connect_workbench()) as db, db:
        db.execute('BEGIN IMMEDIATE')
        require_source_authority(db, message_id, token=token)
        changed = db.execute("""UPDATE workbench_messages SET content=? WHERE id=? AND status='pending'
            AND EXISTS (SELECT 1 FROM execution_runs r WHERE r.source_message_id=workbench_messages.id
                        AND r.source_job_id=? AND r.source_call_id=?)""",
            (text, message_id, job_id, call_id)).rowcount
        if not changed:
            row = db.execute('SELECT status FROM workbench_messages WHERE id=?', (message_id,)).fetchone()
            if not row or row[0] != 'cancelled':
                raise RuntimeError('Collaboration staging association/state mismatch')


def finalize_message(db, *, message_id, job_id, call_id, disposition, reason=''):
    """Participate in the caller's reception transaction; never commit here."""
    if revoked(db, job_id=job_id, message_id=message_id):
        raise RuntimeError('Closed source cannot receive a result')
    if disposition == 'accepted' and message_id is not None:
        terminal_source(db, job_id, call_id, message_id)
    row = db.execute("""SELECT m.status,m.content,r.run_id FROM workbench_messages m
        JOIN execution_runs r ON r.source_message_id=m.id
        JOIN collab_calls c ON c.job_id=r.source_job_id AND c.call_id=r.source_call_id
        WHERE m.id=? AND r.source_job_id=? AND r.source_call_id=?
          AND m.sender_id=c.agent_id""", (message_id,job_id,call_id)).fetchone()
    if not row:
        from workbench.collaboration.attempt_identity import attempt_for_call
        from workbench.execution.admission_retry import fact_for
        attempt = attempt_for_call(db, job_id, call_id)
        fact = fact_for(db, attempt) if attempt else None
        refused = db.execute('SELECT status,conversation_id,sender_id,recipient_id FROM workbench_messages WHERE id=?',
                             (message_id,)).fetchone()
        if (fact is not None and attempt['message_id'] == message_id and refused is not None
                and tuple(refused[1:]) == (attempt['conversation_id'], attempt['agent_id'], 'user')
                and refused[0] in {'failed', 'cancelled'}
                and disposition in {'inspect', 'rejected', 'cancelled', 'duplicate'}):
            return refused[0] if disposition == 'inspect' else None
        raise RuntimeError('Message/call association mismatch')
    if disposition == 'inspect':
        return row[0]
    if disposition == 'duplicate' or row[0] != 'pending':
        return  # Preserve cancellation and every established terminal state.
    if disposition in {'accepted', 'rejected'}:
        db.execute("""UPDATE execution_runs
            SET config_snapshot=json_set(config_snapshot, '$.grok_diagnostic.protocol_validation', ?)
            WHERE run_id=? AND agent_id='grok' AND source_kind='collaboration'
              AND json_extract(config_snapshot, '$.grok_diagnostic.kind')='collaboration'""",
            ('passed' if disposition == 'accepted' else 'failed', row[2]))
    status = {'accepted':'completed', 'rejected':'failed',
              'cancelled':'cancelled', 'superseded':'cancelled'}[disposition]
    # Superseded is an obsolete reply, not a protocol failure; existing cancelled
    # presentation avoids adding a schema/protocol status or leaving pending.
    suffix = ('\n[协作回复未接收] ' + reason if disposition == 'rejected' else
              '\n[回复已失效] ' + reason if disposition == 'superseded' else '')
    prefix = ''
    if disposition == 'accepted' and db.execute(
            "SELECT 1 FROM collab_calls WHERE job_id=? AND call_id=? AND role='final'",
            (job_id, call_id)).fetchone():
        from workbench.collaboration.recovery_closure import summary
        partial = summary(db, job_id)
        prefix = partial + '\n\n' if partial else ''
    content = row[1]
    if disposition == 'rejected':
        from workbench.collaboration import correction
        if reason in {correction.MISSING, correction.FAILED}:
            content = _MISSING_ASSIGNMENT if reason == correction.MISSING else correction.FAILED
            suffix = ''
    db.execute("UPDATE workbench_messages SET content=?,status=? WHERE id=? AND status='pending'",
               (prefix + content + suffix,status,message_id))


def touch_agent_last_seen(agent_id: str, *, connect_workbench) -> None:
    connection = connect_workbench(timeout=10)
    try:
        with connection:
            connection.execute(
                "UPDATE agents SET last_seen = ? WHERE agent_id = ?",
                (utc_now(), agent_id),
            )
    finally:
        connection.close()
