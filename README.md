# CoAgent

示例说明：`<BASE_PYTHON>` 为本机已验证的基础 Python 可执行文件绝对路径，`<database-file>` 为已确认的 SQLite 文件绝对路径，`<codex-cli>` 为 Codex 命令完整路径。所有占位符均须替换，不能原样执行。

**Windows 11 x64 新用户**可以先看[独立版安装和首次对话](docs/guides/DESKTOP_FIRST_RUN.md)。有经核实的独立安装包时，可用标准账户创建空白工作台，不必先安装系统 Python、配置命令行或选择已有数据库。没有安装包时，下面的源码步骤仍然适用。仓库不含安装程序、模型客户端、账号或 API Key。

## 1. 项目介绍

CoAgent 是一个有网页和桌面入口的本机多 Agent 工作台，通过命令行工具（CLI）调用 Codex、DeepSeek Harness 和 Grok。适合对 Agent 有基本了解、希望让多个 Agent 共同处理问题的人，包括工程师和非工程师。

你可以点名一个 Agent 提问，也可以让三端独立评估、交叉复核，再由负责人汇总。工作台提供统一对话入口、会话续接、带依赖的协作任务、审核与交接记录。在授权范围内，受管协作按识别到的适用项目规范向相应角色提供材料。实际遵从仍需要执行和检视确认。

当一个问题需要多种判断时，难点还包括：谁先做、谁检查、哪些结论有证据，以及失败后是否还能继续。CoAgent 把分工、依赖和交接放在同一条工作流里，让你能查看各端结果和未决事项，再判断任务是否完成。比如评审一份上手说明，可以先分别检查操作步骤与功能事实，再交叉复核，最后汇总仍需修正的问题。

协作之外，工作台还记录执行占用和进程退出证据，减少同一执行域重复启动的风险；它会区分“取消已请求”“进程退出已确认”和“协作回复已接收”。这些状态不能互相替代，保障范围与限制见第5、6节。

- **免账号了解协作流程**：按[可复现演示与离线检查](docs/guides/REPRODUCIBLE_DEMO_CI.md)构建自包含静态故事；不需启动工作台、登录模型或准备数据库。演示是合成资料，固定产品回归与远端CI结果另记。
- **快速开始走网页直调 CLI**：只需准备一个可用后端即可体验。
- **MCP 消息桥是可选接入**：用于客户端间登记和交换消息，不是启动工作台的前置条件。

服务默认监听本机地址；各后端仍按自己的登录与网络配置访问模型服务。

## 2. 环境要求与快速开始

### 独立桌面版

独立版支持两种用法。普通文本对话需要 DeepSeek API 凭据。共享对话使用项目中已启用的 Codex、DeepSeek Harness 或 Grok Build，成员可独立配置。在共享对话中勾选普通问答的接收人，用 `@` 点名发起协作。新建对话可单独命名和限制文件权限。同一项目的不同对话共用项目文件。只想了解界面时，可先离线新建，暂不连接任何服务。

需要核实已验收内容或自行构建时，请先阅读[验证范围](docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)、[交付核对](docs/verification/REQ020_INTEGRATION.md)和[第三方声明](THIRD_PARTY_NOTICES.txt)。仓库合入与安装、分发授权分别确认。旧版桌面用户可先查[原有入口说明](docs/guides/DESKTOP_CLIENT.md)。

### 从源码运行网页工作台

以下源码方式要求 Windows 10+，以下命令使用 PowerShell。需要 Python、至少一个已安装且能独立工作的后端 CLI，以及该后端所需的账户/认证。最低 Windows 版本检查不等于各版本均已实测；Python 最低支持版本和 CLI 兼容范围尚未建立验证矩阵。项目 Python 依赖见 [requirements.txt](requirements.txt)，不包含三个后端 CLI。

### 获取项目

在 PowerShell 中进入你希望保存项目的父目录，执行（已下载项目可直接进入项目目录）：

```powershell
git clone https://github.com/fuhongbing134/CoAgent.git
cd CoAgent
```

没有 Git 时可从仓库页面下载 ZIP 并解压，再在包含本文件与 `web_chat.py` 的目录打开普通 Windows PowerShell。后面的命令均在该项目目录执行。

### Web 宿主与依赖

日常 Web 工作台直接使用本机已验证的**基础 Python 绝对路径**。项目曾在 Windows 上复现由项目虚拟环境启动 Web 时 Codex 初始化报 `os error 5`，改为直接基础 Python 后完成真实调用；2026-12-01 又完成三端基础问答及一次 A3 正常协作。依据见 [DLL/MXC 正式报告](docs/verification/DLL_MXC_IMPROVEMENTS_VERIFICATION.md) §2.3、§3 与[Windows宿主与环境选择](docs/drafts/REQ-004_ENGINEERING_DECISIONS.md#windows-宿主与环境选择)。该结论适用于已观察到的启动环境，不表示所有虚拟环境不可用，也没有确定 Windows 具体拒绝的操作。

先将 `<BASE_PYTHON>` 替换为准备使用的基础解释器完整路径，检查必要导入并核对输出的解释器和版本：

```powershell
& '<BASE_PYTHON>' -B -c "import sys, ctypes, ssl, sqlite3, msvcrt; from importlib.metadata import version; from mcp.server.fastmcp import FastMCP; print('PYTHON=' + sys.executable); print('VERSION=' + sys.version); print('MCP=' + version('mcp'))"
```

命令应正常退出，MCP 版本应满足 [requirements.txt](requirements.txt) 中的 `mcp>=1.9,<2`。Web 启动会导入 `agent_bridge`／FastMCP，因此基础解释器也需要此依赖，即使没有配置 MCP 客户端。**同一解释器已通过检查且版本满足要求时，无需重复安装。** 只有尚未安装依赖或版本不满足要求时，才在选定的基础解释器安装本项目依赖，并重新检查：

```powershell
& '<BASE_PYTHON>' -m pip install -r .\requirements.txt
```

项目虚拟环境仍用于开发、单测及可选 MCP bridge，准备方式见第7节和 [MCP 接入说明](docs/guides/MCP_SETUP.md)。基础宿主切换不要求重建虚拟环境或更改后端权限。

### 选择一个后端

先通过对应产品的安装和登录流程准备 CLI，并在同一个 PowerShell 中检查所选命令：

| 后端 | 准备与检查 |
|---|---|
| Codex | 按 [官方安装说明](https://github.com/openai/codex)安装并完成 Codex CLI 认证；运行 `codex --version`，再确认在命令行中能够正常对话 |
| DeepSeek Harness | 从 [官方项目入口](https://github.com/deepseek-ai/deepseek-harness)查安装方式；使用桌面版时，在菜单选择 **Manage dsh Command… → Install**，重新打开 PowerShell，运行 `dsh --version` 并确认已登录；工作台使用 `headless` profile |
| Grok | 按 [官方 CLI 安装与认证说明](https://github.com/xai-org/grok-build/blob/main/crates/codegen/xai-grok-pager/npm/grok/README.md)准备 `grok` 命令；运行 `grok --version`，再确认命令行对话可用 |

`--version` 成功仅证明命令可启动，不证明认证和模型调用成功。CLI 不在 PATH 时，按第4节设置完整路径。DSH 的 [dsh-headless-auth.patch.yml](dsh-headless-auth.patch.yml) 是插件开关配置，允许 headless 使用已保存认证；它不包含登录凭据，也不替代登录。干净环境下的认证效果仍需自行确认。

### 启动并完成第一次对话

直接运行 Python 或日常脚本时，A4 回答期限均默认开启，默认等待180秒，无需先手动设置开关。下面是可选的等待时长配置，保留已经设置的值（例如300秒）；在准备启动服务的同一个 PowerShell 窗口执行，再使用相应的数据库启动块：

```powershell
# A4默认开启；不覆盖已有的显式关闭配置。
if ([string]::IsNullOrWhiteSpace($env:AGENT_A4_WAIT_SECONDS)) {
    $env:AGENT_A4_WAIT_SECONDS = '180'
}
```

以后调整时长只设置 `AGENT_A4_WAIT_SECONDS`，例如在启动前设为 `'300'`；要明确使用180秒则设为 `'180'`。无需修改页面或其他代码。`AGENT_A4_DEADLINE` 未设置或为空白时启用，也可显式设为 `'1'`；需要关闭时设为 `'0'`。修改开关或时长后须重启服务，新发布的问题采用新配置，已有问题保留原固定截止，无期限旧卡不会补计时。启动输出会同时显示“已启用／已关闭”和秒数。已有未完成A4期限记录时不能停用其处理，详见 [A4配置说明](docs/guides/WEB_COLLABORATION_GUIDE.md#a4用户回答等待时长)。

**已有工作台日常启动或更换宿主：** 先从旧服务的启动输出确认原“共享数据库”完整路径和端口，再在它的启动窗口正常停止服务。同一数据库只运行一个工作台。沿用原来的 `CODEX_CLI`、`DSH_CLI`、`GROK_CLI` 及 PATH 选择；若换了 PowerShell 窗口，恢复原来显式设置的值（见第4节），不要因为更换 Python 就另选 CLI。已有验收显式选定 Codex CLI 时继续使用该路径。

下面将 `<database-file>` 填为**原数据库完整路径**，`$WorkbenchPort` 填为原端口（默认 8765）。日常使用 [start_workbench.ps1](start_workbench.ps1)：入口会核对已有数据库，阻止路径填错后意外初始化空库；未配置恢复开关时设为 `1`，保留显式 `0` 停用；保留已有 A4 配置，未配置时启用期限并使用180秒。

```powershell
& {
    $ErrorActionPreference = 'Continue'
    $WorkbenchDatabase = '<database-file>'
    $WorkbenchPort = 8765 # 原服务使用其他端口时，填原值。
    & .\start_workbench.ps1 -Python '<BASE_PYTHON>' -Database $WorkbenchDatabase -Port $WorkbenchPort
}
```

在项目根目录、数据库使用默认 `agent_bridge.db` 时，可直接运行 `& .\start_workbench.ps1 -Python '<BASE_PYTHON>'`。若当前 PowerShell 策略不允许运行脚本，可用 `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_workbench.ps1 -Python '<BASE_PYTHON>'`，不修改系统执行策略。入口不运行迁移、不创建缺失数据库、不改变后端 CLI／认证选择。直接运行 `web_chat.py` 同样默认启用A4，恢复开关仍缺省关闭；在其他窗口设置变量不会改变已运行的服务。

**先核对库版本。** 当前[存储初始化](workbench/storage/database_schema.py)要求 **schema5**。已有库通过表结构检查后即可日常启动，无需重复迁移。[日常脚本](start_workbench.ps1)发现文件不存在会停止，请先核对原路径。只有全新安装才按下方步骤让服务创建新库。

普通启动会拒绝含业务表的 schema4 及更早版本。遇到旧库，先停止所有旧写入方、核对原路径并备份，再单独协调升级。不要给日常启动命令加 `--allow-legacy-upgrade`。REQ-005 的[固定版本同步指南](tools/req005_main_sync/README.md)仅供核对当次部署，已完成升级的环境不重复执行。

日常使用按本节启动当前代码并沿用原数据库、端口和CLI。部署后的首次启动取证用于当次同步，不能在已有业务新增或文档回填后反复当作日常重启；不重复已完成的同步、迁移或验收请求。源码已安装、数据库已升级和服务实际启用是不同事实，当前已证范围见[需求状态](docs/requirements/tracking/REQ-004.md)及[A5安全收尾](docs/verification/REQ-004/A5_VERIFICATION.md)。

**仅限确实没有旧数据库的全新安装：** 明确选定数据库文件的绝对路径，确保父目录存在；完成上面的公共配置后，服务首次初始化 schema5。可使用项目根目录下的 `agent_bridge.db`，并让之后的启动与 MCP bridge 沿用该路径。

```powershell
$env:AGENT_BRIDGE_DB = '<database-file>'
& '<BASE_PYTHON>' .\web_chat.py --port 8765
```

看到“Agent 工作台已启动”后，核对打印的“共享数据库”确为所选文件，再打开输出中的地址（默认 <http://127.0.0.1:8765>）。保留启动它的 PowerShell 窗口。

在共享输入框输入 `@Codex 请用一句话介绍你自己。`。如果你准备的是另一个后端，把名字换成 `@DeepSeek Harness` 或 `@Grok`。出现候选时先用 Enter 选词，核对首位成员后再点「发送」。简单问题可直接答完。等到出现完成态答复，再继续追问。若显示失败、协议不兼容或一直没有答复，请按第 5 节检查错误提示和能力状态。

端口占用时先确认是否为旧工作台，正常停止旧服务后再用原端口；确需更换端口时，修改启动命令的端口值并打开对应地址，仍须保留原数据库且只运行一个实例。在启动窗口按 **Ctrl+C** 关闭服务；程序会调用已跟踪活动运行的清理逻辑，不能据此保证所有外部派生进程均已退出。

## 3. 基本使用与协作示例

### 可选的 DeepSeek API 普通文本对话

需要连续追问、回看历史，或未安装 DeepSeek Harness 时，可按[启用与使用指南](docs/guides/REQ015_ISOLATED_CHECK.md#日常启动)开启普通文本对话。默认关闭。新建后在「Agent 设置 → DeepSeek · API」连接，发送前可核对会带上的同一对话历史。请求按供应商规则计费。共享对话、文件、工具和协作仍走本机 CLI，不自动转发。

### 点名一个身份

```text
@Grok 请解释这个项目的用途，先不要修改文件。
```

在含 [REQ-023](docs/guides/WEB_COLLABORATION_GUIDE.md#在共享输入区核对本条消息) 的源码中，`@` 或 `＠` 都能点名。没有有效广播词时，第一个有效点名先接手，完整原文交给该身份。「可协作」列出之后可能参与的成员。任务计划再决定负责人和最终答复者。点名多位不会自动并行分工。

在含 [REQ-024](docs/verification/REQ024_SHARED_SCENARIOS.md) 的源码中，等待共享消息的回执时可切到另一间对话继续提交。同一成员在别处执行时仍可能忙碌。如果看到「发送结果待核」，回原对话点「核对发送结果」，逐笔确认原请求。

### 广播，各自回答

```text
@all 请各自用一句话说明你的看法。
```

**在源码网页，广播词前请留空格，或直接写在开头。** `请@all @Codex 说明` 只先发给 Codex，`请 @all @Codex 说明` 会广播。紧邻中文时补全列表隐藏广播。若没有其他有效点名，如 `请@all 说明`，仍按默认范围发。在受管桌面，广播与具体成员混用或只勾选部分成员时不能全发。全角 `＠all` 要先选定全体。

普通提问在「发给」处核对收件人。每人独立回答。共享按钮只写「发送」。名字没写完或拼错时，先补全或改正。若本来就在引用 `@小王` 这样的文字，可在那一处选「按正文保留」。第一次使用建议先点名一个已配置的成员。

### 按计划共同完成工作

```text
@Codex 请组织三端评估这个项目的上手说明：先独立评估，再交叉复核，最后由你汇总。只讨论，不修改文件。
```

同一任务默认串行执行，每次运行一个就绪项。只有启动前显式设置 `AGENT_R6_READONLY_PARALLEL=1` 且通过现有准入时，独立、已获授权的 Codex 和 Grok 只读文本任务才可受限双路执行。参与身份与任务角色分开，同一身份可以先后担任入口、协作者、负责人或最终答复者。

协作成功应看到计划任务结束、有效交接被接收和最终答复；仅有CLI输出正文不足以证明协议通过。交接提供原始问题、结果或改动、证据、未采纳方案、未决事项、下一步，帮助判断进展。详细流程见 [docs/architecture/WORKBENCH_CALL_FLOW.md](docs/architecture/WORKBENCH_CALL_FLOW.md)。

## 4. 配置、权限与数据

在启动工作台的 PowerShell 中设置环境变量，示例中的路径须替换为实际路径：

```powershell
$env:CODEX_CLI = "<codex-cli>"
# 仅设置你需要覆盖的后端；其他选项是 DSH_CLI、GROK_CLI。
```

设置后在同一窗口执行[第2节的启动步骤](#启动并完成第一次对话)，显式使用已验证基础 Python、原数据库和原端口。

| 配置 | 当前查找或用途 |
|---|---|
| `AGENT_R6_READONLY_PARALLEL` | 默认关闭；主入口显式设1启用已验收的受限文本双路，默认普通入口仍关闭；日常操作见文末 |
| `AGENT_R6_PARALLEL_WIDTH` | 首版仅支持2；不扩大共享写权限 |
| `AGENT_A4_DEADLINE` | 默认启用（未设置／空白／`1`）；显式`0`关闭，启动时生效；与秒数配置分开 |
| `AGENT_TEXT_CHAT` | 设为 `1` 并同时配置独立历史目录后启用 DeepSeek API 普通文本对话，默认关闭 |
| `AGENT_TEXT_CHAT_ROOT` | 项目外的固定绝对路径。历史保存在单独的本地 SQLite 文件中，换目录会改变历史与凭据的查找位置 |
| `AGENT_A4_WAIT_SECONDS` | 统一回答窗口，默认180秒，启动时读取；已有问题保留原截止 |
| `AGENT_BRIDGE_DB` | SQLite 路径；默认项目目录 `agent_bridge.db`；已有工作台显式保留原库 |
| `CODEX_CLI` | 显式路径优先。未指定时工作台启动会核对已登记的 Windows 商店版 Codex，保留 PATH 与本机安装目录的候选。普通自选按程序能力开放，启用 R6 时优先保留已核验的双路程序。详见[模型设置](docs/guides/WEB_COLLABORATION_GUIDE.md#共享对话的模型设置) |
| `DSH_CLI` | 显式设置时按命令或路径查找。未设置时先查找 dsh，再尝试 Windows 标准用户目录下已核验的 DeepSeek Harness。参见[重装后的模型设置](docs/guides/WEB_COLLABORATION_GUIDE.md#共享对话的模型设置) |
| `DSH_HEADLESS_PATCH` | 默认项目内 `dsh-headless-auth.patch.yml` |
| `GROK_CLI` | 显式值优先；未设置时查 PATH 的 grok，再查用户目录 `.grok/bin/grok.exe`（Windows） |

Codex/Grok 显式路径无效时不会继续回退到默认候选。修改 PATH 后重新打开 PowerShell并重启工作台。

页面可为每个对话选择已存在的工作目录；该对话有 Agent 正在运行时不能切换工作目录，对话空闲时可以更改。切换后保留共享消息，在新目录建立后端会话。工作台对话与后端 CLI session 是两套标识。

工作台在 `/api/capabilities` 展示请求的 CLI 参数。客户端配置和系统权限仍会影响实际结果。[调用规则](workbench/adapters/cli_permissions.py)区分以下情况。

- Codex 普通调用默认请求 `workspace-write`。只有启动时显式登记目录且本次路径和目录身份都匹配，才请求已有的 `step1-git`。专门最终交付和受限双路优先请求 `read-only`。
- DeepSeek Harness 使用 headless profile。
- Grok 使用 `dontAsk` 和 `--no-subagents`。普通调用显式允许 `Read`、`Grep`、`Bash`、`Write(./**)`。启用工作区文件配置时附加 `MCPTool(workbench_files__*)`。只有项目根目录的 `feature/GitDiscussion` 分支另加 `Bash(git *)`。普通 `Bash` 独立存在，内置写入工具的范围不能代表全部进程权限。
- Grok 专门最终交付和受限双路不带上述放行项，使用 `--deny *` 和 `--disable-web-search`。负责人自行完成答复不自动套用专门最终交付参数。详见[启动逻辑](workbench/adapters/web_backends.py)和 [Grok 命令](workbench/adapters/grok_adapter.py)。

**原来依赖 Codex 的 Git 配置时如何启动**

日常问答不用加参数。旧版在一个固定的个人目录自动请求 `step1-git`，连普通问候也会命中。升级后不再自动选中。若原来需要该配置来完成 Git 写入，请先确认本机 Codex 已有适用于该目录的配置。进入受信项目根目录，待旧工作台任务结束并正常关停，按原来的启动方式选用下列一条，保留原有数据库和端口参数。

```powershell
# 日常脚本
.\start_workbench.ps1 -CodexGitRoot $PWD.Path

# 直接运行 Python 时的等效选项
python -u -B .\web_chat.py --port 8765 --codex-git-root $PWD.Path
```

启动时应看到“已登记一个 Codex Git 目录”。登记仅限本次服务、一个 Windows 本机固定磁盘上的绝对目录。盘根、目录联接和网络路径不适用。子目录及同名副本不继承，原路径换成新目录后需重新核对并重启。未指定或无法确认时使用常规请求。客户端拒绝专项时不会换权限重试。下次省略参数即可取消登记。

新建和续接都重新判断，不自动清空会话。需要切断旧客户端线程时，在空闲状态下使用「Agent 设置 → Codex → 开启新上下文」。上述选项不会创建本机配置，也不能保证 Git 写入或远端认证成功。[详细说明](docs/design/WORKSPACE_PERMISSION_DESIGN.md)

消息、会话关联与执行状态在本地持久化。工作台使用 `workbench_messages`，可选桥接使用 `agents`/`messages`；普通客户端聊天不会自动完整导入。提示中可能包含桥消息和共享对话：共享上下文默认最近30条、每条约3000字符截断，并有已见消息过滤，并非完整历史原文。发送给Agent的内容可能随CLI请求进入对应模型服务，请按各后端的数据政策选择分享内容。

需要MCP客户端配置时再阅读 [MCP_SETUP.md](docs/guides/MCP_SETUP.md)。

## 5. 常见问题与已知限制

| 现象 | 先检查 |
|---|---|
| 找不到 CLI | 第4节路径、环境变量及启动窗口的PATH；显式配置是否指向有效文件 |
| CLI存在但对话失败 | 先在独立CLI中确认认证与模型访问；DSH同时检查headless配置 |
| Codex 初始化 `os error 5` | 核对实际 Web 宿主与[第2节](#web-宿主与依赖)的已验证基础 Python 是否一致；保留该次错误，不据此泛化为虚拟环境损坏 |
| 端口或数据库占用 | 核对原端口与数据库，先正常停止旧服务；确认没有另一个服务使用同一数据库，不要删除锁文件强行接管 |
| 会话待校验或任务阻断 | 按页面错误和执行记录排查；维护者可用第7节只读检查入口 |
| 协议回复被拒绝 | 查看任务错误；正文输出不等于合法协作交接，协议需通过接收校验 |

“检测工作台能力”会主动探测宿主进程的目录读写、Git/网络及CLI可用性；自动刷新只读缓存，结果约5分钟过期。它不证明Agent沙箱权限、认证或模型可用；Agent沙箱实际能力显示未检测。网络探测会访问外部站点，按需点击。

服务中断后，执行占用可能保守保留；本分支仅对尚无关联run的旧pending作启动中断记账并追加提示、保留原正文；有run的旧消息不由通用清理关闭，原协作中断／重试机会记账仍保留，均不证明旧进程退出。REQ-005恢复入口由 `AGENT_EXECUTION_RECOVERY=1` 精确启用，应用缺省关闭，日常启动脚本在未配置时设为1；启用时仅用户新发请求可关闭唯一、关联完整且已脱管的旧管理占用，再继续本次请求。页面查询、刷新和启动不触发这项关闭，正常执行／收尾不能抢占。原退出未知时仍提示风险，文件和外部后果由用户自行核验；三家普通fresh真实验收已过，部署工具记录首次核验完成，用户报告已使用，见[REQ-005状态](docs/requirements/tracking/REQ-005.md)。

干净环境安装、最低 Python 版本、CLI 兼容矩阵、真实模型调用、MCP 真实登记及浏览器协作全流程尚无完整验收结论。架构中的改进方向和 [BACKLOG.md](docs/BACKLOG.md) 是后续事项，不能当作已交付能力。

## 6. 架构概览与项目结构

浏览器通过本机HTTP服务与Python宿主通信；宿主启动外部CLI、管理会话与协作任务，并在SQLite记录消息和状态。MCP桥另行通过stdio供客户端调用，可使用同一数据库。

执行与回复有三条需要分清的边界：

- **占用不等于存活。** 同一后端、同一工作台对话的执行域通过数据库条件更新认领，避免两个受管执行同时持权；占用记录本身不证明进程还在运行。
- **取消不等于退出。** Windows Job Object 管理本次启动的普通后代；正常收尾仅凭 `confirmed` 或 `not_started` 释放域。REQ-005管理关闭可撤销已脱管目标的旧占用并推进fence，退出未知仍保留未知；它不授予原job自动重试资格。WMI、服务或既有外部进程承接的工作不在此覆盖内，不能保证所有外部写入者都已停止。
- **输出不等于接收。** 协作成功输出先暂存 pending，再由协议接收事务决定 completed、failed 或 cancelled；协议拒收会落 failed 并附原因。普通回复、失败和取消另有直接回写路径；恢复后的普通fresh回复也先保持pending，正常finish接纳新session身份后才完成。pending不是终态。

session 绑定代次校验已有数据层实现，但默认配置未启用统一 session 校验；不能将它写成默认生产保障。共享 session 身份检查也存在动态绑定和外部写入的覆盖边界。详细机制及已知缺口见 [docs/architecture/ARCHITECTURE.md](docs/architecture/ARCHITECTURE.md)，历史验证与被否决的跨崩溃恢复方案见 [postmortem/P0-2_POSTMORTEM.md](postmortem/P0-2_POSTMORTEM.md)。

| 入口 | 用途 |
|---|---|
| [agent_bridge.py](agent_bridge.py) | 可选MCP消息桥 |
| [agent_registry.py](workbench/agents/agent_registry.py) | 后端身份与别名 |
| [docs/architecture/README.md](docs/architecture/README.md) | 架构及调用流程导航；注意各文档基线和验证范围 |
| [main.py](main.py) | 独立Codex终端对话脚本，区别于网页工作台 |
| [web_chat.py](web_chat.py) | 网页工作台启动入口 |

## 7. 开发、测试与文档导航

网页上手以本 README 为准；仅在需要 MCP 客户端时阅读 [MCP_SETUP.md](docs/guides/MCP_SETUP.md)。维护者先读项目入口与规范，再按主题查架构或设计。

| 文档 | 用途 |
|---|---|
| [AGENTS.md](AGENTS.md) | Agent任务入口 |
| [docs/BACKLOG.md](docs/BACKLOG.md) | 待实现事项 |
| [docs/README.md](docs/README.md) | 设计、架构与草稿分区导航 |
| [specs/README.md](specs/README.md) | 生效规范索引 |

开发、单元测试和 MCP bridge 继续使用项目虚拟环境。在项目目录准备依赖（已有可用环境可跳过）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

在项目目录运行能力模块专项隔离测试：

```powershell
.\.venv\Scripts\python.exe -m unittest tests.unit.test_capabilities -v
```

该命令不是全仓测试。安装Node.js时还会执行简化DOM的前端模拟回归，未安装则跳过；不等于浏览器视觉验收。[verify_real_backends.py](tests/verify/verify_real_backends.py) 仅做真实CLI `--version` 启动与退出探测，不验证模型调用、续接或完整取消流程。不要将它当作首次问答验收。

其他核心测试可按主题阅读；下列入口不是已通过的当前验收声明：

| 主题 | 测试入口与范围 |
|---|---|
| 协作 | [test_collaboration_entry.py](tests/unit/test_collaboration_entry.py)、[test_collaboration_lifecycle.py](tests/unit/test_collaboration_lifecycle.py)、[test_collaboration_service.py](tests/unit/test_collaboration_service.py)：入口、接收与调度 |
| 执行状态与接线 | [test_execution_sessions.py](tests/unit/test_execution_sessions.py)、[test_execution_tracking.py](tests/unit/test_execution_tracking.py)、[test_execution_wiring.py](tests/unit/test_execution_wiring.py)：session、执行域及隔离数据库/模拟调用接线 |
| 受管进程 | [test_managed_process.py](tests/unit/test_managed_process.py)：真实 Windows 受控进程与 Job 句柄，不证明真实后端没有向外部委托工作 |

复盘中的“17项验收、51项回归”是对应阶段的历史记录，不代表每次修改后已重新验证；当前检查与未验证项见设计记录。

维护者可阅读 [inspect_execution.py](inspect_execution.py) 的只读执行诊断入口；数据库占用记录不证明操作系统进程仍然存活。本文内容方案和验证记录见 [docs/design/PROJECT_README_DESIGN.md](docs/design/PROJECT_README_DESIGN.md)。

## 8. 许可证与贡献方式

项目计划面向所有人公开。作者希望允许自由使用、修改、分发和商用，且不要求保留声明；**具体许可证尚未确定，仓库尚无 LICENSE 文件**，上述意向不代替正式授权文本。候选为面向软件的 [Unlicense](https://unlicense.org/)，备选为 [CC0](https://creativecommons.org/publicdomain/zero/1.0/)；第三方依赖仍遵循各自许可。

欢迎提交问题和改进建议。参与修改前请阅读项目入口与规范，说明改动目的、实际验证结果及剩余缺口；请勿提交凭据、本机运行数据库或私有会话。

## R6/R7 已部署支持范围与日常入口

本轮确认的 Codex＋Grok、只读文本、宽度2范围已实现、主同步并通过验收：同次主入口保守正重叠34.149202秒，两路各在自身结束前可见，原任务各一次，负责人自动复核后5/20唯一最终交付。HTTP后继修复也已主部署、普通GET及日常重启通过；原隔离现场和失败按当时时点保留，见[A6实际并行](docs/verification/REQ-004/A6_VERIFICATION.md)。

日常启动沿用本说明的数据库、端口和CLI配置；仓库整理与版本交付边界见[交付指南](docs/guides/REPOSITORY_DELIVERY.md)。旧同步步骤保留为历史，不再次Apply、迁移或重跑现场。默认普通模式仍串行；共享写未开放，未知或不支持端串行/拒绝并行。REQ-004 1.7既定范围已验证并由用户验收通过。有限重试仅在显式开关和完整安全条件成立时生效，未知副作用不重放。


## 仓库交付与文档导航

路由协作当前状态及支持范围见[验收总表](docs/verification/REQ-004/ACCEPTANCE_CURRENT.md)。工程文档、讨论提炼、独立归档与Git历史处理见[仓库交付指南](docs/guides/REPOSITORY_DELIVERY.md)，各分区见[文档索引](docs/README.md)。

## 指定版本项目资料问答

进入工作台的「资料问答」即可输入问题。0.5 首次进入会准备启动分支已提交的常用文档，首次发送前确认范围。支持连续追问、查看高亮引文、比较资料变化和沿用旧版。见[使用指南](docs/guides/PROJECT_DOCS_QA.md)与[交付状态](docs/requirements/tracking/REQ-012.md)。已合入的 [0.4 版本](https://github.com/fuhongbing134/CoAgent/pull/10)仍需[原目录设置](docs/guides/PROJECT_DOCS_QA_DELIVERY.md#3-真实使用配置)，其[验收记录](docs/verification/PROJECT_DOCS_QA_ACCEPTANCE_CURRENT.md)仅覆盖当时版本。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-02 05:10:12 +08:00 | REQ-024 | 原版说明 → 标明后续源码的适用范围 | [形成稿 §9](docs/drafts/REQ024_SHARED_AVAILABILITY.md) 与双入口实测 | Codex 依 U1、U3 | 首次使用 |
| 2027-01-02 00:20:01 +08:00 | REQ-023／首次使用与广播 | 按钮显示名单→在共享输入区核对本条范围 | M4–M6 与形成稿 §15，按源码和场景交叉核对 | Codex 依据用户 M4–M6 | 首次使用与广播 |
| 2027-01-01 02:34:53 +08:00 | 交付复查 | 说明项目规范的提供条件 | 受管协作依赖实际授权和适用规则 | 独立检视提出，集成作者按原范围复核 | 项目介绍 |
| 2027-01-01 01:37:46 +08:00 | REQ-020 源码交付 | 仅介绍网页启动 → 分列独立桌面、原桌面和源码入口 | [验收结论](docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)及交付设计 | 用户授权，Codex 按本机时钟记录 | 项目介绍与启动选择 |
| 2026-12-18 16:09:32 +08:00 | REQ-017／W01 | 自动匹配个人路径 → 启动时显式登记 | [实施决定](docs/drafts/HARDCODING_INVENTORY.md#w01-日常调用核对与实施决定)，PowerShell 本机时钟 | 用户授权，Codex 整理 | 启动与旧用户迁移 |
| 2026-12-18 10:16:50 +08:00 | REQ-016／前三阶段 | 旧部署及权限文字 → 当前启动、点名和请求范围 | [排查与依据](docs/drafts/HARDCODING_INVENTORY.md#实施授权与文档同步稿)，PowerShell 本机时钟 | 用户授权，Codex 同步 | 日常使用和配置 |
| 2026-12-18 09:18:35 +08:00 | REQ-012／0.5 签收 | 用户确认资料问答及高亮预览通过 | 三问回执、浏览器检查及形成稿 §31 | 用户决定，Codex 记录，本机时钟 | 隔离验收与主线交接 |
| 2026-12-17 20:58:38 +08:00 | REQ-012／资料问答导航 | 旧入口 → 0.5 隔离使用与检视 | 形成稿 §29、临时仓库与浏览器核对 | 用户授权，Codex 整理，本机时钟 | 不改变 0.4 发布记录 |
| 2026-12-17 20:17:08 +08:00 | REQ-012／引用维护 | 修正历史行的 §12 跳转位置 | 形成稿 §27.1，原节标题已更新 | 用户提出，Codex 整理，本机时钟 | 旧记录的时间和结论保留 |
| 2026-12-17 20:14:10 +08:00 | REQ-012／入口 | 隔离开发 → 标明已交付版本与配置 | 形成稿 §26、PR #10 | 用户提出，Codex 整理，本机时钟 | 资料问答入口说明 |
| 2026-12-17 19:26:51 +08:00 | REQ-015／本地集成 | 补充可选入口和开关 | S11、0.3 与 cc24354 | 用户授权，Codex 核对，本机时钟 | 使用与配置 |
| 2026-12-17 16:09:39 +08:00 | REQ-013／DeepSeek | 补充默认安装目录查找条件 | [D8](docs/design/AGENT_MODEL_SETTINGS_DESIGN.md#deepseek-harness-重装兼容d8) | 用户要求，Codex 整理，本机时钟 | dsh 命令查找 |
| 2026-12-17 15:54:28 +08:00 | REQ-013／Codex 入口 | 补充桌面版识别和受限并行条件 | [D7](docs/design/AGENT_MODEL_SETTINGS_DESIGN.md#普通对话的桌面版兼容检查d7) | 用户授权，Codex 记录，本机时钟 | 共享对话启动说明 |
| 2026-12-13 19:58:19 +08:00 | C2／功能状态 | 待验收→已验证 | 用户确认本次功能验收通过，形成稿§24、831685d 验收总表 | 用户决定，Codex 记录，本机时钟 | 仅记录功能签收，工程交付单列 |
| 2026-12-12 20:36:28 +08:00 | C2／最终验收入口 | 旧14次阶段摘要→A1–A11技术就绪与安全交付 | 形成稿§23及最终总表 | 用户批准准备，Codex归位 | 隔离文档后继，无主同步／真实库或远端操作 |
| 2026-12-11 04:33:25 +08:00 | C2／代码批准后阶段接收 | 原保守实现中→待验收，非已验证 | task-execution1.2.3§7.2；81代码正式批准，形成稿§15先记更正 | 负责人核规范，Codex接收归位 | 用户验收／主同步／托管CI待做，主同步／合入未授权未执行；旧历史保留 |
| 2026-12-11 04:30:05 +08:00 | C2／隔离代码批准归位 | 待复核→81aedcfe本地代码正式通过，仍实现中 | 形成稿§15；47文件累计S1–S9、原生N1–N5关闭 | 两名非作者正式结论，负责人审核，Codex归位 | 仅文档delta；待用户验收／主同步／托管CI，后继文档另回读 |
| 2026-12-11 04:10:48 +08:00 | C2／固定权限与有限真实验证 | 原生阻断旧状态→有限验证已有，仍实现中 | 形成稿§14及公开分层验证报告，旧证据按时点保留 | 负责人报告，Codex同步，新候选复核待完成 | 未用户验收／主同步／远端交付；C2托管CI待授权推送运行 |
| 2026-12-11 03:29:53+08:00 | REQ-012／使用入口 | 原协作说明→补隔离资料问答子链与限制 | [形成稿§12](docs/drafts/C2_PROJECT_DOCS_QA.md#12-实施阶段文档同步与验证范围整理)及当前源码；原生生成未通过 | 用户批准隔离开发，Codex整理 | 不改变旧协作验收；仅隔离版，不同步主项目／真实库 |
| 2026-12-10 12:39:36 +08:00 | C1／免账号演示入口 | 仅真实后端上手→增加合成静态演示入口 | [使用指南](docs/guides/REPRODUCIBLE_DEMO_CI.md)及形成稿§13；系统时钟换算 | 用户接受隔离下一步，Codex整理 | 仅导航，不改变原业务启动说明；C1验收另记 |
| 2026-12-10 01:37:34 +08:00 | A4默认启用 | Python入口须显式1→两个日常入口缺省一致，日志明确状态 | [形成记录](docs/drafts/A4_DEADLINE_DEFAULT_ENABLE.md)、[需求](docs/requirements/A4_DEADLINE_DEFAULT_REQUIREMENTS.md)；UTC时钟换算 | 用户明确授权直接修改；Codex实施 | 默认值及现行操作说明；已有截止、恢复开关与真实库不变，现场待验收 |
| 2026-12-07 09:56:45 +08:00 | 日常启动／REQ-005兼容性修复 | 手工进程环境→已有库日常入口统一恢复及A4缺省配置，显式值保留 | [修复形成记录](docs/drafts/LEGACY_SESSION_CLOSEOUT_REGRESSION.md)及78项作者检查 | 用户授权有限修复；Codex 实现，非作者及用户集成待办 | 不迁移或操作真实库，不重跑R6/R7，直接Python入口仍遵从已有环境 |
| 2026-12-07 00:07:09 +08:00 | REQ-005／主部署及Git交付 | 隔离验收时点→主源码46文件及部署记录首次核验归位，准备公开Git分支 | [验收记录](docs/verification/REQ-005_ACCEPTANCE.md)§8、形成稿§22.1及用户新授权 | 根只读摘要／阶段核对；用户报告成功 | 不新开真实DB、不重跑模型；旧包不覆盖新发布树，main不合入 |
| 2026-12-06 23:15:34 +08:00 | REQ-005／隔离技术收口 | A7已过／A8待审→A1–A8隔离证据齐、未部署 | [验收记录](docs/verification/REQ-005_ACCEPTANCE.md)、形成稿§20.4、580固定非作者批准 | 根实测及交付核对；非作者审阅 | 生产操作另授权，已过现场及模型不重跑；首次主库影响未知保留 |
| 2026-12-06 23:04:11 +08:00 | REQ-005／隔离结果入口 | 待独立检视→A1–A7已过、A8交付待固定审核 | [验收记录](docs/verification/REQ-005_ACCEPTANCE.md)、形成稿§20及固定版本批准 | 根实测／非作者复核 | schema5升级与主同步仍未执行，不重复现场 |
| 2026-12-06 15:55:23 +08:00 | REQ-005／首轮正式检视返修 | 5d4842a需修改→四项阻塞返修及208项作者检查通过、待复审 | 两位非作者隔离反例、形成记录§16.2；本机时钟 | 非作者提出；单代码作者返修，根待复审 | 同47e6634累计审核单元；无主代码同步、真实库或模型动作 |
| 2026-12-06 15:39:07 +08:00 | REQ-005／隔离候选现状同步 | 原schema4及未知保留描述→补schema5和明确新请求管理关闭 | 需求0.2／设计1.1、隔离接线及形成记录§16；本机时钟 | 用户授权隔离开发；单代码作者同步，非作者待审 | 本分支现状图文，不迁移真实库、不部署，不扩大REQ-004历史批准 |
| 2026-12-06 10:26:53 +08:00 | 仓库交付／当前验收入口 | 阶段操作说明→当前结论及可维护交付导航 | 用户授权交付整理；[形成记录](docs/drafts/REPOSITORY_DELIVERY_SCOPE.md)；实际记录时间 | 用户决定；Codex整理 | 工程交付与引用，既有功能判据不变 |
| 2026-12-05 13:53:53 +08:00 | R6/R7／主部署收口 | 原交付时快照→现行约定范围已验证，历史按原时点保留 | 主现场34.149202秒/2路/自动5调用、HTTP实际部署及[REQ-004工程决策](docs/drafts/REQ-004_ENGINEERING_DECISIONS.md)；本机时钟 | 用户授权；Codex整理 | 文档与版本衔接，REQ整体/R3仍开放，无新增现场 |
| 2026-12-05 11:07:23 +08:00 | R6/R7／材料交接返修 | 人工补事实→受保护摘要已接入且定向通过，独立检视/安全包待完成 | 返修现场及冻结V5/7项/112项相关回归及实施前决定；本机UTC换算 | 用户授权；Codex作者，非作者另审 | 仅隔离修复和同步准备，主项目/真实库不动 |
| 2026-12-05 03:03:33 +08:00 | R6/R7／隔离交付对齐 | 初批记录→已证与真实待验分开 | 180项、V3代码审核、正常/停止DOM及包级实测；本机UTC换算 | 用户授权；Codex | 仅隔离文档与操作，不重开R5或主同步 |
| 2026-12-05 01:15:24 +08:00 | REQ-004／日常启动勘误 | 旧阶段口径→按现行1.7及实际部署范围修订 | [REQ-004工程决策](docs/drafts/REQ-004_ENGINEERING_DECISIONS.md)及现行schema4/A4门禁；本机时钟+08:00 | 用户授权；Codex文档修订 | 只修操作说明，未运行启动、迁移或测试 |
| 2026-12-01 18:28:49 +08:00 | 启动说明负责人补正 | 作者稿→保留原生错误偏好、文件检查显式终止；旧 Grok 权限描述→与当前适配参数一致 | [指引修订与权限说明](docs/drafts/REQ-004_ENGINEERING_DECISIONS.md#指引修订与权限说明)、适配源码与本机成功流程；执行环境时钟 | ChatGPT 独立核对与补正 | 仅操作与权限说明，不改变产品代码；累计文档检查另记 |
| 2026-12-01 18:23:48 +08:00 | 日常 Web 宿主指导纠正 | 默认 venv Web 启动→已验证基础 Python、显式原库与原端口 | [Windows宿主与环境选择](docs/drafts/REQ-004_ENGINEERING_DECISIONS.md#windows-宿主与环境选择)；当前现场和既有 DLL/MXC 对照；Python 执行环境时钟 | 用户既有授权；负责人限定范围；a3_code_author 维护 | §2、§4、§5、§7；venv 开发/测试/桥接用途保留；文档静态检查及负责人复核待完成 |
| 2026-11-16 12:24:09 +08:00 | entry-3327／语义返修 | 首轮替换→修正示例及历史语境 | 主题草稿§12；Python本机时钟 | Codex | 仅文档静态检查，独立复核待完成 |
| 2026-11-16 12:15:57 +08:00 | entry-3327／交付引用清理 | 具体本地定位→可交付摘要或通用占位符 | 用户要求；主题草稿§12；Python本机时钟 | Codex | 保留历史事实与版本范围；作者检查，待独立复核 |
