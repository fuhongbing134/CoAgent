# 项目文档检视汇总

> 状态：草稿，供用户审阅。检视基线：`fix/req005-session-closeout` 的 `4cb2c9e`。

## 范围与判读

用户在 entry-5626 要求将刚完成的项目文档分析写成一份草稿。本表按文件名字母序排列，忽略大小写，同名按仓库相对路径排序。以 `4cb2c9e` 的 Git 树为清单，验收目标为 140 份 Markdown 各出现一次、有证据的问题可定位、证据缺口有标记。路径链接指向仓库中的文件，行号以原检视提交为准。调整栏记录建议，原文修订、归档执行和重新验证另行处理。

来源为 entry-5599 的负责人验收、Codex 分区回执及补读、DeepSeek Harness 和 Grok 独立意见。负责人验收覆盖 140 份 Markdown 全文。Codex 和 DeepSeek Harness 核对了本地 Git，Grok 的 Git 状态引用来自既有回执。前次合入判断限于本地 main。原运行、远端、外链及独立归档原件均未复核。entry-5630 补齐原有 73 项：按路径去重后，35 项转录 entry-5599 的旧判断，38 项对 4cb2c9e 原文作定向复核。表内“未发现具体问题”限于该行注明的检查范围。定向复核核对文档表达及证据范围，未重跑验收或核验外部证据。

优先处理两份启动指南的 schema4 冲突、REQ-002 测试导航、REQ-004 失效的裁决引用、REQ-005 合入与返修时点、Issue #8 的验收范围。REQ-001 正式 0.8 报告提供 S1–S4 受控证据，真实 Grok 成功续用、可选 resolver 和自然跨代次迟到回写仍未覆盖。前次核对 26 处行号引用，4 处正式导航优先；时间格式扫描涉及 18 份文档、66 行，按条目用途和生效时点确认。

文档去留依据[文档管理规范 §5](../../specs/DOCUMENT_MANAGEMENT_SPEC.md)及[仓库交付指南](../guides/REPOSITORY_DELIVERY.md)。保留现行规范、需求设计、使用说明、可复现材料和必要验证证据。形成过程按关键决定、反例、结果和后继的工程价值取舍。需要提炼或独立归档时，先核对入链、未决事项、固定版本及副本一致性。

## 逐文件清单

| 文档名称 | 是否存在问题 | 问题是什么 | 如何调整 |
|---|---|---|---|
| [docs/verification/REQ-004/A1_VERIFICATION.md](../../docs/verification/REQ-004/A1_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–21行区分真实角色路由、受控验证及 A6/A7 证据。 | 保留原验收范围及晚期成功不能证明早期根因的边界。 |
| [docs/verification/REQ-004/A2_VERIFICATION.md](../../docs/verification/REQ-004/A2_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–21行区分同任务追加、旧成果复用及受控非法批次。 | 保留来源版本和不同证据层级。 |
| [docs/verification/REQ-004/A3_VERIFICATION.md](../../docs/verification/REQ-004/A3_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–23行限定安全重试正类，并说明 149 项通过与 1 项不适用。 | 保留未知即拒绝和预算证据边界。 |
| [docs/verification/REQ-004/A4_VERIFICATION.md](../../docs/verification/REQ-004/A4_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–23行区分事务截止、实际可见窗口和界面估算。 | 保留真实场景与精确边界测试的证据分工。 |
| [docs/verification/REQ-004/A5_VERIFICATION.md](../../docs/verification/REQ-004/A5_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–23行区分替代成果、原失败、停止与原进程退出。 | 保留受控故障和真实主集成的分别归因。 |
| [docs/verification/REQ-004/A6_VERIFICATION.md](../../docs/verification/REQ-004/A6_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–21行将同场正重叠限定于受限只读双路。 | 保留时基、样例与吞吐量边界。 |
| [docs/verification/REQ-004/A7_VERIFICATION.md](../../docs/verification/REQ-004/A7_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–21行区分结束前过程文字、事件摘要和正式协议。 | 保留与 A6 同场及采样限制。 |
| [docs/verification/REQ-004/A8_VERIFICATION.md](../../docs/verification/REQ-004/A8_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第13–21行区分真实交接、受控坏协议和执行成功。 | 保留零派发口径及可选修正未启用的边界。 |
| [docs/verification/REQ-004/ACCEPTANCE_CURRENT.md](../../docs/verification/REQ-004/ACCEPTANCE_CURRENT.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第5–10行绑定基线、验收源码及用户决定，第27–33行列支持与交付边界。 | 保留为总表入口。 |
| [docs/archive/collaboration/AGENT_COLLABORATION_SPEC.md](../../docs/archive/collaboration/AGENT_COLLABORATION_SPEC.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第3、7、160、183行记录首版协作安排。 | 保留首版，标注各阶段的历史口径。 |
| [specs/AGENT_DISCUSSION_SPEC.md](../../specs/AGENT_DISCUSSION_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）1.3.1 记录讨论与异议处理规则。 | 保留正式规范。 |
| [docs/design/AGENT_SPEC_COMPLIANCE_DESIGN.md](../../docs/design/AGENT_SPEC_COMPLIANCE_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-design-document-review）第25、111行涉及旧版规范。 | 保留形成记录并为旧版补固定版本。 |
| [docs/drafts/AGENT_SPEC_COMPLIANCE_RESEARCH.md](../../docs/drafts/AGENT_SPEC_COMPLIANCE_RESEARCH.md) | 编辑建议 | （entry-5599：codex-complete-other-draft-reviews）第3、94、98–104行记录研究后继和实测限制。 | 先保留关键证据再评估提炼归档。 |
| [AGENTS.md](../../AGENTS.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第7–13行规定规范判定、复核与交付，第17行链接待办。 | 保留项目入口。 |
| [docs/architecture/ARCHITECTURE.md](../../docs/architecture/ARCHITECTURE.md) | 有 | 第4、177行所述原稿及第二轮修订无法从当前目录直接定位。第193–207行部署措辞早于第219–227行。 | 为历史原稿补可核对的固定版本或说明仅存摘要，并就近引用部署后继。 |
| [docs/BACKLOG.md](../../docs/BACKLOG.md) | 有 | 第3、11行范围和状态枚举与第80行已完成条目不一致，第144行仍引用 P0-2 日志。 | 评估已完成条目移入历史，保留现行待办的证据链。 |
| [docs/lessons/BENCHMARK_RESTART_LESSONS.md](../../docs/lessons/BENCHMARK_RESTART_LESSONS.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–11行区分独立检视、末次修订及原事件因果。 | 保留复盘来源及未重跑、效果未验证的限定。 |
| [docs/drafts/BENCHMARK_RESTART_LESSONS_DISCUSSION.md](../../docs/drafts/BENCHMARK_RESTART_LESSONS_DISCUSSION.md) | 编辑建议 | 第28、125、224行旧计划容易脱离原时点理解。 | 链接 §13 和正式教训，保留用户停止与不复用决定的时间顺序。 |
| [docs/code-examples/BOUNDARY_VALIDATION.md](../../docs/code-examples/BOUNDARY_VALIDATION.md) | 编辑建议 | （entry-5599：codex-complete-governance-and-reference-review）第4、62、95行记录历史案例与适用边界。 | 页首明确观察时点。 |
| [docs/code-examples/BRANCH_NECESSITY.md](../../docs/code-examples/BRANCH_NECESSITY.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第61、72、83、139行区分展开次数及规模边界。 | 保留计量口径与案例限制。 |
| [docs/drafts/CODE_EXAMPLE_LIBRARY_DISCUSSION.md](../../docs/drafts/CODE_EXAMPLE_LIBRARY_DISCUSSION.md) | 编辑建议 | 第48、87行仍呈未建库状态。 | 标注讨论时点并链接正式案例库，保留不同版本的验证边界。 |
| [specs/CODE_REVIEW_SPEC.md](../../specs/CODE_REVIEW_SPEC.md) | 编辑建议 | （entry-5599：codex-complete-governance-and-reference-review）第15、160行的待检视措辞属于原落盘时点。 | 保留原历史并明确时点。 |
| [docs/drafts/CODE_SPEC_SPLIT_DISCUSSION.md](../../docs/drafts/CODE_SPEC_SPLIT_DISCUSSION.md) | 编辑建议 | 第25、213行旧版规范标签打开拆分后的正文。 | 固定原版定位，保留 §12 的职责迁移。 |
| [specs/CODE_WRITING_SPEC.md](../../specs/CODE_WRITING_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第15、44、66行职责引用分工明确。 | 保留正式规范。 |
| [docs/drafts/CODEX_GIT_PROFILE.md](../../docs/drafts/CODEX_GIT_PROFILE.md) | 未发现具体问题 | 调用流第349行及 Windows 排查形成稿第60行有引用。 | 保留当前被引用的依据，提炼前核对引用。 |
| [docs/drafts/CODEX_WINDOWS_VENV_DLL_MXC_INVESTIGATION.md](../../docs/drafts/CODEX_WINDOWS_VENV_DLL_MXC_INVESTIGATION.md) | 编辑建议 | 第357、394、402行的未提交或未测状态属于原调查。第168–184行不足以定位具体拒绝对象。 | 标注时点，保留直接观察和推断的区别，链接 REQ-003 后继。 |
| [docs/design/COLLABORATION_DISPATCH_DESIGN.md](../../docs/design/COLLABORATION_DISPATCH_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-design-document-review）第140、143行保留历史提案和事务契约。 | 标记提案时点并保留契约依据。 |
| [docs/archive/collaboration/COLLABORATION_PROTOCOL.md](../../docs/archive/collaboration/COLLABORATION_PROTOCOL.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第59–81、177行保留旧命令和修复上下文。 | 补充旧拒绝条件的回指。 |
| [docs/design/COLLABORATION_ROUTING_DESIGN.md](../../docs/design/COLLABORATION_ROUTING_DESIGN.md) | 有 | 第109、222行依赖当前目标已缺失的旧节号，第331行有时间格式样例。 | 恢复证据定位，补最终验收范围，第224行就近回指命名审阅的最终决定。 |
| [docs/drafts/COLLABORATION_ROUTING_DESIGN_DISCUSSION.md](../../docs/drafts/COLLABORATION_ROUTING_DESIGN_DISCUSSION.md) | 编辑建议 | 现存全文为36行，多处现行文档仍引用提炼前的 §4.x。 | 保留摘要，核对必要裁决与可追溯的历史定位。 |
| [docs/drafts/COLLABORATION_ROUTING_REQUIREMENTS.md](../../docs/drafts/COLLABORATION_ROUTING_REQUIREMENTS.md) | 编辑建议 | （entry-5599：codex-complete-other-draft-reviews）第142、161行保留评议与裁决，待确认字段属于形成时点。 | 保留原评议并标注时点。 |
| [docs/requirements/COLLABORATION_ROUTING_REQUIREMENTS.md](../../docs/requirements/COLLABORATION_ROUTING_REQUIREMENTS.md) | 有 | 第130–131行引用的形成稿 §4.31、§4.30 在当前目标已无法定位。 | 链接保留下来的具体裁决，或固定旧版本。 |
| [docs/drafts/COLLABORATION_ROUTING_RETROSPECTIVE.md](../../docs/drafts/COLLABORATION_ROUTING_RETROSPECTIVE.md) | 编辑建议 | 第119、228行保留旧待定和重试口径，第385–386行有时区格式偏差。 | 链接 §15 正式后继，保留原事件及撤回理由。 |
| [docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_BENCHMARK_DESIGN.md](../../docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_BENCHMARK_DESIGN.md) | 编辑建议 | 第134行的运行状态与结果稿第10、20行需结合原批次理解。 | 补历史时点，设计、结果、预检和入口成组保留。 |
| [docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_BENCHMARK_RESULTS.md](../../docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_BENCHMARK_RESULTS.md) | 未发现具体问题 | 第10、20行保留主矩阵未运行和验证缺口。 | 与废案设计及预检成组保留。 |
| [docs/drafts/CONCURRENCY_LOAD_TEST_REPORT.md](../../docs/drafts/CONCURRENCY_LOAD_TEST_REPORT.md) | 编辑建议 | 正式 0.8 第3行以它为继承基线，第21行描述原时点版本控制状态。 | 保留 0.7 版本证据，补正式报告入口。 |
| [docs/verification/CONCURRENCY_LOAD_TEST_REPORT.md](../../docs/verification/CONCURRENCY_LOAD_TEST_REPORT.md) | 编辑建议 | 第23行的版本控制状态属 0.7 运行时点。 | 注明时点，保留第3、173行所指的基线和待审稿指纹。 |
| [docs/drafts/CONCURRENCY_LOAD_TEST_REPORT_R7.md](../../docs/drafts/CONCURRENCY_LOAD_TEST_REPORT_R7.md) | 编辑建议 | 正式报告第173行引用待审稿及其指纹。 | 保留待审原文及逐轮证据，说明 2 与 3 请求/秒结论的实验范围。 |
| [docs/drafts/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md](../../docs/drafts/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md) | 编辑建议 | 第44–55、229行旧源码行号或规范链接随目标移动。 | 保留冻结版和正式 1.1 后继，为关键证据补固定版本。 |
| [docs/requirements/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md](../../docs/requirements/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md) | 有 | 第7、97行仍写测试未执行。 | 标明需求冻结时点，链接正式 0.8 报告。 |
| [docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_PREFLIGHT_DISCUSSION.md](../../docs/drafts/abandoned/concurrency-benchmark/CONCURRENCY_PREFLIGHT_DISCUSSION.md) | 编辑建议 | 旧预检原件可评估独立归档。 | 先保留复现所需结论、原始版本和废案引用，校验副本后再决定。 |
| [docs/design/CONCURRENCY_VERIFICATION_DESIGN.md](../../docs/design/CONCURRENCY_VERIFICATION_DESIGN.md) | 有 | 第7、12行以早期 I2 为主，缺正式 0.8 报告的受控结果入口。 | 链接 S1–S4 结果，同时保留未验证的真实路径。 |
| [docs/drafts/CONCURRENCY_VERIFICATION_DESIGN.md](../../docs/drafts/CONCURRENCY_VERIFICATION_DESIGN.md) | 编辑建议 | 第809、837、858行的多个历史报告版本指向持续更新的同一路径。 | 固定旧报告版本，保留正式 0.8 入口和未覆盖条件。 |
| [specs/DESIGN_DECISION_RECORD_SPEC.md](../../specs/DESIGN_DECISION_RECORD_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第67–68、80行可回指第52–54行。 | 保留正式规范。 |
| [docs/design/DESIGN_DOCUMENT_TEMPLATE.md](../../docs/design/DESIGN_DOCUMENT_TEMPLATE.md) | 未发现具体问题 | （entry-5599：codex-complete-design-document-review）第54–67行保留证据、验证边界和未决项栏目。 | 保留模板。 |
| [docs/drafts/DESIGN_ENGINEERING_COMPLETENESS_DISCUSSION.md](../../docs/drafts/DESIGN_ENGINEERING_COMPLETENESS_DISCUSSION.md) | 未发现具体问题 | （entry-5599：codex-complete-other-draft-reviews）§5、§8 保存取舍及定性验收的形成依据。 | 保留形成记录。 |
| [docs/drafts/DESIGN_PROCESS_SPEC_DISCUSSION.md](../../docs/drafts/DESIGN_PROCESS_SPEC_DISCUSSION.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第6–7行明确形成稿针对 1.5.0，但版本标签链接持续更新的正文。 | 保留形成结论，并为 1.5.0 补固定版本定位。 |
| [docs/drafts/DESIGN_TO_IMPLEMENTATION_PROCESS_DISCUSSION.md](../../docs/drafts/DESIGN_TO_IMPLEMENTATION_PROCESS_DISCUSSION.md) | 编辑建议 | §5、§8 的早期待决定措辞缺后继导航。 | 回指 §11–§12，保留六阶段、八状态和审计依据。 |
| [docs/design/DIAGRAM_SYNC_RULES_DESIGN.md](../../docs/design/DIAGRAM_SYNC_RULES_DESIGN.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第5–8行载明历史落地，第12行已有拆分后继。 | 在元数据直接标注 1.3.0 是原落地版本，保留规则后继。 |
| [docs/design/DLL_MXC_IMPROVEMENTS_DESIGN.md](../../docs/design/DLL_MXC_IMPROVEMENTS_DESIGN.md) | 未发现具体问题 | （entry-5599：codex-complete-design-document-review）第139、143行已有实施及验收后继。 | 保留正式设计及后继链接。 |
| [docs/drafts/DLL_MXC_IMPROVEMENTS_DESIGN.md](../../docs/drafts/DLL_MXC_IMPROVEMENTS_DESIGN.md) | 有 | 页首及第117、159行仍称未实施或待复核，而 §19 已记录收尾。 | 补 §19 和正式报告入口，保留只读汇总后端未知等限制。 |
| [docs/drafts/DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md](../../docs/drafts/DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md) | 编辑建议 | （entry-5599：codex-complete-other-draft-reviews）第100行的待验口径属于 0.1 时点。 | 标记历史口径并保留后继。 |
| [docs/requirements/DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md](../../docs/requirements/DLL_MXC_IMPROVEMENTS_REQUIREMENTS.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第7、22、102行保留验收、历史定位及未测范围。 | 保留原证据限制。 |
| [docs/verification/DLL_MXC_IMPROVEMENTS_VERIFICATION.md](../../docs/verification/DLL_MXC_IMPROVEMENTS_VERIFICATION.md) | 编辑建议 | 第381行时间格式偏差。 | 修整历史格式，保留原工作树及未验证场景。 |
| [docs/drafts/DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md](../../docs/drafts/DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md) | 编辑建议 | §4 旧到新方案已由 §6 取代，第51行存在时间格式偏差。 | 保留原决定和后继，修整适用格式。 |
| [specs/DOCUMENT_MANAGEMENT_SPEC.md](../../specs/DOCUMENT_MANAGEMENT_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）§5 提供交付与独立归档依据。 | 保留正式规范。 |
| [docs/drafts/EXECUTION_OCCUPANCY_RECOVERY.md](../../docs/drafts/EXECUTION_OCCUPANCY_RECOVERY.md) | 编辑建议 | 第13、59、495行的当前结论或待审口径横跨不同阶段。 | 链接 REQ-005 状态页及验收 §9，区分管理占用关闭与物理退出。 |
| [docs/design/EXECUTION_OCCUPANCY_RECOVERY_DESIGN.md](../../docs/design/EXECUTION_OCCUPANCY_RECOVERY_DESIGN.md) | 编辑建议 | 第150行停在 V2 部署后阶段。 | 链接 §9 返修，分清 A1–A8、V2 部署、有限返修的版本和范围。 |
| [docs/requirements/EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md](../../docs/requirements/EXECUTION_OCCUPANCY_RECOVERY_REQUIREMENTS.md) | 编辑建议 | 第6、84行停在首次部署阶段。 | 保留当时交付边界，补返修状态链接。 |
| [docs/design/EXPECTATION_ALIGNMENT_DESIGN.md](../../docs/design/EXPECTATION_ALIGNMENT_DESIGN.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第3、25行的待非作者审核对应原变更和静态检查。 | 将状态明确绑定该次规范版本，保留行为未验证边界。 |
| [docs/code-examples/FAILURE_AND_CLEANUP.md](../../docs/code-examples/FAILURE_AND_CLEANUP.md) | 编辑建议 | （entry-5599：codex-complete-governance-and-reference-review）第5、69–71行属于历史摘录和隔离实验。 | 注明摘录时点和实验限制。 |
| [docs/design/FAILURE_VISIBILITY_DESIGN.md](../../docs/design/FAILURE_VISIBILITY_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-design-document-review）第5、107–111行描述当批失败证据。 | 说明批次并回指 UI 设计第107–109行。 |
| [docs/verification/REQ-004/FINAL_ACCEPTANCE.md](../../docs/verification/REQ-004/FINAL_ACCEPTANCE.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–9行区分用户验收、命名审阅豁免及 Git 交付，运行源码明确。 | 保留验收决定和具体豁免范围。 |
| [docs/design/GROK_ADAPTATION_DESIGN.md](../../docs/design/GROK_ADAPTATION_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-design-document-review）第108–116行涉及特定阶段与入口。 | 注明适用阶段并回指 REQ-004 最终验收。 |
| [docs/drafts/HARDCODING_INVENTORY.md](../../docs/drafts/HARDCODING_INVENTORY.md) | 编辑建议 | 历史盘点可评估提炼。 | 先确认未闭环事项、引用和原版本后再决定。 |
| [docs/archive/issue-8/ISSUE8_FIX_PLAN.md](../../docs/archive/issue-8/ISSUE8_FIX_PLAN.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第81–90行记载仍有 E-2 核验缺口。 | 保留方案，从页首回指该限制。 |
| [docs/archive/issue-8/ISSUE8_REMAINING_TESTS.md](../../docs/archive/issue-8/ISSUE8_REMAINING_TESTS.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第5行已有历史导读，第1、7–9行摘读时仍像现行待办。 | 将标题改为历史计划表述，保留验证回指和取消边界。 |
| [docs/archive/issue-8/ISSUE8_VERIFY_TEST.md](../../docs/archive/issue-8/ISSUE8_VERIFY_TEST.md) | 有 | 第17行称取消端到端已覆盖，第77行仅确认取消触发，任务卡、调用状态及进程退出仍缺证据。 | 收窄摘要并保留未核验项。 |
| [docs/archive/issue-8/ISSUE_CHECK_CONSTRAINT_REGRESSION.md](../../docs/archive/issue-8/ISSUE_CHECK_CONSTRAINT_REGRESSION.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第29、47–54行记录当时修复状态与回归，但缺文末变更历史。 | 保留数据库约束教训，维护时补历史栏并注明可证时间精度。 |
| [docs/drafts/LEGACY_SESSION_CLOSEOUT_REGRESSION.md](../../docs/drafts/LEGACY_SESSION_CLOSEOUT_REGRESSION.md) | 未发现具体问题 | （entry-5599：codex-complete-other-draft-reviews）§6、§10 区分六次成功与早先退出未知。 | 保留两个时期的证据边界。 |
| [docs/guides/MCP_SETUP.md](../../docs/guides/MCP_SETUP.md) | 有 | 第119行的 schema4 日常启动与根 README 第93行冲突。第109行遗漏已验收的受限只读双路，第125行起还有旧界面说明。 | 对齐 schema5 启动要求，回指 REQ-004 验收和 UI 设计第105行。 |
| [docs/archive/p0-2/P0-2_DISCUSSION_RECORD.md](../../docs/archive/p0-2/P0-2_DISCUSSION_RECORD.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第208–210、243行保留当时的 Job 探测观察。 | 将名称观察与原方案结论分别限定。 |
| [docs/archive/p0-2/P0-2_OVERVIEW.md](../../docs/archive/p0-2/P0-2_OVERVIEW.md) | 有 | 第97行附近的阶段叙述混用旧计划与实施后状态。 | 标明原计划时点，引用验证日志和后继。 |
| [postmortem/P0-2_POSTMORTEM.md](../../postmortem/P0-2_POSTMORTEM.md) | 有 | 第16行易混淆自动化和真实验证。第115行明确原始场景未在真实环境复现。 | 摘要就近注明边界，第112行链接 REQ-005 轻量关闭后继。 |
| [docs/archive/p0-2/P0-2_PROBE_PLAN.md](../../docs/archive/p0-2/P0-2_PROBE_PLAN.md) | 有 | 标题及首段仍像现行待执行安排。 | 补历史状态并指向探测结果。 |
| [docs/archive/p0-2/P0-2_TASK6A_DESIGN.md](../../docs/archive/p0-2/P0-2_TASK6A_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第84–100行保存 6A 的历史 inspect 契约。 | 保留契约并注明 6A 的证据边界。 |
| [docs/archive/p0-2/P0-2_VERIFY_LOG.md](../../docs/archive/p0-2/P0-2_VERIFY_LOG.md) | 有 | 第437行的闭环结论受第441、456–471行限定，名称无法重开不能证明对象销毁或进程树退出。 | 在早期结论旁补后续证据。提炼前处理 BACKLOG 第144行的引用。 |
| [docs/verification/REQ-004/PRECHECK_VERIFICATION.md](../../docs/verification/REQ-004/PRECHECK_VERIFICATION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–5行区分静态、受控、真实进程及真实模型证据。 | 保留维护入口，不扩大既有验收。 |
| [docs/lessons/PROCESS_GOVERNANCE_LESSONS.md](../../docs/lessons/PROCESS_GOVERNANCE_LESSONS.md) | 编辑建议 | （entry-5599：codex-complete-governance-and-reference-review）第3、60、69行记录裁决及末轮调整边界。 | 说明末轮调整未另行独立复核。 |
| [docs/drafts/PROCESS_GOVERNANCE_LESSONS_DISCUSSION.md](../../docs/drafts/PROCESS_GOVERNANCE_LESSONS_DISCUSSION.md) | 编辑建议 | §14 U6 的早期职责归属后来迁移。 | 就近链接代码规范拆分稿 §12，保留原裁决。 |
| [docs/design/PROJECT_README_DESIGN.md](../../docs/design/PROJECT_README_DESIGN.md) | 未发现具体问题 | （entry-5599：codex-complete-design-document-review）第31、41、77–89行保留源码基线和历史启动缺口。 | 保留原证据范围。 |
| [docs/architecture/README.md](../../docs/architecture/README.md) | 有 | 第7行仍称 REQ-004 实现中、主同步待完成。 | 指向 REQ-004 状态页及用户验收记录。 |
| [docs/archive/README.md](../../docs/archive/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–19行按历史主题组织，文末有六列历史。 | 保留归档导航，排序前言可按实际时序需要补充。 |
| [docs/code-examples/README.md](../../docs/code-examples/README.md) | 有 | （entry-5630：4cb2c9e 文档复核）第3行标题口径为 0.6，第16行仍把 0.5 称为本次。 | 将第16行明确标为 0.5 时点，保留版本绑定的检视证据。 |
| [docs/design/README.md](../../docs/design/README.md) | 有 | 第14行仍停在 REQ-005 发布准备阶段。 | 链接兼容性返修及其验收。 |
| [docs/drafts/abandoned/concurrency-benchmark/README.md](../../docs/drafts/abandoned/concurrency-benchmark/README.md) | 未发现具体问题 | 已注明废案工程材料的保留安排。 | 保留旧工具与证据的导航。 |
| [docs/drafts/architecture-review/README.md](../../docs/drafts/architecture-review/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、7行说明旧稿仅供历史阅读并链接摘要。 | 保留历史架构入口。 |
| [docs/drafts/README.md](../../docs/drafts/README.md) | 有 | 第145–155行引用已缺失的旧节号。历史表较长，部分时间格式偏差。 | 优先恢复裁决定位，按主题评估提炼历史并保留必要证据和后继。 |
| [docs/drafts/workbench-call-flow/README.md](../../docs/drafts/workbench-call-flow/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、7行链接当前验收和历史意见处理表。 | 保留分区入口。 |
| [docs/guides/README.md](../../docs/guides/README.md) | 编辑建议 | 入口沿用共同合入安排的旧口径。缺统一排序前言本身不构成违规。 | 使用交付指南的时点说明。 |
| [docs/lessons/README.md](../../docs/lessons/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–13行区分正式教训、复盘、规范与验证效果。 | 保留分区与正式报告导航。 |
| [docs/README.md](../../docs/README.md) | 编辑建议 | 共同合入范围入口沿用旧口径。 | 说明原交付与后续返修的区分，链接状态页。 |
| [docs/requirements/README.md](../../docs/requirements/README.md) | 有 | 第30行旧节号缺可定位目标，第35行时间格式偏差待按用途复核。 | 修复引用并核对历史时间格式。 |
| [docs/requirements/tracking/README.md](../../docs/requirements/tracking/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第7–9、34行清楚列出已登记事项及初建时未预填状态。 | 保留入口，REQ-002 若需独立登记，应根据其原验收证据另行核对。 |
| [docs/verification/README.md](../../docs/verification/README.md) | 有 | 第10行未体现 REQ-005 返修后继，第33、40行有时间格式样例。 | 补 §9 后继导航并核对时间格式。 |
| [docs/verification/REQ-004/README.md](../../docs/verification/REQ-004/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、7–18行指向当前总表、分项、最终决定和场景摘要。 | 保留验收分区入口。 |
| [README.md](../../README.md) | 发布决策 | §8 已披露基线未包含已跟踪的 LICENSE/COPYING。DeepSeek 提醒公开发布影响，Grok 认定属于发布决定。 | 按发布安排处理，保留现有说明及其时点。 |
| [specs/README.md](../../specs/README.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第28–34行的七条元数据与正文相符。 | 保留索引。 |
| [tests/integration/README.md](../../tests/integration/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、12、19行注明受控传输、环境前提及显式停止场景。 | 保留集成夹具边界。 |
| [tests/README.md](../../tests/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、7–10、14–20行区分默认回归、显式集成和真实后端。 | 保留隔离运行前提。 |
| [tools/performance/README.md](../../tools/performance/README.md) | 有 | 第3行仍指向旧报告。第32行时间样式需核对。 | 默认链接正式 0.8，旧版本按用途保留。 |
| [tools/r3_main_sync/README.md](../../tools/r3_main_sync/README.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3、9–12行区分固定工具、校验前提和一次性受控集成。 | 保留冻结包和通用维护入口的区分。 |
| [tools/r6_r7/README.md](../../tools/r6_r7/README.md) | 编辑建议 | 第5、59–61行易显得仍待执行。 | 链接 A6/A7 同场证据并保留隔离工具说明。 |
| [tools/req005_acceptance/README.md](../../tools/req005_acceptance/README.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第7行含本机盘符叙述，同时已给出跨环境依赖验证。 | 保留 Python 和 PyYAML 前提，删减盘符叙述。 |
| [tools/req005_main_sync/README.md](../../tools/req005_main_sync/README.md) | 编辑建议 | 第59–119行是 V2 固定包的首次部署步骤。 | 醒目标注历史适用范围，日常启动链接根 README，返修链接验收 §9。 |
| [docs/guides/REPOSITORY_DELIVERY.md](../../docs/guides/REPOSITORY_DELIVERY.md) | 有 | 第41–47行仍用计划时态，原检视时本地 main 已包含 PR #2（04bbb19），后续三笔旧会话返修提交仍在分支。 | 分别记录已合入的原交付和有限返修，引用 REQ-005 状态页。 |
| [docs/drafts/REPOSITORY_DELIVERY_SCOPE.md](../../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第47–59行是合入前决定，已明确实际结果由 PR 或提交承载。 | 保留原授权与时点，可回指记录合入结果的后继。 |
| [docs/requirements/tracking/REQ-004.md](../../docs/requirements/tracking/REQ-004.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第5–12行区分产品验收、正式依据和仓库交付。 | 保留既定范围及原运行限制。 |
| [docs/drafts/REQ-004_ENGINEERING_DECISIONS.md](../../docs/drafts/REQ-004_ENGINEERING_DECISIONS.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第5–10行把工程决策归并与正式设计和验收入口关联。 | 保留决策理由与正式后继。 |
| [docs/requirements/tracking/REQ-005.md](../../docs/requirements/tracking/REQ-005.md) | 未发现具体问题 | 第7–13行已区分兼容性返修与既往状态。 | 保留为状态对照依据。 |
| [docs/verification/REQ-005_ACCEPTANCE.md](../../docs/verification/REQ-005_ACCEPTANCE.md) | 未发现具体问题 | §9 记录 4844c5a 上两轮三路真实集成；结果限于有限返修。 | 保留与 V2 首次部署及原验收的区别。 |
| [docs/requirements/tracking/REQUIREMENT_STATUS_TEMPLATE.md](../../docs/requirements/tracking/REQUIREMENT_STATUS_TEMPLATE.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第5–8行及各阶段栏目明确为空白模板。 | 保留规范依据和六列历史格式。 |
| [specs/REQUIREMENTS_ANALYSIS_SPEC.md](../../specs/REQUIREMENTS_ANALYSIS_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）1.2.5 规定需求基线和范围判据。 | 保留正式规范。 |
| [docs/requirements/REQUIREMENTS_ANALYSIS_TEMPLATE.md](../../docs/requirements/REQUIREMENTS_ANALYSIS_TEMPLATE.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）第20–29、43–56行保留三问、定量与验收栏目。 | 保留模板。 |
| [docs/drafts/REQUIREMENTS_AND_DESIGN_TEMPLATES_DISCUSSION.md](../../docs/drafts/REQUIREMENTS_AND_DESIGN_TEMPLATES_DISCUSSION.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）第8行的两个历史参照版本仍指向持续更新的正文。 | 补原版本定位，保留第34行的独立检视覆盖范围。 |
| [docs/drafts/REQUIREMENTS_STAGE_SPEC_DISCUSSION.md](../../docs/drafts/REQUIREMENTS_STAGE_SPEC_DISCUSSION.md) | 有 | 页首的 1.2.1 易读成现行版本，现行规范为 1.2.5。第465行旧编码规范链接需固定。 | 标明收口时点并链接现行条款，保留原裁决。 |
| [docs/drafts/workbench-call-flow/RESOLUTION.md](../../docs/drafts/workbench-call-flow/RESOLUTION.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–5行绑定互审历史和静态覆盖范围。 | 保留稳定意见编号及统一稿后继。 |
| [docs/verification/REQ-004/S3_SCENARIOS.md](../../docs/verification/REQ-004/S3_SCENARIOS.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–9行限定 S3 对角色、成果及增量的证据范围。 | 保留 A1、A2、A8 分项入口，避免延伸至实际并行。 |
| [docs/drafts/SKILL_MECHANISM_DISCUSSION.md](../../docs/drafts/SKILL_MECHANISM_DISCUSSION.md) | 有 | 第236行旧信任说明需要回指第278行的更正，第183–193行复现条件缺可交付的校验依据。 | 补更正及复现限制，可提炼早期重复过程。 |
| [docs/design/SOURCE_LAYOUT_DESIGN.md](../../docs/design/SOURCE_LAYOUT_DESIGN.md) | 有 | 第97行的根 README 和 MCP 指南行号已漂移。§13 的早期静态检查与 §14 的受控验证缺时点衔接。 | 现行导航换成稳定章节。历史引用固定版本，并保留受控验证范围。 |
| [docs/drafts/SOURCE_LAYOUT_DESIGN.md](../../docs/drafts/SOURCE_LAYOUT_DESIGN.md) | 有 | 第95–99、213–216行引用旧行号，第130行待实施属历史候选。 | 保留兼容性取舍与 §17 归位证据，旧引用固定到 82f20f8，链接正式设计 §14。 |
| [docs/drafts/SOURCE_LAYOUT_REQUIREMENTS.md](../../docs/drafts/SOURCE_LAYOUT_REQUIREMENTS.md) | 编辑建议 | 前次行号核对纳入了这份形成稿。 | 保留形成记录，需追溯的旧行号引用固定到对应版本。 |
| [docs/requirements/SOURCE_LAYOUT_REQUIREMENTS.md](../../docs/requirements/SOURCE_LAYOUT_REQUIREMENTS.md) | 有 | 第28行的 README#L167 指向持久化说明。页首和 §2 的未实施口径缺后续验证。 | 链接 README §7 和正式设计 §14，保留原验收边界。 |
| [docs/drafts/SPEC_DESCRIPTIONS_DISCUSSION.md](../../docs/drafts/SPEC_DESCRIPTIONS_DISCUSSION.md) | 编辑建议 | 第138、171行旧编码规范标签与链接版本不一致。 | 固定拆分前版本，保留当批六份盘点范围。 |
| [docs/drafts/SPEC_MANDATORY_DOC_ACTIVITIES_CLARIFICATION.md](../../docs/drafts/SPEC_MANDATORY_DOC_ACTIVITIES_CLARIFICATION.md) | 编辑建议 | （entry-5630：4cb2c9e 文档复核）§6 第74–77行的落地版本链接现行规范文件。 | 为历史落地版本补固定定位，保留现行规范导航。 |
| [docs/drafts/STAGE_DELIVERY_SPEC_DISCUSSION.md](../../docs/drafts/STAGE_DELIVERY_SPEC_DISCUSSION.md) | 编辑建议 | 第29–36行旧规范版本属原阶段，前期逐轮过程有提炼空间。 | 保留用户要求的待优化状态、理由、反例、未决事项及后继。 |
| [docs/drafts/architecture-review/SUMMARY.md](../../docs/drafts/architecture-review/SUMMARY.md) | 未发现具体问题 | （entry-5630：4cb2c9e 文档复核）第3–9行绑定静态分析提交、现行后继和验证限制。 | 保留历史结论摘要。 |
| [specs/TASK_EXECUTION_SPEC.md](../../specs/TASK_EXECUTION_SPEC.md) | 未发现具体问题 | （entry-5599：codex-complete-governance-and-reference-review）1.2.1 记录状态与交接规则。 | 保留正式规范。 |
| [docs/archive/p0-2/TEST_P02_SMOKE.md](../../docs/archive/p0-2/TEST_P02_SMOKE.md) | 编辑建议 | （entry-5599：codex-complete-archive-and-verification-review）第7–33行是当时的运行步骤。 | 保留历史步骤并回指 P0-2 验证日志第400–404行。 |
| [docs/drafts/TEST_RESTART_BASELINE.md](../../docs/drafts/TEST_RESTART_BASELINE.md) | 编辑建议 | 第57行旧规范版本和早期执行流水可提炼。 | 保留第209–231行计量修订、未实测范围及 2 GiB 启动保护来源。 |
| [docs/archive/p0-2/TEST_TASK6_LIFECYCLE_BREAKAWAY.md](../../docs/archive/p0-2/TEST_TASK6_LIFECYCLE_BREAKAWAY.md) | 有 | 第5行仍写未执行，日志第456–458行有反例。 | 补结果并区分实验条件与普遍结论。 |
| [docs/archive/p0-2/TEST_TASK6_MECHANISM.md](../../docs/archive/p0-2/TEST_TASK6_MECHANISM.md) | 有 | 第5行仍写未执行，日志第427–441行已有结果。 | 保留历史实验，补结果及后续限定。 |
| [docs/archive/p0-2/TEST_TASK6_PREREQS.md](../../docs/archive/p0-2/TEST_TASK6_PREREQS.md) | 有 | 第5行仍写未执行，日志第443–450行已有结果。 | 补已观察条件及仍未知的上下文。 |
| [docs/drafts/TOOL_AUTHORIZATION_DESIGN.md](../../docs/drafts/TOOL_AUTHORIZATION_DESIGN.md) | 编辑建议 | 旧提案可评估提炼。 | 保留授权边界、决定、未决事项及可追溯后继。 |
| [docs/design/UI_SIMPLIFICATION_DESIGN.md](../../docs/design/UI_SIMPLIFICATION_DESIGN.md) | 编辑建议 | （entry-5599：codex-complete-design-document-review）第35–38、111–113行跨原实施和遗留限制。 | 注明原实施时点，保留窄屏及版本证据缺口。 |
| [docs/drafts/UNNECESSARY_BLOCKED_CARD_SCENARIO.md](../../docs/drafts/UNNECESSARY_BLOCKED_CARD_SCENARIO.md) | 未发现具体问题 | （entry-5599：codex-complete-other-draft-reviews）第69、88行保留四态对照和根因未定边界。 | 保留形成记录。 |
| [docs/verification/WEB_COLLABORATION_ACCEPTANCE.md](../../docs/verification/WEB_COLLABORATION_ACCEPTANCE.md) | 编辑建议 | 第93、139、151、221–227行是原时点的缺陷和部分验证。 | 就近补后继，保留 WinError 206 的未测范围。 |
| [docs/guides/WEB_COLLABORATION_GUIDE.md](../../docs/guides/WEB_COLLABORATION_GUIDE.md) | 有 | 第48行的 schema4 启动口径与根 README 第93行冲突。 | 同步当前启动前置条件，历史部署步骤标注适用版本。 |
| [docs/lessons/WINDOWS_VENV_DLL_MXC_LESSONS.md](../../docs/lessons/WINDOWS_VENV_DLL_MXC_LESSONS.md) | 编辑建议 | （entry-5599：codex-complete-governance-and-reference-review）第32、36、43行涉及原调查及验收后继。 | 链接后继并明确观察时点。 |
| [docs/architecture/WORKBENCH_CALL_FLOW.md](../../docs/architecture/WORKBENCH_CALL_FLOW.md) | 有 | 第211–213、248–250、446行保留早期状态，第399行保留旧 schema4 口径。 | 标注阶段及后继，区分历史与现行调用边界。 |

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-07 11:38:40 +08:00 | 0.2／entry-5630 | 73 项待核实→补记 73 项有范围的文档判断 | 用户要求补齐；35 项复用 entry-5599，38 项按 4cb2c9e 定向复核；本机时钟 | 用户提出，Codex 整理 | 本草稿逐文件清单 |
| 2026-12-07 11:26:40 +08:00 | 0.1／entry-5626 | 无→草稿 | 用户要求将 entry-5599 分析落稿；本机时钟 | 用户提出，Codex 整理 | 文档检视汇总及草稿入口 |
