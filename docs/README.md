# 工程文档索引

C02 协作回复可靠性 · [design/COLLABORATION_C02_DESIGN.md](design/COLLABORATION_C02_DESIGN.md) · [drafts/COLLABORATION_C02.md](drafts/COLLABORATION_C02.md) · [requirements/COLLABORATION_C02_REQUIREMENTS.md](requirements/COLLABORATION_C02_REQUIREMENTS.md) · [requirements/tracking/COLLABORATION_C02.md](requirements/tracking/COLLABORATION_C02.md)。需求 1.1 与设计 0.2 的[本机技术验收](verification/COLLABORATION_C02_VERIFICATION.md)已完成。仅开放实测组合。

REQ-012 资料问答 · [分版本用法](guides/PROJECT_DOCS_QA.md) · [0.5 需求](requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md#8-日常使用需求) · [0.5 设计与验证](design/C2_PROJECT_DOCS_QA_DESIGN.md#9-日常使用设计) · [阶段与交接](requirements/tracking/REQ-012.md)。0.5 已通过隔离验收，0.4 的交付证据按原版本保留。

REQ-015 方案 B · [日常启用与隔离核对](guides/REQ015_ISOLATED_CHECK.md) · [需求](requirements/DEEPSEEK_HYBRID_ACCESS_REQUIREMENTS.md) · [设计](design/DEEPSEEK_HYBRID_ACCESS_DESIGN.md) · [隔离验证](verification/REQ-015/ACCEPTANCE.md) · [当前状态](requirements/tracking/REQ-015.md)。

REQ-016 硬编码排查整改 · [drafts/HARDCODING_INVENTORY.md](drafts/HARDCODING_INVENTORY.md) · [requirements/HARDCODING_CLEANUP_REQUIREMENTS.md](requirements/HARDCODING_CLEANUP_REQUIREMENTS.md) · [design/HARDCODING_CLEANUP_DESIGN.md](design/HARDCODING_CLEANUP_DESIGN.md) · [requirements/tracking/REQ-016.md](requirements/tracking/REQ-016.md) · [verification/REQ-016_VERIFICATION.md](verification/REQ-016_VERIFICATION.md)。前三阶段已通过本地验收并提交 `e6747ec`。

REQ-017 工作区权限例外 · [drafts/HARDCODING_INVENTORY.md](drafts/HARDCODING_INVENTORY.md) · [requirements/WORKSPACE_PERMISSION_REQUIREMENTS.md](requirements/WORKSPACE_PERMISSION_REQUIREMENTS.md) · [design/WORKSPACE_PERMISSION_DESIGN.md](design/WORKSPACE_PERMISSION_DESIGN.md) · [requirements/tracking/REQ-017.md](requirements/tracking/REQ-017.md) · [verification/REQ-017_VERIFICATION.md](verification/REQ-017_VERIFICATION.md) · [工程计划 C5](drafts/PROJECT_ENHANCEMENT_PLAN.md#25-c5-统一权限治理)。W01 已通过本地验收，W02 转候选，第五阶段暂缓。

REQ-018 工作台 Codex 受控 GitHub 交付 · [design/CODEX_GITHUB_DELIVERY_DESIGN.md](design/CODEX_GITHUB_DELIVERY_DESIGN.md) · [drafts/CODEX_GITHUB_DELIVERY.md](drafts/CODEX_GITHUB_DELIVERY.md) · [requirements/CODEX_GITHUB_DELIVERY_REQUIREMENTS.md](requirements/CODEX_GITHUB_DELIVERY_REQUIREMENTS.md) · [requirements/tracking/REQ-018.md](requirements/tracking/REQ-018.md) · [verification/REQ-018_VERIFICATION.md](verification/REQ-018_VERIFICATION.md)。[主分支入口、查询与时钟](design/CODEX_GITHUB_DELIVERY_DESIGN.md#13-从主分支开始开发)已通过[本地验证和独立复核](verification/REQ-018_VERIFICATION.md#246-临时服务与本地复核)，用户已授权交付。[从主分支开始开发](verification/REQ-018_VERIFICATION.md#24-从主分支开始开发)默认保留改动，可选先在本机备份再清理。前两阶段与 R7 已验证。[B1 验收通过](verification/REQ-018_VERIFICATION.md#23-b1-正式验收)。[使用说明](verification/REQ-018_VERIFICATION.md#161-使用时会看到什么) · [真实场景清单](verification/REQ-018_VERIFICATION.md#231-工作台真实场景清单)。B1 默认关闭，提交与推送分别确认，工作台不会合入。

REQ-019 桌面客户端与本地运行管理 · [design/DESKTOP_CLIENT_DESIGN.md](design/DESKTOP_CLIENT_DESIGN.md) · [drafts/DESKTOP_CLIENT.md](drafts/DESKTOP_CLIENT.md) · [requirements/DESKTOP_CLIENT_REQUIREMENTS.md](requirements/DESKTOP_CLIENT_REQUIREMENTS.md) · [requirements/tracking/REQ-019.md](requirements/tracking/REQ-019.md)。需求 0.6、设计 1.5。[客户端操作指南](guides/DESKTOP_CLIENT.md)涵盖首次连接、重开、后台提醒、诊断和离线安装。[本机 0.3.5 验收记录](requirements/tracking/REQ-019.md#本机验收)列出原库实测与隔离样例范围。已按现有工作台范围收口，交付版本见 PR 与 Git 记录。

**REQ-020 独立桌面版** · [安装与使用](guides/DESKTOP_FIRST_RUN.md) · [交付形成记录](drafts/REQ020_INTEGRATION.md) · [交付设计](design/REQ020_INTEGRATION.md) · [集成核对](verification/REQ020_INTEGRATION.md) · [架构与调用](architecture/README.md)。下面的产品结论按原验证版本阅读。

REQ-020 Windows 新机安装与首次对话 · [design/DESKTOP_FIRST_RUN_DESIGN.md](design/DESKTOP_FIRST_RUN_DESIGN.md) · [drafts/DESKTOP_FIRST_RUN.md](drafts/DESKTOP_FIRST_RUN.md) · [drafts/DESKTOP_FIRST_RUN_A13.md](drafts/DESKTOP_FIRST_RUN_A13.md)（§8 记录整改授权、实绩与文件署名复查） · [drafts/DESKTOP_FIRST_RUN_APPROVAL.md](drafts/DESKTOP_FIRST_RUN_APPROVAL.md)（已采纳，见 §7–9） · [requirements/DESKTOP_FIRST_RUN_REQUIREMENTS.md](requirements/DESKTOP_FIRST_RUN_REQUIREMENTS.md) · [requirements/tracking/REQ-020.md](requirements/tracking/REQ-020.md) · [verification/DESKTOP_FIRST_RUN_FEASIBILITY.md](verification/DESKTOP_FIRST_RUN_FEASIBILITY.md)。需求 0.13.7、设计 0.11.31、验证 0.47。[验证 §35](verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)记录 A21 本机断网、恢复和 A13 综合签收。需求已验证，A3 局部豁免与 A30 两份样本见[验证 §34](verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#34-例外与补证)。A13 见设计 §25 和[验证 §33](verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#33-独立版来源整改)。普通答复的核对建议与取证见设计 §24.1–24.2、验证 §32。A25、A27 分层取证见需求 §14、设计 §24。受阻及部分交付的公开结论见形成记录 §43、设计 §23、验证 §31。受管 Grok 的业务重试边界及定向验证见需求 §13、设计 §22–22.1、形成记录 §42 和验证 §30。普通答复的文件核对与读取依据见设计 §21、形成记录 §41 和验证 §29。第十五版的范围冻结、程序检查与只读协作见设计 §20 和验证 §28。A41 提示返修与两轮退回见设计 §19、验证 §26。第二轮复审退回见验证 §25.4。第十一版实测和 A37 返修见验证 §25。第十二版首次复审退回见 §25.2。第十版副本和启动选择修订见验证 §24。第七版升级和 0.4.11 的提示、中断恢复、随包声明见验证 §23。三端完整验证与双端差异化验证的范围及进展见验证 §19。

REQ-021 停止操作的影响范围 · [design/REQ021_STOP_SCOPE_DESIGN.md](design/REQ021_STOP_SCOPE_DESIGN.md) · [drafts/REQ021_ORIGIN.md](drafts/REQ021_ORIGIN.md) · [drafts/REQ021_STOP_SCOPE.md](drafts/REQ021_STOP_SCOPE.md) · [requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md](requirements/REQ021_STOP_SCOPE_REQUIREMENTS.md) · [requirements/tracking/REQ-021.md](requirements/tracking/REQ-021.md) · [verification/REQ021_INTEGRATION.md](verification/REQ021_INTEGRATION.md) · [verification/REQ021_STOP_SCOPE.md](verification/REQ021_STOP_SCOPE.md)

REQ-022 既有项目文件的覆盖写入保护 · [design/REQ022_FILE_COMMIT_DESIGN.md](design/REQ022_FILE_COMMIT_DESIGN.md) · [drafts/REQ022_FILE_COMMIT.md](drafts/REQ022_FILE_COMMIT.md) · [drafts/REQ022_ORIGIN.md](drafts/REQ022_ORIGIN.md) · [requirements/REQ022_FILE_COMMIT_REQUIREMENTS.md](requirements/REQ022_FILE_COMMIT_REQUIREMENTS.md) · [requirements/tracking/REQ-022.md](requirements/tracking/REQ-022.md) · [verification/REQ022_FILE_COMMIT.md](verification/REQ022_FILE_COMMIT.md) · [verification/REQ022_INTEGRATION.md](verification/REQ022_INTEGRATION.md)

REQ-023 共享对话点名与收件人 · [design/REQ023_MENTION_ROUTING_DESIGN.md](design/REQ023_MENTION_ROUTING_DESIGN.md) · [drafts/REQ023_MENTION_ROUTING.md](drafts/REQ023_MENTION_ROUTING.md) · [drafts/REQ023_ORIGIN.md](drafts/REQ023_ORIGIN.md) · [requirements/REQ023_MENTION_ROUTING_REQUIREMENTS.md](requirements/REQ023_MENTION_ROUTING_REQUIREMENTS.md) · [requirements/tracking/REQ-023.md](requirements/tracking/REQ-023.md) · [verification/REQ023_MENTION_SCENARIOS.md](verification/REQ023_MENTION_SCENARIOS.md)。需求 1.2、设计 1.1、场景 1.5。PR #25 已合入主线，含合入后复验范围及限制。

REQ-024 共享对话发送与局部刷新 · [design/REQ024_SHARED_AVAILABILITY_DESIGN.md](design/REQ024_SHARED_AVAILABILITY_DESIGN.md) · [drafts/REQ024_ORIGIN.md](drafts/REQ024_ORIGIN.md) · [drafts/REQ024_SHARED_AVAILABILITY.md](drafts/REQ024_SHARED_AVAILABILITY.md) · [requirements/REQ024_SHARED_AVAILABILITY_REQUIREMENTS.md](requirements/REQ024_SHARED_AVAILABILITY_REQUIREMENTS.md) · [requirements/tracking/REQ-024.md](requirements/tracking/REQ-024.md) · [verification/REQ024_SHARED_SCENARIOS.md](verification/REQ024_SHARED_SCENARIOS.md)。需求 1.1、设计 1.4 和场景 1.8。

REQ-004 1.7已验证并由用户验收通过；当前范围见[验收总表](verification/REQ-004/ACCEPTANCE_CURRENT.md)。REQ-005已验证与主部署记录见[验收记录](verification/REQ-005_ACCEPTANCE.md)；两项共同合入main的范围见[交付指南](guides/REPOSITORY_DELIVERY.md)。旧形成稿按其时点阅读，不是当前执行指令。

| 文档或入口 | 说明 |
|---|---|
| [architecture/README.md](architecture/README.md) | 分区入口 |
| [archive/README.md](archive/README.md) | 分区入口 |
| [BACKLOG.md](BACKLOG.md) | 主题工程文档；状态与适用限制见正文 |
| [code-examples/README.md](code-examples/README.md) | 分区入口 |
| [design/README.md](design/README.md) | 分区入口 |
| [drafts/README.md](drafts/README.md) | 分区入口 |
| [guides/README.md](guides/README.md) | 分区入口 |
| [lessons/README.md](lessons/README.md) | 分区入口 |
| [requirements/README.md](requirements/README.md) | 分区入口 |
| [verification/README.md](verification/README.md) | 分区入口 |

## 变更历史

历史排序说明：已知事件时间按近到远；旧时间精度保留，版本或阶段关系仅用于定位，不推断秒数。未确认先后的旧记录保持原相对顺序；本次补录/整理时间不作为旧事件时间。

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-02 07:33:43 +08:00 | REQ-024 | 场景 1.7 → 1.8 | [交接稿 §19](drafts/REQ024_SHARED_AVAILABILITY.md) 和主线验证记录 | Codex 依 U1 及非作者批准 | REQ-024 索引 |
| 2027-01-02 07:08:22 +08:00 | REQ-024 | 场景 1.6 → 1.7 | [形成稿 §18](drafts/REQ024_SHARED_AVAILABILITY.md) 记录入口及回执核对顺序 | Codex 依据 U1 及独立反馈 | REQ-024 索引 |
| 2027-01-02 06:54:47 +08:00 | REQ-024 | 场景 1.5 → 1.6 | [形成稿 §17](drafts/REQ024_SHARED_AVAILABILITY.md) 记录前置数据与取证时序 | Codex 依据 U1 及独立反馈 | REQ-024 索引 |
| 2027-01-02 06:40:32 +08:00 | REQ-024 | 场景 1.4 → 1.5 | [形成稿 §16](drafts/REQ024_SHARED_AVAILABILITY.md) 记录两项返回结果的取证时序 | Codex 依据 U1 及独立反馈 | REQ-024 索引 |
| 2027-01-02 06:28:39 +08:00 | REQ-024 | 1.3 → 1.4 | [形成稿 §14–15](drafts/REQ024_SHARED_AVAILABILITY.md) 记录复审、决定和边界 | req022_merge_review 提出，Codex 依 U1 接收 | REQ-024 索引 |
| 2027-01-02 06:05:34 +08:00 | REQ-024 | 1.2 → 1.3 | [形成稿 §12–13](drafts/REQ024_SHARED_AVAILABILITY.md) 记录反馈、决定和边界 | req022_merge_review 提出，Codex 依 U1 采纳 | REQ-024 索引 |
| 2027-01-02 05:39:02 +08:00 | REQ-024 | 1.1 → 跟随返修后的设计与场景版本 | [形成稿 §10–11](drafts/REQ024_SHARED_AVAILABILITY.md) 的独立检视意见及复验依据 | req022_merge_review 提出，Codex 采纳 | REQ-024 索引 |
| 2027-01-02 04:04:25 +08:00 | REQ-024 | 1.0 → 1.1 | 形成稿 §6 独立检视回流 | Codex 依据 U1 | 版本入口 |
| 2027-01-02 03:54:02 +08:00 | REQ-024 | 登记需求 → 补设计和场景 | 形成稿 §5，R1–R5 | Codex 依 U1 | 共享对话入口 |
| 2027-01-02 03:49:49 +08:00 | REQ-024 | 无 → 登记共享对话发送与局部刷新 | 形成记录 §3 与对应转正稿 | Codex 依用户 U1、U3 | 主题索引 |
| 2027-01-02 02:03:24 +08:00 | REQ-023／合入复验入口 | 送检→主线已合入，待验收 | 形成稿 §20、场景 1.5 §13，PR #25 | Codex 依据用户 M4–M6 | 合入复验入口 |
| 2027-01-02 01:37:58 +08:00 | REQ-023／旧广播修订入口 | 场景 1.3→1.4，交复检 | 按形成稿 §19 修订并自查 | Codex 依据用户 M4–M6 | 旧广播修订入口 |
| 2027-01-02 01:13:52 +08:00 | REQ-023／检视修订入口 | 场景 1.2→1.3，交复检 | 按形成稿 §17 修订并自查 | Codex 依据用户 M4–M6 | 检视修订入口 |
| 2027-01-02 00:34:36 +08:00 | REQ-023／文档入口及 04 迁移表述 | 隔离实现→本地验证与检视交接 | 补明第 04 项原口径，关联形成稿 §15–§16、场景 §8–§10 | Codex 依据用户 M4–M6 | 文档入口及 04 迁移表述 |
| 2027-01-01 23:27:52 +08:00 | 第 04 项增加按对话保护的独立验收 | 草稿保护随发送核对→04 纳入单列验收 | 按 M5、M6 核对合入条件及原室草稿 | Codex 依据用户 M5、M6 | 同一发送范围、检视和交付 |
| 2027-01-01 23:06:37 +08:00 | REQ-023／隔离实施 | 交审→按审阅方案隔离实现 | M4，形成稿 §12 已核对范围及兼容条件 | Codex 依据用户 M4 | 仅 REQ-023 |
| 2027-01-01 22:59:06 +08:00 | REQ-023／简化布局 | 首稿入口→同步简化方向及审阅进度 | 用户 M3，需求 1.1、设计和场景 0.2 | Codex 依据形成稿 §10 | 仅 REQ-023 入口 |
| 2027-01-01 22:34:01 +08:00 | REQ-023／交审 | 需求索引→补设计与场景 | 设计和场景 0.1，授权仅文档 | Codex 依据 U1，时间取本机时钟 | REQ-023 入口 |
| 2027-01-01 22:22:02 +08:00 | REQ-023／需求基线 | 无→登记需求与形成依据 | 需求 1.0 交设计，来源与对应关系已核对 | Codex 依据 U1，时间取本机时钟 | 1 个入口条目 |
| 2027-01-01 20:27:44 +08:00 | REQ-022／准备 | 实施材料→合入准备入口与范围 | U5 单独登记准备验证和授权 | 用户 U5，Codex 按本机时钟记录 | REQ-022 条目 |
| 2027-01-01 19:15:11 +08:00 | REQ-022／隔离候选 | 无本项入口→登记既有文件覆盖保护 | [REQ-022 设计 §9](design/REQ022_FILE_COMMIT_DESIGN.md) | 用户 U3、U4，Codex 同步，本机时钟 | REQ-022 需求、设计和验证资料 |
| 2027-01-01 16:28:56 +08:00 | REQ-021／合入准备 | 无本项入口→登记单项交付资料 | [U5 与依据](drafts/REQ021_STOP_SCOPE.md) §14 | Codex 依用户 U5 整理，本机时钟 | 只调整本目录导航 |
| 2027-01-01 01:37:46 +08:00 | REQ-020 源码交付 | 补充独立桌面版操作说明和交付入口 | [验收结论](../docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)及交付设计 | 用户授权，Codex 按本机时钟记录 | 总索引 |
| 2027-01-01 00:37:47 +08:00 | REQ-020 | 待验收入口 → 已验证，指向验证 §35 | A21 的实答、复网观察和 A13 分项签收 | 用户决定验收范围，Codex 核对，本机时钟 | 文档索引 |
| 2026-12-31 12:51:07 +08:00 | REQ-020 | 原入口 → 同步需求、设计、验证与阶段入口 | 用户安排与验证 §34 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-31 12:05:47 +08:00 | REQ-020 | 验证 0.45.2 | A13 的结果和核查方法在正文中直接成立 | 用户授权，Codex 记录，本机时钟 | 正文版本入口 |
| 2026-12-31 11:57:01 +08:00 | REQ-020 | 设计 0.11.29 与验证 0.45.1 | A13 文件署名与受影响证据修订 | 用户授权，Codex 记录，本机时钟 | 入口同步，需求不变 |
| 2026-12-31 11:04:44 +08:00 | REQ-020 | A13 设计 → 记录落地 | 第二十版定向验证 | 用户授权，Codex 记录，本机时钟 | 设计 §25、验证 §33 与跟踪 |
| 2026-12-31 10:08:32 +08:00 | REQ-020 | A13 调研 → 隔离整改设计 | 用户要求及设计 §25 | 用户授权，Codex 记录，本机时钟 | 设计、形成记录 |
| 2026-12-31 02:56:06 +08:00 | REQ-020 | 原入口 → 加入 A13 核查及处置草案 | 第三方材料、服务边界和复测范围 | 用户提出，Codex 核对，本机时钟 | REQ-020 A13、U6，未改生效判据 |
| 2026-12-31 01:05:36 +08:00 | REQ-020 | 原入口 → 同步第十九版独立检视 | 第十九版独立检视 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-31 00:57:16 +08:00 | REQ-020 | 原入口 → 同步第十九版分项证据 | 第十九版分项证据 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-31 00:21:52 +08:00 | REQ-020 | 原入口 → 同步普通文件提示设计 | 普通文件提示设计 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-31 00:16:07 +08:00 | REQ-020 | 原入口 → 同步审批取证采用决定和需求、设计基线 | 审批取证采用决定和需求、设计基线 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-31 00:04:38 +08:00 | REQ-020 | 无 → 增加审批调研入口 | A25 与 A27 适用性草稿 0.2 | 用户提出，Codex 记录，本机时钟 | 索引，不改变验收状态 |
| 2026-12-30 14:23:27 +08:00 | REQ-020 | 补记第十八版交付核对 | 设计 §23、验证 §31 | 用户要求，Codex 记录，本机时钟 | 索引 |
| 2026-12-30 13:54:59 +08:00 | REQ-020 | 索引交付口径 | 设计 §23 | 用户要求，Codex 记录，本机时钟 | 新机验收 |
| 2026-12-30 10:41:53 +08:00 | REQ-020 | 索引隔离实施与验证 | 设计 §22.1 与验证 §30 | 用户决定，Codex 核对，本机时钟 | 索引 |
| 2026-12-30 10:23:15 +08:00 | REQ-020 | 同步重试范围及项目隔离 | 需求 §13、设计 §22 和形成记录 §42 | 用户决定，Codex 核对，本机时钟 | 索引 |
| 2026-12-29 14:49:47 +08:00 | REQ-020 | 说明编辑计数依据 | 设计 §21.2 | 负责人按用户冻结范围处理，本机时钟 | 索引 |
| 2026-12-29 14:41:43 +08:00 | REQ-020 | 同步第十六版验证说明 | 验证 §29 | 负责人按用户冻结范围处理，本机时钟 | 索引 |
| 2026-12-29 14:20:20 +08:00 | REQ-020 | 同步普通答复的结果呈现 | 形成记录 §41，设计 §21 | 负责人按用户冻结范围处理，本机时钟 | 索引 |
| 2026-12-28 13:59:04 +08:00 | REQ-020 | 更新第十五版入口摘要 | 第一次独立检视发现目录版本滞后 | 负责人据对应正文同步 | A13、A15、A26、A40 |
| 2026-12-28 00:39:13 +08:00 | REQ-020 | 第十三版第二轮退回 | A41 第二轮独立复审与合成反例 | 负责人据独立意见返修 | R23、A41 |
| 2026-12-28 00:29:41 +08:00 | REQ-020 | 第十三版首轮退回 | A41 首轮独立复审与合成反例 | 负责人据独立意见返修 | R23、A41 |
| 2026-12-28 00:05:54 +08:00 | REQ-020 | 第十二版退回 | 验证 §26 | 负责人据检视结果同步 | R23、A41 |
| 2026-12-27 23:27:33 +08:00 | REQ-020 | 第二轮检视退回 | 验证 §25.4 | 负责人据检视记录同步 | A37、预读和超限 |
| 2026-12-27 23:10:16 +08:00 | REQ-020 | 更新返修索引 | 设计 §18.1、验证 §25.2 | 负责人据复审结果记录 | A37 |
| 2026-12-27 22:53:52 +08:00 | REQ-020 | 第十一版核对→诊断返修 | 形成记录 §37，验证 §25 | 负责人根据用户决定同步 | A37、设计 §18 |
| 2026-12-27 21:25:48 +08:00 | REQ-020 | 更新启动故障索引 | 验证 §24.4 | Codex 记录，本机时钟 | 普通文本 |
| 2026-12-27 21:17:56 +08:00 | REQ-020 | 更新启动选择索引 | 形成记录 §36、需求 §12、设计 §17、验证 §24 | Codex 记录，本机时钟 | 新机安装与首次对话 |
| 2026-12-27 20:09:40 +08:00 | REQ-020 | 补充澄清场景 | 验证 §23.6 | Codex 记录，本机时钟 | 索引 |
| 2026-12-27 19:59:49 +08:00 | REQ-020 | 补充复审反例 | 验证 §23.4 | Codex 记录，本机时钟 | 索引 |
| 2026-12-27 19:53:49 +08:00 | REQ-020 | 更新升级结果与新增验收范围 | 形成记录 §33、验证 §23 | Codex 记录，本机时钟 | 索引 |
| 2026-12-27 19:09:12 +08:00 | REQ-020 | 更新 R6 退回与 R7 返修入口 | 验证 §22.4–22.5 | Codex 记录，本机时钟 | 索引 |
| 2026-12-27 18:59:01 +08:00 | REQ-020 | 更新 R5 退回与 R6 返修入口 | 验证 §22.2–22.3 | Codex 记录，本机时钟 | 索引 |
| 2026-12-27 18:44:54 +08:00 | REQ-020 | 更新受限交接返修入口 | 形成记录 §32、验证 §22 | 用户决定，Codex 记录，本机时钟 | 索引 |
| 2026-12-27 16:37:34 +08:00 | REQ-020 | 同步 S19、D22 和候选版本 | 验证 §21 | 用户确认验收方向，Codex 整理，宿主机时钟 | 总索引 |
| 2026-12-27 14:18:03 +08:00 | REQ-020 | 更新组合验收入口 | 形成记录 §30、需求 §8、设计 §13、验证 §19 | 用户确认验收方向，Codex 整理，宿主机时钟 | 索引 |
| 2026-12-26 19:11:11 +08:00 | REQ-020 | 同步交接对照结果 | 形成记录 §29、设计 §12.7 | Codex，宿主机时钟 | 索引 |
| 2026-12-26 18:00:08 +08:00 | REQ-020 | 更新 0.4.8 隔离候选状态 | 验证 §14.12、跟踪记录 | Codex，宿主机时钟 | 受管回执专项 |
| 2026-12-26 17:26:08 +08:00 | REQ-020 | 索引更新 | 形成记录 §28，受管协作回执专项 | Codex，宿主机时钟 | 活动入口 |
| 2026-12-25 22:06:50 +08:00 | REQ-020 | 记录共享补充复审及试装进展 | 形成记录 §27 和验证 §13–14 | Codex，本机时钟 | 对应文档入口 |
| 2026-12-25 21:00:25 +08:00 | REQ-020 | 更新 0.4.3 实施与隔离验证入口 | 形成记录 §27.1、设计 §11.7、验证 §12 | Codex，本机时钟 | 新机安装及共享对话索引 |
| 2026-12-25 20:34:07 +08:00 | REQ-020 简化 | 统一项目权限、默认全选和简洁规范结果，进入隔离实施 | 形成记录 §27、需求 0.10.0、设计 0.8.0 | 用户确认，Codex 整理，本机时钟 | 共享工作台补充 |
| 2026-12-25 20:16:52 +08:00 | REQ-020 复阅 | 同步命名、历史与对话权限审阅稿 | 形成记录 §23–25、需求 0.9.0、设计 0.7.0 | 用户提出，Codex 整理，本机时钟 | REQ-020 索引 |
| 2026-12-25 19:57:02 +08:00 | REQ-020 补充设计 | 更新四项补充及当前审阅状态，将表头移至历史记录之前 | 形成记录 §21–22、需求 0.8.0、设计 0.6.0 | 用户提出，Codex 整理，本机时钟 | REQ-020 条目与历史排版 |
| 2026-12-25 00:09:40 +08:00 | REQ-020 验证补记 | 纳入普通文本实答与离线查看 | 验证 §11、阶段跟踪 | Codex，本机时钟 | 仅 REQ-020 索引 |
| 2026-12-24 23:45:59 +08:00 | REQ-020 验证补记 | 更新至 0.4.2 定向复测 | 验证 §11、阶段跟踪 | Codex，本机时钟 | 仅 REQ-020 索引 |
| 2026-12-24 20:25:48 +08:00 | REQ-020 首开体验 | 关联 0.4.1 隔离候选 | 首轮虚拟机反馈及复测 | 用户提出，Codex 整理，本机时钟 | 仅 REQ-020 相关索引 |
| 2026-12-23 19:55:51 +08:00 | REQ-020 隔离候选 | 已审阅并进入实现验证 | 安装、七组合与复核记录 | Codex，隔离实现与复核，本机时钟 | 仅 REQ-020 索引 |
| 2026-12-23 19:08:41 +08:00 | REQ-020 共享工作台 | 按端问答提案→原共享入口与文件、协作 | 用户决定及 V10–V14 | 用户提出，Codex 整理，本机时钟 | REQ-020 条目与交接版本 |
| 2026-12-23 18:41:48 +08:00 | REQ-020 | 原首聊入口 → 纳入 B05 及复审版本 | [形成记录 §7–10](drafts/DESKTOP_FIRST_RUN.md)与三端验证 | Codex 据用户要求整理，本机时钟 | 新机首用文档索引 |
| 2026-12-23 08:28:01 +08:00 | REQ-020 | 无 → 新增新机安装与首聊入口 | [形成记录](drafts/DESKTOP_FIRST_RUN.md)和技术验证 | 用户授权，Codex 整理，本机时钟 | 设计阶段索引 |
| 2026-12-22 23:39:31 +08:00 | C02 | 同步本机技术验收范围 | [验证记录](verification/COLLABORATION_C02_VERIFICATION.md) | 用户授权，Codex 记录，本机时钟 | 仅更新文档入口 |
| 2026-12-22 22:43:40 +08:00 | C02 | 仅共用校验 → 纳入一次分工纠正 | [design/COLLABORATION_C02_DESIGN.md](design/COLLABORATION_C02_DESIGN.md)，需求 1.1 与设计草案 0.2 | 用户决定，Codex 更新，本机时钟 | 仅同步审阅入口 |
| 2026-12-22 22:12:13 +08:00 | C02 | 无 → 新增审阅入口 | [design/COLLABORATION_C02_DESIGN.md](design/COLLABORATION_C02_DESIGN.md) | 用户授权需求与设计，Codex 登记，本机时钟 | 仅索引 |
| 2026-12-22 19:40:16 +08:00 | REQ-019 | 确认已有工作台范围收口，区分验收与交付 | 用户确认、0.3.5 验收记录和本机时钟 | 用户决定，Codex 整理 | 未扩大产品范围 |
| 2026-12-22 08:38:31 +08:00 | REQ-019 | 更新本机 0.3.5 和启动说明 | 跟踪 1.8、设计 1.5 与本机时钟 | Codex | 本机安装和补验 |
| 2026-12-22 08:27:22 +08:00 | REQ-019 | 更新本机验收索引 | 形成稿 1.4、设计 1.4、跟踪 1.7 与本机时钟 | Codex | 当前用户 0.3.4 |
| 2026-12-22 08:01:17 +08:00 | REQ-019 | 更新免填重开相关索引 | 形成稿 1.3、设计 1.2、跟踪 1.6 与本机时钟 | Codex | 0.3.3 隔离返修 |
| 2026-12-21 23:39:24 +08:00 | REQ-019 | 更新桌面客户端真实集成入口 | 跟踪 1.4 与本机时钟 | Codex | 本机试用，未发布 |
| 2026-12-21 08:13:51 +08:00 | REQ-019 | 更新桌面客户端交接入口 | 跟踪 1.3、本机时钟 | Codex | 本地分支，未发布 |
| 2026-12-20 23:12:58 +08:00 | REQ-019 | 更新桌面诊断和托盘相关索引 | 需求 0.6、设计 1.1 与本机时钟 | Codex | 本机试用 0.3.2 |
| 2026-12-20 22:59:23 +08:00 | REQ-019 | 更新启动设置相关索引 | 形成稿 §13、设计 §12 和本机时钟 | Codex | 隔离版试用 |
| 2026-12-20 20:56:46 +08:00 | REQ-019 | 增加桌面试用操作入口 | 设计 0.9 和隔离交接，本机时钟 | Codex | 仅本机试用 |
| 2026-12-20 08:12:25 +08:00 | REQ-019／后台及安装 | 首期入口 → 三阶段隔离范围 | 形成稿 §12、设计 §10–11、本机时钟 | Codex 核对 | 不代表正式发布 |
| 2026-12-19 22:11:26 +08:00 | REQ-019／首期交接 | 补充第一阶段隔离验收结论，保留整项验收边界 | 形成稿 §10、跟踪表及本机时钟 | Codex 核对 | 日常入口，未进入真实集成 |
| 2026-12-19 21:53:40 +08:00 | REQ-019／首期返修 | 同步停机、原库核对和当前阶段 | 形成稿 §9、设计 0.5、本机时钟 | Codex 整理 | 限隔离实现 |
| 2026-12-19 21:07:23 +08:00 | REQ-019／桌面切页 | 资料跳转 → 同窗口保留两个页面 | 形成稿 §8、需求和设计 0.4，本机时钟 | Codex 根据实施结果整理 | 仅隔离开发 |
| 2026-12-19 20:46:16 +08:00 | REQ-019／首期开发 | 设计中 → 首期隔离实现待检视 | 形成稿 §7、首阶段作者自查，本机时钟 | Codex 根据实施结果整理 | 限定第一阶段，未交付 |
| 2026-12-19 20:12:30 +08:00 | REQ-019／桌面客户端 | 无 → 增加设计中条目 | 形成稿 0.3、需求 0.3、设计 0.2、跟踪 0.2，本机时钟 | Codex 根据用户授权整理 | 仅文档，待审阅 |
| 2026-12-19 14:13:47 +08:00 | REQ-018／交付授权 | 待用户确认 → 按已有验证交付 | 形成稿 §22.6、验证 §24.6、本机时钟 | 用户授权，Codex 记录 | 限当前分支，实际交付结果另记 |
| 2026-12-19 14:11:21 +08:00 | REQ-018／交接 | 同步本地验证与复核结果 | 形成稿 §22.5、跟踪 0.40、验证 §24.6、本机时钟 | Codex | 增量待验收，原结论保留 |
| 2026-12-19 13:59:24 +08:00 | REQ-018／备份选项 | 补充本地工作区处理范围 | 需求 0.10、设计 §13.4、形成稿 §22、本机时钟 | Codex | R16，默认仍保留 |
| 2026-12-19 13:50:07 +08:00 | REQ-018／交付入口 | 补充本地建分支、查询和时钟入口 | 需求 0.9、设计 §13、形成稿 §21、本机时钟 | Codex | 原验收仍仅限各自版本 |
| 2026-12-19 13:06:01 +08:00 | REQ-018／B1 验收 | 同步 B1 通过结论和适用范围 | 形成稿 §20、验证 §23、本机时钟 | Codex 按用户指示 | 更新入口，未启用 B2 或合入 |
| 2026-12-19 12:59:51 +08:00 | REQ-018／B1 提示 | 样例只覆盖手动确认路径 | 用户反馈、作者回归、本机时钟 | Codex 负责人 | 提示增量单独验证 |
| 2026-12-19 12:11:44 +08:00 | REQ-018／B1 待验收 | B1 本地独立复审通过，进入待验收 | 验证 §20–21、本机时钟 | 非作者复审，Codex 记录 | 仅准备，未授权真实操作 |
| 2026-12-19 12:01:36 +08:00 | REQ-018／补充返修 | B1 累计复审需修改，补齐后待复审 | 验证 §19、本机时钟 | Codex 据非作者累计复审 | 不增加权限或交付动作 |
| 2026-12-19 11:50:46 +08:00 | REQ-018／返修 | B1 返修待复审 | 验证 §18、本机时钟 | Codex 据检视 §17 | 仅处理已选范围 |
| 2026-12-19 11:38:25 +08:00 | REQ-018／B1 | B1 首轮检视需修改 | 验证 §17、跟踪 0.28、本机时钟 | Codex 据独立检视 | 同步状态，暂停真实验收准备 |
| 2026-12-19 11:27:15 +08:00 | REQ-018／B1 本地实现 | 同步 B1 实施与检视状态 | 跟踪 0.27、验证 §16，本机时钟 | Codex | 更新入口，未改变验收范围 |
| 2026-12-19 10:50:04 +08:00 | REQ-018／交付异常 | 指向 B1、B2 选型与 R7 提交状态 | 设计 §11、跟踪 0.25，本机时钟 | Codex | 仅更新入口 |
| 2026-12-19 10:20:51 +08:00 | REQ-018／R7 验收 | 更新只读验收结论入口 | 验证 §15，本机时钟 | Codex | 未开放合入 |
| 2026-12-19 10:17:56 +08:00 | REQ-018／R7 | 同步检视和返修入口 | 验证 §14，本机时钟 | Codex | R7 只读，未开放合入 |
| 2026-12-19 10:05:30 +08:00 | REQ-018／R7 | 同步只读检查交接 | 验证 §13，本机时钟 | Codex | 未开放合入 |
| 2026-12-19 09:46:05 +08:00 | REQ-018／第三阶段 | 同步本地提交及受控合入提案 | 跟踪 0.17、设计 0.9，本机时钟 | Codex | 无远端交付 |
| 2026-12-19 09:37:18 +08:00 | REQ-018／第二阶段 | 同步 U5 通过结论 | 验证 0.12 §12，本机时钟 | Codex 核对 | 仅开发分支交付 |
| 2026-12-19 09:07:49 +08:00 | REQ-018／第二阶段 | 独立复查通过，U5 待验收 | 验证 0.11 §11，本机时钟 | Codex 同步非作者结论 | 仅索引，无真实交付 |
| 2026-12-18 22:53:00 +08:00 | REQ-018／交接 | 第二阶段候选待检视 | [阶段跟踪](requirements/tracking/REQ-018.md)，本机时钟 | Codex | 不含真实远端交付 |
| 2026-12-18 22:28:43 +08:00 | REQ-018／工作台内确认 | 方案已选，进入第二阶段开发 | 需求 0.4、设计 0.6，本机时钟 | 用户采纳，Codex 同步 | 不授权实际仓库交付 |
| 2026-12-18 21:53:04 +08:00 | REQ-018／阶段交接 | 第一阶段已本地提交，第二阶段设计中 | [阶段交接](requirements/tracking/REQ-018.md)，本机时钟 | 用户决定，Codex 同步 | 未推送，未开放写入 |
| 2026-12-18 21:38:01 +08:00 | REQ-018／只读验收 | 待验收 → 仅首阶段已验证 | [验收范围 §6.5](verification/REQ-018_VERIFICATION.md)，本机时钟 | 用户执行，Codex 同步 | 未授权写入或合入 |
| 2026-12-18 19:18:05 +08:00 | REQ-018／复查 | 待检视 → 待验收 | [独立复查 §6](verification/REQ-018_VERIFICATION.md)，本机时钟 | 非作者复查，Codex 同步 | 首阶段只读 |
| 2026-12-18 19:09:34 +08:00 | REQ-018／返修 | 需修改 → 返修待复查 | [验证及复查](verification/REQ-018_VERIFICATION.md)，本机时钟 | Codex | 首阶段 |
| 2026-12-18 18:54:29 +08:00 | REQ-018／独立检视 | 待检视 → 需修改 | [六项阻断与复核判据 §4](verification/REQ-018_VERIFICATION.md)，本机时钟 | 非作者提出，Codex 同步 | 仅更新索引，未验收 |
| 2026-12-18 18:44:40 +08:00 | REQ-018／首阶段 | 设计中 → 首阶段实现待检视 | [形成稿 §4](drafts/CODEX_GITHUB_DELIVERY.md)，本机时钟 | 用户授权首阶段，Codex 整理 | 无仓库交付 |
| 2026-12-18 18:10:11 +08:00 | REQ-018／文档入口 | 无 → 需求 0.1 与设计草案可查 | [形成稿](drafts/CODEX_GITHUB_DELIVERY.md)，本机 PowerShell 时钟 | 用户授权分析设计，Codex 整理 | 本地文档，待审阅 |
| 2026-12-18 16:33:46 +08:00 | 分支交付 | 本地验收 → 单列交付授权 | [交付范围](requirements/tracking/REQ-017.md#独立事实)，PowerShell 本机时钟 | 用户授权，Codex 记录 | 不改变验收结论，实际结果以 PR 和 CI 为准 |
| 2026-12-18 16:30:46 +08:00 | REQ-017 | 返修记录 → 本地验收通过 | [汇总](verification/REQ-017_VERIFICATION.md)，PowerShell 本机时钟 | Codex 整理 | W01 验收状态 |
| 2026-12-18 16:28:26 +08:00 | REQ-017／验收入口 | 自查 → 返修与验收记录 | [汇总](verification/REQ-017_VERIFICATION.md)，PowerShell 本机时钟 | Codex 整理 | 仅导航 |
| 2026-12-18 16:12:08 +08:00 | REQ-017／W01 | 设计 → 本地实现与自查，待检视 | [自查记录](drafts/HARDCODING_INVENTORY.md#w01-实现与自查)，PowerShell 本机时钟 | 用户授权，Codex 整理 | W01 实现与隔离验证 |
| 2026-12-18 15:51:44 +08:00 | REQ-016 与 REQ-017／阶段交接 | 三阶段验收 → 本地提交，第四阶段设计待审 | [报告 0.4](drafts/HARDCODING_INVENTORY.md)，PowerShell 本机时钟 | 用户授权，Codex 整理 | 文档索引 |
| 2026-12-18 10:54:32 +08:00 | REQ-016／本地验收 | 自查交接 → 前三阶段已验证 | [验证 0.2](verification/REQ-016_VERIFICATION.md)，PowerShell 本机时钟 | 用户授权，Codex 整理 | 同步验收状态，未提交 |
| 2026-12-18 10:29:51 +08:00 | REQ-016／前三阶段 | 审阅准备 → 实现自查完成，待检视 | [验证 0.1](verification/REQ-016_VERIFICATION.md)，PowerShell 本机时钟 | 用户授权，Codex 整理 | 仅本次导航 |
| 2026-12-18 10:01:03 +08:00 | REQ-016／工程导航 | 无 → 关联报告、需求、设计与状态 | [排查报告 0.3](drafts/HARDCODING_INVENTORY.md)，PowerShell 本机时钟 | 用户授权，Codex 整理 | 仅更新文档导航 |
| 2026-12-18 09:18:35 +08:00 | REQ-012／0.5 签收 | 用户确认资料问答及高亮预览通过 | 三问回执、浏览器检查及形成稿 §31 | 用户决定，Codex 记录，本机时钟 | 隔离验收与主线交接 |
| 2026-12-17 20:58:40 +08:00 | REQ-012／资料问答导航 | 旧入口 → 0.5 隔离使用与检视 | 形成稿 §29、临时仓库与浏览器核对 | 用户授权，Codex 整理，本机时钟 | 不改变 0.4 发布记录 |
| 2026-12-17 20:14:10 +08:00 | REQ-012／索引 | 增加 0.5 审阅导航 | 形成稿 §26–27 | 用户提出，Codex 整理，本机时钟 | 原版指南及增量评审 |
| 2026-12-17 19:26:51 +08:00 | REQ-015／本地集成 | 补充日常启用入口 | S11、0.3 与 cc24354 | 用户授权，Codex 核对，本机时钟 | 文档导航 |
| 2026-12-17 17:51:05 +08:00 | REQ-015／隔离交接 | 新增方案 B 导航 | 需求、设计、验证与指南已关联 | 用户授权，Codex 整理，本机时钟 | 仅隔离开发副本 |
| 2026-12-07 00:33:48 +08:00 | main／合入入口同步 | 旧单需求交付摘要→REQ-004与REQ-005共同合入范围 | [交付决定](guides/REPOSITORY_DELIVERY.md)及用户新授权 | 根维护，独立复核 | 仅导航及当前授权，不改功能／数据库／已验收范围 |
| 2026-12-06 10:28:57 +08:00 | 交付导航 | 阶段摘要→按当前交付对象排序的入口 | 用户授权；验收结论及本次交付形成记录 | 用户决定；Codex整理 | 仅导航与状态，不新增产品运行 |
| 2026-11-30 19:45:57 +08:00 | REQ-004／文档总入口 | 验证报告摘要→支持按需求的分项验证入口 | [REQ-004工程决策](drafts/REQ-004_ENGINEERING_DECISIONS.md)及用户要求；本次环境时钟 | 用户授权，ChatGPT 同步 | 验证分区说明及索引按路径排序 |
| 2026-11-20 11:21:44 +08:00 | entry-3821／总索引同步 | 原导航→归位后导航 | 用户批准，目录重组草稿 §17。本机时钟 | Codex 实施 | 路径及状态摘要 |
| 2026-11-19 01:56:13 +08:00 | entry-3668／验证报告入口 | 无→新增验证报告分区 | [审阅基线](drafts/CONCURRENCY_LOAD_TEST_REPORT_R7.md)，本机时钟 | 用户委托，Codex 归档 | 文档导航 |
| 2026-11-17 11:48:37 +08:00 | entry-3475／结构整理 | 原摘要→同步分析1.1及形成记录 | 用户要求；关联草稿§17；Python本机时钟 | 用户；Codex | 仅文档导航，未测试 |
| 2026-11-17 11:30:55 +08:00 | entry-3471／需求分析分区 | 无→独立正式需求入口 | 用户要求；[前置记录](drafts/CONCURRENCY_LOAD_TEST_REQUIREMENTS.md)§16；Python本机时钟 | 用户授权；Codex | 仅文档导航及正式化 |
| 2026-11-16 11:25:17 +08:00 | entry-3310／旧压测废案 | 草稿分区摘要→补充旧压测废案入口 | entry-3310用户归档授权；前置留稿BENCHMARK_RESTART_LESSONS_DISCUSSION.md；Python本机时钟 | 用户；Codex实施 | 仅归档及引用同步，不恢复测试；教训待讨论 |
| 2026-11-15 23:21:27 +08:00 | entry-3244／历史倒序整理 | 原历史展示→最新在前、文末六列 | 用户最新要求；合并前置稿见DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md§6；时间来源Python本机时钟 | 用户；Codex整理 | 仅历史结构与排序，旧证据和批准边界保留；待两端检视 |
| 2026-11-15 23:07:40 +08:00 | entry-3234／入口同步 | 原摘要→文档治理修订入口及案例版本同步 | [修订依据](drafts/DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md) | 用户；Codex | 当前索引；旧历史保留 |
| 2026-11-15 22:21:33 +08:00起记录 | entry-3209／首批代码案例 | 用户批准→三主题及入口已建立 | 依据[主题记录](drafts/CODE_EXAMPLE_LIBRARY_DISCUSSION.md)§8—§9 | 用户；Codex实施 | 新分区按路径排序，待两端独立检视、使用效果未验证 |
| 2026-11-15 18:53:06 +08:00 | entry-3085／流程教训入口 | 无正式流程教训分区→新增lessons入口 | 用户授权、两端目录评估接受；区别于已有事故复盘 | 用户；Codex整理 | 增加分区及范围说明，旧注记和Git记录保留 |
