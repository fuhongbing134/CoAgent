"""Single invocation Windows project files. The launcher owns the receipt directory."""
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import sys

if __name__ == '__main__':
    if not sys.flags.isolated or not sys.dont_write_bytecode:
        raise SystemExit(2)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from workbench.desktop.embedded import activate
    activate()

from workbench.adapters.workspace_files import path_parts

_MAX = 1024 * 1024
_READ = 'read_file'
_EDIT = 'edit_file'
_CREATE = 'create_file'
_SECRET = re.compile(
    r'(^|[._ -])(auth|account[s]?|credential[s]?|password[s]?|secret[s]?|token[s]?|'
    r'api[-_]?key[s]?|private|login|keyring|vault|cookies?|session[s]?|history|'
    r'codex_home|dsh_home|grok_home|appdata|user data|env|id_(rsa|dsa|ed25519|ecdsa))($|[._ -])'
    r'|\.(db\d*|sqlite\d*|pem|pfx|p12|key|kdbx|jks|ppk|cer)($|[.-])', re.I)
EDIT_CONDITION = '覆盖已有文件需要本地 NTFS 支持事务。请核对原文件、占用和权限。'
WRITE_CHECK = '请核对原文件和成员退出状态，勿重复发送。'
_DENIED = ('文件操作已拒绝，请核对项目权限、相对路径和文件状态。'
           '修改已有文件前，请在本轮先读取原文。')


def _parts(name):
    if not isinstance(name, str) or not 0 < len(name) <= 1024:
        raise ValueError(_DENIED)
    parts = path_parts(name)
    if name.replace('\\', '/') != '/'.join(parts) or any(
            p.startswith('.') or len(p) > 255 or _SECRET.search(p) for p in parts):
        raise ValueError(_DENIED)
    return parts


def checked_targets(paths):
    """Normalize a plan's explicit relative targets before admitting any task."""
    if not isinstance(paths, (list, tuple)):
        raise ValueError(_DENIED)
    names = tuple('/'.join(_parts(name)) for name in paths)
    if len({name.casefold() for name in names}) != len(names):
        raise ValueError('多个操作指向同一文件，请核对分工。')
    return names


def _check(handle, path, directory=False):
    import ctypes
    from workbench.adapters import workspace_files_windows as win

    if win.check_handle(handle, directory=directory) != path:
        raise ValueError(_DENIED)
    tag = win.AttributeTag()
    if (not win.kernel.GetFileInformationByHandleEx(handle, 9, ctypes.byref(tag), ctypes.sizeof(tag))
            or tag.attributes & (stat.FILE_ATTRIBUTE_HIDDEN | stat.FILE_ATTRIBUTE_SYSTEM)):
        raise ValueError(_DENIED)


@contextmanager
def _directory(path):
    """Keep the exact directory open without delete sharing, including between calls."""
    import ctypes
    from workbench.adapters import workspace_files_windows as win

    if (not path.is_absolute() or len(path.drive) != 2 or path.resolve(strict=True) != path
            or path.name.startswith('.') or _SECRET.search(path.name)):
        raise ValueError(_DENIED)
    handle = win.kernel.CreateFileW(str(path), win.READ_ATTRIBUTES | 0x20,
                                   win.SHARE_READ | win.SHARE_WRITE, None, 3,
                                   0x02000000 | win.OPEN_REPARSE_POINT, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ValueError(_DENIED)
    try:
        _check(handle, path, directory=True)
        yield handle
    finally:
        win.kernel.CloseHandle(handle)


@contextmanager
def _stream(handle, writing):
    import ctypes
    import msvcrt
    from ctypes import wintypes
    from workbench.adapters import workspace_files_windows as win

    duplicate = wintypes.HANDLE()
    process = wintypes.HANDLE(-1)
    if not win.kernel.DuplicateHandle(process, handle, process, ctypes.byref(duplicate), 0, 0, 2):
        raise ValueError(_DENIED)
    try:
        fd = msvcrt.open_osfhandle(duplicate.value, os.O_BINARY | (os.O_RDWR if writing else os.O_RDONLY))
    except OSError:
        win.kernel.CloseHandle(duplicate)
        raise
    with os.fdopen(fd, 'r+b' if writing else 'rb', buffering=0) as stream:
        yield stream


def _read(stream):
    meta = os.fstat(stream.fileno())
    if meta.st_nlink != 1 or not stat.S_ISREG(meta.st_mode) or meta.st_size > _MAX:
        raise ValueError(_DENIED)
    stream.seek(0)
    data = stream.read(_MAX + 1)
    if len(data) != meta.st_size or b'\0' in data:
        raise ValueError(_DENIED)
    return data.decode('utf-8'), (meta.st_dev, meta.st_ino, meta.st_mtime_ns, sha256(data).hexdigest())


def _write_verified(stream, text, stamp):
    """Only a newly created file or an uncommitted view may enter this function."""
    data = text.encode('utf-8')
    stream.seek(0)
    if stream.write(data) != len(data):
        raise OSError('incomplete write')
    stream.truncate()
    os.fsync(stream.fileno())
    actual, checked = _read(stream)
    if actual != text or checked[:2] != stamp[:2]:
        raise ValueError(_DENIED)
    return checked[-1]


def _edit(parent, path, relative, baseline, text, result):
    from workbench.adapters import member_commit_windows as native
    from workbench.adapters import workspace_files_windows as win

    lineage, expected = baseline

    def prepare(view, directory):
        for component, key in lineage:
            with directory(component) as handle:
                _check(handle, component, directory=True)
                if native.identity(handle) != key:
                    raise ValueError(_DENIED)
        _check(view, path)
        with _stream(view, True) as stream:
            previous, stamp = _read(stream)
            if expected != stamp:
                raise ValueError(_DENIED)
            result['before'] = stamp[-1]
            if previous == text:
                return False
            _write_verified(stream, text, stamp)
        # Even a failed commit call need not establish which version won.
        result['status'] = 'unknown'
        return True

    # Pin the original without delete sharing. Only the transaction may supply
    # a writable stream. Its writer lock covers the final comparison and publish.
    with win.open_child(parent, path.name, 0x80000000, win.SHARE_READ | win.SHARE_WRITE,
                        win.FILE_OPEN, win.NON_DIRECTORY_FILE) as original:
        _check(original, path)
        result['path'] = relative
        if not native.commit(path, original, prepare):
            result.update(status='unchanged', after=expected[-1])
            return 'unchanged'
        # Verify the committed path independently, never the transaction's view.
        with win.open_child(parent, path.name, 0x80000000, win.SHARE_READ,
                            win.FILE_OPEN, win.NON_DIRECTORY_FILE) as current:
            _check(current, path)
            with _stream(current, False) as stream:
                actual, checked = _read(stream)
            if actual != text or checked[:2] != expected[:2]:
                raise ValueError(_DENIED)
            result.update(status='edited', after=checked[-1])
            return 'edited and verified'


def _apply(root, parent, baseline, write, operation, args, result):
    from workbench.adapters import workspace_files_windows as win

    writing = operation != _READ
    creating = operation == _CREATE
    if ((writing and not write) or not isinstance(args, dict)
            or set(args) != ({'path', 'text'} if writing else {'path'})):
        raise ValueError(_DENIED)
    parts = _parts(args['path'])
    relative = '/'.join(parts)
    if writing:
        text = args['text']
        if not isinstance(text, str) or '\0' in text or len(text.encode('utf-8')) > _MAX:
            raise ValueError(_DENIED)
        if operation == _EDIT and relative not in baseline:
            raise ValueError(_DENIED)
    # The channel can outlive changes to the root's attributes.
    _check(parent, root, directory=True)
    path = root
    track = write and not creating
    if track:
        from workbench.adapters.member_commit_windows import identity
        parents = [(root, identity(parent))]
    with ExitStack() as handles:
        for part in parts[:-1]:
            path /= part
            parent = handles.enter_context(win.open_child(
                parent, part, win.READ_ATTRIBUTES | 0x20, win.SHARE_READ | win.SHARE_WRITE,
                win.FILE_OPEN, win.DIRECTORY_FILE))
            _check(parent, path, directory=True)
            if track:
                parents.append((path, identity(parent)))
        path /= parts[-1]
        if operation == _EDIT:
            previous = baseline.pop(relative)
            if any(key is None for _, key in parents) or previous[0] != parents:
                raise ValueError(_DENIED)
            return _edit(parent, path, relative, previous, text, result)
        handle = handles.enter_context(win.open_child(
            parent, parts[-1], 0x80000000 | (win.GENERIC_WRITE if creating else 0),
            win.SHARE_READ, win.FILE_CREATE if creating else win.FILE_OPEN, win.NON_DIRECTORY_FILE))
        if creating:
            result['status'] = 'unknown'
        _check(handle, path)
        result['path'] = relative
        with _stream(handle, creating) as stream:
            previous, stamp = _read(stream)
            if not creating:
                if track:
                    baseline[relative] = (parents, stamp)
                result.update(status='read', before=stamp[-1], after=stamp[-1])
                return previous
            result.update(status='created', after=_write_verified(stream, text, stamp))
            return 'created and verified'


def _tools(write):
    definitions = [(_READ, 'Read a project UTF-8 text file. Required before editing it.')]
    if write:
        definitions.extend([(_CREATE, 'Create a new UTF-8 file. Never overwrite.'),
                            (_EDIT, 'Replace full UTF-8 text after read_file. Requires local NTFS transactions.')])
    for name, description in definitions:
        properties = {'path': {'type': 'string', 'description': 'Relative project file path'}}
        if name != _READ:
            properties['text'] = {'type': 'string'}
        yield dict(name=name, description=description, inputSchema=dict(
            type='object', properties=properties, required=list(properties), additionalProperties=False))


def _save(path, value):
    with path.open('x', encoding='utf-8') as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())


def _check_receipt(data):
    if (not isinstance(data, dict) or set(data) != {'operation', 'path', 'status', 'before', 'after'}
            or data['operation'] not in (_READ, _EDIT, _CREATE, 'invalid')
            or not isinstance(data['path'], str)):
        raise ValueError()
    if data['path']:
        _parts(data['path'])
    for digest in (data['before'], data['after']):
        if digest is not None and not re.fullmatch('[0-9a-f]{64}', digest):
            raise ValueError()
    state = data['status']
    if state in ('unknown', 'refused') and data['after'] is None:
        return
    valid_op = {'read': _READ, 'created': _CREATE, 'edited': _EDIT, 'unchanged': _EDIT}
    if (not data['path'] or data['operation'] != valid_op.get(state) or not data['after']
            or (data['before'] is None) != (state == 'created')
            or (data['before'] == data['after']) != (state in ('read', 'unchanged'))):
        raise ValueError()


def receipts(directory):
    """Read the per-process journal after confirmed exit. A pending record is never success."""
    from workbench.documents.common import strict_json

    directory = Path(directory)
    try:
        entries = sorted(directory.iterdir())
        if not entries:
            raise ValueError()
        results = []
        for i, path in enumerate(entries):
            if path.name != f'{i:06}.json':
                raise ValueError()
            st = path.lstat()
            if (not stat.S_ISREG(st.st_mode)
                    or getattr(st, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or st.st_nlink != 1 or st.st_size > 32768):
                raise ValueError()
            data = strict_json(path.read_text(encoding='utf-8'))
            if not i:
                if (data != {'version': 1, 'count': len(entries) - 1}
                        or type(data['version']) is not int or type(data['count']) is not int):
                    raise ValueError()
                continue
            _check_receipt(data)
            results.append(data)
        return results
    except (OSError, ValueError, TypeError, RecursionError):
        raise ValueError('未取得完整的文件工具记录，请核对原任务。') from None


@contextmanager
def journal(root, folder, mode, authorize, *, observed=None):
    """The host passes trusted, disjoint, pre-created absolute directories."""
    if (mode not in ('read','write') or os.name != 'nt' or folder.is_relative_to(root)
            or root.is_relative_to(folder) or any(folder.iterdir())):
        raise ValueError(_DENIED)
    write = mode == 'write'
    baseline = {}
    seq = 0
    stopped = False
    with _directory(root) as parent, _directory(folder):
        manifest = folder / '000000.json'
        _save(manifest, {'version': 1, 'count': 0})
        def call(params):
            nonlocal seq, stopped
            seq += 1
            pending = folder / f'{seq:06}.pending'
            # Record intent before accessing any file. A missing last receipt must be detectable.
            _save(pending, {'version': 1, 'count': seq})
            pending.replace(manifest)
            op = params.get('name') if isinstance(params, dict) else None
            result = dict(operation=op if op in (_READ, _EDIT, _CREATE) else 'invalid',
                          path='', status='refused', before=None, after=None)
            try:
                if stopped or result['operation'] == 'invalid':
                    raise ValueError(_DENIED)
                args = params.get('arguments')
                with authorize(op, args):
                    message = _apply(root, parent, baseline, write, op, args, result)
            except (ValueError, OSError, TypeError, OverflowError):
                stopped = True
                message = _DENIED
                if result['status'] == 'unknown':
                    message = '结果待核对，请先检查原文件，勿重复修改。'
                elif op == _EDIT:
                    message += EDIT_CONDITION
            if observed is not None:
                # The desktop checks the on-disk journal against this host-only sequence.
                observed.append(result.copy())
            _save(folder / f'{seq:06}.json', result)
            return dict(isError=stopped, content=[dict(type='text', text=message)])

        yield call


def serve(mode, channel, *, tool_list=None):
    # Only the desktop owns project handles, authorization and receipts.
    from workbench.desktop.member_channel import connect
    with connect(channel) as call:
        for line in sys.stdin.buffer:
            response = {'jsonrpc':'2.0', 'id':None}
            try:
                request = json.loads(line)
                if not isinstance(request,dict) or request.get('jsonrpc') != '2.0':
                    raise ValueError()
                if 'id' not in request:
                    continue
                response['id'] = request['id']
                method = request['method']
                if method == 'initialize':
                    body = dict(protocolVersion='2024-11-05', capabilities={'tools':{}},
                                serverInfo=dict(name='workbench_files', version='1.0'))
                elif method == 'ping':
                    body = {}
                elif method == 'tools/list':
                    body = dict(tools=list(_tools(mode == 'write') if tool_list is None else tool_list))
                elif method == 'tools/call':
                    body = call(request.get('params'))
                else:
                    response['error'] = dict(code=-32601, message='Method not found')
                if 'error' not in response:
                    response['result'] = body
            except (ValueError, KeyError, TypeError, RecursionError):
                response['error'] = dict(code=-32600, message='Invalid request')
            print(json.dumps(response), flush=True)


if __name__ == '__main__':
    try:
        _, address, _project, _receipts_dir, access = sys.argv
        serve(access, address)
    except (OSError, ValueError, EOFError):
        raise SystemExit(2)
