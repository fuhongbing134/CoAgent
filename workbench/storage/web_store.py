"""SQLite access for the Web workbench."""

import os
import json
import sqlite3
from collections import Counter
from contextlib import closing
from datetime import datetime
from datetime import timezone
from pathlib import Path

from workbench.execution.execution_tracking import invalidate_sessions
from workbench.execution.migration_barrier import MigrationBarrier
from workbench.storage import send_facts, shared_rooms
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
        settings = shared_rooms.summaries(connection)
    conversations: dict[str, dict] = {}
    for row in [*bridge_rows, *workbench_rows]:
        item = conversations.setdefault(row["conversation_id"], {
            "conversation_id": row["conversation_id"],
            "message_count": 0,
            "latest_at": "",
            **settings.get(row["conversation_id"], {}),
        })
        item["message_count"] += row["message_count"]
        item["latest_at"] = max(item["latest_at"], row["latest_at"] or "")
    return sorted(conversations.values(), key=lambda item: item["latest_at"], reverse=True)


_MISSING_ASSIGNMENT = '邀请缺少对应任务，未按此回复派发。请查看任务卡。'


_UNCONFIRMED_REPLY = '协作回复未接收。请核对原运行和已有成果，确认后只补充剩余工作。'


def _guard_mislabelled_refusals(db, messages, runs):
    """A completed/user label alone must not make a rejected owner notice public."""
    from workbench.collaboration import correction

    skipped = {m['id']: m for m in messages if m['status'] == 'completed' or m['sender_id'] == 'user'}
    if runs is not None:
        eligible = {r['source_message_id'] for r in runs if r['source_kind'] == 'collaboration'}
        skipped = {mid: m for mid, m in skipped.items() if mid in eligible}
    if not skipped:
        return
    # Require both independent message links. A misbound attempt must never
    # rewrite a genuine user message or a different completed owner reply.
    marks = ','.join('?' for _ in skipped)
    for (mid,) in db.execute(f"""
            SELECT a.message_id FROM collab_attempts a
            JOIN collab_calls c USING(job_id,call_id)
            JOIN collab_attempt_evidence e USING(job_id,logical_task_key,target_attempt)
            JOIN execution_runs r ON r.run_id=a.run_id AND r.source_message_id=a.message_id
            WHERE a.message_id IN ({marks}) AND a.role='owner' AND c.state='failed'
              AND r.source_kind='collaboration' AND r.source_job_id=a.job_id AND r.source_call_id=a.call_id
              AND e.stage='protocol' AND e.reason=?""", (*skipped, correction.REPLACEMENT_BLOCKED)):
        skipped[mid]['content'] = _UNCONFIRMED_REPLY
        skipped[mid].pop('execution_progress', None)


def protect_history(db, messages, *, runs=None):
    """Only expose accepted collaboration replies. Leave stored evidence untouched."""
    from workbench.collaboration import correction, project_specs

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
    managed = project_specs.public_messages(db, messages)
    _guard_mislabelled_refusals(db, messages, runs)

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
    # Only the receiver's recorded rejection can establish this diagnosis.
    # A failed transport can return arbitrary text, including a copy of the notice.
    notices = {}
    file_checks = {}
    load_failures = set()
    replacements = {}
    for job, mid, role, stage, source, classification, reason in db.execute(f"""
        WITH receipts AS (
            SELECT a.job_id,a.message_id,a.role,e.source,e.classification,e.reason,
                   CASE WHEN a.role='owner' AND e.stage='protocol' AND (e.reason=? OR l.reason=?)
                        THEN 'replacement'
                        WHEN e.stage='files' AND e.source='collaboration_lifecycle'
                             AND e.classification='files_failed' AND e.reason=? THEN 'worker_files'
                        WHEN e.stage IN ('files','receipt_check') THEN 'file_check'
                        ELSE e.stage END AS kind
            FROM collab_attempts a JOIN collab_attempt_evidence e USING(job_id,logical_task_key,target_attempt)
            LEFT JOIN collab_lifecycle l USING(job_id)
            WHERE a.message_id IN ({marks}) AND (
                e.stage IN ('protocol','files','transport','authority','review','spec_load') OR
                (a.role='collaborator' AND e.stage='receipt_check'
                 AND e.source='managed.v1' AND e.classification='file_evidence')))
        SELECT job_id,message_id,role,kind,
               CASE WHEN kind NOT IN ('spec_load','replacement','file_check') THEN source END,
               CASE WHEN kind NOT IN ('spec_load','replacement','file_check') THEN classification END,
               CASE WHEN kind NOT IN ('spec_load','replacement','file_check') THEN reason END
        FROM receipts""", (correction.REPLACEMENT_BLOCKED, correction.REPLACEMENT_BLOCKED,
                           correction.WORKER_FILES, *ids)):
        if stage == 'replacement':
            replacements[mid] = job
        elif mid in managed and stage == 'spec_load':
            load_failures.add(mid)
        elif (stage == 'authority' and classification == 'authority_failed'
                and source == ('entry_dispatch' if role == 'entry' else 'collaboration_lifecycle')
                and reason == correction.AUTHORITY_CHANGED.get(role)):
            notices[mid] = reason
        elif (role == 'entry' and source == 'entry_dispatch' and stage == 'protocol'
                and classification == 'protocol incompatible' and reason in (correction.ENTRY_BLOCK, correction.RULES_FAILED)):
            notices[mid] = reason
        elif (mid in managed and role == 'collaborator' and stage == 'review'
                and source == 'review_results' and classification in ('declined', 'expired')):
            from workbench.collaboration import review_results
            notices[mid] = review_results.DECLINED if classification == 'declined' else review_results.UNCONFIRMED
            unresolved[mid].pop('execution_progress', None)
        elif mid in managed and stage == 'transport' and (
                (role == 'entry' and source == 'entry_dispatch' and classification == 'failed')
                or (source == 'collaboration_lifecycle' and classification == 'transport_failed')):
            notices.setdefault(mid, correction.CALL_FAILED)
        elif role == 'collaborator' and stage in ('worker_files', 'file_check'):
            file_checks[mid] = job
            if stage == 'worker_files':
                notices[mid] = correction.WORKER_FILES
        elif (source == 'collaboration_lifecycle' and stage == 'protocol'
              and classification == 'protocol_failed' and reason in correction.PROTOCOL_NOTICES.get(role, ())):
            notices[mid] = reason
    for mid in known.intersection(unresolved):
        message = unresolved[mid]
        if message['status'] == 'pending':
            message['content'] = ''
            continue
        if mid in replacements and message['status'] == 'failed':
            if correction.replacement_matches(db, replacements[mid], mid):
                notices[mid] = correction.REPLACEMENT_BLOCKED
            else:
                notices.pop(mid, None)
        elif mid in load_failures and message['status'] == 'failed' and notices.get(mid) in (None, correction.CALL_FAILED):
            hint = project_specs.load_notice(db, mid, message['sender_id'])
            if hint:
                notices[mid] = hint + '如需继续，请另发请求，只补未完成的工作。'
        elif (mid in file_checks and message['status'] == 'failed'
              and notices.get(mid) in (None, correction.WORKER_FILES)):
            # A missing stage can require verification, never a definite denial.
            from workbench.collaboration import task_files
            hint = task_files.failure_notice(db, file_checks[mid], mid, message['sender_id'])
            if hint:
                notices[mid] = hint
        if message['status'] == 'cancelled':
            message['content'] = '协作回复已停止或失效。请核对原运行和已有成果。'
        elif mid in notices:
            message['content'] = notices[mid]
        elif message['content'] not in (_MISSING_ASSIGNMENT, correction.FAILED):
            message['content'] = _UNCONFIRMED_REPLY
        progress = message.get('execution_progress')
        if progress:
            progress['events'] = [e for e in progress['events'] if e.get('lane') == 'process']


_CANCELLED_FILES_UNKNOWN = '文件操作结果待核对。请先检查原文件，勿重复发送。'


def _verified_file_counts(run, snapshot, status):
    """Only trust final host observations. A successful answer by itself proves no edits."""
    from workbench.execution.execution_tracking import has_resume_timing

    activity = snapshot.get('member_tool_activity')
    identity = snapshot.get('execution_identity')
    if (run['state'] != status or run['exit_confirmed'] != 1
            or (status != 'cancelled' and run['cancel_requested'])
            or not isinstance(identity, dict) or identity.get('exit_evidence') != 'confirmed'
            or identity.get('outcome') != status
            or not has_resume_timing(snapshot)
            or not isinstance(activity, dict)
            or type(activity.get('version')) is not int or activity['version'] != 1):
        return None
    mode = snapshot.get('member_files_mode')
    if (mode not in ('none', 'read', 'write')
            or ('permission_mode' in snapshot and snapshot['permission_mode'] != 'member_' + mode)):
        return None
    if mode == 'none' and activity == {'version': 1, 'state': 'disabled'}:
        return {}
    if (mode == 'none' or activity.get('state') != 'complete'
            or set(activity) != {'version', 'state', 'calls', 'requests', 'results'}):
        return None
    calls = activity.get('calls')
    requests, results = activity.get('requests'), activity.get('results')
    if (type(calls) is not int or not isinstance(requests, dict) or not isinstance(results, dict)
            or set(requests) != {'read_file', 'create_file', 'edit_file', 'invalid'}
            or set(results) != {'read', 'created', 'edited', 'unchanged', 'refused'}
            or any(type(n) is not int or n < 0 for n in (*requests.values(), *results.values()))
            or sum(requests.values()) != calls or sum(results.values()) != calls
            or results['read'] > requests['read_file'] or results['created'] > requests['create_file']
            # Each edit, even an unchanged result, consumes one previous read.
            or results['edited'] + results['unchanged'] > min(requests['edit_file'], results['read'])
            or (mode == 'read' and (results['created'] or results['edited'] or results['unchanged']))):
        return None
    return results


def _file_notice(message, run, snapshot, ambiguous):
    status = message['status']
    if (status not in ('completed', 'failed', 'cancelled')
            or message['recipient_id'] != 'user' or message['sender_id'] == 'user'
            or run['source_kind'] != 'workbench' or run['source_job_id'] is not None
            or run['source_call_id'] is not None or run['target_attempt'] is not None
            or run['collab_message'] is not None or snapshot.get('member_role') != 'ordinary'
            or run['agent_id'] != message['sender_id'] or run['conversation_id'] != message['conversation_id']):
        return None
    cancelled = status == 'cancelled'
    if cancelled and snapshot.get('member_files_mode') not in ('read', 'write'):
        return None
    counts = None if ambiguous else _verified_file_counts(run, snapshot, status)
    if counts is None:
        return _CANCELLED_FILES_UNKNOWN if cancelled else '文件操作待核对，请检查原文件'
    if not counts:
        return '未启用文件工具'
    labels = {'read': '已读取', 'created': '已创建', 'edited': '已修改',
              'unchanged': '内容相同，未写入', 'refused': '拒绝操作'}
    summary = '、'.join(f'{label} {counts[key]} 次' for key, label in labels.items() if counts[key])
    if not summary:
        return '' if cancelled else '未调用文件工具'
    if not cancelled:
        if not (counts['created'] or counts['edited'] or counts['unchanged']):
            summary += '，未记录写入。如需确认修改，请先检查原文件'
        elif counts['refused']:
            summary += '。请先核对相关文件，避免重复操作'
        return summary
    if counts['created'] or counts['edited']:
        summary += '。实际改动未自动回退，请先核对原文件，勿重复发送'
    return '工作台文件核对　' + summary + '。'


def message_run_views(connection, messages, *, uncertain=None):
    """Read ordinary receipts for both paged history and a single notification target."""
    indexed = {m['id']: m for m in messages}
    marks = ','.join('?' for _ in indexed)
    rows = connection.execute(f"""SELECT r.run_id,r.agent_id,r.source_kind,r.source_job_id,
            r.source_call_id,r.source_message_id,r.conversation_id,r.state,r.exit_confirmed,r.cancel_requested,
            CAST(r.config_snapshot AS BLOB) AS config_snapshot,a.original_task_id,a.target_attempt,
            linked.message_id AS collab_message
        FROM execution_runs r LEFT JOIN collab_attempts a ON a.run_id=r.run_id
        LEFT JOIN collab_attempts linked ON linked.message_id=r.source_message_id
        WHERE r.source_message_id IN ({marks}) ORDER BY r.rowid""", list(indexed)).fetchall()
    claims = Counter(r['source_message_id'] for r in rows)
    for run in rows:
        mid = run['source_message_id']
        ambiguous = claims[mid] != 1

        def fields(pairs):
            # The last occurrence still drives legacy previews, never a verified count.
            nonlocal ambiguous
            values = dict(pairs)
            if len(values) != len(pairs):
                ambiguous = True
            return values

        try:
            snapshot = json.loads(run['config_snapshot'].decode('utf-8'), object_pairs_hook=fields)
        except (ValueError, RecursionError):
            snapshot = None
        if not isinstance(snapshot, dict):
            snapshot = {}
        if ambiguous and uncertain is not None:
            uncertain.add(mid)
        notice = _file_notice(indexed[mid], run, snapshot, ambiguous)
        yield run, snapshot, notice


def _display_event(event):
    """Match messageSnapshot after legacy conversion. Invalid previews are optional."""
    return (type(event.get('seq')) is int and abs(event['seq']) < 2**53
            and isinstance(event.get('text'), str)
            and event.get('lane') in (None, 'process', 'answer_preview', 'legacy')
            and event.get('display_mode') in (None, 'append', 'replace'))


def _stop_outcome(connection, message, candidates):
    from workbench.execution.stop_scope import domain_released
    if len(candidates) != 1:
        return 'unconfirmed'
    run, snapshot = candidates[0]
    evidence = snapshot.get('execution_identity')
    if (not isinstance(evidence, dict)
            or (run['conversation_id'], run['agent_id']) != (message['conversation_id'], message['sender_id'])):
        return 'unconfirmed'
    if run['source_kind'] == 'collaboration':
        from workbench.collaboration.stop_impact import stopped_reply_released
        if not stopped_reply_released(connection, run, evidence):
            return 'unconfirmed'
    elif (run['source_kind'] != 'workbench' or run['source_job_id'] is not None
          or run['source_call_id'] is not None or run['collab_message'] is not None
          or run['state'] != 'cancelled' or run['cancel_requested'] != 1
          or evidence.get('outcome') != 'cancelled'
          or not domain_released(connection, run, evidence.get('fence'))):
        return 'unconfirmed'
    if evidence.get('exit_evidence') == 'confirmed' and run['exit_confirmed'] == 1:
        return 'released'
    if evidence.get('exit_evidence') == 'not_started' and run['exit_confirmed'] == 0:
        return 'before_start'
    return 'unconfirmed'


def fetch_messages(conversation_id: str, limit: int, *, open_database, stop_ids=None, reader=None) -> list[dict]:
    # None is the original bounded reader. An empty set is a verified stop
    # view without a live registration and can still show a recent decision.
    pinned = set() if stop_ids is None else set(stop_ids)
    with (reader.snapshot() if reader else closing(open_database())) as connection:
        if not connection.in_transaction:
            connection.execute('BEGIN')
        if stop_ids is not None:
            # The stop updates created_at, never the original ID. Rank decisions
            # separately from the ID-based chat page, even after unregistration.
            pinned.update(row[0] for row in connection.execute("""
                SELECT id FROM workbench_messages WHERE conversation_id=? AND status='cancelled'
                ORDER BY created_at DESC, id DESC LIMIT 20""", (conversation_id,)))
            pinned.update(row[0] for row in connection.execute("""
                SELECT source_message_id FROM execution_runs WHERE conversation_id=?
                AND cancel_requested=1 AND state IN ('pending','running','quiescing')
                AND source_message_id IS NOT NULL""", (conversation_id,)))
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
        active = ','.join('?' for _ in pinned) or 'NULL'
        workbench_rows = connection.execute(
            f"""SELECT m.id, m.conversation_id, m.sender_id,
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
               WHERE m.conversation_id = ? AND
                 (m.id IN (SELECT id FROM workbench_messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?)
                  OR (m.id IN ({active}) AND m.status IN ('pending','cancelled')))
               ORDER BY m.id DESC""",
            (conversation_id, conversation_id, limit, *pinned),
        ).fetchall()
        # A preview is execution observation, not message content or prompt context.
        previews = {}
        run_ids = {}
        file_notices = {}
        stopped = {m['id'] for m in workbench_rows
                   if stop_ids is not None and m['status'] == 'cancelled'}
        cancelled, uncertain = {}, set()
        runs = []
        ids = [row['id'] for row in workbench_rows]
        if ids:
            marks = ','.join('?' for _ in ids)
            for run, snapshot, notice in message_run_views(connection, workbench_rows, uncertain=uncertain):
                runs.append(run)
                mid = run['source_message_id']
                if mid in stopped:
                    cancelled.setdefault(mid, []).append((run, snapshot))
                if notice:
                    file_notices[mid] = notice
                run_ids[mid] = run['run_id']
                progress = snapshot.get('r7_progress')
                if (isinstance(progress, dict) and isinstance(progress.get('events'), list)
                        and all(isinstance(event, dict) for event in progress['events'])):
                    if progress.get('format_version') != 2:
                        # Old rows stored Grok cumulative snapshots and other
                        # backends' complete blocks. Normalize only on reading.
                        progress['events'] = [dict(event, lane='legacy',
                            display_mode='replace' if run['agent_id'] == 'grok' else 'append',
                            content_kind='legacy') for event in progress['events']]
                    if not all(_display_event(event) for event in progress['events']):
                        continue
                    # Check the entire optional object, including nested metadata,
                    # against the UTF-8 JSON boundary before sending the room.
                    try:
                        json.dumps(progress, ensure_ascii=False, allow_nan=False).encode('utf-8')
                    except (ValueError, RecursionError):
                        continue
                    previews[mid] = dict(progress, run_id=run['run_id'], job_id=run['source_job_id'],
                        call_id=run['source_call_id'], agent_id=run['agent_id'],
                        task_id=run['original_task_id'], attempt=run['target_attempt'])
        management = {}
        triggered = {}
        if ids:
            for operation in connection.execute(f'SELECT source_message_id,trigger_message_id,result_json FROM execution_recovery_operations WHERE source_message_id IN ({marks}) OR trigger_message_id IN ({marks})', ids + ids):
                management[operation[0]] = json.loads(operation[2])
                triggered[operation[1]] = json.loads(operation[2])
        messages = [dict(row, execution_progress=previews.get(row['id']),
                         management_recovery=management.get(row['id']), recovery_trigger=triggered.get(row['id']),
                         execution_run_id=run_ids.get(row['id'])) for row in workbench_rows]
        # Display only. Never reopen a terminal message or add receipts to the next prompt.
        for message in messages:
            if message['id'] in stopped and message['id'] in run_ids:
                message['stop_outcome'] = ('unconfirmed' if message['id'] in uncertain else
                                           _stop_outcome(connection, message, cancelled.get(message['id'], ())))
            if notice := file_notices.get(message['id']):
                if message['status'] == 'cancelled':
                    message['content'] += '\n\n' + notice
                else:
                    message['file_observation'] = notice
        protect_history(connection, messages, runs=runs)
        send_facts.annotate(connection, messages, conversation_id, reader)
    # Keep the normal page intact. An old stop with a new timestamp must not
    # displace an ordinary row when the two sources are merged by display time.
    extra = messages[limit:]
    page = messages[:limit] + [dict(row) for row in bridge_rows]

    def order(item):
        return item["created_at"], item["source"], item["id"]

    page.sort(key=order)
    extra.extend(m for m in page[:-limit] if m['source'] == 'workbench'
                 and m['status'] in ('pending','cancelled') and m['id'] in pinned)
    return sorted(extra + page[-limit:], key=order) if extra else page[-limit:]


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
            producer = require_source_authority(connection, message_id, token=token, source=source,
                mode=mode if token else 'admission_failure')
            # Stop records the run intent before it closes the message. During
            # that gap neither a late reply nor a failure may win the pending row.
            if producer is not None and producer['source_kind'] == 'workbench' and producer['cancel_requested']:
                return False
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
        if (reason in {correction.MISSING, correction.FAILED, correction.WORKER_FILES}
                or reason in correction.AUTHORITY_CHANGED.values()
                or any(reason in values for values in correction.PROTOCOL_NOTICES.values())):
            content = _MISSING_ASSIGNMENT if reason == correction.MISSING else reason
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
