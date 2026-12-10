# 工程案例：旧会话表扩列与收尾事务

| 字段 | 内容 |
|---|---|
| 版本／状态 | 1.0／已随固定版本完成独立检视；复用既有修复事实 |
| 来源基线 | 源码`bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d`；[原调查及修复记录](../drafts/LEGACY_SESSION_CLOSEOUT_REGRESSION.md) |
| 适用性 | SQLite旧表有额外默认列，应用只写自己拥有的字段；不承诺任意schema兼容 |

## 1. 触发

历史普通问候广播已返回正文，但Grok／DeepSeek Harness提示收尾失败或域未释放，再发请求显示忙碌；Codex分支正常。旧`workbench_agent_sessions`表实际有第五列`permission_policy_version TEXT NOT NULL DEFAULT 'legacy'`，新测试夹具却只有标准四列。

正文到达不代表收尾事务提交；持久记录running不证明原生进程仍在运行。恢复开关或退出资格也不能修复错误SQL。

## 2. 根因

历史问题语句未列字段：

```sql
INSERT INTO workbench_agent_sessions VALUES (?,?,?,?)
```

即使第五列有默认值，这条位置INSERT仍要求整表五个值，先抛出列数错误，`ON CONFLICT`不能绕过检查。会话绑定、运行终态与域释放在同一收尾事务，写入异常使整笔回滚，后续准入继续读到未结算占用。Codex正常是因为另一张表／写入路径，不是有无协作协议块。

原调查用合成四列／五列表确定性复现；用户后续同型堆栈佐证`5 columns but 4 values were supplied`。扩展列最早添加来源未知，不归为用户误操作。

## 3. 取舍

| 做法 | 判断 |
|---|---|
| 删扩展列或重建数据库 | 不选；破坏既有数据，且修复写入契约无需迁移 |
| 捕获后单独释放域 | 不选；拆开事务，可能把会话失败伪装成完整结算，也不能替代退出资格 |
| 显式列出应用所属字段 | 已选；新增时使用扩展默认值，更新时保留原值，事务和退出规则不变 |

覆盖支持的历史表形态即可，不扩为任意未来列、约束、触发器的兼容平台。

## 4. 既有修复

[ExecutionTracker.finish_run](../../workbench/execution/execution_tracking.py)使用：

```sql
INSERT INTO workbench_agent_sessions
  (conversation_id,agent_id,session_id,updated_at) VALUES (?,?,?,?)
ON CONFLICT(conversation_id,agent_id) DO UPDATE SET
  session_id=excluded.session_id,updated_at=excluded.updated_at
```

Codex表对应INSERT同样显式列出三个字段。冲突时只改会话ID／时间，扩展数据保留；不删列、重迁移、强制释放或改事务／退出证据。C1只整理案例并选择既有回归，不再修改这段产品代码。

## 5. 验证及限制

[旧表回归](../../tests/unit/test_execution_recovery.py)的`RecoveryTests.test_legacy_extension_column_preserved_on_first_binding_and_resume`在新合成库中扩列，覆盖三适配器×首次／已有绑定共6个subTest：首次保留默认legacy，已有保留custom-policy；收尾后run completed且退出确认、域idle且无owner；后续请求能准入并继续选择原会话。

历史记录包含修复前失败、修复后检查、独立检视及用户集成，保留各自版本和范围。C1将该方法列入16清单，新的运行结果须看本次报告，不能用“方法存在”代替通过。6个subTest不是6次真实模型调用；退出证据来自测试输入，不是物理进程实验。

参见[C1使用说明](../guides/REPRODUCIBLE_DEMO_CI.md)、[设计](../design/C1_REPRODUCIBLE_DEMO_CI_DESIGN.md)及[当前状态](../requirements/tracking/REQ-008.md)。本案例整理未访问真实数据库或重演现场。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:39:02 +08:00 | 0.1／C1配套说明 | 无→实现配套文档，待检视 | 已审需求／设计1.0及形成稿§13；系统时钟换算 | 用户接受隔离下一步，Codex整理 | 仅使用材料与案例；执行和验收另见REQ-008，不表示远端CI通过 |
