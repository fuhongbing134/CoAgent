"""Pin shared chat at process startup. C2's independently pinned CLI is untouched."""
from pathlib import Path
import os
import subprocess
import sys


def desktop_candidate():
    if sys.platform != 'win32':
        return None
    # Never execute project-provided PowerShell or append untrusted text to the command.
    shell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        info = subprocess.run([
            str(shell), '-NoProfile', '-NonInteractive', '-Command',
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "(Get-AppxPackage -Name OpenAI.Codex | Where-Object { $_.PublisherId -eq '2p2nqsd0c76g0' } "
            "| Select-Object -First 1).InstallLocation",
        ], capture_output=True, check=True, timeout=6, encoding='utf-8-sig',
            creationflags=subprocess.CREATE_NO_WINDOW)
        location = Path(info.stdout.strip())
        if location.is_absolute():
            return str((location / 'app/resources/codex.exe').resolve(strict=True))
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def pin_chat_cli(resolve, environ):
    """Explicit operator choice wins. Never automatically promote an unknown build."""
    from .parallel_policy import verified_binary
    configured = environ.get('CODEX_CLI', '').strip()
    current = resolve()
    if configured:
        return current
    candidate = desktop_candidate()
    if candidate and verified_binary('codex', candidate):
        current = candidate
    if current:
        environ['CODEX_CLI'] = str(Path(current).resolve())
    return current


def parallel_status(enabled, codex, grok):
    """Preselection only. Actual launches still pass the full native policy."""
    from .parallel_policy import verified_binary
    if not enabled:
        return False, '未启用受限双路，按普通串行规则调度。'
    unsupported = [name for agent, name, path in (('codex', 'Codex', codex), ('grok', 'Grok', grok))
                   if not path or not verified_binary(agent, path)]
    if unsupported:
        return False, '、'.join(unsupported) + ' 缺失或版本未经 R6 验证。新任务按普通串行规则调度，不启用受限双路。'
    return True, '双路程序版本匹配，每次并行启动仍需校验只读权限和工具限制。'
