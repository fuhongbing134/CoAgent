"""Bounded history review for one development branch. No fetch or index changes."""
import hashlib
import re

from .local_guard import check_path, check_text
from .reader import CAPTURE_BYTES, SHA, require

MAX_COMMITS = 50


def _objects(git, kind, ids):
    if not ids:
        return []
    request = ''.join(oid + '\n' for oid in ids).encode()
    # Check uncompressed sizes before materializing possible large/binary
    # objects into the managed process's output or generating any patch.
    headers = git.run('cat-file', '--batch-check', input=request).splitlines()
    require(len(headers) == len(ids), 'history')
    sizes = []
    for oid, header in zip(ids, headers):
        fields = header.decode().split(' ')
        require(len(fields) == 3 and fields[:2] == [oid, kind] and fields[2].isdecimal(), 'history')
        sizes.append(int(fields[2]))
    require(sum(sizes) + sum(len(h) + 2 for h in headers) <= CAPTURE_BYTES, 'too_large')
    data = git.run('cat-file', '--batch', input=request)
    offset, values = 0, []
    for oid, header, size in zip(ids, headers, sizes):
        require(data.startswith(header + b'\n', offset), 'history')
        start = offset + len(header) + 1
        raw = data[start:start + size]
        offset = start + size + 1
        require(data[offset - 1:offset] == b'\n'
                and hashlib.sha1(f'{kind} {size}\0'.encode() + raw).hexdigest() == oid, 'history')
        values.append(check_text(raw))
    require(offset == len(data), 'history')
    return values


def _changes(git, parent, commit, blobs):
    # NUL framing keeps newlines, tabs and path-like options out of the parser.
    raw = git.run('diff-tree', '--no-commit-id', '--raw', '-r', '-z', '--no-abbrev',
                  '--ignore-submodules=none', '--no-renames', parent, commit, '--')
    fields = raw.split(b'\0')
    require(fields.pop() == b'' and len(fields) % 2 == 0, 'history')
    for header, path in zip(fields[::2], fields[1::2]):
        check_path(path.decode())
        match = re.fullmatch(r':(000000|100644|100755) (000000|100644|100755) (' + SHA
                             + r') (' + SHA + r') [AMD]', header.decode())
        require(match, 'history')
        for oid in match.group(3, 4):
            if oid != '0' * 40:
                blobs.add(oid)


def _patch(git, parent, head):
    raw = git.run('diff', '--no-ext-diff', '--no-textconv', '--no-renames', '--no-color',
                  '--ignore-submodules=none', '--text', parent, head, '--')
    return check_text(raw) or '（无文件差异）'


def review(git, head, old, main):
    if old:
        base = old
    else:
        # The development branch may have forked before main last advanced.
        base = git.run('merge-base', '--all', main, head).decode().rstrip('\n')
        require(re.fullmatch(SHA, base), 'history')
    commits = git.run('rev-list', '--reverse', f'--max-count={MAX_COMMITS + 1}',
                      base + '..' + head, '--').decode().splitlines()
    require(len(commits) <= MAX_COMMITS, 'too_large')
    require(commits and commits[-1] == head and all(re.fullmatch(SHA, c) for c in commits), 'history')
    # Prove fast-forward from the exact old value, independently of push's
    # compare-and-swap. Reject hidden parents, merges, and truncated histories.
    parent, blobs = base, set()
    contents = _objects(git, 'commit', commits)
    for commit, data in zip(commits, contents):
        headers, separator, _ = data.partition('\n\n')
        parents = [row[7:] for row in headers.split('\n') if row.startswith('parent ')]
        require(separator and parents == [parent], 'history')
        _changes(git, parent, commit, blobs)
        parent = commit
    # Check every changed object, including contents removed by later commits.
    _objects(git, 'blob', sorted(blobs))
    sections = [f'比较起点 {base}，共 {len(commits)} 个提交（上限 {MAX_COMMITS}）。']
    size, parent = 0, base
    for commit, data in zip(commits, contents):
        section = f'提交 {commit}\n{data}'
        if len(commits) > 1:
            section += '\n' + _patch(git, parent, commit)
        size += len(section.encode())
        require(size <= CAPTURE_BYTES, 'too_large')
        sections.append(section)
        parent = commit
    return '\n\n'.join([*sections, '累计差异\n' + _patch(git, base, head)])
