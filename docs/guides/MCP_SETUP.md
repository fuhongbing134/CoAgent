# Codex、DeepSeek Harness 与 Grok 接入说明

示例说明：`<project-root>`为克隆后的项目根目录绝对路径；`<database-file>`为与MCP服务相同的SQLite文件完整路径，首次启动由服务初始化；TOML示例使用正斜杠；YAML示例的双引号字符串内，反斜杠写成两个反斜杠以转义，替换项目根目录时也须按此规则转义。占位符不能原样执行。

## Grok Build 接入补充（现行说明；初版形成于2026-11-01）

工作台调用 Grok CLI 与 MCP 消息桥是两条链路；CLI存在不证明桥接已登记。
Grok 启动命令可用 `GROK_CLI` 指定，否则检查PATH和用户目录 `.grok/bin/grok.exe`。
Web 工作台调用 Grok 时请求 `dontAsk` 和 `--no-subagents`。普通调用允许 `Read`、`Grep`、`Bash`、`Write(./**)`，配置文件接口时附加 `MCPTool(workbench_files__*)`。项目根目录在 `feature/GitDiscussion` 分支上还会附加 `Bash(git *)`，不收窄普通 Bash。专门最终交付和受限双路省略普通放行项，并请求 `--deny *` 与 `--disable-web-search`。负责人自行收口不自动套用专门交付限制。实际权限取决于客户端和系统，详见 [README 第 4 节](../../README.md#4-配置权限与数据)和[适配设计](../design/GROK_ADAPTATION_DESIGN.md)。

按[官方MCP说明](https://docs.x.ai/build/features/mcp-servers)，可在用户自己的 `~/.grok/config.toml` 中手动追加（不要覆盖已有配置）：

```toml
[mcp_servers.agent_bridge]
command = "<project-root>/.venv/Scripts/python.exe"
args = ["<project-root>/agent_bridge.py"]
env = { AGENT_BRIDGE_AGENT_ID = "grok", AGENT_BRIDGE_DB = "<project-root>/agent_bridge.db" }
```

确认本机路径后由用户配置；本轮不写用户配置，不查询真实登记状态。
重新加载后，在普通协作阶段调用register_agent，核对返回agent_id为grok，再测试两端收发。
最终交付阶段拒绝工具，不应依赖该阶段进行MCP注册。
隔离测试证明通用桥接支持grok身份，不代替真实MCP连接验收。
具体修正及验证范围见[适配设计](../design/GROK_ADAPTATION_DESIGN.md)。

这个本地 MCP 服务让多个 Agent 通过同一份 SQLite 消息记录互相登记、发消息和读取对话。它只共享通过消息桥发送的内容，不会读取双方完整的私有聊天记录。

## 1. 安装依赖

本节虚拟环境用于 MCP bridge，也可用于开发与单测；日常 Web 宿主使用已验证基础 Python，依赖检查与启动步骤统一见 [README](../../README.md#web-宿主与依赖)。这两种用途不要求共用同一 Python 启动路径。

在 PowerShell 进入项目根目录后运行（已有可用虚拟环境可跳过）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## 2. 将服务接入 Codex

需要从Codex客户端使用消息桥时，先核对已安装CLI的mcp命令，再追加配置：

```powershell
codex mcp add agent-bridge `
  --env "AGENT_BRIDGE_AGENT_ID=codex" `
  --env "AGENT_BRIDGE_DB=<project-root>\agent_bridge.db" `
  -- "<project-root>\.venv\Scripts\python.exe" "<project-root>\agent_bridge.py"
```

上面命令里的 Python 可执行文件应为：

```text
<project-root>\.venv\Scripts\python.exe
```

添加后重启 Codex 客户端，让它重新载入 MCP 配置。

## 3. 将服务接入 DeepSeek Harness

需要桌面profile接入桥时，安装 `@deepseek-ai/dsh-mcp-client` 并追加配置，以下为位置示例：

```text
~/.dsh\profiles\desktop\cordis.patch.yml
```

配置条目：

```yaml
- insert:
    - id: mcp-agent-bridge
      name: "@deepseek-ai/dsh-mcp-client"
      config:
        serverName: agent_bridge
        transport: stdio
        command: "<project-root>\\.venv\\Scripts\\python.exe"
        args:
          - "<project-root>\\agent_bridge.py"
        env:
          AGENT_BRIDGE_AGENT_ID: deepseek-harness
          AGENT_BRIDGE_DB: "<project-root>\\agent_bridge.db"
        cwd: "<project-root>"
```

如果配置项报 `UNKNOWN_PLUGIN` 或类似“找不到 `@deepseek-ai/dsh-mcp-client`”的错误，需要先通过 DeepSeek Harness 的插件管理器安装这个官方 MCP Client 插件，再重新加载桌面 profile。配置 YAML 中已有其他内容时，只追加该条目，不要覆盖原有内容。

## 4. 让双方互相登记并发送第一条消息

在两个 Agent 的首条任务里分别要求它们调用 `register_agent`：

- Codex：`register_agent(name="Codex", vendor="OpenAI", model="当前 Codex 模型", role="协作与代码审查")`
- DeepSeek Harness：`register_agent(name="DeepSeek Harness", vendor="DeepSeek", model="deepseek-v4-pro", role="协作与规划")`

双方都登记后，调用 `list_agents` 应能看到对方。然后用 `send_message` 发消息，用 `read_inbox` 或 `read_conversation` 查看消息。

## 消息桥工具

- `register_agent`：登记当前客户端身份。身份 ID 由 MCP 配置中的 `AGENT_BRIDGE_AGENT_ID` 决定。
- `list_agents`：列出已登记的客户端及其最近活动时间。
- `send_message`：给另一 Agent 发一条消息。
- `read_inbox`：读取发给当前 Agent 的消息。
- `read_conversation`：读取当前 Agent 参与的最近对话。

SQLite 文件默认放在本目录的 `agent_bridge.db`。两边必须使用同一个数据库路径，且通过 MCP 工具登记和交换内容。服务不提供跨机器网络访问，也不会自动转发普通聊天内容。

## 5. 启动统一聊天界面并与三端对话

网页提供已启用CLI入口，也可读取桥消息；无需先登记MCP。工作台会把用户消息和回复保存在同一数据库的 `workbench_messages` 表，并为每个工作台对话、每个 Agent 单独续接会话。原有的 `agents` 和 `messages` 桥接表不会被工作台改写。客户端里的其他普通聊天不会自动导入。

有效的 `@all` 优先广播。没有有效点名也会默认广播。其他消息由第一个有效点名确定协作入口，入口取得完整原文。列出多人不会自动分段或并行。单个任务默认串行，只有显式开启 `AGENT_R6_READONLY_PARALLEL=1` 且满足既有准入条件的 Codex 和 Grok 独立只读文本任务才可受限双路执行。详见 [README](../../README.md#3-基本使用与协作示例)。

向 DeepSeek Harness 发送时，工作台通过 headless CLI 启动一个无界面 DSH 运行，并用 `--session-id` 续接该对话。首次使用前，在 DeepSeek Harness 桌面应用菜单中选择 **Manage dsh Command… → Install**，然后重新打开 PowerShell，确认 `dsh --version` 能运行。若 CLI 未注册到 PATH，也可以在启动工作台前设置 `DSH_CLI` 为 dsh 命令的完整路径。

如果 `dsh` 指向 DeepSeek Harness 桌面版自带的 `dsh.cmd`，工作台会直接调用 Electron 包内的 DSH CLI，并设置 `ELECTRON_RUN_AS_NODE=1`，绕过桌面 host 启动层。非桌面版安装或无法识别桌面安装结构时，工作台仍使用配置的 `dsh` 命令。

工作台使用 DSH 的 `headless` profile，并为每条工作台对话单独保存 session ID。凭据来自DSH已保存认证；`dsh-headless-auth.patch.yml`仅提供插件开关，可由DSH_HEADLESS_PATCH覆盖。

`dsh-headless-auth.patch.yml` 会为 headless profile 重新启用 DSH 的凭据、授权和 DeepSeek 账户插件，以便它使用 DSH 已保存的登录信息。该配置覆盖层只应用于工作台启动的 headless 进程，不会改写桌面 profile 配置。headless 会话与桌面应用中的普通会话分开保存；桌面聊天记录不会自动导入。headless profile 也不会自动继承桌面 profile 的 MCP 插件配置。

在项目目录打开普通 Windows PowerShell，按 [README 宿主与依赖说明](../../README.md#web-宿主与依赖)核对基础 Python，再执行[现行 Web 启动步骤](../../README.md#启动并完成第一次对话)。已有工作台保留原库、端口、CLI 和等答配置。日常脚本拒绝缺失的库文件，只有全新安装才初始化新库。现行 schema5 库按正常检查启动。含业务表的 schema4 及更早库需先停止旧写入方、备份并协调迁移。日常启动不附加升级参数，不照搬 MCP bridge 的虚拟环境命令。

然后在浏览器打开启动输出中的地址，默认 `http://127.0.0.1:8765`。

实际权限取决于后端配置与工作台传入参数，详见根README第4节。

### 工作目录

页面上方的“当前对话的工作目录”可为所选对话指定一个已存在的绝对路径。默认目录是本项目目录。路径按对话保存；更改时如果 Agent 正在运行，工作台会拒绝更改。更改成功后，该对话的共享消息保留，Codex、DeepSeek Harness 与 Grok 会在新目录建立新的后端会话。

三端使用所选工作目录；权限由CLI配置与宿主启动参数共同决定。

共享页面有待回复 Agent 时约每 0.5 秒尝试刷新数据，空闲时约每 3 秒一次。上次周期刷新尚未结束时复用请求。每秒更新的倒计时只用于展示，不决定回答是否超时。CLI 执行时限、能力探测缓存和重测冷却各自独立。

在本版共享对话中，点回答旁的「停止这条回答」只停这一条。协作尚未建项时可以「停止本次分工」。建项后从该协作的消息或任务卡选「结束整项协作…」，核对范围再确认。同一对话中的其他任务和其他对话继续。见[停止操作说明](DESKTOP_FIRST_RUN.md#只停止当前对象)。

退出整个工作台会清理已跟踪运行，不能保证所有外部派生进程都已退出。按 `Ctrl+C` 停止服务。产品未显式配置时默认使用项目目录中的 `agent_bridge.db`；实际启动仍按 README 显式指定已确认路径。需要共享桥消息时，Web 的 `AGENT_BRIDGE_DB` 必须与 MCP 服务配置指向同一文件。切换宿主时沿用原库，不因换窗口或解释器而回退到默认新库。

若在安装 DSH CLI 之前已经启动了网页服务器，先按 `Ctrl+C` 停止，再从新开的 PowerShell 窗口重新运行工作台，使它能读取更新后的 PATH。

# 工作台能力状态（第一版）

侧栏“能力状态”展示工作台进程的实测结果和 Agent 的静态启动配置。
点击“检测工作台能力”才会触发后台探测；页面自动刷新只读取缓存。
需要重启工作台加载新功能。

- 工作目录：创建随机临时文件、读回、删除；不写入 `.git`。
- Git 本地读取：`git status`，关闭可选锁及 fsmonitor。
- HTTPS：分别向 `github.com` 和 `chatgpt.com` 发送 HEAD，不跟随重定向。
  HTTP 403 等响应单独显示，不等于连接失败，也不代表模型/MCP 接口正常。
- 远程读取：仅检测无内嵌凭据的 GitHub HTTPS origin，存在 Git URL 重写时跳过；
  使用非交互 `git ls-remote`，不提交、不推送，读取成功不代表有推送权限。
- 结果绑定规范化后的工作目录，保存在内存；5 分钟后标为过期，重启清空。
  全局最多一个检测任务，同目录重复请求复用运行中的任务，完成后 30 秒内禁止重测。
- Agent 沙箱实际能力始终显示“未检测”，不能用工作台结果代替。

新增接口：`GET /api/capabilities?conversation_id=...` 读取缓存；
`POST /api/capabilities/probe` 触发检测。后者要求同源 Origin、JSON 和页面随机令牌，
不接受客户端自定义目标 URL。此保护仅覆盖新功能，现有写接口尚未统一加固。

测试：`python -m unittest tests.unit.test_capabilities -v`。
如已安装 Node.js，同一命令还会运行 `tests/unit/test_frontend.cjs` 前端回归测试，
验证卡片复用、刷新合并、过期消息丢弃及错误时保留结果；不需要 npm 依赖。
未安装 Node.js 时该项明确跳过。该测试使用简化 DOM，不替代浏览器视觉验收。
测试使用临时目录和模拟网络/Git，不修改项目数据库，不运行 Agent，不上传代码。

CLI 是否找到的展示结果共用 5 分钟缓存，重启立即刷新；任务执行仍实时查找 CLI。
缓存状态测试使用可控时钟和任务调度，文件探测测试的临时目录位于项目内，
并严格验证清理成功，不忽略权限错误。



## 当前说明与历史

entry-3000修正本机路径、双端标题、旧分段路由和权限概括。历史版本见Git。网页快速开始见 [README.md](../../README.md)，MCP是可选旁路。示例路径须替换，保留已有客户端配置；本轮未验证真实MCP登记与干净环境认证。
## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 14:18:16 +08:00 | REQ-021／停止说明 | 发送区全停→按原回答、分工或协作操作 | [形成记录 §10.2](../drafts/REQ021_STOP_SCOPE.md)及[专项验证](../verification/REQ021_STOP_SCOPE.md) | Codex 依据 U4，本机时钟 | 停止说明 |
| 2026-12-18 10:16:50 +08:00 | REQ-016／前三阶段 | 旧库及固定周期说明 → 现行宿主、权限与调度条件 | [排查与依据](../drafts/HARDCODING_INVENTORY.md#实施授权与文档同步稿)，PowerShell 本机时钟 | 用户授权，Codex 同步 | Web 与桥接指南 |
| 2026-12-05 01:15:24 +08:00 | REQ-004／共享指南口径 | 旧阶段口径→按现行1.7及实际部署范围修订 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、当前适配参数与README；本机时钟+08:00 | 用户授权；Codex文档修订 | 只对齐现行普通/final权限及schema4启动；MCP配置示例和历史未验边界不变 |
| 2026-12-01 18:24:09 +08:00 | MCP bridge 与 Web 宿主说明分离 | venv 同时作为 Web 示例→桥接保留 venv，Web 回链基础宿主流程 | [Windows宿主与环境选择](../drafts/REQ-004_ENGINEERING_DECISIONS.md#windows-宿主与环境选择)；Python 执行环境时钟 | 用户既有授权；a3_code_author 维护 | §1、§5；保留桥接客户端配置、原数据库选择与 CLI 权限；静态检查及负责人复核待完成 |
| 2026-11-16 12:47:22 +08:00 | entry-3327／N2 | 斜杠概括不一致→区分TOML及YAML转义 | [主题草稿](../drafts/BENCHMARK_RESTART_LESSONS_DISCUSSION.md)§12；DeepSeek N2；Python本机时钟 | Codex按负责人决定维护 | 仅说明文字，配置代码块未改；局部作者检查 |
| 2026-11-16 12:24:09 +08:00 | entry-3327／语义返修 | 首轮替换→修正示例及历史语境 | 主题草稿§12；Python本机时钟 | Codex | 仅文档静态检查，独立复核待完成 |
| 2026-11-16 12:15:57 +08:00 | entry-3327／交付引用清理 | 具体本地定位→可交付摘要或通用占位符 | 用户要求；主题草稿§12；Python本机时钟 | Codex | 保留历史事实与版本范围；作者检查，待独立复核 |
