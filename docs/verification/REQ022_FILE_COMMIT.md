# REQ-022　既有文件覆盖保护的隔离验证

**结论**　此前两种破坏原件的故障在隔离候选中均留下完整旧文。普通共享对话和指定协作写入人都能在满足条件时提交完整新文。即使文件已更新，工作台仍分别核对业务答复、回执和退出状态。这里记录隔离实测及其限制，版本进度见[追踪](../requirements/tracking/REQ-022.md)。

**后续验证另计。** [U5 针对性验证](REQ022_INTEGRATION.md)以当时受测版本和主线为依据，分别列出 M1 的 314 项、M2 的 350 项及 M3 的 391 项验证、新旧记录和包内检查。本文 600 项的数量和时间范围保持不变。U6 主线合入和复测见[合入验证 §7–§9](REQ022_INTEGRATION.md)。

## 1. 对象与判定

- [用户范围 U1–U4](../drafts/REQ022_ORIGIN.md)，[需求 1.0 §5](../requirements/REQ022_FILE_COMMIT_REQUIREMENTS.md)，[设计 1.0 §9–§11](../design/REQ022_FILE_COMMIT_DESIGN.md)。基线为 `8a98b5466a7bf8778ae4e876853e0d94f1d4cc99`。未递增发布版本，未接入正常工作区、账号及真实库。测试仅用各自独立的合成目录和库。
- 2027-01-01，本地 Windows 11，构建 26300，非提权，固定 NTFS，Python 3.13.7。受控客户端用合成请求替代厂商模型命令，实际经过项目授权、受管子进程、命名管道、宿主、Windows 事务、磁盘和回执。存储层断点另用最小夹具。三端分别指 Codex、DeepSeek Harness、Grok。不能把客户端替身当作在线实答。
- O 为原文 `ORIGINAL-0123456789`，N 为 `NEW-DATA`，X 为其他程序后来保存的版本。另有独立长短样本及宿主中断样本。用独立读回、文件身份、属性、同目录清单和非目标文件检查原件。按场景分开记录读、写、复读、回执、退出和业务结论，不能只看消息正文。

## 2. 旧损坏的复现

| 条件 | 基线实际文件 | 候选实际文件 | 候选判定 |
|---|---|---|---|
| 只写前三个字节 | `NEWGINAL-0123456789` | O | 未提交，拒绝 |
| 写完后截断抛错 | `NEW-DATA-0123456789` | O | 未提交，拒绝 |
| 正常保存 | N | N | 已编辑并从原路径核实 |
| 原文在预读后被外部改为 `external` | X | X | 拒绝使用旧依据 |

旧版先改可见原件，再判写入是否完整。仅将结果记为未知不能消除损坏。现有编辑的写、截断和同步只发生在未提交视图。切换成功后另开原路径复读，缺少成功依据时不作补偿写。短写与截断保留为自动化反例。

## 3. 分场景证据

下表按[内容与元数据](../../tests/unit/test_req022_file_commit.py)、[竞争](../../tests/unit/test_req022_competition.py)、[宿主和故障](../../tests/unit/test_req022_interruption.py)、[工具异常退出](../../tests/unit/test_req022_client_exit.py)、[受管通道](../../tests/unit/test_req022_managed_edits.py)及相邻模块分列。每一行仅在所列条件内成立。

| 场景 | 已验证的动作和结果 | 证据及适用界限 |
|---|---|---|
| F01 正常编辑 | 各端分别用独立项目进行一次普通改写和一次协作改写。普通 3/3、协作 3/3，均有读、编辑、复读各 1 条，退出已确认，批准目标之外变更 0。另测变长、变短、空文、中文、表情、BOM 与混合换行 | `ManagedEdits` 及两子类、`test_exact_text_identity_and_acl`。文件与子进程真实，在线三端在该候选上的行为仍未测 |
| F02 单次依据 | 同文不进写函数，修改时间、所有者与字节未变。无预读、只读、旧依据复用及不同大小写别名均被拒。再读后仍不允许同一受理重复写 | `test_same_text_no_write_and_no_second_use`、`test_wrong_baseline_or_mode`、[受管权限](../../tests/unit/test_req020_file_permissions.py) `test_read_then_modify_then_repeat` |
| F03 外改和换件 | 等长原地改写再恢复修改时间、同文同时间换件、替换父目录后放回同一件、打开原件后外部先改，均拒绝，保留 X。在事务关闭文件句柄到提交之间，其他进程不能写、删、换件或移动上级目录 | `test_target_changed_despite_equal_length_and_time`、`test_replaced_directory_with_same_file`、[同文替件](../../tests/unit/test_req020_member_files.py)、`CompetingEdits`。只保护当前操作，不禁止提交后的正常外改 |
| F04 权限 | 无工具与未调用单列。只读、目标越界、未指派、会话权限修订、停用与撤权后新操作不能写。核对未授权和实际被拒，不能仅凭没有写入断言拒绝原因 | [权限](../../tests/unit/test_req020_file_permissions.py)、[记录显示](../../tests/unit/test_req020_receipt_display.py)、[成员选择](../../tests/unit/test_req020_members.py)。历史三端实答适用性见 §4 |
| F05 输入和对象 | 单链接普通文本在 1,048,576 字节边界能保存并再读，超 1 字节源或目标、无效 UTF-8、零字节、无效字符拒绝。目录、硬链接、重解析、隐藏、系统、只读属性及敏感路径无越权编辑 | `FileCommitTests` 和[原通道边界](../../tests/unit/test_req020_member_files.py)。字节逐一比较，未对换行做归一化 |
| F06 准备失败 | 短写、截断、空间、同步、复核五个故障点均命中，调用提交 0 次，O、修改时间、权限及非目标清单未变。仅事务视图可进入已有文件的写函数 | `test_rollback_before_publish`，磁盘空间不足使用 I/O 故障注入，未填满真实卷 |
| F07 突然退出 | 宿主退出 5 个位置和工具退出 5 个位置分别检查。宿主在局部写入及提交前退出留下 O。提交后、复读后、记账后退出都留下 N。工具退出时宿主仍可完成已获准操作，最终有 N 但不能确认业务成功 | `HostExitTests`、`DisconnectedTool`，另见 §4。没有在操作系统提交函数内部注入，验证其前后边界 |
| F08 不误报 | 交付应答丢失、未确认提交、复读失败、外改、末条回执缺失、有效格式下宿主观察不符、关闭中断、退出不明，均不据模型的成功声明放行。歧义记待核，文件不被重写 | `TransactionFaults`、`ChannelTests`、[协作重开提示](../../tests/unit/test_req022_collaboration_view.py)、[记录](../../tests/unit/test_req020_tool_activity.py)、[中断接收](../../tests/unit/test_req020_interrupted_receipts.py)。重复字段及布尔计数不能冒充有效清单 |
| F09 竞争与占用 | 两室同读 O，先写入者完成并释放后另一间仍因旧依据被拒。写占用期另一间仍能读。另有占用句柄、可写内存映射和提交后外改，X 均保留 | `test_two_rooms_cannot_publish_twice_from_one_version`、`test_concurrent_room_writer_blocks_only_writes`、`CompetingEdits`。补充独立观察见 §4 |
| F10 停止与收紧 | 在操作之前先停，新增写 0 次。操作内停止要等已获准动作结束，另一间对话可继续。提交后停止保留成果。收紧请求在事务内开始，随后调用被拒，未回滚已提交内容 | 与 REQ-021 S12 共用[三个时序样本](../../tests/unit/test_stop_file_order.py)，另见 `test_tightening_waits_for_commit_and_applies_to_next_call` 与撤权用例 |
| F11 元数据 | 对照继承权限及显式保护的 DACL、所有者、组、创建时间、属性、链接数和文件身份。额外数据流保持原值并拒绝覆盖，原有同名旁件未改。能力缺失仍可读、排他新建 | `FileCommitTests`。无应用暂存正文或清理逻辑。事务日志由系统管理。卷类型、能力位与接口不可用采用受控反例 |
| F12 兼容与人工核对 | 不覆盖同名新建，原读取可用。一个项目持有写占用时另一项目的同名文件可单独写。异常后重新读取只产生读取记录。旧历史与原终态不被重算或补发 | `test_same_name_in_an_independent_project_does_not_share_write_state`、[恢复](../../tests/unit/test_req020_interrupted_receipts.py)、[显示](../../tests/unit/test_req020_receipt_display.py)。人工核对只读现场，无自动恢复写入或模型调用 |

## 4. 实验补充与复用

**可见性与保护窗口。** 另一进程每次重开同一路径读取，写入端交替提交 524,271 与 32,773 字节的两个版本共 50 次。观察 1,863 次，两种完整样本分别 1,131、732 次，读不到、缺件、混写均为 0。在其中 6 次关闭事务文件句柄、尚未提交时，扩展替换均失败。另测硬链接、额外数据流、属性、上层路径三处改名，均未抢占成功。已存在的链接和数据流在前置检查中另验。以上是本次采样，不能据此推算所有调度的失败概率。

**证据与恢复。** 在独立受管宿主分别于只写 3 字节、提交之前、提交之后、复读之后、记账之后直接退出。五次在合成运行库各留 1 条原运行、退出未确认。原路径前两次为完整 `original`，后三次为完整 `NEW-TEXT`。前四次末条记录不全，最后一次虽有完整读和编辑记录，仍缺退出证据。每份现场两次重新建立项目访问对象并开启新一轮成员存储，共 10 次均未能获得第二个写占用。另有将事务超时参数从正常的 30 秒缩短为 300 毫秒的故障实验，延迟至过期再提交得到待核，原文完整。仅模拟提交应答丢失时得到待核，新文完整。重开原记录、重启整台 Windows 及物理掉电属于不同证据。

**受限实答复用。** [原实答 §32.2、§35.4](DESKTOP_FIRST_RUN_FEASIBILITY.md)记录 Codex、DeepSeek Harness 在 0.4.20 及 Grok 在 0.4.16 的独立只读请求。各自读取 1、写入 0，退出已确认。沿用的是成员选择、只读上限和只提供 `read_file` 的依据。本次未开放任何额外工具，事务入口要求写授权且仅针对已有文件，读权限不能到达。单独复核了权限变更、未经授权直接请求修改及只读协作结果通道。三端旧版获准写入记录不证明本次事务成功。

**检查层次。** 对用户可见状态，用受管文件通道生成四组结果，分别在隔离工作台的实际页面回放已编辑、同文、条件不足、结果待核。四次均显示对应文案。页面回放只证明呈现。另用浏览器跑共享草稿、两窗口选择与延迟刷新。两张架构图的受影响图源实测可渲染。语义核对另沿[实际调用图](../architecture/WORKBENCH_CALL_FLOW.md)走读了授权、提交前拒绝、同文、提交后复读及关闭。没有用浏览器图像判断文件是否安全。

**随包对照。** 采用已有的 0.4.21 构建输入，核对依赖与 36 个离线包。对新生成的隔离负载按清单逐项复核 1,202 个文件，其中程序输入 190 项。解开后用随包解释器激活运行目录，对合成项目完成读、编辑、复读。未在用户系统安装或发布相同版本号的安装器。

### 4.1　独立检视后的返修对照

首轮 `fb5496e6` 的 452 项作者检查未覆盖两处阻塞，非作者结论为需修改。依据[形成记录 §9](../drafts/REQ022_FILE_COMMIT.md)，以下另列返修前后观察，最终批次见 §5。该轮记录不叠加到总数。

| 问题和方法 | 原样本 | 返修后 |
|---|---|---|
| R22-I01　保持通道开启，改变根、子目录或目标属性。另在准备和真正提交前争抢 | 预读后隐藏根或加系统属性仍可写。相对打开后改变两级目录属性也未拦住 | 共 17 组。读后和取事务保护前先变的 11 组，后续工具调用一律拒绝，原文件保留。准备和提交前 6 组属性变更均未得手，合法编辑完成。另以子进程测试两个目录均不可抢改、同层另一文件能独立写入。目录身份、创建时间、修改时间、所有者、访问控制及属性前后一致。模拟缺属性权限或目录身份不符时未进入正文写函数。见 `FileCommitTests` 及 `CompetingEdits` |
| R22-I02　独立程序持有同一非缓冲句柄，提交前后分两次取数 | 原文为 12 个 O，新文为 10 个 N。先取两字节再跨提交续读的程序可拼得 2 个 O 加 8 个 N | 单独复核事务前打开、正式提交前打开两种时序，均重现外部跨调用拼接。重新打开原路径前后分别是完整的 12 个 O 和 10 个 N。受管读取在未提交冲突中拒绝，之后读到完整 N。补明[设计 §11](../design/REQ022_FILE_COMMIT_DESIGN.md)的边界，不对外部读者承诺跨调用快照 |
| R22-I03　把受管协作者的原始操作记录交给受控分工、接收与持久层，再重新打开记录 | 两次均显示缺回执。拒写的任务卡无提示，提交丢应答的卡片只写待核 | 明确拒绝时原值 `original` 保留。真提交后模拟应答丢失时新值 `converted` 保留。两次历史及卡片各自一致，前者解释拒绝和 NTFS 前提，后者提醒先查原件和退出状态、勿重发。均只执行一次协作者和一次负责人，原任务失败、依赖待执行。另测丢末条、只读未改、先新建成功再拒绝覆盖，以及 10 组错配和缺证。见 `CollaborationViews` |

协作页面使用实际历史读取与公开任务结果，在本机回环服务中映射到演示对话。一次传入缺少来源的裸存储行被页面拒绝，改用 `fetch_messages` 的完整输出。两张截图分别在聊天和任务卡命中同一句提示，页面发送 0 次。演示中的分工与负责人回复、项目规范和停止范围由测试夹具提供，只核对文件提示。普通问答的四例另跑，不以这两张图充作账号实答。

## 5. 重现和结果

在具备本机事务能力的 Windows 独立副本，令临时目录位于本地固定 NTFS，使用空白用户资料和测试库。不要在个人工作台、真实项目或已登录的用户配置下运行。下列命令从候选根目录执行，Python 与浏览器使用该环境的已核对依赖。按方法计数，子样本、故障次数和辅助实验不重复相加。

| 执行顺序 | 范围 | 通过／执行 |
|---|---|---|
| 1 | 文件提交、竞争、进程中断与协作显示 | 44/44 |
| 2 | 既有权限、受管工具、停止和恢复 | 80/80 |
| 3 | 包清单、运行程序、安装逻辑与已有文件通道 | 83/83 |
| 4 | 成员、文件观察、权限、共享及失败提示 | 119/119 |
| 5 | 项目规范与任务接收 | 62/62 |
| 6 | 对话内停止和协作边界 | 73/73 |
| 7 | 协作接收、调用身份、纠正、生命周期和任务调度 | 139/139 |

```powershell
python -B -X utf8 -m unittest -v tests.unit.test_req022_file_commit tests.unit.test_req022_interruption tests.unit.test_req022_competition tests.unit.test_req022_managed_edits tests.unit.test_req022_client_exit tests.unit.test_req022_collaboration_view
python -B -X utf8 -m unittest -v tests.unit.test_req020_member_files tests.unit.test_req020_file_permissions tests.unit.test_stop_file_order tests.unit.test_req020_interrupted_receipts tests.unit.test_req020_receipt_display
python -B -X utf8 -m unittest -v tests.unit.test_desktop_package tests.unit.test_desktop_standalone tests.unit.test_desktop_member_command tests.unit.test_desktop_install tests.unit.test_desktop_maintenance tests.unit.test_workspace_files
python -B -X utf8 -m unittest -v tests.unit.test_req020_receipts tests.unit.test_req020_project_policy tests.unit.test_req020_cancel_notice tests.unit.test_req020_tool_activity tests.unit.test_req020_members tests.unit.test_req020_close tests.unit.test_req020_failure_guidance tests.unit.test_req020_shared_rooms tests.unit.test_req020_member_control
python -B -X utf8 -m unittest -v tests.unit.test_req020_project_specs
python -B -X utf8 -m unittest -v tests.unit.test_stop_scope tests.unit.test_stop_collaboration tests.unit.test_stop_boundaries
python -B -X utf8 -m unittest -v tests.unit.test_a8_reception_boundaries tests.unit.test_attempt_identity tests.unit.test_c02_correction tests.unit.test_collaboration_lifecycle tests.unit.test_collaboration_service
node tests/integration/req020_members.cjs --no-api
node tests/integration/c02_ui_runtime.cjs
```

600 个不同的单元测试通过，失败 0，错误 0，跳过 0。七批检查前后对本次改动的 16 个非文档输入逐个核对 SHA-256，按相对路径排序形成映射后再次计算 SHA-256，指纹 `9eae94df06fe62f609f60887d192e73ff1098b0c64fc6739cbbe265d24a1520d`。旧测试替身在原基线上缺少 REQ-021 的操作互斥及停止查询，现已按真实调用补齐，未改原断言。首次回归还发现提示遗漏“不能确认任务完成”，修正后复跑原检查。另按[页面单测](../../tests/unit/test_capabilities.py)向 [任务卡](../../tests/unit/test_c02_ui.cjs)和[刷新](../../tests/unit/test_frontend.cjs)测试的标准输入传入实际首页脚本，均通过。直接空输入运行任务卡脚本不适用。独立浏览器两组均通过。以上为本地替代检查。

## 6. 未覆盖和后续

- 用户 U3 授权隔离实施和检视。没有在新版登录任何厂商、使用实际模型额度、安装到虚拟机或主项目，不宣称新版在线端到端验收完成。后续如需实答，在获准的独立工作台为各端各建合成目标。按 §3 分别核对普通、指定协作及证据链，先核对发送范围，不把已有任务重发当成验证。
- 本次未在缺失 TxF 的真实系统、网络盘或可移动盘实测，拒写分支采用能力注入。限定非提权本地样本，未知卷、其他系统版本及未来接口可用性无保证。没有切断供电、修改系统事务设置，未测试硬件灾难、远程同步或批量更新。
- 提交结果不明时，按[核对步骤](../guides/DESKTOP_FIRST_RUN.md)保留现场，不删除占用标识或恢复写入。U6 已授权并完成源码合入，发布仍需另行决定。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 21:53:57 +08:00 | U6／后继验证 | 准备记录→增加主线复测入口 | 保留原 600 项实测边界，避免重复累计 | Codex 依据用户 U6、本机时钟与 GitHub 记录 | 导读、§6 |
| 2027-01-01 21:19:57 +08:00 | U5／R22-M03 | 两轮准备记录→追加第三轮 | 沿用原 600 项与原未验边界 | Codex，本机时钟 | 合入准备导读 |
| 2027-01-01 20:54:33 +08:00 | U5／R22-M01、M02 | M1 导读→加入返修复核入口 | 保留 600 项原始范围，后续验证单列 | Codex，本机时钟 | REQ-022 后继验证 |
| 2027-01-01 20:27:44 +08:00 | 1.1／后继验证 | 隔离验证→关联 U5 合入准备 | 区分原作者验证、本次复跑和正式验收 | 用户 U5，Codex 按本机时钟记录 | 导读和后继关系 |
| 2027-01-01 19:58:19 +08:00 | 1.1／REQ-022 返修 | 首轮隔离验证→补目录竞争、跨次读取与协作提示 | 首轮独立检视三项对照，七批 600 项及页面复核 | Codex，R22-I01 至 I03，本机时钟 | §1、§3–§5。正式验收范围不变 |
| 2027-01-01 19:29:14 +08:00 | 1.0／作者验证 | 无本轮验证→分项记录文件、授权、回执和重开 | 对照 U3、U4 和原失败样本，按本机受控范围核验 | Codex，本机时钟 | F01–F12、S12 和运行负载 |
