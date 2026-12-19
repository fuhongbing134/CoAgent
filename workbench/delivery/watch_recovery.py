"""Record write-back intent and inspect its outcome without reapplying anything."""
from contextlib import ExitStack
from hashlib import sha256
import json
import os
import re

from . import local_txn, repair_files
from .local_guard import Git, regular
from .reader import Unavailable, require


def _file_key(path, identity):
    # Reject even a byte-identical replacement before reading its contents.
    device, inode = identity
    return sha256(f'{device}:{inode}\0{path}'.encode()).hexdigest()


def _evidence(snapshot, edits):
    files = {}
    for path, text in edits.items():
        source = snapshot.sources[path]
        before = repair_files._encode(snapshot.files[path], source.checkout_eol)
        after = repair_files._encode(text, source.checkout_eol)
        files[sha256(path.encode()).hexdigest()] = [
            _file_key(path, source.identity), sha256(before).hexdigest(), sha256(after).hexdigest()]
    return dict(branch=snapshot.branch, head=snapshot.head, files=files)


def _finish(journal, db, op, message, status):
    try:
        journal.finish(db, op, f'操作 #{op} · ' + message, status=status)
    except Exception:
        raise Unavailable('pending') from None


def install(journal, db, target, current, snapshot, edits, *, started=None):
    """Called under the delivery journal lock, with previously authorized edits."""
    require(target == snapshot.target, 'root')
    require(type(edits) is dict and edits and edits.keys() <= set(snapshot.eligible)
            and all(isinstance(text, str) for text in edits.values()), 'selection')
    edits = edits.copy()
    evidence = _evidence(snapshot, edits)
    require(current(), 'expired')
    op = journal.start(db, 'apply', evidence)
    if started:
        # Save the operation number before any byte can reach the working tree.
        started(op)
    try:
        repair_files.apply_files(target, current, snapshot, edits)
    except repair_files.WriteInterrupted:
        # The caller can still report the known written, unattempted and uncertain files.
        raise
    except Unavailable as exc:
        # apply_files wraps every failure from the first write onward in WriteInterrupted.
        if str(exc) in ('exit_unknown', 'unknown', 'pending'):
            raise Unavailable('pending') from None
        _finish(journal, db, op, '写回前检查未完成，本次没有写回文件。', 'denied')
        raise
    except Exception:
        raise Unavailable('pending') from None
    _finish(journal, db, op, f'已核实写回 {len(edits)} 个文件，未提交。', 'verified')
    return op


def _observe(git, stack, evidence):
    branch, head = git.head()
    require((branch, head) == (evidence['branch'], evidence['head']), 'pending')
    for path in (git.meta / 'HEAD', git.meta / 'refs/heads' / branch):
        local_txn.protect(stack, path)
    files = evidence['files']
    require(type(files) is dict and 0 < len(files) <= 8, 'pending')
    # The only source of filenames is this exact, locally checked commit.
    # Do not use status: an untouched file (or an EOL-only edit) can be absent.
    selected = {}
    for path in repair_files._entry_table(git, head):
        key = sha256(path.encode()).hexdigest()
        if key in files:
            selected[key] = path
    changed = 0
    for key, record in files.items():
        path = selected[key]
        require(repair_files._eligible(path) and type(record) is list and len(record) == 3
                and record[1] != record[2] and all(re.fullmatch('[0-9a-f]{64}', v) for v in record), 'pending')
        original, before, after = record
        handle = repair_files._read_only(git, stack, path)
        identity, _ = repair_files._identity(handle)
        require(original == _file_key(path, identity), 'pending')
        actual = sha256(repair_files._read(handle)).hexdigest()
        require(actual in (before, after) and os.path.samestat(regular(git.root / path), os.fstat(handle.fileno())),
                'pending')
        changed += actual == after
    git.recheck()
    git.verify_ref(branch, head)
    git.check()
    return changed, len(files)


def reconcile(journal, db, target, current, latest):
    """Only report what is currently visible. Never infer who wrote the bytes."""
    try:
        require(latest['action'] == 'apply' and latest['verified'] is None
                and latest['binding'] == journal.binding, 'pending')
        op = latest['id']
        evidence = json.loads(latest['evidence'])
        with ExitStack() as stack:
            written, total = _observe(Git(target, current), stack, evidence)
            if written == total:
                detail = f'{total} 个文件均与核准的修复内容一致。'
            elif not written:
                detail = f'{total} 个文件均与写回前的原内容一致。'
            else:
                detail = f'部分写回。{written} 个文件与修复内容一致，{total - written} 个仍为原内容。请逐项核对。'
            message = f'操作 #{op} · 已核对当前文件。{detail}本次核对未写回或提交。'
            journal.finish(db, op, message, status='observed')
            return dict(status='observed', message=message)
    except Exception:
        raise Unavailable('pending') from None
