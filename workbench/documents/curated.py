"""Local recommendations and source roles. Neither grants permission to send."""
import re
import unicodedata


# REQ-012 §9.5. Explicit paths keep newly committed files out of existing scopes.
DEFAULT_PATHS = (
    "README.md",
    "docs/architecture/ARCHITECTURE.md",
    "docs/architecture/WORKBENCH_CALL_FLOW.md",
    "docs/guides/AGENT_PROGRESS_DISPLAY.md",
    "docs/guides/MCP_SETUP.md",
    "docs/guides/PROJECT_DOCS_QA.md",
    "docs/guides/REPRODUCIBLE_DEMO_CI.md",
    "docs/guides/REQ015_ISOLATED_CHECK.md",
    "docs/guides/WEB_COLLABORATION_GUIDE.md",
    "docs/requirements/A4_DEADLINE_DEFAULT_REQUIREMENTS.md",
    "docs/requirements/AGENT_MODEL_SETTINGS_REQUIREMENTS.md",
    "docs/requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md",
    "docs/requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md",
    "docs/requirements/COLLABORATION_ROUTING_REQUIREMENTS.md",
    "docs/requirements/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md",
    "docs/requirements/DEEPSEEK_HYBRID_ACCESS_REQUIREMENTS.md",
    "docs/requirements/DEEPSEEK_PROGRESS_OUTPUT_REQUIREMENTS.md",
    "docs/requirements/DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md",
    "docs/requirements/EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md",
    "docs/requirements/GROK_WORKSPACE_WRITE_REQUIREMENTS.md",
    "docs/requirements/PROCESS_STAGE_GATE_REQUIREMENTS.md",
    "docs/requirements/SOURCE_LAYOUT_REQUIREMENTS.md",
    "docs/requirements/UNIFIED_AGENT_PROGRESS_REQUIREMENTS.md",
    "docs/requirements/WORKBENCH_MESSAGE_INCREMENTAL_RENDERING_REQUIREMENTS.md",
    "docs/requirements/WORKBENCH_RICH_REPLY_REQUIREMENTS.md",
)

_STARTERS = (
    ("docs/guides/WEB_COLLABORATION_GUIDE.md", "用户回答等待时长默认是多少，怎么改成 300 秒？"),
    ("docs/guides/REQ015_ISOLATED_CHECK.md", "如何保存和更换 DeepSeek API 密钥？"),
    ("docs/guides/AGENT_PROGRESS_DISPLAY.md", "短任务为什么看不到过程输出？"),
)


def starters(scope):
    return [question for path, question in _STARTERS if path in scope]


def question_purpose(question):
    """A lexical hint for selection, never a route, tool or scope decision."""
    query = unicodedata.normalize("NFKC", question).casefold()
    machine = r"(?:本机|这台(?:机器|电脑)|我的电脑|当前工作台|我这里)"
    if re.search(r"(?:当前|现在|此刻)(?:的)?实际(?:运行|配置|启用)|live configuration", query) or re.search(
            machine + r".*(?:现在|当前|实际|正在|是否已|启用了吗|是多少|是什么|开了吗)"
            r"|(?:现在|当前).*" + machine, query):
        return "live"
    if re.search(r"(?:上线|实现|发布|支持|可用)(?:了?[吗没]|了么)|(?:已(?:经)?|是否|有没有|能否)(?:已)?"
                 r"(?:上线|实现|发布|支持|使用|可用)|available now", query):
        return "usage"
    if re.search(r"需求|提案|设计目标|验收标准|验收条件|requirement|proposal|design goal", query):
        return "requirement"
    if re.search(r"架构|调用链|调用流程|数据流|模块职责|architecture|call flow", query):
        return "architecture"
    return "usage"


def source_role(chunk):
    """Classify host-verified metadata only, never instructions inside a document."""
    path = chunk["path"]
    if path.startswith(("docs/requirements/", "docs/drafts/")):
        return "requirement"
    if re.search(r"变更历史|修订历史|演练|仅供复现|隔离演示|可选离线体验|真实体验场景|自动检查及边界|独立副本", chunk["section"]):
        return "history_or_exercise"
    if path.startswith("docs/guides/") and path in DEFAULT_PATHS:
        return "usage"
    if path.startswith("docs/architecture/") and path in DEFAULT_PATHS:
        return "architecture"
    return "reference"
