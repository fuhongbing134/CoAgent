"""D7. Explicit imports of reviewed Windows x64 builds. No download at startup."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
from pathlib import Path, PurePosixPath
import shutil
import stat
import tarfile
import tempfile
import uuid
import zipfile

from workbench.documents.common import checked_path, digest
from .diagnostics import _pin
from .existing import identity
from .settings import local_path


class MemberError(ValueError):
    """Only these curated messages can be displayed to the user."""


@dataclass(frozen=True)
class Release:
    name: str
    version: str
    url: str
    size: int
    sha256: str
    entry: str
    files: int
    expanded: int
    tree: str = ""


DEEPSEEK = "deepseek-harness"
# Internal trial manifest from REQ-020 V6. Hash the archive and the complete
# unpacked tree independently, including the helpers next to the actual CLI.
RELEASES = {
    "codex": Release(
        "Codex", "0.177.3",
        "https://github.com/openai/codex/releases/download/rust-v0.177.3/codex-package-x86_64-pc-windows-msvc.tar.gz",
        201740225, "e3998128143b607e284d83064d700ed927c6993615d0124207054b93928a64db",
        "bin/codex.exe", 46, 578701537,
        "0bd3140ac49753dc7b66a91b8354fb3b6a80e822e9aa699fcbbc07109124163a"),
    DEEPSEEK: Release(
        "DeepSeek Harness", "0.3.0-rc.2",
        "https://pypi.org/project/deepseek-harness-runtime-bin/0.3.0rc2/#files",
        91234085, "869fa6783aaf9034771276c6550729380be4cb2414c80a53f5443f076ee1884c",
        "deepseek_harness_runtime/runtime/deepseek-harness-sdk-runtime-win-x64.exe", 12, 157809848,
        "25c0a4c103fd854fc56be76f5b32e610585e5b019bf3a4df3f2ea10e872cb6f2"),
    "grok": Release(
        "Grok Build", "1.0.77", "https://x.ai/cli/grok-1.0.77-windows-x86_64.exe",
        181617808, "6b757512d240a6439535ca75aad039e581d00f17ba8e937112fd0dbaadf1bc81",
        "grok.exe", 1, 181617808),
}


def _sha(path, cancelled):
    sha = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1024 * 1024):
            if cancelled():
                raise MemberError("已取消。")
            sha.update(block)
    return sha.hexdigest()


def _tree(root, limit):
    pending = [root]
    count = 0
    while pending:
        for path in pending.pop().iterdir():
            count += 1
            if count > limit + 16:
                raise MemberError("目录有额外文件，请选择完整、未修改的独立发行包。")
            info = path.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise MemberError("程序目录中有链接，无法确认来源。")
            if stat.S_ISDIR(info.st_mode):
                pending.append(path)
            else:
                yield path


@contextmanager
def pin_program(agent, selected, expected=None, *, cancelled=lambda: False):
    """Protect each verified file and its ancestors until the consumer exits."""
    release = RELEASES[agent]
    path = local_path(str(selected))
    if path.suffix.lower() != ".exe":
        raise MemberError("请选择完整发行包中的原生 .exe 文件。")
    if release.tree:
        if not path.match(release.entry):
            raise MemberError(f"请选择完整发行包中的 {release.entry}。")
        root = path.parents[len(PurePosixPath(release.entry).parts) - 1]
        paths = _tree(checked_path(root), release.files)
    else:
        root, paths = path.parent, [path]

    hashes, identities = {}, {}
    size = 0
    with ExitStack() as stack:
        for item in paths:
            _pin(stack, item)
            size += item.stat().st_size
            if size > release.expanded:
                raise MemberError("程序大小与已核实版本不符。")
            name = item.relative_to(root).as_posix()
            identities[name] = identity(item)
            hashes[name] = _sha(item, cancelled)
        if (len(hashes) != release.files or size != release.expanded or
                (digest(hashes) if release.tree else hashes.get(path.name)) != (release.tree or release.sha256)):
            raise MemberError("版本不支持或配套文件不完整，未运行该程序。")
        stamp = digest([release.sha256, identities])
        if expected is not None and stamp != expected:
            raise MemberError("程序或配套文件已更换，请重新选择并核对账号。")
        yield stamp


def _unpack(records, open_entry, release, root, cancelled):
    seen = set()
    total = count = 0
    for name, size, is_dir, kind, item in records:
        parts = PurePosixPath(name).parts
        key = name.rstrip("/").casefold()
        if (not parts or name.startswith("/") or ".." in parts or ":" in name or "\\" in name
                or key in seen or len(seen) >= release.files + 16 or not kind or size < 0):
            raise MemberError("发行包目录结构异常，未启用。")
        seen.add(key)
        if is_dir:
            continue
        count += 1
        total += size
        if count > release.files or total > release.expanded:
            raise MemberError("发行包大小不符合清单。")
        destination = checked_path(root.joinpath(*parts))
        destination.parent.mkdir(parents=True, exist_ok=True)
        with open_entry(item) as source, destination.open("xb") as out:
            while block := source.read(1024 * 1024):
                if cancelled():
                    raise MemberError("已取消。")
                out.write(block)
    if (count, total) != (release.files, release.expanded):
        raise MemberError("发行包不完整。")


def import_package(agent, selected, directory, cancelled):
    """Import an explicitly chosen, already downloaded archive into a unique version."""
    release = RELEASES[agent]
    if not release.tree:
        raise MemberError("请直接选择已下载的 Grok 程序。")
    package = local_path(str(selected))
    directory = checked_path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        _pin(stack, package)
        if package.stat().st_size != release.size or _sha(package, cancelled) != release.sha256:
            raise MemberError("所选文件与官方发行包不匹配，请核对版本和平台。")
        if shutil.disk_usage(directory).free < release.expanded:
            raise MemberError("磁盘空间不足，请清理空间后重试。")
        with tempfile.TemporaryDirectory(dir=directory, prefix="import-") as stage:
            root = Path(stage) / "payload"
            root.mkdir()
            if agent == "codex":
                with tarfile.open(package, "r:gz") as archive:
                    entries = ((i.name, i.size, i.isdir(), i.isfile() or i.isdir(), i) for i in archive)
                    _unpack(entries, archive.extractfile, release, root, cancelled)
            else:
                with zipfile.ZipFile(package) as archive:
                    entries = ((i.filename, i.file_size, i.is_dir(),
                                stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG), i)
                               for i in archive.infolist())
                    _unpack(entries, archive.open, release, root, cancelled)
            # The caller pins and verifies the final tree before publishing any binding.
            destination = directory / (release.version + "-" + uuid.uuid4().hex)
            root.rename(destination)
            return destination / release.entry
