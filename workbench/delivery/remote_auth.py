"""Isolated Windows Job child. The Git credential never enters the host or argv.

Invoked with -I -S -B from this installation. Git calls the same child as a
credential helper. Never follow a redirect, renew a login, or print errors.
"""
import hashlib
import http.client
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import quote

DENIED_EXIT = 23
DENIED_RECEIPT = b'pr-not-created'


class _Denied(ValueError):
    """Only a known pre-POST failure or the refusal of that exact POST."""


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def _require(condition):
    if not condition:
        raise ValueError()


def _credential(gh, account):
    # The push helper runs with an isolated HOME/USERPROFILE. Check the
    # credential source in *this* process environment, not just in the UI.
    status = subprocess.run(
        [gh, 'auth', 'status', '--hostname', 'github.com', '--active', '--no-refresh', '--json', 'hosts',
         '--jq', '[.hosts["github.com"][]? | {state,source:.tokenSource,login,refreshable:(.refreshable // false)}]'],
        cwd=Path(gh).parent, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, check=True, timeout=5)
    _require(json.loads(status.stdout) == [dict(state='success', source='keyring', login=account, refreshable=False)])
    result = subprocess.run([gh, 'auth', 'git-credential', 'get'], cwd=Path(gh).parent,
                            input=b'protocol=https\nhost=github.com\n\n', stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, check=True, timeout=5)
    values = [row[9:] for row in result.stdout.splitlines() if row.startswith(b'password=')]
    _require(len(values) == 1 and re.fullmatch(rb'[a-zA-Z0-9._-]{16,512}', values[0]))
    return values[0].decode('ascii')


def _request(connection, token, path, data=None):
    headers = {'User-Agent': 'CoAgent-Delivery', 'Accept': 'application/vnd.github+json',
               'Authorization': 'Bearer ' + token}
    if data is None:
        connection.request('GET', path, headers=headers)
    else:
        headers['Content-Type'] = 'application/json'
        connection.request('POST', path, body=json.dumps(data).encode(), headers=headers)
    response = connection.getresponse()
    if data is not None and response.status in (401, 403, 422):
        raise _Denied()
    _require(response.status == (200 if data is None else 201) and not response.getheader('Link'))
    raw = response.read(1048577)
    _require(len(raw) <= 1048576)
    return json.loads(raw)


def _number(value):
    _require(type(value) is int and value > 0)
    return value


def _ref(items, branch):
    name = 'refs/heads/' + branch
    _require(type(items) is list and all(item['ref'].startswith(name) for item in items))
    entries = [item for item in items if item['ref'] == name]
    if not entries:
        return None
    _require(len(entries) == 1)
    obj = entries[0]['object']
    _require(obj['type'] == 'commit' and re.fullmatch('[0-9a-f]{40}', obj['sha']))
    return obj['sha']


def _pull(item, repo_id, branch, old, main):
    src, dst = item['head'], item['base']
    _require(item['state'] == 'open' and src['ref'] == branch and dst['ref'] == 'main'
             and _number(src['repo']['id']) == _number(dst['repo']['id']) == repo_id
             and old and src['sha'] == old and dst['sha'] == main and type(item['draft']) is bool)
    title, body = item['title'], item['body']
    _require(isinstance(title, str) and (body is None or isinstance(body, str)))
    return dict(number=_number(item['number']), draft=item['draft'],
                text_hash=digest([title, body or '']))


def _observe(get, account, repo, branch):
    user = get('/user')
    _require(user['login'] == account)
    prefix = '/repos/' + repo
    target = get(prefix)
    _require(target['full_name'] == repo and target['visibility'] in ('private', 'public', 'internal')
             and type(target['permissions']['push']) is bool)
    repo_id = _number(target['id'])
    refs = prefix + '/git/matching-refs/heads/'
    main = _ref(get(refs + 'main'), 'main')
    _require(main)
    old = _ref(get(refs + branch), branch)
    # No base filter: an open PR into a different branch is a conflict.
    head = quote(repo.split('/')[0] + ':' + branch, safe='')
    items = get(prefix + '/pulls?state=open&per_page=2&head=' + head)
    _require(type(items) is list and len(items) <= 1)
    pr = _pull(items[0], repo_id, branch, old, main) if items else None
    return dict(account_id=_number(user['id']), repo_id=repo_id, visibility=target['visibility'],
                can_push=target['permissions']['push'], main=main, old=old, pr=pr)


def _run(gh, account, repo, branch, expected, mode, operation=None):
    if mode == 'git':
        if operation in ('store', 'erase'):
            return
        _require(operation == 'get')
        rows, remaining = [], 4096
        while row := sys.stdin.buffer.readline(remaining).rstrip(b'\r\n'):
            remaining -= len(row) + 1
            _require(remaining > 0)
            rows.append(row)
        for key, value in ((b'protocol=', b'https'), (b'host=', b'github.com'), (b'path=', (repo + '.git').encode())):
            _require([row for row in rows if row.startswith(key)] == [key + value])
    else:
        _require(mode in ('observe', 'pr') and operation is None)
    connection, attempted = None, False
    try:
        token = _credential(gh, account)
        connection = http.client.HTTPSConnection('api.github.com', timeout=5)
        state = _observe(lambda path: _request(connection, token, path), account, repo, branch)
        if mode == 'observe':
            print(json.dumps(state))
            return
        # Recheck with the actual credential in the final process, including
        # repository identity, visibility, both branch SHAs and existing PR.
        _require(digest(state) == expected and state['can_push'])
        if mode == 'git':
            sys.stdout.buffer.write(b'username=' + account.encode() + b'\npassword=' + token.encode() + b'\n\n')
            return
        _require(state['old'] and state['pr'] is None)
        title, body = json.load(sys.stdin.buffer)
        data = dict(head=branch, base='main', title=title, body=body)
        attempted = True
        created = _request(connection, token, '/repos/' + repo + '/pulls', data)
        number = _number(created['number'])
        try:
            result = _pull(created, state['repo_id'], branch, state['old'], state['main'])
            _require(result['text_hash'] == digest([title, body]) and not result['draft'])
        except (KeyError, TypeError, ValueError):
            # A 201 with an unexpected target still identifies a possible
            # publication. Let the journal bind it before reporting conflict.
            result = dict(number=number)
        print(json.dumps(result))
    except Exception:
        if mode == 'pr' and not attempted:
            raise _Denied() from None
        raise
    finally:
        if connection is not None:
            connection.close()


def _main(args):
    try:
        _run(*args)
    except _Denied:
        sys.stdout.buffer.write(DENIED_RECEIPT)
        return DENIED_EXIT
    except Exception:
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(_main(sys.argv[1:]))
