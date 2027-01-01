"""Build the Windows x64 folder from reviewed sources and an offline dependency tree."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile


ROOT = Path(__file__).absolute().parents[1]
VERSION = "0.3.6"
# Pins name individual files. Updating the reviewed dependency set is explicit.
PINS_SHA256 = "811ac9e8f5bf7b5de4461057acf4b57668e35b738c8d36e412ece4b189e6c52b"
STAMP = b"__COAGENT_MANIFEST_SHA256__"

# Include the separate backend, command-line helpers and dynamically loaded
# integrations. Never discover Python sources from a user's working directory.
_MODULES = {
    "adapters": """chat_runtime cli_candidates cli_permissions codex_desktop codex_diagnostics
        codex_git_root corrected_text deepseek_command dsh_planning grok_adapter grok_diagnostics
        model_catalog model_selection parallel_policy structured_output web_backends
        workspace_files workspace_files_windows member_files member_commit_windows""",
    "agents": "agent_registry capability_probe model_settings",
    "api_chat": "history policy provider service vault",
    "collaboration": """attempt_identity collaboration_actions collaboration_batches
        collaboration_entry collaboration_http collaboration_invitation collaboration_lifecycle
        collaboration_protocol collaboration_service correction interrupted_receipts production_deadline recovery_closure
        read_summary result_order result_slot review_results retry_coordinator stop_impact structured_entry waiting_scope member_scope project_specs task_files managed_receipts
        send_intent""",
    "delivery": """actions branch branch_backup channel journal local local_guard local_txn
        merge_check policy reader remote remote_auth remote_history repair_agent repair_checks
        repair_files repair_imports service stdio_tool watch watch_reader watch_recovery watch_store""",
    "desktop": """activation child continuity controller diagnostics dialogs embedded events existing focus
          install maintenance navigation notices panels picker profile readout settings settings_ui setup shell
        shutdown tray workspace components first_run member_auth member_packages member_ui members
        member_channel member_command member_dsh package_layout project_access result_dsh result_stdio result_trial upgrade welcome""",
    "documents": """answers budgets catalog common conversation curated daily generation
        native_policy retrieval service source startup""",
    "execution": """admission_retry execution_inspection execution_runtime execution_tracking
        local_directory managed_process migration_barrier preflight_evidence progress_stream
        recovery service_instance stop_scope stop_start_arbitration web_runs""",
    "mcp": "bridge",
    "prompts": "context routing",
    "storage": "database_schema schema_definition web_store shared_rooms send_facts",
    "web": """delivery_http delivery_panel delivery_watch_panel docs_http docs_page model_http
        page routes stop_http text_chat_http transport""",
    "workers": "dispatch result",
}


def program_files():
    yield from (
        "desktop_client.pyw", "web_chat.py", "agent_bridge.py", "dsh-headless-auth.patch.yml",
        "workbench/__init__.py", "workbench/desktop/coagent.ico",
        "workbench/adapters/dsh_progress.patch.json", "workbench/adapters/dsh_progress_bridge.mjs",
        "workbench/web/mermaid/frame.html", "workbench/web/mermaid/render.js",
        "workbench/web/mermaid/mermaid-11.12.2.min.js", "workbench/web/mermaid/LICENSE",
    )
    for package, names in _MODULES.items():
        for module in ["__init__", *names.split()]:
            yield f"workbench/{package}/{module}.py"


def _digest(content):
    return hashlib.sha256(content).hexdigest()


def _check(path, *, directory):
    info = path.lstat()
    valid = (stat.S_ISDIR(info.st_mode) if directory
             else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    if not valid or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"不支持链接、重解析点或非常规文件：{path.name}")
    return info


def _folder(path):
    if path.drive.startswith("\\\\"):
        raise ValueError("请使用本机普通目录。")
    if os.name == "nt":
        import ctypes
        drive_type = ctypes.WinDLL("kernel32", use_last_error=True).GetDriveTypeW
        drive_type.argtypes, drive_type.restype = [ctypes.c_wchar_p], ctypes.c_uint
        if drive_type(path.anchor) != 3:  # DRIVE_FIXED excludes mapped network drives.
            raise ValueError("请使用本机固定磁盘。")
    for parent in reversed(path.parents):
        _check(parent, directory=True)
    return _check(path, directory=True)


def _read(root, name):
    # Names come exclusively from the source list or the pinned dependency map.
    path = root / name
    for component in reversed(Path(name).parents):
        _check(root / component, directory=True)
    before = _check(path, directory=False)
    with path.open("rb") as stream:
        if not os.path.samestat(before, os.fstat(stream.fileno())):
            raise ValueError(f"打开时文件已替换：{name}")
        data = stream.read()
    after = _check(path, directory=False)
    if (not os.path.samestat(before, after) or before.st_mtime_ns != after.st_mtime_ns
            or len(data) != before.st_size or len(data) != after.st_size):
        raise ValueError(f"读取时文件已变化：{name}")
    return data


def _contents(root, deps):
    raw = _read(root, "tools/desktop-deps.json").replace(b"\r\n", b"\n")
    if _digest(raw) != PINS_SHA256:
        raise ValueError("桌面依赖清单与已核对版本不符。")
    for name, expected in json.loads(raw).items():
        data = _read(deps, name)
        if _digest(data) != expected:
            raise ValueError(f"桌面依赖内容不符：{name}")
        yield "deps/" + name, data
    for name in program_files():
        yield name, _read(root, name)


def _write(folder, name, content):
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(content)


def _verify(folder, expected):
    """Only publish a complete, ordinary tree matching the bytes just staged."""
    directories = {parent for name in expected for parent in Path(name).parents}
    _folder(folder)
    pending = [folder]
    while pending:
        directory = pending.pop()
        for path in directory.iterdir():
            relative = path.relative_to(folder)
            if relative in directories:
                _check(path, directory=True)
                pending.append(path)
            else:
                name = relative.as_posix()
                if name not in expected or _digest(_read(folder, name)) != expected.pop(name):
                    raise ValueError("组包期间内容已变化。")
    if expected:
        raise ValueError("组包期间文件丢失。")


def build(deps, output):
    """Publish a new directory on the same volume. No install, imports or network."""
    root, deps, output = (Path(os.path.abspath(path)) for path in (ROOT, deps, output))
    parent = _folder(output.parent)
    if os.name == "nt" and os.path.isreserved(output.name):
        raise ValueError("请使用有效的输出目录名。")
    if os.path.lexists(output):
        raise FileExistsError("输出位置已存在，请改用新目录。")
    _folder(root)
    _folder(deps)
    setup = _read(root, "tools/desktop_setup.pyw")
    if setup.count(STAMP) != 1:
        raise ValueError("安装入口必须保留唯一的清单摘要占位符。")

    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".coagent-") as temp:
        package = Path(temp) / "package"
        files = {}
        for name, content in _contents(root, deps):
            _write(package / "app", name, content)
            files[name] = _digest(content)
        manifest = {"format": 1, "version": VERSION, "files": files}
        raw = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        entry = setup.replace(STAMP, _digest(raw).encode("ascii"))
        _write(package, "manifest.json", raw)
        _write(package, "setup.pyw", entry)
        expected = {"app/" + name: digest for name, digest in files.items()}
        _verify(package, {**expected, "manifest.json": _digest(raw), "setup.pyw": _digest(entry)})
        if not os.path.samestat(parent, _folder(output.parent)) or os.path.lexists(output):
            raise ValueError("组包期间输出位置已变化。")
        # Windows rename fails if another process created the destination.
        package.rename(output)
    return _digest(raw)


def main():
    parser = argparse.ArgumentParser(description="生成 CoAgent Windows x64 本机离线包。")
    parser.add_argument("--deps", required=True, type=Path, help="已准备的独立桌面依赖目录")
    parser.add_argument("--output", required=True, type=Path, help="尚不存在的输出目录")
    options = parser.parse_args()
    try:
        checksum = build(options.deps, options.output)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"CoAgent {VERSION} · manifest.json SHA-256 {checksum}")


if __name__ == "__main__":
    main()
