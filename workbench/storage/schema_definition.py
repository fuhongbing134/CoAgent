"""Canonical version-1 DDL from the existing production tables."""
SCHEMA_SQL = """

            CREATE TABLE IF NOT EXISTS agents (
                agent_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                vendor TEXT NOT NULL,
                model TEXT NOT NULL,
                role TEXT NOT NULL,
                registered_at TEXT NOT NULL,
                last_seen TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL,
                sender_id TEXT NOT NULL REFERENCES agents(agent_id),
                recipient_id TEXT NOT NULL REFERENCES agents(agent_id),
                content TEXT NOT NULL,
                created_at TEXT NOT NULL,
                read_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_messages_inbox
                ON messages(recipient_id, conversation_id, id);
            CREATE INDEX IF NOT EXISTS idx_messages_conversation
                ON messages(conversation_id, id);


                CREATE TABLE IF NOT EXISTS workbench_sessions (
                    conversation_id TEXT PRIMARY KEY,
                    codex_thread_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS workbench_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL,
                    sender_id TEXT NOT NULL,
                    recipient_id TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    status TEXT NOT NULL CHECK (status IN ('pending', 'completed', 'failed', 'cancelled'))
                );

                CREATE INDEX IF NOT EXISTS idx_workbench_messages_conversation
                    ON workbench_messages(conversation_id, id);

                CREATE TABLE IF NOT EXISTS workbench_agent_sessions (
                    conversation_id TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (conversation_id, agent_id)
                );

                CREATE TABLE IF NOT EXISTS workbench_conversation_settings (
                    conversation_id TEXT PRIMARY KEY,
                    working_directory TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );


                CREATE TABLE IF NOT EXISTS collab_jobs (
                    job_id TEXT PRIMARY KEY, request TEXT NOT NULL, plan TEXT NOT NULL,
                    stopped INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS collab_batches (
                    job_id TEXT NOT NULL, batch_id TEXT NOT NULL, consumed INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(job_id,batch_id));
                CREATE TABLE IF NOT EXISTS collab_tasks (
                    job_id TEXT NOT NULL, task_id TEXT NOT NULL, agent_id TEXT NOT NULL,
                    instruction TEXT NOT NULL, deps TEXT NOT NULL, batch_id TEXT,
                    state TEXT NOT NULL DEFAULT 'pending', result TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY(job_id,task_id));


                CREATE TABLE IF NOT EXISTS collab_lifecycle (
                    job_id TEXT PRIMARY KEY, phase TEXT NOT NULL DEFAULT 'working',
                    round_limit INTEGER NOT NULL DEFAULT 20, used INTEGER NOT NULL DEFAULT 0,
                    questions TEXT NOT NULL DEFAULT '[]', final_text TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '');
                CREATE TABLE IF NOT EXISTS collab_calls (
                    job_id TEXT NOT NULL, call_id TEXT NOT NULL, agent_id TEXT NOT NULL,
                    role TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'reserved',
                    text TEXT NOT NULL DEFAULT '', payload TEXT,
                    PRIMARY KEY(job_id,call_id));
                CREATE TABLE IF NOT EXISTS collab_authorizations(job_id TEXT PRIMARY KEY,targets TEXT NOT NULL);


                CREATE TABLE IF NOT EXISTS collab_bindings (
                    job_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS collab_operations (
                    job_id TEXT NOT NULL, operation_id TEXT NOT NULL, body TEXT NOT NULL,
                    PRIMARY KEY(job_id,operation_id));
                CREATE TABLE IF NOT EXISTS collab_events (
                    job_id TEXT NOT NULL, operation_id TEXT NOT NULL, kind TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'pending',
                    PRIMARY KEY(job_id,operation_id));
                CREATE TABLE IF NOT EXISTS collab_user_updates (
                    job_id TEXT NOT NULL, operation_id TEXT NOT NULL, content TEXT NOT NULL,
                    PRIMARY KEY(job_id,operation_id));

CREATE TABLE IF NOT EXISTS collaboration_entry_results (
    message_id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL, payload_json TEXT NOT NULL);
"""

# Version 2 adds execution metadata; none of these tables dispatch work.
EXECUTION_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS execution_runs (
    run_id TEXT PRIMARY KEY NOT NULL,
    agent_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
    source_kind TEXT NOT NULL, source_job_id TEXT, source_call_id TEXT, source_message_id INTEGER,
    instance_id TEXT NOT NULL, config_snapshot TEXT NOT NULL,
    workspace_id TEXT, workspace_version INTEGER,
    state TEXT NOT NULL,
    cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK(cancel_requested IN (0,1)),
    exit_confirmed INTEGER NOT NULL DEFAULT 0 CHECK(exit_confirmed IN (0,1))
);
CREATE TABLE IF NOT EXISTS execution_domains (
    agent_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
    owner_run_id TEXT REFERENCES execution_runs(run_id), instance_id TEXT,
    fence INTEGER NOT NULL DEFAULT 0 CHECK(fence >= 0),
    state TEXT NOT NULL DEFAULT 'idle' CHECK(state IN ('idle','reserved','running','quiescing')),
    PRIMARY KEY(agent_id,conversation_id),
    CHECK((state='idle' AND owner_run_id IS NULL AND instance_id IS NULL)
       OR (state!='idle' AND owner_run_id IS NOT NULL AND instance_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS execution_sessions (
    agent_id TEXT NOT NULL, conversation_id TEXT NOT NULL,
    adapter_id TEXT, backend_scope TEXT, config_fingerprint TEXT,
    workspace_id TEXT, workspace_version INTEGER,
    session_id TEXT, generation INTEGER NOT NULL DEFAULT 0 CHECK(generation >= 0),
    owner_run_id TEXT REFERENCES execution_runs(run_id), instance_id TEXT,
    state TEXT NOT NULL DEFAULT 'needs_validation' CHECK(state IN ('needs_validation','ready')),
    legacy_candidates_json TEXT NOT NULL DEFAULT '[]',
    PRIMARY KEY(agent_id,conversation_id), UNIQUE(backend_scope,session_id),
    CHECK(state!='ready' OR (adapter_id IS NOT NULL AND backend_scope IS NOT NULL
        AND config_fingerprint IS NOT NULL AND workspace_id IS NOT NULL
        AND workspace_version IS NOT NULL AND session_id IS NOT NULL AND generation >= 1))
);
"""

# Version 3: attempts identify production dispatch; they do not authorize retries.
ATTEMPT_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS collab_job_identity (
    job_id TEXT PRIMARY KEY NOT NULL,
    semantic_version INTEGER NOT NULL CHECK(semantic_version=1)
);
CREATE TABLE IF NOT EXISTS collab_attempts (
    job_id TEXT NOT NULL, logical_task_key TEXT NOT NULL,
    target_attempt INTEGER NOT NULL CHECK(target_attempt BETWEEN 1 AND 3),
    call_id TEXT NOT NULL, original_task_id TEXT,
    role TEXT NOT NULL CHECK(role IN ('entry','collaborator','owner','final')),
    agent_id TEXT NOT NULL, conversation_id TEXT NOT NULL, instruction TEXT NOT NULL,
    semantic_version INTEGER NOT NULL CHECK(semantic_version=1),
    dispatch_stage TEXT NOT NULL DEFAULT 'reserved'
        CHECK(dispatch_stage IN ('reserved','dispatched','admitted')),
    message_id INTEGER, run_id TEXT,
    PRIMARY KEY(job_id,logical_task_key,target_attempt),
    UNIQUE(job_id,call_id), UNIQUE(message_id), UNIQUE(run_id),
    CHECK((role='collaborator' AND original_task_id IS NOT NULL)
       OR (role!='collaborator' AND original_task_id IS NULL)),
    CHECK((dispatch_stage='reserved' AND message_id IS NULL AND run_id IS NULL)
       OR (dispatch_stage='dispatched' AND message_id IS NOT NULL AND run_id IS NULL)
       OR (dispatch_stage='admitted' AND message_id IS NOT NULL AND run_id IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS collab_attempt_evidence (
    job_id TEXT NOT NULL, logical_task_key TEXT NOT NULL, target_attempt INTEGER NOT NULL,
    stage TEXT NOT NULL, source TEXT NOT NULL, classification TEXT NOT NULL,
    reason TEXT NOT NULL, created_at TEXT NOT NULL, details_json TEXT NOT NULL,
    PRIMARY KEY(job_id,logical_task_key,target_attempt,stage)
);
"""


# Version 4: production A4 authorization deadlines. Unlike isolated_deadline,
# these rows are part of the real job transaction and use the production lock.
# Plan B: issued_ms is the server's authoritative publication timestamp;
# deadline_ms = issued_ms + configured_wait_seconds * 1000. issued_upper_ms is post-commit
# diagnostic evidence and must NEVER extend or renew a waiting deadline.
DEADLINE_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS collab_deadline_questions (
    job_id TEXT NOT NULL, generation TEXT NOT NULL, conversation_id TEXT NOT NULL,
    question_json TEXT NOT NULL, issued_ms INTEGER NOT NULL,
    issued_upper_ms INTEGER,
    clock_untrusted INTEGER NOT NULL DEFAULT 0 CHECK(clock_untrusted IN (0,1)),
    deadline_ms INTEGER NOT NULL, decision TEXT NOT NULL DEFAULT 'pending'
        CHECK(decision IN ('pending','answered','expired','stopped')),
    PRIMARY KEY(job_id,generation)
);
CREATE INDEX IF NOT EXISTS idx_collab_deadline_pending
    ON collab_deadline_questions(decision,deadline_ms);
CREATE TABLE IF NOT EXISTS collab_deadline_receipts (
    job_id TEXT NOT NULL, operation_id TEXT NOT NULL, generation TEXT NOT NULL,
    answer TEXT NOT NULL, lower_ms INTEGER NOT NULL, upper_ms INTEGER,
    timing TEXT NOT NULL DEFAULT 'unproven'
        CHECK(timing IN ('unproven','on_time','late')),
    PRIMARY KEY(job_id,operation_id)
);
CREATE TABLE IF NOT EXISTS collab_deadline_final (
    job_id TEXT PRIMARY KEY, generation TEXT NOT NULL,
    decided_ms INTEGER NOT NULL, snapshot_json TEXT NOT NULL
);
"""

# Version 5: management revocation is independent of physical exit evidence.
RECOVERY_SCHEMA_SQL = """
CREATE TABLE execution_recovery_operations (
    operation_id TEXT PRIMARY KEY NOT NULL,
    target_run_id TEXT NOT NULL UNIQUE REFERENCES execution_runs(run_id),
    trigger_message_id INTEGER NOT NULL,
    source_message_id INTEGER, source_job_id TEXT, source_call_id TEXT,
    instance_id TEXT NOT NULL, fence INTEGER NOT NULL,
    version INTEGER NOT NULL CHECK(version=1),
    before_json TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX idx_recovery_job ON execution_recovery_operations(source_job_id);
CREATE INDEX idx_recovery_message ON execution_recovery_operations(source_message_id);
CREATE INDEX idx_recovery_trigger ON execution_recovery_operations(trigger_message_id);
CREATE TABLE execution_session_quarantine (
    operation_id TEXT NOT NULL REFERENCES execution_recovery_operations(operation_id),
    adapter_id TEXT NOT NULL, scope_kind TEXT NOT NULL CHECK(scope_kind IN ('exact','unknown')),
    scope_key TEXT NOT NULL, session_id TEXT NOT NULL CHECK(length(session_id)>0),
    source_json TEXT NOT NULL,
    PRIMARY KEY(operation_id,adapter_id,scope_kind,scope_key,session_id)
);
CREATE INDEX idx_session_quarantine_identity ON execution_session_quarantine(adapter_id,session_id);
ALTER TABLE execution_domains ADD COLUMN fresh_required INTEGER NOT NULL DEFAULT 0 CHECK(fresh_required IN (0,1));
ALTER TABLE execution_domains ADD COLUMN recovery_operation_id TEXT REFERENCES execution_recovery_operations(operation_id);
"""
