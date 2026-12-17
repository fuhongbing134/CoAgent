"""Pin shared chat at process startup. C2's independently pinned CLI is untouched."""
from pathlib import Path
import os
import subprocess
import sys

from .codex_desktop import inspect_registered

# Set once by the service entry point before any request threads exist.
_desktop = None
_desktop_issue = ''


def desktop_candidate():
    if sys.platform != 'win32':
        return None
    # Never execute project-provided PowerShell or append untrusted text to the command.
    shell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    try:
        info = subprocess.run([
            str(shell), '-NoProfile', '-NonInteractive', '-Command',
            "[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
            "(Get-AppxPackage -Name OpenAI.Codex | Where-Object { $_.PublisherId -eq '2p2nqsd0c76g0' "
            "-and $_.SignatureKind -eq 'Store' -and -not $_.IsDevelopmentMode -and $_.Status -eq 'Ok' } "
            "| Select-Object -First 1).InstallLocation",
        ], capture_output=True, check=True, timeout=6, encoding='utf-8-sig',
            creationflags=subprocess.CREATE_NO_WINDOW)
        location = Path(info.stdout.strip())
        if location.is_absolute():
            expected = location.resolve(strict=True) / 'app/resources/codex.exe'
            if expected.resolve(strict=True) == expected and expected.is_file():
                return str(expected)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def registered_desktop():
    return _desktop


def picker_issue(command):
    if not command:
        return '未找到 Codex 程序，请核对安装位置和 CODEX_CLI 后重启工作台。'
    if _desktop and not _desktop.matches(command):
        return 'Codex 程序已变化，请重启工作台重新识别。已保存的选择不会自动更改。'
    return _desktop_issue or '此程序未通过普通自选检查。请核对 Codex 桌面安装和 CODEX_CLI，或恢复默认。'


def pin_chat_cli(resolve, environ):
    """Respect overrides. Probe only the executable resolved from the Store registration."""
    from .model_selection import capability
    from .parallel_policy import verified_binary
    global _desktop, _desktop_issue
    _desktop, _desktop_issue = None, ''
    configured = environ.get('CODEX_CLI', '').strip()
    current = resolve()
    if configured and (not current or Path(current).name.lower() != 'codex.exe'):
        return current
    candidate = desktop_candidate()
    if candidate:
        try:
            if configured and Path(current).resolve(strict=True) != Path(candidate):
                return current
            version, selectable = capability('codex', candidate)
            if selectable or version == '0.173.0-alpha.4.1':
                # Preserve both historical builds, including the default-only one.
                current = candidate
            elif (not configured and environ.get('AGENT_R6_READONLY_PARALLEL') == '1'
                  and current and verified_binary('codex', current)):
                # Keep an existing restricted route ahead of a chat-only upgrade.
                pass
            else:
                _desktop = inspect_registered(candidate)
                current = candidate
        except (OSError, ValueError, RuntimeError):
            _desktop_issue = '未通过 Codex 桌面版的离线版本、参数或目录检查。请检查安装后重启，或恢复默认。'
    if current and not configured:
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
