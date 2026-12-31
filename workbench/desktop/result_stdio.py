"""Stdio adapter. Only the host can choose an endpoint and role."""
import sys
from pathlib import Path


def main():
    if not (sys.flags.isolated and sys.dont_write_bytecode and len(sys.argv) == 5):
        raise SystemExit(2)
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from workbench.adapters import member_files
    from workbench.collaboration.result_slot import spec, ROLES
    from workbench.desktop.result_trial import supported
    _, address, agent, role, mode = sys.argv
    if (not supported(agent) or role not in ROLES or
            mode != ('read_result' if role == 'collaborator' else 'result')):
        raise SystemExit(2)
    tools = list(member_files._tools(False)) if mode == 'read_result' else []
    tools.append(spec(role, agent))
    member_files.serve(None, None, mode, address, tool_list=tools)


if __name__ == '__main__':
    main()

