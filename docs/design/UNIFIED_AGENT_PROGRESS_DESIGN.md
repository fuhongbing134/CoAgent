# 三家 Agent 统一过程展示设计

| 字段 | 值 |
|---|---|
| 版本 | 1.2 |
| 文档状态 | 已决定；正式实施依据 |
| 方案状态 | 已实现并按用户接受范围验证，固定实现提交获非作者批准；T5真实停止留后续观察，Git结果见状态记录 |
| 需求依据 | [REQ-011 需求 1.1](../requirements/UNIFIED_AGENT_PROGRESS_REQUIREMENTS.md)，R1–R5/A1–A5 |
| 形成记录与关联 | [设计形成基线](../drafts/UNIFIED_AGENT_PROGRESS.md#2-设计形成基线-10)；[统一状态](../requirements/tracking/REQ-011.md) |

需求阶段交付 [正式需求 1.0](../requirements/UNIFIED_AGENT_PROGRESS_REQUIREMENTS.md)，设计阶段负责人已接收 R1–R5/A1–A5。用户本轮已经授权顺序实现，不增加普遍等待确认。以下为负责人完成取舍并交接的方案；安装版 DSH 主会话过滤契约已核实为 agents.roots() 与 agent/created 绑定；正式设计交接后开始编码。

## 1 选型与边界

采用“后端事件适配→两条显式观察通道→同一存储及页面”的局部增强。保留原 ManagedProcess、运行 token、正式结果解析和退出判断。候选仅增加 thinking 字段白名单不能让 DSH 文字提前；改用整套 app-server/SDK 会扩大会话、权限与退出影响，均不采纳。本地 DSH 插件通过现有 `--patch` 旁路转发实时事件，不修改 ASAR、安装包、账号或用户 profile。

Codex 固定 exec 契约只承诺完整 `reasoning` 摘要逐项更新，`agent_message` 无可靠 phase 时归答复预览，不伪称逐 token。Grok `thought/data` 与 DSH `reasoning-delta` 保留“上游推理输出”身份，不改名摘要；正文仍取各家原正式回执，不依自然语言猜最后结论。Grok 原 text 拼接的语义边界不在本次重写。

## 2 两通道契约

观察事件带 `lane=process|answer_preview`、`display_mode=replace`、`content_kind=summary|reasoning|assistant_text`。每个独立内容块内部先累计并清洗围栏/凭据，再组合该通道快照；Grok以usage响应边界划分推理块，Codex以item、DSH以attempt划分。每通道发布经清洗的累计快照，各自最多 65536 原始字符，展示最多 4000 字符并如实标截断；摘要独立块保留身份，同文不同块不按文字去重。两个通道各保留最新快照，更新一条不能挤掉另一条；本地 `seq` 仍单调递增，原观察时间和可见回执语义不扩大。旧无类型记录在读取边界按旧契约补 `legacy` lane 与 append/replace 模式，新页面不按 Agent 名称决定显示策略。

| 来源 | process | answer_preview |
|---|---|---|
| Codex exec | completed reasoning.text，可读摘要完整块，按 item id 关联 | completed agent_message.text，完整候选答复；不猜 phase |
| Grok streaming-json | thought/data，按该流顺序累计 | text/data，累计候选答复；不把 thought 送入原正式解析 |
| DSH 本地桥 | reasoning-delta，按主 session/attempt 累计 | text-delta；桥存在时不再把随后的 committed text 完整块重复追加 |
| DSH 旧模式 | 不制造实时推理；完整块继续原legacy投影供兼容查看 | 无桥时不承诺实时提前量；不改变原独立块清洗/重复/截断 |

过程与答复预览仅用于展示，不写 canonical 消息、不进入构造提示的消息上下文，也不触发邀请、授权、依赖释放或完成。正式正文仍来自 Codex 最后答复文件、DSH final.text、Grok 原 text 接受路径及原结束/退出校验。失败、停止与取消继续使用原终态。

## 3 组件、页面与时序

| 落点 | 拟实现职责及失败边界 |
|---|---|
| progress_stream.py | 按已核输入契约分 lane；每 lane 独立累计及清洗，处理分块凭据、围栏、截断；只发布可展示快照；finish 后拒绝输出 |
| execution_tracking.py | 在原运行/取消/协作归属校验后保留两条最新快照和显式字段；空 replace 清除废弃预览；不用新表或迁移 |
| web_store.py | 旧记录规范化；新 typed 记录不改内容语义；不把观察写回正文 |
| page.py | 过程运行中展开、终态折叠；答复预览单独明确标识为未完成，正式结果到达后替换；等待时不制造过程文字。各可见节点用自己的 seq 发 receipt，避免为未渲染的另一通道签收 |
| DSH 独立 ESM 插件与启动 overlay | 用 ctx.on 的公开事件旁路订阅、过滤主会话，start/chunk/end 与 session/attempt/index 关联；保留 JSON final/session 不变，未获得实时流时降为原完整块 |

**后续兼容说明（2026-12-17）。** 下段 roots() 适用于原验收构建。新版 0.3.0-rc.3 的注册表提供 list()，须先排除子任务再确认唯一主对象。新旧接口均受会话与对象身份检查约束。增量取舍和证据归入 [REQ-013 D8](AGENT_MODEL_SETTINGS_DESIGN.md#deepseek-harness-重装兼容d8)，不扩展本需求历史签收范围。

DSH 桥的本地事件约定为 `type=coagent.progress, version=1`，含 `phase=start|chunk|end`、`session_id`、`attempt_id`、递增 `index`、chunk 的 `kind=reasoning|text` 与 `text`、end 的 `state=committed|abandoned`。插件为仓库内独立 ESM，使用相邻静态 JSON overlay（合法 YAML）插入，现有认证 patch 后追加该 patch，且位于 --json 之前；index 缺口及 abandoned 仅使对应尝试预览失效，不更改正式执行成败。插件不消费原模型流，不写 Session。主 session 和本次工作台 run 由受管进程关联，不把生命周期内 attemptId 当作跨进程全局 ID。在 agent/created 时使用公开 agents.roots() 识别唯一主 Agent，恢复时再按 headlessStartup.sessionId 精确匹配，fresh 时绑定新主 Agent 对象与实际 session.id；之后仅接受同一对象的流事件。origin=subagent 直接排除；不能仅因 parentSession 存在而排除 fork 继承。多 root 或作用域冲突时停预览并发出固定诊断，正式回执不变。headless 先 loader.await 再创建主 Agent，保证插件有机会先注册监听。

新消息先显示等待；收到 process 时追加/替换可见摘要或推理输出；收到答复候选时显示明确的答复预览。正式完成后正文采用 canonical，过程变为默认收起详情，预览不再冒充待完成结果。旧历史事件仍能查看。现有 500ms 活跃轮询复用，不承诺 token 级页面延迟，不为本需求重做推送或全页刷新。

## 4 验证、引入与回退

先完成正式需求交接，再交付正式设计，然后编码及单元测试；作者检查完成后交非作者独立检视。所有自动测试先设置新临时数据库及 TEMP/TMP，再导入产品。测试不访问真实库，不运行真实模型或认证流程。受控输出通过实际 Windows 管理子进程、临时 SQLite 和浏览器分别核三家 lane/时序/终态；插件另外做纯 ESM 及安装版 Electron/Cordis 装载探针，后者只加载测试插件，不挂账号、模型或 Session 持久化。

对照 A1–A5 固定覆盖：正常交错、无过程、分块、截断、旧历史、高频替换、内部废弃、取消/失败/迟到、正文不受观察改变、完成折叠及 seq 回执。通过后不扩展已无未决的旧路由现场。真实账号场景单单列三家正常一次及共用停止观察，按实际版本逐项记录；本次三家正常体验已获用户确认，T5按需求1.1/S4转为后续日常观察，未执行事实保留且不再阻塞本次功能收口。

本分支不新增数据库迁移。引入需在服务停止后使用本分支源码重启；已运行服务不会自动载入修改。失败时回到此前源码版本并重启，保留数据库；未提交工作不使用破坏性 reset。仅将 DSH 桥失效标为未验证，不以两家通过遮盖三家缺口。

## 5 设计对齐与结果

实现对齐R1–R5的本地受控范围；78项过程、适配及policy回归Python检查、页面增量夹具、11项桥检查和4个同次受控联合场景通过。实际结果与环境限制见[形成稿实施记录](../drafts/UNIFIED_AGENT_PROGRESS.md#3-实施结果与交付审核)。开发自动检查未调用真实后端；本次用户已重启确认正常体验，并接受T5真实停止未执行、留后续观察，当前功能收口。主会话过滤及静态overlay已实现；实际安装版Electron/Cordis离线装载已通过。实施兼容性澄清：无桥的完整块仍走旧投影，读取边界补legacy模式；新typed事件禁止写legacy。真实账号证据边界、正式提交批准和Git实际结果另记；不把受控结果或用户收口决定写成T5真实停止已经通过。



## 输入契约依据

- [Codex固定exec事件结构](https://github.com/openai/codex/blob/rust-v0.173.0-alpha.4.1/codex-rs/exec/src/exec_events.rs)：reasoning是摘要完整项；不拿app-server能力冒充exec增量。
- [Grok固定源码文档](https://github.com/xai-org/grok-build/blob/2bdd1d6a6369de0e8c68132ea4539e9abd9e14a8/crates/codegen/xai-grok-pager/docs/user-guide/14-headless-mode.md#streaming-json)：thought与text分开；本机二进制内嵌文档另核相同契约。
- [DSH官方扩展事件](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/cookbook/extension-cookbook.zh.md#ui-插件)：ctx.on旁路订阅。安装版0.2.2-rc.1另核先enter注册主Agent，再announce/agent-created，因此回调中roots已可见；此静态证据补充受控加载器探针的范围，不冒充真实模型执行。

## 后继真实体验结果

用户已确认新卡倒计时与三家正常过程显示。T5多次尝试均在点击前结束，真实停止未执行；用户明确接受后续使用中继续观察，决定当前功能收口，不再要求专门补一次。Codex真实调用没有本次摘要项、只观察到答复预览，Grok/DeepSeek存在独立过程与运行期可见回执的既有证据边界保留。源码／测试没有因本次收口再修改，旧正常场景不重跑。

设计1.2仅登记用户对A5/T5验证安排的明确后继决定，不改变技术取舍、R1–R5或A1–A4。来源与结果见[形成稿§3.6](../drafts/UNIFIED_AGENT_PROGRESS.md#36-用户接受后续观察并决定功能收口)。统一状态待正式commit检视，Git已获授权但实际未做。

## 固定版本检视结果

实现提交`b3739e89446dc0300b7e9c99091c1d83b3c24834`获非作者dsh_live_preview_audit正式批准，需求1.1／设计1.2对齐、UR-1–4处置接受，无未解决P0/P1。仅追加批准和Git事实，不改技术方案；用户接受T5后续观察的范围仍保留。详见[形成稿§3.7](../drafts/UNIFIED_AGENT_PROGRESS.md#37-固定提交批准与git交付记录)及[统一状态](../requirements/tracking/REQ-011.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-17 16:09:39 +08:00 | 兼容注记 | 标明原 roots() 适用版本及 D8 后继 | [A12 兼容记录](../requirements/tracking/REQ-013.md#a12-deepseek-harness-重装) | Codex 记录，本机时钟 | 仅增加后继入口 |
| 2026-12-10 10:37:49 +08:00 | 固定版本批准及交付记录 | 待固定commit批准→正式批准、功能已验证 | 非作者批准`b3739e89446dc0300b7e9c99091c1d83b3c24834`；用户收口决定、同版本既有验证及[PR #8](https://github.com/fuhongbing134/CoAgent/pull/8) | dsh_live_preview_audit 独立批准，Codex据实归档 | 批准结果，不新增设计取舍；T5未测事实不改，不预写main合入成功 |
| 2026-12-10 10:28:27 +08:00 | 设计1.2／验证安排与功能收口 | 正常体验确认／T5待验收→功能按用户接受范围收口，T5真实停止留后续观察 | [形成稿§3.6](../drafts/UNIFIED_AGENT_PROGRESS.md#36-用户接受后续观察并决定功能收口)及用户明确决定；UTC时钟换算 | 用户决定，Codex归档 | 仅文档；统一状态待固定commit检视，Git获授权但实际未做，不伪称T5通过 |
| 2026-12-10 10:14:21 +08:00 | 真实使用确认 | 待真实体验→A4功能通过，三家正常体验确认，T5停止待验收 | 用户重启反馈、明确未测停止及只读运行元信息；前置形成稿 | 用户反馈，Codex核对 | 仅状态记录，不改源码/数据库，不假称T5或Git交付通过 |
| 2026-12-10 02:23:18 +08:00 | 实施结果核对 | 修订待复查→工作区预审通过 | 非作者累计全量复查接受UR-1–4，真实体验仍待执行 | 非作者确认，Codex归档 | 无源码变更，不构成commit正式批准或Git发布 |
| 2026-12-10 02:14:48 +08:00 | UR-1–4修订 | 首轮需修改→作者修订，待累计复查 | 围栏块隔离、受影响旧回归、停止场景和版本同步；形成稿§3.3 | 非作者提出，原作者修订 | 真实体验仍未执行，不自批或发布 |
| 2026-12-10 02:01:38 +08:00 | REQ-011／开发检查 | 设计就绪→实现及受控检查完成 | 形成稿实施记录与受控场景，真实账号待确认 | Codex 负责人归位 | 未提交、推送或合入，不宣称真实验收 |
| 2026-12-10 01:36:16 +08:00 | 设计 1.0 交接 | 形成稿→正式设计就绪 | 需求1.0、各家已核契约及独立挑战；用户授权顺序推进，形成稿保留可核对基线 | Codex 负责人接收；协作者提供输入契约和语义挑战 | 允许进入实现，不代表产品验收通过 |
