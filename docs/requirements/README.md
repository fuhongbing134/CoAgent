# requirements 文档索引

REQ-004 1.7已验证并由用户验收通过；当前范围见[验收总表](../verification/REQ-004/ACCEPTANCE_CURRENT.md)。旧形成稿按其时点阅读，不是当前执行指令。

| 文档或入口 | 说明 |
|---|---|
| [A4_DEADLINE_DEFAULT_REQUIREMENTS.md](A4_DEADLINE_DEFAULT_REQUIREMENTS.md) | REQ-004配置后继1.0；默认180秒功能验收通过，Git交付另列 |
| [C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md](C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md) | REQ-008需求1.2，原R1–R7／A1–A8不变，既定技术范围已验证 |
| [COLLABORATION_ROUTING_REQUIREMENTS.md](COLLABORATION_ROUTING_REQUIREMENTS.md) | REQ-004 1.7需求与验收判据 |
| [CONCURRENCY_LOAD_TEST_REQUIREMENTS.md](CONCURRENCY_LOAD_TEST_REQUIREMENTS.md) | 专题需求与范围 |
| [DEEPSEEK_PROGRESS_OUTPUT_REQUIREMENTS.md](DEEPSEEK_PROGRESS_OUTPUT_REQUIREMENTS.md) | REQ-010 1.0 已验证；功能验收、用户显示确认及 C1 正式检视通过，最终交付复核与 Git 结果见 PR #7 |
| [DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md](DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md) | 专题需求与范围 |
| [EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md](EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md) | REQ-005需求0.2已批准：新请求触发单目标异常关闭并继续；A1–A8隔离验证通过，交付工具已批准，主源码V2已同步，首次核验记录完成 |
| [GROK_WORKSPACE_WRITE_REQUIREMENTS.md](GROK_WORKSPACE_WRITE_REQUIREMENTS.md) | 正式需求0.5；D1已实现，隔离P1及工作台三项验收通过；统一状态与未验证边界见[追踪0.5](tracking/GROK_WORKSPACE_WRITE.md) |
| [PROCESS_STAGE_GATE_REQUIREMENTS.md](PROCESS_STAGE_GATE_REQUIREMENTS.md) | 流程阶段门与交付物正式落地需求 0.3 已三方同版确认并转正 |
| [REQUIREMENTS_ANALYSIS_TEMPLATE.md](REQUIREMENTS_ANALYSIS_TEMPLATE.md) | 可复用文档模板 |
| [SOURCE_LAYOUT_REQUIREMENTS.md](SOURCE_LAYOUT_REQUIREMENTS.md) | 专题需求与范围 |
| [tracking/README.md](tracking/README.md) | 分区入口 |
| [UNIFIED_AGENT_PROGRESS_REQUIREMENTS.md](UNIFIED_AGENT_PROGRESS_REQUIREMENTS.md) | REQ-011需求1.1；用户接受功能收口，T5真实停止未执行、转后续观察 |
| [WORKBENCH_MESSAGE_INCREMENTAL_RENDERING_REQUIREMENTS.md](WORKBENCH_MESSAGE_INCREMENTAL_RENDERING_REQUIREMENTS.md) | REQ-006 需求 1.1，独立检视及修订复查通过，文档交付定稿 |
| [WORKBENCH_RICH_REPLY_REQUIREMENTS.md](WORKBENCH_RICH_REPLY_REQUIREMENTS.md) | REQ-009 1.0 约定桌面范围已验证；首次候选正式批准，最后元数据复核及实际 Git 交付见 PR #6/统一状态 |

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-13 19:25:57+08:00 | Grok验收入口收尾 | 旧摘要→三项通过及保留边界 | 主题讨论§14，Python本机时钟 | Codex依用户整理授权 | 仅本主题摘要；不推进整体状态 |
| 2026-12-12 19:01:58 +08:00 | Grok文档返修入口 | 更新本目录对象摘要，待独立复查 | 6014/6015；Python本机时钟 | Codex | 本目录主题条目，未实施 |
| 2026-12-12 18:47:49+08:00 | Grok修订 | 同步入口版本 | 用户授权 | Codex | 需求0.4、设计/讨论0.2待检视 |
| 2026-12-11 02:18:26 +08:00 | Grok 工作区内置写入需求／转正 | 无→登记正式需求 0.3 | Codex 5992、DeepSeek Harness 5993、Grok 5994 逐项同意，无阻断异议；转正自草稿基线 [GROK_WORKSPACE_WRITE_REQUIREMENTS.md](../drafts/GROK_WORKSPACE_WRITE_REQUIREMENTS.md)；本机时钟 | 三方一致，DeepSeek Harness 转正 | 需求目录索引及变更历史；产品验收 P1 未执行 |
| 2026-12-11 00:03:48 +08:00 | REQ-008／托管Windows CI收口 | 待检视／待验收→已验证（A1–A8技术范围） | 修复bbd5f31获非作者批准，run48585333403成功且产物独立核验；形成稿§15 | 用户明确授权修复推送，非作者核验，Codex归档 | 仅本地文档收口；远端代码bbd5f31，未合main、未动主项目或真实库，REQ-007暂停 |
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:49:43 +08:00 | C1／作者隔离实现与本地结果 | 实现中→待检视 | 固定16方法、18新契约、10拒绝探针及真实Chrome静态检查通过；形成稿§13 | Codex作者检查，非作者批准待执行 | 无产品运行层改动、真实库或远端操作；A5未执行，REQ-007暂缓 |
| 2026-12-10 12:36:08 +08:00 | REQ-008／隔离实施接收 | 文档已审定→设计就绪并开始实现 | 用户接收上一交接的隔离准备后实施；形成稿§13及工具／真实嵌套Job前提 | 用户继续指示；Codex接收实施 | 原C1范围不变，主项目／真实库／远端未动，REQ-007暂缓 |
| 2026-12-10 12:18:52 +08:00 | REQ-008／正式文档入口合并 | 隔离稿已获用户认可→本地开发分支正式文档1.0 | 用户确认文档无问题并授权先同步新本地分支；形成稿§12；UTC时钟换算 | 用户确认，Codex整理交付 | 仅9份文档；不编码、不触库、不提交推送；REQ-007暂缓，实施授权另记 |
| 2026-12-10 10:28:27 +08:00 | 功能收口入口同步 | 正常体验确认／T5待验收→功能按用户接受范围收口，T5真实停止留后续观察 | [形成记录§3.6](../drafts/UNIFIED_AGENT_PROGRESS.md#36-用户接受后续观察并决定功能收口)及用户明确决定；UTC时钟换算 | 用户决定，Codex归档 | 仅文档；统一状态待固定commit检视，Git获授权但实际未做，不伪称T5通过 |
| 2026-12-10 10:14:21 +08:00 | 真实使用确认 | 待真实体验→A4功能通过，三家正常体验确认，T5停止待验收 | 用户重启反馈、明确未测停止及只读运行元信息；前置形成稿 | 用户反馈，Codex核对 | 仅状态记录，不改源码/数据库，不假称T5或Git交付通过 |
| 2026-12-10 02:01:38 +08:00 | REQ-011／开发检查 | 设计就绪→实现及受控检查完成 | 形成稿实施记录与受控场景，真实账号待确认 | Codex 负责人归位 | 未提交、推送或合入，不宣称真实验收 |
| 2026-12-10 00:38:48 +08:00 | 流程阶段门需求／转正 | 无→登记正式需求 0.3 | Codex 5911、Grok 5912 逐项同意 PR-1~PR-4；转正自草稿基线 [PROCESS_STAGE_GATE_REQUIREMENTS.md](../drafts/PROCESS_STAGE_GATE_REQUIREMENTS.md)；本机时钟 | 三方一致，DeepSeek Harness 转正 | 需求目录索引及变更历史；规范正文实现待后续 |
| 2026-12-09 11:44:58 +08:00 | REQ-010／C1 正式检视及交付登记 | 待检视且功能已通过→已验证，Git 交付准备 | C1 正式非作者批准、既有 A1–A6 与用户使用确认；UTC 时钟换算 +08:00 | 非作者检视，Codex 同步 | C1 已提交推送；本次仅文档结果更新，最终版本复核及实际合入以 PR #7 记录为准 |
| 2026-12-09 11:35:25 +08:00 | REQ-010／用户使用确认及功能收口 | 真实体验待确认→功能验收通过，主状态待检视 | 用户重启后显示确认、既有 A1–A6；UTC 时钟换算 +08:00 | 用户使用确认，Codex 核对记录 | 停止扩测；提交版本正式检视及 Git 交付未做 |
| 2026-12-09 02:52:02 +08:00 | REQ-010／工作区预审归位 | 作者检查完成→工作区预审通过，主状态待检视 | [统一状态](tracking/REQ-010.md)、负责人转交非作者无阻断结论 | 负责人及非作者报告，Codex 整理 | 正式提交检视与真实账号体验确认未做，未提交／推送／合入 |
| 2026-12-09 02:34:13 +08:00 | REQ-010／实现接续 | 设计材料待接收→设计接收，实现中 | [统一状态](tracking/REQ-010.md)、负责人接收设计 1.0 | 负责人确认，Codex 整理 | 目标与验收不变，实际结果尚待归位 |
| 2026-12-09 02:29:25 +08:00 | REQ-010／设计接续 | 需求待交接→负责人接收，设计材料形成 | [统一状态](tracking/REQ-010.md)、形成稿及负责人交接 | 负责人确认，Codex 整理 | 明确逐完整事件清洗和截断事实，不改变公开过程目标 |
| 2026-12-09 02:23:32 +08:00 | REQ-010／需求基线入口 | 无→登记局部过程观察需求及有限验收 | [正式需求](DEEPSEEK_PROGRESS_OUTPUT_REQUIREMENTS.md)与[形成稿](../drafts/DEEPSEEK_PROGRESS_OUTPUT.md)，工具 UTC 时间换算 +08:00 | 用户授权，Codex 整理 | 需求阶段待负责人接收，不提前标设计或实现完成 |
| 2026-12-09 02:10:26 +08:00 | REQ-009／已验证入口 | 功能收口待检视→约定桌面范围已验证 | [统一状态](tracking/REQ-009.md)及[PR #6](https://github.com/fuhongbing134/CoAgent/pull/6) | 非作者批准，Codex 整理 | 不扩大未验证项；版本复核和实际合入按 PR/Git 核验 |
| 2026-12-09 01:51:18 +08:00 | REQ-009／交付授权入口 | 交付另记→用户已授权，实际动作待执行 | [统一状态](tracking/REQ-009.md)及本轮用户要求；PowerShell 本机时钟 | 用户授权，Codex 整理 | 不改功能收口范围，不提前标正式批准或发布 |
| 2026-12-09 01:44:42 +08:00 | REQ-009／功能收口入口 | 用户效果待反馈→约定桌面功能验收收口 | [统一状态](tracking/REQ-009.md)、本轮用户反馈及证据核对 | 用户反馈，Codex 整理 | 同步功能验收事实，Git 交付仍独立待完成 |
| 2026-12-09 01:37:25 +08:00 | REQ-009／本地检查入口 | 作者结果待核→本地检查通过，累计候选待检视 | [统一状态](tracking/REQ-009.md)、负责人执行交接；PowerShell 本机时钟 | Codex 整理 | 仅事实与阶段，正式范围及整体未验收边界保留 |
| 2026-12-09 01:33:59 +08:00 | REQ-009／正式需求入口 | 无→登记既有确认范围及有限修复判据 | [正式需求1.0](WORKBENCH_RICH_REPLY_REQUIREMENTS.md)与[形成稿](../drafts/WORKBENCH_RICH_REPLY_REQUIREMENTS.md)；PowerShell 本机时钟 | 用户授权，Codex 整理 | 仅归位与范围导航，产品整体未验收 |
| 2026-12-07 12:45:13 +08:00 | entry-5658／1.1交付收口 | 修订待复查→文档检视通过、交付定稿 | 两份复查回执；本机时钟；形成稿收口记录 | 两位独立确认，负责人接受，Codex同步 | 状态与历史标签；产品仍设计中 |
| 2026-12-07 12:38:02 +08:00 | entry-5658／1.1修订 | 首次检视→修订待独立复查 | 两份检视回执；本机时钟；形成稿修订记录 | 两位提出，Codex 接受并修订 | 索引排序及修订状态 |
| 2026-12-07 12:26:04 +08:00 | REQ-006／文档归位 | 无→登记入口 | entry-5658 用户授权；本机时钟 | Codex 整理 | 需求目录 |
| 2026-12-07 00:07:09 +08:00 | REQ-005／主部署及Git交付 | 隔离验收时点→主源码46文件及部署记录首次核验归位，准备公开Git分支 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)§8、形成稿§22.1及用户新授权 | 根只读摘要／阶段核对；用户报告成功 | 不新开真实DB、不重跑模型；旧包不覆盖新发布树，main不合入 |
| 2026-12-06 23:15:34 +08:00 | REQ-005／隔离技术收口 | A7已过／A8待审→A1–A8隔离证据齐、未部署 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、形成稿§20.4、580固定非作者批准 | 根实测及交付核对；非作者审阅 | 生产操作另授权，已过现场及模型不重跑；首次主库影响未知保留 |
| 2026-12-06 23:01:35 +08:00 | REQ-005／A7实际结果归位 | 三路缺口→三家真实fresh完成；A8交付待固定审核 | [验收记录](../verification/REQ-005_ACCEPTANCE.md)、固定APP388／工具a5及形成稿§20 | 根实测；非作者复核 | 已过项不重跑，主代码未同步；首次主库影响未知保留 |
| 2026-12-06 16:06:48 +08:00 | REQ-005／隔离阶段入口 | 批准后开发交接→隔离实现及非作者代码复审完成，待验收 | [需求0.2](EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md)及形成记录§16.3 | 非作者结论；Codex归位 | 不改需求及A1–A8；生产代码／真实库／远端不动 |
| 2026-12-06 14:31:52 +08:00 | REQ-005／批准及文档同步 | 待审阅→用户批准，先同步主项目文档再隔离开发 | 用户S7及形成记录§15；现行需求0.2／设计1.1 | 用户批准；Codex归位 | 本次仅文档同步，真实库／生产代码／远端不动 |
| 2026-12-06 14:14:34 +08:00 | REQ-005／0.2轻量需求入口 | 0.1默认保留与独立风险确认→0.2新请求触发关闭并继续；同步当前摘要 | 用户确认轻量方案；[需求0.2](EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md)S6／U5及[前置草稿§14](../drafts/EXECUTION_OCCUPANCY_RECOVERY.md#14-用户确认轻量处置及拟改基线)；本机时钟 | 用户决定方向；Codex同步入口 | 需求及验收编号保留、语义更新；仍设计中待审，无开发测试或真实处置，不改REQ-004 |
| 2026-12-06 12:11:21 +08:00 | REQ-005／需求交接入口 | 无→新增在线遗留占用处理需求0.1 | [需求正文](EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md)、用户约束与有限验收 | 用户提出目标；Codex整理 | 仅需求与设计交接，不改变REQ-004验收 |
| 2026-12-06 10:28:57 +08:00 | 交付导航 | 阶段摘要→按当前交付对象排序的入口 | 用户授权；验收结论及本次交付形成记录 | 用户决定；Codex整理 | 仅导航与状态，不新增产品运行 |
| 2026-12-05 13:53:53 +08:00 | R6/R7／主部署收口 | 原交付时快照→现行约定范围已验证，历史按原时点保留 | 主现场34.149202秒/2路/自动5调用、HTTP实际部署及[REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)；本机时钟 | 用户授权；Codex整理 | 文档与版本衔接，REQ整体/R3仍开放，无新增现场 |
| 2026-12-05 01:15:24 +08:00 | REQ-004／1.7现行索引 | 旧阶段口径→按现行1.7及实际部署范围修订 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、正式1.7及状态记录；本机时钟+08:00 | 用户授权；Codex文档修订 | 当前索引，旧1.3–1.6事件历史保留 |
| 2026-11-27 21:09:36 +08:00 | entry-4986／授权截止端点 | REQ-004 1.4→1.5 | 用户更新 d17779af；本机时钟 | 用户裁决，Codex 记录 | U1/A4 到期收尾及设计引用 |
| 2026-11-27 19:00:03 +08:00 | entry-4920／用户确认无回退 | REQ-004 1.3→1.4 | 用户原文与[讨论稿](../drafts/COLLABORATION_ROUTING_DESIGN_DISCUSSION.md) §4.31 | 用户决定，Codex 记录 | 更新 U2/R3/A3，关闭回退相关待决项 |
| 2026-11-27 18:54:56 +08:00 | entry-4913／统一授权等待 | REQ-004 1.2→1.3 | 用户原文「统一三分钟吧」及[讨论稿](../drafts/COLLABORATION_ROUTING_DESIGN_DISCUSSION.md) §4.30 | 用户决定，Codex 记录 | U1/R4/A4 统一三分钟，无单任务例外，产品待验 |
| 2026-11-25 22:19:18 +08:00 | entry-4750／预算修订 | REQ-004 1.1→1.2、设计草稿 0.2→0.3 | entry-4733 用户更正；本机时钟为落盘时间 | 用户决定；Codex 记录 | 每次重试计入本轮调用预算；期限覆盖及回退权限仍待决定，产品验收待验证 |
| 2026-11-25 21:27:51 +08:00 | 1.5／entry-4727 | REQ-004 1.0→1.1；同步需求入口摘要 | 用户原文及[正式需求](COLLABORATION_ROUTING_REQUIREMENTS.md)；前置记录见[形成草稿](../drafts/COLLABORATION_ROUTING_REQUIREMENTS.md) entry-4727 | 用户决定；Codex 记录 | 同步 U1/U2 已决定项及未决边界 |
| 2026-11-25 20:18:13 +08:00 | entry-4687／状态追踪入口 | 无→新增 `tracking/` 导航 | 用户授权；[讨论草稿](../drafts/DESIGN_TO_IMPLEMENTATION_PROCESS_DISCUSSION.md)§10；PowerShell本机时钟 | 用户授权；Codex实施 | 仅添加独立状态追踪入口；未推断或预填现有需求状态 |
| 2026-11-25 08:06:14+08:00 | 1.4／entry-4620 | 新增正式需求 REQ-004 | 用户决定及[正式需求](COLLABORATION_ROUTING_REQUIREMENTS.md)，本机时钟 | 用户授权，Codex 执行 | 需求索引 |
| 2026-11-24 19:28:26 +08:00 | REQ-003／收尾状态同步 | 待实施验收→主要验收已完成 | [正式验收报告](../verification/DLL_MXC_IMPROVEMENTS_VERIFICATION.md)。本机时钟 | 用户确认收尾，Codex 整理 | 需求索引 |
| 2026-11-23 08:08:00 +08:00 | 1.3／entry-4358 | 新增正式需求 REQ-003 | 三方交叉检视一致，用户确认正式落地；本机时钟 | 用户确认；DeepSeek Harness 转正 | 需求索引 |
| 2026-11-19 23:58:56 +08:00 | 1.2／entry-3689 | 新增正式需求 REQ-002 | 两位审阅者同版通过，见正式稿 §8 | Codex 归档 | 需求索引 |
| 2026-11-17 11:48:37 +08:00 | entry-3475／结构整理 | 原摘要→同步分析1.1及形成记录 | 用户要求；关联草稿§17；Python本机时钟 | 用户；Codex | 仅文档导航，未测试 |
| 2026-11-17 11:30:55 +08:00 | entry-3471／1.0 | 无→正式需求分析目录 | 用户要求；关联草稿§16；Python本机时钟 | 用户授权；Codex整理 | 新目录及首份正式分析，未启动实施 |
