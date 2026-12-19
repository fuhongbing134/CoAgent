"""Non-executable B1 history in the local delivery journal, never in chat."""
from contextlib import closing, contextmanager
from pathlib import Path
import json
import re
import sqlite3
import time

from workbench.collaboration.attempt_identity import database_identity
from workbench.delivery.journal import _check_path, _fingerprint
from workbench.delivery.reader import BRANCH, SHA, Unavailable, require
from workbench.execution.service_instance import ServiceInstanceLock

KEYS = ('account_id', 'repo_id', 'visibility', 'branch', 'head', 'number', 'source', 'base', 'candidate', 'tree')
TERMINAL = ('done', 'unknown', 'stopped')


def lease(journal):
    """Take under the journal lock. No automatic resumption after a crash."""
    path = journal.directory / ('watch-' + journal.repo)
    _check_path(path)
    _check_path(path.with_name(path.name + '.service.lock'))
    try:
        return ServiceInstanceLock(path).__enter__()
    except (OSError, RuntimeError):
        raise Unavailable('busy') from None


@contextmanager
def _database(journal):
    for attempt in range(4):
        manager = journal.acquire()
        try:
            db = manager.__enter__()
            break
        except Unavailable as exc:
            if str(exc) != 'busy' or attempt == 3:
                raise
            time.sleep(0.1)
    try:
        yield db
    finally:
        manager.__exit__(None, None, None)


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS delivery_watch(
        task TEXT PRIMARY KEY, binding TEXT NOT NULL, room TEXT NOT NULL, evidence TEXT NOT NULL)""")


def pending_run(journal, db):
    # This applies to other hosts even when the B1 flag is off. Reads must
    # not create tables in the journals of ordinary manual-only installations.
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='delivery_watch_runs'").fetchone():
        return db.execute("""SELECT * FROM delivery_watch_runs
            WHERE repo=? OR project=? LIMIT 1""", (journal.repo, journal.project)).fetchone()
    return None


def retain_unknown(journal, task, service):
    with _database(journal) as db:
        if not pending_run(journal, db):
            _insert_run(db, journal, task, service.identity, service.instance, '')


def bind_run(journal, task, identity, instance, run_id):
    """Persist a fence before the model process can start, independent of chat."""
    with _database(journal) as db:
        _insert_run(db, journal, task, identity, instance, run_id)


def _insert_run(db, journal, task, identity, instance, run_id):
    with db:
        db.execute("""CREATE TABLE IF NOT EXISTS delivery_watch_runs(
            repo TEXT PRIMARY KEY, project TEXT UNIQUE, binding TEXT NOT NULL, task TEXT NOT NULL,
            origin TEXT NOT NULL, instance TEXT NOT NULL, run TEXT NOT NULL, room TEXT NOT NULL)""")
        db.execute("INSERT INTO delivery_watch_runs VALUES (?,?,?,?,?,?,?,?)",
                   (journal.repo, journal.project, journal.binding, task.id, _fingerprint(identity),
                    instance, run_id, _fingerprint(task.room)))


def _clear_run(journal, db, task_id, run_id, *, reconciled=False):
    with db:
        if reconciled:
            record = db.execute('SELECT evidence FROM delivery_watch WHERE task=? AND binding=?',
                                (task_id, journal.binding)).fetchone()
            require(record, 'storage')
            item = json.loads(record['evidence'])
            item.update(phase='stopped', exit_checked=True)
            db.execute('UPDATE delivery_watch SET evidence=? WHERE task=? AND binding=?',
                       (json.dumps(item, allow_nan=False), task_id, journal.binding))
        changed = db.execute("""DELETE FROM delivery_watch_runs
            WHERE repo=? AND project=? AND binding=? AND task=? AND run=?""",
            (journal.repo, journal.project, journal.binding, task_id, run_id))
        require(changed.rowcount == 1, 'storage')


def release_run(journal, task, run_id):
    with _database(journal) as db:
        _clear_run(journal, db, task.id, run_id)


EXIT_CHECKED = '已核实原模型运行已结束或未启动。没有恢复任务或重新执行操作。'


def reconcile_run(journal, db, row, database, identity):
    """After interruption, only the original host DB can prove an exit."""
    require(row['binding'] == journal.binding and row['origin'] == _fingerprint(identity), 'binding')
    require(re.fullmatch('[0-9a-f]{32}', row['run']), 'exit_unknown')
    lock = lease(journal)
    try:
        uri = Path(database).resolve(strict=True).as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=1)) as source:
            source.execute('PRAGMA trusted_schema = OFF')
            require(database_identity(source) == identity, 'binding')
            run = source.execute("""SELECT conversation_id,state,exit_confirmed,config_snapshot
                FROM execution_runs WHERE run_id=? AND instance_id=? AND source_kind='workbench'""",
                (row['run'], row['instance'])).fetchone()
            require(run and _fingerprint(run[0]) == row['room']
                    and run[1] in ('completed', 'failed', 'cancelled'), 'exit_unknown')
            snapshot = json.loads(run[3])
            evidence = snapshot['execution_identity']['exit_evidence']
            require(snapshot['delivery_b1'] is True and
                    ((run[2] == 1 and evidence == 'confirmed') or
                     (run[2] == 0 and evidence == 'not_started' and run[1] != 'completed')), 'exit_unknown')
        _clear_run(journal, db, row['task'], row['run'], reconciled=True)
        return dict(status='observed', message=EXIT_CHECKED)
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        raise Unavailable('exit_unknown') from None
    finally:
        lock.__exit__(None, None, None)


def operation_note(db, binding, op):
    row = db.execute('SELECT verified,result FROM operations WHERE id=? AND binding=?', (op, binding)).fetchone()
    if row and row['verified'] is not None:
        return 'stopped', row['result']
    return 'unknown', f'操作 #{op} 结果待核对，请在交付面板核对原操作，勿重复执行。'


def pending_note(journal, op):
    with _database(journal) as db:
        return operation_note(db, journal.binding, op)


def save(journal, task, db=None):
    if db is None:
        with _database(journal) as database:
            return save(journal, task, database)
    _ensure(db)
    data = dict(pin={key: task.pin[key] for key in KEYS}, rounds=task.rounds, phase=task.phase,
                scope=task.scope, deadline=task.deadline, operations=task.operations, reviews=task.reviews,
                revision=task.revision, run_id=task.pin.get('run_id'), unresolved=task.unresolved)
    encoded = json.dumps(data, ensure_ascii=True, allow_nan=False)
    require(len(encoded) <= 4096, 'storage')
    with db:
        db.execute("""INSERT INTO delivery_watch VALUES (?,?,?,?) ON CONFLICT(task) DO UPDATE
                   SET evidence=excluded.evidence""", (task.id, journal.binding, _fingerprint(task.room), encoded))


def last(journal, room):
    with _database(journal) as db:
        _ensure(db)
        row = db.execute("""SELECT task,evidence FROM delivery_watch WHERE binding=? AND room=?
                          ORDER BY rowid DESC LIMIT 1""", (journal.binding, _fingerprint(room))).fetchone()
        if not row:
            return None
        lock = lease(journal)
        lock.__exit__(None, None, None)
        try:
            item = json.loads(row['evidence'])
            unresolved = item.get('unresolved')
            require(unresolved is None or type(unresolved) is int and unresolved > 0, 'storage')
            phase = item['phase'] if item['phase'] in TERMINAL else 'stopped'
            note = EXIT_CHECKED if item.get('exit_checked') is True else ''
            if unresolved:
                require(unresolved == item['operations'][-1], 'storage')
                phase, note = operation_note(db, journal.binding, unresolved)
            run = pending_run(journal, db)
            if run and run['task'] == row['task']:
                phase, note = 'unknown', '模型退出未确认，请在原工作台核对结果。'
        except (ValueError, TypeError, AttributeError, IndexError, KeyError):
            raise Unavailable('storage') from None
    try:
        task_id = row['task']
        pin = item['pin']
        require(re.fullmatch('[0-9a-f]{32}', task_id) and set(pin) == set(KEYS)
                and re.fullmatch(BRANCH, pin['branch']) and pin['visibility'] in ('public', 'private', 'internal')
                and all(type(pin[k]) is int and pin[k] > 0 for k in ('number', 'repo_id', 'account_id'))
                and all(re.fullmatch(SHA, pin[k]) for k in ('head', 'source', 'base'))
                and all(pin[k] is None or re.fullmatch(SHA, pin[k]) for k in ('tree', 'candidate'))
                and all(type(item[k]) is int and item[k] >= 0 for k in ('rounds', 'deadline', 'revision'))
                and all(type(op) is int and op > 0 for op in item['operations']), 'storage')
        ops = '、'.join('#' + str(i) for i in item['operations'])
        status = dict(task_id=task_id, revision=item['revision'], number=pin['number'], paths=[],
                      rounds=item['rounds'], deadline=item['deadline'], phase=phase, notice=False,
                      message='仅显示上次处理记录。旧授权已失效，没有自动续跑。请核对原 PR 和本地操作。'
                              + ('操作 ' + ops + '。' if ops else '') + note)
        return pin, status
    except (TypeError, ValueError, KeyError):
        raise Unavailable('storage') from None
