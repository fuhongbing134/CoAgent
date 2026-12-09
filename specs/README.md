# specs/ — 规范文档目录

> 本目录存放项目的行为规范（spec）。规范只约束「应当怎样做」，不记录「待实现功能」（待实现见 [../docs/BACKLOG.md](../docs/BACKLOG.md)）。

## 使用流程（每次任务开始前）

1. **负责人（owner）** 在任务开始（entry）时读本索引，按「适用场景」判定每条规范归属三清单：
   - `must_follow`：本次必须遵从（记录 id、version、适用理由）。
   - `not_applicable`：本次不适用（记录排除理由，可按类别合并）。
   - `uncertain`：无法判断（记录疑点、受影响步骤、下一步查证动作）。
2. 只读 `must_follow` 的正文，不必遍历全部正文。
3. 把三清单写进每个任务的 `instruction` 传递给协作者（含 id、version、路径、关键条款、待澄清项）。
4. **场景变化**（任务拆分、用户改需求、进入新阶段）时重新判定；协作者发现遗漏也必须提出。
5. **交付**：协作者给出关键条款对应的结果/证据；负责人逐项检查，最终披露未满足项与保留异议。

## 判定规则

- 「不适用」不等于负责人有权豁免：须依据规范的 `applies_to`/`not_applies_to` 并记录理由；用户明确要求使用的规范不能排除。
- 无法判断时：先读该规范适用条款；仍不清楚则标记具体疑点。影响下一步正确性或不可逆操作时，先解决再执行；不依赖该疑点的工作继续。
- 规范冲突时，不能用自填的 `priority` 数字压过其他指令，应回到负责人/用户裁决。

## 索引

下列已生效规范按适用场景判定执行。

| id | 名称 | 路径 | 适用场景（摘要） | 不适用 | 状态 | 版本 |
|---|---|---|---|---|---|---|
| agent-discussion-spec | Agent 讨论约束规范 | [AGENT_DISCUSSION_SPEC.md](AGENT_DISCUSSION_SPEC.md) | 多 Agent 协作中交换、质疑或协调观点，以及与用户交互处理歧义或分歧时，约束讨论参与者的独立判断、逐点回应、证据与异议记录，以及负责人的僵持裁决衔接、调用预算管理和交付审核，直至讨论因证据充分达成一致、条件被明确接受、用户裁决或无法继续取得证据而结束并交接。单 Agent 独立执行且无协作讨论的任务不适用；本规范不代替技术决策内容留痕或代码独立审核。 | 单 Agent 独立执行、无协作讨论的任务 | final | 1.3.1 |
| code-review-spec | 代码检视与合入规范 | [CODE_REVIEW_SPEC.md](CODE_REVIEW_SPEC.md) | 开展代码变更的非作者检视、返修复查、批准及合入时，约束检视者独立核对用户期望、实现与验证证据、分支必要性、累计全量改动及回归影响，并约束合入执行者确认实际版本有效批准及合入门槛。作者编码与自查由代码编写规范负责；纯讨论或无代码变更任务不适用，审核批准不代替合入操作授权。 | 纯讨论／无代码变更的场景 | final | 2.0.0 |
| code-writing-spec | 代码编写规范 | [CODE_WRITING_SPEC.md](CODE_WRITING_SPEC.md) | 开展代码编写、代码缺陷修复、作者自查及返修时，约束作者核对有效需求与适用设计、在契约边界校验并避免内部重复校验、判断分支必要性、完成实现与相应验证，提交与具体版本绑定的改动及图文影响证据，直至形成可交接独立检视的审核单元。纯讨论或无代码变更任务不适用；作者自查不代替非作者批准，独立检视及合入门槛由代码检视规范负责。 | 纯讨论／无代码变更的场景 | final | 1.0.2 |
| design-decision-record-spec | 设计决策留痕规范 | [DESIGN_DECISION_RECORD_SPEC.md](DESIGN_DECISION_RECORD_SPEC.md) | 单 Agent 或多 Agent 进行需要保留背景与取舍理由的方案或技术决策设计、评估及修订时，约束负责人和参与者核对有效需求基线，并在设计文档中记录候选与选定方案、依据、异议及变更历史，在进入相关实现前留下决策记录，实施与验证后更新实际结果及缺口。无设计取舍的简单修改可简化设计记录，省略独立设计文档须遵循任务执行通用规范的明确豁免规则。纯问答或不改行为／接口／决策理由的文字修正不适用；需求基线首次建立和协作讨论过程分别由相应规范负责。 | 纯问答、不改行为/接口/决策理由的文字修正 | final | 1.5.7 |
| document-management-spec | 文档管理规范 | [DOCUMENT_MANAGEMENT_SPEC.md](DOCUMENT_MANAGEMENT_SPEC.md) | 新增、更新、调整状态或路径、拆分、合并及删除项目主动维护且供持续使用或决策参考的文档时，约束维护者按用途归位并同步入口索引，区分讨论、计划、实现与验证依据，保留必要历史、引用及后继关系，并按改动影响完成检查和交付；需求分析（实质需求，非纯寒暄）、需求设计（方案／技术决策设计）、复盘（对实际事件、故障或调查的实质复盘）三类行为必须落草稿文档，随意闲聊、纯寒暄、无实质工作的问答无需落稿。适用对象包括规范、设计、草稿、入口说明、索引、计划、验收结论及需求状态记录；需求状态记录的归位/索引由本规范规定，状态含义及推进由任务执行规范规定；纯阅读、依赖库、自动生成物、会话与数据库运行态、临时探测产物的日常管理以及一般一次性原始日志不适用。一次性材料被持续引用时，须保护结论及必要证据的引用和历史完整性，原始证据可豁免状态表。 | 纯阅读、依赖库、自动生成物、会话与数据库运行态、临时探测产物的日常管理，以及一般的一次性原始日志 | final | 1.7.2 |
| requirements-analysis-spec | 需求理解与澄清规范 | [REQUIREMENTS_ANALYSIS_SPEC.md](REQUIREMENTS_ANALYSIS_SPEC.md) | 用户提出实质需求、改变目标／场景／范围／验收或发现理解冲突时，由负责人在依赖设计或实施前建立或更新有来源的需求理解基线，澄清目的、范围、约束及按任务深度所需的成功判据和未知，直至足以交接下一步已授权工作。无设计实施和文档修改中的需求理解同样适用；不负责技术方案选定、代码检视、执行能力查证流程或文档生命周期管理。 | 纯寒暄、无实质工作且无重要歧义的术语／事实问答；仅消费未变的有效基线进行方案取舍、执行能力查证或代码检视时，不重复建立基线，但仍保留下游核对及变化返回义务 | final | 1.2.6 |
| task-execution-spec | 任务执行通用规范 | [TASK_EXECUTION_SPEC.md](TASK_EXECUTION_SPEC.md) | 单 Agent 或多 Agent 推进实质任务时，约束跨阶段前提、交接证据、统一需求状态、回退复核及验证停止判断；需求基线、设计决策、作者自查、独立检视/合入、文档归位各由对应专项规范规定，本规范只编排阶段衔接，不复述专项义务。纯寒暄、简单收悉及无实质工作的确认不适用。 | 纯寒暄、简单收悉及无实质工作的确认 | final | 1.2.3 |

七份规范条目的适用摘要逐字复用各自正文description；描述或摘要变更须在同一次文档变更内同步并核对一致。按具体职责和阶段判定，多规范衔接不等于职责场景无法区分。

## 变更历史

历史排序说明：已知事件时间按近到远；旧时间精度保留，版本或阶段关系仅用于定位，不推断秒数。未确认先后的旧记录保持原相对顺序；本次补录/整理时间不作为旧事件时间。

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-10 00:41:48+08:00 | entry-5887／流程阶段门 | 五份规范正文及索引同步 | [正式设计 0.3](../docs/design/PROCESS_STAGE_GATE_DESIGN.md) 与用户授权，本机时钟 | 用户授权，Codex 实施 | 文档转正、分析设计豁免、真实环境验证和单元测试交付 |
| 2026-12-08 01:05:29 +08:00 | entry-5724／交付与验证口径 | document-management 1.7.0→1.7.1，task-execution 1.2.1→1.2.2 | 用户授权按[讨论草稿](../docs/drafts/REPOSITORY_DELIVERY_RULES_DISCUSSION.md)落地共识部分；本机时钟 | 用户授权；DeepSeek Harness 实施 | §5 版本交付披露与 §7.2 验证范围；description 逐字不变 |
| 2026-12-06 10:26:53 +08:00 | 文档规范／1.7.0索引 | 归档及交付规则→版本索引同步；职责摘要不变 | 用户授权交付整理；[形成记录](../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md)；实际记录时间 | 用户决定；Codex整理 | 工程交付与引用，既有功能判据不变 |
| 2026-11-28 00:43:23 +08:00 | entry-5180／§4.1 回指 | design 1.5.5→1.5.6 | 用户授权；Codex、Grok 一致主张 §4.1 验证/未决记录位置回指 §4 第 7–9 项；PowerShell 本机时钟 | 用户授权；DeepSeek Harness 实施 | design-decision-record-spec 版本；description 不变 |
| 2026-11-28 00:37:14 +08:00 | entry-5171／枚举压缩 | design 1.5.4→1.5.5 | DeepSeek Harness、Codex、Grok 三方一致：§4 开篇合并、§4.2 第5步回指 §4.1；PowerShell 本机时钟 | 用户要求；DeepSeek Harness 综合实施 | design-decision-record-spec 版本；description 不变 |
| 2026-11-28 00:24:37 +08:00 | entry-5149／结构整理 | requirements 1.2.4→1.2.5，design 1.5.3→1.5.4 | DeepSeek Harness、Codex、Grok 三方一致认定阅读导航与授权对齐；PowerShell 本机时钟 | 用户要求；DeepSeek Harness 综合实施 | 两条正文版本及索引；description 不变 |
| 2026-11-28 00:08:13 +08:00 | entry-5149／冗余删除 | design 1.5.2→1.5.3 | DeepSeek Harness、Codex、Grok 三方一致认定三处句级冗余并删除；PowerShell 本机时钟 | 用户要求；DeepSeek Harness 综合实施 | design-decision-record-spec 版本；description 不变 |
| 2026-11-27 23:48:21 +08:00 | entry-5143／模板引用 | requirements 1.2.3→1.2.4，design 1.5.1→1.5.2 | [形成记录](../docs/drafts/REQUIREMENTS_AND_DESIGN_TEMPLATES_DISCUSSION.md) | 用户要求，Codex 同步，PowerShell 本机时钟 | 两条正文版本与索引同步 |
| 2026-11-25 20:34:34 +08:00 | entry-4687／独立审计综合返修 | task-execution 1.2.0→1.2.1；requirements 1.2.2→1.2.3；document-management 1.6.0→1.6.1 | DeepSeek Harness、Grok独立全量审计及逐点综合；[讨论草稿](../docs/drafts/DESIGN_TO_IMPLEMENTATION_PROCESS_DISCUSSION.md)§12；系统UTC时钟换算为 +08:00 | Codex综合；用户原授权范围内修正 | 明确需求交接条件与状态推进边界、六阶段与八态/责任映射、验收职责边界及tracking文档归位；索引摘要同步；真实案例效果仍待验证 |
| 2026-11-25 20:18:13 +08:00 | entry-4687／职责单一来源与需求阶段导航 | task-execution 1.1.1→1.2.0；requirements 1.2.1→1.2.2；design 1.5.0→1.5.1 | 用户授权；[讨论草稿](../docs/drafts/DESIGN_TO_IMPLEMENTATION_PROCESS_DISCUSSION.md)§10；PowerShell本机时钟 | 用户授权；Codex实施 | 新增阶段导航/状态框架；同步三个元数据版本和task description摘要；tracking入口/模板见需求索引；独立全量审计待进行 |
| 2026-11-25 18:40:00 +08:00 | entry-4631／规范索引 | 1.4.1→1.5.0 | [正式规范](DESIGN_DECISION_RECORD_SPEC.md)§4.2；PowerShell本机时钟 | 用户授权；Codex同步 | 仅 design-decision-record-spec 版本；description逐字不变 |
| 2026-11-24 23:57:56 +08:00 | entry-4581／需求规范 | 1.2.0→1.2.1 | [讨论草稿](../docs/drafts/REQUIREMENTS_STAGE_SPEC_DISCUSSION.md) §30，本机时钟 | Codex | 同步版本及复核范围 |
| 2026-11-24 23:43:43 +08:00 | entry-4569／需求六步 | 需求1.1.1→1.2.0 | 用户要求；[形成记录](../docs/drafts/REQUIREMENTS_STAGE_SPEC_DISCUSSION.md)§29；Python本机时钟 | 三方初评；Codex实施 | 需求规范版本；description摘要不变，最终文本独立复核与行为效果待验 |
| 2026-11-23 00:05:10 +08:00 | entry-4320／规范澄清落地 | 三版本号及 document-management-spec 摘要→更新 | 用户确认一致稿0.2；[澄清草稿](../docs/drafts/SPEC_MANDATORY_DOC_ACTIVITIES_CLARIFICATION.md)；本机时钟 | 用户确认；DeepSeek Harness实施 | 索引摘要及 document-management/requirements/design 三版本号 |
| 2026-11-20 11:21:44 +08:00 | entry-3821／待办入口同步 | 原导航→归位后导航 | 用户批准，目录重组草稿 §17。本机时钟 | Codex 实施 | 路径及状态摘要 |
| 2026-11-17 13:25:34 +08:00 | entry-3511／1.4.0 | 抽象方案描述→按风险裁剪的工程维度提示及一致性核对 | 用户授权；[形成记录](../docs/drafts/DESIGN_ENGINEERING_COMPLETENESS_DISCUSSION.md)§8；Python本机时钟 | Codex综合；DeepSeek DS-S及Grok G-S意见 | 设计规范§4.1及§7；候选已讨论，综合版待独立复核，效果未验证 |
| 2026-11-16 12:56:49 +08:00 | entry-3353／文档清理与正式化 | 旧表述→删除指定提及并关联正式记录 | 用户要求；[前置记录](../docs/drafts/BENCHMARK_RESTART_LESSONS_DISCUSSION.md)§13；Python本机时钟 | 用户授权；Codex实施 | 仅文档；作者静态检查，两方检视待完成 |
| 2026-11-16 12:24:09 +08:00 | entry-3327／语义返修 | 首轮替换→修正示例及历史语境 | 主题草稿§12；Python本机时钟 | Codex | 仅文档静态检查，独立复核待完成 |
| 2026-11-16 12:15:57 +08:00 | entry-3327／交付引用清理 | 具体本地定位→可交付摘要或通用占位符 | 用户要求；主题草稿§12；Python本机时钟 | Codex | 保留历史事实与版本范围；作者检查，待独立复核 |
| 2026-11-16 12:11:23 +08:00 | entry-3327／规范索引同步 | 提醒及隐含检查→明确触发与可核查义务 | 用户要求；[前置记录](../docs/drafts/BENCHMARK_RESTART_LESSONS_DISCUSSION.md)§12；Python本机时钟 | 用户授权；Codex实施 | 需求1.1.0、执行1.1.0、讨论1.3.0、文档1.4.0；职责摘要不变；作者检查，待独立复核，行为效果未验证 |
| 2026-11-15 23:21:27 +08:00 | entry-3244／1.3.2／历史倒序整理 | 原历史展示→最新在前、文末六列 | 用户最新要求；合并前置稿见DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md§6；时间来源Python本机时钟 | 用户；Codex整理 | 仅历史结构与排序，旧证据和批准边界保留；待两端检视 |
| 2026-11-15 23:14:52 +08:00 | entry-3234／检视返修 | 文档1.3.0→1.3.1 | DeepSeek D-D2及修订草稿§4 | DeepSeek；Codex | 历史行序约定；1.3.0检视无阻断，返修待复查 |
| 2026-11-15 23:07:05 +08:00 | entry-3234／文档生命周期 | 文档1.2.3→1.3.0 | 用户要求及[修订草稿](../docs/drafts/DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md) | 用户；Codex | 前置草稿、文末六列历史及秒级时间；待独立检视 |
| 2026-11-15 21:56:42 +08:00 | entry-3189／检视及修订 | 原落盘版待检视→Grok独立检视无阻断，四项非阻断建议已处理 | G-F1—G-F4及[处理记录](../docs/drafts/CODE_SPEC_SPLIT_DISCUSSION.md)§13 | Grok检视；Codex修订 | 编写1.0.1、设计1.3.3、文档1.2.3；description及运行义务不变，修订后作者核对、未另行独立复查，效果未验证 |
| entry-3189实施阶段（具体时刻未记录） | 正式拆分 | 原编码1.4.2→编写1.0.0及检视2.0.0 | 用户批准，职责摘要与正文同次同步；见[主题记录](../docs/drafts/CODE_SPEC_SPLIT_DISCUSSION.md)§12 | 用户授权；Codex实施 | 设计1.3.2、文档1.2.2、执行1.0.3仅更新混合职责引用；需求及讨论未改；当时待独立检视、效果未验证 |
| 2026-11-15 21:05:20 +08:00 | entry-3161／description补齐 | 五份缺字段→六份均有职责摘要，需求字段保留 | 用户授权；两端候选检视及[综合记录](../docs/drafts/SPEC_DESCRIPTIONS_DISCUSSION.md)§7 | Codex综合实施 | 五份补丁版本、六项摘要、设计及文档排除精确同步；待落盘独立复查 |
| 2026-11-15 20:07:51 +08:00 | entry-3127／检视修订 | 原稿待检视→两端意见已处理 | G-F1/H-D1描述收紧、G-F2排除字段逐字同步、G-F4接口补句 | 两端检视；Codex修订 | 需求1.0.1、编码1.4.1、同步摘要；修订未另行独立复查 |
| 2026-11-15 19:57:43 +08:00 | entry-3127／需求规范正式化 | 五份规范→新增需求规范1.0.0，迁移引用同步 | 用户批准落盘及精准description，见[讨论草稿](../docs/drafts/REQUIREMENTS_STAGE_SPEC_DISCUSSION.md)§26 | 用户授权；Codex实施 | 新条目、设计1.3.0、代码1.4.0、执行1.0.1，文件名排序 |
