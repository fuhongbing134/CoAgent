# 工作台调用流程：单 Agent 与多 Agent 协作

| 项目 | 说明 |
|---|---|
| 状态 | 既定路由协作范围已完成部署和技术验收，用户明确验收通过；统一已验证，旧命名审阅按用户决定免补。历史阶段和支持边界保留，现行见最终记录 |
| 整理者 | Codex，依据三端独立原稿与互审 |
| 来源 | entry-2903，用户要求三端分别绘图、互审讨论、汇总，使项目新读者也能理解 |
| 基线 | 原图基线为2026-11-11 `209446f0408d32fc005b7036543ab79a2c2d53f3`；A5代码版本见[A5安全收尾](../verification/REQ-004/A5_VERIFICATION.md)，A3身份基础见[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)；旧行号保留原语境 |
| 范围 | 描述当前隔离源码及已收口R6/R7，不改代码、权限、生产开关或主项目；依据[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md) |
| 验证 | 原图静态范围及[A5](../verification/REQ-004/A5_VERIFICATION.md)、[A3](../verification/REQ-004/A3_VERIFICATION.md)已验证事实及限制保留；[A6实际并行](../verification/REQ-004/A6_VERIFICATION.md)有效复用，不重现场。新增图源已统一渲染，e1b2611累计图文获非作者语义核对通过；本文作者未运行产品、模型、浏览器或数据库 |

配套：[架构总览](ARCHITECTURE.md)、[三端原稿与互审入口](../drafts/workbench-call-flow/README.md)、[逐项处理表](../drafts/workbench-call-flow/RESOLUTION.md)。原稿保留当时观点；当时统一稿按处理表纠正，DeepSeek Harness 与 Grok 已终审同意，Codex 当时已完成收口；这份旧批准不扩至本次新图。


> 已部署REQ-004后继见文末“本次R3主部署与验收后继”；此前阶段按原时点阅读。REQ-005新请求路径见§4.5，主源码V2同步与首次核验已记录，历史图文批准不覆盖本轮新增文字。

## 受管共享对话的当前调用链

本节对照独立桌面版 0.4.21，另标主线已合入的 [REQ-022](../verification/REQ022_INTEGRATION.md)、[REQ-023 共享发送](../design/REQ023_MENTION_ROUTING_DESIGN.md) 及[含 REQ-024 的源码行为](../design/REQ024_SHARED_AVAILABILITY_DESIGN.md)。以符号定位。其余旧图和旧行号按原基线阅读。原 Web 的 CLI、会话、审批与重试描述不直接适用于受管身份。普通文本连接另走 API。

```mermaid
flowchart TD
    Compose["本室草稿、勾选、点名与文件权限"] --> Decide{"本条范围已明确"}
    Decide -->|否| Wait["核对本室选择、待确认标记或身份"]
    Decide -->|是| Client["本室提交，保留原稿版本和编号"]
    Client --> Submit["submit_message · 复核意图、接收人与授权"]
    Submit --> Check{"请求、权限、历史是否符合"}
    Check -->|否| Wait
    Check -->|已受理的同一请求| Existing["查原结果，不重复派发"]
    Check -->|新请求| Save["同一事务核对版本，保存消息、首发事实和回执"]
    Client -->|未收到可信结果| Receipt["仅核对原请求的受理记录"]
    Receipt -->|证据不足| Keep["保留草稿和核对入口，不自动补发"]
    Receipt -->|核实受理| Clear["仅结束原室对应版本的草稿"]
    Existing -->|回执相符| Clear
    Save -->|回执相符| Clear
    Save --> Type{"核定为点名协作"}
    Type -->|否| Direct["普通答复逐人核验并启动"]
    Type -->|是| Entry["核对入口行、协作范围、分工和项目规范"]
    Entry --> Worker["按任务和依赖派发"]
    Direct --> Access["启动前核权，操作前复核文件范围"]
    Worker --> Access
    Access -->|其他操作| Result["分别核答复、运行退出与文件回执"]
    Access -->|已有文件编辑| Edit{"REQ-022 · 原件和事务条件满足"}
    Edit -->|否| Reject["拒绝覆盖"] --> Result
    Edit -->|是| Prepare["事务内保护目录、核对版本并准备新文"]
    Prepare -->|冲突、失败或同文| Cancel["不发布，分别记拒绝或未变"] --> Result
    Prepare -->|新文完整| Commit["提交并从原路径复读"] --> Result
    Result -->|普通| Ordinary["成员答复与文件核对提示"]
    Result -->|任务| Owner["复核成果、失败和待核项"]
    Owner --> End["更新任务卡和公开结果"]
    Result -->|指定写入人文件回执验收失败| Verify["按执行记录核对拒绝或待核"] --> End
```

图中省略了中途失败、等待用户和继续分工的分支。协作入口与负责人复核本身也须通过角色授权和退出核对。图示成功路径不能用于推断所有步骤都已执行。

| 边界 | 核查入口及约定 |
|---|---|
| 发送 | [页面](../../workbench/web/page.py)提交请求标识、名单版本、对话权限、发送意图和局部文字决定。[路由](../../workbench/web/routes.py)的 `submit_message` 核对[意图](../../workbench/collaboration/send_intent.py)，通过[成员范围](../../workbench/collaboration/member_scope.py)的 `request_scope`、`prepare` 和 `record` 约束普通收件人与协作上限。历史确认只针对当前挑战。 |
| 核对 | [页面](../../workbench/web/page.py)的 `postMessageOnce` 交回待核项。提交处理在 `finally` 解除该室的提交占用，再由 `checkReceipt` 自动核对一次。`POST /api/shared-receipt` 只传版本、入口及原请求元数据。[存储层](../../workbench/storage/send_facts.py)的 `lookup` 在同一读快照核实原记录，提供已存正文、指纹和原授权依据。[路由](../../workbench/web/routes.py)的 `_shared_receipt` 按原范围复算并比对。页面核对编号、原室、首批对象及请求摘要。仅在尚无记录且原范围仍匹配时，允许用户按原编号再提交。 |
| 更新 | [同一调度](../../workbench/web/page.py)用 `fillReads` 为成员、对话、任务和消息分别安排读取。`readArea` 先核视图代次和对话。失败时只在同一视图保留旧画面，标明最近成功时间。列表可用时仍逐室核对设置。受管默认室缺行时对照已有历史，当前室依据不完整则不推进其成功时间。`syncActions` 按依赖更新可用性。消息与任务同时能证明停止范围才可停止。 |
| 回看 | 两入口由[受理事实](../../workbench/storage/send_facts.py)核对用户行和首批待处理行。桌面关联原共享回执，网页保存首批标识。气泡、已获准并进入[提示词](../../workbench/prompts/context.py)的行只列原收件人。旧证据不足则标未知，桥消息保持独立。 |
| 对话 | [共享对话](../../workbench/storage/shared_rooms.py)处理名称与权限。新对话首次受理才持久化。非首次发送及改权须核版本，普通多人消息最多只读。草稿不是已受理消息 |
| 运行 | [工作线程](../../workbench/workers/dispatch.py)、[协作服务](../../workbench/collaboration/collaboration_service.py)与[授权](../../workbench/desktop/project_access.py)结合当前项目与成员状态。按任务和角色选择可读材料。准备完成、收到模型文字、文件实际写入、进程确认退出分别判断 |
| 覆盖 | [宿主](../../workbench/desktop/project_access.py)在 `_authorize` 内核对目标、版本和停止。`journal` 先登记意图，[文件工具](../../workbench/adapters/member_files.py)在 `_edit` 中只把[事务](../../workbench/adapters/member_commit_windows.py)提供的句柄交给准备写入。每次操作复核根目录。编辑还要在同一事务中取得根到父目录的属性读写权限，逐级核对身份、类型和属性。事务提交后仍要核对原路径身份和新文。任何后到的 X 都不会被自动恢复覆盖 |
| 核对 | 普通问答和协作的写通道都要比对宿主观察及落盘回执，另核进程退出。[历史](../../workbench/storage/web_store.py)与[任务卡](../../workbench/collaboration/project_specs.py)共用 [文件结果判断](../../workbench/collaboration/task_files.py)解释失败的协作写入。先核对原任务和执行尝试的写入分工，再核操作顺序、读写及拒绝计数，再核[执行和退出](../../workbench/collaboration/attempt_identity.py)。首个拒绝为覆盖且证据相符，才显示拒绝覆盖。确实未操作沿用一般缺件提示。同一执行的分工或文件阶段只有一侧保留时提示核对原件和退出，勿重发。保留可证实的已有改动，不能归给原发送者时保留通用说明。展示不改变接收判定。文件提交与业务接收不共用事务，提交后证据丢失不记成功，保留写占用。禁用事务不会把新建变为覆盖 |
| 交接 | [受管回执](../../workbench/collaboration/managed_receipts.py)、[规范](../../workbench/collaboration/project_specs.py)和[状态投影](../../workbench/storage/web_store.py)配合。格式纠正受限，不能重做已经执行的业务。接收不到可靠证明时保留失败或待核说明。工作台不把模型自述当作文件成功凭据 |
| 中断 | [执行登记](../../workbench/execution/web_runs.py)和[中断回执](../../workbench/collaboration/interrupted_receipts.py)区分在途、已确认退出与结果未接收。停止不撤销已写文件，复网不自行重发旧问题。受管 Grok 的特定业务传输在首次之后只保留一次重试，其他端沿用各自的客户端策略 |

详见[架构说明](ARCHITECTURE.md#独立桌面与原入口的关系)、[产品设计](../design/DESKTOP_FIRST_RUN_DESIGN.md)和[逐项结论](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#354-逐项结论)。

[执行跟踪器](../../workbench/execution/execution_tracking.py)在协作路径将进入执行的证据和会话认领或旧会话选择保存在同一事务内。已进入后，迟到的内部预检不能再将该次运行记为「进入前阻断」。预检先封存时，后续会话动作仍受阻止。见[集成核对](../verification/REQ020_INTEGRATION.md#5-首次组装与受影响项返修)。

## 1. 先从用户看到的行为理解

“调用单个 Agent”可以是问一句立即回答，也可以是同一身份分几轮完成工作。“多 Agent 协作”则有任务清单、先后依赖和负责人审核。参与者多，并不自动表示同时运行：当前主调度在显式受限并行策略、`working`、依赖／授权及预算均满足时，可以原子预留Codex与Grok各一个任务，以width2执行；不满足组条件时保守串行。此范围不包含任意后端的共享写并行。

还有一种相似但不同的行为：不写点名或写 `@all`，工作台可以把消息广播给多个后端，各自回答。广播本身不建立协作计划，也没有 owner 审核闭环。

| 术语 | 面向新读者的解释 |
|---|---|
| Agent 身份 | Codex、DeepSeek Harness、Grok，代表后端类型，不是一台物理机器，也不是永久不变的进程 |
| CLI | 工作台在本机启动的命令行程序；它再与模型服务交互，可以按权限调用工具 |
| entry | 首次理解用户意图、给出角色与计划的入口角色 |
| owner | 负责人，检查结果、安排后续任务、决定是否交付 |
| collaborator | 当前任务的执行者；即使身份也是 owner，此轮仍按协作者规则执行 |
| final_responder / final | 前者是最终答复者身份；后者是某些情况下额外启动的交付角色，两者不能混为一谈 |
| job / task / call | 一次协作整体 / 计划中的一项工作 / 一次后端调用。一个 task 和一个 job 不是同一层级 |
| handoff | 回复 JSON 中的六项交接说明，保存结果、证据、未决项及下一步 |
| 执行域 | 按 Agent 身份与工作台会话标识预占的执行位置；工作目录是运行快照，不是域键 |
| 协议接收 | 工作台确认回复格式、角色、当前状态都合法，才将其作为有效协作结果 |

逻辑角色可以由同一身份担任。单 Agent 自任务可能依次启动 entry、collaborator、owner 多次 CLI，而不是整项工作只启动一个进程。

## 2. 两类调用共用的用户入口

本节原有编号描述共享对话。[DeepSeek API 普通文本对话](../design/DEEPSEEK_HYBRID_ACCESS_DESIGN.md)使用同一选择器，按会话身份分流。API 入口只处理文本，@ 不会触发派发。选择 CLI 设置时仍读取上一次共享对话的配置。两种对话间不传递草稿、历史或密钥。

[桌面入口](../design/DESKTOP_CLIENT_DESIGN.md#9-第一阶段实现边界)启动时先核对登录会话。重复启动请求仅唤醒。首次开启业务前，窗口和控制通道分别确认导航限制与本次服务身份。资料问答与工作区切换不经过下图的消息派发入口。后台仍处理已发任务，遮挡期间不提交过程文字可见回执。无已保存偏好且托盘可用时，主窗口 × 默认隐藏。右击托盘图标或在“窗口与提醒”中可请求退出。托盘失效会恢复窗口。[启动选项](../../workbench/desktop/settings.py)下次启动生效，窗口偏好立即生效。[状态来源](../../workbench/desktop/events.py)在子服务就绪时建立历史起点，资料服务首次访问挂接，API 终态排队后只读核对。点击匿名提示或站内记录后先查状态，保护草稿，决定前往后[重新核对](../../workbench/desktop/focus.py)。工具版本探测在宿主独立限时执行。明确退出时先检查在途工作，确认后暂时冻结两页输入并复核草稿和在途事项。若取消或后台忙则恢复输入。失联后可复制草稿，禁止转交原地址。关停在预留、派发和进程恢复前检查宿主状态，停止新派发后限时等待已接手的工作结算。原 Web 入口的消息与授权流程不变。

[REQ-013 模型设置](../requirements/tracking/REQ-013.md)增加模型偏好读取。侧栏保存只更新本机偏好。下图的读取点一次确定整次发送的修订号和三端选项。入口执行准入时把这些取值随原运行写入受保护记录，后续协作通过原入口身份取回，不重读偏好。普通对话与协作都沿用原生会话校验。保存变更时按当前目录检查。实际启动前再核对当前端的版本和可用组合，不重新选模。R6 准备时拒绝显式 Ultra，兼容的两路到齐后复核权限和目录再共同放行。资料问答不经过此设置入口。

```mermaid
flowchart TD
  LAUNCH19["打开桌面客户端"] --> FIRST19{"本次是首个实例？"}
  FIRST19 -->|"否"| WAKE19["请求显示原窗口"]
  FIRST19 -->|"是"| PREP19["核对配置、准备内核与后台依赖"]
  PREP19 --> CHECK19["核对原库、端口与本次服务身份"]
  CHECK19 -->|"就绪"| U
  CHECK19 -->|"就绪"| TRAY19["原生菜单与托盘"]
  TRAY19 -->|"托盘可用时 × 默认隐藏"| HIDE19["保留窗口与运行中工作"]
  HIDE19 -->|"唤醒或图标失效"| WAKE19
  TRAY19 -->|"查看诊断"| INFO19["按组显示本机状态"]
  INFO19 -->|"手动检查工具版本"| PROBE19["受控限时子进程"]
  TRAY19 -->|"读取"| EVENTS19["核对状态变化和来源"]
  EVENTS19 -->|"有新事件"| NOTICE19["站内记录，可选后台系统提醒"]
  NOTICE19 -->|"用户查看"| TARGET19["核对目标、提示草稿、复核后定位"]
  TRAY19 -->|"托盘或窗口菜单请求退出"| IDLE19["核实运行、草稿和退出条件"]
  CHECK19 -->|"失败"| STOP19["提示原因，不进入其他服务"]
  U[1 用户输入消息] --> CHANNEL{当前对话}
  CHANNEL -->|共享对话| UI[2 核对本室草稿和发送对象]
  CHANNEL -->|普通文本对话| TEXT[独立接口校验并预览]
  TEXT -->|已连接并确认发送| PROVIDER[DeepSeek API]
  PROVIDER --> RESULT[返回过程与结果，独立历史记录终态]
  UI -->|未解决| EDIT["留在输入框，核对文字或成员"]
  UI -->|明确提交| H[3 HTTP 核对版本、原文和收件人]
  H --> R{4 按适用规则重算意图}
  R -->|未解决或不一致| ERR
  R -->|明确点名| E[入口身份与协作入口模式]
  R -->|广播或无点名| B[普通消息模式与广播收件人]
  E --> V[5 校验收件人及可用性]
  B -->|普通| V
  B -->|本次只读| Q["同源、登记、单发 Codex 和版本核对"]
  Q -->|不符| ERR
  Q -->|通过| V
  V -->|不合法| ERR[返回错误 不启动模型]
  V -->|合法| M{读取本次发送的三端模型设置}
  M -->|无法校验| ERR
  M -->|成功| DB[6 原子受理消息和首发事实 或查原回执]
  DB -->|已受理| ONCE["不重复登记或执行"]
  DB -->|新受理| ACK[7 返回结果 即使丢回包也继续收尾]
  ACK -->|网页回执未知| KEEP["保留原稿，提示检查原室"]
  ACK --> W[8 run_agent_task 核验初始行和已登记分支]
  W -->|证据不符或权限失效| HALT["不启动，不切换分支"]
  W --> P{是否入口模式}
  P -->|是| EP[加入入口只规划提示]
  P -->|否且未选查询| NP[使用普通任务提示]
  P -->|已选查询| READ["本条只读提示与临时工具"]
  READ --> RUN
  EP --> RUN[9 运行对应后端]
  NP --> RUN
  RUN --> OUT[10 按入口或普通消息规则处理结果]
  OUT --> POLL[11 前端轮询消息与协作状态并显示]
```

1–4　新版页面以版本、词表和稳定身份核对预览。未解决的词需要用户处理。服务端逐处核实原词、正文选择与所有明确成员。网页有效广播优先，桌面拒绝广播与具体成员混用。首发对象与模型随后确定的负责人可以不同。

5–8　普通消息可选择合法子集。点名协作不能改投他人。先在事务中核对并记录，后在启动前核对原文、消息、执行分支和当时仍有效的程序与授权。旧页面只能在适用的兼容边界内提交或查证，不能把未解决的点名改成全发。

9–11：HTTP 请求结束不代表模型已完成。后台运行和前端轮询分离，消息与任务视图来自存储。服务器监听本机地址与应用层请求校验是不同概念：协作 action 有 Host、Origin、token 校验，不能据此宣称普通 messages 入口也具有同一校验。

顶栏时钟独立读取浏览器本地时间，前台每秒更新，切回页面时立即校准。连接状态反映工作台本机请求，悬停可查看上次成功更新时间，与模型登录和用户回答截止时间无关。

依据：`web_chat.py:534`、`:953`、`:2133`、`:2391`、`:2498`；`collaboration_entry.py:11`；`grok_adapter.py:58`；`collaboration_http.py:8`。

规划entry在运行及job建立之前，由HTTP创建pending助手消息的同一事务登记`entry-{message_id}`／`entry`关联。`run_agent_task`显式指定来源，`begin_run`核验原消息、会话、Agent、attempt及既有结果，再原子写run和绑定；它不为缺关联的历史pending补登记。直接答复即使最终没有job也保留entry身份；普通协作缺job不能自动走这一例外。entry尚未建立Execution时的单消息停止仍使用共同仲裁，持久取消后的消息不能再被接纳。

## 3. 第一类：调用单个 Agent

```mermaid
flowchart TD
  A[明确点名一个 Agent] --> B[入口 CLI 理解原始请求并回复协议]
  B --> C{入口协议是否合法}
  C -->|否| F[入口消息 failed 不登记正常 job]
  C -->|是| Q{completed 且 tasks 为空}
  Q -->|是| D[直接显示答复 此路径没有任务调度]
  Q -->|否| J[登记并绑定协作 job]
  J --> K{是否仅澄清且无完整计划}
  K -->|是| WAIT[等待用户 回答后专用 replan]
  K -->|否| S[调度同身份的就绪自任务]
  WAIT --> S
  S --> T[再次调用该身份 角色为 collaborator]
  T --> RESULT[接收结果 更新当前 task]
  RESULT --> MORE{还有就绪任务}
  MORE -->|是| S
  MORE -->|否且无在途调用| O[调用 owner 检视]
  O --> DEC{负责人决定}
  DEC -->|继续工作且仍需调度| S
  DEC -->|等待或阻断| HOLD[暂停并说明原因]
  DEC -->|"有R5关闭记录且无活动任务"| FINAL[final_ready 后专门 final 调用]
  DEC -->|"completed 无活动任务 无R5关闭记录"| SAME{owner 与最终答复者相同}
  SAME -->|"是：直接保存owner答复"| END[completed 保存最终交付正文]
  SAME -->|否| FINAL
  FINAL --> END
```

图中是常规成功路径；“继续工作”只表示返回调度器评估，不保证存在可运行任务。无ready但有在途调用时等待，不能抢先调用owner；当前隔离R3还会先处理第4.3节精确自然机会，等待期间不耗owner决策。没有可继续工作且一次owner决策仍未解决时，按第4节有界转blocked。

**Codex 单次只读例外。** 启动时登记工作树、仓库及账号后方可勾选“查询 GitHub 状态”。选中后显示登记仓库和授权范围，下一条恢复普通发送。不得包含 @。服务端在消息派发前绑定授权，仅限普通单发。运行中宿主核实线程和进程归属，查询本地计数和同分支 PR 及检查。核验通过的卡片按对话保留在本次服务内，重新查询卡片不启动模型。见[使用和验证说明](../verification/REQ-018_VERIFICATION.md)。

**检查合入条件。** 单独启用 `--merge-check` 后，普通共享对话无需发送消息。仅启用该检查时，用户点“检查合入条件”或“重新核对”才读取 GitHub。详情见[设计 §10.6](../design/CODEX_GITHUB_DELIVERY_DESIGN.md)及[使用与验证 §13](../verification/REQ-018_VERIFICATION.md)。

    普通对话 → 检查合入条件 → 本机同源及卡片校验 → 核实登记、身份和当前开发分支
    继而定位同仓 PR → 核对预合并版本、Windows 运行和评审 → 重读身份与版本
    最后仅在原面板展示快照和缺口。对象变化则丢弃，不进入模型或写入路径

**关注原 PR。** [B1 面板](../../workbench/web/delivery_watch_panel.py)默认关闭。用户可按原编号回查，或另行授权开始处理。关闭面板后宿主继续关注，网页刷新只恢复状态。面板在活动或启动失联时约每 5 秒、空闲时约每 15 秒只查本机。读取交付面板或预览、确认建分支期间，仅跳过本页空闲历史轮询，活跃和未决任务照常核对。旧卡刷新及重新单发查询会换版，使该对话的原授权失效。消息轮询只提供开关信息。服务重启后只核对旧操作。步骤和限制见[验证 §16](../verification/REQ-018_VERIFICATION.md#16-b1-本地实现与验证)。

    检查合入条件 → 处理异常 → 选择文件、非作者复核方式、写回方式 → 开始处理
    等待检查 → 核对原 PR 与失败证据 → 有限复现 → 筛查材料 → 登记运行 → Codex 提议 → 本地验证 → 独立复核
    已批准且允许应用 → 重查版本并写回 → 用户确认提交 → 用户确认推送 → 再查原 PR
    停止或无法核实 → 呈现已做、未做与未知项 → 未决阻止相关写入 → 核对原操作或运行，不重新派发

**从主分支开始。** 当前为本地 `main` 时，交付面板单列起点和工作区状态。同时启用 `branch` 与 `commit` 才能编辑分支名。用户预览并确认后，宿主在同一提交创建本地分支并切换，默认保留普通未暂存和未跟踪文件。用户明确选择放弃时，须先在本机工作树外核实备份，再在新分支清理已核对的文件。未决时仅核对，禁止重发。恢复由用户[手动操作](../verification/REQ-018_VERIFICATION.md#244-如何找回改动)。用户或 Agent 已切换到合规开发分支时，刷新面板即可继续。见[设计 §13](../design/CODEX_GITHUB_DELIVERY_DESIGN.md#13-从主分支开始开发)与[使用说明 §24](../verification/REQ-018_VERIFICATION.md#24-从主分支开始开发)。

**开发分支交付。** 第二阶段单独开启后，普通共享对话顶栏显示“交付”。交付不进入模型消息派发，用户直接在本机编辑、预览和逐项确认。现有 Codex 单次工具不接收确认编号或差异。详细约束见[设计 §9.4](../design/CODEX_GITHUB_DELIVERY_DESIGN.md)，使用与验证见[验证 §8](../verification/REQ-018_VERIFICATION.md)。

    普通对话 → 顶栏交付面板 → 本机同源校验 → 核对当前工作目录及登记
                                             ↓
          用户编辑 ← 取消或失效 ← 固定预览 → 确认一次 → 重新核对
                                                        ↓
              仅核对 ← 结果不明 ← 写前登记 → 建分支并切换、本地提交、推送或建 PR 之一
                        ↓                              ↓
               保留未决记录，禁止重发          核实实际状态 → 回执

每次只执行一项。重新预览下一项时重新读取实际状态，关闭窗口不撤回已经派发的操作。未启用合入。

### 3.1 无需查证的纯问答

示例：`@Codex 1+1 等于几？`。入口可直接给可读答案，协议 `completed`、空任务数组；合法校验后完成消息，无需再调用一次 collaborator。若问题需要读仓库文件，例如“仓库用了什么语言”，按入口约定应列执行任务，不能套用无需查证的例子。

### 3.2 有实际工作的单身份计划

示例：`@Codex 阅读 README 并说明启动步骤`。入口仅规划；调度器再次调用 Codex 执行读文件任务。任务结果返回后，owner 再检查是否满足请求。若 owner 与最终答复者均为 Codex，且没有R5恢复关闭记录，正常完成直接保存owner回复，不会仅因“最终答复者”这个身份再额外启动final。R5明确关闭后的部分交付是独立例外，见文末已落地路径。

入口“只规划”是提示中的执行义务，不等于三种 CLI 通过同一种原生禁工具机制强制实现了它。工作台调度调用与 CLI 内部读文件、执行命令、网络请求也不是同一层：模型内部工具使用不会自动生成新的工作台 task 或 call。

无计划的 waiting_user/blocked 入口会使用系统澄清占位任务；用户回答后 replan 校验其来源，并可形成完整计划或直接解决澄清。它与普通已确定计划只追加新任务的路径不同。

依据：`web_chat.py:2145`、`:2170`、`:2183`、`:2200`；`collaboration_entry.py:57`；`collaboration_service.py:233`、`:306`；`collaboration_lifecycle.py:180`。

## 4. 第二类：多个 Agent 协作

```mermaid
flowchart TD
  E[1 entry 规划角色和任务依赖并邀请协作者] --> REG[2 保存 plan 绑定会话 初始化授权]
  REG --> DRIVE[3 drive 重核A4期限 控制状态与预算]
  DRIVE --> FIN{已经 final_ready}
  FIN -->|是| FINAL[专门 final 汇总已有材料]
  FINAL --> END[completed]
  FIN -->|否| ACTIVE{有 reserved 调用}
  ACTIVE -->|是| WAIT[等待调用或事件完成]
  ACTIVE -->|否| READY[4 找出依赖均 completed 且获授权的任务]
  READY --> HAS{存在 ready}
  HAS -->|是| GROUP{5 受限双路组条件满足}
  GROUP -->|是| PAIR[同事务预留Codex与Grok各一项 重置decision_used]
  PAIR --> BOTH[两路受限执行 各自接收后全部收集]
  BOTH --> DRIVE
  GROUP -->|否| ONE[保守取首项 重置decision_used]
  ONE --> CALL[6 同步调用collaborator]
  CALL --> ACCEPT[7 接收事务内确认call 消息与原task]
  ACCEPT --> DRIVE
  HAS -->|否| RETRY[隔离R3显式启用时核原自然机会]
  RETRY --> RSTATE{精确重核结果}
  RSTATE -->|已领取单次许可| CALL
  RSTATE -->|等待due或精确原资源| WAIT
  RSTATE -->|无机会或安全关闭| INFLIGHT{有queued或running}
  INFLIGHT -->|是| WAIT
  INFLIGHT -->|否| USED{本轮已用过 owner 决策}
  USED -->|是| BLOCK[blocked 说明依赖或授权问题]
  USED -->|否| OWNER[8 调用 owner 并标记 decision_used]
  OWNER --> STATUS{owner 结果}
  STATUS -->|追加任务或更新授权| DRIVE
  STATUS -->|用户补充使结果过期| DRIVE
  STATUS -->|waiting_user 或 blocked| HOLD[按等待范围或阻断状态暂停]
  STATUS -->|completed 但仍有活动任务| BLOCK
  STATUS -->|"有R5关闭记录且无活动任务"| FR[final_ready]
  STATUS -->|"completed 无活动任务且同身份 无R5关闭记录"| END
  STATUS -->|"completed 无活动任务且不同身份 无R5关闭记录"| FR
  FR --> DRIVE
```

1–2：entry 从完整用户语义确定 owner 和 final_responder，计划记录 `task_id`、`agent_id`、`instruction`、`depends_on`。末行邀请初始化授权名单。此后工作中的 owner 用 request_collaboration 和末行邀请替换授权名单。邀请的身份必须在计划中有任务。名字出现在普通说明段落不等于合法末行邀请。

3–5：依赖只认task的completed，failed不满足后继；自任务不需外部邀请，其他身份须获授权。协作服务初始化时，只有设置 `AGENT_R6_READONLY_PARALLEL=1` 且 Codex 和 Grok 均通过[版本预检](../../workbench/adapters/chat_runtime.py)，才启用受限双路。否则在预留前就按普通串行规则调度。启用后，width2、working且回答已复核、至少两项不同身份Codex/Grok ready及剩余预算不少于4时，调用[reserve_ready_group](../../workbench/collaboration/collaboration_lifecycle.py)在同一事务重核原task、依赖、授权、attempt1与预算并预留两项。否则才保守取`ready[0]`；waiting_user的合法独立任务仍串行，不能据双路分支扩大等待授权。

6–7：普通任务携带原task_id，按K=(job、逻辑任务、目标attempt)预留；attempt、call、预算和任务running同事务提交，并返回冻结材料。同K重入不再扣预算或invoke。单路同步等待，双路由ThreadPoolExecutor执行、各自正常接收并全部收集，锁外等待；随后同一drive继续，不依赖浏览器触发。双路原生安全准备屏障及权限检查见第4.2节，准备失败不能静默放宽权限。`COLLAB_AGENT_LOCKS[agent_id]`和Agent＋会话执行域仍生效；广播线程和其他job是另外的并发层。

8：没有普通ready时，当前隔离R3若有精确自然机会，先等待或领取第4.3节重试；不让owner每次扫描都先关闭它。执行者完成当前task，不代表整个job完成。owner依据交接材料审核，必要时只追加新任务；旧角色和旧任务定义（包括depends_on）不可改，省略旧任务表示保留。owner／clarify按持久计划、任务结果、用户补充和授权定义决策身份，同一原因重入复用原call；used和自身调用不制造新原因。一个owner决策后仍无ready且无在途工作，drive转blocked；有任务实际运行会重置该轮的decision_used。

正常 completed 检查“无活动任务”，不保证失败 task 所代表的用户目标已经达成。负责人仍须明确报告失败与缺口，不能因数据库允许收尾而声称工作全部成功。

示例：用户让三端独立画图并互审。三个原稿任务无依赖；每个互审任务依赖全部原稿；统一稿依赖全部互审；终审依赖统一稿。该例含仓库读写，不属于已证受限纯文本双路范围，应使用未启用R6受限并行的普通模式逐项执行；主调度不靠任务文字自动识别共享写，不能仅凭依赖独立就声称并行安全。Codex可以先以collaborator写稿，再以owner审核；逻辑角色与身份分开。该例owner=final=Codex，在没有R5恢复关闭记录的正常收口中使用owner回复即可；不能把这条普通路径套到R5部分交付。

依据：`collaboration_service.py:59`、`:175`、`:221`、`:249`、`:265`；`collaboration_protocol.py:68`；`collaboration_lifecycle.py:167`、`:180`；`web_chat.py:164`。

### 4.1 A4固定截止、答复和自动收尾

```mermaid
flowchart TD
  PUB[入口 replan 或负责人提出问题] --> SAVE[同事务保存代次 issued与固定deadline]
  SAVE --> WAIT[waiting_user 按已接收独立范围限制普通派发]
  TICK[既有扫描循环中 仅A4启用时处理期限] --> ARB[同主机原job仲裁 重读持久期限与收件]
  WAIT -->|控制及实际运行前重核| ARB
  ANSWER[卡片提交答复] --> RECEIPT[持久收件 提交后确认]
  RECEIPT --> ARB
  ARB -->|确认严格早于截止且预算允许| OWNER[持久resume_owner 先负责人复核]
  OWNER --> READY[按原授权 依赖和预算恢复普通调度]
  ARB -->|未到期且无有效答复| WAIT
  ARB -->|到达原截止且无可恢复准时答复| FREEZE[冻结已有成果和问题 取消未完成任务及保留调用]
  FREEZE --> EVENT[持久cancel_then_finalize与原run取消意图]
  EVENT --> EXIT{实际退出和域释放已确认}
  EXIT -->|未确认| EVENT
  EXIT -->|已确认且有收尾预算| FINAL[final_ready 只汇总冻结事实]
  EXIT -->|已确认且收尾预算不足| LOCAL[本地事实收尾 不启动新模型调用]
  FINAL --> END[completed或如实报告失败]
  LOCAL --> END
```

扫描循环每次等待1秒，处理耗时不延长原截止。检测到相对既有持久时间证据的回拨时拒绝自动授权，问题仍待决，达到原固定截止后再按缺证收尾，不把时钟异常改成提前到期。

该图仅描述已启用A4的当前代次，旧缺可信期限卡片保持保守处置，不在重启时补造新的等待窗口。等待期间只有入口／负责人显式标记、且接收前原计划中已有的独立任务可能继续；未分类或无可信范围时仍全局等待。准时答复先恢复正确负责人，不能让原pending任务抢先执行。到期会关闭普通派发，扫描稍晚不延长授权截止；事件重试使用同一取消／收尾身份，不能据唯一事件推断外部调用恰好执行一次。

启动读取`AGENT_A4_WAIT_SECONDS`，默认180秒，新问题可配置300秒，每张卡片保存`issued_ms+wait_seconds*1000`。任务查询返回`server_now_ms`，前端用单调经过时间估算服务端当前时刻，每秒局部更新倒计时文字。页面有待回复 Agent 时约每 0.5 秒、空闲时约每 3 秒尝试刷新数据，复用在途周期请求，保留输入和详情状态。起止时间默认折叠，显示到零不等于后端已确认收尾完成。回答准入依赖持久收件和提交后确认，不依赖浏览器倒计时。[工作台](../../workbench/web/page.py)按对话及任务号标记在途调整、回答、收尾或分工选择。卡片仍按最新状态重绘。`syncTaskControls` 对当前版本的按钮应用读取与占用限制。不计时的分工选择同样受限。计时选择另外核对期限。停止入口独立核对。

此前REQ-004的A4代码要求schema4；本分支REQ-005后继要求schema5。真实库迁移和主服务启动须另行核对，源码同步不自动执行。实现依据：[期限仲裁](../../workbench/collaboration/production_deadline.py)、[服务扫描及事件](../../workbench/collaboration/collaboration_service.py)、[动作及静止确认](../../workbench/collaboration/collaboration_actions.py)、[schema迁移](../../workbench/storage/database_schema.py)。两组300秒现场及证据边界见[A4固定截止](../verification/REQ-004/A4_VERIFICATION.md)。

### 4.2 R6/R7约定并行与过程显示（已收口范围）

[A6实际并行](../verification/REQ-004/A6_VERIFICATION.md)只覆盖Codex/Grok受限只读文本width2，原任务各attempt1、自动owner复核和唯一交付。本文修正旧串行现状说明，不重跑该现场，不推广到DeepSeek Harness或共享写任务。

[parallel_policy.prepare_text_policy](../../workbench/adapters/parallel_policy.py)核实际二进制及原生权限配置；[web_backends](../../workbench/adapters/web_backends.py)固定Codex fresh ephemeral read-only、Grok deny-all文本策略。两个任务安全准备都完成，才经ParallelLaunchGate进入业务进程；未知版本、配置或权限封口失败，不用普通较宽参数补跑。

真实stdout增量经[AssistantStream](../../workbench/execution/progress_stream.py)只提取已知assistant事件，滤协议、脱敏、有界保存；[Tracker](../../workbench/execution/execution_tracking.py)绑定原task/call/run与seq，[页面](../../workbench/web/page.py)局部显示，不整页刷新。两次绘制后的可见回执由[HTTP](../../workbench/web/routes.py)核原句柄仍存活后保存。它证明相应预览可见观察，不代表最终协议已接收、任务已成功或所有原始输出都已导出；正式结果仍走第5节接收事务。终态／取消后的迟到进度不能复开原任务。

### 4.3 R3/U2自然准入拒绝与有界重试（当前隔离实现）

这是[安全重试](../drafts/REQ-004_ENGINEERING_DECISIONS.md#安全重试)的新隔离分支，第二单元414e024代码及e1b2611图文已精确累计批准，主同步仍未进行；`AGENT_R3_SAFE_RETRY`默认关闭。第一组件`70ef139`的[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)不覆盖当前变动工作树或完整A3。

```mermaid
flowchart TD
  ATT[原任务attempt和消息已登记] --> CTX[显式开关 同host原路径读取器 固定本地无重解析链]
  CTX --> ADMIT[Tracker核原身份及执行域]
  ADMIT -->|精确原owner占用且本次run尚未INSERT| OBS[释放锁 用原句柄观察活跃]
  OBS --> SEAL{回原job事务重核库 原身份 owner与fence}
  SEAL -->|缺证或已变| HALT[保守失败或停止 不产生重试正证]
  SEAL -->|一致| FACT[封口runless拒绝 本次未授业务能力]
  FACT --> FAILED[dispatch保留failed和False 精确引用核验后原accept_result失败结算]
  FAILED --> ADV[同批收集后 单一Service核自然机会]
  ADV --> SAFE{身份 授权 依赖 stop 预算及原资源可信}
  SAFE -->|否或次数耗尽| CLOSED[停止重试机会 既有复核或阻断 不造业务关闭]
  SAFE -->|是| DUE[同epoch固定1秒或2秒 最早领取时间]
  DUE --> RELEASE{due已到且精确原owner确认退出 原域同fence空闲}
  RELEASE -->|否且仍可信| WAIT[保持等待 扫描只kick原job 不调用owner空转]
  WAIT --> ADV
  RELEASE -->|是| CLAIM[原事务领取新attempt和一额预算 再核一次性许可]
  CLAIM --> RUN[正常执行同一原task attempt2或3]
  RUN --> RESULT[正常接收 保留全部原账]
  RESULT -->|completed| NEXT[后继依赖才可就绪]
  RESULT -->|再次有可信自然拒绝且未耗尽| ADV
  RESULT -->|其他失败或未知| CLOSED
  RESTART[host epoch改变或领取后未接纳孤儿] --> INTERRUPT[实际启动锁内明确中断或failed 不续旧due 不补发]
```

[admission_retry.local_scope/seal_refusal](../../workbench/execution/admission_retry.py)只支持Windows固定本地绝对目录链、无重解析和宿主原生路径读取器。活跃观察在registry/job/SQL锁外采集，再核物理数据库、原call/message/attempt、owner run/instance/fence未变封口。本次尚未创建run，更未进入adapter、会话、业务进程或外部工具；只将本次业务文件／外部作用记为absent，框架消息和证据账写入另列。不要求整个共享工作区不变，也不替占用资源的旧owner证明干净。

[Service._invoke/_execute_reserved](../../workbench/collaboration/collaboration_service.py)保留`dispatch_allowed=False`语义；只有精确已持久事实的引用可沿原failureaccept，缺run本身、普通错误字符串和自述都不算正证。原消息/call/task先真实failed，不补run或not_started／confirmed退出，原failed不满足依赖。

[NaturalRetryCoordinator.advance](../../workbench/collaboration/retry_coordinator.py)在普通ready已尽时安排或领取。同epoch的monotonic_ns记录due，固定1秒和2秒分别用于额外尝试1和2；达到due但精确原owner仍可信活跃就继续等，不当作TTL。只有原owner确认退出、原域同fence释放、原目录及身份/当前授权/依赖/stop/预算重新核过，才原子预留同逻辑task的新attempt。最多attempt1–3，各次预留各扣原额度一份，旧账保留并预留后续复核/交付空间；成功结果经正常接收才放行下游，失败／缺证不放行。

扫描复用既有循环与原job唤醒锁，不是第二调度器。缺证或耗尽会关闭自动机会并转既有复核／阻断；启动在真正持有同库ServiceInstanceLock时执行recover，旧epoch机会明确interrupted，领取未接纳孤儿按原账failed，不再比较旧due或自动补发。已绑定run或退出未知不借机接管／释放；这些都是自动机会的处置，不等同R5的业务`recovery_closed`，也不会把未完成工作改成completed。

### 4.4 主同步与新日常入口的启动检查（隔离实现及代码/文档审核完成）

[交付取舍](../drafts/REQ-004_ENGINEERING_DECISIONS.md#交付取舍)已决定另建R3同版包；旧HTTP/R6包、绑定及当前主部署不改。此前`326b4ef`的自然链/图文批准保留，新检查点的实际代码、定向行为和累计非作者审核另列。两个检查点现已隔离实现，作者六族包演练及固定短根真实CIM/HTTP、私有受控Service流程已有结果；caf0938代码/工具累计非作者审核已通过；维护文档累计审核已通过；最终生产包按交付报告另核。当前未主部署，不能把这些隔离结果记成用户已同步或真实模型现场通过。

新入口已通过[原startup_server](../../web_chat.py)的私有可选`_startup_check(point, actualSIL)`交接，缺省None：

1. 宿主先取得实际同库ServiceInstanceLock、生成instance，`before_initialize`在socket绑定和任何DB初始化之前只读核来源、schema4、历史和精确自然无run例外。
2. 回调局部exclusive迁移屏障必须先退出，再继续原初始化与NaturalRetryCoordinator.recover；不在回调里调用recover，不递归取服务锁。原recover依然在真实服务锁内按job→共享迁移→SQL顺序作有限失败处置。
3. `after_retry_recovery`在recover返回之后、通用pending消息清理、interrupt_running及扫描器之前，只读重核严格静止、原账保留及预计有限变化。此时socket可能已绑定，post不能复用bind端口探针自拦；未知运行/域和无关忙项保护仍保留。
4. 返回值不授予任何业务权限；异常沿启动清理退出，合法有限恢复已发生时保留实际账目，不回滚数据库。None保持原调用顺序，不增加HTTP、环境变量或用户文本旁路。

同步Apply仅按白名单保全/替换源码，DB字节不变；实际Start才可在上述原恢复事务留下受限账变化，二者分别记证据。新日常入口绑定新源码，显式R3只支持原已审自然类；A4默认180或明确有效配置、R6受限width2及既有原生策略仍核实际对象。未知run不能因“无run例外”或新的启动检查被接管/释放，不重跑R5/R6/R7现场。

生产完整包只支持`Path.home()/Documents/Codex/REQ004_R3_MAIN_SYNC_V1`固定短根。共享manifest先核严格布尔`fixture_only`和生产根，错误位置在任何target/run、CIM/CLI或数据库动作前打印actual/required并拒绝；不自动迁移包，不把有标记夹具当作Main。短根支持来自同字节深根CreateProcess停滞与短根真实CIM/HTTP成功对照，不声称通用长度阈值或Windows根因已完全解决。父链六件按原SHA自包含，旧包与原记录不改；已经全after的重复Apply不创建新run，集成intent不确定仍禁止重放。

现有七张调用图描述请求路由、常规单身份、主调度、A4、自然重试、一次调用和业务状态，不展开启动包内只读检查；本次未改变这些业务转换和派发授权，图源不改。两个检查点的精确位置由本节承载，新实现和文字另交非作者核对。

### 4.5 REQ-005明确新请求遇脱管旧占用（隔离候选）

本分支要求schema5，新增恢复审计／session隔离表及domain fresh字段；此前REQ-004的schema4部署和验收记录保持原范围。`AGENT_EXECUTION_RECOVERY`缺省0，精确1才启用新处置；当前A1–A8隔离已验证，2803530交付工具已获非作者固定批准；V2部署工具记录首次核验完成；本轮Git发布不重做迁移／部署。

1. GET消息只读分类旧pending是否唯一、关联完整且已脱管，页面据此允许提交。新POST仍校同源／能力token，先固定新user／assistant message及原entry身份；正常ACTIVE／FINALIZING继续受原pending保护，不自动cancel。
2. [RecoveryCoordinator](../../workbench/execution/recovery.py)固定本次创建身份及真实库身份，短registry声明后按event→原job→迁移屏障→短写事务重核目标；无job entry也保留原source。歧义、同job活动或数据库失败只拒绝相关请求，不清其他域。
3. 同事务写审计、停止旧job后续派发、旧pending精确failed但正文保留、run管理关闭、domain fence加1及旧session隔离/fresh。退出未知不改confirmed。关闭失败整笔回滚；旧关闭提交后才正常新准入，新准入／工作线程未启动失败记本次failed并注销未启动登记，不复活旧owner或自动重放。
4. 所有旧写回在实际写入事务核原token/source及撤销；原job的reserve、entry注册、accept、事件和retry均不能复开。普通run的外层dispatch及协作整个接收／错误尾处理结束后才从FINALIZING发布DETACHED。
5. 恢复后的新任务沿原adapter权限／cwd，去旧resume。普通fresh文本和entry均先保持pending，正常finish接纳新ID后才发布成功／注册；坏ID持久拒绝，真实退出可释放域但业务失败、fresh保留且不kick。legacy保存纳入同一finish事务；统一authority及R6 ephemeral原边界保留。Codex有顶层error时额外核完整有序唯一单turn的明确成功terminal；失败、缺终态、错序／多turn、损坏或序列化fallback不因READY／退出码放行。无error旧路径和其他adapter契约不变，依据见[形成记录§18.1](../drafts/EXECUTION_OCCUPANCY_RECOVERY.md#181-已查明依据与集中修正决定)。

页面分列旧异常关闭／退出未知与本次新请求结果。启动不新增这项关闭或业务run；REQ-004的中断记账、重试机会中断及A4扫描仍保留，跳过已管理关闭源。原§4.4的“通用pending清理”是旧启动描述，本分支已将该步骤限为无关联run旧pending的启动中断记账并追加提示保留原文；有run的旧占用不由此关闭，其余真实启动授权边界不扩大。原cb图文及A7正常完成解释均经相应非作者核对，三家真实fresh已完成；[验收记录](../verification/REQ-005_ACCEPTANCE.md)分列当前结果与历史未知，不扩大旧图批准或重复现场。

## 5. 放大一次协作 call：输出如何成为有效结果

```mermaid
sequenceDiagram
  participant S as 调度服务
  participant D as 存储
  participant I as 调用包装层
  participant W as worker及执行宿主
  participant C as CLI及模型
  S->>D: 按K原子预留attempt call及预算
  D-->>S: 原身份与同事务冻结材料
  S->>I: 原task 角色 call及冻结材料
  I->>I: Agent锁
  I->>D: 仲裁内原子创建消息并绑定attempt
  I->>D: 验证原关联 原子创建run及绑定
  I->>D: 持久选择adapter entered 失败则不进入
  I->>W: 调用对应 worker
  W->>W: 核边界并准备会话 输入及受管悬挂进程
  critical 同一job共同仲裁
    W->>D: 重读停止并独立提交唤醒意图
    W->>C: 允许时实际ResumeThread
    W->>D: 独立记录实际唤醒结果
  end
  C-->>W: 已知assistant增量
  W->>D: 受保护的有界过程事件与来源seq
  Note over W,D: 预览不接收协议 不结算task
  C-->>W: 最终输出与退出证据
  W->>W: 后端解析与完整性检查
  W->>D: worker_reply 暂存成功正文 消息仍 pending
  W-->>I: WorkerResult
  I->>I: finally 中 finish_execution
  I-->>S: InvocationResult 与 dispatch_allowed
  alt 允许后续分派
    S->>S: 解析围栏JSON并校验角色
    S->>D: accept_result事务 接收call 消息及原task
    D-->>S: 接收处置与分阶段证据
  else 执行未释放或传输阻断
    S->>D: 记录失败并停止分派
  end
```

这张图描述正常run接纳后的先后；固定受控故障在worker前封口为blocked，跳过worker，finally结算原run的not_started（未创建业务进程）。第4.3节自然runless拒绝发生更早，不存在本次run，不能画成not_started或已确认退出；它以可信拒绝引用沿失败接收。取消、超时及解析失败仍走原处置。成功退出只是第一层证据，协议还须唯一可解析、字段/角色合法并与当前job一致，非法协议不算成功结果。

首次调用继续使用数据库稳定身份＋原job共同仲裁。消息派发与attempt.message_id绑定、run接纳与attempt.run_id绑定分别在短事务内完成，中间释放仲裁后才进入registry/run锁。已有消息而run接纳未知时暂停，不新建消息或补发；停止在二者之间生效时，不接纳新run。原job/call或消息即使已有终态run，也不能换run重发。已有协作关联的消息不能通过误标普通source_kind绕过校验。

`execution_runs.config_snapshot.collaboration_startup`由Tracker管理，保存原来源、run/instance/fence、K／语义版本、PID／创建时间及唤醒意图／结果；实际resume许可还核当前attempt绑定原run。调用方不能覆盖此命名空间。`running` 在真实唤醒前记录，只代表启动流程阶段；实际唤醒证据来自 ResumeThread 回执。全 Job 的退出证明与取消、唤醒记录分别维护。

新协作run另有受保护`adapter_boundary`，只允许pending→entered或pending→blocked。dispatch和entry两条真实入口、会话resolver及CLI探测前都核同一边界；旧run缺标记不推断未进入。内部固定故障对象必须自建专用工作区，真实前后manifest绑定原身份，扫描在job/SQL锁外，最后封口重核停止及归属。管理账本／锁与任务文件范围分别声明；缺证或差异归属不明保持unknown，普通WorkerResult不能授予clean。

`accept_result`事务内一并确认当前call、消息、原collaborator task，以及适用的生命周期或新增计划。协议失败的原task记为failed；单消息取消也按原attempt结算该task，防止留在running；owner/final非法回复还会导致job failed。重复、冲突迟到及取消后的回复分别处置，不覆盖原终态。接纳、传输、协议和退出证据分阶段保存，文件与外部效果未知不转成重试许可。

既有专用受控事实在失败接收后追加`u2_reception:v1`，检查原未创建进程、身份、授权、依赖、停止和预算（下一次一额加保留两额）；其资格仍不自行授权自动重试。自然runless拒绝另记`admission_u2_reception:v1`，再由第4.3节显式开启的策略重核。两者均不凭历史manifest推断当前干净或未来许可，不因失败接收而释放下游。原受控细节见[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)。

owner调用使用与预留K同事务的冻结材料，并记住用户补充数量。预留后新增补充不会进入旧K的prompt；旧回复回来时可被superseded，保留旧调用但不据此结束job，随后新因果上下文允许重新判断。

依据：`web_chat.py:1385`、`:154`、`:200`、`:209`；`collaboration_service.py:152`、`:175`、`:259`；`collaboration_lifecycle.py:99`。

## 6. 提示、会话与三后端的边界

单次查询沿用 Codex 会话，工作台本次只附只读说明与用户正文，不额外拼接工程文件和其他身份的历史。后续每条重新选择，未选就不注册交付工具。

普通提示不仅含当前一句话。`build_agent_prompt` 注入项目 AGENTS 与规范索引，并结合工作台近期上下文、消息桥材料、当前请求；上下文有筛选和截断，不能视为全部历史原文。规范索引进入提示后，Agent 仍须判断适用性并读取适用正文。协作call另附与预留同事务冻结的view/tasks/calls；[view.execution_summary](../../workbench/collaboration/attempt_identity.py)只投影关联原run的可信退出、当前域、r6_timing及r7可见来源元数据，不拷完整过程正文。task/call完成不代替退出；后续owner推进域fence也不否认历史已确认退出。新owner/final尚未绑定的运行不冒充原任务缺证，不要求人工补已有系统事实。

工作台 conversation_id 与 CLI 的 thread/session 标识不同。执行前选择新建或续聊会话，有 session resolver 与既有兼容路径；本轮没有确认实际部署选择哪条。CLI 会话续聊与数据库里的工作台消息记录也不是同一份存储。

| 项目 | Codex | DeepSeek Harness | Grok |
|---|---|---|---|
| 输入 | stdin，命令末尾 `-` | stdin，JSON 模式与 `-` | 临时 prompt 文件与 `--prompt-file` |
| 可显示最终正文 | `--output-last-message` 指定文件 | stdout 中 `type=final` 事件 | stdout 的 text 事件累积 |
| 完成证据 | 返回码、唯一合法的 thread_id（续接须与目标一致）、非空 answer 等；出现顶层error时还须完整有序唯一单turn的明确成功terminal | 返回码为零、无 error、唯一合法的 sessionId（续接须与目标一致）、非空 final | 无 error，end、支持的 stopReason、唯一合法 sessionId |
| 会话 | exec 或 exec resume | 按函数的会话参数选择 | 可加 `--resume` |
| R6双路受限文本策略 | fresh ephemeral、read-only；实际CLI/特性/MCP配置须匹配受审策略 | 不纳入当前width2范围 | deny-all、禁Web及子Agent；实际CLI/配置须匹配受审策略 |
| 权限参数 | 启动者显式登记一个本机目录后，普通调用仅在路径及逐层目录身份均匹配时请求 `step1-git`，其余使用 `--sandbox workspace-write`。单次交付查询、专门最终交付和受限双路优先请求 `--sandbox read-only`。单次查询还忽略个人配置和规则，限制原生工具并省略普通诊断 | 不具有与另外两端相同的显式 final 拒绝参数 | 各模式请求 `dontAsk`、`--no-subagents`。普通调用允许 `Read`、`Grep`、`Bash`、`Write(./**)`。配置工作区文件接口时附加 `MCPTool(workbench_files__*)`。只有项目根目录在 `feature/GitDiscussion` 分支才额外允许 `Bash(git *)`，普通 Bash 仍独立存在。专门最终交付和受限双路省略普通放行项，附加 `--deny *` 和 `--disable-web-search` |

Codex 新建和续接共用[登记检查](../../workbench/adapters/codex_git_root.py)。未设置会话工作目录时取工作台项目根，这一点本身不再触发专项。启动时保留实例内的目录链身份，普通调用只比较本次执行目录。配置快照的 `codex_git_root_decision` 记录 `unset`、`invalid`、`other`、`matched`、`unverified` 或 `read-only`，缺少依据按 `unknown` 处理。启动提示和能力接口只说明登记状态及规则。本次实际请求核对 `sandbox` 或 `permission_profile_requested`，客户端拒绝时不自动改用另一项。[启动与迁移](../../README.md#4-配置权限与数据) · [W01 设计](../design/WORKSPACE_PERMISSION_DESIGN.md)

表格与 [能力说明](../../workbench/adapters/cli_permissions.py)记录工作台请求的参数，不能据此推断系统权限。负责人自行收口不会自动切换到专门最终交付模式。entry-3917 为测试分支记录的允许项是 `Bash(git *)`、`Read` 和 `Grep`。entry-4088 两端均复现两条权限参数断言失败。用户已明确普通 `Bash` 为有意临时调整；当前参数已按此说明，真实 CLI 生效范围仍待验证。[Grok 设计记录](../design/GROK_ADAPTATION_DESIGN.md#entry-3917-测试分支权限) · [修订记录](../drafts/CODEX_GIT_PROFILE.md#entry-4095-检视说明修订)

Codex、DeepSeek Harness 和 Grok 的 CLI 总期限分别由 `AGENT_CODEX_TIMEOUT_SECONDS`、`AGENT_DEEPSEEK_TIMEOUT_SECONDS` 和 `AGENT_GROK_TIMEOUT_SECONDS` 配置。未设置、空白或为 `0` 时没有总期限，正整数秒启用期限，非法值向标准错误告警后按无期限处理。没有R5恢复关闭记录的正常owner同身份收尾不设置`final_delivery`；R5明确关闭后的独立final按专门交付阶段处理。

第二步仅补充失败诊断：进程失败保留 run 标识、返回码和退出证据等摘要，Grok 完成失败显示固定结束分类，会话身份拒绝附带同次诊断；不把错误或退出未知转换为成功。权限快照中的 `*_allow_requested` 表示请求参数。新增诊断不改变本图的调用顺序或终态路径，详见[A1角色与路由](../verification/REQ-004/A1_VERIFICATION.md)。

模型内部工具调用发生在 CLI 运行期间，例如读文件或执行命令，由后端权限决定。上述流程只说明工作台如何启动、等待、记录和接收；不展开模型推理内部步骤，也不声称能观测全部服务端行为。

依据：`web_chat.py:97`、`:1717`、`:1801`、`:1940`、`:2047`；`grok_adapter.py:14`、`:47`；`execution_tracking.py:128`。

## 7. 状态、异常、取消与恢复

### 共享对话中的停止

以下为含 [REQ-021](../design/REQ021_STOP_SCOPE_DESIGN.md) 的源码行为。入口按原对话及对象核验，进程按原控制对象通知。服务只给有效视图返回可执行操作。用户停止不走应用退出，也不请求全局运行数。

```mermaid
flowchart TD
  A["A 中一条回答、一次分工或一个任务"] --> V{"原视图和目标仍有效？"}
  V -->|否| N["不提交，回原位置核对"]
  V -->|普通回答或尚未建项的分工| S["POST /api/stop 单一消息号"]
  V -->|已有计划或失败项有可证残留| D["列计划、成员、待办和待答影响"]
  D -->|返回或 Esc| N
  D -->|明确确认| J["POST /api/collaboration/action 单一操作"]
  S --> K["登记与执行锁，普通动作串行或原分工仲裁"]
  J --> P["原计划仲裁"]
  K --> R{"授权与原对话有效，事务内重核相符？"}
  P --> R
  R -->|否| X["拒绝，不能选其他目标"]
  R -->|是| T["提交原项取消，清理保留失败原因"]
  T --> O["通知原执行，等待在事务外"]
  O --> U{"未启动或退出和释放已核实？"}
  U -->|否| H["待核，保留原占用，不自动补发"]
  U -->|是| F["更新原项结果，其他工作继续"]
```

普通文本使用独立单轮停止。已提交但断联时回原消息或任务卡查证，不能推定未处理。文件已写入时保留事实，停止不会回滚文件。

单次查询遇旧占用或待恢复会话会先拒绝。请在普通入口处理，查询不会关闭旧占用。停止、版本失效或超时后不补发工具，原卡片的观测时间和来源消息可用于识别旧结果。停止与实际唤醒、管道写回、终态接收及发布共用运行状态锁。派发前已停止的消息在原线程收尾时清理未被接管的登记。

先区分三层状态：消息的 pending/completed/failed/cancelled；call 的 reserved/completed/failed/cancelled；job 的 working/waiting_user/blocked/final_ready/quiescing/completed/failed/interrupted，以及 stopped 视图。某一层 completed 不等于其余层或用户目标也成功。

```mermaid
flowchart TD
  W[working] -->|负责人有问题| Q[waiting_user]
  W -->|无可运行工作| B[blocked]
  Q -->|有效回答且有业务任务| O[先负责人复核]
  O --> W
  B -->|回答且有业务任务 预留复核和交付| O
  Q -->|有效回答且仅澄清占位| R[重新规划]
  B -->|回答且仅澄清占位| R
  R --> W
  Q -->|期限已到| X[冻结成果 取消未完成任务与调用]
  X --> C
  W -->|用户 append| U[保存补充 旧owner结果可能过期]
  U --> W
  W -->|预算预留不足且可交付| F[final_ready]
  W -->|用户确认结束该项或主动收尾| C[quiescing 取消在途工作]
  F -->|确认结束该项| C
  F --> FD[final_delivery]
  FD -->|确认结束该项| C
  Q -->|stop 或 finalize| C
  B -->|stop 或 finalize| C
  C --> CONF{确认执行结束并释放}
  CONF -->|未确认| C
  CONF -->|stop| STOP[停止 不再分派]
  CONF -->|finalize| F
  FD -->|专门final合法完成| END[completed]
  W -->|"有R5关闭记录且无活动任务"| F
  W -->|"owner同身份正常完成 无R5关闭记录"| END
  W -->|传输或关键协议错误| FAIL[failed]
  FAIL -->|确认清理且核实原残留| KEEP[保留失败原因 不再分派]
  W -->|服务启动打断旧工作| INT[interrupted 不自动重跑]
```

| 情况/操作 | 当前实现及读者应如何理解 |
|---|---|
| waiting_user / blocked | waiting_user按可信显式独立范围限制调度，缺范围仍全局等待；blocked 停止正常调度，答复不携带旧问题代号。有业务任务时先由原负责人复核，复核前不派发旧任务或推进自然重试。A4答复须绑定代次、持久收件及准时确认，预算仍须留继续与交付空间，先负责人复核；澄清占位走专用replan。桌面退出时若用户回答或提前收尾已保存而未交接，提醒核对且不自动重发 |
| append | working/waiting_user/blocked 可保存补充，不等于自动把 waiting 状态改成 working；owner 过期结果不可收口 |
| set_limit | 整数 2..100，新额度必须大于已用数；不等于恢复所有终态。操作有 operation_id 幂等检查和会话归属校验 |
| 无 ready | 先核在途调用；隔离R3有可信自然机会则等待／领取，不每tick叫owner。无机会后才允许一次owner决策，仍无工作则blocked |
| 预算 | call 预留计数与收尾容量检查；额度不足可 prepare_final 取消待执行任务并交付已有材料，不能假装余下工作完成 |
| stop / finalize | 用户确认的 stop 经原 job 仲裁，在同一事务核对影响、写 stopped、取消未完成任务和调用，记录原在途运行的取消意图。保留已用预算。内部 BatchStore.stop 仍遵守仲裁。主动 finalize 先确认静止再进入 final_ready。取得弃锁先持久隔离，不能以 finalize 解封 |
| 取消链 | 单停覆盖建项前入口。计划建立后拒绝旧分工动作。整项结束和失败清理分开记录，清理不重启工作。按原 job、call、消息和运行校验证据。跨进程由运行循环检查持久状态。原 Job 句柄短终止参加仲裁，等待退出不占数据库写锁。受理不能证明已退出 |
| 未确认退出/占用 | 历史调用返回与新call预留均核原run终态、原domain记录存在且不再由原run持有，并具备confirmed或受保护not_started。退出证据unknown继续保留原域和账目；call终态不能放行。原域被后来的run持有不否认原run已释放。既不能因记录存在认定进程存活，也不能因stopped／cancel_requested认定已经退出 |
| 重启／弃锁 | interrupt_running 不证明旧进程退出。未决意图、未知结果或弃锁不允许补发；弃锁封闭必须持久保持，下一次正常取锁不能解封。此前schema3新增生产K与历史语义fence，旧缺关联job和pending entry保留但禁止新派发；本轮累计A4要求schema4，既有可信问题沿用原截止，缺证旧卡片不重新计时；旧原run仍可按原退出证据清理。完整重试及崩溃恢复仍待后续 |
| 非零退出/超时/无有效输出 | worker 生成失败/取消结果；接收层仍检查当前状态。已有文件修改不会由调度器自动回滚 |
| 迟到/重复 | 接收层区分duplicate、rejected、superseded、cancelled；A4迟到或准时性缺证答复只留证不授权、不覆盖终态；结束卡片不再提供迟到答复输入控件 |
| 失败依赖 | failed不是completed，后继不就绪。普通失败由owner追加有依据工作或说明阻断；唯第4.3节可信自然拒绝且重新满足U2时可重试原task，不凭模型自述或普通非零退出重试 |
| R3自然机会／重启 | 原task、原预算最多3个attempt，同epoch固定退避及精确资源释放；旧epoch明确中断，不跨epoch续due、不补发或退款。run/退出未知不借机会关闭释放域，不制造R5业务closure |

专门 final 阶段按提示只能汇总已有材料；Codex/Grok 还传入各自的权限收紧参数。普通 owner 直接交付同样负有准确说明证据与缺口的义务，但不能将其误写成经历了专门 final 的技术限制。

清理已失败的原计划时，若旧待答记录尚未到期，仍核实其所属和内容，保留原计时及答复。若原执行已确认退出，在业务接收前结束原计划，取消待接收消息，保留原执行结果。即使负责人答复未通过协议检查，已核实的进程退出仍然有效，原失败结果保留。任务卡和消息按原证据核实退出，单条代次越界保留待核。详见[设计说明 §11](../design/REQ021_STOP_SCOPE_DESIGN.md)。

当前停止实现见[请求校验](../../workbench/web/stop_http.py)、[原消息和分工](../../workbench/execution/stop_scope.py)、[影响清单](../../workbench/collaboration/stop_impact.py)、[协作动作](../../workbench/collaboration/collaboration_actions.py)、[取消交接](../../workbench/workers/dispatch.py)及[专项验证](../verification/REQ021_STOP_SCOPE.md)。

原稿行号依据：`collaboration_actions.py:29`、`:55`、`:99`；`collaboration_lifecycle.py:50`、`:99`、`:191`、`:227`；`collaboration_service.py:81`、`:221`、`:306`；`web_chat.py:138`、`:1564`；`execution_runtime.py:159`。

## 8. 核查依据与文档形成记录

本稿采用“用户路径 → 两类主流程 → 一次调用放大 → 异常表”的分层方式，避免把所有分支塞入一张巨图。没有采用 DSH 单一 stdin/final 公共节点，也没有采用“总要额外 final”的实例；原因与代码证据在[处理表](../drafts/workbench-call-flow/RESOLUTION.md)。不改写原稿以保持独立观点和修订历史。

| 核查范围 | 源码定位 |
|---|---|
| 前端收件人与提交 | `web_chat.py:534`、`:953` |
| HTTP、路由、entry结果 | `web_chat.py:2391`、`:2498`、`:2133`；`collaboration_entry.py:11`、`:57` |
| 调度、授权、澄清、owner循环 | `collaboration_service.py:59`、`:175`、`:221`、`:306` |
| 接收、预算、完成与启动打断 | `collaboration_lifecycle.py:50`、`:99`、`:191`、`:227` |
| 协议与计划不可变性 | `collaboration_protocol.py:68`；`collaboration_invitation.py` |
| 用户操作与安全边界 | `collaboration_actions.py:29`；`collaboration_http.py:8` |
| 暂存、执行包装与三CLI | `web_chat.py:1385`、`:154`、`:1801`、`:1940`、`:2047` |
| 进程与执行域 | `execution_runtime.py:159`；`execution_tracking.py:128` |

以下链接指向当前源码位置；下文行号保留原核查版本的定位语境，不保证以后版本不变。相关源文件链接：[web_chat.py](../../web_chat.py)、[service](../../workbench/collaboration/collaboration_service.py)、[lifecycle](../../workbench/collaboration/collaboration_lifecycle.py)、[protocol](../../workbench/collaboration/collaboration_protocol.py)、[actions](../../workbench/collaboration/collaboration_actions.py)、[Grok适配器](../../workbench/adapters/grok_adapter.py)。

本次新增的函数级源码入口：[Service._drive／_invoke](../../workbench/collaboration/collaboration_service.py)、[Lifecycle.reserve_ready_group](../../workbench/collaboration/collaboration_lifecycle.py)、[自然正证与评估](../../workbench/execution/admission_retry.py)、[NaturalRetryCoordinator.advance／recover](../../workbench/collaboration/retry_coordinator.py)、[host装配及启动](../../web_chat.py)、[受限原生策略](../../workbench/adapters/parallel_policy.py)。这些链接反映当前隔离工作树，不把旧行号刷新为新批准。

原A5对应源码：[共同仲裁及来源](../../workbench/execution/stop_start_arbitration.py)、[Tracker](../../workbench/execution/execution_tracking.py)、[Execution](../../workbench/execution/execution_runtime.py)、[ManagedProcess](../../workbench/execution/managed_process.py)、[运行登记与单消息停止](../../workbench/execution/web_runs.py)、[派发](../../workbench/workers/dispatch.py)。设计和锁序见 [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)，实际版本、测试、独立复核和未验证场景统一见 [A5记录](../verification/REQ-004/A5_VERIFICATION.md)。以下原稿验证范围保留历史语境，不替代新增部分的专项证据。

原统一稿适用性复核：must_follow 为 agent-discussion-spec v1.2.0（独立观点、证据、异议、预算）、design-decision-record-spec v1.2.0（期望与修订理由）、document-management-spec v1.0.0（状态、索引、历史）、task-execution-spec v1.0.0（充分查证、边界与准确交付）；正文位于 specs/ 同名大写文件，本会话已全文读取，本阶段复读索引与文档/设计两份正文。code-review-spec v1.2.0 不适用，无代码变更；uncertain 无，读取失败无。相关规范从[索引](../../specs/README.md)进入。

原统一稿历史验收对照：当时已提供两类流程、术语、逐步解释、新手例子、异常与源码依据，两端静态终审确认该版本适合新读者；不追认本轮新增图源或R3产品。

原统一稿历史验证边界：当时未运行浏览器/真实CLI/取消超时重启注入；未动态观察 queued/running 的全部写入路径；未确认部署环境 session resolver 选择。当前未找到 PATH 中的 mmdc，未执行 Mermaid 解析器或渲染，图的语法与视觉布局仍待验证。只做文本与链接检查，不以围栏数量代替渲染成功。

变更记录：2026-11-11，entry-2903 完成三份独立原稿 → 三份互审 → 本统一稿与逐项处理表 → DeepSeek Harness、Grok 终审同意 → Codex 收口；所有原稿保留，修正在本稿体现。两端提出的“纠正并终审前不宣布最终共识”条件已满足，无阻断异议；源码静态核对层面的共识已形成，上述验证边界继续保留。entry-2916 依据该终审及收口记录同步正文与索引状态。

## R5 已落地路径：明确关闭后的部分交付

1. 真实有效answer提交时，将确切source_call_id和原问题保存为系统来源，随后置ANSWER_REVIEW_REQUIRED；A4准时/预算判定保持原先顺序。
2. 当前owner复核可给close_tasks。protocol检查角色/状态/字段，lifecycle在原job事务检查expected_updates、冻结计划、原pending资格、无活动工作、实际运行释放。
3. 只取消指定的失败不可达后继或该次问题、明确受阻裁决所影响的原待执行任务。受阻裁决须绑定本次回答与原入口或负责人回执，系统合成的受阻提示不新增关闭权限，见[协作 P1 设计](../design/COLLABORATION_DISPATCH_DESIGN.md#12-协作可靠性-p1)；旧failed/completed/依赖定义不改。独立工作仍在则按当前正常调度条件继续（条件双路或保守串行），全部终态后final_ready。
4. 复用唯一final K及预算调用一次，包括owner=final；正文增加系统部分核对，原Agent实际结果保留。预算为零或final失败且运行已释放时，以明确系统成果摘录收尾；退出未知保持保护。
5. 重启只恢复已核验来源且尚无final预留的final_ready；已预留final保持interrupted。扫描复用原循环，R5独立于A4开关。

这条已落地局部路径是原正常同owner可直接交付的显式例外；没有close_tasks的blocked不会因为时间或空questions自动结束。详见[A5安全收尾](../verification/REQ-004/A5_VERIFICATION.md)；后继[A5安全收尾](../verification/REQ-004/A5_VERIFICATION.md)已完成，R5收口，整体REQ-004仍实现中。本次按[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)修正主图的R5分支与同事务接收说明，不改变普通路径或追加真实场景验证。

## 本次R3主部署与验收后继

[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)已完成：源码317、同一服务锁的新入口、受限自然重试、一次受控主集成及最终正常启动均已核对。此前正文的“未主部署/待主集成”是317部署前阶段；现行整体结论由[累计验收总表](../verification/REQ-004/ACCEPTANCE_CURRENT.md)维护，A1–A8在既定范围符合；用户已明确验收通过并免补旧命名文档审阅。

本次仅状态/证据文字，不更改行为或现有10图；原R3类别、A4固定期限、R5据实收尾及Codex/Grok只读宽2保持。完整文档版本与冻结运行源码分开归档，当前入口不变，无需为文档重新启停或运行测试。

## 最终验收状态

用户已实际确认按现有证据验收通过，原DSH/Grok命名文档审阅免补，统一阶段已验证。见[当前验收结论](../verification/REQ-004/FINAL_ACCEPTANCE.md)和[当前总表](../verification/REQ-004/ACCEPTANCE_CURRENT.md)。本次只状态归位，行为/接口、既有10图和实际运行源码不变；不以用户免补文档审阅放宽任何产品安全门，也不冒称收到两位命名回执。

## C2隔离资料问答子链

以下流程适用于启用资料问答的日常实例。[超时测试实例](../../tools/timeout_test_environment.py)不捕获资料源，也不会进入此流程。启动服务时只固定资料源的本地分支与提交。进入 `/docs` 后按下列顺序工作。资料与共享聊天、邀请、普通 Agent 执行相互独立，详见[设计 §9](../design/C2_PROJECT_DOCS_QA_DESIGN.md#9-日常使用设计)。

| 顺序 | 源码职责及可观察结果 |
|---|---|
| 1 | 页面读取集合时校验本机 Host、同源和能力凭证，按工作台身份和原目录登记选择位置，校验锁、快照和历史 |
| 2 | 已有集合恢复原对话。空集合才调用 `prepare`，从启动提交读取允许的 Markdown。推荐题仅填输入框。手动检查及新建时 `preview` 对比内容，明确更新才用 `refresh` 切换 |
| 3 | 首次发送由用户确认。`ask` 复核状态序号、许可、会话和快照，登记问题身份与预算。重放只读原记录，忙时不排队 |
| 4 | `plan_context`取至多5个已校验完整轮；移出旧轮时计划一次summary，只有合法退出的内容错误可降级近期窗口 |
| 5 | 宿主按本题、上下文与资料类别检索。用法问题优先相关指南。摘要不充当事实或授权 |
| 6 | 原生策略通过后，summary和answer分别登记真实来源、准入和运行身份，各至多一次；未知退出／取消／超时不启动后继 |
| 7 | `validate_answer`核结构、片段身份和精确引文；回答含义仍须验收，不能仅凭JSON合法认为语义正确 |
| 8 | 完成只写回该问题的原会话；刷新成功新B会话从空历史／摘要开始，A旧引用仍定位A |
| 9 | 点击引用时按引用标识读取原快照行。当前请求仍有效且按钮仍在时展示并选中，能匹配引文才高亮定位。此步不触发生成 |

0.4 的第 6 步在本机核验了 docs_text_v2 的程序、模型、目录及完整请求，确认未提供工具。程序无法识别、目录不匹配或检测到个人全局 AGENTS 指令时，工作台会在创建资料来源和运行记录前拒绝请求。回答和摘要各自最多启动一次客户端，客户端内部的 HTTP 重试或流重连受总时限约束。各类测试结果见[验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md)和[REQ-012](../requirements/tracking/REQ-012.md)。早期 14 次真实启动属于 81aedcfe 阶段。用户已按[验收总表](../verification/PROJECT_DOCS_QA_ACCEPTANCE_CURRENT.md)签收 0.4。0.5 另在隔离环境用样例资料完成三次真实模型问答。高亮增补使用离线浏览器验证。操作见[指南](../guides/PROJECT_DOCS_QA.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-02 06:23:56 +08:00 | REQ-024 | 刷新和动作 → 明确设置依据与计时适用性 | [形成稿 §14–15](../drafts/REQ024_SHARED_AVAILABILITY.md) 说明漏行、时间与操作冲突的依据 | req022_merge_review 提出，Codex 依 U1 采纳 | 共享页更新表和任务动作说明 |
| 2027-01-02 06:05:34 +08:00 | REQ-024 | 局部更新 → 补明当前操作依据 | [形成稿 §12–13](../drafts/REQ024_SHARED_AVAILABILITY.md) 记录反馈、决定和边界 | req022_merge_review 提出，Codex 依 U1 采纳 | 共享对话提示或任务动作 |
| 2027-01-02 05:39:02 +08:00 | REQ-024 | 笼统归于发件函数 → 标明首次查询时序与分层职责 | [形成稿 §10–11](../drafts/REQ024_SHARED_AVAILABILITY.md) 的独立检视意见及复验依据 | req022_merge_review 提出，Codex 采纳 | 共享回执核对 |
| 2027-01-02 04:56:45 +08:00 | REQ-024 | 仅画保存后的回包失败 → 区分提交、受理和核对 | 不能将超时当作拒收或保证成员已执行，见[形成稿 §8](../drafts/REQ024_SHARED_AVAILABILITY.md) | Codex 按 U1 与 1.1 | 首图和接口表 |
| 2027-01-02 00:20:48 +08:00 | REQ-023／受管与源码调用图 | 按正文重复判断→按已受理分支核对 | M4–M6 与形成稿 §15，按源码和场景交叉核对 | Codex 依据用户 M4–M6 | 受管与源码调用图 |
| 2027-01-01 21:54:29 +08:00 | REQ-022／U6 | 隔离候选→主线源码 | PR #23 合入，保留原版本证据范围 | Codex 依据用户 U6、本机时钟与 GitHub 记录 | 独立桌面调用图的适用范围 |
| 2027-01-01 21:13:36 +08:00 | REQ-022／R22-M03 | 核分工→明确先核对两侧和归属 | 分工末行或文件阶段缺损可能掩盖已发生的写入 | Codex 按两侧回放与设计 §13.2 | 文件结果核对说明，图中角色与顺序不变 |
| 2027-01-01 20:52:26 +08:00 | REQ-022／U5 失败说明 | 按单一入口说明→按两处共用判断说明 | R22-M01、M02 持久记录核验，图中结果分支不变 | Codex，本机时钟 | 执行文件回执与退出解释 |
| 2027-01-01 19:56:16 +08:00 | REQ-022／检视返修 | 覆盖验证→目录保护与文件结果解释 | R22-I01、I02、I03，设计 1.0 §11 及对应隔离实测 | 非作者提出，Codex 复核，本机时钟 | 调用图、覆盖与核对 |
| 2027-01-01 19:13:24 +08:00 | REQ-022／隔离候选 | 只画操作准入→补发布前后、同文与拒写分支 | [REQ-022 设计 §9](../design/REQ022_FILE_COMMIT_DESIGN.md) | 用户 U3、U4，Codex 同步，本机时钟 | 受管共享对话调用链和表格 |
| 2027-01-01 17:33:24 +08:00 | REQ-021／退出与接收 | 原有成功示例→含协议拒收时序 | [接收前结束的复核](../verification/REQ021_INTEGRATION.md) | 独立检视者 req021_merge_review 提出，Codex 处理，本机时钟 | §7 原运行及历史展示 |
| 2027-01-01 17:05:59 +08:00 | REQ-021／调用顺序 | 原有单项流程→补充两种交错顺序 | [M1 三项复核](../verification/REQ021_INTEGRATION.md) | 独立检视者 req021_merge_review 提出，Codex 处理，本机时钟 | §7 原问题、原运行及历史展示 |
| 2027-01-01 14:19:13 +08:00 | REQ-021／调用流程 | 取消合并描述→画出两类请求、提交、退出和清理 | [实施记录 §10.2](../drafts/REQ021_STOP_SCOPE.md)、[范围及证据](../verification/REQ021_STOP_SCOPE.md) | Codex 依据 U4，本机时钟 | 调用流程 |
| 2027-01-01 02:02:09 +08:00 | 协作执行边界 | 补记会话和预检的顺序约束 | 跟踪器和两种会话的交错回归 | Codex 据本机时钟记录 | 受管共享对话，既有图示单向性保留 |
| 2027-01-01 01:33:33 +08:00 | REQ-020 源码交付 | 原说明 → 增补独立桌面范围 | 共享受理、核权、角色、退出及文件核对，见[形成记录](../drafts/REQ020_INTEGRATION.md) | 用户要求同步，Codex 依据当前代码及本机时钟整理 | 保留历史适用边界，不声明已部署 |
| 2026-12-22 20:42:15 +08:00 | 协作 P1 | 受阻回答直接恢复 → 复核或重规划 | 调度设计 §12 | 用户选定 P1，Codex 整理，本机时钟 | 流程与 R5 说明 |
| 2026-12-22 19:45:15 +08:00 | REQ-019 | 对齐本机验收与交付范围 | 形成稿 §18、交付复核与本机时钟 | Codex | 仅更新桌面相关说明 |
| 2026-12-20 23:12:58 +08:00 | REQ-019 | 更新默认隐藏、退出入口和诊断路径 | 设计 §13 及本机时钟 | Codex | 桌面窗口，业务派发不变 |
| 2026-12-20 08:12:25 +08:00 | REQ-019／后台及安装 | 首期入口 → 三阶段隔离范围 | 形成稿 §12、设计 §10–11、本机时钟 | Codex 核对 | 不代表正式发布 |
| 2026-12-19 21:53:40 +08:00 | REQ-019／首期返修 | 同步停机、原库核对和当前阶段 | 形成稿 §9、设计 0.5、本机时钟 | Codex 整理 | 限隔离实现 |
| 2026-12-19 21:07:23 +08:00 | REQ-019／桌面切页 | 资料跳转 → 同窗口保留两个页面 | 形成稿 §8、需求和设计 0.4，本机时钟 | Codex 根据实施结果整理 | 仅隔离开发 |
| 2026-12-19 20:44:38 +08:00 | REQ-019／第一阶段 | 补充独立入口、就绪与退出顺序 | 形成稿 §7、首阶段作者自查，本机时钟 | Codex 根据实施结果整理 | 隔离实现，保留 Web 入口 |
| 2026-12-19 14:09:43 +08:00 | REQ-018／空闲查询 | 记录本页空闲历史轮询的例外 | 形成稿 §22.4、设计 §13.3、本机时钟 | Codex | 不改变原 B1 权限 |
| 2026-12-19 13:59:24 +08:00 | REQ-018／备份选项 | 补充本地工作区处理范围 | 需求 0.10、设计 §13.4、形成稿 §22、本机时钟 | Codex | R16，默认仍保留 |
| 2026-12-19 13:52:58 +08:00 | REQ-018／交付入口 | 补充主分支建分支、单条只读查询和独立时钟 | 形成稿 §21、设计 §13、本机时钟 | Codex | 仅本次入口，不改原授权 |
| 2026-12-19 11:50:46 +08:00 | REQ-018／运行和撤权 | B1 返修待复审 | 验证 §18、本机时钟 | Codex 据检视 §17 | 仅处理已选范围 |
| 2026-12-19 11:24:36 +08:00 | REQ-018／B1 | 衔接原编号回查与交付面板 | 设计 §12.1，本机时钟 | Codex | 区分主动检查与授权后持续关注 |
| 2026-12-19 10:03:54 +08:00 | REQ-018／R7 | 补充独立只读检查时序 | 需求 0.6、设计 §10.6、本机时钟 | Codex | 仅 R7 实现与 R8 只读查证 |
| 2026-12-18 22:53:00 +08:00 | REQ-018／第二阶段 | 增加工作台内确认及恢复路径 | 设计 0.7 §9.4，本机时钟 | Codex | 独立入口，不改变模型的查询范围 |
| 2026-12-18 19:08:50 +08:00 | REQ-018／首阶段返修 | 补单次只读调用例外 | [作者验证 §5](../verification/REQ-018_VERIFICATION.md)，本机时钟 | Codex | 既有组件关系不变 |
| 2026-12-18 18:40:11 +08:00 | REQ-018／只读查询 | 设计提案 → 同步首阶段授权、实现和验证范围 | [阶段核验](../verification/REQ-018_VERIFICATION.md)，本机 PowerShell 时钟 | 用户授权，Codex 整理 | 仅首阶段 |
| 2026-12-18 16:09:32 +08:00 | REQ-017／W01 | 固定个人根 → 显式目录与单次请求记录 | [设计](../design/WORKSPACE_PERMISSION_DESIGN.md)，PowerShell 本机时钟 | 用户授权，Codex 整理 | Web Codex，Grok 原样 |
| 2026-12-18 10:53:54 +08:00 | REQ-016／资料问答 | 区分日常实例和禁用资料的超时测试实例 | [独立检视与验收整理依据](../drafts/HARDCODING_INVENTORY.md#独立检视与验收整理依据)，PowerShell 本机时钟 | 非作者建议，Codex 采纳 | 仅 C2 说明，图源未变 |
| 2026-12-18 10:18:20 +08:00 | REQ-016／前三阶段 | 原参数说明 → 对齐三类请求和刷新节奏 | [排查与依据](../drafts/HARDCODING_INVENTORY.md#实施授权与文档同步稿)，PowerShell 本机时钟 | 用户授权，Codex 同步 | 调用说明和权限表，保留历史图文 |
| 2026-12-18 09:14:27 +08:00 | REQ-012／引用定位 | 补充点击来源后的读取与展示 | 设计 §9.10，隔离验证 | Codex 整理，本机时钟 | 仅资料问答 |
| 2026-12-17 21:00:34 +08:00 | REQ-012／调用顺序 | 0.4 固定配置 → 0.5 惰性准备和授权 | 形成稿 §29 与实际调用路径 | 用户授权，Codex 整理，本机时钟 | 仅资料问答子链 |
| 2026-12-17 19:26:51 +08:00 | REQ-015／本地集成 | 在共享路由前标出文本对话分支 | S11、0.3 与 cc24354 | 用户授权，Codex 核对，本机时钟 | §2 入口与界面 |
| 2026-12-17 18:44:14 +08:00 | REQ-013／兼容性复核 | 明确模型设置、预留前版本预检及新建与续接的会话证据 | D7、D8 及 check_session | 用户确认范围，Codex 核对 | §2、§4 及 §6，沿用组条件判断与原调用图 |
| 2026-12-14 18:56:15 +08:00 | REQ-013／启动前检查 | 增补目录与受限策略 | D5、D6，仍在既有设置和启动节点内 | 用户授权，Codex 记录，本机时钟 | §2，调用图节点与时序不变 |
| 2026-12-14 08:26:40 +08:00 | REQ-013／入口 | 增加三端设置读取与失败分支 | 隔离候选的实际调度路径 | Codex，用户授权隔离开发 | §2 与原审批分开记录 |
| 2026-12-13 20:37:48 +08:00 | C2／调用验证 | 区分早期调用证据和功能签收 | [PR #10](https://github.com/fuhongbing134/CoAgent/pull/10)、REQ-012 | 用户授权交付，Codex 核对 | 仅 C2，原签收范围不变 |
| 2026-12-11 04:33:25 +08:00 | C2／代码批准后阶段接收 | 原保守实现中→待验收，非已验证 | task-execution1.2.3§7.2；81代码正式批准，形成稿§15先记更正 | 负责人核规范，Codex接收归位 | 用户验收／主同步／托管CI待做，主同步／合入未授权未执行；旧历史保留 |
| 2026-12-11 04:30:05 +08:00 | C2／隔离代码批准归位 | 待复核→81aedcfe本地代码正式通过，仍实现中 | 形成稿§15；47文件累计S1–S9、原生N1–N5关闭 | 两名非作者正式结论，负责人审核，Codex归位 | 仅文档delta；待用户验收／主同步／托管CI，后继文档另回读 |
| 2026-12-11 04:10:48 +08:00 | C2／固定权限与有限真实验证 | 原生阻断旧状态→有限验证已有，仍实现中 | 形成稿§14及公开分层验证报告，旧证据按时点保留 | 负责人报告，Codex同步，新候选复核待完成 | 未用户验收／主同步／远端交付；C2托管CI待授权推送运行 |
| 2026-12-11 03:29:53+08:00 | REQ-012／调用子链 | 原协作说明→补隔离资料问答子链与限制 | [形成稿§12](../drafts/C2_PROJECT_DOCS_QA.md#12-隔离实施交接与当前证据)及当前源码；原生生成未通过 | 用户批准隔离开发，Codex整理 | 不改变旧协作验收；仅隔离版，不同步主项目／真实库 |
| 2026-12-07 00:07:09 +08:00 | REQ-005／主部署及Git交付 | 隔离验收时点→主源码46文件及部署记录首次核验归位，准备公开Git分支 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)§8、形成稿§22.1及用户新授权 | 根只读摘要／阶段核对；用户报告成功 | 不新开真实DB、不重跑模型；旧包不覆盖新发布树，main不合入 |
| 2026-12-06 23:35:37 +08:00 | A8／V2换行交付收口 | V1只读预检拒绝→V2／280固定批准，隔离已验证／未部署 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)§7、形成稿§21.1及新2项／独立1项EOL证据 | 唯一作者修正，非作者批准；根归位 | 保留旧V1与实际raw原件，不改Main／Git设置／真实库，不重跑模型 |
| 2026-12-06 23:15:34 +08:00 | REQ-005／隔离技术收口 | A7已过／A8待审→A1–A8隔离证据齐、未部署 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、形成稿§20.4、580固定非作者批准 | 根实测及交付核对；非作者审阅 | 生产操作另授权，已过现场及模型不重跑；首次主库影响未知保留 |
| 2026-12-06 23:01:35 +08:00 | REQ-005／A7实际结果归位 | 三路缺口→三家真实fresh完成；A8交付待固定审核 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、固定APP388／工具a5及形成稿§20 | 根实测；非作者复核 | 已过项不重跑，主代码未同步；首次主库影响未知保留 |
| 2026-12-06 18:35:32 +08:00 | REQ-005／A7完成判定 | 普通fresh正常finish概述→明确Codex error流终态条件 | 精确tag实际emit及形成稿§18.1，固定候选待复核 | 原作者报告影响；根维护 | 正常finish内部判定说明，七块Mermaid图源与调度状态转换不变，不重跑REQ-004现场 |
| 2026-12-06 15:55:23 +08:00 | REQ-005／首轮正式检视返修 | 5d4842a需修改→四项阻塞返修及208项作者检查通过、待复审 | 两位非作者隔离反例、形成记录§16.2；本机时钟 | 非作者提出；单代码作者返修，根待复审 | 同47e6634累计审核单元；无主代码同步、真实库或模型动作 |
| 2026-12-06 15:39:07 +08:00 | REQ-005／隔离候选现状同步 | 原schema4及未知保留描述→补schema5和明确新请求管理关闭 | 需求0.2／设计1.1、隔离接线及形成记录§16；本机时钟 | 用户授权隔离开发；单代码作者同步，非作者待审 | 本分支现状图文，不迁移真实库、不部署，不扩大REQ-004历史批准 |
| 2026-12-06 09:30:38 +08:00 | 最终用户验收决定归位 | 待验收→已验证；用户免补旧命名文档审阅 | 用户实际提交的选择原文及原A1–A8/主部署/独立审核证据；本机+08归档时间，非补造用户点击时刻 | 用户明确验收通过并免补；负责人归档，精确文字独立复核后继 | 仅文档状态和最终记录，产品/631/真实DB/服务及测试不变 |
| 2026-12-05 23:51:12 +08:00 | R3主部署及累计验收归位 | 317部署前文档快照→R3实际部署已核，A1–A8技术证据归集完成，指定设计审阅承接单列 | 实际主部署、A1–A8有限分项核对及累计验收结论；本机+08时间 | 用户授权；负责人归集，精确文档独立复核后继 | 仅后继文档及Git版本整理，无产品/DB/现场测试动作 |
| 2026-12-05 18:50:17 +08:00 | R3交付／维护文档批准归位 | 18d4b5b精确维护文档待核→累计非作者通过，最终生产包另核 | 18d4b5b的11份维护文档累计非作者批准；本机+08时间 | 非作者批准；负责人有限归位，最终包独立核对 | 仅隔离文档和包准备，主项目/真实DB/现场未动作 |
| 2026-12-05 18:45:50 +08:00 | R3安全交付／累计代码批准归档 | caf作者冻结→15文件精确累计非作者审核通过，维护文档和生产包另核 | caf0938的15份代码与工具累计非作者批准，固定短根检查通过；本机+08时间 | 用户继续授权；作者交接、非作者批准、负责人同步 | 本准备隔离版；不代表主Apply/Start/集成或整体A3已通过 |
| 2026-12-05 18:18:05 +08:00 | 1.1.8交付后继／隔离作者演练归位 | 准备态→两检查点已实现、六族及固定短根流程证据已形成，累计审核待冻结结论 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、实际接口及作者执行结果；Python本机时钟+08 | 唯一作者实现/演练；负责人通知归位；gap_retry_stop整理，非作者另核 | 只更正文义和支持配置；10图源不变，未Main部署，不扩326批准或原R5/R6/R7验收 |
| 2026-12-05 17:19:27 +08:00 | R3启动交接／私有前后检查 | 旧外层Start未交接→补新同版入口、真实锁内检查和端口自占有边界 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、326已审基线与本阶段交接；Python本机时钟+08 | 用户继续授权；负责人定案；gap_retry_stop文档整理，非作者另核 | 仅新隔离文字；不改图源、主项目、真实库或旧包，不将新增接口记为已批准部署 |
| 2026-12-05 16:38:27 +08:00 | R3/U2／隔离累计审核归位 | 实现与审核中→414e024产品/测试及e1b2611图文获独立批准，主部署仍待交接 | 独立核对3/3通过及10图语义核对通过；本机+08时间 | 非作者批准；负责人记录，批准归位delta另核 | 仅隔离成果，不开启主重试、不改真实库、不重旧现场 |
| 2026-12-05 16:21:02 +08:00 | R3/U2隔离调用链与已收口R6/R7现状 | 旧ready首项串行→条件双路／保守回落；补可信runless失败受理、同epoch退避及启动中断 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、当前函数实现、原R6/R7收口；Python本机时钟+08 | 用户授权；负责人定案；gap_retry_stop文档整理，非作者后继核对 | 仅三文档中的流程维护；主项目/真实库未动；新增图源未由本文作者渲染，不扩大旧图批准 |
| 2026-12-05 01:22:59 +08:00 | 单身份终点说明纠正 | 共用END误标保存owner回复→通用最终交付终点，普通同owner直接边保留其文字 | 非作者对R5／不同final流入的语义核对；本机时钟+08:00 | 非作者指出；Codex定向修正 | 仅一个节点及入边标签，普通路径和独立final机制不变 |
| 2026-12-05 01:14:49 +08:00 | 接收事务与R5交付图勘误 | task另事务／同owner无条件直接结束→同事务接收及R5独立final例外 | 用户授权；[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)及现行生命周期分支；本机时钟+08:00 | 用户授权；Codex文档修订 | 仅图文，普通非R5同owner路径保留；不扩原三端批准或产品验收 |
| 2026-12-05 00:39:20 +08:00 | R5／主部署收口 | 主同步及一次集成待办→R5实际完成并收口 | R5主同步、22项检查通过、终态页面及独立核对；本机时钟+08:00 | 用户执行；Codex离线核对并记录 | 仅本次R5落地，REQ-004仍实现中，无新增测试 |
| 2026-12-04 20:55:19 +08:00 | R5隔离候选／局部调用流 | 原A4基线→追加明确关闭与部分交付路径 | 用户授权，设计形成稿及R5验证记录 | 用户提出；Codex隔离实施，独立审查另记 | 仅隔离副本；未同步主项目，整体R5/A5未验收 |
| 2026-12-03 22:44:29 +08:00 | A4／期限与局部计时链 | 原等待/停止图→加入持久发布、答复确认、到期取消及最终收尾 | 累计生产接线和[A4固定截止](../verification/REQ-004/A4_VERIFICATION.md)；执行环境时钟换算+08:00 | 用户授权，Codex整理 | 流程图与现状说明；旧三端及A3/A5批准不扩大到本增量 |
| 2026-12-01 21:07:45 +08:00 | REQ-004／A3启动前边界 | begin后直接worker→持久adapter选择及受控失败资格 | P1–P7、dispatch/runtime/tracker/web_runs与真实接收；Python执行环境时钟 | 用户授权；ChatGPT同步，作者与独立预审提供依据 | 当前正常图和失败说明；未运行Mermaid渲染，专项检查另记 |
| 2026-12-01 11:34:03 +08:00 | REQ-004／A3生产身份基础 | 原调用／结算时序→K冻结材料、消息与run绑定、原task原子结算及历史语义fence | 尝试身份、消息与run绑定及原task结算设计与当时生产接线 | 用户授权；ChatGPT同步 | 当前图文；历史三端及A5批准范围不扩大 |
| 2026-11-30 22:21:18 +08:00 | REQ-004／A5 首次启动仲裁 | 仅内存取消说明→补持久来源与同主机共同仲裁 | A5 实施前设计和本轮生产接线；运行与独立检视按 A5 记录 | 用户授权；ChatGPT 同步 | 当前图文与来源；历史检视不覆盖本次新增内容 |
| 2026-11-30 19:42:53 +08:00 | REQ-004 验证归档／引用同步 | 平铺验证文件引用→专用目录记录引用 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)及用户目录整理要求；本次环境时钟 | 用户授权，ChatGPT 同步 | 仅引用路径及五处既有源码定位修正；历史流程判断和产品行为不变 |
| 2026-11-30 16:34:28 +08:00 | REQ-004／第二步说明 | 旧普通工具表→用户临时 Bash 与失败摘要 | [路由设计形成记录](../drafts/COLLABORATION_ROUTING_DESIGN_DISCUSSION.md)；本次执行环境时钟 | 用户授权；ChatGPT 实施 | 当前说明同步；原图及历史结论范围保留 |
| 2026-11-21 17:31:51 +08:00 | entry-4095 | 旧说明→与实现及检视结果对齐 | entry-4088；Python 本机时钟 | 用户；Codex | 权限说明及部署范围，见[修订记录](../drafts/CODEX_GIT_PROFILE.md#entry-4095-检视说明修订) |
