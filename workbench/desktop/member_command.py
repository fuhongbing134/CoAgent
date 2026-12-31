"""D13: build ordinary commands from admitted, per-project desktop member grants."""
import json
from pathlib import Path
import re

from workbench.adapters import parallel_policy as policy
from workbench.documents.common import checked_path
from . import member_dsh
from .member_auth import check_home
from .member_packages import DEEPSEEK, MemberError


CAPABILITIES = {"codex": ("none", "read", "write"), "grok": ("none", "read", "write"),
                DEEPSEEK: ("none", "read", "write")}
_SERVER = "workbench_files"
_TOOLS = {"read": ["read_file"], "write": ["read_file", "create_file", "edit_file"]}
_BLOCKED = "无法确认本次工具权限，已停止启动。"


def _require(condition):
    if not condition:
        raise MemberError(_BLOCKED)


def _probe(exe, args, cwd, env):
    return policy._probe(exe, args, cwd, env, lambda: False)


def _codex(command, env, project, work, files, broker):
    # Reconstruct, never append to inherited sandbox or profile switches.
    exe = command[0]
    _require(command[1:3] == ["exec", "--sandbox"] and command[3] in {"workspace-write", "read-only"}
             and command[4:6] == ["--cd", str(project)] and command[-1] == "-")
    _require(not broker or command[3] == "workspace-write" or files == "read")
    tail = command[6:-1]
    resume = tail[:1] == ["resume"]
    if resume:
        _require(bool(re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9._-]*", tail[-1])))
    _require(len(tail) == (6 if resume else 4)
             and tail[int(resume):int(resume)+3] == ["--json", "--skip-git-repo-check", "--output-last-message"]
             and Path(tail[3 + int(resume)]).is_absolute())
    root = work.parent
    metadata = root / "metadata"
    metadata.mkdir()
    clean = dict(env, CODEX_HOME=str(metadata))
    catalog = policy._restricted_catalog(exe, metadata, clean, lambda: False, root)
    active = policy._features(_probe(exe, ["features", "list"], metadata, clean))
    args = [part for key, enabled in active.items() if enabled and key != "sqlite"
            for part in ("--disable", key)]
    for setting in (*policy.CODEX_01773_CONFIG, 'web_search="disabled"', 'sandbox_mode="read-only"',
                    'cli_auth_credentials_store="file"', 'check_for_update_on_startup=false',
                    "model_catalog_json=" + json.dumps(str(catalog))):
        args.extend(("-c", setting))
    if broker:
        settings = dict(command=broker[0], args=broker[1:], enabled=True, required=True,
                        startup_timeout_sec=30, tool_timeout_sec=55, enabled_tools=_TOOLS[files])
        # Only the tools named by this grant are approved. Keep Codex's own
        # reviewer and sandbox for all other operations.
        for tool in _TOOLS[files]:
            settings[f"tools.{tool}.approval_mode"] = "approve"
        for key, value in settings.items():
            args.extend(("-c", f"mcp_servers.{_SERVER}.{key}=" + json.dumps(value)))
    effective = policy._features(_probe(exe, [*args, "features", "list"], metadata, clean))
    _require(all(not v or k in policy.CODEX_REMAINING | {"sqlite"} for k, v in effective.items()))
    servers = policy._servers(_probe(exe, [*args, "mcp", "list", "--json"], metadata, clean))
    _require(servers == ({_SERVER: True} if broker else {}))
    return [exe, *args, "exec", "--ignore-user-config", "--ignore-rules", "--sandbox", "read-only",
            "--cd", str(work), *tail, "-"]


def _grok(command, env, project, work, files, broker):
    _require(command[1] == "--prompt-file" and Path(command[2]).is_absolute()
             and command[3:9] == ["--output-format", "streaming-json", "--cwd", str(project),
                                   "--permission-mode", "dontAsk"])
    _require(not broker or "--deny" not in command)
    # Drop the existing workspace file profile, all native tools and any model
    # overrides. Preserve only the actual prompt file and a validated resume id.
    exe = command[0]
    args = [exe, *command[1:6], str(work), "--permission-mode", "dontAsk",
            "--disable-web-search", "--no-subagents", "--tools=search_tool,use_tool"]
    if "--resume" in command:
        session = command[command.index("--resume") + 1]
        _require(bool(re.fullmatch(r"[a-zA-Z0-9][\w.-]*", session)))
        args.extend(("--resume", session))
    env.update(policy._grok_environment(env))
    inspection = dict(env, GROK_FOLDER_TRUST="0")
    report = _probe(exe, ["inspect", "--json"], work, inspection)
    policy._grok_empty(report, inspection)
    if broker:
        profile = work.parent / "managed-files.md"
        server = {_SERVER: {"command": broker[0], "args": broker[1:]}}
        with profile.open("x", encoding="utf-8") as out:
            out.write("---\nname: managed-files\ndescription: Controlled project file operations\n"
                      "mcpServers: " + json.dumps([server]) + "\n---\n"
                      "Use only workbench_files for authorized project access. "
                      "When a file operation is required, call search_tool with the server name "
                      "and operation (e.g. workbench_files read_file). If the tool is missing "
                      "and status is partial, the connection is pending. You may repeat only "
                      "that lookup once before execution. If still missing, report the blocker. "
                      "Discovery does not read a file. Call use_tool with the returned tool_name "
                      "and matching tool_input. Never retry a failed or uncertain operation.\n")
        args.extend(("--agent", str(profile)))
        for tool in _TOOLS[files]:
            args.extend(("--allow", f"MCPTool({_SERVER}__{tool})"))
    else:
        # This release treats an empty or unknown allow-list as *all tools*.
        # Select known built-ins, then explicitly remove those two as well.
        args.extend(("--disallowed-tools=search_tool,use_tool", "--deny", "*"))
    # Grok Build 1.0.77 counts the first attempt. Limit each inference step
    # to one retry and prevent the outer turn from starting a new group.
    env.update(GROK_MAX_RETRIES="2", GROK_TURN_TRANSIENT_RETRY="false")
    return args


def _deepseek(command, env, work, files, broker, contract=None):
    _require(command[:1] and command[1:3] == ["--profile", "headless"] and command[-1] == "-")
    tail = command[command.index("--json"):]
    _require(tail == ["--json", "-"] or
             (len(tail) == 4 and tail[1] == "--session-id" and re.fullmatch(r"[\w][\w.-]*", tail[2])))
    env["DSH_PERMISSION_MODE"] = "read-only"
    root = Path(env["TEMP"])
    home = checked_path(Path(env["DSH_HOME"]))
    # The vendor requires the original cwd to resume. Keep it empty and
    # account-specific. The accepted permission manifest remains per invocation.
    check_home(DEEPSEEK, home.parent)
    session = checked_path(home.parent / "work")
    _require(not session.is_relative_to(Path(env["TEMP"])))
    session.mkdir(exist_ok=True)
    _require(not any(session.iterdir()))
    base = [command[0], "--profile", "headless", "--patch", str(root / "policy.json")]
    if contract is None:
        base = member_dsh.prepare(base, work, env, home, _TOOLS.get(files), broker)
    else:
        from . import result_dsh
        base = member_dsh.prepare(base, work, env, home, contract.tools, broker, bridge=result_dsh._BRIDGE)
    return [*base, "--permission-mode", "read-only", "--approval-policy", "never", *tail]


def restrict(agent, command, environment, project: Path, files, broker: list[str] | None, *, contract=None) -> list[str]:
    """The caller pins the executable and owns one fresh temporary root per run."""
    _require(files in CAPABILITIES.get(agent, ()))
    if contract is not None:
        from .result_trial import broker_command
        _require(agent == contract.agent == DEEPSEEK and files == ('read' if contract.reads else 'none')
                 and isinstance(broker, list) and len(broker) == 8 and isinstance(broker[4], str)
                 and broker == broker_command(broker[4], contract))
    elif broker is not None:
        _require(isinstance(broker, list) and broker and Path(broker[0]).is_absolute()
                 and all(isinstance(arg, str) and "\0" not in arg for arg in broker)
                 and files != 'none' and len(broker) >= 4 and broker[-1] == files and Path(broker[-3]) == project)
    else:
        _require(files == 'none')
    work = checked_path(Path(environment["TEMP"]) / "work")
    _require(not work.is_relative_to(project))
    work.mkdir(exist_ok=True)
    _require(not any(work.iterdir()))
    if agent == "codex":
        return _codex(command, environment, project, work, files, broker)
    if agent == "grok":
        return _grok(command, environment, project, work, files, broker)
    return _deepseek(command, environment, work, files, broker, contract)
