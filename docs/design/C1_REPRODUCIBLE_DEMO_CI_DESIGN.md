# REQ-008 可复现演示与离线CI设计

| 字段 | 值 |
|---|---|
| 版本／文档状态 | 1.3／既定范围已验证及托管证据记录 |
| 方案状态 | A1–A8技术范围已验证；bbd5f31真实托管CI与产物独立核验通过 |
| 需求依据 | [需求1.2 R1–R7／A1–A8](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md)；文档审定与隔离继续指示见形成稿§12–§13 |
| 模板及形成 | [设计模板0.2](DESIGN_DOCUMENT_TEMPLATE.md)／[形成记录](../drafts/C1_REPRODUCIBLE_DEMO_CI.md)／[状态](../requirements/tracking/REQ-008.md) |
| 源码基线 | 本地开发分支`feat/reproducible-demo-ci`／`bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d`；实施分支feat/reproducible-demo-ci-isolated沿用该源码基线 |

## 1. 摘要、目标与范围

采用已审定的“独立静态回放＋有限真实产品回归”：项目使用者不用模型账号即可理解一个协作故事；开发者在新副本和hosted Windows上检查关键产品行为。演示展示与产品检查分开，静态事件不冒充真实模型、实时运行或新验收。

首版只有一个模拟故事、一个明确Windows CI组合、16个现有方法、必要契约检查、有限产物和2个工程案例。原工作台、业务API、数据库schema和进程实现不因本项改动。C2、C3未启动，REQ-007继续暂缓；无需新模型、RAG、通用N路或写仲裁。

“离线”按阶段定义：

| 阶段 | 允许动作 | 禁止／不承诺 |
|---|---|---|
| 准备／上传 | GitHub取源码、setup工具及上传白名单；记录来源和版本 | 不是全机断网，未承诺脱网安装 |
| 静态构建／浏览 | 标准库读取合成资料、写新目录；浏览器本地展示与筛选 | 不启动宿主，不使用业务HTTP、数据库、CLI、账号；回放不重执 |
| 核心回归 | 新临时SQLite、受控Python／Node／PowerShell与Windows Job | 无真实模型／业务网络、真实库或认证依赖；不是OS级恶意代码隔离 |

### 1.1 已审版本、引用与现状变化

前置文档分支`feat/reproducible-demo-ci`从本地main的[`bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d`](https://github.com/fuhongbing134/CoAgent/commit/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d)建立，当时仅交付已获用户认可的文档。本轮在新隔离实施分支推进，原工作区不动。源隔离稿形成时的旧物理HEAD与观察记录保留形成稿历史；当前相对源码及规范链接定位目标`bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d`，不继续采用“相对链接仍是旧快照”的当前表述。

- [web_chat导入及服务启动](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/web_chat.py)、[Node页面测试入口](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/tests/unit/test_capabilities.py)、[Node小DOM脚本](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/tests/unit/test_frontend.cjs)；
- [受管进程及原生启动](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/workbench/execution/managed_process.py)、[日常PS入口测试](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/tests/unit/test_daily_startup.py)；

当前适用规范为[任务执行1.2.3](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/specs/TASK_EXECUTION_SPEC.md)、[文档管理1.7.2](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/specs/DOCUMENT_MANAGEMENT_SPEC.md)、[需求分析1.2.6](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/specs/REQUIREMENTS_ANALYSIS_SPEC.md)、[设计留痕1.5.7](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/specs/DESIGN_DECISION_RECORD_SPEC.md)、[讨论1.3.1](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/specs/AGENT_DISCUSSION_SPEC.md)，固定引用均指上述提交。目标现有spec与固定提交一致，未复制或修改规范文件；1.0阶段只正式交付文档；当前阶段接收及工具固定见§10，既定技术选择不变。

16个具名方法及相关清单测试／Node脚本、日常PS入口和ManagedProcess在当前提交仍可定位，和0.2参考版本相比没有影响本清单的源码变更；仅静态核对，不表示已运行。web_chat新增A4默认启用与准确日志，PAGE／过程解析／观察存储已实现统一过程后继。第12项仍仅核卡片／刷新契约，不能据此声称覆盖统一过程、完整Markdown／Mermaid，亦不把92项或浏览器检查加入本项。web_chat的agent_bridge导入仍在startup_server内；干净环境导入闭包和依赖可得留实施准备，不凭旧README盲装全部依赖。

## 2. 现状与主要取舍

| 候选与结论 | 解决的问题 | 依据 | 代价或未采纳理由 |
|---|---|---|---|
| D1 独立静态回放，已选 | 免账号、免服务地展示规则与交付 | [原PAGE](../../workbench/web/page.py)含发送／停止／协作／已读写回；[现有集成服务](../../tests/integration/r6_r7_joint_server.py)有库和业务POST | 新增小型专用查看器；只复用视觉元素／文字，不复用完整业务脚本或其路由 |
| D2 真实产品单元另跑，已选 | 防止演示正常被误当产品可靠 | [测试入口](../../tests/README.md)及§4显式清单 | 原生能力需实际runner验证；不为避免失败改为纯mock |
| D3 原PAGE接fixture服务，首版不选 | 接近现场交互 | 现有夹具可参考 | 要维护库、端口、业务入口、进程与退出，超出最低演示目标 |
| D4 仅截图／视频，不作唯一交付 | 快速讲解 | 可辅助功能说明与使用指导 | 不能替代干净副本复现和门禁 |
| D5 全量discover／多环境矩阵，不选 | 更大覆盖 | 某同文件含条件真实CLI、主机探测或跳过逻辑 | 增加依赖及不确定性，先显式覆盖关键行为 |

### 2.1 本轮固定供审的两个工程案例

两个案例沿用0.1选题，只编写自足工程说明，不重演故障、不导出真实终端／会话或数据库。案例的历史验证与本次CI门禁分别标注。

| 案例 | 触发与根因 | 取舍及修复 | 可引用证据及限制 |
|---|---|---|---|
| 旧会话表扩列导致收尾事务回滚 | 旧workbench_agent_sessions已有第五个扩展列，位置INSERT仅传四值，抛列数错误；终态及执行域释放所在写事务回滚，后续请求可被busy拒绝 | 明确写入列名，保留扩展列／数据、原事务和退出确认；不删列、不重迁移、不强制释放。两条会话INSERT按既有修复同步明确列名 | [历史分析与验证](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/docs/drafts/LEGACY_SESSION_CLOSEOUT_REGRESSION.md)、[finish_run源码](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/workbench/execution/execution_tracking.py)、[旧表回归](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/tests/unit/test_execution_recovery.py)。三适配器×首次／已有绑定为6个合成subTest，不是6次模型调用；历史用户集成单独引用，不把旧run状态等同旧进程存活 |
| HTTP断连后的重复503／堆栈 | 响应头／正文／flush写出断连；传输OSError若落入业务异常处理，可能再次向坏响应写503，并干扰已接收POST的后续派发 | 在响应流边界区分已知断连与未知写错；已知断连停止继续写，未知错误保留原因，最终关闭流；不全局吞OSError、不重放POST，已接收业务只派发一次 | [既有工程决定](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/docs/drafts/REQ-004_ENGINEERING_DECISIONS.md)、[响应流源码](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/workbench/web/transport.py)、[HTTP故障注入及一次派发检查](https://github.com/fuhongbing134/CoAgent/blob/bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d/tests/unit/test_http_disconnect.py)。引用历史故障注入／loopback范围；不声称本轮启动服务或调用模型，HTTP专测未列入16方法 |

后续案例正文各保留“触发→根因→备选取舍→修复→验证与限制”五部分，并给上述仓库引用。模拟故事、旧案例与新CI结果在页面和报告中分别标识，不能共享一个“已通过”标签。

## 3. 方案总览与关键时序

两条独立路径，均不接日常工作台：

1. 静态路径：新源码副本 → 校验合成故事及来源 → 构建到新输出目录 → 浏览器直接打开文件 → 本地筛选／阅读。失败在写入前停止；重复打开不调用后台。
2. 门禁路径：hosted新VM／隔离本地副本 → 准备并记录工具 → 建立专用临时根与guard → 导入显式测试 → 16方法及单独契约检查 → 生成脱敏摘要 → 上传白名单 → 按真实状态退出。收尾失败不得抹掉测试失败。

| 参与者／阶段 | 必要顺序 | 关键失败出口 |
|---|---|---|
| 准备器 | 核源码SHA、平台、工具与PS5.1；随后建立新临时根和最小环境 | 缺依赖即非零，不直接进入unittest跳过 |
| 运行边界 | 设置数据库路径及临时环境、安装受控连接／进程检查后才导入测试模块 | 不能在web_chat导入后才改默认库；路径或意外命令拒绝要留原因 |
| 核心runner | 清单逐ID解析，发现数与预期去重比对，再运行产品函数 | 方法缺失、重复、跳过、错误、超时均非绿色 |
| 静态构建器 | 校验数据、转义文本，再一次性写新目录 | 无效数据不产生貌似完成的index；不覆盖旧演示或任意目录 |
| 报告器 | 保留原方法与阶段状态，按固定字段生成摘要 | 不把16方法／6子场景／新契约测试混为一个“通过总数” |
| 上传与结束 | 只收集自己新生成的摘要／静态文件，并保留前面退出状态 | 上传成功不改变前面失败；没有报告不假造成功 |

演示没有线程、进程或数据库生命周期；回归测试保留原产品逻辑及其受控生命周期。固定OS标签不固定未来hosted镜像内容，报告必须记实际image版本，不声称二进制级完全复现。

## 4. 详细设计

### 4.1 新增落点与边界

以下对象为既定实施落点；具体入口、实际完成与检查结果见§10。

| 新增对象 | 输入／前置 | 职责及限制 |
|---|---|---|
| examples/demo下的合成故事JSON | 人工编写的白名单字段；没有真实库导出 | 描述任务、交接、结果和相对顺序；固定demo身份，不含原会话、凭据、个人路径或真实run/session ID |
| tools/demo下的标准库构建器与内置模板 | 受控故事、新输出根 | 校验并生成自包含index.html；不import web_chat／存储／worker，不读取默认库或HOME；不需pip或npm来浏览 |
| tools/ci下的显式清单与runner | 精确测试ID、实际工具、新临时根 | 环境与边界先于导入；执行16个现有方法并单列新契约检查；不默认discover |
| .github/workflows下的单一工作流 | 已核验action SHA、工具版本与触发配置 | 一个hosted Windows job；准备、门禁、静态构建、白名单报告，不部署／合入／回写源文件 |
| 文档与少量新契约测试 | 需求判据、源文件及合成输入 | 记录上手、架构和2案例；验证构建／runner边界，不代替核心产品检查 |

合成数据最小字段：资料类型为“模拟”、故事版本、构建所指源码版本、显示标题、demo任务身份、状态、结果／原因、交接与相对事件顺序。浏览器明确显示“受控演示数据，不是实时模型执行”；相对时间不能被写成性能统计。

静态构建采用自包含HTML，资料直接安全嵌入，避免file协议读取旁边JSON的跨域问题。资料只按文本显示；嵌入时处理脚本结束标记与特殊字符，不把内容拼成可执行HTML。页面无fetch、XHR、WebSocket、EventSource、表单、外部资源或业务动作；采用限制外联的内容策略并验证文本注入负例。打开／筛选只修改内存中的展示，不写本地会话存储或业务状态。

生成器仅写显式新输出根，检查目标／父目录身份、拒绝覆盖和别名逃逸，不递归删除或移动用户目录。模板校验失败不留下可误用的半成品。无需导入原PAGE；只复用适当样式或概念，并保持代码／来源说明。

### 4.1.1 单条模拟故事与显示契约

供审故事为“保留已有成果，关闭失败分支，部分交付”。所有身份使用demo前缀；普通文字全部标模拟，不是从日常数据库导出。事件序号只表达因果顺序，无真实时间、成本、吞吐或并行测量。

固定任务为demo-note、demo-original、demo-dependent；只有demo-dependent依赖demo-original。负责人及最终答复者使用合成demo-owner角色，不映射为三家实际CLI。计划开头显式约定允许保留独立成果，失败恢复是否关闭由负责人作明确业务决定；无自动重试和原依赖改接。

| 事件 | 展示动作／状态 | 原因、成果与约束 |
|---|---|---|
| E1 | 展示请求和三项计划，任务均pending | 标模拟、原依赖、负责人和交付约定；没有真实调度或授权调用 |
| E2 | demo-note：pending→running | 顺序展示独立说明任务，不暗示并行 |
| E3 | demo-note：running→completed | 保留固定成果“独立工程说明已整理”，含可读说明和交接；只属于该任务 |
| E4 | demo-original：pending→running | 开始另一任务；demo-dependent仍pending |
| E5 | demo-original：running→failed | 原因“交接缺少必要依据”；保留失败，依赖未满足的后继继续pending，不自动取消 |
| E6 | 负责人复核 | 核独立成果可用、原失败未恢复、原依赖不变；不以note成果冒充original成功 |
| E7 | 明确业务关闭后，demo-dependent：pending→cancelled | 单独展示关闭决定和原因，再取消尚未执行的受影响后继；不是失败自动触发取消 |
| E8 | 汇总已完成、失败、未执行／取消和限制 | note已完成、original失败、dependent未执行且取消；缺失依据仍未补齐 |
| E9 | 唯一最终部分交付 | 保留note成果，列明原失败和取消原因及不确定性；不得把部分交付改成全部成功 |

每事件保存稳定序号、关联demo任务／角色、事件种类、变化前后状态、公开说明、原因及相对顺序；E7还应指向关闭决定，E9指向唯一最终材料。元信息包含故事版本、资料类型“模拟”、构建所指源码版本。它们是合成演示资料契约，不是真实run/session标识。

浏览器允许前后查看／筛选同一故事，保持原计划、失败、关闭原因和最终材料可定位；筛选不改源事件或任务终态。记录中即使命令、URL或HTML看似可执行，也只显示文本，不打开外部资源。最终材料只出现一次；事件顺序和不合法状态应由构建器契约检查拒绝，不靠查看器掩盖错误资料。

### 4.2 既有16方法清单

以下ID前缀统一为tests.unit.，方法保持1.0清单不变；实际执行结果以本轮报告为准，不由清单存在性推断通过。同文件其他方法不自动加入。

| 序号 | ID（接统一前缀） | 目的／实际边界 |
|---|---|---|
| 1 | test_collaboration_entry.EntryTests.test_protocol_envelope | 正式协议结构 |
| 2 | test_collaboration_entry.EntryTests.test_invitation_and_questions | 邀请／问题规则 |
| 3 | test_collaboration_foundation.FoundationTests.test_invalid_graphs | 非法依赖图 |
| 4 | test_collaboration_batches.BatchTests.test_dedup_and_dependency_validation | 去重及依赖校验，新临时库 |
| 5 | test_collaboration_batches.BatchTests.test_wait_all_failure_and_late_completion | 等待、失败及迟到记录，新临时库 |
| 6 | test_collaboration_lifecycle.LifecycleTests.test_budget_preserves_owner_and_final_slots | 负责人／最终交付预算 |
| 7 | test_collaboration_lifecycle.LifecycleTests.test_early_delivery_has_material_and_single_final_call | 有材料且唯一最终交付 |
| 8 | test_execution_tracking.ExecutionTrackingTests.test_complete_and_repeat | 正常收尾及再次准入 |
| 9 | test_execution_tracking.ExecutionTrackingTests.test_unknown_retains_domain_until_confirmed | 未知退出保留，证据由测试输入 |
| 10 | test_execution_tracking.ExecutionTrackingTests.test_reservation_and_finish_rollback_together | 预留／收尾事务边界 |
| 11 | test_execution_recovery.RecoveryTests.test_legacy_extension_column_preserved_on_first_binding_and_resume | 三适配器×首次／已有绑定共6个subTest，均为合成库 |
| 12 | test_capabilities.FrontendTests.test_polling_regressions | 原PAGE脚本由Node小型DOM检查；fetch被受控拦截，不是浏览器或HTTP服务 |
| 13 | test_daily_startup.DailyStartupTests.test_existing_database_and_defaults_reach_the_service_command | PowerShell5.1 capture脚本接收参数，不启动宿主 |
| 14 | test_daily_startup.DailyStartupTests.test_missing_database_is_not_created_and_service_is_not_invoked | 缺库拒绝且不创建 |
| 15 | test_managed_process.ManagedProcessTests.test_stdio_unicode_environment_and_nonzero | 实际Windows Job下的受控Python进程输出和退出 |
| 16 | test_managed_process.ManagedProcessTests.test_creation_membership_and_suspended_callbacks | 实际Job归属及挂起回调，非全部CLI进程树证明 |

定位：[协议](../../tests/unit/test_collaboration_entry.py)、[依赖图](../../tests/unit/test_collaboration_foundation.py)、[批次](../../tests/unit/test_collaboration_batches.py)、[生命周期](../../tests/unit/test_collaboration_lifecycle.py)、[执行域](../../tests/unit/test_execution_tracking.py)、[会话兼容](../../tests/unit/test_execution_recovery.py)、[页面](../../tests/unit/test_capabilities.py)及[Node脚本](../../tests/unit/test_frontend.cjs)、[日常入口](../../tests/unit/test_daily_startup.py)、[原生进程](../../tests/unit/test_managed_process.py)。

11的subTest另列6种检查，不增加“现有方法16”分母；12缺Node、13／14缺Windows PowerShell、15／16缺Windows条件都会有跳过风险，runner将这些必选跳过判失败。不得直接执行整个entry或capabilities模块来替代名单；前者有条件真实Codex，后者有其他主机／HTTP探测。

### 4.3 回归环境与guard

候选环境为一个windows-2025 x64 hosted标签、Python3.13.7、Node22.20.0，并要求Windows PowerShell5.1存在。工具候选沿用0.1阶段2026-12-08的本机版本观察，不代表远端可得或已验证；获准编码后先确认工具来源、精确版本和镜像，必要时选择一个受支持补丁组合并更新记录，不扩展多版本矩阵。默认不执行整份requirements或npm安装；所选测试初看使用标准库和Node内置模块，实际导入仍需隔离验证，有缺项就定位而非盲装全部依赖。

运行边界按以下顺序建立：

1. 新建单次专用临时根，将TMP／TEMP、任务专用配置及测试输出指向自己目录；不重新定义系统HOME／home／CODEX_HOME，不枚举、复制或读取真实认证和会话。子进程确需配置时用明确受控的任务参数／路径，不重用上述系统变量。若建根已触发Python临时目录缓存，修改TMP／TEMP后应重置tempfile.tempdir或为后续临时目录显式指定dir，防止仍落旧TEMP。
2. 最小化继承环境，明确RUN_LIVE_AGENT_TESTS=0、Python UTF-8与不写pyc；在导入前将AGENT_BRIDGE_DB指向临时根中的新文件。固定Node、Python和PS路径，不根据普通PATH寻找真实三家CLI。
3. 为受控Python路径设置SQLite连接检查，允许测试自己的临时库及内存库；路径需规范化，库、WAL／SHM不越出该根。默认项目库及外部绝对路径拒绝；不导入、初始化或迁移真实库。
4. 覆盖本清单会使用的网络／进程入口。核心回归不需要业务网络，意外连接即失败；只允许冻结的Python fixture、Node脚本、PS capture命令及参数形状，禁止任意CLI、shell命令或未知子进程回退。Windows Job的真实创建仍由原产品执行，不替换成成功mock。
5. 用Node、PS缺失及路径／网络／进程拒绝负例证明runner会失败，再运行核心清单。故障负例与正常方法分别报告，不能让一次负例造成后续环境污染。

这不是OS级文件／网络沙箱，不能防御刻意绕过Python guard的恶意native代码；保障对象为固定受控清单及新hosted VM，不是任意PR在作者电脑上执行。未覆盖的新子进程／导入路径不能默认为安全。发现边界不成立时暂停对应运行，修订受影响设计或缩范围，不伪造“0访问”。

首版不运行原R6/R7浏览器夹具、完整性能批次、迁移／同步工具或真实后端现场。无需启用日常主服务，无需接8765或复用任何真实数据库。

### 4.3.1 固定清单的具体隔离入口

下表只针对16方法及新演示／runner契约检查，不是任意测试插件或OS级安全平台。正常路径仍执行真实产品逻辑，拒绝探针与产品方法结果分开统计。

| 边界／相关入口 | 准备顺序与控制点 | 拒绝及未覆盖条件 |
|---|---|---|
| 测试清单与导入 | 每个受控Python worker在导入测试／产品前准备AGENT_BRIDGE_DB、TMP／TEMP、最小环境和guard；显式加载单个ID。web_chat导入时读取库路径，不能事后再替换 | 只运行16个具名方法；不执行整个entry／capabilities模块，不容许额外真实CLI、HTTP或主机探测；缺失／重复／skip失败 |
| Python临时目录 | 每个worker显式使用本次专用根，或在环境设置后重置tempfile.tempdir缓存；数据库、capture、报告均属于该根 | 不能因缓存继续使用旧TEMP；不改HOME／home／CODEX_HOME，不读认证或会话目录 |
| SQLite连接 | 在导入前包装sqlite3.connect并核实际模块别名／预先保存引用；允许本次根内规范化路径及明确内存库，检查URI、目录别名和伴随文件范围 | 拒绝默认项目库、根外库及不明确URI；仅改DB_PATH不能覆盖直接connect，别名未覆盖不得声称0访问 |
| Python网络和服务 | 在测试worker拒绝实际socket连接、对应HTTP／urllib入口及意外服务启动；所选Node脚本沿用受控vm及fetch模型 | 不全面放行localhost，不启动浏览器或HTTP夹具；环境开关不是防火墙，父进程patch不证明所有子进程断网 |
| 普通子进程 | 校验subprocess.run／Popen的规范化可执行文件、完整参数、cwd和最小环境；仅放行当前Node＋test_frontend.cjs，以及PS5.1＋start_workbench.ps1＋本次临时capture.ps1与精确参数 | 日常入口测试的-Python参数在此指向无害capture脚本，不能放宽为任意解释器／命令；capture文件和目标db必须为本次生成对象。未知命令／shell回退失败 |
| 原生受管进程 | 对ManagedProcess.run／_create入口核Python身份、固定-c夹具文本、cwd及环境后委托原实现；_create内直接CreateProcessW，不经过Popen | 保留真实Job创建、成员归属、挂起回调和退出检查，不mock成功。只有普通subprocess守卫不算覆盖，原生调用别名与路径须实施核验 |
| worker／夹具子进程 | 每个Python测试worker重新安装guard；16方法已知原生Python夹具、Node和PS capture按固定源码／参数审计 | Python父级monkeypatch不会跨语言或自动继承。对子进程的限制只按已审固定清单声明，不能写成全机全语言网络／文件封锁；新增路径须先核边界 |

Node入口是test_capabilities.FrontendTests.test_polling_regressions；PS入口是test_daily_startup.DailyStartupTests.launch；原生入口由test_managed_process.ManagedProcessTests.run_code／command进入ManagedProcess。具体源码以§1.1固定提交引用为准，实施前核对应符号及别名，不绑定可漂移的行号。

### 4.3.2 单方法超时及自有资源收尾

选单ID受控Python worker作为首版监督边界。相较同进程线程超时，worker可以限定输入／环境并记录物理退出；Thread.join超时只表示等待结束，不能记“进程已停止”。本设计只服务固定16方法，不增加产品通用进程管理层或新的协作恢复功能。

监督器记录自己创建的worker及受控fixture的进程／Job句柄和本次临时根。超时先走受控取消，再仅终止自己持有的Job，有限等待并确认退出；退出或收尾未确认记失败，不能继续给绿色结果。不按进程名称杀进程，不接管主工作台或旧执行域，也不删除用户目录。

每个方法、准备／报告阶段和整job均需有限上限；具体数值在隔离实施准备时结合现有测试内部超时与平台开销确定，不把本轮候选写成已测SLA。正常测试结果、超时、退出和清理分别报告，收尾失败不能覆盖或抹掉先前测试失败。

外层监督Job与被测ManagedProcess真实Job的嵌套／hosted约束列为实施前必核项；本轮本地嵌套Job前提已通过，hosted证据已由run#2补齐。若无法同时保留真实Job及可靠收尾，暂停该实现路径，保留未验证结论并报告设计影响；不删15／16、不改产品Job或用mock规避，不因此重开真实CLI现场。

### 4.4 工作流与失败语义

一个hosted Windows job，建议普通pull_request与明确开发分支push；具体分支匹配在实现前确定，不用一个未定名分支或未授权推送来试跑。可配置后续workflow_dispatch，但其工作流须先存在默认分支，首跑不能以此要求提前合入。

权限仅contents: read，不注入模型密钥，不使用自托管日常工作台。checkout不持久化凭据；setup和上传等官方action在实现时核来源并固定完整commit SHA，不在草案编造SHA。无pull_request_target／workflow_run取不可信PR代码执行、无定时任务、无自动部署、无主分支写回。

准备／上传允许平台必需联网；测试本身禁止真实模型和业务连接，环境开关不冒充防火墙。初始化后只运行白名单；资料由仓库合成输入提供，无下载业务数据或凭据步骤。

每个方法和阶段有有限超时，整个job也设上限；数值在实现首次受控准备后根据现有测试内置超时与平台开销确定并版本化，不先承诺虚构时延SLA。超时、缺工具、skip、guard拒绝、执行错误和收尾失败均非零；不使用continue-on-error掩盖关键步骤，不自动反复重试直到绿灯。允许另一版本的针对性修复后重验受影响项，但要保留原失败和版本。

### 4.5 报告、白名单和可证明范围

报告记录：源码SHA／工作树状态、清单版本与16个ID、实际Windows image、Python／Node／PS版本、阶段状态、发现／执行／失败／错误／跳过／缺失／重复数、subTest结果、新契约检查单独统计及失败原因。模型调用指标以受控入口计数和无回退检查为依据，不能写成OS全网审计证明。

报告采用约定字段及脱敏错误摘要，不直接打包stdout、环境变量全量、栈中个人路径或整个临时根。白名单仅包含自己本次生成的结构化报告、可读摘要和自包含静态演示；拒绝软链接／junction逃逸和未预期扩展名。数据库及其伴随文件、HOME、会话、凭据、原始运行日志均不上传。具体保留期限与大小上限在实现时按小样本用途设有限值，不新增归档平台。

模拟故事生成结果只证明演示；16方法覆盖受控协议／状态／Job等产品行为；历史2案例的结论来自原记录；新CI只能证明其SHA、清单和环境。三者在页面、报告和说明中分开标识。

### 4.6 前提核验与后继边界

1.0要求的工具、导入和本地嵌套Job已在依赖动作前核对，结果及参数见§10；完整guard、16产品方法和新契约检查随本轮实现验证。所有必选项保留真实产品路径，不以mock／删项规避Windows条件。

官方action完整SHA已固定且由run#2日志确认；本轮已获开发分支推送及明确修复提交授权，hosted环境实际执行并通过。不由此承诺未来配额或授权main合入。产物文件名、1MiB上限、7天保留及有限超时在§10冻结；失败仅针对原因修复和重验，不扩大矩阵或无限重试。

## 5. 场景走读

| 用户动作／异常 | 系统行为 | 可观察结果 | 需求／验收 |
|---|---|---|---|
| 新副本构建并本地打开 | 标准库校验合成资料，写新目录，无宿主导入 | 模拟标签、任务状态及最终材料；不需账号 | R1／A1、A2 |
| 点击下一事件／筛选 | 仅调整浏览器内存显示 | 没有POST、端口服务或新的模型／进程 | R1、R3／A2 |
| 资料含HTML或命令 | 按文本处理，嵌入和渲染均不执行 | 内容可见，无法变为业务授权 | R3／A2、A4 |
| 缺Node或只有pwsh | 前置检查失败，不让unittest悄悄跳过 | 明确缺哪项，核心检查未通过 | R2／A3 |
| 数据库路径或子进程偏离清单 | guard拒绝，记录原因 | 非零且无真实CLI回退 | R3／A4 |
| 原生Job在runner失败 | 保留真实错误，不替换mock或删除用例 | 原生组未验证，CI非绿 | R2、R4／A3、A5 |
| 新feature首跑不能点手动按钮 | 使用后续已授权push／PR适用触发；不提前合入 | 准确说明workflow_dispatch条件 | R4／A5 |
| 报告上传成功而测试失败 | 上传只保留材料，原失败优先 | job仍失败，不把artifact当产品成功 | R5／A5、A6 |

## 6. 引入、实施与回退

| 步骤／依赖 | 交付及影响 | 进入前提 | 失败／清理边界 |
|---|---|---|---|
| 当前文档交付 | 用户已审定的需求／设计／状态及计划、索引 | 用户授权仅同步新本地分支的文档 | 前置文档交付已完成；本轮接收后推进隔离实施 |
| 隔离实现 | 静态构建器、受控数据、runner／契约检查、workflow及说明 | 适用需求／设计正式交付、必要转正及阶段接收有记录，设计就绪并有明确实现授权；见§6.1 | 不改运行层或主库；关键假设失效先说明并重估 |
| 本地有限验证 | 新副本、专用临时根；核心／负例及本地浏览 | guard和精确工具已核验，未提供真实数据 | 失败保留；只结束自己创建的fixture，不按名称杀进程 |
| 一次远端闭环 | 一个已审版本的分支push／PR及hosted job | 存在明确远端操作授权和可用runner／配额 | 不为首次CI提前合入；不能运行则标远端未验证 |
| 收口交付 | 版本绑定结果、说明、2案例和入口修正 | A1–A8有对应证据，适用非作者检视 | 无DB迁移或主服务切换；保留原运行版本 |
| 取消／移除 | 仅停用新workflow或移除新演示／检查文件 | 后续具备相应授权且处理引用 | 不回滚业务文件、数据库、Git历史，不删除作者原运行目录 |

2–4人日仍是计划假设，不是已完成工作或截止承诺；静态查看器可减少现场服务成本，但本地guard／原生路径已验证，hosted CI已由run#2验证。真实环境若要额外改产品或增加依赖平台，先重新判断，不以本计划授权覆盖。

### 6.1 正式文档交付与后续阶段接收

用户审定源稿后，需求／设计1.0已在本地文档分支正式交付（形成稿§12）。本轮用户同意前一交接的“隔离确认工具、导入和进程收尾前提，再进入既定范围实现”，负责人据此接收需求／设计1.0、固定源码及既定待核项；先进入设计就绪，前提检查后开始实现并登记实现中，详见形成稿§13及REQ-008。

前置实施接收当时仅包含隔离实现和本地验证；后继明确的开发分支推送／CI与修复发送授权及结果见形成稿§15。主项目源码同步、真实库和main合入未执行。C2／C3未选、REQ-007继续暂缓；原阶段的仅文档授权保留历史，不能倒写成当时已有实现权限。

## 7. 验收与完成定义

| 需求／验收 | 设计位置 | 观测点／边界 | 当前状态 |
|---|---|---|---|
| R1／A1 | §3、§4.1 | 干净副本、1条静态故事、免账号 | 作者构建／Chrome通过；干净副本非作者构建通过，Chrome复用作者证据 |
| R1、R3／A2 | §4.1、§4.3 | 演示无业务网络／库／命令执行，恶意文本只展示 | 作者静态与注入检查通过 |
| R2、R5／A3 | §4.2、§4.5 | 16个ID全部发现执行；6个subTest和新检查分列 | 首轮非绿已修；作者16／16整合通过 |
| R2、R3／A4 | §4.3 | 缺依赖及路径／网络／进程负例拒绝，无真实回退 | 作者10拒绝探针与新契约通过 |
| R4、R5／A5 | §4.4 | 实际SHA、工具／image及远端job，关键失败不掩盖 | run#2真实hosted通过，产物独立核验通过 |
| R5／A6 | §4.5 | 报告自足，上传白名单，无运行态／隐私原件 | 作者本地报告／白名单打包通过 |
| R6／A7 | §2、§9 | 上手／架构／2案例由非实施者阅读复现 | 指南／2案例检视与干净runner复现通过，动态Chrome复用作者证据 |
| R4、R7／A8 | §6、§8 | 范围、授权和停止，REQ-007不恢复 | 既定技术范围已收口；main合入另记 |

需求A1–A8是判据单一来源，不以本表扩大验收。需求判据保持不变。本轮阶段接收及实际结果见§10与REQ-008；作者自查不等于独立检视或A5远端CI。

## 8. 已有证据、风险和遗留项

当前对齐：既定范围已由本地、非作者复核及真实托管CI验证；最终结果见§10.2，其余旧阶段记录按原时点阅读。下述0.1–0.4的文档检查和上游依据按各自时点保留；0.1曾有两项独立文档核对无阻断记录；0.2已完成四项细化及当时文档核对；0.3仅整理当前基线、过期措辞及阶段交接，16个测试ID仍静态可定位，不能将旧复核或新文档核对当产品验证。未验证实际演示、runner和CI。复用原计划与历史工程事实，0.1曾记录工具版本及官方资料核对；0.2只做当时固定提交／文件的静态核对及文档补齐，0.3也仅做文档整理和静态核对，没有重新核上游工具可得性、导入产品、运行模型／测试、创建库或修改开关。

故事与入口已按既定设计实现，本地结果见§10；其余未知沿[需求U1–U5](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md)处理：工具可得性、runner权限／配额、跨导入及子进程guard、单故事审阅与工作量。相关实施前由实施者核验；现在不要求用户安装、登录或提交数据。恶意代码沙箱、全机网络封锁和二进制级镜像冻结是明确非目标。

0.1曾核对并由0.2／0.3保留的GitHub设计依据（本轮未重新核上游内容）：

- [Python准备](https://docs.github.com/en/actions/tutorials/build-and-test-code/python)：setup使用缓存或下载工具，不能因此称准备阶段离线。
- [hosted runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)：明确Windows标签和实际镜像，hosted新VM不等于版本永不变。
- [安全使用](https://docs.github.com/en/actions/reference/security/secure-use)：最小权限与第三方action身份，不借本项建立新的供应链平台。
- [工作流语法](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax)：触发、permissions和失败／超时配置。
- [手动触发条件](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_dispatch)：工作流须存在默认分支；首跑不得以此绕过审核合入。

这些引用保留0.1的设计依据；action具体SHA、依赖可得和仓库权限仍按§4.6核验，不把既有引用当本轮现测。本轮未修改GitHub设置；明确授权后的两次开发分支push／workflow事实见§10.2。独立意见与取舍见形成稿，A5实际结论已补齐。

## 9. 当前交付与后续配合步骤

隔离实现的实际入口、详细命令和失败停止位置见[操作指南](../guides/REPRODUCIBLE_DEMO_CI.md)。本轮不需要用户停止或重启原工作台，也不需提供数据库、账号或密钥。

未来远端阶段依次核已审版本、分支及push／PR触发、hosted Windows可用和报告；workflow_dispatch仅按默认分支条件使用，不为首跑提前合main。

## 10. 隔离实施参数与结果

本节先保留作者本地及首轮返修的阶段记录，当前最终状态以§10.2及验收摘要为准。

源码基线bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d，实施分支feat/reproducible-demo-ci-isolated；需求与方案范围未偏离。每次检查报告记录dirty状态和受测源码摘要，未提交差异不能只用父SHA代称。

- 本机工具已核：Python3.13.7、Node22.20.0、Windows PowerShell5.1.26100.9711；所选Python／Node的官方版本清单提供Windows x64包。没有安装第三方依赖。
- 本地准备：新临时根、显式数据库环境及连接／网络边界下导入选定模块；外层和内层真实ManagedProcess Job均completed／confirmed。该证据不等于完整16方法、hosted或真实模型检查。
- 固定参数：每worker45秒、总检查900秒、hosted job20分钟；已有Node15秒、PS20秒、native5秒内部界限之外保留有界清理时间。
- 产物：summary.json、summary.md、demo/index.html；打包器另生成artifact-manifest.json。每文件不超过1MiB，远端保留7天；不打包临时库或原始stdout。
- 作者本地检查通过：16产品方法、18新契约、10拒绝探针；全部退出confirmed。Chrome file页与注入负例通过，白名单实际打包通过。结果见[自足验证记录](../verification/REQ-008_LOCAL_CHECKS.md)，非作者已批准34d394b并从干净副本复现通过；A5未执行。

官方来源（2026-12-10核对）：[Python版本清单](https://github.com/actions/python-versions/blob/main/versions-manifest.json)、[Node版本清单](https://github.com/actions/node-versions/blob/main/versions-manifest.json)、[Windows镜像说明](https://github.com/actions/runner-images/blob/main/images/windows/Windows2025-Readme.md)。工作流固定的发布提交：[checkout7.0.1](https://github.com/actions/checkout/commit/3d3c42e5aac5ba805825da76410c181273ba90b1)、[setup-python7.1.0](https://github.com/actions/setup-python/commit/6d4fd22b20465ccc0f7354476588e8df7c9ca0e0)、[setup-node7.1.0](https://github.com/actions/setup-node/commit/949feb2413d6458794dcd2491c4babbbce0c15c1)、[upload-artifact7.0.2](https://github.com/actions/upload-artifact/commit/cf430e030ddbb5b0abf93d22962f4752f3646cd9)。这些是身份与可得依据，不是本项目远端运行结果。

### 10.1 托管首轮失败与受控PowerShell模块环境

本轮已获明确开发分支推送／托管CI授权，执行db47c04的[首轮run](https://github.com/fuhongbing134/CoAgent/actions/runs/48483803636)。A5未通过：16方法中唯日常启动2项TimeoutExpired20秒，其余14产品／18契约／10探针通过，物理退出全确认。方案返修记录先落形成稿§15.1，保留首轮失败及artifact身份，不用上传成功替代job结论。

当前选定收窄：最小env显式固定PS可执行文件旁Management、Utility两个内置模块目录，模块分析缓存只落owned根。不继承宿主PSModulePath／用户缓存，不复制外部模块或新增平台，不改产品／原测试／原调用参数／20秒界限。所需脚本命令由这两模块及Core提供；本机已实际核收窄后命令解析和最终模块路径无扩张。托管延迟的底层原因尚未证实，效果需新SHA实测，不能将假设改写为根因。

验证只补相关env契约、定向两原方法，非作者固定提交复核后做一次新hosted运行；原16方法完整保留。模块目录不可用或命令失败须据实失败，不回退宿主用户模块。详见形成稿§15.1及后续实际结果。

本次定向实现与自查见形成稿§15.2，环境契约1项及原两入口方法通过，全部退出confirmed；完整hosted效果仍未验证，不更改原A5结论。

### 10.2 托管通过与有限收口

已批准修复`bbd5f31dbb325aa55a193e967524f6a7c9b17e23`在[run#2](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403)通过，环境／16方法／18契约／10探针／退出和四文件ZIP由非作者独立核验。实际ImageOS win25-vs2026、image20261129.326.1、Windows10.0.26100、Python3.13.7、Node22.20.0、PS5.1.26100.33822，报告dirty=false。完整身份／哈希／逐判据及限制见[验收摘要§4–§6](../verification/REQ-008_LOCAL_CHECKS.md)。

首轮两项20秒超时仍记failure；同镜像新环境通过不等于模块扫描单因素根因已证。非作者接受证据复用后，A1–A8技术范围收口，不重开已过现场或增加候选。2026-12-11 00:03:48 +08:00技术收口记录时，main未合入、主项目及真实库不动，后继元数据仅本地。后续用户已另明确授权完整C1同步、推送及PR合main，见[形成稿§17](../drafts/C1_REPRODUCIBLE_DEMO_CI.md#17-c1完整交付本地同步推送与main合入)；实际Git交付与技术验证分别记录于REQ-008和对应PR，不把新授权回写为旧时点已执行。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 00:38:57 +08:00 | C1／交付事实一致性R2 | 技术收口后的旧当前措辞→带时点事实及新交付指针，案例索引已检视 | §17；非作者累计回读实际发现，负责人接受 | 非作者提出，Codex修订 | 仅文档；不改R/A、代码或验证结果，不重跑现场 |
| 2026-12-11 00:03:48 +08:00 | REQ-008／托管Windows CI收口 | 待检视／待验收→已验证（A1–A8技术范围） | 修复bbd5f31获非作者批准，run48585333403成功且产物独立核验；形成稿§15 | 用户明确授权修复推送，非作者核验，Codex归档 | 仅本地文档收口；远端代码bbd5f31，未合main、未动主项目或真实库，REQ-007暂停 |
| 2026-12-10 14:13:31 +08:00 | A5／PowerShell环境返修 | 首轮托管失败→定向返修与本地自查完成，待独立检视 | 形成稿§15.1–§15.2；仅两环境键及既有契约，保留原两入口方法和20秒 | Codex根据实际CI失败决定，原runner作者实现 | 原16／18／10清单不变；未改产品、主项目或真实库，不合main |
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:49:43 +08:00 | C1／作者隔离实现与本地结果 | 实现中→待检视 | 固定16方法、18新契约、10拒绝探针及真实Chrome静态检查通过；形成稿§13 | Codex作者检查，非作者批准待执行 | 无产品运行层改动、真实库或远端操作；A5未执行，REQ-007暂缓 |
| 2026-12-10 12:36:08 +08:00 | REQ-008／隔离实施接收 | 文档已审定→设计就绪并开始实现 | 用户接收上一交接的隔离准备后实施；形成稿§13及工具／真实嵌套Job前提 | 用户继续指示；Codex接收实施 | 原C1范围不变，主项目／真实库／远端未动，REQ-007暂缓 |
| 2026-12-10 12:22:46 +08:00 | 本地同步现状回读 | 源稿待创建／未转正措辞→本地分支已建、文档正式交付，实施仍未授权 | 非作者两处现状意见及形成稿§12；UTC时钟换算 | 非作者指出，Codex接受修订 | 仅文档两句及记录；技术判据不变，无产品测试／CI或触库 |
| 2026-12-10 12:18:52 +08:00 | REQ-008／文档审定及本地同步 | 隔离稿已获用户认可→本地开发分支正式文档1.0 | 用户确认文档无问题并授权先同步新本地分支；形成稿§12；UTC时钟换算 | 用户确认，Codex整理交付 | 仅9份文档；不编码、不触库、不提交推送；REQ-007暂缓，实施授权另记 |
| 2026-12-10 12:02:43 +08:00 | 0.4／项目改进公开说明 | 原呈现→工程目标、项目资产及可复现交付说明，仍设计中 | 用户本轮公开文档定位要求；前置形成稿§11；UTC时钟换算 | 用户决定，Codex整理 | 仅原9文档命名与措辞，技术范围和验收不变；不编码、不触主项目或真实库，REQ-007暂缓 |
| 2026-12-10 11:21:58 +08:00 | 0.3／文档基线与阶段交接整理 | 0.2细化待审→0.3基线与交接说明待审，仍设计中 | 用户本轮仅隔离文档授权、固定提交静态核对及前置形成稿；UTC时钟换算 | 用户授权，Codex整理 | 原9文档范围；不编码、不移源码或规范、不操作主项目／真实库、测试或CI，REQ-007继续暂缓 |
| 2026-12-09 14:17:10 +08:00 | 0.2／四项文档补齐 | C1初稿→0.2细化待用户审阅，仍设计中 | 用户本轮授权、已提交main只读核对及两项专项意见；UTC时钟换算+08:00 | 用户授权，Codex整理 | 仅9份隔离文档；未编码、测试或运行CI，REQ-007继续暂缓 |
| 2026-12-08 00:39:07 +08:00 | C1／文档交付核对 | 0.1草案形成→文档复核无阻断，仍待用户审阅 | 两项独立只读意见、16个ID静态解析及9文档引用／历史核对；系统UTC换算+08:00 | 非作者复核；Codex采纳边界澄清 | 仅文档可交付，不是测试通过、实施批准或CI已运行 |
| 2026-12-08 00:30:25 +08:00 | 0.1／C1设计 | 计划候选→模板化隔离设计草案 | 需求0.1、形成稿、16方法盘点及独立挑战／GitHub官方资料；系统UTC换算+08:00 | 用户授权分析设计；Codex综合 | 无代码或workflow，产品验证未执行；REQ-007继续暂缓 |
