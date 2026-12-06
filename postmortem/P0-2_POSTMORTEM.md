# P0-2 复盘（Postmortem）

> 本文件是 P0-2（并发会话冲突）修复的独立复盘，作为以后开发需求的教训参考。
> 综合 [P0-2_OVERVIEW.md](../docs/archive/p0-2/P0-2_OVERVIEW.md)、[P0-2_DISCUSSION_RECORD.md](../docs/archive/p0-2/P0-2_DISCUSSION_RECORD.md)、[P0-2_VERIFY_LOG.md](../docs/archive/p0-2/P0-2_VERIFY_LOG.md)、[P0-2_TASK6A_DESIGN.md](../docs/archive/p0-2/P0-2_TASK6A_DESIGN.md)、[P0-2_PROBE_PLAN.md](../docs/archive/p0-2/P0-2_PROBE_PLAN.md) 及 ISSUE8 系列文档。
> 结论分「事实 / 推断 / 已接受限制」三类标注；**只记录，不修复**。

---

## 一、执行摘要

- **原始问题**（用户最终定义）：同一 agent 在执行任务 A 尚未完成时，用户再次派任务 B，导致两个执行并发写同一个后端 session（writer conflict）。
- **最终修复程度**：
  - ✅ **核心「防并发写坏」已闭环**：执行域状态机 + `begin_run` 拒绝非 idle + 6A 的 R1（孤立 run）/R2（残留 owner）/R3（共享 session）加固 + 任务 A 的友好「正在忙」提示。
  - ❌ **sub-agent 并发多任务未做**（backlog B，待评估）。
  - ❌ **崩溃遗留占用的解除/恢复未做**（6B，暂缓）。
- **一句话结论**：P0-2 的「防止两个任务写坏同一 session」这条安全主线已闭环（自动化 17 验收 + 51 回归全绿 + 真实启动正常）；但「并发多任务」与「崩溃恢复」两条支线仍未完成，且代码审计发现 12 项未触发的潜在问题需后续关注。

---

## 二、完整时间线与关键决策点

| 阶段 | 时间 | 关键节点 |
|---|---|---|
| 前置探测 | 10-25 | 四步探测（只读盘点 / Job 探测 / session 探测 / 隔离库迁移验证）+ 第一次复盘，形成实施计划 |
| 协作协议修复 | 10-25 18:07–18:16 | 发现并修复协作协议 plan `depends_on` 缺省容错 |
| 基础层任务 1/2/3 | 10-25 18:26–19:18 | OS 实例锁、统一迁移/版本门禁、三表 schema；生产升级验收通过 |
| 可靠退出 + 4B | 10-26 | 两后端版本探测、4B 入口接线、重启生效核验、冒烟测试、任务 5 数据层 |
| **任务 6（最大弯路）** | 10-27 18:18–19:15 | 方案讨论 → 二次复审 → 机制验证 → 补充验证 → 针对性验证 → **发现跨崩溃自动恢复不成立** → 方案 A 保守交付 |
| 业界调研 + 拆分 | 10-27 19:30 | 业界方案调研 + 6A/6B 拆分 |
| 6A 设计 + 实施 | 10-27 后续 | D1-D6 → R1-R3 两轮 → F1-F4 → 定稿 → 四阶段实施 → 17 验收 + 51 回归全绿 |
| 任务 A + 6B | 后续 | 友好「正在忙」文案落地；6B 设计 B1-B8 后暂缓 |

---

## 三、走的弯路与低效环节

1. **任务 6 方案反复推翻（最大代价）**
   - 当时想法：初始方案 T1-T6 假设「命名 Job + 持久化 created 记录 + `OpenJobObjectW error==2` = 进程树已终止」，可直接作为释放证据。
   - 为何错：该假设依赖「Job 配置不可变」「无 breakaway」两个未验证前提；同用户受管进程实测可清除 `KILL_ON_JOB_CLOSE`、可开启 breakaway，两者都导致「名称无法重新打开但进程仍存活」→ 误放行。
   - 代价：跨三轮验证（机制验证 / 补充验证 / 针对性验证）、两次观点反转（Codex 两次撤回「进程存活时 Job 不销毁」断言），最终整个「跨崩溃自动恢复」机制被否，降级为方案 A（人工解除）。

2. **验证结论被反复修正**
   - 当时想法：`verify_job_recovery.py exit_code=0` 时一度写「闭环成立」。
   - 为何错：该实验控制器预持全部节点句柄，属受控实验，不等于生产「无预持句柄」的恢复路径。
   - 代价：先写「闭环成立」→ 被复核降级「受控实验成立」→ 再被补充/针对性验证否定，多轮口径反复。

3. **6A 设计分多轮补缺口**
   - 当时想法：6A 首轮设计 D1-D6 后即认为可定稿。
   - 为何错：首轮复审未覆盖「孤立 run / 残留 owner / 跨域共享 session / 拒绝后收尾」等异常路径。
   - 代价：Codex 复审补 R1-R3 两轮讨论，随后又补 F1-F4，定稿被反复打断。

4. **协作调度派发异常（元 bug）**
   - 现象：owner==final_responder 的 `continue_work` / `request_collaboration` 多次未被调度器派发，靠用户「继续吧」手动重触发；另有 owner 最终交付被记账 `failed` 的偏差。
   - 代价：多轮协作靠用户手动推动，效率受损；根因（`collaboration_service.py` 的 drive / 终端邀请处理）**仍未核实**。

5. **交付描述不精确**
   - 现象：任务 A 的「正在忙」文案被描述为「覆盖原始场景」，但 Codex 审计发现网页/HTTP 接口已有前置拦截，普通网页提交时用户可能根本看不到新文案（见 P1）。
   - 教训：交付描述要精确到「覆盖哪些入口、哪些没覆盖」。

---

## 四、代码审计结论（只记录，不修复）

> 说明：「确认无调用」限定为本次检索的根目录生产 Python 文件，不证明外部调用者永不存在。

### 4.1 不可达 / 未启用清单（D1–D6）

| 编号 | 判定 | 位置 | 说明 | 风险 |
|---|---|---|---|---|
| D1 | 确认：默认配置未启用 | `web_chat.py:115,1684–1704,1733–1758` | resolver 固定 `None`，统一认领/配置复核/统一结果校验不会由默认路径执行；装 resolver 后可到，**非永久 dead** | 中：易把测试中的任务 5 能力当生产已有 |
| D2 | 确认：生产入口未接通 | `execution_tracking.py:216,264–284`；`web_chat.py:1704`；`execution_runtime.py:169–173` | `adoption/tools_disabled` 有数据层实现但工作台只传 `config.identity`；`validation_only` 即便手工构造也被运行时拒启动 | 中：不能承诺历史候选支持完整采用流程 |
| D3 | 确认：仓内生产无调用 | `web_chat.py:1357,1384` | `get_codex_thread_id/get_agent_session_id` 只定义、实际读取已改 tracker 事务内选择 | 低：旧访问器残留 |
| D4 | 确认：仓内生产无调用 | `web_chat.py:1602–1646` | `terminate_process_tree`（taskkill/进程组旧方案）无生产调用，取消已走 `Execution.cancel→ManagedProcess.cancel` | 低：误导维护者以为有备用终止路径 |
| D5 | 确认：生产未传入的扩展钩子 | `managed_process.py:233–234,257,272`；`execution_runtime.py:189` | `on_created/on_stage` 无显式生产调用，生产只传 `on_running`；供实验/测试用，**不应删** | 低 |
| D6 | 确认：不存在实现（非 dead） | `inspect_execution.py:54–78`；`schema_definition.py:109–140` | inspect 无 release/force-clear 恢复入口及审计表 | 可用性限制：是暂缓功能，非「已有但走不到」 |

**明确不判为 dead 的部分**：`select_legacy_session`（当前正在用）、`concurrent_rejection`（有真实产生路径）、`current_instance_occupied/previous_instance_retained`（CLI 不传当前实例故不产生，启动摘要传后产生，属入口条件差异）、`DomainBusy` 默认 `domain_occupied`（`invalidate_sessions` 仍用）、CAS 更新失败分支（防御性检查）。

### 4.2 潜在问题与已知限制清单（P1–P12）

| 编号 | 等级 | 位置 | 现状与触发条件 |
|---|---|---|---|
| P1 | 中（确认覆盖缺口） | `web_chat.py:754–774,2496–2513`；`execution_runtime.py:45–50` | 任务 A 文案被网页禁用按钮 + HTTP 409 前置拦截绕过，后层准入才触及；「改完格式化函数就覆盖原始场景」的交付描述不精确 |
| P2 | 中（确认误导条件） | `execution_tracking.py:132–137`；`execution_runtime.py:46–48` | 所有同实例非 idle 域都提示「正在忙」，含 quiescing/收尾失败/记录错位；同实例≠进程活性，等待可能永远无效 |
| P3 | 高（已披露边界） | `managed_process.py:161–176,297–315`；`execution_runtime.py:198–206` | Job 空 + 根退出 → `confirmed` → 释放域，不覆盖外部委托/脱离后代；旧执行在 Job 外仍有写入者时不能算「所有写入者已退出」 |
| P4 | 中（确认取消提示过早） | `web_chat.py:1649–1664` | `cancel()` 只发送取消意图后立即显示「已停止」，未等退出确认；域仍保守保留，但用户可能误以为已彻底停止 |
| P5 | 中（确认故障范围过大） | `execution_inspection.py:53–66,108,229–259` | 选择非空 session 时扫描全部 session 并解析所有候选 JSON，任意无关 session 坏 JSON 都能阻断本次；inspect 过滤也在全扫描之后 |
| P6 | 中（确认兼容校验薄弱） | `web_chat.py:1745–1758,1923–1935,2059–2066` | 兼容路径新建 Codex 取第一个 `thread.started` 不查多 ID、resume 不校验实际 ID；DSH 取第一个 session 且缺 ID 仍可能完成 |
| P7 | 中（确认持久占用检查缺口） | `web_chat.py:1256–1283,2397–2408` | 设置接口只检查内存 `ACTIVE_RUNS`，改工作目录删旧绑定但不检查遗留非 idle 域；resolver 开启时 `invalidate_sessions` 抛 `DomainBusy` 而接口只捕 `sqlite3.Error` |
| P8 | 中（确认不可重试） | `execution_runtime.py:193–209`；`web_chat.py:2190–2192` | `finish()` 无论写入成功与否都置 done，收尾写失败后同实例无自动重试路径，易长期卡住（保守安全代价，非误放行） |
| P9 | 高（已接受有限覆盖） | `execution_inspection.py:93–159`；`execution_tracking.py:324–367` | 共享检查靠当前可见绑定，动态改绑/新 ID 公布前窗口/外部写入不覆盖；事务串行化不能补齐历史实际使用身份 |
| P10 | 中（性能影响为推断） | `execution_inspection.py:53–58,145–155,175–179`；`execution_tracking.py:103–109` | 每次非空 session 准入读全部历史 run 并重复扫描；历史数量增长可能延长 `BEGIN IMMEDIATE` 持锁、放大写竞争（未测容量阈值） |
| P11 | 中（确认数据约束缺口） | `schema_definition.py:115,121–139`；`execution_tracking.py:138,156–168` | `run.state` 无枚举 CHECK，owner 外键只约束 run 存在、不约束同域/同实例；未知 run 状态不在 R1 三种未结束状态中 |
| P12 | 中（条件性身份边界） | `service_instance.py:11–40`；`migration_barrier.py:7–15` | 实例锁是旁路文件，校验规范路径/硬链接数但不持续验证数据库文件身份；外部替换数据库/干预协调文件时不防所有不合作写入者 |

---

## 五、教训提炼（可执行）

1. **先证伪关键假设再设计**——任务 6 的「Job 语义 / 配置不可变」若早期做对抗性实验，能省三轮反复。
2. **受控实验正向通过 ≠ 生产成立**——验证结论必须同时写明「验证了什么、没验证什么」。
3. **威胁模型先行**——任务 6 反复折腾的根源是「防意外并发」vs「防恶意同用户篡改」边界没先定死。
4. **设计审查主动构造反例**——孤立 run、残留 owner、跨域共享、拒绝后收尾，应首轮审全，不等到实现后才发现。
5. **设计验收覆盖完整生命周期**——不只审主路径（准入），要审「拒绝 → 收尾 → 失败」全链。
6. **交付描述精确到入口**——写「覆盖了哪些入口、哪些没覆盖」，不写「已覆盖原始场景」这种模糊话。
7. **协作调度元 bug 优先修**——owner==final_responder 的派发异常反复打断协作，属于「元工具」问题，应先于业务功能修复。

---

## 六、遗留项

- **6B（崩溃遗留占用的解除/恢复）**：未实施，已设计 B1-B8（离线 CLI + release/force-clear + 最小审计表 + 原子幂等），核心决策点「force-clear 是否纳入」待用户定。
- **sub-agent 并发多任务（B）**：待评估，已记 [BACKLOG.md](../docs/BACKLOG.md) 第 6 条（尚待决定）。
- **任务 5 生产切换**：`SESSION_CONFIGURATION_RESOLVER` 仍为 `None`，统一 session 校验能力未在生产开启；命名空间确认/受限验证/候选入口三件事未做。
- **真实并发场景未实测**：任务 A 的「正在忙」提示、6A 的阻断，均只在自动化验证（临时库 + 假适配器）通过，真实环境「任务跑到一半再派活」未人工复现。
- **协作调度派发异常根因**：未核实（`collaboration_service.py` 的 drive / 终端邀请处理）。
- **2 个 codex.exe 来源**：未核实。
- **代码审计发现的 P1–P12**：只记录、未修复，供后续按风险等级排期。

---

*本复盘只记录与归纳，未修改任何生产代码。*
