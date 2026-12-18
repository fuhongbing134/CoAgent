"""Requested CLI options shared by launchers and the capability description.

No path discovery, profile inspection or process launch belongs here.
"""

GROK_MODE = 'dontAsk'
GROK_TOOLS = ('Read', 'Grep', 'Bash', 'Write(./**)')
GROK_FILE_TOOL = 'MCPTool(workbench_files__*)'
GROK_GIT_TOOL = 'Bash(git *)'
GROK_GIT_BRANCH = 'feature/GitDiscussion'
GROK_NO_SUBAGENTS = '--no-subagents'
GROK_RESTRICTIONS = ('--deny', '*', '--disable-web-search')


def codex_permissions(sandbox: str, *, read_only: bool, profile_root: bool):
    """Return the requested options and the profile name used by diagnostics."""
    if read_only:
        return ['--sandbox', 'read-only'], None
    if profile_root:
        profile = 'step1-git'
        return ['-c', f'default_permissions="{profile}"'], profile
    return ['--sandbox', sandbox], None


def codex_root_notice(status: str) -> str:
    if status == 'registered':
        return '已登记一个 Codex Git 目录，普通调用仅精确匹配时请求 step1-git。'
    if status == 'invalid':
        return 'Codex Git 目录无效或无法核验，专项未启用。请核对本机固定盘目录后重启。'
    return '未指定 Codex Git 目录，普通调用不请求 step1-git。'


def codex_configuration(sandbox: str, root_status: str = 'unset') -> str:
    def options(*, read_only=False, profile_root=False):
        args, _ = codex_permissions(sandbox, read_only=read_only, profile_root=profile_root)
        return ' '.join(args)

    return (f'{codex_root_notice(root_status)}普通调用仅在登记目录路径和身份均匹配时请求 {options(profile_root=True)}，'
            f'未设置、无法确认或未命中时请求 {options()}。专门最终交付和受限双路优先请求 {options(read_only=True)}。'
            '实际权限取决于客户端及系统配置。')


def grok_configuration() -> str:
    return (f'各模式均请求 {GROK_MODE} 和 {GROK_NO_SUBAGENTS}。'
            f'普通调用允许 {"、".join(GROK_TOOLS)}，配置文件工具时附加 {GROK_FILE_TOOL}。'
            f'仅项目根目录的 {GROK_GIT_BRANCH} 分支另加 {GROK_GIT_TOOL}，普通 Bash 仍独立存在。'
            f'专门最终交付和受限双路不带普通放行项，改用 {" ".join(GROK_RESTRICTIONS)}。'
            '这些请求不能证明操作系统的实际权限。')
