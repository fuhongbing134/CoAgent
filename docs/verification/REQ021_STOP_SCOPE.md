# REQ-021　单项停止的隔离验证

**在 A 停止一条回答时，A 的另两条回答和 B 的同名成员都完成了。** 另一个同库对照中，B 的协作继续交付，C 的待答还剩 168 秒，仍能在原截止前作答。已建计划须核对影响并明确确认。取消确认、旧控件和伪造的批量请求都没有触发停止。

| 项目 | 本次范围 |
|---|---|
| 用户决定 | [U3 和 U4](../drafts/REQ021_STOP_SCOPE.md) §7、§10，取消批量，只在隔离环境实施、验证和独立检视 |
| 对照 | [需求 1.1](../requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md) S-R1–S-R6、S01–S12 和[设计 0.2](../design/REQ021_STOP_SCOPE_DESIGN.md) §3、§4、§7、§9 |
| 版本 | 隔离输入 `515378b2ac64b0e6ccc8d5ba46c40b28e87904a4`，继承 `644ea554` 审阅快照。前三轮版本与修订见 §5–§7。上轮受测代码和测试为 `92db8c637cd00c0d73e42778901fc9706712c9f2`，分支 `feat/req-021-stop-scope`。检查按实际变更和依赖补跑，§3 不重复累计早期失败和重跑 |
| 环境 | Windows 11 x64 10.0.26300，Python 3.13.7，Node.js 22.20.0，Edge 159.0.4402.78，本机回环服务、独立空库和合成项目 |
| 结论范围 | 隔离源码的 12 组判据见下表。未使用真实模型、真实数据库或原工作台。没有检查厂商侧取消、费用回退、正式安装包或线上升级。正式状态及合入事实见[追踪记录](../requirements/tracking/REQ-021.md) |

## 1. 工作台运行场景清单

本节逐项对应上表代码版本。浏览器和 Windows 进程均实际运行。对话内容、身份、角色及进程输出为可控样本，能固定先后顺序。以下步骤可区分“只改了画面”和“只停了目标”。

| 场景及入口 | 操作 | 结果与证明边界 |
|---|---|---|
| W1　源码网页与受管桌面页面 | 在[两种模式](../../tests/integration/stop_scope.cjs)切换默认对话、三人作答、单人作答、待答协作、分工、失败残留，比较消息和任务卡 | 两种模式均通过。消息和任务卡的同项说明一致，默认聚焦「返回」。Esc、返回、旧按钮和旧确认没有发请求。断联禁用，旧服务提示更新。各模式恰有 3 个计划操作，分别是结束、清理、结束。经[受控登记](../../tests/integration/stop_scope_server.py)检查没有新业务派发 |
| W2　四路 Windows 执行 | [原生场景](../../tests/integration/stop_native.py)经工作台发 A 三路及 B 一路，同时启动，单停 A 的 Codex | 原消息及运行均为 1 条取消、3 条完成。仅所选运行取消标记为 1，4 路退出均确认。另做 C5，单停后由用户主动发起的新题完成。共启动 6 次，退出未明 0 次。使用受控进程，不调用厂商 |
| W3　双路并行协作 | [双路页面](../../tests/integration/r6_r7_joint_dom.cjs)等待 Codex 和 Grok 均显示过程，点整项结束并确认。另作正常放行对照 | 入口和两路执行共 3 个调用，1 个停止事件完成。负责人追加 0、最终调用 0、迟到终态改写 0。等任务卡显示「停止已核实」且两条执行均「已确认退出」。正常放行组也完成既有检查 |
| W4　系统桌面容器 | 在独立 WebView2 中加载受管工作台页面，A 停一条，C 先返回再确认，转 B。另在[退出检查](../../tests/integration/desktop_exit.py)中保留两份草稿 | A 的可停回答从 3 条变为 2 条。C 放弃时 0 次，确认后 1 次，B 仍在等待。应用退出复核时锁定输入，取消退出后恢复两份草稿。原生容器使用隐藏测试窗口，退出选择受控，未操作日常桌面 |
| W5　普通文本和性能 | [普通文本](../../tests/integration/text_chat.cjs)执行本轮停止、切回共享、重开和追问。[增量渲染](../../tests/integration/message_incremental_rendering.cjs)检查旧节点及重复刷新 | 普通文本只操作本轮，回到共享后按钮不可见。共享历史 500 行不变时连续 20 次观测，消息子树变更 0 次。该数字不代表所有工作负载的延时 |
| W6　重开与文件 | 同一空测试库先停止、清理、正常关闭服务并重开。另在授权临界区前、中、后停止写入 | 原终态、失败原因、预算和 C 的截止不变。旧凭据失效，原操作共 2 项，没有重派。受控文件字节和回执按 S12 检查 |
| W7　两窗口同库对照 | 同一服务用两个独立浏览器窗口分别开 A 和 B，A 有三路、B 有同名的一路。等待四路均已运行，仅在 A 的 Codex 消息上点击一次。分别在停止前、点击后、全部退出时截取原图 | 只收到 1 次单停，目标为 A 的消息 2。A 的 3、4 和 B 的 6 正常完成。仅 2 有取消标记，4 路均确认退出，4 个占用均空闲。两窗口未出现页面异常。由独立实验脚本补充 W2，不依赖厂商账号 |
| W8　停止与收尾 | [回环请求与调度](../../tests/unit/test_stop_boundaries.py)结合独立后台线程对照，在原成员的派发登记移除前后改变通知顺序。原成员仅登记，未启动 | 原成员启动 0 次。主动和到期收尾各有 1 次汇总，停止和未核实释放均为 0 次。B 原样保留。见 §7 |

## 2. 逐项结果

逐项“符合”只针对所列版本、入口和证据层级。可执行用例分为[消息与进程](../../tests/unit/test_stop_scope.py)、[协作与恢复](../../tests/unit/test_stop_collaboration.py)、[项目文件](../../tests/unit/test_stop_file_order.py)与[检视边界](../../tests/unit/test_stop_boundaries.py)。各项按一次操作对照原始记录和非目标状态。

| 条款 | 场景、断言及观察 | 隔离判定 |
|---|---|---|
| S01 · R1、R2 | W1、W2、W7 和 `test_only_one_of_three_and_other_room_can_finish`。先停单条，重复请求被拒。其他三条可继续写回，脱离页面的按钮零请求 | 符合 |
| S02 · R1、R5 | W1、W3 和 `test_one_plan_only_outbox_once_prior_result_unchanged`。列出执行者、待办和失去的答复机会。同项连点仅一次决定，已完成成果仍为原值。同室独立计划和其他对话对照相等 | 符合 |
| S03 · R2、R3 | `test_a_stop_leaves_b_to_deliver_and_c_to_answer_at_its_deadline`。用受控时钟在 12,000 ms 停 A。比较 B、C 的完整任务视图，含排队、受阻与失败。B 手动驱动原接收流程至交付，C 在 179,999 ms 接受回答。另令 A 的退出确认阻塞，B 的调度仍可进入 | 符合 |
| S04 · R2 | W1、W5。共享页面没有全停按钮、选择器或全局查询。两条路由拒绝全部标志、单室全停、混合字段、数组、重复键及 URL 夹带。对比持久记录和登记，未通知执行，未触发应用清理或调度 | 符合 |
| S05 · R1–R3 | W1 和 `test_waiting_plus_active_and_cutoff_precedence`。待答加在途、纯待答均须确认。只结束一项和该代问题。错室、消失的绑定、混合来源及运行归属冲突均整项拒绝 | 符合 |
| S06 · R1、R2、R4 | W1。A→B→A、多窗口、同名成员、原登记更替、建项抢先。旧页面不提交，旧凭据和过期操作返回 409。计划和单停不能互换。短页及超过 500 条消息、20 项任务的历史均能回查原目标。旧查询保留原分页，见 §5、§6 | 符合 |
| S07 · R2、R3、R5 | W1、W6。完成、失败无残留、中断和已停不发清理凭据。失败有原执行时核对 A 残留，故意将内存索引指向 B，B 运行及占用不变。原失败阶段与原因不变。删掉关键证据后回到待核 | 符合 |
| S08 · R3、R4、R6 | 挂起进程唤醒前后分别停止，B 进程保持运行并输出 42。答复、预留、完成、主动收尾先行时旧操作被拒，停止先行时阻止后来动作。[截止样本](../../tests/unit/test_production_deadline.py)与待答对照在 179,999 ms 接受停止，无已确认答复时，180,000 和 180,001 ms 保持到期处理。已按时作答的两种情况见 §5。停止后无新增调用或迟到覆盖。主动或到期收尾另见 §7，未重启原成员，均有最终正文 | 符合 |
| S09 · R2、R4、R5 | W1、W6。在 B 已激活后才把 A 的旧请求递交服务，实收 409。回到 A 时显示原目标未执行。分别延迟成功、丢弃已提交响应、延迟清理响应，B 的已有提示和按钮不变。事务中止无通知，重开和刷新均不补发 | 符合 |
| S10 · R4、R5 | W2、W3。独立注入通知失败、退出未知、不可能的原占用代次和重复快照字段。受理后交接异常返回 503，未确认退出的原执行域仍占用。证据齐备才分别显示确认未启动或已退出 | 符合 |
| S11 · R2、R6 | W1、W4、W5。两种共享入口与普通文本分离。检查只读交付授权只关闭本人原目标，主动收尾在三个通知时点均只汇总一次，待核不交付，见 §7，工作台生命周期清理单独可用。未向远端交付 | 符合 |
| S12 · R4–R6 | W6。写前停止后为读、拒绝、拒绝，文件仍为 `original`。准入内或写后均为读、已改、拒绝，保留 `saved` 和未自动回退提示。等待期间 B 能更新自己的记录。缺证或退出不明不放行后继。只验证与 F10 共用的顺序，未实现 REQ-022 | 符合 |

## 3. 复现范围及数量

| 检查组 | 通过／发现 | 跳过和限制 |
|---|---:|---|
| 新增专项 | 71／71 | 消息与进程 12、协作与恢复 19、文件先后 3、长历史、归属、期限与收尾 37 |
| 计划、启动、截止与重开 | 303／305 | 真实 Codex 语义分工和缺少主题澄清各 1 项，未启用真实服务 |
| HTTP、桌面、交付、普通文本及权限 | 215／215 | 模型及外部交付受控 |
| 历史、修复、桌面外壳 | 148／148 | 测试临时项目 |
| 原会话、运行跟踪、成员、重试与预检 | 164／165 | Windows 不运行 POSIX 文件锁用例 |
| 桌面清单和构建边界 | 19／20 | 缺旧版 0.3.6 完整离线依赖，跳过该版命令行整包生成。已检查共用清单导入、资源边界和当前独立版构建规则 |
| 合计 | **920／924** | 4 项明确跳过，0 项失败。按完整测试标识核对无重复。单独运行的页面和原生程序未重复计入 |

**复现前提。** 从独立源码副本根目录执行，临时目录、用户目录、数据库及产物目录均指向专用空白测试区。禁用真实账号、外部后端和原生凭据测试。下列是已运行的测试命令，供复核选取。浏览器用本地 Playwright 和 Edge，联合验证将 `COAGENT_JOINT_ARTIFACTS` 设在测试区。桌面外壳另需受控 WebView2 环境。原生进程检查只在 Windows 运行。

```powershell
python -B -X utf8 -m unittest -v tests.unit.test_stop_scope tests.unit.test_stop_collaboration tests.unit.test_stop_file_order tests.unit.test_stop_boundaries
python -B -X utf8 -m unittest -v tests.unit.test_a4_startup_config tests.unit.test_a5_stop_start tests.unit.test_collaboration_actions tests.unit.test_collaboration_batches tests.unit.test_collaboration_entry tests.unit.test_collaboration_foundation tests.unit.test_collaboration_lifecycle tests.unit.test_collaboration_service tests.unit.test_attempt_identity tests.unit.test_production_deadline tests.unit.test_r4_waiting_scope tests.unit.test_a8_reception_boundaries tests.unit.test_recovery_closure tests.unit.test_req020_interrupted_receipts tests.unit.test_retry_coordinator tests.unit.test_r6_ready_groups tests.unit.test_r67_handoff_material tests.unit.test_r67_policy_boundaries
python -B -X utf8 -m unittest -v tests.unit.test_capabilities.FrontendTests tests.unit.test_capabilities.HttpTests tests.unit.test_c02_ui tests.unit.test_http_disconnect tests.unit.test_api_chat_http tests.unit.test_req018_routes tests.unit.test_req020_members tests.unit.test_req020_file_permissions tests.unit.test_req020_member_files tests.unit.test_execution_wiring tests.unit.test_execution_recovery tests.unit.test_desktop_shutdown tests.unit.test_desktop_events tests.unit.test_desktop_service
python -B -X utf8 -m unittest -v tests.unit.test_attempt_migration tests.unit.test_direct_answer tests.unit.test_isolated_stop tests.unit.test_req020_tool_activity tests.unit.test_req020_cancel_notice tests.unit.test_req018_repair_agent tests.unit.test_req018_delivery tests.unit.test_req018_watch_http tests.unit.test_desktop_shell
python -B -X utf8 -m unittest -v tests.unit.test_req020_receipt_display tests.unit.test_req020_receipts tests.unit.test_execution_sessions tests.unit.test_execution_tracking tests.unit.test_req020_member_control tests.unit.test_natural_retry tests.unit.test_grok_adaptation tests.unit.test_preflight_evidence
python -B -X utf8 -m unittest -v tests.unit.test_desktop_package tests.unit.test_desktop_standalone.PackagingTests
```

下列 10 个源码入口各运行成功。W4 的原生页面与退出、W7 的双窗口及检查脚本的请求分类、W8 的后台线程共 5 个额外入口，均在隔离证据区运行，未作为可分发程序纳入源码。15 个入口不重复计入上表。

**取证脚本更正。** W7 本轮首次运行时，脚本拦下了发往 `/api/progress/seen` 的请求，故该次未通过，不计入结论。未改产品。脚本改为按本机来源、对话、消息、运行和字段区分显示回执与停止，严格拒绝重复停止和其他写操作。16 组输入核实仅允许指定回执和单项停止。复跑双窗口时实际出现 1 次停止、0 次显示回执、0 次被拦请求。显示回执分类以单独的输入对照为证。

```powershell
node tests/unit/test_desktop_focus.cjs
node tests/unit/test_desktop_panels.cjs
node tests/unit/test_req015_text_chat_ui.cjs
node tests/unit/test_req020_members.cjs
node tests/integration/stop_scope.cjs
node tests/integration/r6_r7_joint_dom.cjs python --stop
node tests/integration/r6_r7_joint_dom.cjs python
node tests/integration/message_incremental_rendering.cjs
node tests/integration/text_chat.cjs
python -I -B -X utf8 -u tests/integration/stop_native.py
```

## 4. 暴露的问题和回归保护

- **前台和后台同时限制。** 历史全停请求和带查询参数的混合请求都必须拒绝。两条停止路径均以显式白名单接收。网页在视图过期时不再提交，后端另查原对象。保留正常只读查询的格式和错室 400 响应。
- **避免误报退出。** 提交成功后通知仍可能失败。按原运行、退出证据、释放与停止事件显示结果。旧版启动整理可把已有结论改为中断，现用真实服务重开检查原终态。使用退出证据不明、失败原因保留、预留未开工及错绑目标样本防止回归。
- **修正验证环境。** 独立调度器与完整服务的启动绑定不同。测试对本次临时库建立独立身份，保留原退出断言。桌面退出用例只代替原生确认回答，保留生产的冻结和取消恢复流程。
- **防止漏装模块。** 原桌面清单未包含新增模块，在只有所列源码的目录导入后端时失败。补齐[共用清单](../../tools/build_desktop.py)后，[清单导入](../../tests/unit/test_desktop_package.py)通过。这项检查不替代实际安装验收。
- **交付界限。** 架构和调用图同步更新，两篇共 11 处 Mermaid 解析及绘制通过。项目文件停止时序只覆盖受管操作，不承诺撤销外部已经发生的动作。用户未授权合入或发布。若复核发现越界、证据丢失或错误释放，暂停交付，按影响补查原用例。

## 5. 独立检视意见与返修

对照 `515378b2ac64`，首轮独立检视在 `056f7f3ece3c` 判定**需修改**。以下七项全部接受并落实至 `6ac4a90d252b`。原受影响结论转为待复核。表中均为作者复测结果，审核意见另由非作者签署。机制见[设计 §9.1](../design/REQ021_STOP_SCOPE_DESIGN.md)，反例与正例见[边界测试](../../tests/unit/test_stop_boundaries.py)。

| 意见及影响 | 原反例 | 修订位置与实测 |
|---|---|---|
| IR-03 · P0 · S01、S02、S05–S07 | 原工作未启动，将已绑定消息号换成本室同名成员的普通消息，旧逻辑会误取消普通消息。失败清理也会遇到此问题 | [影响核对](../../workbench/collaboration/stop_impact.py)与[原登记](../../web_chat.py)双向匹配。两种操作对错绑均拒绝，数据库逐项一致，通知 0 次。恢复正确绑定后，普通回答仍能启动、写回并完成。真实派发在写入消息到登记之间拒绝旧确认，登记后重新核对可停，未启动成员程序 |
| IR-01 · P1 · S06、S09、S10 | 超出历史页的旧目标在注销或后台交接失败后消失 | [消息](../../workbench/storage/web_store.py)与[任务](../../workbench/web/stop_http.py)补回本室目标。500 条常规消息外多出 1 条待核记录。21 张较新终态卡之外，旧的 503 已受理项及成功项在重开后分别保留待核与核实。原查询仍为 500 条及 20 项 |
| IR-02 · P1 · S05、S08、S11 | 12 秒已准时答复，尚有预留调用，到 180 秒丢失结束机会 | [待答核对](../../workbench/collaboration/production_deadline.py)只读复用调度依据。179,999、180,000、180,001、480,000 ms 持续可结束这一项。确认后原答复仍在，原调用取消，未产生到期快照或新派发 |
| IR-02b · P1 · S05、S08、S11 | 合法补充撤回独立工作许可后，原问题不变却不能停止 | 同代问题及补充操作和收件记录一致时发出新确认，旧确认失效。替换问题或删除收件记录均不提供操作，恢复后原项可结束 |
| IR-04 · P1 · S02、S05、S11 | 入口由 Codex 受理，Grok 负责，原判定找不到对应项 | 按入口和计划各自的身份核对。走真实建项路径，明确该计划后停止成功，核实释放。没有新增业务调用 |
| IR-06 · P1 · S10 | 普通执行的原占用代次为 0、负数或大于当前代次仍报已退出 | [释放判定](../../workbench/execution/stop_scope.py)与原运行交叉核对。0、−1、超出实际代次的两个值以及取消证据缺失均显示待核。原执行已释放后有更高代次的合法占用，旧结果保持核实，后继不受影响 |
| IR-05 · P2 · S05、S09 | 纯澄清时展示内部占位编号，通知前就作出停止承诺 | 不再把占位符列为待办。页面分别说明「将请求停止」、失去的回答机会、已收答复及不回退的文件修改。纯澄清项仍可结束 |

作者另补两组反例。第一组在切到 B 后收到 A 的 409，返回 A 时原提示已更新为未执行，B 的已有提示不变。第二组在没有在途执行且预算不足时保存准时答复。原卡曾把已收答复当作未回答。修订后确认框说明答复保留，当前项不虚列在途执行，180,000 ms 仍按时到期，轮次和答复未改。网页与受管页面均同时核对了预留等待和预算不足，WebView2 另作同样的放弃确认检查。

**复核层次。** §3 按六组最终日志中的完整名称计数。前端中两项以 Python 入口向 Node 提供页面脚本，未传入脚本的直接运行不构成可用结果。修订后按实际入口重跑。11 处图的图源和本地渲染环境没有变化，复用 §4 的渲染结果。审核、合入与正式验收按[状态记录](../requirements/tracking/REQ-021.md)分开处理。

## 6. 第二轮意见与复测

第二轮独立检视的对象是 `b3bdcb5d6f55056fb1efdde5b2f2e4c1fc8e63b2`。首轮七个反例均已通过，新增四项意见，累计判断仍为**需修改**。四项全部接受。在修订前的代码上，用新对照复现了全部四种偏差。以下均为 `455509572fc4d3f7dc4434b9f84f450861155d15` 的作者复测结果。[设计 §9.1](../design/REQ021_STOP_SCOPE_DESIGN.md)和[修订记录 §12](../drafts/REQ021_STOP_SCOPE.md)说明处理依据。

| 编号与影响 | 原反例 | 修订与复测 |
|---|---|---|
| IR-07 · P1 · S06、S09、S11 | 有在途回答时，旧接口请求 2 条或 500 条会收到 3 条或 501 条。较新的桥接记录也会受影响 | [查询入口](../../web_chat.py)只为已核验的停止视图补充消息。[分页合并](../../workbench/storage/web_store.py)区分未请求与已核实但无活动登记。缺视图、缺能力、两者皆缺和视图错误的普通查询均保持原页，无停止字段。有效视图可找回目标。已退出及混合来源也通过 |
| IR-08 · P1 · S02、S05、S11 | Codex 先澄清，用户回答后将分工交给 Grok，原负责人不再等于现任负责人。合法的第二次待答缺少结束操作 | [范围核对](../../workbench/collaboration/stop_impact.py)复用[原澄清定义](../../workbench/collaboration/interrupted_receipts.py)，核对入口、冻结的原占位计划、接收证据和新分工。同人、一次与连续两次澄清后换人均可结束。原确认失效。改错成员、撤掉交接证据、改坏来源或把原调用改回在途时拒绝，不改变存储、不通知 |
| IR-09 · P1 · S06、S07、S09、S10 | 受控替换同一计划、调用、消息、成员和房间的本机登记，旧通知会将替代登记设为取消。未观察到异室真实进程被终止 | [操作](../../workbench/collaboration/collaboration_actions.py)提交前复核原登记。[接手](../../workbench/collaboration/collaboration_service.py)只传本操作对应的原引用，[通知](../../workbench/workers/dispatch.py)复核对象和代次。取快照时更替返回 409，提交后更替则保留待核。换成其他调用或复制原代次也不能取消新对象。停止、清理两组都通过。另一路后台抢先检查时不能凭编号通知原槽位，原通知仍可处理一次 |
| IR-10 · P2 · S06、S09 | 旧协作后已有 505 条新消息，含 20 条较晚的取消。原协作刚结束，注销登记后，卡片仍在而原消息离开可见页 | 先核实原消息，再把待处理消息的时间和取消状态一起提交。停止和失败清理后，已核验的当前窗口都能找回恰好一条原取消消息和相应任务卡。普通读者只见原 500 条。保留既有消息号、已完成的答复和原失败原因 |

[专项测试](../../tests/unit/test_stop_boundaries.py)新增 9 项。长历史 3 项，派发登记更替和后台竞争 2 项，澄清委托及反例 4 项。将失败样本和分组内的子项单独用于定位，不重复计入 §3。W1–W7 使用修订版重新验证，原始截图共 24 张，包含双窗口六张、两种入口各八张、双路协作两张。原生 WebView2 另有断言记录。11 处图源与上次绘制时一致，沿用渲染结果。独立意见和正式合入事实仍须单独查证。

## 7. 第三轮意见与收尾复测

第三轮累计检视至 `906e14ca1b210f36fe6ee9e267f19d76e4f302bc`，结论为**需修改**。前 11 项修订均获确认。两项新增 P1 均接受，原 S08、S11 结论退回待复核。下表针对 `92db8c637cd00c0d73e42778901fc9706712c9f2`。依据见[形成稿 §13](../drafts/REQ021_STOP_SCOPE.md)和[设计 §9.2](../design/REQ021_STOP_SCOPE_DESIGN.md)。

| 编号与影响 | 原反例 | 修订与复测 |
|---|---|---|
| IR-11 · P1 · S08、S11 | 原成员已登记、还未执行，主动收尾先通知。登记注销后无人继续，推进两个期限扫描点仍未交付 | [操作存储](../../workbench/collaboration/collaboration_actions.py)核对原调用、消息、成员、尝试及唯一待办事件，[调度服务](../../workbench/collaboration/collaboration_service.py)在原登记移除后复核原释放条件，仅在同一次主动收尾已确认时继续。未放松 IR-09 的登记核对。原执行 0 次，汇总恰好 1 次。操作正文与收尾不符或释放未确认时，保留待核，汇总 0 次 |
| IR-11b · P1 · S08、S11 | 注销后、原调用返回前，通知已确认。旧取消结果把主动及到期收尾从可汇总改成失败 | 只接受原登记已撤回且确无执行的证据，旧取消不覆盖已确认的决定或原因。主动与到期均获得一份最终结果，停止后 0 次。原预留轮次保留，未重复扣减。新停止在汇总启动前生效时仍阻止汇总 |

**同一路径复现。** [WaitingPlanTests](../../tests/unit/test_stop_boundaries.py)经真实回环请求、协作登记、事件处理、原调度和两次扫描，固定通知相对注销与旧结果的先后，用受控响应替代厂商调用。修订前首批 10 项新增检查中 4 项失败，其中 1 项还发现主动收尾后，原待答计时可能暂时遮住新的停止操作。修订在同一事务结束本项计时。新卡可发起新的确认，旧确认仍然失效。本轮共增加 15 项，计入 §3。没有更改 1.1 的验收条件。

**另用生产后台线程核对。** 下表每格独立建库。让通知在成员注销前、刚注销但结果未归并、结果归并后分别到达。每格都比较同库 B 的任务视图，并在 190,000 和 480,000 ms 复查。均无原执行启动，无活动登记残留，B 未发生变化。预算只指工作台的调用轮次，无法据此确定服务商费用。此 12 组不叠加到 §3 的单元测试总数。

| 决定或条件 | 注销前 | 刚注销 | 归并后 | 预算、记录与最终正文 |
|---|---|---|---|---|
| 按当前成果给结论 | 交付一次 | 交付一次 | 交付一次 | 保留 1 次预留，只新增 1 次汇总，有最终正文 |
| 到期收尾 | 交付一次 | 交付一次 | 交付一次 | 同上，且仅有 1 份到期快照 |
| 确认停止 | 已停止 | 已停止 | 已停止 | 只保留 1 次预留，未汇总，无最终正文 |
| 原释放检查返回未确认 | 待核 | 待核 | 待核 | 同一事件未结算，未汇总，无最终正文 |

作者已重新核实 S08、S11，独立复审从最初基线核对全部累计变更。源码中的状态记录截止于提交复审，审核结果由绑定最终提交和树的独立意见给出。

## 8. 原独立检视结论及复用条件

原作者在 §5–§7 分别处理累计 13 项问题。非作者 req021_independent 于 2027-01-01 16:07:37 +08:00 在原独立检视结论中记录用户期望对齐符合、通过。原比较基线为 `515378b2ac64b0e6ccc8d5ba46c40b28e87904a4`，审核对象为 `0468434e33880711470c25bce04a6a1ec6866f41`，树为 `e1c315c0d5a119c79c7ece2a601c35b295739f5e`。旧版的 1 项 P0、10 项 P1、2 项 P2 均已复核解决。独立复跑 72 项通过，另核四路进程、8 组补充时点与缺证、3 组准入后退出未明。未计入 §3 的作者统计。该结论不含正式合入、发布或安装授权。

本页 §1–§7 是该次独立版本的事实记录。转入主线基线时，重新比对代码与测试文件、检出字节、运行场景和载荷，见[合入候选专项核对](REQ021_INTEGRATION.md)。原结论不能直接批准新提交。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 16:28:56 +08:00 | REQ-021／复审交接 | 原三轮返修→记录第四轮独立意见 | [U5 与取舍](../drafts/REQ021_STOP_SCOPE.md) §14 | Codex 依用户 U5 整理，本机时钟 | 隔离评审版本与候选分别标注 |
| 2027-01-01 15:53:46 +08:00 | 1.3／第三轮返修 | 第三轮需修改→作者已复测，交完整独立复审 | [修订依据](../drafts/REQ021_STOP_SCOPE.md) §13 和本文 §7，代码 `92db8c637cd0` | Codex 根据独立意见，本机时钟 | S08、S11 的通知时序，原判据、六组回归、补充入口和双窗口证据 |
| 2027-01-01 15:29:22 +08:00 | 1.2／第二轮返修 | 第二轮需修改→作者已复测，交完整独立复审 | [修订依据](../drafts/REQ021_STOP_SCOPE.md) §12 和本文 §6，代码 `455509572fc4` | Codex 根据独立意见，本机时钟 | 更新六组去重计数，复测原判据、声明取消的时间、澄清委托与后台交接 |
| 2027-01-01 15:05:48 +08:00 | 1.1／首轮返修 | 首轮需修改→作者已复测，交独立复审 | [修订依据](../drafts/REQ021_STOP_SCOPE.md) §11 和本文 §5，代码 `6ac4a90d252b` | Codex 根据独立意见，本机时钟 | S01–S12，双窗口、长历史、待答、归属、退出和证据限制 |
| 2027-01-01 14:29:49 +08:00 | 1.0／隔离实测 | 新建→绑定代码 `34a22fd25739` | [U4 和实施记录](../drafts/REQ021_STOP_SCOPE.md) §10，本文 §1–§4 | Codex 作者核对，本机时钟 | S01–S12、工作台实测和未覆盖项，独立审核另计 |
