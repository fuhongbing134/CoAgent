"""Short Windows file guards and an interactive, Job-contained Git transaction."""
from contextlib import ExitStack, contextmanager
import ctypes
from ctypes import wintypes
import os
import stat

from workbench.execution.managed_process import ManagedProcess
from .local_guard import regular
from .reader import Unavailable, require


def _read_only(path, flags):
    # A concurrent writer, delete, or writable mapping must prevent admission.
    # Open the reparse point itself, never a newly substituted target.
    import msvcrt
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    handle = create(path, 0x80000000, 1, None, 3, 0x00200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise Unavailable('busy')
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(wintypes.HANDLE(handle))
        raise


def protect(stack, path):
    old = regular(path)
    file = stack.enter_context(open(path, 'rb', opener=_read_only))
    info = os.fstat(file.fileno())
    require(stat.S_ISREG(info.st_mode) and os.path.samestat(info, old)
            and not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT, 'changed')
    return file


def locked_writer(stack, root, path, *, remove=False):
    """Hold each parent and the original file without sharing delete or write."""
    import ctypes
    import msvcrt
    from workbench.adapters import workspace_files_windows as win

    parent = win.kernel.CreateFileW(str(root), win.READ_ATTRIBUTES | 0x20, win.SHARE_READ | win.SHARE_WRITE,
                                    None, 3, 0x02000000 | win.OPEN_REPARSE_POINT, None)
    if parent == ctypes.c_void_p(-1).value:
        raise Unavailable('busy')
    stack.callback(win.kernel.CloseHandle, parent)
    require(win.check_handle(parent, directory=True) == root, 'root')
    parts = path.split('/')
    for part in parts[:-1]:
        parent = stack.enter_context(win.open_child(
            parent, part, win.READ_ATTRIBUTES | 0x20, win.SHARE_READ | win.SHARE_WRITE, win.FILE_OPEN,
            win.DIRECTORY_FILE))
        win.check_handle(parent, directory=True)
    try:
        handle = stack.enter_context(win.open_child(
            parent, parts[-1], 0x80000000 | (win.DELETE if remove else win.GENERIC_WRITE), win.SHARE_READ, win.FILE_OPEN,
            win.NON_DIRECTORY_FILE))
    except OSError as exc:
        if getattr(exc, 'winerror', None) in (32, 33):  # Sharing or lock violation before first write.
            raise Unavailable('busy') from None
        raise
    require(win.check_handle(handle) == root / path, 'unsafe_path')
    process, duplicate = win.W.HANDLE(-1), win.W.HANDLE()
    if not win.kernel.DuplicateHandle(process, handle, process, ctypes.byref(duplicate), 0, 0, 2):
        raise Unavailable('busy')
    try:
        fd = msvcrt.open_osfhandle(duplicate.value, (os.O_RDONLY if remove else os.O_RDWR) | os.O_BINARY)
    except OSError:
        win.kernel.CloseHandle(duplicate)
        raise
    stack.callback(os.close, fd)
    return stack.enter_context(os.fdopen(fd, 'rb' if remove else 'r+b', buffering=0, closefd=False))


def install_bytes(file, data):
    # No truncate-on-open, pathname replacement, or attempted rollback.
    file.seek(0)
    require(file.write(data) == len(data), 'git_failed')
    file.truncate()
    os.fsync(file.fileno())


def index_lock(meta):
    return exclusive_lock(meta / 'index.lock')


@contextmanager
def exclusive_lock(path):
    try:
        file = path.open('xb')
    except FileExistsError:
        raise Unavailable('busy') from None
    token = os.fstat(file.fileno())
    try:
        with file:
            yield file
    finally:
        # Never remove a new owner's lock after our file was installed.
        if path.exists() and os.path.samestat(token, path.lstat()):
            path.unlink(missing_ok=True)


def install(file, data, meta):
    file.write(data)
    file.flush()
    os.fsync(file.fileno())
    file.close()
    os.replace(file.name, meta / 'index')


class _Transaction(ManagedProcess):
    """Substitute a private read pipe for ManagedProcess's static stdin only."""
    def __init__(self, pipe):
        super().__init__()
        self.pipe = pipe
        self.commit_requested = False

    def _create(self, command, cwd, env, files):
        super()._create(command, cwd, env, (self.pipe, *files[1:]))

    def run(self, *args, **kwargs):
        result = super().run(*args, **kwargs)
        # The parent keeps stdin open. Git cannot advance the reference from
        # the initial start/update/prepare commands alone. This also covers
        # stale old values and lock contention before the prepare response.
        if not self.commit_requested and result.exit_evidence in ('confirmed', 'not_started'):
            raise Unavailable('local_denied')
        return result


def update(git, evidence, identity, verify):
    # This Git has no symref-verify. Asking it to update HEAD locks both
    # HEAD and its referent. Never send commit until both locks are proven.
    old, new = evidence['head'], evidence['commit']
    branch = evidence['branch']
    prepared = b'start: ok\nprepare: ok\n'
    response = bytearray()
    with ExitStack() as reader, ExitStack() as writer:
        # Own both descriptors before wrapping either one. Close the writer
        # immediately after the decision so Git receives EOF.
        try:
            read, write = os.pipe()
            reader.callback(os.close, read)
            writer.callback(os.close, write)
            source = reader.enter_context(os.fdopen(read, 'rb', closefd=False))
            sink = writer.enter_context(os.fdopen(write, 'wb', buffering=0, closefd=False))
            transaction = _Transaction(source)
            initial = f'start\nupdate HEAD {new} {old}\nprepare\n'.encode()
            require(sink.write(initial) == len(initial), 'local_denied')
        except (OSError, ValueError):
            raise Unavailable('local_denied') from None

        def observe(stream, chunk):
            if stream != 'stdout' or sink.closed:
                return
            response.extend(chunk)
            require(prepared.startswith(response), 'git_failed')
            if response == prepared:
                try:
                    regular(git.meta / 'HEAD.lock')
                    regular(git.meta / 'refs/heads' / (branch + '.lock'))
                    git.verify_ref(branch, old)
                    verify()
                    git.check()
                except (Unavailable, OSError):
                    # Let Git release its own locks even if the branch moved.
                    sink.write(b'abort\n')
                else:
                    # A pipe write that raises may already have delivered data.
                    transaction.commit_requested = True
                    sink.write(b'commit\n')
                writer.close()

        result = git.run('update-ref', '-m', 'workbench commit', '--stdin', process=transaction,
                         env=identity, on_output=observe)
        require(transaction.commit_requested and result == prepared + b'commit: ok\n', 'git_failed')
