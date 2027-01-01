# REQ-021　合入候选专项核对

**本次只准备候选。** 在 A 停止一条普通回答，另外三路均正常完成。在任务卡结束一项已开始的协作，原执行者退出，后续负责人和汇总没有启动。原先的跨对话和同室批量停止均未保留。原阶段与本轮结果按版本分列。

[需求 1.1](../requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md) · [设计 0.2 §10、§11](../design/REQ021_STOP_SCOPE_DESIGN.md) · [U5](../drafts/REQ021_STOP_SCOPE.md) §14–§16 · [原验证记录](REQ021_STOP_SCOPE.md) · [状态](../requirements/tracking/REQ-021.md)

## 1. 版本和选择

| 核查项 | 实测与限制 |
|---|---|
| 主线目标 | 本地 `main` 为 `644ea554ab99aee33120ec67a1c346a1e6034c73`，树 `a5c0ce27a28a477a4f0cb8181b38d52e2e33cd7a`。核查时暂存、工作区和非忽略的未跟踪项均无待处理项，未发现进行中的合并、变基等操作。已缓存 `origin/main` 指向同一提交。未联网查询远端 |
| 隔离方式 | 仅导出该提交、对应树和版本文件。在独立仓库用同一父提交起 `feat/req021-stop-scope`，无远端、共享对象库或关联工作树。主项目只读，未复制原库、账号或 Git 配置 |
| 已核实输入 | 主项目检出与独立 Windows 检出对照 675 份，558 份字节一致，117 份仅换行差异。与原隔离起点的 **Git 对象** 比较，183 份相同，487 份仅换行不同，5 份为索引，另有 9 份设计阶段新增材料。两组分母与比对层次不同 |
| 参考版本 | 原隔离检视 `0468434e33880711470c25bce04a6a1ec6866f41`。原先的 61 份变更与非作者意见已比对签署清单。保留 22 份运行代码和工具、21 份测试。按主线重新组织文档，不整仓复制历史 |
| 首轮 M1 | 代码 `60659d543272e2e13d1c5f0687a1e41db22bad24`，含文档 `db94119e0c5d409ffa9586199d6a50f6d1fb07a9`。受测 461 项，460 通过，1 跳过。独立检视发现 2 项 P1、1 项 P2，需修改。保留原记录，不交付该版用于合入 |
| 第二轮 M2 | `0043191da6cef80a22d814c04cf0f1cf06dc6047`，树 `e38d9197a3c3c236644fa68e11884bd6cc404580`。M1 后只调整 3 个产品文件和 1 份测试。含文档 `01e17b3da2506a6effe3d8daf48b8e07182770b5`，465 项中 464 通过、1 跳过。复审确认首轮三项已解决，另发现 M2-01 需修改 |
| 本轮受测提交 M3 | `9469bf443de3246bb0e05434d837825113c44307`，树 `ed33cb4b8cb0131d401bbe39a96569930e5330fe`。与 M2 相比仅修正一处退出展示判断及其测试。§3 按此次复跑计数，含文档的交接版本、树及独立意见另行绑定 |
| 复用依据 | M1 构建白名单内 189 个程序文件与原检视版逐字节相同，测试变化限于 8 份新增测试的 Windows 行尾。功能范围、验收判据和已核对的图源未变。原 924 项结果保留在[原记录 §3](REQ021_STOP_SCOPE.md)用于追溯。下列新结果独立计数 |
| 文档边界 | 只取停止相关来源和判据，原方案中的跨房间清单留作废弃记录。S12 所说 F10 是相邻文件保护议题的时序对照编号，本文独立列出停止判据。本轮没有改变文件替换策略 |

## 2. 检出、构包与交接

1. 先按主线原规则检出。189 个程序文件中 3 个新增的 Python 模块变为 CRLF，清单从 `5f5f2d7b…` 变为 `0b5dc158…`，载荷内容总量增加 590 字节。没有其他文件的内容变化。
2. 在[检出规则](../../.gitattributes)只为 3 个模块指定 LF。旧版工具锁定的 107 个文件和独立版锁定的 36 个输入均使用本地已核对材料，逐项比对成功。旧工具的实际构包用例已通过，补足原记录该项跳过。
3. 在只含主线基线的另一份独立仓库接收代码提交，校验交接对象、前置提交、祖先关系、文件清单、差异及 `git fsck`。686 个跟踪文件中，新增 11 份，修改 33 份，未删除或改名。其余文件未改。该步只涉及不含文档的代码交接。含文档提交按 §5 单独核对。
4. 首轮 M1 在原隔离源、代码准备目录与独立接收目录分别调用[独立版构包器](../../tools/build_standalone.py)的 `package`，逐项检查路径、大小、分类、摘要、入口绑定及重复项。三份内容清单一致，均为 `5f5f2d7b8c598d449c08d9a4791d5eaf8fc9627c22316a7249af761a029bff1a`。对照主线原 1,198 项增加 3 项、变更 16 项，合计 1,201 项。运行时、依赖和第三方声明无变化。
5. M2 运行同一构包步骤，1,201 项共 59,212,883 字节，清单 `36ccf36f1b51cb8b05389866939e6cceffdbd716673738b8c6461aa1812e45a7`。相比 M1 只变化[影响范围](../../workbench/collaboration/stop_impact.py)、[历史展示](../../workbench/storage/web_store.py)和[执行域核对](../../workbench/execution/stop_scope.py)。相比主线仍为新增 3 项、变更 16 项。
6. M3 同一路径复核 1,201 项共 59,212,847 字节，清单 `557fe171c57c089dade0f83c87c921caa62e7e998bd88e524ced2cb3d4da439b`。与 M2 逐一比对，仅 `workbench/collaboration/stop_impact.py` 内容变化。与主线对照仍为新增 3 项、变更 16 项。
7. 仅核对载荷和入口。没有生成供用户更新的独立安装器。保留的构建输入版本 0.4.21 与已有版相同，不能据此对现有用户执行同版升级。将来若发布，先另定版本，验证安装器与跨版本更新。

## 3. 回归范围和结果

本轮运行 Windows 11 x64、Python 3.13.7、Node.js 22.20.0 和 Edge 159.0.4402.78。使用临时工作区、独立空数据库、受控时钟和本机回环服务。混合场景使用受控程序，不连接真实账号。

| 范围 | 通过 | 跳过 | 为何选取 |
|---|---:|---:|---|
| 四个停止专项模块 | 76 | 0 | 单目标、计划影响、原登记、文件准入和早晚通知 |
| 入口和收尾 | 204 | 0 | 普通与协作共用的派发、手动收尾、超期、未退出、原回执 |
| 页面与服务边界 | 165 | 1 | 共享及普通文本、权限、连接、工作台退出和恢复。POSIX 文件锁仅在相应平台适用 |
| 旧版工具与独立版打包 | 20 | 0 | 新模块必须实际进入载荷，旧版白名单仍需可用 |
| 去重合计 | **465** | **1** | 466 项，含原集中的 461 项及新增 5 项。含扩展用例，按测试标识去重。失败与错误均为 0 |

### 工作台运行场景

以下每行适用于 §1 本轮受测提交。完整前置条件和判据见[原记录 §1–§2](REQ021_STOP_SCOPE.md)与[需求 §5](../requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md)。本轮场景均符合相应隔离检查，尚未开展真实账号或正式安装后的验收。

| 对应判据 | 本轮动作 | 观察和判定 |
|---|---|---|
| S01、S03 | 两个窗口同时运行 A 的三路与 B 的同名成员，只点 A 的第 2 条。另用同库的待答对话 C 对照 | 仅一份停止请求，仅消息 2 取消，3、4、6 完成，四个退出均已确认，占用均已释放。C 的原截止时间保持不变 |
| S02、S05 | 从成员消息和任务卡核对协作影响，先返回，再确定。另测两名执行者与正常放行组 | 单项说明一致。停止组原分工一次、执行两次，负责人新调度、汇总和迟到终态覆盖均为 0。另一组按常规流程完成 |
| S04、S06、S09 | 检查旧入口、伪造批量、切换后旧请求、重复点击、回复丢失与迟到 | 旧入口不能发起批量，失效请求被拒。A 的迟到结果不改写 B 的控件与提示 |
| S07、S10 | 清理失败残留，分别注入关联不符、退出未知、通知迟到等情况 | 只处置有原登记证明的残留，保留失败原因。主动收尾和到期收尾每组最多汇总一次。明确停止或退出待核均不启动汇总 |
| S08 | 启动前后撤回并让其他受控进程继续 | 仅原目标被处理，另一执行正常结束。用户明确发起的新请求可以完成，没有复用旧请求 |
| S11 | 启动网页、受管页面、Windows WebView2，切换普通文本，尝试应用退出并撤回 | 共享和普通停止分离，撤销退出后两个页面恢复。500 行未变化的消息连续刷新 20 次，观察到的消息子树变更为 0 |
| S12 | 在写入准入前、临界区内、已写后分别停止 | 先停没有新增写入。已经写入的内容与回执保留，未证实退出不能放开依赖 |

另核 13 个入口，含网页和受管模式、双窗口与请求分类、双路停止和正常放行、原生进程、桌面退出、WebView2、12 组线程时点、增量渲染、焦点及两种普通文本检查。与表中用例分列。另补时序对照、浏览器复核及载荷对照。实测截图共 29 张，网页与受管页面各 8 张、双窗口 6 张、双路协作 2 张、意见专项 5 张。

### 首轮独立意见与修正后对照

非作者对 M1 的结论为需修改。使用同一份[回归文件](../../tests/unit/test_stop_boundaries.py)中的以下 5 个用例，对 M1 程序逐一复现，对 M2 逐一验证。5 项已计入上表，两个方案的结果不相加。时钟使用毫秒，入口、SQLite、调用预留、执行记录和回环 HTTP 均经过工作台，外部答复及先后顺序由测试控制。

| 编号及判据 | 原问题与用例 | M2 观察 |
|---|---|---|
| M1-01 · P1 阻塞 · S07、S08 | 独立工作已失败且退出未知，旧问题到期前无清理入口。`test_failed_plan_residual_is_actionable_before_the_old_question_expires` | 12,000 时已有入口。改错所属对话或额外混入一条未决问题时，旧请求返回 409，未触发取消。恢复原证据，在 179,999 清理一次，180,000 跨截止再扫描。原失败原因、占用及 B 的待答保持。没有重启业务 |
| M1-01 · 已收件 | `test_cleanup_preserves_received_answer_and_rechecks_retired_question` | 准时提交的答复保留。扫描先改变旧问题状态时，旧凭据返回 409。重新核对后只接受本项清理 |
| M1-02 · P1 阻塞 · S09、S10 | 执行先完成，用户在业务接收前结束原计划。M1 卡片显示已核实，原消息一直待核。`test_finished_before_stop_and_before_reception_reports_exit_without_rewriting_run` | 原预留调用与待接收消息取消。原执行仍为 `completed`，取消标志为 0，确认退出为 1。首次读取和服务真正重开后，两处都认定已退出，未重新派发 |
| M1-02 · 反例 | `test_finished_call_with_conflicting_evidence_never_claims_exit` | 原启动与执行状态、退出或代次冲突时，两处均待核。已完成原运行缺匹配事件、对话绑定或已取消的调用时，消息待核。不从任务卡推断消息身份 |
| M1-03 · P2 · S09、S10 | 损坏代次传给 SQLite，导致整页断连。扩展 `test_exit_needs_a_valid_original_fence_but_allows_a_later_domain_owner` | 2⁶³、2¹⁰⁰ 均只让原条目待核，同页另一条仍可停止。更高代次的新占用得到保留。普通回答缺取消证据仍待核 |

首轮三份回环样本的四张截图仍由浏览器实际采集。失败项在原问题到期前可点「清理本项残留」，一次请求后显示「清理已受理，退出待核」。成功退出后停止接收的样本经服务重开，任务卡和原消息均已核实。代次损坏时旁边的有效操作仍在。另按五种顺序检查失败、成功、接收前已确认失败、接收前退出未知、收到答复后失败。每个样本只有一次原独立调用，B 的数据没有变化。


### 第二轮独立意见与拒收对照

M2-01 为 P1 阻塞，关联 S09、S10。[新增回归](../../tests/unit/test_stop_boundaries.py) `test_rejected_owner_finished_before_stop_retains_failed_run_and_confirmed_exit` 在 M2 上稳定复现。原来已覆盖的两组完成和矛盾证据对照均未发现该问题。M3 复跑三组通过，计入上表，不重复加总。

| 核对点 | 观测 |
|---|---|
| 触发条件 | 澄清后负责人重新分工，受控答复缺少协议内容。调用仍为预留，原消息待接收，原运行已为 `failed`、取消标志 0、退出确认 1。此时通过新任务卡只结束 A 的原计划，返回 200 |
| 版本差异 | M2 任务卡已确认退出，消息仍待核。M3 取消业务接收后原消息与卡片均确认退出。运行保留失败，没有改成成功或取消。服务重开后两处仍一致，无重新派发，B 的原待答及记录不变 |
| 受管对照 | 回放独立者的受控子进程复现，实际由执行器启动 Python 并确认退出。保留原退出证据和失败记录，重开前后相符。另在浏览器保留重开结果。未调用厂商程序 |
| 反向检查 | 在临时库中组合 6 种状态、取消与退出标志、两处退出记录和结果是否一致，共 432 组。其中 3 组确认退出、2 组确认未启动、427 组待核。另将 15 处原记录或事件关联分别改错，均未误报退出。人工构造的组合只验证判断分支 |

首轮受管重开探针尝试重复建立已有的临时项目，提前退出。改为保留原项目及其身份，重新构造服务和桌面上下文后通过。只修正本轮外部探针，受测产品与判据未因此变更。

## 4. 复现和约束

只在独立的干净检出运行。为本机进程指定隔离的用户目录、临时目录及空库，关闭真实模型与凭据开关。使用新的空目录作为截图和协作证据位置。浏览器专项需要可用的 Playwright 和 Edge。旧版 CLI 构包需在检出目录同级备妥经[锁定清单](../../tools/desktop-deps.json)核验的 `deps`，不得借用个人数据目录。四个用例组按以下命令分别计数。

~~~powershell
python -B -X utf8 -m unittest -v tests.unit.test_stop_scope tests.unit.test_stop_collaboration tests.unit.test_stop_file_order tests.unit.test_stop_boundaries
python -B -X utf8 -m unittest -v tests.unit.test_a5_stop_start tests.unit.test_a8_reception_boundaries tests.unit.test_collaboration_actions tests.unit.test_production_deadline tests.unit.test_collaboration_lifecycle tests.unit.test_collaboration_service tests.unit.test_r4_waiting_scope tests.unit.test_recovery_closure tests.unit.test_req020_interrupted_receipts
python -B -X utf8 -m unittest -v tests.unit.test_c02_ui tests.unit.test_req020_file_permissions tests.unit.test_execution_wiring tests.unit.test_preflight_evidence tests.unit.test_execution_recovery tests.unit.test_desktop_shutdown tests.unit.test_http_disconnect tests.unit.test_api_chat_http
python -B -X utf8 -m unittest -v tests.unit.test_desktop_package tests.unit.test_desktop_standalone.PackagingTests
~~~

页面与进程检查的仓内入口示例如下。在测试进程内把 `COAGENT_PLAYWRIGHT_MODULE`、`COAGENT_BROWSER_EXECUTABLE`、`PYTHON` 指向本机可用的 Playwright 模块、Edge 与 Python 3.13.7。`COAGENT_STOP_EVIDENCE` 和 `COAGENT_JOINT_ARTIFACTS` 分别指向已建好的空截图目录和协作证据目录。协作两行分别使用新的临时工作区。不运行安装器或模型。

~~~powershell
node tests/integration/stop_scope.cjs
node tests/integration/r6_r7_joint_dom.cjs python --stop
node tests/integration/r6_r7_joint_dom.cjs python
node tests/integration/text_chat.cjs
node tests/integration/message_incremental_rendering.cjs
node tests/unit/test_desktop_focus.cjs
node tests/unit/test_req015_text_chat_ui.cjs
python -I -B -X utf8 -u tests/integration/stop_native.py
~~~

**纠偏记录。** 首次清点把工作目录与检出目录的每处行尾差异均当成内容变化，随后分别比对原始字节和统一行尾后的正文。还发现主线已有 CRLF Git 对象，已按原文件分别比对，未对整仓执行格式化。外部时序检查首轮因只认上轮分支，在执行业务前退出。仅将校验改为当前分支、代码提交及其父提交，12 组均通过。早期检查不计成功。

## 5. 合入前的决定

用户仅授权准备。M1、M2 已验证快进条件、回退和本机离线工作流。M3 需将含文档的提交在独立目标上完整接收，逐一核实三次代码提交及其各自的纯文档后继提交，另将自动化入口和本地结果按真实版本绑定，取得非作者对实际候选的结论。图文与工作流按本地实际内容说明。远端工作流状态不由本地测试推断。

后续只有在用户另行授权、目标分支和审核内容仍一致、没有阻断项时才安排合入。目标前移或新增改动需复核重叠文件、行为、相关验证和审批。若不再采用候选，保留原工作台和原库即可。正式切换时应配套更新页面与服务，刷新旧页面。切换前有在途执行须先按工作台原有退出规则处理，不能把本次试验当作允许批量停止的依据。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 17:33:24 +08:00 | REQ-021／M3 候选验证 | M2 复审需修改→补充拒收与重开对照 | [变更决定](../drafts/REQ021_STOP_SCOPE.md) §16 | 独立检视者 req021_merge_review 提出，Codex 处理，本机时钟 | §1–§5，S09、S10、整项交接 |
| 2027-01-01 17:05:59 +08:00 | REQ-021／M2 受测版本 | M1 发现偏差→M2 四组作者复查通过 | [变更决定](../drafts/REQ021_STOP_SCOPE.md) §15 | 独立检视者 req021_merge_review 提出，Codex 处理，本机时钟 | 当前候选与历史分列，待最终独立结论 |
| 2027-01-01 16:28:56 +08:00 | REQ-021／候选验证 | 无→按主线基线记录 | [U5 与取舍](../drafts/REQ021_STOP_SCOPE.md) §14 | Codex 依用户 U5 整理，本机时钟 | 当前合入候选，未合入 |
