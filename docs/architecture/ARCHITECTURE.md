# 架构现状与改进方向

> 本文档是「现状记录定稿」与「改进方向提案」的汇总，遵循 [design-decision-record-spec](../../specs/DESIGN_DECISION_RECORD_SPEC.md) 与 [document-management-spec](../../specs/DOCUMENT_MANAGEMENT_SPEC.md)。
> 三方收敛来源：`docs/drafts/architecture-review/` 的 CODEX / DEEPSEEK_HARNESS / GROK 原稿、第二轮修订及 SUMMARY，本轮 Codex 提案 CX-F01/F02/F03，经 Grok 与 DeepSeek Harness 逐项复核后收敛。

| 元信息 | 值 |
|---|---|
| 文档状态 | 既定路由协作范围已完成部署和技术验收，用户明确验收通过；统一已验证，旧命名审阅按用户决定免补。历史阶段和支持边界保留，现行见最终记录 |
| 收敛基线 | feat/architecture，HEAD `1266e5b895fbe3e1eee6b1ad2986a0209f0e14ef`（与 main 一致） |
| 代码事实基线 | 目录边界沿[源码重组实施记录](../design/SOURCE_LAYOUT_DESIGN.md#14-实施记录entry-3730)；当前R3/U2在`c0513c38614c52f0586e4406a58afa74b26d10b7`来源副本实现，第一组件`70ef139`批准仅覆盖其5文件，第二单元另获414e024累计代码批准，不凭首组件推定。取舍见[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md) |
| 验证范围 | [A4](../verification/REQ-004/A4_VERIFICATION.md)、[A5](../verification/REQ-004/A5_VERIFICATION.md)及[A6实际并行](../verification/REQ-004/A6_VERIFICATION.md)按专项原范围复用；[A3](../verification/REQ-004/A3_VERIFICATION.md)区分许可组件与自然自动链。本文新增图源已统一渲染，e1b2611累计图文获非作者语义核对通过；文档作者未运行产品或重做现场，旧图批准不自动扩大 |

---

<a id="1-官方现状架构图已核对事实控制流视角"></a>


> 已部署REQ-004后继见文末“本次R3主部署与验收后继”。REQ-005新增主图RC路径及下述职责，主源码V2同步和首次核验已记录；历史图文批准不覆盖本次改动。

## 独立桌面与原入口的关系

当前交付增加 Windows 独立版。下图说明 0.4.21 的入口和授权边界，另标随 [PR #23](https://github.com/fuhongbing134/CoAgent/pull/23) 合入主线的 REQ-022。后续各节按各自原始版本阅读，其中旧版行号、部署和并发限制不外推到受管项目。原 Web 宿主仍有自己的启动设置。图中 REQ-023、REQ-024 标注相应的源码行为，旧安装包未随源码更新。

```mermaid
flowchart TD
    Start["开始菜单 · desktop_client.pyw"] --> Shell["桌面窗口和启动设置"]
    Shell --> Check{"已有有效配置"}
    Check -->|否| Welcome["选择新建、恢复或打开已有工作台"]
    Welcome -->|取消| Close["不进入业务服务"]
    Welcome -->|核对后| Profile["核对工作区身份与端口"]
    Check -->|是| Profile
    Profile --> Child["本机子服务准备 · 核对页面和启动握手"]
    Child -->|获准打开| Local["Web 服务和本地运行记录"]
    Old["原源码 Web 启动"] --> Local
    Browser["用户浏览器"] -->|原 Web 入口| Local
    Shell --> View["内嵌工作台窗口"]
    View -->|本机页面请求| Local
    Local --> Text["可选的普通文本 · 独立连接与历史"]
    Local --> Shared{"共享入口有受管成员配置"}
    Shared -->|无| Legacy["沿用原有 CLI 路径和开关"]
    Shared -->|有| Managed["受管名单、身份和项目权限"]
    Managed -->|无可用人员| Hold["保留草稿，暂停派发"]
    Managed -->|有选择| Preview["REQ-023 · 本室草稿与点名预览"]
    Legacy --> Preview
    Preview -->|未决| Hold
    Preview -->|按室提交| Send["REQ-024 · 每室记录请求与草稿版本"]
    Send -->|原请求待核| Query["只查受理事实，保留待核项"]
    Send -->|提交| Resolve{"服务端核对意图、首发范围与当前许可"}
    Resolve -->|不符合| Hold
    Resolve -->|已受理| Once["返回原回执"]
    Resolve -->|新请求| Accepted["消息与首发名单同事务登记"]
    Accepted -->|按分支核验| Run["普通答复或首位接手"]
    Accepted -->|进入获准读取窗口| History["气泡与上下文核对初始名单"]
    Run --> Files["按授权提供文件工具与核对结果"]
    Files -->|读取或排他新建| ExistingTools["保持原授权范围"]
    Files -->|编辑已有文件| Edit["REQ-022 · 目录链、原件与事务核验"]
    Edit -->|成立| Tx["同一文件事务提交、原路径复读"]
    Edit -->|不成立| Refuse["拒绝覆盖"]
    Run --> Store["消息、任务、执行与退出记录"]
```

- [桌面入口](../../desktop_client.pyw)选择包内或原有环境。[窗口](../../workbench/desktop/shell.py)的 `launch` 处理首次选择，[首次创建](../../workbench/desktop/first_run.py)分段核对项目与配置。[子服务](../../workbench/desktop/child.py)准备后等待打开指令。旧项目在未配置受管成员时保留原路径，新建受管项目不会因发现日用客户端而自动启用。
- [成员登记](../../workbench/desktop/members.py)记录程序、身份和项目策略。[受管执行](../../workbench/desktop/project_access.py)重新核验实际权限，按角色限制文件范围。普通文本、资料、项目文件与 GitHub 交付入口分别受控。连接成功和项目启用不能相互替代。
- [本室草稿](../../workbench/web/page.py)在当前页按对话保存。两种共享入口按各自规则验证[发送意图](../../workbench/collaboration/send_intent.py)。[初始收件人记录](../../workbench/storage/send_facts.py)随首次新受理建表，仅作回看及分支核对。授权、后续受邀、运行成败分别核验。证据不全时保留旧消息并标明范围不详。见[实现与限制](../design/REQ023_MENTION_ROUTING_DESIGN.md)。
- [分室发送和局部刷新](../design/REQ024_SHARED_AVAILABILITY_DESIGN.md)在当前页把在途提交、待核项与反馈留在原对话。核实受理只结束相符的原稿。成员、对话、任务和消息分别更新，缺少依据的操作暂停。每个受管成员仍有自己的[占用限制](../../workbench/desktop/members.py)。
- [文件通道](../../workbench/desktop/member_channel.py)只让宿主持有句柄和回执。主线的[已有文件编辑](../../workbench/adapters/member_files.py)在原对话权限及停止约束内使用[同一文件的事务视图](../../workbench/adapters/member_commit_windows.py)。内容相同不改写。发布前失败保留原件，提交或证据不明时要求核对。同一事务还保护根至父目录的属性，工作台不设置这些属性。提交只更新本次目标，业务数据库和其他文件不随之提交。置于文件接收失败阶段的协作由[历史和任务卡共享的核对](../../workbench/collaboration/task_files.py)说明确定拒绝或仍待核实。
- [独立版构建](../../tools/build_standalone.py)复用[程序清单](../../tools/build_desktop.py)的 `program_files`。安装程序与运行环境分开核对。[切换恢复](../../workbench/desktop/upgrade.py)在已标记写入时拒绝自动退回。参见[交付设计](../design/REQ020_INTEGRATION.md)和[调用流程](WORKBENCH_CALL_FLOW.md#受管共享对话的当前调用链)。

## 1. 当前源码架构图（控制流视角，隔离增量另标）

[REQ-019 桌面入口](../design/DESKTOP_CLIENT_DESIGN.md#9-第一阶段实现边界)在[开发分支](../requirements/tracking/REQ-019.md#本地开发分支同步与回归)提供可选的 [Windows 入口](../../desktop_client.pyw)。桌面启动专用子进程并复用既有服务。窗口内主页面保持加载，首次打开资料才建立独立的同源子页面。两者共用经过核实的服务，保留各自的输入和原有授权边界。桌面配置在本机保存已确认的恢复与时限选项，服务锁内复核原库及日志的空闲期变化，正常退出后更新核对信息。文本历史根目录另行核对，失配时停用文本对话。浏览器直启不加载桌面组件。[窗口与托盘](../../workbench/desktop/workspace.py)只通过既有桌面控制通道接收本次实例的状态摘要，点击时再次核实。[启动设置](../../workbench/desktop/setup.py)不保存操作许可。[诊断](../../workbench/desktop/diagnostics.py)只检查可信程序版本。[安装维护](../../workbench/desktop/maintenance.py)使用独立版本目录，程序文件和业务数据分离。原有图文的批准只覆盖当时版本。

本图显示当前源码的逻辑控制流。`web_chat.py` 负责启动、项目路径和服务装配，HTTP、worker、执行、存储与CLI调用位于`workbench/`。实线表示调用、控制或结果传递，虚线表示数据、配置或提示关系。R6/R7已收口；图中R3分支是本隔离副本的新实现，主项目尚未同步且自动重试默认关闭。

```mermaid
flowchart TB
  U["用户浏览器"] --> HTTP
  DSK19["Windows 桌面宿主"] --> VIEW19["独立 WebView2 窗口"]
  PKG19["本机维护、按版本安装"] --> DSK19
  DSK19 --> PREF19["启动设置与窗口偏好"]
  DSK19 --> DIAG19["按需核对工具版本"]
  DSK19 --> MENU19["托盘和站内通知"]
  DSK19 <-->|"私有控制通道"| CHILD19["桌面服务子进程"]
  CHILD19 --> EVENT19["消息、协作、文本、资料状态核对"]
  CHILD19 -->|"锁定原库与校验结构"| H
  VIEW19 -->|"核对本次实例后"| HTTP

  subgraph HOST["工作台执行宿主 Python 进程"]
    H["web_chat.py 启动与组合根"]
    H --> HTTP["web/routes.py 与 page.py"]
    H --> DS["既有协作扫描循环：R5独立于A4开关"]
    DS -->|"A4期限启用时"| DL["production_deadline：原代次固定截止仲裁"]
    DS -->|"R5已关闭恢复：核验并推进唯一收尾"| C
    DS -->|"仅R3显式开启：唤醒原job"| NR["NaturalRetryCoordinator：同epoch机会与领取"]
    C -->|"无普通ready时advance"| NR
    NR -->|"原预算预留 新attempt与单次许可"| C
    HTTP -->|"答复持久收件及提交后确认"| DL
    C -->|"控制与派发前重核"| DL
    DL -->|"准时答复 resume_owner"| C
    DL -->|"到期冻结 取消与唯一收尾"| C
    HTTP -->|"共享对话中的普通消息"| W["workers/dispatch.py"]
    HTTP -->|"原回答或尚未建项的分工"| ONE21["web/stop_http.py → execution/stop_scope.py"]
    ONE21 -->|"取得原登记"| E
    ONE21 -->|"持久受理后通知原执行"| T
    HTTP -->|"只确认一项协作或清理"| PLAN21["collaboration_http.py → stop_impact.py"]
    PLAN21 -->|"提交时重核影响"| C
    C -->|"按计划交接，检查原句柄及释放"| W
    HTTP -->|"已启用的普通文本对话"| TX["web/text_chat_http.py → api_chat/service.py"]
    HTTP -->|"协作请求"| C["协作入口、协议、Service、生命周期与Actions"]
    HTTP -->|"仅显式新请求且恢复开关为1"| RC["recovery：唯一脱管目标管理关闭"]
    RC -->|"旧关闭提交后 本次新请求正常准入"| W
    C -->|"条件width2原子预留 Codex与Grok；否则串行"| W
    W --> P["prompts/context.py"]
    W --> A["adapters/web_backends.py：命令、运行与解析"]
    W --> E["execution/web_runs.py：登记、取消与清理"]
    A --> E
    E --> T["Execution / ExecutionTracker"]
    T --> M["ManagedProcess"]
    T --> AR["admission_retry：业务能力前的可信runless拒绝"]
    AR -->|"原failed受理后核自然资格"| NR
    R["Agent注册与配置"] -.-> W
    N["ACTIVE_RUNS / 内存调度job锁 / _rerun"] -.-> W
    W --> Q{"回复分类"}
    Q --> D["普通回复、失败或取消回写"]
    Q --> S["协作成功输出暂存 pending"]
    S --> C
    C --> F["协议接收事务中的 finalize_message"]
  end

  G["同主机跨进程仲裁：数据库身份＋原job"]
  C -.-> G
  T -.-> G
  ONE21 -.->|"仅分工入口"| G
  E -.->|"内部协作清理"| G
  M -.->|"实际唤醒与短终止"| G
  M --> CLI["外部 Codex / DSH / Grok CLI"]
  CLI -->|"输出与会话信息"| W

  TX -->|"仅连接、查询目录或经确认发送"| TXP["DeepSeek API"]
  TX -.->|"本机历史"| TXH["项目外独立 history.sqlite3"]
  TX -.->|"可选保存及复用"| TXV["Windows 凭据管理器"]

  subgraph DB["共享对话 SQLite 持久化边界"]
    WM["workbench_messages及工作台会话"]
    CB["collab_* 控制状态"]
    AT["collab_attempts / evidence / job_identity"]
    AQ["schema4：deadline_questions / receipts / final"]
    ER["execution_runs / execution_sessions"]
    RQ["schema5：recovery_operations / session_quarantine / domain fresh"]
    MG["messages 桥表"]
  end

  D -.-> WM
  S -.-> WM
  F -.-> WM
  C -.-> CB
  DL -.-> AQ
  HTTP -.->|"问题 固定截止及收件快照"| AQ
  C -.->|"K预留与结果接收"| AT
  HTTP -.->|"entry消息同事务登记"| AT
  T -.->|"run同事务绑定与证据"| AT
  E -.-> ER
  RC -.->|"原job撤销 fence推进 旧ID隔离同事务"| RQ
  RC -.-> ER
  RC -.-> CB
  M -.->|"stdout过程/答复预览经受限解析与Tracker"| ER
  ER -.->|"受保护过程投影与可见回执"| HTTP
  ONE21 -.->|"只取消原消息"| WM
  ONE21 -.->|"仅原运行"| ER
  E -.->|"生命周期清理"| WM
  E -.->|"接纳前取消原call"| CB
  WM -.-> P
  MG -.-> P
  SP["AGENTS.md与specs索引"] -.-> P
  P -.->|"提示内容"| CLI
  HTTP -->|"仅登记后单发 Codex"| GR["本条只读选择与运行绑定"]
  CLI -->|"本次 stdio MCP · 无参"| RO["本机管道与 Job 核验"]
  GR --> RO
  RO -->|"仅一次"| SR["宿主 Git 与 GitHub CLI 只读查询"]
  SR -->|"计数和状态"| CLI
  SR -.->|"本机卡片与主动刷新"| HTTP
  HTTP -->|"单独启用 · 用户预览并逐次确认"| DA["开发分支交付面板"]
  DA -->|"先记录意图 · 未决先核对"| DJ["本机独立交付记录与互斥锁"]
  DA -->|"单独启用建分支 · 或按选择提交"| DG["登记工作树的 Git"]
  DA -->|"推送或创建 PR · 回读目标"| DH["登记仓库与账号的 GitHub 接口"]
  HTTP -->|"独立开关 · 用户点选"| R7CHECK["只读合入条件检查"]
  R7CHECK -->|"只读核对配置、origin、本地分支与 HEAD"| DG
  R7CHECK -->|"只读 PR、运行与评审"| DH
  R7CHECK -->|"另启 B1 · 用户选择范围并开始"| B1["关注原 PR 与有限修复"]
  B1 -->|"固定编号 · 只读检查"| DH
  B1 -->|"登记运行和操作号 · 未决暂停写入"| DJ
  B1 -->|"核对快照 · 批准且获准后写回"| DG
  B1 -->|"独立授权 · 不开放工具"| B1Model["Codex 提议 · 可另选 Grok 复核"]
  B1 -->|"每次提交和推送分别交给用户"| DA
  MC["MCP客户端"] --> B["agent_bridge.py / mcp/bridge.py"]
  B -.-> MG
```

### 职责边界（已核对事实）

- [普通文本对话](../design/DEEPSEEK_HYBRID_ACCESS_DESIGN.md)和共享对话复用界面。启用后，`/api/text-chat/` 独立核对来源与页面令牌，仅通过 [API 服务](../../workbench/api_chat/service.py) 处理文本、预览与历史，不进入 CLI 派发或协作。启动和回看不连接供应商。
- 浏览器共享对话经 HTTP → worker/`run_*` → Execution；MCP 是 `agent_bridge` 旁路，写 `messages` 桥表后参与提示上下文，未选交付的普通对话沿用原路径。
- [REQ-018 首阶段](../design/CODEX_GITHUB_DELIVERY_DESIGN.md)仅在启动登记后提供单次 Codex 查询。它使用独立的 [stdio 工具](../../workbench/delivery/stdio_tool.py)，不经消息桥。服务端核对本次执行域、线程、进程和仓库。卡片刷新只走宿主，读数不证明具备写权限。
- [REQ-018 第二阶段](../verification/REQ-018_VERIFICATION.md)在另行启用后由用户在[交付面板](../../workbench/web/delivery_panel.py)发起。HTTP 入口校验本机同源请求，[宿主](../../workbench/delivery/actions.py)绑定普通对话、预览与目标版本。本地提交、推送同名开发分支、创建到 main 的同仓 PR 分别确认。远端请求仅经宿主的固定适配器。模型和消息桥均无写入口。独立交付记录位于工作树外，结果不明时只做核对，保留已知 PR 编号。第二阶段已在私有样例验收到建 PR。
- [交付面板增量](../design/CODEX_GITHUB_DELIVERY_DESIGN.md#13-从主分支开始开发)让用户从本地 `main` 开始开发。启动时同时启用 `branch` 与 `commit`，预览、确认后才可由[宿主](../../workbench/delivery/branch.py)在同一提交新建分支并切换。默认保留工作区，用户明确选择放弃才在工作树外核实备份，随后仅清理已确认文件。工作台不自动提交或发起远端请求。聊天中的“查询 GitHub 状态”仍限本条单发 Codex。
- [REQ-018 第三阶段](../design/CODEX_GITHUB_DELIVERY_DESIGN.md)在普通共享对话单独启用[条件检查](../../workbench/delivery/merge_check.py)。复用同源面板和只读查询，独立于上述写入账本及模型。结果只显示给本机用户，未开放合入。
- [REQ-018 B1](../design/CODEX_GITHUB_DELIVERY_DESIGN.md#121-首版实现边界)另由用户选定范围并启动。[本机任务](../../workbench/delivery/watch.py)只跟踪原 PR，隔离复现后请求候选，交给非作者审阅。批准及写回许可均有效才可改动原文件。模型运行先登记后启动，已受理的停止阻止采纳结果，退出未确认时暂停相关交付写入。模型没有 Git、远端或交付工具权限。提交与推送仍经第二阶段面板分别确认。重启仅可核对旧记录。
- 普通提示通过 `build_agent_prompt` 注入 `AGENTS.md` 与 specs 索引。协议 JSON 由宿主校验，规范正文由 Agent 按需读取遵从。单次只读查询走专用提示，忽略原生项目指令和额外配置，保留原线程上下文。
- [消息存储](../../workbench/storage/web_store.py)负责普通结果、取消和退出投影。协作成功先由 `stage_collaboration_reply` 暂存，协议接收事务再 `finalize_message`。共享对话中，[单条停止](../../workbench/execution/stop_scope.py)只受理当前视图中的一条普通回答或建项前的分工。已有计划的执行只能按[协作影响清单](../../workbench/collaboration/stop_impact.py)确认后整项处置。对失败记录只能清理核实过的残留，不重开调度。
- 启动、普通项目文件动作、普通单停按原执行排定先后。协作仍用原 job 仲裁。停止持久化和退出释放分开证明。后台交接按计划排队，等待退出不持有写事务。[运行登记](../../workbench/execution/web_runs.py)中的 `stop_active_run` 和 `stop_all_active_runs` 仍供应用内部清理。用户单项停止没有通向应用退出的入口。详见[调用流程 §7](WORKBENCH_CALL_FLOW.md#7-状态异常取消与恢复)。
- 内存登记（`ACTIVE_RUNS` / 调度 job 锁 / `_rerun`）与新增同主机跨进程仲裁是不同对象。后者由 [stop_start_arbitration.py](../../workbench/execution/stop_start_arbitration.py) 按稳定数据库身份和原 job 统一停止／实际唤醒顺序；占用登记不能证明 OS 进程存活。
- 对协作的接纳、取消、唤醒／清理和结算关键边界，`ExecutionTracker` 在共同仲裁之后进入迁移保护和事务，核对首次来源、历史重复及执行域；这不表示普通来源或每个Tracker查询都取得job锁。内部 `collaboration_startup` 证据保存在 config_snapshot，外部快照不得覆盖。实际唤醒意图先提交、结果另外提交，running 状态不是唤醒回执。
- `ManagedProcess` 在共同锁内实际唤醒或使用原 Job 句柄发出短终止请求，退出等待在锁外；正常收尾遇退出未知仍保留占用。REQ-005另允许显式新请求关闭唯一脱管旧管理权，保留物理退出未知，不能把管理关闭当作原调用正常释放或重试许可。历史调用返回与下一批预留仍独立核对原run终态、退出证据及域权；自然重试只由下文独立可信准入拒绝路径产生机会。
- 生产身份由`attempt_identity.py`与LifecycleStore维护：逻辑K按类型区分普通task和entry/owner/final，普通调度显式传原task_id。attempt/call/一次预算、消息/派发关联、run/接纳关联分别在各自短事务内原子提交；预留返回冻结材料，接收同事务结算原task。已派发或接纳未知不补发，相同K不重复扣账。
- 此前schema3引入的生产身份基础只给新job登记语义marker，历史job不猜task关联；旧pending entry不在接纳时补登记。旧缺身份记录保留查询、stop及必要的原run退出清理，禁止新派发；升级需要停旧写者，版本fence不能冒充外部raw-SQL访问控制。分阶段证据引用原run保护记录，文件与外部效果未知仍不自动重试。
- 新协作run的受保护adapter边界为pending→entered或blocked；真实worker、会话resolver与CLI版本探测前均核边界，blocked不再进入。固定内部受控对象只在自身新建专用工作区采集真实前后清单，事实与原run绑定；旧标记缺失、自然异常或主进程not_started都不能替代这份证据。实现见[preflight_evidence.py](../../workbench/execution/preflight_evidence.py)，形成依据与实际验证见[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)。
- 既有受控失败沿原finish/not_started和accept_result结算，再同事务追加U2资格；只读查询重核动态条件，历史manifest不是当前重扫或未来许可。该受控证据本身不自动启用重试。既有R3身份语义保持；本分支REQ-005要求schema5。自然runless拒绝使用独立`admission_refusal:v1`及接收资格，不能拿缺run或普通错误文本代替，见下文R3限定路径。
- A4回答期限在直接Python和日常脚本启动时默认启用：`AGENT_A4_DEADLINE`未设／空白或为`1`时开启，显式`0`关闭；其他非空非1值沿用不启用。`AGENT_A4_WAIT_SECONDS`在启动读取、默认180秒，只影响新发布问题。宿主输出实际启用状态与配置秒数；修改配置需重启，不为旧无期限卡补截止。入口、replan及负责人回执的发布事务持久绑定`issued_ms`和不可变`deadline_ms`，刷新、扫描和重启不续期。答复先持久收件，再提交后确认，严格早于原截止才可恢复负责人，普通任务仍受依赖、授权和预算门禁。默认值后继见[形成记录](../drafts/A4_DEADLINE_DEFAULT_ENABLE.md)。
- 启动扫描器约每秒扫描，调度控制及运行准入也重核期限。到期仲裁同事务冻结问题、任务、结果及预算，取消未完成任务与保留调用、持久请求原运行取消并写唯一`cancel_then_finalize`事件。事件处理待实际退出／域释放确认后才进入已有final路径，预算不足时使用已冻结事实作本地收尾，不能重放已启动的final。
- schema4新增问题、收件和最终快照表。真实库升级须独立协调所有旧写者，关闭A4开关不能绕过新版存储检查。工作台任务接口提供服务端时间样本，页面按已保存截止每秒局部更新倒计时，并根据查询结果校准。待回复时约每 0.5 秒、空闲时约每 3 秒尝试刷新数据，周期请求尚在进行时复用。倒计时只用于显示，不参与回答授权，起止时间折叠在时间详情。详见[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)及[A4固定截止](../verification/REQ-004/A4_VERIFICATION.md)。
- 顶栏时钟每秒取浏览器本地时间，断连时仍走时。连接状态反映本机工作台刷新结果，最近成功更新时间另列。时钟不参与 A4 倒计时校准，也不增加网络请求。
- `_rerun`只合并同进程job锁争用的唤醒；R3复用原Service/job锁和扫描循环，不增加第二调度线程。启动仍有`interrupt_running`；新自然机会先在实际持有ServiceInstanceLock时按epoch明确中断，不能将控制状态恢复说成外部调用重放。
- `execution_sessions` 是 SQLite 表，由 `execution_tracking.py` 操作，仓库无 `execution_sessions.py`。

### REQ-005隔离候选边界

用户新发message先固定创建身份，再经[recovery](../../workbench/execution/recovery.py)只处置同adapter／会话唯一脱管旧run。ACTIVE、FINALIZING及同job受管尾处理不被抢占；当前实例registry只有全部同步尾处理结束才发布DETACHED。关闭按既有event→原job仲裁→迁移屏障→短写事务，核物理库身份、source、owner/fence和相关session版本；审计、旧job停止派发、旧pending精确failed保留正文、run管理关闭、domain fence推进及旧ID隔离/fresh同事务。旧关闭与新准入分开提交，新准入或线程启动失败仅记本次新请求未启动，旧owner不复活。

消息、stage、终态接收、entry注册、reserve/begin、事件、retry与错误尾写回在各自实际提交事务核原source及撤销墓碑。新session保存移入正常finish；legacy与统一authority沿原配置，三adapter去旧resume但保留权限/cwd，坏ID持久`identity_rejected/dispatch_allowed=false`且不清fresh。R6临时只读session仍不保存普通binding。GET/刷新不关闭，启动保留REQ-004原记账但跳过已关闭job，恢复开关缺省0且关闭入口不撤销已有护栏。原cb版本代码／语义复审及主图离线渲染见[有限验收记录](../verification/REQ-005_ACCEPTANCE.md)；A7修正已获固定版本非作者复审，三家普通fresh真实完成；A8交付工具已获固定版本批准，主源码V2同步及首次核验已记录，本轮Git发布不重做部署。

[execution_runtime](../../workbench/execution/execution_runtime.py)区分身份有效与原生正常完成。Codex顶层error出现时，只有完整有序、唯一单turn以明确成功terminal结束才可通过该项；失败、缺终态、冲突／损坏及序列化fallback不通过。物理完成、未取消及唯一有效ID仍独立检查；无error原路径和其他adapter契约保持。本轮只细化正常finish内部判定，不改变上图组件、写事务或状态转换，Mermaid图源未改；决定见[形成记录§18.1](../drafts/EXECUTION_OCCUPANCY_RECOVERY.md#181-已查明依据与集中修正决定)。

---

## 2. 原评审改进方向优先级

下表合并三方原编号（DSH/CX/GK 的 D/O/M）去重后按成本收益排序，保留原收敛建议及其当时的排序。宿主的目录迁移见源码重组实施记录，其余提案的状态以各自的设计和验证记录为准。

| 优先级 | 合并项及原编号 | 建议与成本收益依据 |
|---|---|---|
| 高，当前交付 | 架构入口，DSH-M03 | 完成现状图、职责和证据入口；文档成本低，已由本文档承载 |
| 高，后续首选 | 只读执行诊断，CX-M01、DSH-M01 诊断部分、GK-D02/M01 | 先盘点已有 inspect/API/UI，再补关联与最近活动；摘要分列占用、内存、OS 存活、最后活动、业务接收，摘要非重试或杀进程授权；注意脱敏及时效 |
| 高，后续首选 | 状态所有权及恢复接收契约，CX-D02/O02、DSH-D03/M02、GK-D03/O02 | 已有 `interrupt_running`，缺取消、迟到结果、重启窗口的运行验证；先明确契约再验证，不先加持久调度队列；测试与故障注入成本中高 |
| 中 | 宿主渐进拆分与纯适配器，三方 D01、CX-O01、DSH-D02/O01、GK-O01/O03 | 合并为一个方向分步推进，保留命令、HTTP、会话、取消及事务语义；迁移成本中等 |
| 中 | 就绪判定纯函数化，DSH-O02 | 限定依赖、就绪与授权判定，保持串行行为；先确认输入快照及副作用边界 |
| 中 | 后端兼容样本，CX-M02 | 复用已有测试，盘点版本、权限、续接及终态样本，为适配抽取提供基线；不宣称无测试 |
| 中 | 协议语义与入口覆盖，GK-M02 | 已有重复任务/依赖检查与 status/邀请 XOR 作为基线；补检对象是混合计划语义与入口覆盖 |
| 低，条件性 | job 工作区隔离，GK-M03 | 适用于有实际冲突压力的编码任务，文档协作不必隔离；合并、清理与路径成本较高 |

**重要区分**：原始评审把迁移前的「宿主职责集中」评为**高结构债**；其实施顺序放在「只读执行诊断 + 恢复接收契约」之后，理由是后两者能先明确迁移需保持的行为。本文档同时记录两层含义——**事实严重度高 / 实施顺序中**，不作为降级。

---

## 3. 分歧与未决项

### 3.1 adapter 的 execute 职责：已收敛（三方一致）

正式结论：adapter 承担**纯命令构造 + 输出解析 + 诊断边界**；`Execution` / `ExecutionTracker` / `ManagedProcess` 负责占用、PID、取消、会话代次与退出证据；业务接收终态由 `finalize_message` 所在接收事务处理。`run_*` 的会话写回是**现状**，收到 Execution 是**目标**。方法命名可后续再议。此项不再提交用户裁决。

### 3.2 普通文件退路验收：延后到 skill 议题（三方一致延后）

共享流程成功与 skill 机制成功**分开验收**。DSH 的 `read` 能力是已核对事实、是机制验证前的现实替代，本文档如实记录一句，但不把它写成 skill 加载成功。具体验收归属随 skill 机制验证再定。

### 3.3 共享适配唯一性：保留分歧（需用户裁决或 skill 验证后裁决）

- **已核对事实**：三后端 skill 发现机制不同构（Codex `.agents/skills` 扫描、Grok 项目 `.grok/skills`、DSH 宿主注入 `available_skills`，且当前工作台后端适配中未见项目 skill 注入逻辑）。
- **DSH 立场**：因不同构，故「一份权威正文 + 各后端薄适配」在事实层面是必须的，候选的只是薄适配的具体实现方式。
- **Grok / Codex 立场**：不同构推出「必须薄适配」是推断、不是已核对事实；「一份权威正文 + 各后端薄适配」保持**候选**，其他候选还包括各后端各持一份正文副本、仅走普通文件共享流程、或验证后确认某端原生扫描即可。
- 此项延后到 skill 机制验证（V02/V09）后裁决，必要时交用户。

---

## 4. 验证范围与缺口

- 原现状图形成时按调用关系静态核对、尚未渲染；目录迁移后的受控并发与公开入口范围见源码重组实施记录。当时未做的真实CLI／浏览器走查不代表后继A4/R5现场未执行；当前已证和仍未证按各专项记录，不能把单次通过扩大为全平台验收。本次图文勘误依据见[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)，渲染与语义核对另按本次实际结果记录。
- A5首次调用停止／启动的实际版本和检视见[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)与[A5安全收尾](../verification/REQ-004/A5_VERIFICATION.md)，用户Windows及entry-5408现场结果按A5专项范围保留。A3生产身份、保守失败证据和迁移见[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)；其内部检查不替代Windows部署、完整U2重试、恢复或部分成果交付。
- skill 注册链、链接/引用、版本同步仍待机制探测。
- 原稿与第二轮修订历史保留于 `docs/drafts/architecture-review/`。

## R5 已落地主项目的局部控制路径

R5新增的[recovery_closure](../../workbench/collaboration/recovery_closure.py)已在主项目作为原事务内的来源/取消资格辅助，协议校验仍在protocol，接收/阶段在lifecycle，动作在actions，调度在service；没有第二调度器或迁移。有效答复先保存实际问题来源，当前owner按已冻结用户更新作明确关闭决定，再同事务取消指定pending并保存来源event。所有工作核对完毕后走final_ready→唯一final；最终Agent正文前的系统部分核对同时进入最终材料及工作台消息。系统兜底提供持久成果摘录，不制造新Agent消息或回退。

原启动恢复仅对可核对的未预留final关闭记录增加例外，扫描循环同时处理A4与R5，A4关闭时仍扫描R5。退出/域释放、当前attempt和stop仍由原门禁独立核查。R5产品已按受审版本完成主同步及唯一主集成，见[A5安全收尾](../verification/REQ-004/A5_VERIFICATION.md)；不扩大旧图批准或REQ-004整体验收范围。

## R6/R7 已收口的并行与过程显示

[A6实际并行](../verification/REQ-004/A6_VERIFICATION.md)证明的是Codex/Grok受限只读文本、width2这一个约定范围，未推广到全后端共享写。协作服务初始化时须设置 `AGENT_R6_READONLY_PARALLEL=1` 且 Codex 和 Grok 均通过[版本预检](../../workbench/adapters/chat_runtime.py)，否则在预留前按普通串行规则调度。受限双路启用后，主调度在 width 固定为2、`working`、回答已由owner复核、依赖与邀请有效、预算留足两次任务及后续容量时，选两个不同身份的ready任务，由[reserve_ready_group](../../workbench/collaboration/collaboration_lifecycle.py)同事务预留。两路以线程池执行，各自正常接收后全部收集再回主循环；缺组条件时保守取首项串行。已预留双路后，原生版本/权限检查失败会封口失败，不静默降级为较宽权限。

[parallel_policy](../../workbench/adapters/parallel_policy.py)和[web_backends](../../workbench/adapters/web_backends.py)核实际CLI、配置指纹与命令：Codex使用fresh ephemeral read-only，Grok使用deny-all受限文本；两路完成安全准备后才允许业务启动。Agent锁、Agent＋会话执行域、原身份及停止门禁仍独立生效。

本分支[REQ-011](../requirements/tracking/REQ-011.md)将过程和答复预览分成显式lane：Codex摘要、Grok thought及DSH实时桥推理进入过程，答复候选另显；运行中展开、正式完成后折叠，旧记录在读取边界兼容。两lane只写运行观察，原正式结果、退出与调度条件不变；受控集成与用户正常体验已确认，用户接受T5真实停止未执行、留后续日常观察，本次功能收口；正式commit批准与Git交付另记。

[ManagedProcess](../../workbench/execution/managed_process.py)的真实增量经[AssistantStream](../../workbench/execution/progress_stream.py)筛选已知assistant事件、脱敏和有界处理，存入受保护运行快照；[页面](../../workbench/web/page.py)经HTTP显示任务/run/seq关联预览，可见回执还须原句柄存活核对。预览不接收正式协议，不结算结果、不满足依赖，也不把原始stdout或工具输出完整晒出。owner/final的同事务冻结材料含[execution_summary](../../workbench/collaboration/attempt_identity.py)，区分可信退出、当前域状态、保守时间和可见元数据；缺证保持unknown，不要求用户重复提供已有退出事实。

## R3/U2 当前隔离后继：限定自然拒绝与自动重试

本节描述[安全重试](../drafts/REQ-004_ENGINEERING_DECISIONS.md#安全重试)的当前隔离实现，累计代码/图文非作者审核及有限验证归档已完成，尚待主同步交接；第一组件精确批准见[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)。`web_chat.collaboration_service`仅在`AGENT_R3_SAFE_RETRY=1`时装配自然策略，缺省关闭，不因本文更新而启用主项目。

唯一新增自然正证来自[ExecutionTracker.begin_run](../../workbench/execution/execution_tracking.py)的精确非接纳边界：原attempt／消息已验证，但同host、同Agent/会话的原执行域仍由可核对的活跃run持有，在INSERT本次run、adapter、会话及业务进程之前拒绝。[admission_retry](../../workbench/execution/admission_retry.py)先核Windows固定本地盘、原始绝对目录链无重解析及原生路径读取器；原句柄活跃观察在registry/job/SQL锁外采集，再回原job事务核物理库、原身份、域owner/fence和instance未变并封口。正证只说明本次attempt从未取得业务执行能力，业务文件/外部作用未发生；原消息和框架证据账写入单列，不声称旧owner或整个共享工作区无改动。缺原句柄、远程/重解析路径、retained/orphan域或未知来源均不产生自然正证。

[dispatch](../../workbench/workers/dispatch.py)保留原failed消息与`dispatch_allowed=False`，不伪造run、not_started或confirmed退出。[Service._invoke](../../workbench/collaboration/collaboration_service.py)只让精确引用已持久封口事实的拒绝沿原`accept_result`失败路径结算；其他未释放结果仍停止分派。原task依然failed，后继不被释放。

[NaturalRetryCoordinator.advance](../../workbench/collaboration/retry_coordinator.py)在普通ready耗尽、同批调用收集完毕后核自然机会。当前仍可证活跃的精确原owner可进入等待，等待不是可领取资格；同epoch单调时钟的固定1秒／2秒只规定最早领取时间，不是TTL。扫描仅kick原job；到due且原owner已确认退出、原域按同fence变idle、目录与身份/授权/依赖/停止/预算全部重核通过，才在原事务预留同一逻辑task的attempt2／3，再核一次性派发许可。每次实际预留各耗一额，旧账不退、不回滚，初次之外至多两次；成功结果仍经正常接收后才可使依赖就绪，失败或缺证下游保持不就绪。

安全条件失效或次数耗尽时关闭重试机会并回既有owner/阻断处理；不能将机会关闭写成R5业务`recovery_closed`。跨host epoch不比较旧单调due、不自动续试；真实启动锁内的`recover`将旧机会标记中断，对已领取但未接纳的孤儿按确切原账失败封口并保留预算。已绑定run或退出未知不借此释放／接管执行域，保留失败、已有成果及不确定性，必要时job据实failed，不制造业务关闭或成功交付。

### 安全同步与日常启动的后继检查（隔离实现及代码/文档审核完成）

按[交付取舍](../drafts/REQ-004_ENGINEERING_DECISIONS.md#交付取舍)，基于`326b4ef`另建同版安全同步包与日常入口，保留真实库及旧R6/HTTP包；两个检查点已隔离实现；作者六族包演练、固定短根的真实CIM/普通HTTP检查及私有受控Service本机流程已形成，caf0938代码/工具累计非作者审核已通过；维护文档累计审核已通过；最终生产包按交付报告另核，尚未主部署。原自然类别、重试预算和既有图文审核范围不变，不能沿用414e024/326的批准代替新接口/工具批准。

本阶段已为[web_chat.startup_server](../../web_chat.py)增加私有可选`_startup_check=None`。可信Python回调接收`point`和宿主实际已持的同库`ServiceInstanceLock`：`before_initialize`位于取得服务锁、生成instance之后，绑定socket及任何DB初始化之前；`after_retry_recovery`位于原recover之后，通用pending清理、interrupt_running及扫描器之前。回调按交接契约在局部exclusive迁移屏障内只读核对，退出该屏障后才返回原recover路径；不能递归取得服务锁，或持exclusive屏障再调用内部job→共享迁移→SQL的恢复事务。

pre只对新自然policy、原身份和精确claim链证明无run的有限遗留作只读分类，未知run/退出/域及不相关忙项仍拒绝；真正失败封口仍由原recover执行。post核严格静止与预计的有限账变化，不能再运行bind端口探针，因为此时宿主可能已经绑定端口；这不省略运行/域/账目保护。post拒绝可能发生在合法恢复写入之后，须保存实际结果并停止，不恢复数据库。

None不增加检查调用或改变原启动顺序；没有HTTP参数、用户文本或环境变量可注入回调，也没有回调返回值授予重试或跳过原门禁的通道。

生产包支持根固定为当前用户`Path.home()/Documents/Codex/REQ004_R3_MAIN_SYNC_V1`。共享`sync_core.manifest`先核`fixture_only`为严格布尔，再核生产包根；错根打印actual/required，在target绑定、run创建、CIM/CLI/数据库动作前拒绝，不自动搬包或按任意字符阈值放行。深根曾停在writer子进程CreateProcess、同字节短根实际启动/HTTP成功，这是已验证的支持配置边界，不宣称Windows底层根因已完全证明；标记夹具也不能借旗标访问Main。

本次文档维护只补启动交接文字，现有总图仍表达“组合根→执行/存储/扫描”，两个只读点不是新业务控制节点，图源保持原字节，既有10图的批准不自动扩展到新接口。

## 本次R3主部署与验收后继

[A3安全重试](../verification/REQ-004/A3_VERIFICATION.md)已完成：源码317、同一服务锁的新入口、受限自然重试、一次受控主集成及最终正常启动均已核对。此前正文的“未主部署/待主集成”是317部署前阶段；现行整体结论由[累计验收总表](../verification/REQ-004/ACCEPTANCE_CURRENT.md)维护，A1–A8在既定范围符合；用户已明确验收通过并免补旧命名文档审阅。

本次仅状态/证据文字，不更改行为或现有10图；原R3类别、A4固定期限、R5据实收尾及Codex/Grok只读宽2保持。完整文档版本与冻结运行源码分开归档，当前入口不变，无需为文档重新启停或运行测试。

## 最终验收状态

用户已实际确认按现有证据验收通过，原DSH/Grok命名文档审阅免补，统一阶段已验证。见[当前验收结论](../verification/REQ-004/FINAL_ACCEPTANCE.md)和[当前总表](../verification/REQ-004/ACCEPTANCE_CURRENT.md)。本次只状态归位，行为/接口、既有10图和实际运行源码不变；不以用户免补文档审阅放宽任何产品安全门，也不冒称收到两位命名回执。

## C2隔离增量：固定资料问答

启用资料问答的日常工作台在启动时通过 [startup](../../workbench/documents/startup.py) 获取资料源的本地分支和提交。[超时测试实例](../../tools/timeout_test_environment.py)跳过资料源捕获，不提供资料页面或接口。日常用户进入资料页，[HTTP 入口](../../workbench/web/docs_http.py)核对本机 Host、同源和页面凭证，才由 `web_chat.docs_service` 按工作台身份打开独立目录。首次准备使用[明确清单](../../workbench/documents/curated.py)和不可变 Git 对象。查看更新只比较文件范围和内容。资料问答不走共享聊天路由。

[资料服务](../../workbench/documents/service.py)持有目录锁。归属明确的原格式首次接续时先保留备份。新状态在同一次原子替换中发布活动快照、当前会话、许可和变更序号。更新后新会话从空白开始，旧会话只读，已准入的问题只回写原会话。首次发送须确认，切换资料后重新确认。每轮按问题用途检索，最多 5 轮近期问答及有界摘要帮助理解追问。

生成链为`NativeBackend → Execution → ExecutionTracker / ManagedProcess`，summary与answer各有自己的真实元数据来源事件和token。来源使用`docs:<collection_id>`保留域；普通聊天接口不读取、写入或派发它。执行记录继续使用schema5，无新迁移；元数据事件不保存问题或资料正文。新增可选`Execution.initial_snapshot`只为开始准入时绑定资料来源摘要和purpose，不改变旧调用的默认行为。

0.4 已通过限定范围的功能验收。0.5 在隔离环境完成样例三问。查看来源时，[页面](../../workbench/web/docs_page.py)在该轮快照的原文行内匹配引文，按当轮问题提示关键词。高亮只影响显示，不写入快照或发起模型请求。docs_text_v2 仅允许核对过的程序、内置模型和派生目录。回答与摘要的请求均不提供工具。程序无法识别、目录不匹配或检测到个人全局 AGENTS 指令时，工作台会拒绝生成。早期 14 次真实启动属于 81aedcfe 阶段。累计结果及已知限制见[验收总表](../verification/PROJECT_DOCS_QA_ACCEPTANCE_CURRENT.md)。分层结果见[验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md)、[统一状态](../requirements/tracking/REQ-012.md)，操作见[指南](../guides/PROJECT_DOCS_QA.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-02 04:56:45 +08:00 | REQ-024 | 共享发送 → 分室提交与核对 | 标明页面、受理与成员执行边界，见[形成稿 §8](../drafts/REQ024_SHARED_AVAILABILITY.md) | Codex 按 U1 与 1.1 | 入口总图与实现说明 |
| 2027-01-02 00:20:48 +08:00 | REQ-023／现状主图与读取边界 | 直接执行→两入口共用预览和受理证据 | M4–M6 与形成稿 §15，按源码和场景交叉核对 | Codex 依据用户 M4–M6 | 现状主图与读取边界 |
| 2027-01-01 21:54:29 +08:00 | REQ-022／U6 | 隔离候选→主线源码 | PR #23 合入，保留原版本证据范围 | Codex 依据用户 U6、本机时钟与 GitHub 记录 | 独立桌面架构图与文件通道说明 |
| 2027-01-01 19:56:16 +08:00 | REQ-022／检视返修 | 覆盖验证→目录保护与文件结果解释 | R22-I01、I02、I03，设计 1.0 §11 及对应隔离实测 | 非作者提出，Codex 复核，本机时钟 | 桌面入口图与文件通道说明 |
| 2027-01-01 19:13:24 +08:00 | REQ-022／隔离候选 | 受管文件工具→区分已有文件编辑与读、新建 | [REQ-022 设计 §9](../design/REQ022_FILE_COMMIT_DESIGN.md) | 用户 U3、U4，Codex 同步，本机时钟 | 独立桌面与原入口图及说明 |
| 2027-01-01 14:19:11 +08:00 | REQ-021／架构 | 单消息路径→分开单条、整项确认和应用清理 | [实施记录 §10.2](../drafts/REQ021_STOP_SCOPE.md)、[范围及证据](../verification/REQ021_STOP_SCOPE.md) | Codex 依据 U4，本机时钟 | 架构 |
| 2027-01-01 01:55:42 +08:00 | REQ-020 客户端入口 | 服务汇合图 → 分画用户浏览器及桌面内嵌窗口 | Web 入口和真实图示回归 | Codex 核对，本机时钟 | 独立桌面与原入口的关系 |
| 2027-01-01 01:33:33 +08:00 | REQ-020 源码交付 | 原说明 → 增补独立桌面范围 | 启动、受管分流、安装与执行边界，见[形成记录](../drafts/REQ020_INTEGRATION.md) | 用户要求同步，Codex 依据当前代码及本机时钟整理 | 保留历史适用边界，不声明已部署 |
| 2026-12-21 08:13:51 +08:00 | REQ-019 | 隔离副本 → 本地开发分支 | 跟踪 1.3、本机时钟 | Codex | 仅同步入口说明，图源未变 |
| 2026-12-20 08:12:25 +08:00 | REQ-019／后台及安装 | 首期入口 → 三阶段隔离范围 | 形成稿 §12、设计 §10–11、本机时钟 | Codex 核对 | 不代表正式发布 |
| 2026-12-19 21:53:40 +08:00 | REQ-019／首期返修 | 同步停机、原库核对和当前阶段 | 形成稿 §9、设计 0.5、本机时钟 | Codex 整理 | 限隔离实现 |
| 2026-12-19 21:07:23 +08:00 | REQ-019／桌面切页 | 资料跳转 → 同窗口保留两个页面 | 形成稿 §8、需求和设计 0.4，本机时钟 | Codex 根据实施结果整理 | 仅隔离开发 |
| 2026-12-19 20:44:38 +08:00 | REQ-019／第一阶段 | 补充独立入口、就绪与退出顺序 | 形成稿 §7、首阶段作者自查，本机时钟 | Codex 根据实施结果整理 | 隔离实现，保留 Web 入口 |
| 2026-12-19 13:59:24 +08:00 | REQ-018／备份选项 | 补充本地工作区处理范围 | 需求 0.10、设计 §13.4、形成稿 §22、本机时钟 | Codex | R16，默认仍保留 |
| 2026-12-19 13:52:58 +08:00 | REQ-018／交付入口 | 补充主分支建分支、单条只读查询和独立时钟 | 形成稿 §21、设计 §13、本机时钟 | Codex | 仅本次入口，不改原授权 |
| 2026-12-19 11:50:46 +08:00 | REQ-018／运行和写入 | B1 返修待复审 | 验证 §18、本机时钟 | Codex 据检视 §17 | 仅处理已选范围 |
| 2026-12-19 11:24:36 +08:00 | REQ-018／B1 | 加入关注、隔离修复和人工交付路径 | 设计 §12.1，本机时钟 | Codex | 未启用自动发布或合入 |
| 2026-12-19 10:17:56 +08:00 | REQ-018／分支身份 | 补全检查所读的 Git 信息 | 验证 §14，本机时钟 | Codex | R7 只读，未开放合入 |
| 2026-12-19 10:03:54 +08:00 | REQ-018／R7 | 新增条件检查的入口与依赖 | 需求 0.6、设计 §10.6、本机时钟 | Codex | 仅 R7 实现与 R8 只读查证 |
| 2026-12-18 23:06:19 +08:00 | REQ-018 第二阶段 | 补充用户确认的交付路径 | 独立检视 R18-R3，本机时钟 | Codex 根据非作者意见修订 | 现状图与说明，原有验收范围不变 |
| 2026-12-18 19:08:50 +08:00 | REQ-018／首阶段返修 | 补单次只读调用例外 | [作者验证 §5](../verification/REQ-018_VERIFICATION.md)，本机时钟 | Codex | 既有组件关系不变 |
| 2026-12-18 18:40:11 +08:00 | REQ-018／只读查询 | 设计提案 → 同步首阶段授权、实现和验证范围 | [阶段核验](../verification/REQ-018_VERIFICATION.md)，本机 PowerShell 时钟 | 用户授权，Codex 整理 | 仅首阶段 |
| 2026-12-18 10:53:54 +08:00 | REQ-016／资料问答 | 区分日常实例和禁用资料的超时测试实例 | [独立检视与验收整理依据](../drafts/HARDCODING_INVENTORY.md#独立检视与验收整理依据)，PowerShell 本机时钟 | 非作者建议，Codex 采纳 | 仅 C2 说明，图源未变 |
| 2026-12-18 10:18:59 +08:00 | REQ-016／前三阶段 | 固定三秒 → 区分数据刷新与倒计时显示 | [排查与依据](../drafts/HARDCODING_INVENTORY.md#实施授权与文档同步稿)，PowerShell 本机时钟 | 用户授权，Codex 同步 | 架构说明，原图流程不变 |
| 2026-12-18 09:14:27 +08:00 | REQ-012／来源展示 | 补充浏览器内定位范围 | 设计 §9.10，三问记录 | Codex 整理，本机时钟 | 资料问答页 |
| 2026-12-17 21:00:32 +08:00 | REQ-012／架构 | 0.4 固定配置 → 0.5 惰性准备和授权 | 形成稿 §29 与实际调用路径 | 用户授权，Codex 整理，本机时钟 | 仅资料问答子链 |
| 2026-12-17 19:26:51 +08:00 | REQ-015／本地集成 | 拆分普通文本与共享对话路径 | S11、0.3 与 cc24354 | 用户授权，Codex 核对，本机时钟 | 主图及存储边界 |
| 2026-12-17 18:44:14 +08:00 | REQ-013／并行预检 | 补充组预留前的版本条件和串行路径 | collaboration_service 与 parallel_status | 用户确认范围，Codex 核对 | 调度说明，复用原图条件节点 |
| 2026-12-13 20:37:48 +08:00 | C2／验收依据 | 标明早期验证范围，链接最终签收 | [PR #10](https://github.com/fuhongbing134/CoAgent/pull/10)、REQ-012 | 用户授权交付，Codex 核对 | 仅 C2，原签收范围不变 |
| 2026-12-11 04:33:25 +08:00 | C2／代码批准后阶段接收 | 原保守实现中→待验收，非已验证 | task-execution1.2.3§7.2；81代码正式批准，形成稿§15先记更正 | 负责人核规范，Codex接收归位 | 用户验收／主同步／托管CI待做，主同步／合入未授权未执行；旧历史保留 |
| 2026-12-11 04:30:05 +08:00 | C2／隔离代码批准归位 | 待复核→81aedcfe本地代码正式通过，仍实现中 | 形成稿§15；47文件累计S1–S9、原生N1–N5关闭 | 两名非作者正式结论，负责人审核，Codex归位 | 仅文档delta；待用户验收／主同步／托管CI，后继文档另回读 |
| 2026-12-11 04:10:48 +08:00 | C2／固定权限与有限真实验证 | 原生阻断旧状态→有限验证已有，仍实现中 | 形成稿§14及公开分层验证报告，旧证据按时点保留 | 负责人报告，Codex同步，新候选复核待完成 | 未用户验收／主同步／远端交付；C2托管CI待授权推送运行 |
| 2026-12-11 03:29:53+08:00 | REQ-012／职责与存储边界 | 原协作说明→补隔离资料问答子链与限制 | [形成稿§12](../drafts/C2_PROJECT_DOCS_QA.md#12-隔离实施交接与当前证据)及当前源码；原生生成未通过 | 用户批准隔离开发，Codex整理 | 不改变旧协作验收；仅隔离版，不同步主项目／真实库 |
| 2026-12-10 10:28:27 +08:00 | 统一过程功能收口现状 | 正常体验确认／T5待验收→功能按用户接受范围收口，T5真实停止留后续观察 | [形成记录§3.6](../drafts/UNIFIED_AGENT_PROGRESS.md#36-用户接受后续观察并决定功能收口)及用户明确决定；UTC时钟换算 | 用户决定，Codex归档 | 仅文档；统一状态待固定commit检视，Git获授权但实际未做，不伪称T5通过 |
| 2026-12-10 10:14:21 +08:00 | 真实使用确认 | 待真实体验→A4功能通过，三家正常体验确认，T5停止待验收 | 用户重启反馈、明确未测停止及只读运行元信息；前置形成稿 | 用户反馈，Codex核对 | 仅状态记录，不改源码/数据库，不假称T5或Git交付通过 |
| 2026-12-10 02:01:38 +08:00 | REQ-011／开发检查 | 设计就绪→实现及受控检查完成 | 形成稿实施记录与受控场景，真实账号待确认 | Codex 负责人归位 | 未提交、推送或合入，不宣称真实验收 |
| 2026-12-10 01:37:34 +08:00 | A4配置后继现状 | 仅显式1启用→宿主缺省开启，日志明确实际状态 | [需求](../requirements/A4_DEADLINE_DEFAULT_REQUIREMENTS.md)、[形成记录](../drafts/A4_DEADLINE_DEFAULT_ENABLE.md)及宿主装配；UTC时钟换算 | 用户明确授权；Codex同步 | A4现状说明，图源和仲裁关系不变，旧现场不重跑 |
| 2026-12-07 00:07:09 +08:00 | REQ-005／主部署及Git交付 | 隔离验收时点→主源码46文件及部署记录首次核验归位，准备公开Git分支 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)§8、形成稿§22.1及用户新授权 | 根只读摘要／阶段核对；用户报告成功 | 不新开真实DB、不重跑模型；旧包不覆盖新发布树，main不合入 |
| 2026-12-06 23:15:34 +08:00 | REQ-005／隔离技术收口 | A7已过／A8待审→A1–A8隔离证据齐、未部署 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、形成稿§20.4、580固定非作者批准 | 根实测及交付核对；非作者审阅 | 生产操作另授权，已过现场及模型不重跑；首次主库影响未知保留 |
| 2026-12-06 23:01:35 +08:00 | REQ-005／A7实际结果归位 | 三路缺口→三家真实fresh完成；A8交付待固定审核 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、固定APP388／工具a5及形成稿§20 | 根实测；非作者复核 | 已过项不重跑，主代码未同步；首次主库影响未知保留 |
| 2026-12-06 18:35:32 +08:00 | REQ-005／A7完成判定 | 概括正常finish→明确Codex error流的完整成功terminal条件 | 精确tag emit及形成稿§18.1；受影响固定候选待复核 | 原作者报告图文影响；根维护 | 说明文字变更，组件／Mermaid图源不变，旧未变形式证据复用 |
| 2026-12-06 15:39:07 +08:00 | REQ-005／隔离候选现状同步 | 原schema4及未知保留描述→补schema5和明确新请求管理关闭 | 需求0.2／设计1.1、隔离接线及形成记录§16；本机时钟 | 用户授权隔离开发；单代码作者同步，非作者待审 | 本分支现状图文，不迁移真实库、不部署，不扩大REQ-004历史批准 |
| 2026-12-06 09:30:38 +08:00 | 最终用户验收决定归位 | 待验收→已验证；用户免补旧命名文档审阅 | 用户实际提交的选择原文及原A1–A8/主部署/独立审核证据；本机+08归档时间，非补造用户点击时刻 | 用户明确验收通过并免补；负责人归档，精确文字独立复核后继 | 仅文档状态和最终记录，产品/631/真实DB/服务及测试不变 |
| 2026-12-05 23:51:12 +08:00 | R3主部署及累计验收归位 | 317部署前文档快照→R3实际部署已核，A1–A8技术证据归集完成，指定设计审阅承接单列 | 实际主部署、A1–A8有限分项核对及累计验收结论；本机+08时间 | 用户授权；负责人归集，精确文档独立复核后继 | 仅后继文档及Git版本整理，无产品/DB/现场测试动作 |
| 2026-12-05 18:50:17 +08:00 | R3交付／维护文档批准归位 | 18d4b5b精确维护文档待核→累计非作者通过，最终生产包另核 | 18d4b5b的11份维护文档累计非作者批准；本机+08时间 | 非作者批准；负责人有限归位，最终包独立核对 | 仅隔离文档和包准备，主项目/真实DB/现场未动作 |
| 2026-12-05 18:45:50 +08:00 | R3安全交付／累计代码批准归档 | caf作者冻结→15文件精确累计非作者审核通过，维护文档和生产包另核 | caf0938的15份代码与工具累计非作者批准，固定短根检查通过；本机+08时间 | 用户继续授权；作者交接、非作者批准、负责人同步 | 本准备隔离版；不代表主Apply/Start/集成或整体A3已通过 |
| 2026-12-05 18:18:05 +08:00 | 1.1.8交付后继／隔离作者演练归位 | 准备态→两检查点已实现、六族及固定短根流程证据已形成，累计审核待冻结结论 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、实际接口及作者执行结果；Python本机时钟+08 | 唯一作者实现/演练；负责人通知归位；gap_retry_stop整理，非作者另核 | 只更正文义和支持配置；10图源不变，未Main部署，不扩326批准或原R5/R6/R7验收 |
| 2026-12-05 17:19:27 +08:00 | R3新入口／私有启动检查准备 | 已批准自然链待交接→补真实锁内pre/post只读检查顺序与新包准备边界 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、326已审基线与本阶段交接；Python本机时钟+08 | 用户继续授权；负责人定案；gap_retry_stop文档整理，非作者另核 | 仅新隔离文字；不改图源、主项目、真实库或旧包，不将新增接口记为已批准部署 |
| 2026-12-05 16:49:11 +08:00 | R3正文时态归位 | 旧0.2／待审摘要→0.4／已累计批准，主同步仍待交接 | 非作者最终delta发现遗留单行；本机UTC换算+08 | 非作者指出；负责人修正 | 仅正文时态与本历史，代码与图源未变 |
| 2026-12-05 16:38:27 +08:00 | R3/U2／隔离累计审核归位 | 实现与审核中→414e024产品/测试及e1b2611图文获独立批准，主部署仍待交接 | 独立核对3/3通过及10图语义核对通过；本机+08时间 | 非作者批准；负责人记录，批准归位delta另核 | 仅隔离成果，不开启主重试、不改真实库、不重旧现场 |
| 2026-12-05 16:19:04 +08:00 | R3/U2隔离现状与R6/R7后继 | 旧主链串行及仅受控资格说明→条件双路现状、可信runless拒绝与同epoch重试边界 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、当前源码与已收口R6/R7；Python本机时钟+08 | 用户授权；负责人定案；gap_retry_stop文档整理，非作者后继核对 | 仅隔离图文；不改变主项目、真实库、生产开关或旧图批准，渲染待统一验证 |
| 2026-12-05 01:14:49 +08:00 | 扫描与现状边界勘误 | 总图仍写仅A4启用时扫描→R5独立于A4、A4期限按开关处理 | 用户授权；[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)及已核当前调用关系；本机时钟+08:00 | 用户授权；Codex文档修订 | 仅图文与历史范围，R5收口保持；不改变代码、数据库或既有审批范围 |
| 2026-12-05 00:39:20 +08:00 | R5／主部署收口 | 主同步及一次集成待办→R5实际完成并收口 | R5主同步、22项检查通过、终态页面及独立核对；本机时钟+08:00 | 用户执行；Codex离线核对并记录 | 仅本次R5落地，REQ-004仍实现中，无新增测试 |
| 2026-12-04 20:55:19 +08:00 | R5隔离候选／局部架构 | 原A4基线→追加明确关闭与部分交付路径 | 用户授权，设计形成稿及R5验证记录 | 用户提出；Codex隔离实施，独立审查另记 | 仅隔离副本；未同步主项目，整体R5/A5未验收 |
| 2026-12-03 22:44:29 +08:00 | A4／固定截止及schema4现状 | 旧A3现状→补A4持久期限、扫描仲裁与显示边界 | 累计生产接线和[A4固定截止](../verification/REQ-004/A4_VERIFICATION.md)；执行环境时钟换算+08:00 | 用户授权，Codex整理 | 现状图、职责与schema4说明；形式及语义审核分别记录 |
| 2026-12-01 21:07:45 +08:00 | REQ-004／A3启动前证据 | 身份基础→补受保护adapter边界、有限受控证据及资格快照 | A3形成稿P1–P7和当前生产接线；Python执行环境时钟 | 用户授权；ChatGPT同步，作者与独立预审提供依据 | 当前职责说明；正式验证及审核按本次记录，完整A3仍开放 |
| 2026-12-01 11:34:03 +08:00 | REQ-004／A3生产身份基础 | 原调用／结算时序→K冻结材料、消息与run绑定、原task原子结算及历史语义fence | 尝试身份、消息与run绑定及原task结算设计与当时生产接线 | 用户授权；ChatGPT同步 | 当前图文；历史三端及A5批准范围不扩大 |
| 2026-11-30 22:21:18 +08:00 | REQ-004／A5 首次启动仲裁 | 仅内存取消说明→补持久来源与同主机共同仲裁 | A5 实施前设计和本轮生产接线；运行与独立检视按 A5 记录 | 用户授权；ChatGPT 同步 | 当前图文与来源；历史检视不覆盖本次新增内容 |
