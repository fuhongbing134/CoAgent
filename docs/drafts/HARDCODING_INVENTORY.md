# 硬编码与绝对路径全量排查报告

| 字段 | 值 |
|---|---|
| 版本 | 0.3 处理范围稿，REQ-016 |
| 状态 | 前三阶段独立检视与本地验收均通过，未提交。第四、第五阶段暂缓 |
| 增量核对 | `refactor/hardcoded-values` · `7971d19` |
| 0.2 全仓基准 | `refactor/hardcoded-values` · `3335dec6c8cd932764655ed1aaaed8a40d364aa9` |
| 对照基准 | entry-4278 报告 0.1，扫描基准 `88b3b73751ccfaeaf66402e9f310ee5e64e94ae0`。旧版正文保留在文末历史区 |
| 入口 | [草稿索引](README.md) · [日常启动说明](../../README.md) · [MCP 指南](../guides/MCP_SETUP.md) · [Web 协作指南](../guides/WEB_COLLABORATION_GUIDE.md) |

## 0.3 处理范围与形成记录

**审阅入口**　[需求分析](../requirements/HARDCODING_CLEANUP_REQUIREMENTS.md) · [方案设计](../design/HARDCODING_CLEANUP_DESIGN.md) · [阶段状态](../requirements/tracking/REQ-016.md) · [验证记录](../verification/REQ-016_VERIFICATION.md)

用户审阅 0.2 的评估后，选定前三阶段，要求在当前分支先更新排查报告、需求和设计，审阅后再决定编码。第四、第五阶段暂缓。下列结论取代 0.2 的实施优先级。原统计、复核意见、旧建议和 0.1 原文按当时基准保留。

### 基准和增量

- 0.2 基准 `3335dec`，456 个跟踪文件、126 个编号、17 组主问题。0.3 核对 `7971d19374cc7096182f891656679d2aa75fd304`，跟踪文件 463 个。两次提交之间共变动 36 个文件，其中新增 7 个。此次按原编号追查关键路径及 REQ-012 合入影响，未重新全仓扫描。下方明细的行号均按 0.2 读。
- W49 的三份文件仍用于高级设置的入门资料。首次使用改由 [curated.py](../../workbench/documents/curated.py) 和 [daily.py](../../workbench/documents/daily.py) 选择 25 个候选路径。D09、D10 涉及的现行指南也在其内。更新说明只影响包含新提交的资料，已有快照、授权和引用按原版本保留。
- 复用上轮对同一提交的 14 组页面与后端函数对照。假定三端可用，3 组因中文紧邻广播词且另有点名出现预判冲突，见下表。其余 11 组两端一致，包含无有效点名后的默认广播。未实发 HTTP 请求，未据此推算线上发生率。

| 输入 | 页面预判 | 后端入口 | 按当前页面列表提交时 |
|---|---|---|---|
| `请@all @Codex 说明` | 广播 | Codex | 收件人不符，拒绝 |
| `@Codex 请@所有 复核` | 广播 | Codex | 收件人不符，拒绝 |
| `请@全部 @xai` | 广播 | Grok | 收件人不符，拒绝 |
| `请 @all @Codex 说明` | 广播 | 广播 | 对照项，通过收件人核对 |

### 17 组处理决定

| 范围 | 原主编号 | 取舍及关联项 |
|---|---|---|
| 阶段一，说明与能力接口 | D09、D12、W34、D07、D10、D13 | 先处理旧库启动、普通写入与模式误报。联动 D06，补齐刷新、调度和日常复现说明。只描述请求参数，保留原权限。 |
| 阶段二，点名一致性 | W40 | 从中优先级提升。中文输入可直接造成拒发。保留后端校验与原有广播范围。 |
| 阶段三，测试入口与选版 | R07、T4、T1 | R07 仅影响测试，降低优先级。与 D11 的复用说明一起处理。探针核对选择来源，T1 只纠正示例。另核下列两项。 |
| 阶段四，暂缓 | W01、W02 | 个人目录与 Git 测试分支例外要单独评估迁移及授权。W02 限定附加参数，普通 Bash 仍存在。阶段一不得顺带改策略。 |
| 阶段五，暂缓 | R08、R09、R10 | 输入计长、默认等待和端口治理均留待后议，包括端口 0 的实际地址提示。 |
| 保留原版 | T09、T08 | 两套固定包的发现与摘要检查、定版部署说明按原版本使用。 |

**阶段三补证**（归入原关联项，不改 17 组计数）

1. T14／D11。[超时测试启动器](../../tools/timeout_test_environment.py) 清除 `AGENT_DOCS_DATA_ROOT`，原[测试约定](WORKBENCH_EXECUTION_TIMEOUT_DISCUSSION.md)要求文档服务关闭。[新启动逻辑](../../workbench/documents/startup.py)在缺省时会选择独立目录，且可能继承资料源。清除变量已不能证明关闭。尚无证据表明读过日常资料。
2. T3。[4B 冒烟脚本](../../tests/verify/smoke_test.py) 仅把 schema2 判为通过，还检查三端可用性。[现行存储](../../workbench/storage/database_schema.py)要求 schema5。应区分旧工具、超时脚本的 `-SmokeTest` 和现行验收，避免把版本不适用报告成当前库故障。

### 需求形成稿与拟改位置

用户要让日常启动者能按正确说明操作，发信人能预见实际接收者，维护者能在换机后识别测试环境与版本。依据为上表、0.2 各编号及用户本次范围确认。草拟验收要求为两份启动指南消除旧库误导，普通、专门 final、受限双路的能力说明与请求一致，三组中文反例全部对齐且不扩大收件人，测试环境不初始化资料问答，旧检查和身份不明的探针均不得误报。按阶段拆分，第四、第五阶段不参与验收。具体判据见需求 R1–R8 与 A1–A8。

先在需求目录登记 `HARDCODING_CLEANUP_REQUIREMENTS.md`，在 tracking 登记 `REQ-016.md`，以本稿为形成记录。拟将方案比较、场景和验证表写入设计目录的 `HARDCODING_CLEANUP_DESIGN.md`。相应目录索引按文件名插入，草稿入口改为“0.3 范围与 0.2 证据”，工程入口只增加审阅导航。后续校核只细化证据、范围及链接。用户授权文档准备，具体设计待审。本次不改使用指南、代码或测试。

### 方案形成稿与审阅重点

以[需求 0.1](../requirements/HARDCODING_CLEANUP_REQUIREMENTS.md) 的 R1–R8、A1–A8 为设计输入。下列取舍由 Codex 根据本次指示、原报告和分项只读复核提出，尚待用户决定。

| 范围 | 备选及复核意见 | 建议写入设计的处理 |
|---|---|---|
| R1–R3 | 只改文案最省事，能力说明仍会与实际参数分叉。权限复核指出普通 Bash 与内置写入规则同时存在 | 现行指南共用启动依据。能力说明与参数共用同一组模式规则，不改调用权限，不把 CLI 请求写成文件系统保证 |
| R4 | 统一放宽两端会扩大混合输入的接收范围。路由复核建议只纠正页面广播左边界 | 以现有后端为准，联动补全和发送预览。用相同输入验证前后端，拒绝错误改投 |
| R5、R6 | 换成裸命令或只清空资料目录变量无法确认宿主和隔离。工具复核指出资料可能延迟初始化 | 核验解释器后才创建测试资源。超时测试按实例关闭资料初始化、页面及接口。单独的 API 文本对话不纳入 |
| R7、R8 | 只换库版本常量会误用历史判据。重复执行真实客户端不一定得到原进程的身份 | 默认提示旧检查用途并退出，显式提供历史对象才检查。探针区分候选来源、已选客户端与版本证据，缺证保留未知 |

[设计 0.1](../design/HARDCODING_CLEANUP_DESIGN.md) 将据此列出具体落点、先后顺序、失败处理和取证方式。[REQ-016](../requirements/tracking/REQ-016.md) 登记设计中，审阅通过才可进入开发。分项复核只用于设计取舍，未形成产品验收或代码批准。

### 审阅前校核

在用户已选的范围内，采纳分项复核及入口核对的以下澄清，保持原阶段和编号。

- A1、设计 §4.1。核对[日常启动脚本](../../start_workbench.ps1)和[存储初始化](../../workbench/storage/database_schema.py)，补明日常脚本拒绝缺失文件，新库初始化是底层能力。
- A2、A4、设计 §4.2。能力接口保留字段名称与类型，纠正说明值。保留三组冲突，全部 14 个输入见[设计的路由对照表](../design/HARDCODING_CLEANUP_DESIGN.md#42-阶段二--共享对话的接收者)。
- A8、设计 §4.3。路径已知不同且版本未知，也先标明身份差异。只有无已知差异且缺少必要证据时才记未核实。
- 工程索引中的本次入口按相对路径显示，需求、设计和状态记录同步上述澄清及交接依据。既有统计、历史证据和其他条目不改。

### 实施授权与文档同步稿

用户本轮审阅后明确授权在当前分支按方案完成前三阶段的编码与验证，禁止接触真实数据库。采用需求和设计 0.1 的 A1–A8、D1–D4。早先待审及未编码表述仅反映形成时点。保留原有本地修改，不提交或合入。

- 阶段一。根说明与 MCP、Web 协作指南把现有库的日常启动和新库初始化分开，普通 Grok 明列内置写入、Bash 及条件项。架构和调用流程同步刷新、调度及模式差异。过程显示指南把日常操作与历史复现条件分开。具体措辞见设计 §4.1。
- 阶段二。共享页面广播左边界遵循服务端，验证设计 §4.2 的 14 项输入及负例，指南补中文对照。
- 阶段三。超时测试说明第 18 节补显式与缺省解释器、资料禁用和有副作用的冒烟边界。旧工具、版本探针和并发实验在各自用法处说明适用条件，保留旧有验收事实。
- 交接。更新需求、设计、跟踪及相关索引的审阅状态，分别记录授权、实现和实际测试证据。按版本汇总变更统计、场景结果与未覆盖项。当前不涉及权限迁移、配置改造、部署或真实客户端会话。

### 本地实现与核对依据

以 `7971d19` 加本分支工作区为受测对象。前三阶段完成实现与隔离自查后交独立检视。后续结论见下方验收整理依据。以下结论针对 0.3 选定范围，不把 0.2 所有条目记为关闭。

| 范围 | 处理结果与剩余边界 |
|---|---|
| 一，R1–R3 | 现行入口已区分旧库和日常启动，Codex、Grok 请求和说明共用规则。条件参数已用替身核对，实际系统权限未测。 |
| 二，R4 | 原 14 组和补充 12 组由页面与后端共用。原 3 处分歧已消除，保留有效广播与无点名时的缺省行为。 |
| 三，R5–R8 | 先验解释器、按测试实例禁用资料、限制旧 4B 入口、比对探针候选身份。复核后补齐无控制台宿主拒绝、优化模式冒烟判定、首轮前的身份比对时点。 |

[验证记录](../verification/REQ-016_VERIFICATION.md)登记 21 个代码与测试文件的摘要、A1–A8 结果、本地 Windows 离线 CI 和测试环境限制。需求和设计保持 0.1，状态及验证索引按此记录交接。不以本轮推断个人安装、真实模型并发或仓外调用情况。

### 独立检视与验收整理依据

用户要求先独立检视，无阻断问题即收口，暂不提交或推送。非作者检视以 `7971d19` 加 39 份本地差异为对象，证据按 21 份代码及测试文件的内容摘要核对。前三阶段 A1–A8 本地通过，保留第四、第五阶段暂缓。仅更新下列说明和状态。

- [验证记录](../verification/REQ-016_VERIFICATION.md)补充独立检视范围、样本、非阻断意见和适用限制。运行时 Unicode 字符库可能不同，现有资料令牌校验对非 ASCII 错误值存在异常路径。两项均不扩大接收范围或开放资料服务，不扩入本轮编码。
- 架构和调用流程的 C2 段明确仅启用资料问答的日常实例在启动时捕获资料源。需求和设计在状态、验证及交接段引用结论，设计 §4.3 说明 403 的实测范围，原判据不变。
- [状态记录](../requirements/tracking/REQ-016.md)以独立检视和逐项验收结果登记“待检视 → 待验收 → 已验证”。工程、草稿、需求、设计、跟踪和验证入口同步本地结果。正式提交版本的批准和合入另记，本次不操作 Git 交付。

## 0.2 全仓排查原记录

以下“本轮”“当前”及优先级均指 0.2 时点。

## 概述

全仓 **456 个跟踪文件**归属已核清。**126 个编号**包括原有 61 个和本轮补充 65 个。按可独立核查和处理的事项去重，列出 **17 组问题**，其中 7 组有明确的说明或行为差异，3 组涉及环境绑定，4 组涉及重复维护，3 组涉及可复制示例。后 10 组的影响取决于使用场景，未据此推算故障数量。

**优先核对的六组**为权限目录 W01、分支附加规则 W02、能力接口 W34、测试启动路径 R07、数据库启动说明 D09 和普通写入权限说明 D12。D06 同时说明 W01、W02 的条件，保留高优先级关联编号。操作上尤其应避免按旧指南直接启动非空 schema4 库，当前版本要求 schema5，日常启动命令不要自行加迁移选项。

## 排查范围与方法

### 复查目的与验收范围

用户要求先全仓清点硬编码和绝对路径，在原报告中按原格式补充新增项，协作者取得一致后交用户审阅。entry-6248 沿用该目标。此次交付限于更新草稿和索引，依据为 6249、6250、6255 的有效成果及汇总补查。不含产品改动、部署或版本交付。

- **验收依据**　跟踪文件逐一归属，未忽略的新增文件另查。保留五组旧编号和七列表头，现行条目均给出定位、归因、两种后果与优先级。通过原始回执、Git 历史和当前文件解决冲突，证据不足处保留限制。
- **阶段结果**　DeepSeek Harness 和 Grok 分别复核了 6256 的同一份审阅稿。Codex 核对两份意见及原始依据后，三方一致同意交用户审阅。详见“复核结论”。本稿不推进产品需求状态。
- **来源核对**　`HEAD` 中 0.1 报告的 Git blob 为 `d69e76cb3f10c9067816a1f90aa2a4d2d5192df0`。6249 的 0.2 工作稿实测为 `986662fa9c127a0dacac469476ef39ee9f5a3c03`，以该值校正 6250 回执摘要中缺少三位的误写。两版扫描基准与报告文件版本分别核算。

### 文件覆盖清单与核对方法

扫描开始时，当前分支、`HEAD` 与本地 `main` 同指本轮基准，工作区干净。旧基准为本轮基准的祖先。用 `git ls-files -c -o --exclude-standard -z` 枚举索引和未忽略的未跟踪文件，核对磁盘存在性。按路径排序、以 LF 连接、末尾无换行的 UTF-8 文件名清单 SHA-256 为 `8398c25d95485677b63acc432b13024297ffdf27fdf66fd60a2fd27fe186f0f8`。未跟踪项和缺失项均为 0。

| 文件范围 | 文件数 | 实际贡献与检查深度 |
|---|---:|---|
| `workbench/` | 92 | Codex 6249 逐文件读取。86 个 Python 文件解析语法树，另查内嵌 JS/CSS、独立前端、JSON 和许可证 |
| `examples/demo/story.json` | 1 | Codex 6249 补查。T12 对照构建器与断言，文件只计在本行 |
| 根目录非文档 10、`.codex/` 1、`.github/` 1、`tools/` 38、`tests/` 113 | 163 | DeepSeek Harness 6250 全读根目录及配置，对工具和测试做模式扫描与关键段检查。含工具 5 份和测试 2 份 README |
| 根 `README.md`、`AGENTS.md`、`docs/` 189、`specs/` 8、`postmortem/` 1 | 200 | Codex 6255（`scan-documents-codex-v3`）读取 197 份 Markdown 和 3 个废弃实验 Python 文件。排除报告自身后，对 199 份文件共 30,436 行做模式扫描并核对上下文 |
| 合计 | **456** | 四组互斥。Grok 6251、6253 调用取消，无有效扫描结果，未用于本轮汇总 |

- 文件类型合计为 Python 219、Markdown 204、CJS 11、PowerShell 8、JS 3、YML 2、JSON 2、HTML 2、无后缀 2、TOML/TXT/MJS 各 1。排除 Git 元数据、忽略的依赖、缓存、会话数据库和生成物。
- 工作台目录按子目录分为 `adapters` 15、`agents` 5、`api_chat` 6、`collaboration` 17、`documents` 11、`execution` 13、`mcp` 2、`prompts` 3、`storage` 4、`web` 12、`workers` 3，另有包入口 1。与旧版 45 个文件相比，新增 47、修改 35、未改 10、删除 0。
- 6249 查阅工作台自有文件 90 个共 20,429 行，含 10 个空包入口。Mermaid 压缩包和许可证只核对版本、引入点和关键词。6255 文档范围路径清单按上法计算为 `9fdbb149ec241b36ad86814a3d18485ee058833685b428a99d06afc2b108873b`。统计行数以输入工作稿为准。
- 汇总复查文件集合、旧树差异、219 个 Python 文件的语法树与导入、配置和调用点。覆盖路径拼接、厂商布局、环境变量、模型、权限、分支、地址、端口、等待、重试、资源与业务限制。文档扫描的 15 行机器路径候选中，D10、D11 占 5 行，另排除 9 行转义夹具及 1 行 YAML 占位示例。工程侧另核 `tests/unit/test_ci_artifacts.py:28`、`tests/unit/test_docs_catalog.py:106`、`tests/unit/test_natural_retry.py:150`，这些输入用于检查脱敏或拒绝非法路径，未算作运行时绑定。
- 补查 `agent_bridge.py:12–16,22–25` 与 `web_chat.py:100` 的同名数据库环境变量、默认文件名和前者的 `unknown-agent`、`stdio`，归 R2 入口约定。`inspect_execution.py:56–59` 必传 `--db`。`.gitignore:2–3,9,29,38` 仅界定排除范围。三处均未另计问题。

### 编号、类别与优先级

编号前缀表示来源，章节表示唯一主类别。A 为高优先级绑定与权限，B 为 CLI 发现及重复维护，C 为阈值，D 为低优先级或保留契约，E 为说明与历史。B、C 本轮均列中优先级。E 按小节分级。**D 编号**是文档来源，均归 **E 章**。同一行内多个值按共同用途归组。

| 来源 | 继承 | 补充 | 合计 | A | B | C | D | E | 高 | 中 | 低及保留 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| W 工作台 | 33 | 27 | 60 | 3 | 11 | 25 | 21 | 0 | 3 | 36 | 21 |
| R 根入口及配置 | 6 | 6 | 12 | 1 | 0 | 3 | 8 | 0 | 1 | 3 | 8 |
| T 测试及工具 | 6 | 13 | 19 | 0 | 2 | 0 | 17 | 0 | 0 | 2 | 17 |
| D 操作与说明 | 8 | 13 | 21 | 0 | 0 | 0 | 0 | 21 | 3 | 5 | 13 |
| H 历史及排除 | 8 | 6 | 14 | 0 | 0 | 0 | 0 | 14 | 0 | 0 | 14 |
| **合计** | **61** | **65** | **126** | **4** | **13** | **28** | **46** | **35** | **7** | **46** | **73** |

## 总体结论

### 问题去重

每组用一个主编号计数。纳入条件为现行说明或行为有具体差异、直接绑定主机或分支、跨入口独立维护同一默认值或发现逻辑，或可复制命令带本机路径。关联编号仅补证，目录权限、解释器选择、命令示例等按独立维护位置分开。仅为对照的测试断言、单纯版本锁、合理默认、历史事实、已消除项、误报和仅有潜在升级风险的契约不单计。下表列出全部 **17 个主编号**，其余 109 个编号不另加数。按主编号汇总为高 6、中 9、低 2。

| 计入原因 | 高 | 中 | 低 | 组数 | 边界 |
|---|---|---|---|---:|---|
| 已核实差异 | W34、D09、D12 | W40、T4、D07、D13 | — | 7 | 接口模式、数据库门槛、文档漏项、广播起始边界、探针选版、刷新、调度分别可独立核查 |
| 直接绑定 | W01、W02、R07 | — | — | 3 | D06 回指前两组。D11 复现同一测试入口，与 R07 合计一组 |
| 重复维护 | — | R08、R09、R10、T09 | — | 4 | 长度、等答默认、默认端口和两个冻结包的发现逻辑。取值目前一致也可能有后续维护成本 |
| 命令示例含本机路径 | — | D10 | T1、T08 | 3 | 分属开发复现、版本探测说明和定版部署说明。T08 只计可复制的解释器示例 |

### 跨表核对与分歧处理

| 关联 | 本轮判断及依据 |
|---|---|
| W03、R2、T4、T09 | 旧 `web_chat.py:280,283,286` 和当前 `web_chat.py:389–395` 均直接引用工作台解析函数，撤回“根入口整段重复”。T4 为独立并发探针，旧版也有路径排序和修改时间的差异。第 224 行是进程清理。T09 是两个固定包的发现逻辑，保留各自摘要校验 |
| W13、R2、D07、H12 | 旧基准 `web_chat.py:102–104` 的三端 1,200 秒默认总时限已在 `e386887` 消除，未设、空白或 0 表示无总时限。负数或无法解析时告警并禁用总时限。底层 300 秒、live 用例 180 秒与历史验收值分开。D07 只按刷新偏差计数 |
| W18、W21、R08、D21 | 四处 20,000 上限在旧树中已可见。统一清点维护位置，保留消息与协作输入的语义差异。`web/page.py:1817` 的 20,000 是毫秒。调用预算默认 20、范围 2–100，另属调度契约 |
| W41、R09、D14、T14 | `production_deadline.DEFAULT_WAIT_SECONDS` 供 Python 入口引用，脚本和隔离环境另写 180。恢复开关的入口差别单独说明，不把所有 180 秒合并 |
| W24、R10、T3、T6、D01 | 6250 根据合并摘要将 T6 关联端口。entry-4278 的原始 R/T 表明确 **T3 是冒烟地址，T6 是测试等待**，按旧表恢复。只计默认端口维护，回环授权、临时端口和 T10 的排除规则分别保留 |
| R6、R11 | 根脚本相对端点合理。`docs/design/SOURCE_LAYOUT_DESIGN.md:26,136` 在旧基准即注明根文件保留、首页使用内嵌代码。两版根脚本按行比较相同。未证实存在两个生效版本或可安全删除，不计双份缺陷 |
| W02、W34、D06、D12 | W34 只确认能力响应中的 `agent_configuration` 与普通命令不符。`web/page.py` 未见读取该字段，`tests/verify/smoke_test.py:78–86` 只取 `cli_found`，撤回“面板已显示”的推断。D12 单独计三份说明漏列写入参数 |
| T07、T08、T10、H13、D09 | `tools/r3_main_sync/README.md:3` 与 `tools/r6_r7/README.md:3–7` 明确适用固定包。旧工具的 schema4 防护应按当时包解释，不能据此降低当前普通启动要求 |

### 点名边界补查（W40）

工作稿记录了别名，汇总时进一步查到实际收件人由 `prompts/routing.py:43–46` 转交 `collaboration/collaboration_entry.py:28–43` 判定。将 W40 从 D 章调至 B 章中优先级，保留旧版补发现归属。两次基准的广播表达式取自当时的页面和协作入口，分别用 Node 与 Python 单独匹配，不发送消息。

| 测试文本 | 前端识别广播 | 后端识别广播 |
|---|---|---|
| `请@all @Codex` | 是 | 否 |
| `请 @all @Codex` | 是 | 是 |
| `只发 @Codex` | 否 | 否 |
| `@all` | 是 | 是 |

旧基准 `web/page.py:240` 和 `collaboration/collaboration_entry.py:17` 已有此差异。首例中“请”落在后端排除的 Unicode 单词字符范围内。按当前默认注册表，后端随后匹配到 Codex。若前端提交多个收件人，`adapters/grok_adapter.py:87–97` 与 `web/routes.py:335–342` 会拒绝该组合。仅验证表达式，未实发 HTTP 请求。

### 直接与间接依赖复核（R5）

旧报告按已安装包推定根清单缺项，6250 又提示单独检查 PyYAML。对全部跟踪 Python 文件检查静态导入，并按模块全名区分外部 `mcp.server.fastmcp` 与本项目 `workbench.mcp`，结果如下。

- 根生产清单直接声明 MCP。当前 Windows、Python 3.13.7 下，基础解释器与项目虚拟环境安装元数据均为 `mcp 1.30.0`。按平台条件且不选额外功能解析 `Requires-Dist`，MCP 要求 `uvicorn>=0.31.1`、`pywin32>=310`，并经 `pydantic-settings>=2.5.2` 引入 `python-dotenv>=1.2.2`。两个环境的 pydantic-settings 分别为 2.16.1、2.16.0。
- `yaml` 仅由 REQ-005 验收工具两处直接导入，工具说明第 7 行已要求 Python 3.13 和 PyYAML，给出了启动前检查。基础解释器有 PyYAML 6.0.2，项目虚拟环境未见其安装元数据。两份 MCP 默认依赖链均未引入它。
- 据此将 R5 从旧 A 类调整为保留项。现有证据不足以判定生产漏依赖，也无需把基础环境全部锁入生产清单。仅核对本机元数据，未做全新安装、动态导入验证或覆盖 `mcp>=1.9,<2` 的全部可选版本。

### 工作台复查小结与历史对照

| 编号范围 | 数量 | 对照结论 |
|---|---:|---|
| W01–W33 | 33 | 17 项延续、15 项变化、1 项校正。没有整组消失。已消除业务 CLI 默认 1,200 秒总时限（W13）。仓库根入口在旧基准就已共用三端解析函数，旧摘要的重复实现说法应校正（W03/R2） |
| W34–W60 | 27 | 22 项主要来自新模块或配套页面，2 项在原文件中引入新逻辑（W43、W46），2 项为旧版已有的补发现（W34、W40），1 项旧规则扩展到新界面（W57）。不能将这 27 项都计为新增缺陷 |

- **编号继承**　对照 entry-4278 的 W、R/T、D/H 原表，恢复原摘要未单列的 W11、W12、W25、D06 等。R3、T2、H03 见于当时回执，相关配置、验证脚本与调查文件连同报告在 `78594ca` 才进入跟踪树。保留其编号，不能据此认定这些文件已包含在旧扫描提交中。
- **变化与消除**　延续表示原用途仍在。变化表示规则或边界改变。校正表示旧判断需修订。H05 旧稿删除，H06 仅为当时未落地入口，H08 是动态路径转换。W13 消除的是旧默认时限，编号仍有效。
- **补发现与新引入**　W34、W40、R08、R11、T13、T19、D21、H09、H10 在旧树已有依据。新文件、新模块、配套、扩展和新材料标示来源变化，不能直接据此认定新增问题。R07 在 `dae469d` 新增脚本中可确认。`54fc297` 引入动态刷新、受限双路和当时适用的 schema4 说明，`631b23d` 切换 schema5，`fb1cd1d` 添加普通写入参数。D07、D09、D12、D13 的偏差均有对应版本差异。T07、T08 受固定包约束，按低优先级保留，其中 T08 的可复制命令单列风险。
- **文档判读**　D02 按已验证 Windows 基础 Python 和 MCP 虚拟环境区分，不推定 POSIX 启动等价。D15 对照 W36–W38，指南中的 Grok 4.5 为举例，静态兼容表列 4.7 和 4.6。D16、D17 对照 W48、W50，D18、D19 对照 W52、W53，D20 对照 R12、T11。模型示例、接口限制与实跑快照各有适用范围。

**明细读法**　以下文件定位以本轮基准为准，另注旧基准的除外。`adapters/`、`agents/`、`api_chat/`、`collaboration/`、`documents/`、`execution/`、`mcp/`、`prompts/`、`storage/`、`web/` 和 `workers/` 均相对 `workbench/`。其余从仓库根定位。个人路径仅保留结构或占位符。原因按代码和材料判断，未逐项追溯作者动机。

## A．高优先级：本机路径 / 分支 / 权限绑定（可移植性 + 安全边界）

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| W01 | `adapters/web_backends.py:126–135`、`web/routes.py:45`，特定本机绝对目录（已脱敏）→ `step1-git` | 延续 · 权限绑定 | 最终汇总或并行优先只读，其他调用仅解析后路径相等才请求该配置 | 显式维护受控工作区映射并显示实际请求，未知目录不扩权 | 迁移时能核对授权，需保护配置 | 同名副本或迁移目录会走通用沙箱，接口简述不足以辨别同名路径 |
| W02 | `adapters/web_backends.py:312–322,386–406`、`adapters/grok_adapter.py:70–78`，项目根及 `feature/GitDiscussion` | 变化 · 分支与附加规则 | 旧基准 `adapters/grok_adapter.py:51–54` 普通基础列表仅含 Read/Grep，现还请求 `Bash` 和 `Write(./**)`，只在指定根和分支再加 `Bash(git *)`。本次分支不匹配 | 分开展示基础和附加规则，按客户端版本核对实际效果 | 能分辨命令构造与权限执行 | 易将未加 Git 专项规则误读为完全禁止 Git |
| W34 | `web/routes.py:40–51,124–129` 的 `/api/capabilities` 返回普通 `auto`，`adapters/web_backends.py:305–309,406`、`adapters/grok_adapter.py:70–83` 传 `dontAsk` | 补发现 · 能力接口说明 | 说明和参数分别维护。旧基准已见于 `web/routes.py:32`、`adapters/grok_adapter.py:50` | 从同一调用策略生成分模式说明，校对普通、并行和最终参数 | 接口调用方能据实核对请求，仍需区分系统权限 | 读取配置说明的客户端可能误判普通启动模式 |
| R07 | `start_timeout_test.ps1:2–11`，`-Python` 默认 `<本机盘符>/Python/python.exe`。对照 `start_workbench.ps1:2,26` | 新引入 · 测试脚本宿主 | 于 `dae469d` 新增。可覆盖，但默认直接查找开发机解释器 | 保留显式覆盖，要求指定或解析并核验已支持的基础 Python | 换机时可诊断环境，显式指定会增加一步 | 未覆盖且路径不存在时，脚本在进入隔离测试前停止 |

## B．CLI 发现与厂商安装布局耦合 + 多处重复维护（高/中）

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| W03 | `adapters/web_backends.py:25–77`，`DSH_CLI`、`GROK_CLI`、`CODEX_CLI` 和默认命令名 | 变化 · 发现顺序 | 显式配置、PATH 及文件候选。DSH 增加受核验的回退。仓库根 `web_chat.py:389–395` 和旧基准 `web_chat.py:280,283,286` 均引用工作台的三个函数 | 保留单一解析入口，区分覆盖为空与未设置 | 便于解释各端选择差异 | 沿用旧版重复实现结论会误导维护 |
| W04 | `adapters/web_backends.py:51–55`，`USERPROFILE` 下 `.grok/bin/grok[.exe]` | 延续 · 用户目录 | 无显式命令且 PATH 未命中时回退 | 显示命中来源并保留显式覆盖 | 易定位安装问题 | 布局变化后自动发现失效 |
| W05 | `adapters/web_backends.py:67–77`，`LOCALAPPDATA` 或家目录下 `AppData/Local`，`OpenAI/Codex/bin/*/codex.exe` | 延续 · 版本选择 | 回退按文件修改时间降序 | 展示选中版本和候选依据，允许明确指定 | 减少多版本误选 | 最近写入的文件可能是旧版 |
| W06 | `adapters/deepseek_command.py:5–9,20–42`、`adapters/web_backends.py:35–39`，`Programs/DeepSeek Harness/resources/runtime/cli/bin/dsh.cmd`、`parents[3]`、`app.asar` 内入口 | 变化 · DSH 桌面布局 | Windows 未设置覆盖时可核验标准入口，按固定层级推导 Electron 和插件 | 按发行包验证成套布局，保留显式覆盖优先级 | 更新失败时可明确定位 | 包结构变化会中断回退或入口解析 |
| W07 | `adapters/deepseek_command.py:45–55`、`adapters/web_backends.py:227–245`，`--expose-internals`、`ELECTRON_RUN_AS_NODE=1`、`COMSPEC` | 变化 · 启动约定 | 加载指定 profile、授权及进度补丁，桌面入口与普通批处理分流，标准入口不完整时拒绝启动 | 分别验证 Electron 和 `cmd.exe /d /c` 参数 | 便于核对升级兼容性 | 包装器改动可能导致启动失败 |
| W35 | `adapters/chat_runtime.py:18–31,55–79`、`adapters/codex_desktop.py:34,55–60`、`adapters/codex_diagnostics.py:46,71–72`，`SystemRoot` 回退 Windows 系统目录、PowerShell、`OpenAI.Codex` 发布者及 `app/resources/codex.exe` | 新模块 · 桌面探测 | 受 `CODEX_CLI` 和已验证并行路径约束，应用包查询 6 秒，元数据读取 4 秒、清理 2 秒、输出 4 MiB，诊断采样 500 毫秒 | 按用途集中标明路径、超时及发布者要求 | 桌面版与 W05 的选择差异可追踪 | 安装布局或系统工具变化会影响发现与诊断 |
| W36 | `adapters/model_catalog.py:10–37,112–147`、`web/page.py:2499–2501`，Codex `gpt-6.1-sol/gpt-6-sol`，Grok `grok-4.7/grok-4.6`，DSH `deepseek-v4-pro/deepseek-flash` | 新模块 · 模型目录 | 档位分别为 low/medium/high/xhigh/max/ultra、low/medium/high/xhigh、off/low/high/max。缺少缓存且走兼容清单时，前两端只提供 low/medium/high。前两端校验 `models_cache.json` 版本和 4 MiB 上限，仅缺失时尝试内置或兼容清单 | 版本化目录和显示名，保留损坏或不匹配时的拒绝逻辑 | 更新时可核对菜单与选项 | 新选项可能不显示，内置候选易被误作实际运行模型 |
| W37 | `adapters/model_selection.py:15–22,44–53,119–131`，DSH `0.2.2-rc.1`、`0.3.0-rc.3`，`deepseek-account`、`agent-default-model` | 新模块 · 构建配对 | Electron 与插件摘要成对核对，非默认模型借私有覆盖传递 | 维护成对验证证据和覆盖字段，拒绝混装 | 升级可追溯，需重新验证 | 新发行版可能无法选模 |
| W38 | `adapters/parallel_policy.py:22–39,154–156,245–260,355–397`，`readonly_parallel_v1`、Codex 0.177.3 专用摘要和配置、Grok 1.0.77、探测 12 秒和 2 MiB | 新模块 · 并行准入 | 限定程序、模型目录、功能、`CODEX_HOME/GROK_HOME` 与 `GROK_CONFIG`，Codex 并行拒绝 ultra | 保留严格核验，按构建维护证据和失败提示 | 可定位受限模式阻断原因 | 普通模式可用时并行仍可能因版本变化停用 |
| W39 | `agents/model_settings.py:31–49,64–67`，`AGENT_MODEL_SETTINGS_DIR` 或 `CoAgent/model-settings`，版本 1、8 KiB、修订号小于 2⁵³ | 新模块 · 持久化 | 按规范化数据库路径的 SHA-256 分区，目录基于 `LOCALAPPDATA` 或 `.local/share` | 说明迁移条件并检查分区一致性 | 易识别设置来源 | 移动数据库后原偏好可能不可见 |
| W40 | `web/page.py:345–349,426–433,537–544,1683–1696`、`prompts/routing.py:43–46`、`collaboration/collaboration_entry.py:28–43`、`agents/agent_registry.py:81–89` | 补发现 · 点名与广播 | 三端别名如 openai、deepseek、xai 由前端和后端分别维护。广播标记前的字符检查分别用 ASCII 字符组与 Unicode `\w` | 对齐广播边界，用中文紧邻、空格、别名、代码和网址做成对用例 | 收件人预判与服务校验可对照，需明确紧邻文字的预期行为 | 页面可能预判广播，后端判定为单人入口，导致请求被拒 |
| T4 | `tests/unit/test_concurrency_backend.py:2–8,93–167,572` 对照 `adapters/web_backends.py:25–39,58–77` 和 `adapters/deepseek_command.py:5–10` | 延续 · 解析分歧 | Codex 文件回退取 `sorted(candidates)[0]`，工作台按修改时间取最新。测试缺少 DSH 标准安装回退 | 保留独立进程探针，复用解析或断言选中版本与差异 | 能区分版本与并发效应，需保持历史实验可追溯 | 同机可能测到另一个 CLI 或误报未安装 |
| T09 | `tools/r3_main_sync/native_preflight.py:6–56`、`tools/r6_r7/r67_tools.py:243–317`，Appx 查询 12 秒、最多 4 个安装位置、`.grok/bin/grok.exe` | 新文件 · 工具重复发现 | 两个固定包各自查找本机 CLI 并比对摘要 | 原包保持不变，后继工具若继续复用可共享发现逻辑或对照测试 | 厂商变更可统一检查，需维护独立包的校验边界 | 直接复制到下一版可能遗漏一侧更新 |

## C．魔法数字 / 阈值分散（中）

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| W12 | `agents/capability_probe.py:16–21,168–184`，缓存 300 秒、冷却 30 秒、64 个目录，HTTP 5 秒、Git 8 秒 | 延续 · 探测预算 | 限制外部探测频率和等待 | 保留命名常量，标出时效与重试条件 | 用户能区分缓存和实时结果 | 短时变化可能要等缓存刷新 |
| W13 | `execution/managed_process.py:195,255–262,368–371`，默认执行 300 秒、收尾和清理各 5 秒、轮询 10 毫秒。`adapters/web_backends.py:173,264,426`，仓库根 `web_chat.py:110–122,144–146` | 变化 · 执行时限 | 三端 `AGENT_*_TIMEOUT_SECONDS` 未设或置零传入 `None`，旧基准 `web_chat.py:102–104` 中的 1,200 秒默认总时限已消除，收尾与清理仍生效 | 分开显示调用方和底层默认值，明确零值语义 | 能预判长任务的停止条件 | 可能误以为 300 或 1200 秒会自动停止业务 CLI |
| W14 | `storage/web_store.py:33,54,275,363`、`storage/database_schema.py:208`、`mcp/bridge.py:26`、`execution/execution_tracking.py:165`、`execution/recovery.py:321`、`collaboration/collaboration_batches.py:27`、`workers/dispatch.py:237,277,296,365`、`web/routes.py:408,525` | 变化 · SQLite 10 秒 | 常规连接、迁移、执行跟踪和恢复都有锁等待 | 同类连接共用命名策略，分别验证竞争情形 | 避免调整遗漏 | 锁等待散落，端点行为易分叉 |
| W15 | `execution/execution_inspection.py:251,282`、`storage/web_store.py:67,110`、`web/model_http.py:67,113`、`api_chat/history.py:93`，2/5/0 秒 | 变化 · SQLite 短等待 | 检查、设置和历史读写有不同响应需求 | 按用途命名，保留立即失败场景 | 能区分忙碌与错误 | 机械统一到 10 秒会拖慢交互 |
| W16 | `web/page.py:382,1613–1624,2724–2731`，GET 10 秒、主界面每 500 毫秒判断、空闲刷新约 3 秒、倒计时 1 秒 | 变化 · 前端刷新 | 有待处理 Agent 时更频繁刷新，直连聊天另有定时器 | 分开命名刷新周期与请求超时 | 便于核对资源开销 | 易将计时器周期误当网络请求周期 |
| W18 | `mcp/bridge.py:16,94,129–132,153–155`、`web/routes.py:172–175,329–330`、`web/page.py:246,1597`、`prompts/context.py:50–67`、仓库根 `web_chat.py:102–103,142–143` | 延续 · 消息上限 | 消息 20,000 字符，MCP 默认 50/100 条、上限 200，网页请求 500，HTTP 默认 200、上限 1,000。上下文注入另有默认 30 条、每条 3,000 字符的环境变量限制 | 分开标明字符与条数及各读取接口的上限 | 客户端能预判返回量 | 把不同窗口当同一上限会误判消息缺失 |
| W19 | `web/routes.py:116–117`，`LIMIT 20` | 延续 · 任务窗口 | 按会话取最近 20 个绑定 | 显示窗口范围，需要时再分页 | 历史可见性清晰 | 更早任务可能被误认为丢失 |
| W20 | `collaboration/collaboration_http.py:19,29`、`web/routes.py:66,70,200,239,262,265`、`web/model_http.py:141`、`web/docs_http.py:52`、`web/text_chat_http.py:98` | 变化 · 请求边界 | 消息及协作 100,000 字节，探测及设置 4,096，进度已读 2,048，资料及直连各 65,536。相关 ID 200 字符，工作目录 32,768 字符 | 各端点按字节校验请求，界面另提示字段限制 | 多字节输入出错时易定位 | 字符数合规仍可能超过请求字节数 |
| W21 | `collaboration/collaboration_actions.py:55–64`、`collaboration/collaboration_lifecycle.py:48`、`storage/schema_definition.py:79`、`web/page.py:1532` | 延续 · 协作预算 | 操作 ID 200 字符，内容 20,000 字符，每个协作任务的调用预算默认 20、可设 2–100 | 校验前端、服务和数据库默认值一致 | 可避免合法操作被误拒 | 单侧调整会出现界面与服务差异 |
| W22 | `adapters/grok_adapter.py:6–21,32`、`adapters/grok_diagnostics.py:25,50`，500 字符、10 条、1 MiB、返回码 −65536 至 65535 | 变化 · 诊断限制 | 清洗和截断诊断，约束解析规模及合法值 | 保留脱敏先于截断，分别标明各层限额 | 可复核敏感字段与诊断完整性 | 新格式下可能丢失关键线索 |
| W23 | `execution/web_runs.py:122`、`web/routes.py:529`、`workers/dispatch.py:156,376`、`collaboration/recovery_closure.py:202`、`collaboration/attempt_identity.py:307` | 变化 · 错误摘要 | 不同界面或回执截取 1,000/1,500/2,000/4,000 字符 | 按输出对象命名并标识截断 | 便于区分摘要与完整结果 | 同一错误在不同界面信息量不同 |
| W41 | `collaboration/production_deadline.py:13,57,335`、`collaboration/isolated_deadline.py:72`、`collaboration/collaboration_service.py:92,99`、仓库根 `web_chat.py:147–149,177–178` | 新模块 · 等答期限 | 网页默认启用 `AGENT_A4_DEADLINE`，等待 180 秒，可由 `AGENT_A4_WAIT_SECONDS` 覆盖。隔离路径固定 180,000 毫秒，扫描间隔 1 秒、每批至多 100、停止等待 3 秒 | 对照秒与毫秒，分别验证覆盖值和隔离路径 | 能解释实际到期与扫描间隔 | 可能混淆用户等答期限与 CLI 执行超时 |
| W42 | `collaboration/retry_coordinator.py:26–30,551`、`collaboration/isolated_retry.py:165–166`、仓库根 `web_chat.py:181` | 新模块 · 重试退避 | `AGENT_R3_SAFE_RETRY=1` 时生产重试按尝试 1/2 等待 1,000/2,000 毫秒，隔离路径另按次数计算 | 对照两种计数起点和可重试前提 | 避免测试与正式逻辑偏移 | 改动单侧后等待预期不一致 |
| W43 | `collaboration/collaboration_service.py:45–49,446–460`、仓库根 `web_chat.py:171–180`，宽度 2、剩余预算至少 4 | 新引入 · 受限并行 | `AGENT_R6_READONLY_PARALLEL=1` 且能力满足时配对 Codex 和 Grok，服务校验 `AGENT_R6_PARALLEL_WIDTH` 解析结果必须为 2，线程池固定两路 | 保留身份和预算限制，集中说明准入条件 | 可解释排队与串行执行 | 只改线程数无法扩大可用范围 |
| W44 | `execution/preflight_evidence.py:25–29,95–152`、`execution/admission_retry.py:25–36` | 新模块 · 证据与本地性 | 预检 256 项、16 MiB、2 秒。重试本地范围要求 Windows 固定盘且拒绝别名路径 | 显示超限或路径不合格的具体原因，保留拒绝条件 | 可区分证据不足与可重试失败 | 大目录或网络盘场景难解释 |
| W45 | `execution/stop_start_arbitration.py:94,114–122`、`collaboration/isolated_stop.py:31`、`execution/recovery.py:298`、`workers/dispatch.py:39` | 新模块 · 停启协调 | 互斥等待 5,000 毫秒或 5 秒，POSIX 每 10 毫秒重试，恢复锁 5 秒，停止等待另有 12 秒 | 按锁、停止与恢复分层命名 | 便于查清等待发生在哪一步 | 混用预算会误判是否已经退出 |
| W46 | `execution/managed_process.py:257,353`、`execution/execution_runtime.py:352–357` | 新引入 · 输出和存活采样 | 捕获默认 16 MiB 沿用，新增 65,536 字节分块及存活记录至少间隔 250 毫秒 | 分别说明输出上限、分块、持久化频率 | 能解释离散采样的精度 | 易把记录间隔误作进程无响应 |
| W47 | `execution/progress_stream.py:9,32–44,72–82,130,173`、`execution/execution_tracking.py:446`、`adapters/dsh_progress_bridge.mjs:5,38–44`、`adapters/dsh_progress.patch.json:5–6` | 新模块 · 进度流 | 桥接按 8,192 个 JS 代码单元分段，行限 65,536，预览 4,000 字符，最多 24 块。持久化另限 24 条和 16,000 字符 | 对照跨端长度单位、截断与丢弃标记 | 可预知长输出如何显示 | 预览缺段易误作正式回复缺失 |
| W48 | `documents/budgets.py:7–49`、`web/docs_page.py:54,122,239`、仓库根 `web_chat.py:70–82` | 新模块 · 资料问答预算 | 默认文件 64 个、单个 256 KiB、共 4 MiB、快照 10 个。切块 600 字符、重叠 80，证据 6 块/8,000 字符，问题 2,000，历史 5 轮/12,000，摘要输入/输出 16,000/2,000。模型输入 32,000 字符及 128 KiB，结果 64 KiB，单次/总计 180/360 秒，状态 16 MiB。`AGENT_DOCS_` 前缀的环境变量可覆盖各预算，页面按返回值更新问题上限，轮询 1 秒 | 保留已集中定义的预算，核对界面重复值及字符与字节边界 | 便于估算资源并识别先触达的限制 | 调整一侧可能导致前端限制或提示过时 |
| W49 | `documents/catalog.py:18–20,33,114–131,148,228–235`，`c2-markdown-v1`，推荐根 README 及指南 `REPRODUCIBLE_DEMO_CI.md`、`PROJECT_DOCS_QA.md` | 新模块 · 资料范围和 Git 兼容性 | 仅相对 Markdown 路径，Git 读取禁传输，探测 `--no-lazy-fetch`，不支持时仅兼容特定 `2.35.1.windows.2`。超时 15 秒，提交输入 200 字符、对象 1 MiB | 分开维护推荐文件与离线读取约束，验证旧版例外 | 可更新引导并守住离线边界 | 推荐路径可能失效，其他旧 Git 可能被拒绝 |
| W50 | `documents/native_policy.py:17–27,107–115,134–159,194`、`documents/generation.py:51,63–65,134`，`docs_text_v2`，`gpt-6-sol`，指定 Windows 程序与目录摘要 | 新模块 · 资料生成准入 | 固定工具禁用条件、发布构建和模型，探测 10 秒、捕获 1 MiB | 保留逐版本验证，区分资料问答和普通聊天的能力证据 | 可追溯为何拒绝某程序 | 客户端升级后资料生成功能可能不可用 |
| W51 | `documents/service.py:188,252–254,278–281,325,498` | 新模块 · 状态容量和关闭 | 会话/快照/请求 ID 长度 200/200/80。刷新余量 4,096 字节，预留按结果上限 ×12、输入上限 ×2、16,384 字节和摘要计，线程等待 12 秒 | 解释预留系数来源并对照序列化最坏情况 | 便于评估可用容量 | 状态接近上限时可能较早拒绝新请求 |
| W52 | `api_chat/provider.py:10–16,97–110,291–311`、`web/page.py:2063–2066`，`api.deepseek.com` 的 `/models` 与 `/chat/completions` | 新模块 · 直连服务 | 仅列 `deepseek-flash` 和 `deepseek-v4-pro`，按目录筛 low/high/max，另支持 off，页面首选 flash/off。令牌上限 2,048、读取 2 MiB，连接/目录/生成 10/15/180 秒 | 联查前后端可用列表，保留目标主机及 TLS 限制 | 便于区分直连与 CLI 支持的选项 | 新模型或接口变化时可用项可能减少 |
| W53 | `api_chat/policy.py:45–50,87`、`api_chat/provider.py:121,129`、`api_chat/service.py:14–16,230,281–285,372–376`、`api_chat/history.py:185–196` | 新模块 · 直连会话 | 标题 80 字符、问题 4,000、上下文 12,000、最多 11 条消息，历史每页 50。空闲 1,800 秒、预览 120 秒、生成 180 秒，至多 16 个预览、过程 8,000 字符 | 对齐服务与传输层限定，分别说明历史展示和模型上下文 | 可以预判截断与失效 | 用户容易高估送入模型的历史长度 |
| W54 | `web/page.py:1817,2251–2257,2463,2488,2535` | 新模块配套 · 请求与轮询 | 直连请求 20 秒，预览防抖 250 毫秒、页面 115 秒提前失效，活跃/非活跃轮询 200/1,500 毫秒，空闲检查 3 秒。模型设置请求 15 秒 | 标出相对 W53 的 5 秒余量，分清请求和生成时限 | 易检查延迟与超时提示 | 网络慢时页面与服务状态可能暂时不一致 |
| R08 | `web_chat.py:103`、`web/routes.py:329–330`、`mcp/bridge.py:16,94–95`、`collaboration/collaboration_actions.py:59`、`web/page.py:246`，20,000 | 补发现 · 输入长度 | 消息、协作内容和输入框独立写值，W18、W21 分别描述各自接口 | 先区分内容语义，再对相同契约做边界对照，含非 BMP 字符 | 可发现浏览器与 Python 计长差异，需跨层用例 | 改一处可能使前端限制和服务校验不同步 |
| R09 | `start_workbench.ps1:13–23`、`web_chat.py:147–149,177–178,720`、`tools/timeout_test_environment.py:127–128,142`、`tools/r3_main_sync/bootstrap_main.py:11`、`tools/r6_r7/r67_tools.py:323,343`，1、180 秒 | 新入口 · 默认值联动 | 脚本启用等答和恢复，直接 Python 启动的恢复开关须显式为 1。W41 管等答时限 | 按入口列默认值并核对启动测试，不强制所有入口同值 | 能保留有意差别，变更时需查脚本和测试 | 只改一端可能使等答时长漂移，误判自动恢复状态 |
| R10 | `web_chat.py:778,828`、`start_workbench.ps1:4,26`、`tests/verify/smoke_test.py:56`，8765 | 扩展 · 默认端口 | 新启动脚本加入既有默认端口约定，涉及 T3、D01 | 示例沿用默认值，实跑取启动输出并显式传端口 | 降低误连概率，需维护跨入口约定 | 换端口后默认冒烟可能访问旧实例 |

## D．低优先级 / 保留契约（通常不改）

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| W08 | `execution/web_runs.py:166–202`，Windows `taskkill /T /F` 等待 8 秒，其他平台进程组终止后等待 2 秒 | 延续 · 平台清理 | 分平台终止进程树 | 分平台保留并命名，与受管进程清理区分 | 可复核不同终止路径 | 易误将两段时间相加 |
| W09 | `agents/capability_probe.py:16,24–31,112–132`，`github.com`、`chatgpt.com` | 延续 · 探测范围 | 指定 HTTPS HEAD，不跟随重定向 | 保留目标限制，显示实际探测对象 | 能判断测试适用范围 | 可能把连通性误作模型 API 可用性 |
| W10 | `agents/capability_probe.py:134–150`，`origin`、GitHub HTTPS | 延续 · 远端约束 | 排除非预期 URL、配置重写和重定向，仅测读取 | 保留限制，明确跳过原因 | 用户能区分跳过、不可读和未测推送 | 其他托管方仍无探测结果 |
| W11 | `agents/capability_probe.py:48–55`，`GIT_TERMINAL_PROMPT=0`、`GCM_INTERACTIVE=Never`、`GIT_OPTIONAL_LOCKS=0`、清空两种 ASKPASS | 延续 · 非交互 | 探测避免等待输入和非必要加锁 | 保留并说明与交互式 Git 的差异 | 失败原因更明确 | 仅靠交互登录的环境仍可能探测失败 |
| W17 | `adapters/web_backends.py:316–322`，`symbolic-ref` 5 秒 | 延续 · 分支检查 | 超时或错误不附加 W02 规则 | 保持保守失败，区分错误与不匹配 | 可定位超时 | 缺少专项规则时难区分原因 |
| W24 | `web/routes.py:36–38,54–58`、`collaboration/collaboration_http.py:12–14`、`web/text_chat_http.py:84–98`、仓库根 `web_chat.py:55,778,828` | 变化 · 本机访问边界 | 默认 `127.0.0.1:8765`，可改端口。所列受保护端点校验实际端口、回环 Host、HTTP Origin 和 `X-Capability-Token`，令牌动态生成。直连另验 IPv4 两端地址 | 保留各端点约束，按实际端口测试 | 避免误放宽授权 | 若文档只写默认端口，换端口时易误诊 |
| W25 | `web/routes.py:433–444`、`adapters/grok_diagnostics.py:126–139`，`WORKBENCH_GROK_DIAGNOSTIC_` 下的 `CONVERSATION/JOB/DB` | 变化 · 诊断开关 | 本机会话定向单端诊断沿用，新增协作诊断另核任务和数据库身份并排除默认库 | 分开说明触发条件，保持范围限定 | 可复现实验且不扩展到普通会话 | 仅设置一个变量可能得不到预期证据 |
| W26 | `prompts/context.py:81,88`，`AGENTS.md` 和 `specs/README.md` | 延续 · 项目入口 | 固定读取工作目录入口与索引 | 保留名称并检查缺失提示 | 跨调用可重复定位 | 改名会打断上下文装配 |
| W27 | `adapters/web_backends.py:117–118,381–404`、`adapters/grok_diagnostics.py:155–156`，`agent-workbench-`、`codex-answer.txt`、`grok-prompt.txt`、`workbench-files.md`、`workbench_files` | 延续 · 内部命名 | 临时目录、提示、结果与工具服务需要配对 | 保留内部名，改动时成对校验读写方 | 避免相互找不到文件或工具 | 独立改名会破坏已有调用 |
| W28 | `execution/migration_barrier.py:11`、`execution/service_instance.py:23`，`.migration.lock` 和 `.service.lock` | 延续 · 跨进程互斥 | 由数据库名派生相同锁路径 | 保留命名，迁移时检查新旧实例互斥 | 避免并发身份分裂 | 任意改名会使旧版失去互斥 |
| W29 | `agents/agent_registry.py:22,81–84`、`agents/session_configuration.py:36–39`，`codex/dsh/grok` | 延续 · 适配器和快照白名单 | 限制可用后端及可记录字段，外部 ID `deepseek-harness` 映射到 `dsh` | 保留明确准入，扩展时逐字段核对 | 限制配置误入快照 | 新后端缺少配套声明时被拒绝 |
| W30 | `adapters/grok_adapter.py:49–65,79–83`，`end_turn/EndTurn`、`--no-subagents`、最终 `--deny *` | 变化 · 完成与工具约束 | 成功需结束证据与唯一会话 ID。`cancelled` 单列为取消，未知原因拒绝。最终或受限并行另禁工具和网页搜索 | 保留显式判定，升级时验证输出格式 | 避免把取消算作成功 | 新的正常结束标识仍需适配 |
| W31 | `adapters/workspace_files.py:132–133`、`adapters/grok_diagnostics.py:15`、`storage/database_schema.py:14` | 变化 · 协议版本 | MCP `2024-11-05`、文件服务 `1.0`、诊断 1，数据库从 2 升至 5 | 按各自契约保留并核对迁移 | 避免混用版本 | 沿用旧数据库版本描述会误判兼容性 |
| W32 | `adapters/workspace_files_windows.py:50–63`、`execution/managed_process.py:206,226–230` | 校正 · Win32 常量 | 旧基准 `execution/managed_process.py:183` 和当前代码均写 `0x2000` 并注释 `KILL_ON_JOB_CLOSE`，十进制为 8192 | 保留 ABI 取值，撤回旧摘要“裸 8192”判断 | 减少无效改动 | 按旧文会重复提出已说明的语义 |
| W33 | `web/page.py:377`、`web/transport.py:45`，`zh-CN` 和 `AgentWorkbench/0.1` | 延续 · 本地化和标识 | 中文日期与 HTTP 服务标识 | 按显示需求和服务版本分别维护 | 便于扩展语言 | 固定显示与标识仍受限 |
| W55 | `documents/retrieval.py:10–22`，NFKC、ASCII 词、U+3400–U+9FFF 双字切分、1–6 级标题及代码围栏 | 新模块 · 检索规则 | 固定分词及 Markdown 结构识别 | 用中英混合和边界字符样例固定预期 | 便于评估检索变化 | 范围外字符可能缺少匹配词 |
| W56 | `web/routes.py:27–30`、`web/mermaid/frame.html:3–5`、`web/mermaid/render.js:4–29`、`web/page.py:1018,1085–1086,1129` | 新模块 · 图表资源和渲染边界 | 固定 Mermaid 11.12.2，严格模式与来源校验，仅允许 flowchart、sequenceDiagram，过滤 SVG，两处等待各 5 秒，缩放 0.25–4 倍 | 版本和引用成套更新，保留图型及内容限制 | 升级可核对资源和渲染约束 | 引用分叉会加载失败，复杂图可能超时 |
| W57 | `web/page.py:125,138,192,784,1144,2361,2397`、`web/docs_page.py:20–21,181` | 补发现及扩展 · CSS 与滚动 | 主界面断点 500/760 像素，资料页 700/1,100 像素。主消息、直连、资料页跟随阈值分别为 100/70/32 像素 | 按页面保留差异并验证临界宽度与滚动 | 便于检查窄屏和阅读位置 | 后续独立修改可能造成跳滚或遮挡 |
| W58 | `web/text_chat_http.py:19–50,57–68`、`api_chat/vault.py:22–26,48,75–78`、`api_chat/policy.py:38` | 新模块 · 存储和凭据契约 | `AGENT_TEXT_CHAT=1` 配合独立 `AGENT_TEXT_CHAT_ROOT`，数据库路径摘要分区。Windows 凭据目标前缀 `CoAgent/DeepSeek/`、格式 `CoAgent1:`、密钥 8–512 个可打印 ASCII 非空格字符 | 保留隔离、校验和版本前缀，说明迁移时的身份校验 | 能预期更换数据库或根目录后的授权范围 | 迁移后旧凭据可能不可见，格式标志易被误报成真实密钥 |
| W59 | `collaboration/attempt_identity.py:12–13,36,77`、`collaboration/retry_coordinator.py:26–29`、`collaboration/waiting_scope.py:9–10`、`collaboration/recovery_closure.py:14–15`、`collaboration/production_deadline.py:15` | 新模块 · 重试与恢复标识 | 语义版本 1、重试阶段 v1、等答范围版本 1，关闭、答复和到期操作使用固定前缀 | 保留版本与保留字，核对旧数据兼容性 | 能按原语义复核任务 | 任意改名可能使历史记录无法识别 |
| W60 | `web/model_http.py:14–15`、`web/text_chat_http.py:16`、`web/docs_http.py:11,32–41`、`web/page.py:1819,2673,2696,2709`、`web/docs_page.py:138,201–222,249–273` | 新模块 · 相对端点 | 模型设置与会话重置、`/api/text-chat/` 和 `/api/docs/` 由服务与页面分别引用 | 保留相对路由并成对检查方法和路径 | 更改端口仍能使用同源地址 | 单独改名会导致页面请求失败 |
| R1 | `main.py:39–54,61`，`codex exec`、`resume`、`--json`、`--skip-git-repo-check`、300 秒 | 延续 · 旧命令行入口 | 独立 REPL 依赖 PATH 和固定命令格式 | 注明适用 CLI 及超时，如仍需与 Web 等价再共用发现逻辑 | 可识别独立入口所用版本，需同步帮助 | 环境或 CLI 变化时可能只在此入口失败 |
| R2 | `web_chat.py:33,53–54,57,86–97,100–103,110–122,139–149,389–395`，`workspace-write`、`headless`、`DSH_HEADLESS_PATCH`、`AGENT_BRIDGE_DB` | 变化 · 根入口配置 | 三端共用工作台解析函数。CLI 可用性展示缓存 300 秒，执行时重新解析。旧 1,200 秒默认时限已取消，见 W03、W13 | 保留注入点，分别标明数据库、上下文和 CLI 默认值 | 能追到实际设置来源，避免重复抽取 | 沿用旧判断会把引用改成第二套实现 |
| R3 | `.codex/config.toml:1–2`、`tests/verify/run_mxc_unit.py:154–163,243`，`windows.sandbox=mxc` | 延续 · Windows 后端 | 项目设置与验证脚本明确选择 MXC，另核验实际后端 | 保留显式请求和核验，升级时复核两处 | 防止把回退算作 MXC 验证 | 后端名称变化时验证会中止 |
| R4 | `dsh-headless-auth.patch.yml:1–6`，`credentials`、`authorization`、`deepseek-account` | 延续 · 插件标识 | 补丁要匹配厂商插件 ID | 保留三项，升级时核对补丁加载和 ID | 能定位认证配置差异 | 厂商改名后补丁可能失效 |
| R5 | `requirements.txt:1`，`mcp>=1.9,<2`。`mcp/bridge.py:11`、`tools/req005_acceptance/acceptance.py:335,393`、`tools/req005_acceptance/README.md:7` | 校正 · 依赖范围 | MCP 及其传递依赖与验收工具的 PyYAML 分属不同环境，后者已有前置说明 | 保留分层，若需自动重建可单列验收工具依赖 | 便于复现且不扩大生产依赖，需维护额外清单 | 只照根清单准备验收机可能缺 yaml，见下文实查 |
| R6 | `collaboration_ui.js:34`、`web/page.py:1411`，`/api/collaboration/action` | 延续 · 相对端点 | 路径随当前源和端口解析 | 保留相对路径，文件使用情况见 R11 | 换端口时无需改客户端 | 没有固定主机问题，接口改名时仍需对齐 |
| R11 | `collaboration_ui.js:2,25,49`、`web/page.py:1348,1400,1426`、`web/routes.py:131–134`，`collaborationDrafts`、`collaborationAction`、`renderCollaboration` | 补发现 · 保留的独立脚本 | `docs/design/SOURCE_LAYOUT_DESIGN.md:26,136` 明确保留根 JS。首页内嵌同名实现，未见按文件名加载 | 标明首页维护位置，保留原文件，若调整先核外部依赖 | 能明确维护位置，须顾及外部使用者 | 误改非生效副本可能无效，两处行为可继续分化 |
| R12 | `.github/workflows/offline-ci.yml:4–7,15–27,53–62`，`windows-2025`、20 分钟、Python 3.13.7、Node 22.20.0、7 天 | 新文件 · CI 固定版本 | 触发分支、Actions 提交号与产物保留期限定复现范围 | 保留版本锁，定期确认 main 及两个演示分支触发范围 | 构建可追溯，升级需联动 D20、T11 | 旧分支策略可能遗漏预期触发，未核远端使用状态 |
| T1 | `tests/verify/verify_real_backends.py:1–6`，用法示例 `<本机盘符>/Python/python.exe` | 延续 · 注释路径 | 只出现在版本探测说明 | 写成已验证解释器占位符及仓库相对命令 | 复制前能明确需选宿主 | 原命令在异机可能无法复制执行，脚本自身未强制该路径 |
| T2 | `tests/verify/run_mxc_unit.py:211–216,243`，`codex`、`.venv/Scripts/python.exe`、`:workspace` | 延续 · 可覆盖默认 | Windows MXC 验证入口为三个参数提供默认值 | 保留参数覆盖，注明与 Web 日常宿主的区别 | 便于在相同环境复验 | 其他布局需手工指定参数 |
| T3 | `tests/verify/smoke_test.py:56,64–66`，`http://127.0.0.1:8765` | 延续 · 冒烟地址 | 可传 `--base-url`，限制本地 HTTP | 随 R10 同步端口，保留回环校验 | 可验证非默认实例 | 默认地址未必指向本次实例 |
| T5 | `tests/unit/test_collaboration_actions.py:83–89`、`tests/unit/test_capabilities.py:164,175`、`tests/unit/test_service_instance.py:67`，`127.0.0.1`、端口 0 | 延续 · 回环隔离 | 让系统分配端口，测试使用实际绑定值 | 保留回环和动态分配 | 降低并行用例互相干扰 | 现有做法风险低，依赖主机允许本地监听 |
| T6 | `tests/unit/test_collaboration_actions.py:89,109`、`tests/unit/test_capabilities.py:172,175,186`、`tests/unit/test_managed_process.py:92–103`，5、3、30 秒 | 延续 · 测试等待 | 请求超时、线程回收与模拟长进程用途不同 | 按用途命名，保留长进程与超时的时间差 | 慢机失败时更好定位，需维护时序关系 | 机械同步为同一秒数会破坏取消场景，现值在慢机可能抖动 |
| T07 | `tools/r3_main_sync/sync_core.py:8–10,54,80,112,131,171`、`tools/r3_main_sync/r3_main.ps1:3`，用户目录下固定项目及包根、509 项、schema4 | 新文件 · 固定部署范围 | 目标、清单和旧库校验用于一次交付，`tools/r3_main_sync/README.md:3` 已限定用途 | 保留冻结约束，复用前重审对应包，见 H13 | 不破坏旧证据，移植需重新准备 | 当作当前通用脚本会因路径、版本或包校验失败 |
| T08 | `tools/req005_main_sync/req005_sync.py:17–23,245–247`、`tools/req005_main_sync/README.md:5,38,130`、`tools/req005_acceptance/acceptance.py:26–29,136–143` | 新文件 · 定版交付与示例 | `036154…`、`release/req004-routing-delivery`、schema5、DSH 指纹及隔离版本 3 用于验收。两处 `$ReqPy` 示例写死本机解释器 | 固定校验保留，可复制说明用 `<基础 Python>`，工具依赖见 R5 | 保留防误用约束，减少示例对盘符的依赖 | 异机照抄示例失败，冻结工具也不能直接用于后继版本 |
| T10 | `tools/r6_r7/r67_tools.py:149–150,180–184`、`tools/r6_r7/prepare.ps1:5`、`tools/r6_r7/start.ps1:5`、`tools/r3_main_sync/sync_core.py:131`、`tools/req005_acceptance/acceptance.py:610,718` | 新文件 · 隔离端口 | R6/R7 固定包核对 schema4，用 8800–8999 排除 8877，默认 8898。R3 夹具用 8899，REQ-005 验收排除 8765 | 按交付包保留隔离范围与版本检查，测试先确认占用 | 避免碰到日常端口，仍需遵守工具约束 | 照搬另一工具的端口可能被拒或冲突 |
| T11 | `tools/ci/manifest.py:2–29`、`tools/ci/package_artifacts.py:8–9`、`tools/ci/run_offline.py:39–40,55–63`，16 项、45/900 秒、单文件 1 MiB | 新文件 · 离线 CI | 固定测试选择、上限及产物白名单便于审计 | 保持显式清单，与契约测试、D20 联动 | 复现范围可核查，新增用例须显式审定 | 新增测试不会自动进入这 16 项 |
| T12 | `tools/demo/build_demo.py:10–27,44–76`、`examples/demo/story.json:2–20`、`tests/unit/test_demo_builder.py:68–70`，schema 1、3 个任务、9 个事件、12,000 字符 | 新文件 · 模拟演示 | 构建器依赖固定 ID、次序及依赖边 | 样例、构建器与断言同步更新 | 能复现示例并检查依赖 | 单改样例可能使构建失败 |
| T13 | `tools/performance/core.py:7–8,21`、`tools/performance/fixture.py:47,60`、`tools/performance/harness.py:47–48,162`，720 秒、470 次启动、6 并发、4096 字节、5/15 秒 | 补发现 · 实验预算 | 实验限制资源和注入延时，旧基准已含该工具 | 保留原实验参数，复用时显式记录差异 | 便于跨次比较，需保留环境说明 | 外推到产品会误判容量 |
| T14 | `start_timeout_test.ps1:3`、`tools/timeout_test_environment.py:93–107,121–130,140–146`，18765、三端 0、等答 180 秒、恢复 1 | 新文件 · 隔离测试 | 脚本核对隔离目录与格式 1 的标记并断言期限，关联 R07、R09 | 保留显式测试条件，分开说明 CLI 时限和等答 | 可核对测试意图，需同步两端参数 | 单改默认值可能触发断言或改变测试含义 |
| T15 | `tests/unit/test_daily_startup.py:38–49`、`tests/unit/test_service_instance.py:39–43`，8879、PowerShell 5.1、0/18765 | 扩展 · 入口契约 | 新日常入口测试锁定参数顺序和环境，实例端口场景旧版已有 | 保留有意断言，重构时核实哪些顺序必须固定 | 可以发现启动回归，需同步入口变化 | 无关顺序调整也可能导致测试失败 |
| T16 | `tests/unit/test_collaboration_entry.py:18–34`、`tests/unit/test_api_chat_service.py:19–20`，`RUN_LIVE_AGENT_TESTS=1`、180 秒、只读、`deepseek-flash` | 扩展 · 测试身份 | 旧 live 探针需显式启用，新增直连测试用合成数据 | 分别维护实际 CLI 前提和离线模型夹具 | 避免将样例当成真实模型，变更需更新期望 | 角色或模型目录变化时测试可能失效 |
| T17 | `tests/integration/docs_panel.cjs:12,16–18,165–170`、`tests/integration/README.md:8,15–29`，Chrome 默认安装目录及 `COAGENT_BROWSER_EXECUTABLE` | 新文件 · 浏览器前提 | 该页面脚本用 Chromium 调试协议，联合测试另有 Playwright 环境 | 按脚本说明浏览器、模块和 Python 覆盖方式 | 减少误装依赖，需区分两套入口 | 非默认布局下可能找不到浏览器 |
| T18 | `tests/fixtures/concurrency_fixture_server.py:126–137`、`tests/fixtures/concurrency_fixture_supervisor.py:57–63`、`tests/fixtures/link_fixtures.py:8–13` | 扩展 · 夹具隔离 | 旧脚本覆盖 HOME、USERPROFILE、CODEX_HOME 等，链接夹具另用 `COAGENT_LINK_FIXTURES` | 保留隔离和显式目录检查，按夹具职责清理 | 减少误读用户配置 | 现有隔离有益，新增配置变量时仍可能漏隔离 |
| T19 | `tests/verify/verify_job_recovery.py:145,199–206`、`tests/verify/verify_task6_breakaway.py:249,321`、`tests/verify/verify_task6_prereqs.py:363`、`tests/verify/verify_task6a.py:165` | 补发现 · 历史验收脚本 | `0x08000000`、5/8/10/15 秒及启动时间偏移 3,600,000 毫秒用于特定进程场景 | 保留平台语义，复用前注明版本和场景 | 能区分系统标志、等待和模拟偏移 | 直接套用可能把实验阈值当作生产默认 |

## E．文档层

本节保留现行操作、示例和历史材料的区别。以下定位对应待修订或应保留的原文，本轮仅更新清点记录。

- **D09**　`storage/database_schema.py:14,196–224` 在有表的旧库未显式允许升级时拒绝普通启动。`web_chat.py:767,782,828–832` 传递升级选项。两份指南须回到根 README 第 94 行的旧版入口、停止写者、核对原路径、备份及协调迁移边界。
- **D12**　`adapters/grok_adapter.py:69–83` 与 `adapters/web_backends.py:386–407` 显示普通调用请求 Read、Grep、Bash 和 `Write(./**)`，按条件附加 Git 和工作区工具。专门 final 与受限并行走拒绝工具分支，参见 `adapters/parallel_policy.py:318–326,392` 和 `docs/design/GROK_WORKSPACE_WRITE_DESIGN.md:198`。未据此推断操作系统实际权限。
- **D07**　旧 `web/page.py:760` 固定三秒。现行 `web/page.py:1613–1624,2723–2731` 每 500 毫秒判断，有待回复 Agent 或距上次定时刷新至少 3 秒时尝试刷新，进行中的请求可复用。倒计时每秒局部更新，能力探测缓存和冷却见 W12，CLI 可用性展示另有 300 秒缓存，见 R2。
- **D13**　旧 `docs/guides/MCP_SETUP.md:107` 的逐个任务口径仍适用于默认模式。`web_chat.py:171–180` 与 `collaboration/collaboration_service.py:455–462` 另有显式开启、通过准入后才适用的 Codex/Grok 只读双路，见 W38、W43。

### 高优先级 · 权限和启动边界

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| D06 | `docs/architecture/WORKBENCH_CALL_FLOW.md:357–359`，`docs/drafts/CODEX_GIT_PROFILE.md:5`，`docs/design/GROK_ADAPTATION_DESIGN.md:66`，`step1-git`、`feature/GitDiscussion` | 变化 · 权限绑定 | Codex 请求特定配置依赖指定根目录，Grok 在指定项目及分支增加 Git 规则 | 与 W01、W02 联动，明确适用条件及普通 Bash 的请求范围 | 迁移和权限审核更准确，需同步源码 | 换目录后可能错误预期权限，或误以为其他分支完全禁止 Git |
| D09 | `docs/guides/MCP_SETUP.md:119`，`docs/guides/WEB_COLLABORATION_GUIDE.md:84`，`README.md:94`，`schema4/schema5` | 新引入的文档偏差 · 版本门槛 | 两份指南仍把 schema4 列作普通启动版本，当前代码拒绝普通启动非空 schema4 库 | 统一引用 README 的版本与协调迁移边界 | 避免错误启动，需随 schema 更新 | 非空旧库普通启动被拒绝，可能诱发误用迁移参数 |
| D12 | `README.md:172`，`docs/guides/MCP_SETUP.md:9`，`docs/architecture/WORKBENCH_CALL_FLOW.md:357`，`dontAsk`、`Read/Grep/Bash`，漏列 `Write(./**)` | 新引入的文档偏差 · 权限说明 | 当前普通调用已附加工作区写入规则 | 同步三处说明，明确普通、专门 final、受限并行的区别 | 用户能准确判断启动参数，需随适配器同步 | 用户可能低估普通调用显式请求的写入范围 |

### 中优先级 · 安装、复现及运行说明

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| D04 | `docs/guides/MCP_SETUP.md:60–81,111–117`，`docs/guides/WEB_COLLABORATION_GUIDE.md:26`，`dsh.cmd`、`app.asar`（见 `adapters/deepseek_command.py:25–35`）、`ELECTRON_RUN_AS_NODE`、`DSH_HEADLESS_PATCH` | 变化 · 厂商布局 | Windows 标准安装回退须未设 `DSH_CLI` 且通过能力核验 | 分开说明桌面配置、headless 配置和 CLI 发现 | 避免误改桌面配置，需随版本更新 | 容易误判 PATH、覆盖参数或认证问题 |
| D07 | `docs/guides/WEB_COLLABORATION_GUIDE.md:36–52,68`，`docs/guides/MCP_SETUP.md:131,147–148,161`，`1200/180/300/30/3` 秒 | 变化 · 超时及刷新 | 1200 已成为显式示例，主页面按待回复状态调整刷新周期 | 将 CLI、独立 live 测试、缓存、冷却、任务轮询分开说明 | 各种超时和刷新现象可分别解释 | 固定三秒描述仍可能误导排障 |
| D10 | `docs/guides/AGENT_PROGRESS_DISPLAY.md:19,25–30,35–42`，`<项目根>`、`<基础 Python>`、开发分支、8765 | 新文档 · 本机复现 | 固定当时开发分支及启动环境，`docs/guides/WEB_COLLABORATION_GUIDE.md:34` 仍链接该指南 | 历史复现保留条件，日常重启直接引用 README | 换机后便于操作，保留原实验证据 | 从通用指南进入后容易复制错误环境 |
| D11 | `docs/drafts/WORKBENCH_EXECUTION_TIMEOUT_DISCUSSION.md:341,347–374`，`<项目根>`、`<基础 Python>`、隔离测试目录、18765 | 新增 · 本机测试入口 | 已实施测试操作包含本机绝对路径 | 把可复用步骤改作参数占位，保留隔离目录约束 | 降低换机成本，需核对测试入口 | 无对应目录或解释器时复现失败 |
| D13 | `docs/guides/MCP_SETUP.md:109`，`README.md:139,156–157`，`docs/architecture/ARCHITECTURE.md:193`，`AGENT_R6_READONLY_PARALLEL=1`、宽度 2 | 实现变化后旧表述失效 · 并行规则 | 原有每次一个就绪任务的说明未覆盖受限双路能力 | 明确默认串行及合资格 Codex/Grok 双路例外 | 便于解释并发和降级行为 | 可能错误判断调度结果或并行权限 |

### 低优先级 · 默认值、示例及契约

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| D01 | `docs/guides/MCP_SETUP.md:121`，`docs/guides/WEB_COLLABORATION_GUIDE.md:86`，`README.md:81,87–88`，`127.0.0.1:8765` | 变化 · 默认地址 | 两份指南已注明默认值及实际启动输出 | 保留回环地址，统一说明 `--port` 和 `-Port` | 换端口时更容易操作 | 当前风险较低，后续默认值可能漂移 |
| D02 | `docs/guides/MCP_SETUP.md:15,30–36,75,119`，`docs/guides/WEB_COLLABORATION_GUIDE.md:73,84`，`README.md:38–52`，`.venv\Scripts\python.exe` | 变化 · Windows 布局 | MCP、开发测试与 Web 宿主现已区分 | 按用途标明虚拟环境和 `<BASE_PYTHON>` | 避免错误选择 Web 宿主 | 旧命令可能被直接复制用于 Web |
| D03 | `docs/guides/MCP_SETUP.md:8,11`，`README.md:166–168`，`GROK_CLI`、`.grok/bin/grok.exe`、`~/.grok/config.toml` | 延续 · 厂商布局 | CLI 查找与 MCP 注册配置用途不同 | 标明显式配置、PATH、用户目录的顺序 | 排查安装问题更直接 | 厂商布局变化时说明可能失效 |
| D05 | `docs/guides/MCP_SETUP.md:143–146`，`github.com`、`chatgpt.com`、HTTPS HEAD | 延续 · 探测目标 | 固定检测范围与实现一致 | 保留目标，说明仅证明指定探测结果 | 避免扩大网络能力结论 | 读者可能误以为所有站点和推送均可用 |
| D08 | `docs/guides/MCP_SETUP.md:88–91,97`，`vendor="OpenAI"`、`model="deepseek-v4-pro"` | 延续 · 登记示例 | 示例身份不代表本次调用实际模型 | 保留示例并要求按实际身份填写 | 降低模型登记错误 | 示例可能被复制成失实身份记录 |
| D14 | `README.md:68–81,158–161`，`docs/guides/WEB_COLLABORATION_GUIDE.md:54–68`，`AGENT_A4_DEADLINE`、默认 180 秒、覆盖示例 300 秒、恢复开关 | 新功能 · 启动默认 | A4 回答窗口、执行恢复和 CLI 超时分别配置 | 保留默认表，区分脚本与直接 Python 入口 | 减少重复配置和误解 | 默认调整时多入口文档可能漂移 |
| D15 | `docs/guides/WEB_COLLABORATION_GUIDE.md:11–13,21–26`，`GPT 6.3 Astra`、Grok 4.7/4.5、DSH 两个已核版本及档位 | 新功能 · 模型示例 | 本机动态目录、验证样本和回退目录来源不同 | 明确示例、回退与本次实际模型的证据来源 | 减少误报模型和档位 | 用户可能把示例或偏好当成运行事实 |
| D16 | `docs/guides/PROJECT_DOCS_QA.md:9,25,46–59`、`docs/guides/PROJECT_DOCS_QA_DELIVERY.md:46–54`，`0.174.0-alpha.17`、`c6daa68b…`、8899/8765 | 新功能 · 受审运行时 | 资料问答要求独立受核映像，端口分别用于隔离示例和交付入口 | 保留版本及摘要约束，明确更换映像的核验要求 | 可复现且减少误用普通 CLI | 新版本安装后可能不满足准入条件 |
| D17 | `docs/guides/PROJECT_DOCS_QA.md:82–95`，问题 2,000 字符、近 5 轮共 12,000 字符、每次生成 180 秒、整个问题 360 秒 | 新功能 · 资源预算 | 资料服务有独立预算和环境变量覆盖 | 继续以 `documents/budgets.py` 为默认值依据 | 预算可核对，调整时需同步 | 文档漂移会造成容量和等待预期错误 |
| D18 | `docs/guides/REQ015_ISOLATED_CHECK.md:8–10,31,43–49,72,85`，本题 4,000 字符、合计 12,000 字符、5 对、30 分钟、付费验证 512 tokens | 新功能 · 业务和验收限制 | 产品上下文、空闲连接限制与专用实跑预算不同 | 分列产品限制、离线演练和付费验证限制 | 降低误判费用及上下文上限的可能 | 可能把试点模型和输出限制误当产品通用限制 |
| D19 | `docs/design/DEEPSEEK_HYBRID_ACCESS_DESIGN.md:104`，`api.deepseek.com`、`/models`、`/chat/completions` | 新功能 · 服务端点契约 | 直连功能限定 HTTPS 目标及操作 | 保留目标约束，供应商接口变化时同步核验 | 保持已设计的数据发送范围 | 厂商变更后可能连接失败 |
| D20 | `docs/guides/REPRODUCIBLE_DEMO_CI.md:16,128,148,230,257–259`，`windows-2025`、Python 3.13.7、Node 22.20.0、16 项、1 MiB、7 天 | 新功能 · CI 契约 | 固定版本、测试集和产物限制用于复现 | 保留固定值，与工作流和工具共同维护 | 构建结果更可追溯，升级需要联动 | 版本或保留期变化后复现说明可能过时 |
| D21 | `specs/AGENT_DISCUSSION_SPEC.md:76–83`，默认 20、上限 100（W21） | 旧版补发现 · 协作契约 | 规范和执行层均规定调用预算 | 保留规范值，修改时联动协议、校验与数据库默认值 | 预算含义统一，调整需跨层核对 | 规范与实现漂移会导致错误预算判断 |

### 低优先级 · 历史、归档与排除项

| 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
|---|---|---|---|---|---|---|
| H01 | `docs/archive/p0-2/P0-2_VERIFY_LOG.md:257`，`AppData\Local\Programs\DeepSeek Harness` | 延续 · 归档权限 | 当时记录的待定读取权限 | 保留原文，维持归档标识 | 保留历史授权边界 | 误读时可能当成现行授权 |
| H02 | `docs/archive/p0-2/TEST_P02_SMOKE.md:19–40`，`127.0.0.1:8765`、`.\smoke_test.py` | 延续 · 旧操作 | 反映旧目录及原验收环境 | 保留快照，当前操作引用 `tests/verify/smoke_test.py` | 历史与现行命令可区分 | 复制旧相对路径可能失败 |
| H03 | `docs/drafts/CODEX_WINDOWS_VENV_DLL_MXC_INVESTIGATION.md:7–8,23,118–120`，Win11 25H2、`88b3b73`、`<PID>`、`step1-git` | 保留 · 故障取证 | 固定现场版本、进程与权限 | 保留脱敏记录 | 可追溯原故障 | 正确归档时无运行影响 |
| H04 | `docs/drafts/SKILL_MECHANISM_DISCUSSION.md:211–212`，`grok.EXE`、`<run/session>` | 延续 · 实验记录 | 标识当次真实实验 | 保留原证据，汇总按占位符展示 | 保持可追溯性 | 跨任务复用标识会误归因 |
| H05 | 旧基准 `docs/drafts/README.new.md:33–38`，`.venv`、8765/8766 | 已消除 · 旧草稿 | 现行 Git 树已无该路径，删除记录 `54fc297` | 保留编号和历史状态 | 避免重新计入现行问题 | 沿用旧摘要会形成误报 |
| H06 | `docs/drafts/SOURCE_LAYOUT_DESIGN.md:201`，`entrypoints/web_chat.py --port 8766` | 延续 · 失效候选 | 草案提出的入口布局未成为当前入口 | 引用正式设计与根 `web_chat.py` | 防止复制未落地命令 | 直接运行候选命令会找不到文件 |
| H07 | `docs/drafts/AGENT_SPEC_COMPLIANCE_RESEARCH.md:56–57`、`docs/drafts/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md:65–68`、`docs/design/GROK_ADAPTATION_DESIGN.md:12`，GitHub/Grafana/x.ai URL | 延续 · 外部依据 | 研究及设计引用 | 保留引用，使用时核查时效 | 保留来源与论证链 | 链接或厂商说明可能变化 |
| H08 | `docs/drafts/abandoned/concurrency-benchmark/tools/benchmark_concurrency.py:33`，`Path(value).absolute()` | 校正 · 排除 | 路径由传入值动态生成 | 保留编号，排除硬编码缺陷统计 | 消除绝对路径误报 | 机械匹配会虚增问题数 |
| H09 | `postmortem/P0-2_POSTMORTEM.md:70–75,83–94`，当时 `web_chat.py` 第 1704 行等旧定位、D1–D6/P1–P12 | 旧版补发现 · 复盘定位 | 引用当时的源文件结构，当前 `web_chat.py` 共 852 行 | 保留历史位置，必要时增加对应版本说明 | 便于按旧版本追溯 | 按当前文件行号查找会失败 |
| H10 | `docs/drafts/abandoned/concurrency-benchmark/tools/benchmark_concurrency.py:399–436`，3049、1/2/4/8、7200/900 秒、1000/100 | 旧版补发现 · 废弃实验参数 | 固定种子、负载和超时用于实验重现 | 保留废弃标识及参数，重启研究前重新判定 | 原实验可追溯 | 误用时可能产生过长实验或错误性能结论 |
| H11 | `docs/verification/DLL_MXC_IMPROVEMENTS_VERIFICATION.md:8,30–31,55`，8766/8765、`AGENT_BRIDGE_DB` | 新材料 · 历史验证 | 记录隔离实例、主实例和失败现场 | 保留当次环境及失败证据 | 可解释宿主选择的历史原因 | 直接照搬可能连接错误实例 |
| H12 | `docs/verification/REQ-005_ACCEPTANCE.md:49–54`，120/1200 秒 | 新材料 · 旧超时记录 | 当次工具曾覆盖为 120 秒，后恢复当时应用的 1200 秒默认 | 保留原记录，与 D07 标注时点关系 | 能还原失败原因及后续变化 | 可能被误引为当前产品默认 |
| H13 | `docs/architecture/ARCHITECTURE.md:223`、`docs/architecture/WORKBENCH_CALL_FLOW.md:271`，固定包名 `REQ004_R3_MAIN_SYNC_V1` | 新材料 · 冻结部署约束 | 对应一次性生产同步工具的固定包根 | 保留固定部署条件，标明适用版本和禁止日常重放的边界 | 保持部署证据及校验条件 | 可能被误作通用项目目录要求 |
| H14 | `docs/guides/REPRODUCIBLE_DEMO_CI.md:37–49,251–259`，`bbd5f31…`、run #2、7 天 | 新材料 · CI 验收快照 | 具体提交、运行和产物只证明当次结果 | 保留 SHA 与自足验收记录 | 证据能够区分版本 | 可能把旧 CI 成功误用于当前提交 |

## 凭据结论

工作台静态检查未确认内嵌真实凭据。`web_chat.py:55` 动态生成能力令牌，`web/routes.py:131–134` 注入页面。T16 的合成数据和格式规则不作真实凭据计数。未做专项凭据审计或全历史扫描。

## 缺口与限制

- 文件覆盖按 Git 跟踪范围计。大型测试、工具和文档按模式与关键上下文检查，未逐行人工通读全部文件。未穷举每个 SQL 字段、HTTP 状态码、布局像素或延时常量。归组与优先级均为本轮审阅建议。
- 未启动服务、运行产品测试、迁移数据库、调用真实模型或核验权限、联网、付费行为、性能及外部链接。未确认 R11 仓库外引用、R12 分支策略的现行需求和冻结工具今后是否重用。D10、D11、T08 均有限定场景，保留其历史条件。

### 复核结论

两位协作者复核的是 6256 生成的 0.2 审阅稿，报告 Git blob 为 `de6e760c1d0ca4cc2c253c3cdb125e763f8bea1d`，索引为 `9125809f39568f9b1951c86eb092451f4a2cd83c`。以下记录和状态由负责人在复核后补入，排查明细和统计保持原样。

- **准确性**　DeepSeek Harness（6257）复算编号、优先级和去重统计，抽查五类来源，用 Python 和 Node 复现 W40 的四组表达式匹配结果。核对旧表和布局设计后，撤回初扫时对 T3/T6 的倒置解释和删除 R11 的建议。
- **完整性**　Grok（6260）通读报告及 0.1 历史区，交叉核对源码和指南，沿用负责人核验的指纹及文件清单。6258 取消，未计作复核意见。两位复核者均同意交付，无保留异议。
- **负责人处理**　保留 W34 的接口层差异、D09 和 D12 的高优先级。采纳三项说明，R5 的 MCP 版本范围未锁定精确版本，W40 属于前后端重复维护的广播规则，D06 回指 W01 和 W02，不另计一组。D08 的厂商与模型取自两条不同的登记示例。已核实 H05 的旧草稿在提交 `54fc297` 中删除。

### 索引同步记录

依据 entry-6248 的两份独立复核意见，Codex 同意将 `docs/drafts/README.md` 中本报告的入口从“待独立复核”更新为下列文字，并补记索引历史。保留原链接、排序及汇总时的历史记录，便于区分本次审阅和后续优化决策。

> 硬编码与绝对路径排查 0.2 审阅稿，覆盖 456 个跟踪文件，126 个编号，17 组去重问题。已完成独立复核和负责人审定，待用户审阅，未实施优化。

## 0.1 原报告（历史对照）

下方保留 entry-4278 的原结论及当时范围。为区分版本，旧标题降一级，排除项用通用范围描述。旧稿中 R2、R5、W32 等判断的校正及后续实现变化见上文，不作为当前操作依据。

> | 字段 | 值 |
> |---|---|
> | 版本 | 0.1 |
> | 状态 | 讨论中（改进仅为建议，尚未授权或实施） |
> | 来源 | entry-4278 三端只读清点与汇总（Codex / DeepSeek Harness / Grok） |
> | 基准 | 提交 `88b3b73751ccfaeaf66402e9f310ee5e64e94ae0`（`feature/GitDiscussion`） |
>
> ### 概述
>
> 本报告记录对 `step1` 项目进行的一次全量只读排查，目标为定位项目中「硬编码值、绝对路径及类似固定项」，逐条标明位置、类别、推测原因、改进方式，以及改进与不改进的后果，并按优先级排序。排查仅做静态清点与归因，**未实施任何修改**；文中的「改进方式」均为建议，须另行授权并评估后再落地。
>
> ### 排查范围与方法
>
> - **workbench/**（45 个 Python 文件，含 `web/page.py` 内嵌 JavaScript）—— Codex 清点，编号 W01—W33。
> - **tests/**（unit/verify/fixtures）＋ 根目录脚本与配置（`main.py`、`web_chat.py`、`agent_bridge.py`、`inspect_execution.py`、`collaboration_ui.js`、`requirements.txt`、`.codex/config.toml`、`dsh-headless-auth.patch.yml` 等）＋ `tools/` —— DeepSeek Harness 清点，编号 R1—R6、T1—T6。
> - **docs/** 与 **specs/** —— Grok 清点，编号 D01—D08、H01—H08。
> - 排除自动生成物和依赖目录等。
>
> 类别覆盖：绝对路径、硬编码可执行文件/CLI 路径或名称、魔法数字（端口/超时/阈值）、硬编码 URL/端点、凭据、环境变量名/文件名/目录名。位置一律用仓库相对路径表示；涉及个人主机绝对路径的字面值按文档管理规范用占位符表示，不在本报告中作为定位引用。
>
> ### 总体结论
>
> 真正的「硬编码/绝对路径」问题集中在三处：**① 本机目录 + 分支写进代码的权限授权（W01/W02）**；**② CLI 发现与厂商安装布局在 workbench、根 `web_chat.py`、测试三处重复维护**；**③ `requirements.txt` 依赖清单不全（R5）**。其余大多是「魔法数字/阈值分散」与「应保留的协议/契约常量」，以及文档层的历史引用。三份排查均未发现内嵌真实凭据。
>
> ### A．高优先级：本机路径 / 分支 / 权限绑定（可移植性 + 安全边界）
>
> | 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
> |---|---|---|---|---|---|---|
> | W01 | `workbench/adapters/web_backends.py:111` 硬编码本机 step1 项目绝对路径（个人用户名段省略）；`:113–114` `step1-git` | 绝对路径、权限配置绑定 | 仅对本机指定目录启用特定 Codex 权限配置 | 改为显式受控「工作区→权限配置」映射，默认收紧、可审计 | 可迁移、可审计；但配置错误可能扩大权限，需谨慎 | 换用户/移动目录后静默失去此配置 |
> | W02 | `workbench/adapters/web_backends.py:306,315` 模块上两级目录 + `feature/GitDiscussion` | 目录结构、分支授权绑定 | Grok Git 工具仅对本项目及指定分支开放 | 试验授权独立为受控策略，显式显示生效条件 | 便于维护、防权限扩散 | 换分支即失效，试验规则混入生产路径 |
> | R5 | `requirements.txt` 仅 `mcp>=1.9,<2` | 依赖清单缺口 | 依赖清单未同步实际安装 | 补全 uvicorn/python-dotenv/pywin32 等或 `pip freeze` 锁版本 | 环境可复现、重建 venv 不丢依赖 | 重建 venv 丢依赖，与 DLL 问题叠加 |
>
> ### B．CLI 发现与厂商安装布局耦合 + 多处重复维护（高/中）
>
> | 项 | 位置 / 字面值 | 类别 | 原因 | 改进方式 | 改进后后果 | 不改进后果 |
> |---|---|---|---|---|---|---|
> | W03–W07 | `workbench/adapters/web_backends.py:23,36,43,46,51,59,63–69,232` 与 `workbench/adapters/deepseek_command.py:12,16–31,43`：`DSH_CLI/GROK_CLI/CODEX_CLI`、`USERPROFILE/.grok/bin/grok.exe`、`LOCALAPPDATA/OpenAI/Codex/bin/*/codex.exe`（按修改时间取最新）、`DeepSeek Harness.exe`+`app.asar/…/bin.js`、`COMSPEC`/`ELECTRON_RUN_AS_NODE` | 环境变量、CLI 名、厂商安装布局 | 三个 CLI 各有厂商默认布局，代码做多候选自动发现 | 收敛为单一 resolver + 显式 `*_CLI` 覆盖 + 版本/可运行性诊断；布局兼容逻辑集中并按版本核验 | 减少升级耦合、多版本可诊断；需验证启动行为 | 厂商改目录/打包布局后静默失败，或选到非预期版本 |
> | R1 | `main.py:39–54` 硬编码 `codex` + 参数；`:61` `timeout=300` | CLI 名、魔法数字 | 独立 REPL 假设 `codex` 在 PATH | 复用 resolver + `CODEX_CLI` 覆盖，timeout 命名/可配 | 可复用、可诊断 | PATH 无 codex 或参数变更即失效 |
> | R2 | `web_chat.py`（根，约 23KB）整段重复 CLI 解析/配置（`CODEX_SANDBOX="workspace-write"`、`DSH_PROFILE="headless"`、`DSH_AUTH_PATCH`、超时 `1200`、`127.0.0.1`） | CLI 解析、配置、重复维护 | 根目录早期单体 web 服务，与 workbench 重复 | 收敛为单一实现/共享常量 | 消除两处漂移 | 根与 workbench 各自演进、易不一致 |
> | T4 | `tests/unit/test_concurrency_backend.py:93–165,224` 内联重复 resolver | CLI 解析、重复维护 | 测试为独立控制 backend 复制了 resolver | 复用 workbench.adapters resolver，测试只覆盖差异 | 测试不再漂移 | 上游 resolver 变更后测试测旧逻辑 |
> | D03/D04 | `docs/guides/MCP_SETUP.md:8,11,59–79,109–115` GROK/DSH 安装布局 | 文档、厂商布局 | 记录官方发现顺序 | 标「厂商默认，用 `*_CLI` 覆盖」 | 排障更快 | 厂商改目录后文档指向旧位置 |
>
> ### C．魔法数字 / 阈值分散（中）
>
> - **探测主机/远端限制**：`workbench/agents/capability_probe.py:18` `github.com`/`chatgpt.com`、`:125,129–135` 仅 GitHub HTTPS 正则 + 禁重写/跳转（W09/W10）——标注「只代表这两个目标」，按需提供受控托管方策略。
> - **执行/生命周期超时**：`workbench/execution/managed_process.py:232–233` 300s/5s/5s + 轮询 0.01s；`workbench/execution/web_runs.py:136,143,165` taskkill/8s/2s；`workbench/web/page.py:193,760` 10s/3s；`workbench/adapters/web_backends.py:311` 5s（W08/W13/W16/W17）——集中命名生命周期策略。
> - **SQLite 锁等待**：多处 10s，另有 2s/5s/0s（W14/W15）——按操作类型集中命名，不要机械统一。
> - **消息/输入/诊断边界**：20000 字符、50/100/200 条、100000 字节、4096 字节、ID 200 字符、截断 500/1000 字符、诊断 1 MiB、最近任务 LIMIT 20、操作预算 2–100（W18–W23）——按接口命名并解释单位，保持前后端一致。
> - **测试/冒烟端口与等待**：`tests/verify/smoke_test.py:56` 端口 `8765`；`tests/unit/test_collaboration_actions.py:89` 5s、`test_capabilities.py:121` 3s、`test_managed_process.py:279` 30s（T3/T6）——端口与工作台默认端口统一来源。
> - **Codex sandbox 名**：`.codex/config.toml` + `tests/verify/run_mxc_unit.py:78` `mxc`（R3）——集中命名并文档化。
>
> 通用结论：命名常量、集中、解释边界即可，**不必一律新增环境变量**。
>
> ### D．低优先级 / 保留契约（通常不改）
>
> - **安全/同源边界**：`127.0.0.1`/`localhost`/`http://`/`X-Capability-Token` 回环与令牌授权（W24）——保留。
> - **入口/内部名/锁文件/版本**：`AGENTS.md`+`specs/README.md`、`agent-workbench-` 等内部文件名、`.migration.lock`/`.service.lock`、MCP `2024-11-05`、DB 版本 2、Win32 常量与裸 `8192`（W26/W27/W28/W31/W32）——保留，裸 8192 补语义名。
> - **适配器白名单 / grok 完成契约**：`codex/dsh/grok` 白名单、仅接受 `end_turn/EndTurn`（W29/W30）——扩展后端时同步校验；不能把未知 stopReason 全当成功。
> - **其余低影响**：`zh-CN`/`AgentWorkbench/0.1`（W33）、`dsh-headless-auth.patch.yml` 三个 id（R4）、`collaboration_ui.js:34` 相对端点（R6）、`tests/verify/verify_real_backends.py:3` docstring 本机 Python 绝对路径（T1）、`tests/verify/run_mxc_unit.py:59–61` 可覆盖默认值（T2）、测试回环 127.0.0.1（T5）。
>
> ### E．文档层（低，随代码跟进）
>
> - D01：指南 `http://127.0.0.1:8765` 默认端口 → 注明「默认，可用 `--port` 覆盖」。
> - D02：指南 Windows `.\.venv\Scripts\python.exe` → 补 POSIX 等价写法。
> - D05：指南探测主机 github.com/chatgpt.com → 跟随代码。
> - D07：指南超时/刷新数字 → 注明「与代码默认一致，以环境变量/启动参数为准」。
> - D08：示例身份 `vendor="OpenAI"`/`model="deepseek-v4-pro"` → 改成「填当前模型名」。
> - H01–H08：历史/取证/归档引用（PID、SHA、外部 URL、未落地草稿）→ 不改。
>
> ### 凭据结论
>
> 三份排查均未发现内嵌真实密钥/密码；`token`/`secret` 命中均为脱敏规则或测试样例；`CAPABILITY_TOKEN` 为外部注入值。**未做专门秘密扫描或 Git 历史审计**，此结论仅限静态字面检查，不视为已完成凭据审计。
>
> ### 缺口与限制
>
> - 用途/动机按当前实现推断，未逐项追溯最初需求；本报告不能替代原作者决策记录。
> - 未逐条枚举 SQL 字段、HTTP 状态码、全部 sleep/超时数值；未核对文档数字与代码默认是否逐字一致。
> - `postmortem/` 与根 `README.md`（在 `docs/` 之外）未纳入本轮扫描。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-18 10:53:31 +08:00 | 0.3／本地验收 | 待检视 → 独立检视通过，前三阶段收口 | [验证记录](../verification/REQ-016_VERIFICATION.md)，PowerShell 本机时钟 | 用户授权，非作者检视，Codex 整理 | 记录适用范围及非阻断意见，保留第四、第五阶段暂缓 |
| 2026-12-18 10:27:32 +08:00 | 0.3／本地自查 | 已授权 → 前三阶段待检视 | [A1–A8 记录](../verification/REQ-016_VERIFICATION.md)，PowerShell 本机时钟 | 用户授权，Codex 核对 | 保留旧报告和暂缓项 |
| 2026-12-18 10:09:07 +08:00 | 0.3／实施授权 | 待审 → 前三阶段已授权 | 用户审阅确认，PowerShell 本机时钟 | 用户决定，Codex 记录 | 仅本分支前三阶段，不接触真实库 |
| 2026-12-18 10:01:57 +08:00 | 0.3／审阅前核对 | 方案形成 → 补充验收边界 | 日常启动入口及路由、工具分项复核，PowerShell 本机时钟 | Codex 核对采纳 | 仅澄清前三阶段判据和导航 |
| 2026-12-18 09:56:38 +08:00 | 0.3／方案形成 | 需求形成稿 → 补入方案选项 | [需求 0.1](../requirements/HARDCODING_CLEANUP_REQUIREMENTS.md) 与分项核对，PowerShell 本机时钟 | 用户限定阶段，Codex 提案 | 设计输入与审阅边界 |
| 2026-12-18 09:51:45 +08:00 | 0.3／REQ-016 | 0.2 待审 → 前三阶段文档准备，后两阶段暂缓 | 原编号、14 组函数对照及 REQ-012 合入差异。PowerShell 本机时钟 | 用户选择范围，Codex 记录 | 新增形成记录和审阅入口，保留 0.2 和 0.1，不改变运行行为 |
| 2026-12-17 21:45:46 +08:00 | 0.2 审阅稿／负责人审定 | 待独立复核 → 待用户审阅 | 两份意见均同意交付，见“复核结论”。本机 Python 时钟 | DeepSeek Harness 6257、Grok 6260 复核，Codex 审定，entry-6248 | 更新复核记录与入口状态，排查明细和统计不变 |
| 2026-12-17 21:23:23 +08:00 | 0.2 审阅稿／全仓汇总 | 工作台工作稿 → 126 个编号、17 组问题，保留 0.1 对照 | 核对旧表和两次 Git 基准，补查权限、依赖、广播和入口缓存，见总体结论。本机 Python 时钟 | 用户要求，Codex 汇总 6249、6255 及 DeepSeek Harness 6250，entry-6248 | 本报告和草稿索引，待独立复核，未实施优化 |
| 2026-12-17 20:25:19 +08:00 | 0.2 工作稿／工作台扫描 | W01–W33 原摘要 → 逐项复查并补 W34–W60 | 对照两次 Git 基准、工作台源码与内嵌前端，见文件覆盖清单和工作台复查小结。本机时钟 | Codex，entry-6248，scan-workbench-hardcoding | 仅工作台明细和覆盖清单，非全仓汇总结果，待交叉复核 |
| 2026-12-17 20:12:33 +08:00 | 0.2 工作稿／复查范围 | 0.1 历史清点 → 启动现版复查 | 用户要求全量重扫并沿用原格式，见复查目的与验收范围。本机时钟 | 用户提出，Codex 记录，entry-6248 | 确定清点范围和计数方式，待三方汇总与复核 |
| 2026-11-21 22:27:23 +08:00 | 0.1／硬编码与绝对路径全量排查报告 | 无→新增讨论草稿 | 用户要求把 entry-4278 三端只读清点与汇总讨论落为独立文档；内容沿用已结案汇总（W01—W33、R1—R6/T1—T6、D01—D08/H01—H08）。本机时钟 | 用户提出；DeepSeek Harness 整理 | 新增草稿文档及 docs/drafts/README.md 索引条目 |
