# REQ-021　合入候选专项核对

**本次只准备候选。** 在 A 停止一条普通回答，另外三路均正常完成。在任务卡结束一项已开始的协作，原执行者退出，后续负责人和汇总没有启动。原先的跨对话和同室批量停止均未保留。原阶段与本轮结果按版本分列。

[需求 1.1](../requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md) · [设计 0.2 §10](../design/REQ021_STOP_SCOPE_DESIGN.md) · [U5](../drafts/REQ021_STOP_SCOPE.md) §14 · [原验证记录](REQ021_STOP_SCOPE.md) · [状态](../requirements/tracking/REQ-021.md)

## 1. 版本和选择

| 核查项 | 实测与限制 |
|---|---|
| 主线目标 | 本地 `main` 为 `644ea554ab99aee33120ec67a1c346a1e6034c73`，树 `a5c0ce27a28a477a4f0cb8181b38d52e2e33cd7a`。核查时暂存、工作区和非忽略的未跟踪项均无待处理项，未发现进行中的合并、变基等操作。已缓存 `origin/main` 指向同一提交。未联网查询远端 |
| 隔离方式 | 仅导出该提交、对应树和版本文件。在独立仓库用同一父提交起 `feat/req021-stop-scope`，无远端、共享对象库或关联工作树。主项目只读，未复制原库、账号或 Git 配置 |
| 已核实输入 | 主项目检出与独立 Windows 检出对照 675 份，558 份字节一致，117 份仅换行差异。与原隔离起点的 **Git 对象** 比较，183 份相同，487 份仅换行不同，5 份为索引，另有 9 份设计阶段新增材料。两组分母与比对层次不同 |
| 参考版本 | 原隔离检视 `0468434e33880711470c25bce04a6a1ec6866f41`。原先的 61 份变更与非作者意见已比对签署清单。保留 22 份运行代码和工具、21 份测试。按主线重新组织文档，不整仓复制历史 |
| 本轮受测提交 | `60659d543272e2e13d1c5f0687a1e41db22bad24`，树 `a5ebd0aac5f2be3675679032316f77e8d273c5e1`。本页统计以该代码和测试版本为准，后继文档提交需单独核对实际差异。交付版本、树、审批及适用性单独绑定，未将原审批外推 |
| 复用依据 | 构建白名单内 189 个程序文件与原检视版逐字节相同，测试变化限于 8 份新增测试的 Windows 行尾。功能范围、验收判据和已核对的图源未变。原 924 项结果保留在[原记录 §3](REQ021_STOP_SCOPE.md)用于追溯。下列新结果独立计数 |
| 文档边界 | 只取停止相关来源和判据，原方案中的跨房间清单留作废弃记录。S12 所说 F10 是相邻文件保护议题的时序对照编号，本文独立列出停止判据。本轮没有改变文件替换策略 |

## 2. 检出、构包与交接

1. 先按主线原规则检出。189 个程序文件中 3 个新增的 Python 模块变为 CRLF，清单从 `5f5f2d7b…` 变为 `0b5dc158…`，载荷内容总量增加 590 字节。没有其他文件的内容变化。
2. 在[检出规则](../../.gitattributes)只为 3 个模块指定 LF。旧版工具锁定的 107 个文件和独立版锁定的 36 个输入均使用本地已核对材料，逐项比对成功。旧工具的实际构包用例已通过，补足原记录该项跳过。
3. 在只含主线基线的另一份独立仓库接收代码提交，校验交接对象、前置提交、祖先关系、文件清单、差异及 `git fsck`。686 个跟踪文件中，新增 11 份，修改 33 份，未删除或改名。其余文件未改。该步只涉及不含文档的代码交接。含文档提交按 §5 单独核对。
4. 在原隔离源、代码准备目录与独立接收目录分别调用[独立版构包器](../../tools/build_standalone.py)的 `package`，逐项检查路径、大小、分类、摘要、入口绑定及重复项。三份内容清单一致，均为 `5f5f2d7b8c598d449c08d9a4791d5eaf8fc9627c22316a7249af761a029bff1a`。对照主线原 1,198 项增加 3 项、变更 16 项，合计 1,201 项。运行时、依赖和第三方声明无变化。
5. 仅核对载荷和入口。没有生成供用户更新的独立安装器。保留的构建输入版本 0.4.21 与已有版相同，不能据此对现有用户执行同版升级。将来若发布，先另定版本，验证安装器与跨版本更新。

## 3. 回归范围和结果

本轮运行 Windows 11 x64、Python 3.13.7、Node.js 22.20.0 和 Edge 159.0.4402.78。使用临时工作区、独立空数据库、受控时钟和本机回环服务。混合场景使用受控程序，不连接真实账号。

| 范围 | 通过 | 跳过 | 为何选取 |
|---|---:|---:|---|
| 四个停止专项模块 | 71 | 0 | 单目标、计划影响、原登记、文件准入和早晚通知 |
| 入口和收尾 | 204 | 0 | 普通与协作共用的派发、手动收尾、超期、未退出、原回执 |
| 页面与服务边界 | 165 | 1 | 共享及普通文本、权限、连接、工作台退出和恢复。POSIX 文件锁仅在相应平台适用 |
| 旧版工具与独立版打包 | 20 | 0 | 新模块必须实际进入载荷，旧版白名单仍需可用 |
| 去重合计 | **460** | **1** | 461 个用例均属于上轮 924 项，失败与错误均为 0。不把 460 与上轮通过数相加 |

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

另核 13 个入口，含网页和受管模式、双窗口与请求分类、双路停止和正常放行、原生进程、桌面退出、WebView2、12 组线程时点、增量渲染、焦点及两种普通文本检查。与表中用例分列。实测截图共 24 张，网页与受管页面各 8 张、双窗口 6 张、双路协作 2 张。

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

用户仅授权准备。需将含文档的提交在独立目标上完整接收，核实代码提交之后只有预期文档，另将自动化入口和本地结果按真实版本绑定，取得非作者对实际候选的结论。图文与工作流按本地实际内容说明。远端工作流状态不由本地测试推断。

后续只有在用户另行授权、目标分支和审核内容仍一致、没有阻断项时才安排合入。目标前移或新增改动需复核重叠文件、行为、相关验证和审批。若不再采用候选，保留原工作台和原库即可。正式切换时应配套更新页面与服务，刷新旧页面。切换前有在途执行须先按工作台原有退出规则处理，不能把本次试验当作允许批量停止的依据。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 16:28:56 +08:00 | REQ-021／候选验证 | 无→按主线基线记录 | [U5 与取舍](../drafts/REQ021_STOP_SCOPE.md) §14 | Codex 依用户 U5 整理，本机时钟 | 当前合入候选，未合入 |
