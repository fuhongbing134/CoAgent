# REQ-016 硬编码排查整改 · 前三阶段本地验证

| 项目 | 说明 |
|---|---|
| 记录 | 0.2 · 2026-12-18 10:53:54 +08:00 · 依用户授权完成前三阶段独立检视与本地验收 |
| 范围 | [排查报告 0.3](../drafts/HARDCODING_INVENTORY.md) · [需求 0.1 §5](../requirements/HARDCODING_CLEANUP_REQUIREMENTS.md) · [设计 0.1](../design/HARDCODING_CLEANUP_DESIGN.md) · [REQ-016](../requirements/tracking/REQ-016.md) |
| 验收对象 | `refactor/hardcoded-values`，基准 `7971d19374cc7096182f891656679d2aa75fd304` 加本地工作区，验收时未提交 |
| 代码与测试摘要 | `0c043d5d00a830d5402212c57cf0691606156d5f22a5538aaa13caa0a95a73be` |
| 环境 | 本地 Windows 10.0.26300，Windows PowerShell 5.1.26100.10248，Python 3.13.7，Node 22.20.0 |
| 验收时结论 | A1–A8 本地验收通过，用户期望对齐。两项非阻断边界见第四节。第四、第五阶段暂缓。未提交、推送、合入或部署 |
| 验收后交接 | 2026-12-18 15:42:16 +08:00，前三阶段本地提交 `e6747ec`，未推送。[独立事实](../requirements/tracking/REQ-016.md#独立事实) · [第四阶段另列](../requirements/tracking/REQ-017.md)。下文保留验收当时的授权及证据范围 |

## 一、结果与可追查位置

| 判据 | 操作与实际结果 | 证据 |
|---|---|---|
| A1 | 对照根说明、MCP 和 Web 协作指南。日常入口拒绝缺失库，底层可建新库。现行 schema5 仍校验，含业务表的 schema4 必须显式协调升级。初始化、拒绝、升级故障回退均用临时样本 | [日常入口](../../tests/unit/test_daily_startup.py) · [存储](../../tests/unit/test_database_schema.py) · [旧库](../../tests/unit/test_execution_recovery.py) |
| A2 | 对照基准调用参数与替身捕获的 Codex、Grok 各三种请求。普通调用的指定目录、文件工具、Git 分支条件保留，专门最终交付及受限双路仍限制写入。能力响应保留字段与类型，DeepSeek 说明不变 | [参数](../../tests/unit/test_cli_permissions.py) · [能力接口](../../tests/unit/test_capabilities.py) · [共用规则](../../workbench/adapters/cli_permissions.py) |
| A3 | 对照页面定时逻辑、调度条件及现行指南。待回复约 0.5 秒、空闲约 3 秒尝试刷新，倒计时每秒显示，服务端裁决。默认串行与有条件双路分开。这里只核规则，不测响应延迟 | [页面](../../workbench/web/page.py) · [就绪组](../../tests/unit/test_r6_ready_groups.py) · [日常说明](../../README.md) |
| A4 | 同源 14 组加 12 组边界样本。原 01–03 分别只投 Codex、Codex、Grok。空格隔开的广播仍有效，无有效点名保留默认广播。补全、预览、提交、服务端核对以及忙碌、离线和篡改拒绝均通过 | [输入及期望](../../tests/fixtures/shared_recipients.json) · [页面](../../tests/unit/test_frontend.cjs) · [服务端](../../tests/unit/test_collaboration_entry.py) |
| A5 | 显式路径和 PATH 首选均可用，误选、宿主无控制台、虚拟环境、依赖不符或缺失在创建资源前拒绝。显式无效不回退。运行期标记冲突保留原诊断。带空格及方括号的显式路径另核 | [入口](../../start_timeout_test.ps1) · [宿主及策略保护](../../tests/unit/test_timeout_test_environment.py) |
| A6 | 临时实例首页 200、无资料入口。合法来源的资料 GET／POST 返回 404，所测错误 Host、来源或 ASCII 令牌返回 403。继承的资料哨兵访问、捕获、服务创建、资料模型调用均为 0。模拟启动失败及关闭后再起普通临时实例，资料入口与调用恢复 | [隔离服务用例](../../tests/unit/test_timeout_test_environment.py) · [路由](../../workbench/web/docs_http.py) |
| A7 | 4B 帮助退出 0，缺目标退出 2，均无 HTTP 和库访问。版本不适用只读版本后退出 2，schema2 样本区分通过、失败。另用独立超时启动器实际检查 HTTP 200、非空首页和专用工作目录，关闭后同一端口可重新绑定 | [4B 入口](../../tests/verify/smoke_test.py) · [历史样本](../../tests/unit/test_hardcoding_verification.py) · [超时适配器](../../tools/timeout_test_environment.py) |
| A8 | 合成安装树验证覆盖、PATH、修改时间、桌面入口和应用包。已知差异优先，缺证保留未核实，明确目标一致只证明首轮前对照。模拟重叠不能覆盖身份差异，DeepSeek 轮间配对变化即停 | [候选发现](../../workbench/adapters/cli_candidates.py) · [探针](../../tests/unit/test_concurrency_backend.py) · [身份样本](../../tests/unit/test_hardcoding_verification.py) |

## 二、执行与复核

1. **专项 Python。** 取临时源码副本，仅复制源码、规范、文档、夹具等项目文件。重定向用户目录、临时目录、资料目录和桥接库，客户端调用使用替身。按下方选择运行 136 项，135 通过，硬链接用例受环境限制跳过。该单项在允许创建硬链接的临时目录另行通过。后续对变动范围运行 20 项，其中 17 项重复、3 项新增，合计 **139 个不同测试方法通过**。
2. **页面。** Node 执行实际内联脚本，使用受控 DOM 和请求替身。[共享页面](../../tests/unit/test_frontend.cjs)、[模型面板](../../tests/unit/test_req013_settings_ui.cjs)、[API 对话](../../tests/unit/test_req015_text_chat_ui.cjs)均通过。未做真人浏览器或真实发送。
3. **本地 Windows 离线 CI。** [固定入口](../../tools/ci/run_offline.py)的准备、10 个防护探针、16 个产品用例、18 组契约和演示均通过，子进程退出已确认。有效源码摘要 `2ae993da5e1ac0932ef468a28639281cb87a557dcd708d244bb5c9c17a756758`，包含共用路由夹具。固定集合不等于专项集合，不相加计数。未运行远端 CI。
4. **复核增量。** X16-1 原冒烟使用断言，Python 优化可能跳过检查，已改为显式拒绝错误状态、空页和错误目录。X16-4 拒绝无控制台的宿主。X16-3 标明首轮前比较时点。以 `PYTHONOPTIMIZE=1` 复核 20 项及实际临时启动，均通过。X16-2 经追查既有显式覆盖规则撤回。分项静态复核不作为正式合入批准。

### 环境问题与处理

首轮临时路径被映射且单测导入路径不完整，改用普通路径并补齐单测目录后再计结果。首次离线 CI 的演示契约在创建临时目录联接时遇到 Windows 拒绝访问，单独定位在 `test_alias_parent_is_rejected`。在允许创建临时联接的环境原样重跑通过。未移除检查、放宽产品校验或修改日常环境。

### 可复核的选择与边界

在不含真实库、个人配置或既有测试数据的临时源码副本根目录运行。仅用于复核，不要求日常使用者重复操作。以下列出专项选择，最后增量已包含在相应模块。基础 Python 及依赖须已核实，临时用户目录和数据路径应在运行前设置好。

```text
tests.unit.test_cli_permissions
tests.unit.test_grok_adaptation.Boundaries.test_permissions_are_explicit
tests.unit.test_grok_adaptation.Boundaries.test_workspace_write_permission_matrix
tests.unit.test_r67_policy_boundaries
tests.unit.test_database_schema
tests.unit.test_r6_ready_groups
tests.unit.test_execution_recovery.RecoveryMigrationTests.test_v4_upgrade_acknowledgement_and_each_atomic_failure
tests.unit.test_daily_startup
tests.unit.test_docs_http
tests.unit.test_docs_startup
tests.unit.test_docs_curated
tests.unit.test_docs_boundaries
tests.unit.test_capabilities
tests.unit.test_collaboration_entry.EntryTests.test_shared_recipient_contract
tests.unit.test_collaboration_entry.EntryTests.test_routing_boundaries
tests.unit.test_grok_adaptation.Boundaries.test_client_cannot_redirect_a_target
tests.unit.test_grok_agent
tests.unit.test_req013_cli_selection
tests.unit.test_req013_catalog
tests.unit.test_hardcoding_verification
tests.unit.test_timeout_test_environment
```

使用 `python -B -m unittest -v` 后接上述名称，模块搜索路径包含副本的 `tests/unit`。优化模式增量为 `test_hardcoding_verification` 全模块及 `test_timeout_test_environment` 的 `TimeoutLauncherTests` 和 `TimeoutDocumentTests`。启动检查只在副本执行 `start_timeout_test.ps1 -Python <已核验解释器> -Port <空闲测试端口> -SmokeTest`。两次临时启动均已关闭，最终一次使用端口 6892，未生成默认库或资料目录。日常工作台、真实数据库、登录凭据与真实模型会话均未用于本轮验证。

## 三、变更量与交接

相对上述基准按 Git 行数统计，未跟踪文件按全文新增计，文档统计见下方。21 个非文档文件中，工作台 8 个（+143／−68），启动、检查及探针工具 6 个（+232／−135），测试与夹具 7 个（+703／−4）。未新增生成代码。代码和工具合并阅读量较大，建议按 D1、D2、D3、D4 分组检视。摘要按仓库相对路径字典序，对各文件先统一 CRLF 为 LF 并取 SHA-256，再对逐条拼接的“路径、NUL、十六进制小写摘要、LF”取 SHA-256。仅标识本地受测内容，提交前需与实际文件清单核对。

仓内未发现依赖 4B 无参执行的自动入口，仓外使用情况未知。并发探针需显式选择后端，原定 20 秒默认值现在可通过浮点校验，省略等待参数也可能启动真实客户端并产生用量。对照参数只用于比对。没有核实工作台当时实际选版、轮间 Codex 是否被替换或真实并发能力。未启用第四、第五阶段。

### 独立检视交接（送审时点）

- **作者与对象。** Codex 负责实现。独立检视分工与结论见第四节，未安排合入。仅当前分支工作区，目标分支和交付方式尚未指定。计入原有本地文档的全量差异，不能把排查报告的历史增量全部归为本轮改写。文档 18 份（+951／−91），全量 39 个文件（+2029／−298），生成文件及锁文件 0。
- **动机与对齐。** 用户要求消除误导、错误拒发和实验误判，同时保留现有权限及调度。D1 用同一组参数约束说明和请求，D2 以服务端既有规则校准预览，D3 缩小测试实例可访问范围，D4 限定旧工具和探针结论。与选定需求一致，分组依据、反例及回退条件见[设计 §4–§6](../design/HARDCODING_CLEANUP_DESIGN.md)。
- **图文语义。** 根说明 §2–§4、MCP 和 Web 协作指南、过程显示指南及超时说明 §18 已同步。架构的职责边界、调用流程 §4.1 和 §6 已修正。共享页面的候选判断仍由服务端核对，禁用资料仅影响超时实例，现行架构与日常调用链的节点和方向没有变化。
- **形式检查。** 两份架构文档共 8 段 Mermaid 源码与原版一致，未重新渲染。核对新增链接目标、表格、历史保留与目录顺序。部分已有文件在 Git 中使用 CRLF，默认差异检查把行尾回车标为尾随空白。保留原行尾，按 `git -c core.whitespace=cr-at-eol diff --check` 通过，另查新文件空白及 Python 语法。
- **执行入口。** 本地离线检查用 `python -B tools/ci/run_offline.py --output <临时输出目录>`。页面检查把页面脚本通过标准输入交给前述三个 `node tests/unit/…cjs` 测试。启动参数见[超时入口第 18 节](../drafts/WORKBENCH_EXECUTION_TIMEOUT_DISCUSSION.md)。以上均在隔离数据路径执行。
- **风险与下一步。** 检视时优先核对参数等价、定向范围、资料禁用和工具结论边界。若候选内容变更，仅重核受影响项。若发现权限扩大、接收人错误或隔离失效，停止相关交付，按设计 §6 成组撤回代码与说明，不操作业务数据。未安排真实模型、真实库或远端测试。

## 四、独立检视与本地验收

**决定。** 用户要求对前三阶段做一次独立检视，无阻断问题后完成验收，保留未提交状态。以需求 0.1 §5 的 A1–A8 为准，逐项结果见第一节。此次只接受本地工作区的实现与隔离证据。没有为未来提交签发批准。

**检视对象。** 以表首基准和代码摘要为准。按第三节相同算法扩展到全部 39 个变更文件，收口文档更新前的摘要为 `fd84d988822fdaa922be6cb4dbbdb633470724a0ade3bbce03535aa0853789ec`。第三节规模对应此次送审快照。独立检视人与作者分别复算一致，负责人核验时间为 2026-12-18 10:53:30 +08:00。检视后仅整理文档，代码、测试和夹具保持原摘要。

| 检视范围 | 独立核对与结果 | 用户期望对齐 |
|---|---|---|
| 整体 | 未参与实现的独立检视人核对 39 份累计差异，检查 D1–D4、正反例、回归影响与 8 段未改变的架构图源。复查页面、880 组常用路由组合、定向篡改拒绝、4B 缺参及客户端对照 | 符合 |
| A1–A4 | 另一位非作者核对启动、刷新、调度和说明。16 组 Grok 命令及 8 组 Codex 请求和诊断参数与基准一致。实际页面脚本与 Python 26 组输入通过，保留后端拒绝路径 | 符合 |
| A5–A8 | 第三位非作者核对启动器、宿主预检、实例生命周期、旧库读取边界与配对核验。另用内存对象检查 3 组缺参、6 组身份比较、18 组资料路由，全部符合预期 | 符合 |

**负责人复核。** 用 Node 执行基准与现行页面的 `recipientsForText`，与当前 `route_message`、`requested_recipients` 比对。14 组约定输入在基准有 3 处不符，现为 0。12 组补充输入及另选 18 种前缀、4 种广播词、3 个点名组成的 216 组输入也全部相符。此对照仅覆盖所选样本。复用第二节同摘要的隔离服务和专项结果，未重新调用服务、模型或真实库。

### 非阻断意见与处置

| 编号 | 影响与证据 | 决定 |
|---|---|---|
| IR16-01（R16-P2-1） | [广播边界](../../workbench/web/page.py)使用运行时的 Unicode 分类。在 Node Unicode 16 与 Python Unicode 15.1 的组合中，U+1C89 紧接 `@all @Codex` 时，页面选 Codex，服务端按广播接受这个单人子集。接收人没有扩大，但可能不会进入定向协作 | 记录限制。明确广播时将广播词放在开头或前置空格。未承诺所有版本的字符库完全一致 |
| IR16-02（T16-1） | [资料接口](../../workbench/web/docs_http.py)收到含非 ASCII 字符的无效令牌时，原有字符串比较可能抛出 `TypeError`。基准已有该限制，仍未进入资料服务 | 本轮限定 403 结论至已测试输入。后续可在比较前校验字符范围，补充错误响应测试 |
| T16-2 | 两份架构说明未区分日常实例和超时实例的资料初始化 | 已在[架构](../architecture/ARCHITECTURE.md)和[调用流程](../architecture/WORKBENCH_CALL_FLOW.md)的 C2 段补明。图源不变 |

**验收边界。** 检视和本地验证没有发现阻断前三阶段验收的问题。按用户授权收口。现行说明已同步，未新增依赖、放宽授权或更改调度策略。没有验证真实客户端能力、人工浏览器体验和远端检查。以后若提交，按实际提交重新确认差异、证据及独立批准。第四、第五阶段仍暂缓。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-18 15:52:15 +08:00 | REQ-016／提交交接 | 验收后未提交 → 本地提交，保持已验证 | [报告 0.4](../drafts/HARDCODING_INVENTORY.md#04-第四阶段需求形成记录)，Git 与 PowerShell 本机时钟 | 用户授权，Codex 记录 | 补记提交，保留前三阶段判据与结论 |
| 2026-12-18 10:53:54 +08:00 | 0.2／独立检视与本地验收 | 0.1 自查通过 → 前三阶段已验证 | [验收依据](../drafts/HARDCODING_INVENTORY.md#独立检视与验收整理依据)，PowerShell 本机时钟 | 用户授权，非作者检视，Codex 汇总 | A1–A8，本地工作区 |
| 2026-12-18 10:31:35 +08:00 | 0.1／检视交接 | 自查记录 → 补全交接 | [实施与核对依据](../drafts/HARDCODING_INVENTORY.md#本地实现与核对依据)，PowerShell 本机时钟 | Codex 核对 | 规模、图文、风险和复核方式 |
| 2026-12-18 10:28:32 +08:00 | 0.1／前三阶段 | 无 → 本地验证记录 | [实施与核对依据](../drafts/HARDCODING_INVENTORY.md#本地实现与核对依据)，PowerShell 本机时钟 | 用户授权，Codex 整理 | A1–A8，交独立检视 |
