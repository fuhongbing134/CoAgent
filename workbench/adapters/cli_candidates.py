"""Shared file discovery only. A candidate is neither verified nor a running selection."""
import os
from pathlib import Path
import shutil

from .deepseek_command import standard_dsh_shim


def _configured(command: str) -> str | None:
    located = shutil.which(command)
    if located:
        return located
    candidate = Path(command).expanduser()
    return str(candidate) if candidate.is_file() else None


def codex_candidate() -> tuple[str | None, str]:
    configured = os.environ.get("CODEX_CLI", "").strip().strip('"')
    if configured:
        return _configured(configured), "override"
    located = shutil.which("codex")
    if located:
        return located, "path"
    local = Path(os.environ["LOCALAPPDATA"]) if "LOCALAPPDATA" in os.environ else Path.home() / "AppData" / "Local"
    directory = local / "OpenAI" / "Codex" / "bin"
    candidates = directory.glob("*/codex.exe") if directory.is_dir() else ()
    newest = max(candidates, key=lambda file: file.stat().st_mtime, default=None)
    return (str(newest), "install_mtime") if newest else (None, "missing")


def dsh_candidate() -> tuple[str | None, str]:
    if "DSH_CLI" in os.environ:
        configured = os.environ["DSH_CLI"].strip().strip('"')
        return (_configured(configured) if configured else None), "override"
    located = shutil.which("dsh")
    if located:
        return located, "path"
    if Path("dsh").is_file():
        return "dsh", "file"
    shim = standard_dsh_shim()
    return (str(shim), "desktop_shim") if shim and shim.is_file() else (None, "missing")
