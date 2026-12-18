"""Read an authorized Git version and publish immutable Markdown snapshots."""
import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .budgets import Limits
from .common import DocsError, atomic_json, checked_path, digest, read_json


_OID = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_ID = re.compile(r"[0-9a-f]{64}\Z")
_RULES = "c2-markdown-v1"
_RECOMMENDED_PATHS = ("README.md", "docs/guides/REPRODUCIBLE_DEMO_CI.md",
                      "docs/guides/PROJECT_DOCS_QA.md")


def _paths(values, limit):
    if not isinstance(values, (list, tuple)) or not 0 < len(values) <= limit:
        raise DocsError("invalid_scope", "请选择预算内的Markdown文件白名单")
    result = []
    folded = set()
    for value in values:
        if (not isinstance(value, str) or not value or "\\" in value or ":" in value
                or any(ord(character) < 32 for character in value)
                or value.startswith("/") or value != str(PurePosixPath(value))
                or any(part in ("", ".", "..") for part in value.split("/"))
                or not value.lower().endswith(".md")):
            raise DocsError("invalid_scope", "资料路径必须为明确的Git相对Markdown路径")
        if value.casefold() in folded:
            raise DocsError("invalid_scope", "资料白名单存在重复或大小写不明确的路径")
        folded.add(value.casefold())
        result.append(value)
    return sorted(result)


class GitSource:
    """Resolve a local repository without opening or creating a catalog."""

    def __init__(self, repo_root, *, git_executable="git", startup_probe=False):
        self.repo_root = checked_path(repo_root)
        self.git_executable = str(git_executable)
        self._lock = threading.RLock()
        self._deadline = time.monotonic() + 15 if startup_probe else None

    def _timeout(self):
        # Share one existing Git timeout across the entire startup probe.
        if self._deadline is None:
            return 15
        remaining = self._deadline - time.monotonic()
        if remaining <= 0:
            raise DocsError("git_unavailable", "Git启动版本核对超时", 503)
        return remaining

    def _repository(self):
        # A missing executable must not prevent reading an old verified snapshot.
        executable = shutil.which(self.git_executable)
        if not executable:
            raise DocsError("git_unavailable", "找不到资料读取所需的Git程序", 503)
        executable = checked_path(Path(executable).parent) / Path(executable).name
        info = executable.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise DocsError("git_unavailable", "Git程序路径必须为明确的普通可执行文件", 503)
        # Git for Windows legitimately installs hard-linked executables. Unlike
        # writable snapshot files, this configured program is only executed.
        marker = checked_path(self.repo_root / ".git")
        if marker.is_dir():
            git_dir = marker
        elif marker.is_file():
            value = marker.read_text(encoding="utf-8").strip()
            if not value.startswith("gitdir: ") or "\n" in value:
                raise DocsError("git_metadata", "Git工作树身份不明确", 503)
            git_dir = checked_path(self.repo_root / value[8:])
            backlink = checked_path(git_dir / "gitdir")
            # Git may expand a Windows 8.3 path. Check both paths for links
            # before comparing the identity of the two existing files.
            try:
                matches = backlink.is_file() and marker.samefile(
                    checked_path(backlink.read_text(encoding="utf-8").strip()))
            except OSError:
                matches = False
            if not matches:
                raise DocsError("git_metadata", "Git工作树关联身份不一致", 503)
        else:
            raise DocsError("git_metadata", "配置的资料根不是有效Git工作树", 503)
        common_file = checked_path(git_dir / "commondir")
        common_dir = (checked_path(git_dir / common_file.read_text(encoding="utf-8").strip())
                      if common_file.is_file() else git_dir)
        if not checked_path(common_dir / "objects").is_dir():
            raise DocsError("git_metadata", "Git对象目录缺失", 503)
        alternates = checked_path(common_dir / "objects" / "info" / "alternates")
        if alternates.exists() and alternates.stat().st_size:
            raise DocsError("git_alternates", "资料读取不接受额外对象目录", 503)
        packs = checked_path(common_dir / "objects" / "pack")
        if packs.is_dir():
            for value in packs.iterdir():
                info = value.lstat()
                if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise DocsError("git_metadata", "Git对象包不允许链接或重解析别名", 503)
                if value.name.lower().endswith(".promisor"):
                    raise DocsError("git_promisor", "资料读取只接受完整本地仓库，不接受promisor包", 503)
        self._object_root = common_dir / "objects"
        environment = {key: value for key, value in os.environ.items()
                       if not key.upper().startswith("GIT_")}
        environment.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull,
                           GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
                           GIT_NO_REPLACE_OBJECTS="1", GIT_NO_LAZY_FETCH="1",
                           GIT_ALLOW_PROTOCOL="", GIT_PROTOCOL_FROM_USER="0")
        command = [str(executable), "--no-replace-objects", "-c", "protocol.allow=never",
                   "--git-dir=" + str(git_dir), "--work-tree=" + str(self.repo_root)]
        context = (command, environment)
        version = self._git(context, ["--version"]).strip()
        try:
            capability = subprocess.run([str(executable), "--no-lazy-fetch", "--version"],
                                        env=environment, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=self._timeout())
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DocsError("git_unavailable", "无法核对Git对象读取能力", 503) from error
        if capability.returncode == 0:
            command.insert(2, "--no-lazy-fetch")
        elif version != b"git version 2.35.1.windows.2":
            raise DocsError("git_version", "Git缺少已核对的禁按需下载能力", 503)
        # The installed 2.35.1 Windows Git lacks --no-lazy-fetch. Its reviewed
        # complete-repository path additionally denies every transport and all
        # configuration keys that can register a promisor remote.
        # --no-includes reads keys, not the contents of an include target.
        result = self._git(context, ["config", "--no-includes", "--name-only", "--get-regexp",
                                     r"^(include(if)?\.|extensions\.partialclone$|remote\..*\.(promisor|partialclonefilter)$)"],
                           missing_ok=True)
        if result:
            if any(value.lower().startswith(b"include") for value in result.splitlines()):
                raise DocsError("git_include", "资料仓库包含未审定的外部Git配置引用", 503)
            raise DocsError("git_promisor", "资料读取只接受未启用partial/promisor的完整本地仓库", 503)
        return context

    def _git(self, context, arguments, *, missing_ok=False, data=None):
        command, environment = context
        try:
            result = subprocess.run(command + arguments, env=environment, shell=False,
                                    input=data, stdin=subprocess.DEVNULL if data is None else None,
                                    stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, timeout=self._timeout())
        except (OSError, subprocess.TimeoutExpired) as error:
            raise DocsError("git_unavailable", "Git资料读取不可用或超时", 503) from error
        if result.returncode and not (missing_ok and result.returncode == 1):
            raise DocsError("git_object", "无法读取完整本地Git对象；不会自动下载或回退工作区", 400)
        return result.stdout

    def head(self):
        """Read the startup reference twice. Never label a detached commit with a guessed branch."""
        with self._lock:
            context = self._repository()

            def read():
                ref = self._git(context, ["symbolic-ref", "-q", "HEAD"], missing_ok=True).strip()
                commit = self._git(context, ["rev-parse", "--verify", "HEAD^{commit}"]).strip()
                return ref, commit

            ref, commit = read()
            if (ref, commit) != read():
                raise DocsError("head_changed", "读取时本地版本已变化，请重新检查资料", 409)
            try:
                oid = commit.decode("ascii")
                branch = ref.removeprefix(b"refs/heads/").decode("utf-8") if ref.startswith(b"refs/heads/") else None
            except UnicodeError as error:
                raise DocsError("git_metadata", "无法确认当前提交或分支", 503) from error
            if not _OID.fullmatch(oid):
                raise DocsError("git_object", "Git提交标识无效")
            return {"source_commit": oid, "branch": branch}


class Catalog(GitSource):
    """One configured repository, one authorized collection, no live-file fallback."""

    def __init__(self, repo_root, data_root, *, git_executable="git", limits=Limits()):
        super().__init__(repo_root, git_executable=git_executable)
        self.data_root = checked_path(data_root)
        if (self.repo_root == self.data_root or self.repo_root in self.data_root.parents
                or self.data_root in self.repo_root.parents):
            raise DocsError("data_scope", "资料数据根须与源项目目录分离")
        self.limits = limits
        self.collection_id = digest({"repository": os.path.normcase(str(self.repo_root))})
        self._snapshots = self.data_root / "snapshots"
        self._pointer = self.data_root / "collection.json"

    def _check_object(self, oid):
        if not isinstance(oid, str) or not _OID.fullmatch(oid):
            raise DocsError("git_object", "Git对象标识无效")
        loose_parent = checked_path(self._object_root / oid[:2])
        loose = loose_parent / oid[2:]
        if loose.exists() or loose.is_symlink():
            info = loose.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                raise DocsError("git_metadata", "Git对象文件不允许链接或重解析别名", 503)

    def _objects(self, context, oids, kind, maximum, total_limit):
        """Check metadata before reading bytes. Repeated paths count against the budget individually."""
        if not oids:
            return []
        for oid in oids:
            self._check_object(oid)
        request = "".join(oid + "\n" for oid in oids).encode("ascii")
        headers = self._git(context, ["cat-file", "--batch-check"], data=request).splitlines(keepends=True)
        if len(headers) != len(oids):
            raise DocsError("git_object", "Git对象清单不完整")
        total, lengths = 0, []
        for oid, header in zip(oids, headers):
            prefix = f"{oid} {kind} ".encode("ascii")
            size = header[len(prefix):-1]
            if not header.startswith(prefix) or not header.endswith(b"\n") or not size.isdigit():
                raise DocsError("git_object", "Git对象标识、类型或大小不符合资料契约")
            length = int(size)
            total += length
            if length > maximum or total > total_limit:
                raise DocsError("source_too_large", "资料对象超过读取预算")
            lengths.append(length)
        # A blob can contain any byte, including a header or newline. Slice
        # by the prechecked lengths and require the exact same headers/order.
        response = self._git(context, ["cat-file", "--batch"], data=request)
        result, offset = [], 0
        for oid, header, length in zip(oids, headers, lengths):
            start = offset + len(header)
            end = start + length
            if response[offset:start] != header or response[end:end + 1] != b"\n":
                raise DocsError("git_object", "Git对象清单或内容不完整")
            raw = response[start:end]
            algorithm = "sha1" if len(oid) == 40 else "sha256"
            if hashlib.new(algorithm, f"{kind} {length}\0".encode("ascii") + raw).hexdigest() != oid:
                raise DocsError("git_object", "Git对象内容与标识不一致")
            result.append(raw)
            offset = end + 1
        if offset != len(response):
            raise DocsError("git_object", "Git对象清单含额外内容")
        return result

    def _object(self, context, oid, kind, maximum):
        return self._objects(context, [oid], kind, maximum, maximum)[0]

    def _blob_id(self, context, tree_id, path, trees):
        components = path.encode("utf-8").split(b"/")
        for index, component in enumerate(components):
            if tree_id not in trees:
                trees[tree_id] = self._object(context, tree_id, "tree", self.limits.max_total_bytes)
            raw = trees[tree_id]
            position = 0
            matches = []
            folded = component.decode().casefold()
            oid_bytes = len(tree_id) // 2
            while position < len(raw):
                space = raw.find(b" ", position)
                nul = raw.find(b"\0", space + 1)
                if space < 0 or nul < 0 or nul + 1 + oid_bytes > len(raw):
                    raise DocsError("git_object", "Git树对象不完整")
                mode, name = raw[position:space], raw[space + 1:nul]
                object_id = raw[nul + 1:nul + 1 + oid_bytes].hex()
                position = nul + 1 + oid_bytes
                if name == component:
                    matches.append((mode, object_id))
                elif name.decode("utf-8", "surrogateescape").casefold() == folded:
                    raise DocsError("invalid_scope", "资料树存在大小写不明确的路径")
            if len(matches) > 1:
                raise DocsError("git_object", "Git树包含重复的资料路径")
            if not matches:
                raise DocsError("source_missing", "所选版本缺少明确的资料路径")
            mode, object_id = matches[0]
            if index < len(components) - 1:
                if mode not in (b"40000", b"040000"):
                    raise DocsError("source_type", "资料路径包含链接或非目录对象")
                tree_id = object_id
            else:
                if mode not in (b"100644", b"100755"):
                    raise DocsError("source_type", "资料只接受普通文件，不接受链接或子模块")
                return object_id
        raise DocsError("source_missing", "资料路径为空")

    def collection(self):
        with self._lock:
            if not self._pointer.exists():
                return {"collection_id": self.collection_id, "active_snapshot": None,
                        "scope": [], "source_commit": None}
            value = read_json(self._pointer)
            if (not isinstance(value, dict) or value.get("collection_id") != self.collection_id
                    or not isinstance(value.get("active_snapshot"), str)
                    or not _ID.fullmatch(value["active_snapshot"])):
                raise DocsError("state_corrupt", "资料集合状态身份不一致", 503)
            manifest = self.load_snapshot(value["active_snapshot"])["manifest"]
            if (value.get("scope") != manifest["scope"]
                    or value.get("source_commit") != manifest["source_commit"]):
                raise DocsError("state_corrupt", "资料集合版本／范围不一致", 503)
            return value

    def _commit_tree(self, commit):
        if (not isinstance(commit, str) or not commit or len(commit) > 200
                or commit.startswith("-") or any(ord(character) < 32 for character in commit)):
            raise DocsError("invalid_commit", "请指定明确的Git提交／引用")
        context = self._repository()
        source_commit = self._git(context, ["rev-parse", "--verify", "--end-of-options",
                                            commit + "^{commit}"]).strip().decode("ascii")
        raw_commit = self._object(context, source_commit, "commit", 1024 * 1024)
        match = re.match(rb"tree ([0-9a-f]{40}|[0-9a-f]{64})\n", raw_commit)
        if not match:
            raise DocsError("git_object", "Git提交没有明确的根树")
        return context, source_commit, match.group(1).decode("ascii")

    def _read_markdown(self, context, tree_id, scope, *, allow_missing=False):
        files, missing, selected = [], [], []
        trees = {}  # One immutable commit per read, never reused across inspections.
        for path in scope:
            try:
                selected.append((path, self._blob_id(context, tree_id, path, trees)))
            except DocsError as error:
                if not allow_missing or error.code != "source_missing":
                    raise
                missing.append(path)
        blobs = self._objects(context, [oid for _, oid in selected], "blob",
                              self.limits.max_file_bytes, self.limits.max_total_bytes)
        for (path, blob_id), raw in zip(selected, blobs):
            try:
                text = raw.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
            except UnicodeError as error:
                raise DocsError("source_encoding", "资料必须为UTF-8 Markdown") from error
            if "\0" in text:
                raise DocsError("source_encoding", "资料包含非文本NUL字节")
            files.append((path, blob_id, raw, text))
        return files, missing

    def _updated_at(self, context, commit, paths):
        """Optional commit time for the selected paths. A partial history gives no reliable date."""
        if not paths:
            return None
        try:
            if self._git(context, ["rev-parse", "--is-shallow-repository"]).strip() != b"false":
                return None
            raw = self._git(context, ["--literal-pathspecs", "rev-list", "-1", "--timestamp",
                                      commit, "--", *paths])
            timestamp, _ = raw.split()
            return datetime.fromtimestamp(int(timestamp), timezone.utc).astimezone().isoformat(timespec="minutes")
        except (ValueError, OverflowError, OSError):
            return None

    def inspect(self, commit, paths, *, allow_missing=False):
        """Compare committed bytes without allocating a snapshot or changing the active collection."""
        with self._lock:
            scope = _paths(paths, self.limits.max_files)
            context, oid, tree = self._commit_tree(commit)
            files, missing = self._read_markdown(context, tree, scope, allow_missing=allow_missing)
            hashes = {path: digest(raw) for path, _, raw, _ in files}
            return {"source_commit": oid, "paths": list(hashes), "missing_paths": missing, "hashes": hashes,
                    "updated_at": self._updated_at(context, oid, list(hashes))}

    def recommendation(self):
        """Read the configured starter list at one pinned HEAD, without writing."""
        with self._lock:
            scope = _paths(_RECOMMENDED_PATHS, self.limits.max_files)
            context, source_commit, tree_id = self._commit_tree("HEAD")
            files, missing = self._read_markdown(context, tree_id, scope, allow_missing=True)
            if not files:
                raise DocsError("recommendation_empty", "当前Git提交没有可用的推荐Markdown资料，请手动选择文件")
            return {"source_commit": source_commit, "paths": [item[0] for item in files],
                    "missing_paths": missing}

    def build_snapshot(self, commit, paths, *, expected_snapshot=None, publish=True):
        """Prepare an immutable version; optionally CAS the standalone pointer.

        The application uses publish=False after checking its authorized scope,
        then atomically publishes snapshot and conversation in its own state.
        """
        with self._lock:
            scope = _paths(paths, self.limits.max_files)
            if publish:
                current = self.collection()
                if current["active_snapshot"] != expected_snapshot:
                    raise DocsError("snapshot_conflict", "资料版本已变化，请重新确认刷新目标", 409)
                if current["active_snapshot"] and scope != current["scope"]:
                    raise DocsError("scope_change", "刷新不能静默改变已授权文件范围", 403)
            elif expected_snapshot is not None:
                raise DocsError("snapshot_contract", "只准备快照时，活动版本校验由资料服务负责")
            context, source_commit, tree_id = self._commit_tree(commit)
            source_files, _ = self._read_markdown(context, tree_id, scope)
            files, texts = [], {}
            for path, blob_id, raw, text in source_files:
                file_id = digest({"path": path})
                files.append(dict(file_id=file_id, path=path, blob_id=blob_id,
                                  raw_sha256=digest(raw), text_sha256=digest(text.encode("utf-8")),
                                  byte_count=len(text.encode("utf-8")), raw_byte_count=len(raw),
                                  line_count=len(text.split("\n"))))
                texts[file_id] = text
            identity = dict(schema_version=1, collection_id=self.collection_id,
                            source_commit=source_commit, scope=scope, scope_digest=digest(scope),
                            rules_version=_RULES, budgets=self.limits.snapshot(), files=files)
            snapshot_id = digest(identity)
            manifest = dict(identity, snapshot_id=snapshot_id, manifest_digest=snapshot_id)
            checked_path(self._snapshots).mkdir(parents=True, exist_ok=True)
            target = self._snapshots / snapshot_id
            if target.exists():
                self.load_snapshot(snapshot_id)
            else:
                count = sum(1 for value in self._snapshots.iterdir()
                            if _ID.fullmatch(value.name) and value.is_dir())
                if count >= self.limits.max_snapshots:
                    raise DocsError("snapshot_limit", "保留快照已达上限；旧版本仍可查看", 409)
                staging = Path(tempfile.mkdtemp(prefix=".building-", dir=self._snapshots))
                try:
                    (staging / "files").mkdir()
                    for file_id, text in texts.items():
                        with (staging / "files" / (file_id + ".txt")).open("x", encoding="utf-8",
                                                                               newline="\n") as stream:
                            stream.write(text)
                            stream.flush()
                            os.fsync(stream.fileno())
                    atomic_json(staging / "manifest.json", manifest)
                    checked_path(target)
                    os.replace(staging, target)
                finally:
                    if staging.exists():
                        shutil.rmtree(staging)
            # The immutable version is complete before changing any active pointer.
            if publish:
                atomic_json(self._pointer, dict(collection_id=self.collection_id,
                                               active_snapshot=snapshot_id, scope=scope,
                                               source_commit=source_commit))
            return manifest

    def load_snapshot(self, snapshot_id):
        if not isinstance(snapshot_id, str) or not _ID.fullmatch(snapshot_id):
            raise DocsError("snapshot_missing", "资料快照标识无效", 404)
        root = checked_path(self._snapshots / snapshot_id)
        try:
            manifest = read_json(root / "manifest.json")
        except FileNotFoundError as error:
            raise DocsError("snapshot_missing", "资料快照不存在", 404) from error
        if not isinstance(manifest, dict):
            raise DocsError("state_corrupt", "资料快照清单损坏", 503)
        identity = {key: value for key, value in manifest.items()
                    if key not in ("snapshot_id", "manifest_digest")}
        if (manifest.get("schema_version") != 1 or manifest.get("rules_version") != _RULES
                or manifest.get("snapshot_id") != snapshot_id
                or manifest.get("manifest_digest") != snapshot_id or digest(identity) != snapshot_id
                or manifest.get("collection_id") != self.collection_id
                or not isinstance(manifest.get("source_commit"), str)
                or not _OID.fullmatch(manifest["source_commit"])):
            raise DocsError("state_corrupt", "资料快照清单身份或摘要不一致", 503)
        try:
            frozen = Limits(**manifest["budgets"])
            scope = _paths(manifest["scope"], frozen.max_files)
        except (KeyError, TypeError, ValueError) as error:
            raise DocsError("state_corrupt", "资料快照预算／范围损坏", 503) from error
        records = manifest.get("files")
        if (scope != manifest["scope"] or digest(scope) != manifest.get("scope_digest")
                or not isinstance(records, list) or len(records) != len(scope)):
            raise DocsError("state_corrupt", "资料快照文件范围不一致", 503)
        loaded, total = [], 0
        for record, path in zip(records, scope):
            if (not isinstance(record, dict) or record.get("path") != path
                    or record.get("file_id") != digest({"path": path})
                    or type(record.get("byte_count")) is not int
                    or not 0 <= record["byte_count"] <= frozen.max_file_bytes
                    or type(record.get("raw_byte_count")) is not int
                    or not 0 <= record["raw_byte_count"] <= frozen.max_file_bytes
                    or not isinstance(record.get("blob_id"), str)
                    or not _OID.fullmatch(record["blob_id"])):
                raise DocsError("state_corrupt", "资料快照文件身份损坏", 503)
            total += record["raw_byte_count"]
            if total > frozen.max_total_bytes:
                raise DocsError("state_corrupt", "资料快照超过原预算", 503)
            target = checked_path(root / "files" / (record["file_id"] + ".txt"))
            try:
                if target.stat().st_size != record["byte_count"]:
                    raise DocsError("state_corrupt", "资料快照原文大小不一致", 503)
                raw = target.read_bytes()
                text = raw.decode("utf-8")
            except (FileNotFoundError, UnicodeError) as error:
                raise DocsError("state_corrupt", "资料快照原文缺失或编码错误", 503) from error
            if (digest(raw) != record.get("text_sha256") or "\r" in text or "\0" in text
                    or len(text.split("\n")) != record.get("line_count")):
                raise DocsError("state_corrupt", "资料快照原文与清单不一致", 503)
            loaded.append(dict(record, text=text))
        return {"manifest": manifest, "files": loaded}

    def read_source(self, snapshot_id, file_id, start_line, end_line):
        snapshot = self.load_snapshot(snapshot_id)
        for file in snapshot["files"]:
            if file["file_id"] != file_id:
                continue
            if (type(start_line) is not int or type(end_line) is not int
                    or not 1 <= start_line <= end_line <= file["line_count"]):
                raise DocsError("source_range", "资料引用行范围无效")
            return dict(snapshot_id=snapshot_id, source_commit=snapshot["manifest"]["source_commit"],
                        file_id=file_id, path=file["path"], blob_id=file["blob_id"],
                        start_line=start_line, end_line=end_line,
                        text="\n".join(file["text"].split("\n")[start_line - 1:end_line]))
        raise DocsError("source_missing", "资料引用文件不存在", 404)
