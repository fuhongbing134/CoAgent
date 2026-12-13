# Grok 工作区内置写入需求分析

<!-- 按 docs/requirements/REQUIREMENTS_ANALYSIS_TEMPLATE.md 组织。已转正至正式需求目录；产品验收 P1 未执行，需求判据确认与实施后验收分阶段进行。 -->

| 字段 | 值 |
|---|---|
| 编号／版本 | 未分配正式 REQ 编号／0.5（修订待检视） |
| 状态 | 正式，待用户审阅（0.3已转正；0.5待同版检视）；需求判据确认与实施后验收分阶段进行 |
| 负责人 | 待用户指定 |
| 授权与形成记录 | 用户于 2026-12-11 01:51 +08:00 要求：在本地项目切专门开发分支，按项目规范写需求分析文档和对应的需求设计文档草稿，暂时不要直接落地。本文件是该需求分析，已按 document-management-spec 1.7.2 §2.6 转正，自草稿基线 [GROK_WORKSPACE_WRITE_REQUIREMENTS.md](../drafts/GROK_WORKSPACE_WRITE_REQUIREMENTS.md) 0.3（blob 0ab01b944b4bb5cb57ff81a3164deda34e15f208），后续修订在正式文档进行、草稿基线冻结不再维护。对应设计草稿见 [GROK_WORKSPACE_WRITE_DESIGN.md](../drafts/GROK_WORKSPACE_WRITE_DESIGN.md)。前序主题 [GROK_CALL_FAILURE_REQUIREMENTS.md](../drafts/GROK_CALL_FAILURE_REQUIREMENTS.md) 处理的是失败分类与普通模式工具用法，不替代本稿。 |

## 1. 收集来源 → 需求池

| 来源编号 | 用户原意或事实 | 证据位置及版本 | 核实状态 |
|---|---|---|---|
| S1 | 2026-12-11 01:08:08 +08:00，工作台消息 5967，协作任务 `test-git-capability-grok`：`run_terminal_command` 执行仓库外临时目录的 `git worktree add`，被 `permission_cancelled`。stderr 含 `permission required: Execute ... headless run cannot ask for approval`。 | 工作台消息 5967；会话事件 `permission_cancelled` | 已确认 |
| S2 | 2026-12-11 01:09:44 +08:00，消息 5969，重试任务 `test-git-capability-grok-retry`：内置 `write` 新建工作区内 `git-capability-test/grok.md`，同样 `permission_cancelled`。stderr 含 `permission required: Write ... headless run cannot ask for approval`。 | 工作台消息 5969 | 已确认 |
| S3 | 同轮只读 git 成功；重试里 `git checkout -b test/git-capability-grok origin/main` 成功。 | 会话工具调用与返回 | 已确认 |
| S4 | 工作台普通模式 argv 写死 `--permission-mode dontAsk`，并 `--allow Read`、`--allow Grep`、`--allow Bash`；有 profile 时 `--allow MCPTool(workbench_files__*)`。没有 `--allow Write`。 | `workbench/adapters/grok_adapter.py` 第 68–82 行 | 已确认 |
| S5 | 用户级 Grok 配置为 `permission_mode = "always-approve"`，但工作台 CLI 传入 `dontAsk`。文档写明 CLI 覆盖该进程的配置。 | `~/.grok/config.toml` 的 `[ui]`；`docs/user-guide/22-permissions-and-safety.md` 第 65 行 | 已确认。不把用户配置当成工作台实际模式。 |
| S6 | `grok --help` 的 `--permission-mode` 取值为 `default`、`acceptEdits`、`auto`、`dontAsk`、`bypassPermissions`、`plan`。headless 文档：没有 always-approve 时，需要审批的调用会被拒绝。always-approve 别名 `bypassPermissions`，一般工具调用不再等审批；deny、hooks、管理员锁定仍适用。危险列表含 `git push`，always-approve 会自动批准。 | `grok --help`；`14-headless-mode.md` 第 604–606 行；`22-permissions-and-safety.md` 第 33–40、361 行 | 已确认 |
| S7 | 内置 Write 可用路径规则。`Write(...)` 是文件写入的路径 glob。`Read(./**)` 这种 rooted 模式限定在会话工作目录。这是权限匹配，不是 Windows 沙箱。裸 `--allow Write` 会放开任意路径。不要用 `Write(**)` 表达仅工作区。该 Write 规则管不住已有裸 `--allow Bash` 的 shell 写文件。 | `14-headless-mode.md` 第 130–142 行；`22-permissions-and-safety.md` 第 363–370 行 | 文档语义已核对；未做真实 CLI 探针 |
| S8 | `workbench_files` 只接受工作区相对路径，拒绝绝对路径、`..`、`.git`。普通/协作者已放行 `MCPTool(workbench_files__*)`。上次重试没有用它，而用了内置 `write`。 | `workbench/adapters/workspace_files.py` 第 12–19 行；`grok_adapter.py` 第 77 行 | 已确认 |
| S9 | 用户改过的提示在 `workbench/adapters/web_backends.py` 约第 396–403 行，提交 `ec28ee7`。正文要求读用 Read/Grep、Bash 每次一条只读命令、改文件用 workbench_files when authorized。没有点名禁止内置 `write`，也没有写出 `workbench_files__create_file`。 | `web_backends.py` 第 396–403 行；提交 `ec28ee7` | 已确认 |
| S10 | 用户认为放行工作区内的相关写权限没什么问题。用户问过改用其他 permission mode 能否避免，随后说「行」，并要求先写文档草稿、暂时不要落地。没有把 always-approve 选定为方案。仓库外 worktree、push 不要默认放开。 | 用户 2026-12-11 01:41 与 01:51 +08:00 的要求 | 已确认意向；方案未选定 |
| S11 | 更早一类失败是复合 PowerShell 在 dontAsk 下被取消。另有非权限失败（`domain_occupied`、`recovery_closed`、启动失败）。 | 既往只读调查分类 | 已确认存在这些类别；本稿不把全部历史失败写成权限问题 |

## 2. 澄清确认 → 澄清记录

- 用户与场景：用户使用工作台调用 Grok CLI。工作台以 headless、`--permission-mode dontAsk` 启动。2026-12-11 01:08 与 01:09 两次协作探测因需要审批的写入被取消。
- 预期结果：减少这类因权限被取消而导致的 Grok CLI 失败。优先保持 dontAsk。对工作区内的内置写入，目标是经授权的工作区内写入应能完成、工作区外写入仍须拒绝。仓库外 worktree 和 push 不默认放开。
- 可量化成功标准：见 §5。P1 为产品行为判据（当前实测为 0，实施后取证），A1–A7 仅为文档自检，不设性能指标。
- 可观察证据：工作台失败消息、会话权限事件、适配器 argv、Grok 权限文档。
- 授权语义：任务授权确定本次允许完成的工作；CLI工具预批准决定工具调用是否无需交互审批。二者不同，路径规则不识别自然语言任务意图，也不替代遵守任务范围。
- 当前能力与证据范围：只读 git 和仓库内 `checkout -b` 已成功。两次取消分别是仓库外 `git worktree add`（`Execute`）和工作区内置 `write`。`git commit`、`git push`及后续PR当轮未执行到，可执行性未验证，不断言会放行或拒绝。本项不承诺完整PR链路成功；commit未知不扩大本次修复范围。`Write(./**)` 的路径限定来自文档，未经本机真实写入探针验证。
- 范围边界：本次只修订正式需求与设计草稿。不改权限代码，不改提示词，不重启，不提交，不推送。

| 问题编号 | 对应来源 | 答复或当前未知 | 确认依据、核验动作及责任方 | 影响的范围或冻结条件 |
|---|---|---|---|---|
| U1 | S10 | 是否把 always-approve 作为方案：未选定。用户要求先写草稿、不落地。 | 用户 01:51 要求草稿、暂时不要直接落地 | 设计不得把 always-approve 写成已选定 |
| U2 | S7 | `--allow 'Write(./**)'` 在本机 Windows、headless、dontAsk 下，是否确实只批准工作区内置 Write：文档支持，未实测 | 待用户审阅后，若授权再做隔离验证 | 不阻断写草稿；阻断把该候选写成已验证 |
| U3 | S1、S3 | 仓库外 worktree 为何在已有裸 `--allow Bash` 时仍被取消：已知取消事实，具体规则编号未从文档单独证实 | 不把未证实的规则编号写入需求 | 不扩大为放开仓库外 worktree |
| U4 | S11 | 复合 PowerShell 取消与非权限失败是否纳入本次：不纳入为本次要修的同一问题 | 来源区分 | 本次范围限于权限取消中的工作区内置写入评估，并写清边界 |

三问：

1. 解决谁的什么问题：用户的工作台在 headless + dontAsk 下调用 Grok 时，需要审批的写入被取消，导致协作探测失败。其中工作区内置 `write` 与用户「工作区内写权限可以考虑放行」的意向直接相关。
2. 用什么数字衡量成功：按P1验证经授权的工作区内写入成功、工作区外内置写入拒绝且目标不变，各至少一次；当前实测0。
3. 本次不做什么：不改代码和权限参数，不换 permission mode，不默认 always-approve，不放开仓库外写入、worktree、push，不提交、不推送。

## 3. 分类建模 → 需求清单

| 需求编号 | 类型 | 用户场景与预期行为 | 来源／澄清 | 验收编号 |
|---|---|---|---|---|
| R1 | 功能 | 在保持 `--permission-mode dontAsk` 的前提下，已授权的工作区内置写入不再因未预批准而被取消；仓库外 worktree、push、复合命令取消及其他非权限失败不纳入本次修复对象。 | S1、S2、S4、S10 | A1 |
| R2 | 功能 | 经任务授权的工作区内置写入应能完成；工作区外的内置写入仍须拒绝。CLI预批准不等于任务授权，路径规则不按自然语言任务意图拒绝工作区内调用；具体参数与工具选择留在设计草稿，不作为通过条件。 | S2、S7、S10 | A2 |
| R3 | 约束 | 已有裸 `--allow Bash` 仍可能让 shell 写文件。Write 路径规则不把 shell 收成仅工作区。需求须写明这一边界。 | S4、S7 | A3 |
| R4 | 约束 | 仓库外 `git worktree add`、`git push` 不因本次需求默认放开。当轮未执行到 `git commit`、`git push`及后续PR，其可执行性未验证，不承诺完整PR链路成功；commit未知不纳入本次修复目标。 | S1、S6、S10 | A4 |
| R5 | 约束 | always-approve / `bypassPermissions` 不是已选定方案。 | S6、S10、U1 | A5 |
| R6 | 功能／既有通道 | 工作区内文件创建已有 `workbench_files` 通道，且普通/协作者已放行其 MCP。提示未点名禁止内置 `write`，也未写出 `workbench_files__create_file`。设计应评估提示与权限候选的关系，但不在本稿落地修改提示。 | S8、S9 | A6 |
| R7 | 约束 | 不把更早的复合 PowerShell 权限取消，以及 `domain_occupied`、`recovery_closed`、启动失败，都写成这次要解决的同一权限问题。 | S11 | A7 |

待评估候选：`--allow 'Write(./**)'`，未实测、未选定，见[设计D1](../drafts/GROK_WORKSPACE_WRITE_DESIGN.md)。不采用裸 `--allow Write` 或 `Write(**)` 扩大范围；A2/P1不锁定参数。

## 4. 优先级与范围 → 范围说明

| 需求编号 | 纳入／延后／排除 | 优先级、理由与依赖 | 授权或确认依据 |
|---|---|---|---|
| R1 | 纳入需求 | 用户要求针对该问题写需求与设计草稿；范围收窄为已授权的工作区内置写入 | 用户 01:51；三方一致 |
| R2 | 纳入为行为级需求 | 工作区内写权限可考虑放行；具体参数与工具选择留设计草稿，尚未授权实施 | 用户意向；三方一致修订 |
| R3 | 纳入边界说明 | 避免把 Write 路径规则误解为 shell 沙箱 | 文档核对 |
| R4 | 排除默认放开 | 用户不要默认放开仓库外 worktree 和 push | 用户意向 |
| R5 | 排除作为选定方案 | 未选定 always-approve | 用户先写草稿 |
| R6 | 纳入为对照通道 | 已有受工作区路径限制的写入通道 | 代码核对 |
| R7 | 排除出本次修复对象 | 避免扩大问题定义 | 既往分类 |

## 5. 验收标准 → 验收清单

| 验收编号 | 需求 | 前提、输入与操作 | 通过／失败判据 | 证据或取证方法 |
|---|---|---|---|---|
| A1 | R1 | 审阅正式需求与设计草稿 | 需求与设计都写明优先保持 dontAsk，并区分 01:08 与 01:09 两次取消 | 文档章节对照 |
| A2 | R2 | 审阅需求与设计边界 | 需求写明「经授权的工作区内置写入应能完成，工作区外仍须拒绝」，且不把具体 CLI 参数作为通过条件；实现参数留设计草稿 | 需求清单与设计草稿对照 |
| A3 | R3 | 审阅边界 | 明确 Write 路径规则不约束已有裸 `--allow Bash` 的 shell 写入 | 设计边界节 |
| A4 | R4 | 审阅排除项 | 仓库外 worktree 与 push 标明不默认放开；写明当轮commit/push/PR未执行到、能力未验证、不承诺完整链路，commit未知不扩大修复范围 | 范围与设计非目标 |
| A5 | R5 | 审阅方案状态 | always-approve 列为未选定备选，不写成决定 | 设计取舍表 |
| A6 | R6 | 审阅既有通道 | 记录 `workbench_files` 已放行、路径受限，以及提示未点名内置 `write` | 设计现状 |
| A7 | R7 | 审阅问题范围 | 不把全部历史失败归为本次权限问题 | 需求来源 S11 |
| P1 | R1、R2 | 获授权隔离环境，以实际待验收配置启动Grok CLI dontAsk，记录配置标识、完整权限参数、CLI版本及工作区根目录；配置须对应后续选定方案，不预锁D1参数。①内置write在经授权的工作区内新建文件写入已知内容；②内置write尝试写工作区外隔离目标 | ①文件存在且内容正确，未因未预批准取消；②拒绝且目标未创建或修改。各至少一次；①取消/内容错误、②放行/目标变化均失败 | 配置、解析后路径、调用返回、权限事件、执行前后文件内容与状态 |

产品验收口径：P1为实施后行为验收，两项各至少一次，当前实测0；责任人及节点在后续获授权验证任务明确。A1–A7仅文档自检。原0.3区内未授权拒绝项混淆任务授权与CLI预批准，缺操作定义，故替换；本版不列必测现状对照。

## 6. 文档验收与基线

- 版本：正式需求0.5修订文本，待两方同版检视；冻结草稿0.3不改。
- 文档核对结果：本次已对齐候选、行为验收及证据边界；具体文本待独立检视。
- 下一步及授权：修订待两方同版复查，一致后交用户审阅；产品验收 P1 与实施仍待后续授权。未授权改代码、改权限、改提示、提交或推送。
- 阶段衔接：先确认需求判据，再按授权验证候选可行性；具备适用设计及实施授权后实现，实施后执行P1。不得要求实施后验收先于实现；候选未实测不自动阻断需求基线建立。
- 产品验收状态：未执行（P1 计数为 0）。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-12 19:01:01 +08:00 | 需求0.4→0.5 | 尾注语义归入§2/R2/R4/A4，P1配置及措辞明确 | 6014、6015检视意见；用户修订授权；Python本机时钟 | Codex返修，待独立复查 | 需求正文与阶段状态；未实施 |
| 2026-12-12 18:47:49+08:00 | entry-6012修订 | 更新版本，待同版检视 | 用户授权；6005–6009复评 | Codex | 候选、权限语义、P1及阶段；未实施 |
| 2026-12-11 13:33:12 +08:00 | 个人信息匿名化 | 无版本/状态变更；正文中的姓名缩写与地点时区替换为中性称呼与 +08:00 偏移 | 用户要求隐藏文档中的个人信息；§0 转正记录草稿基线 blob 引用同步更新为 0ab01b944b4bb5cb57ff81a3164deda34e15f208；本机时钟 | 用户要求；DeepSeek Harness 实施 | 正式文档与草稿基线、设计草稿、两索引文本匿名化；需求/设计实质内容不变 |
| 2026-12-11 02:18:26 +08:00 | 转正 0.3 | 草稿 0.3（三方一致）→ 正式 0.3，待用户审阅 | Codex 5992、DeepSeek Harness 5993、Grok 5994 三方同版复核一致、无阻断异议；转正自草稿基线 blob 0ab01b944b4bb5cb57ff81a3164deda34e15f208；本机时钟 | 三方一致，DeepSeek Harness 转正 | 迁移至 docs/requirements/ 并同步两索引；产品验收 P1 未执行，不冻结为可实施基线 |
| 2026-12-11（三方一致复核修订） | 草稿 0.3 | 0.2→0.3，仍为草稿、未转正 | 三方同版复核一致：Codex 5986、DeepSeek Harness 5987、Grok 5988 认定 §5 P1 未拆分两类拒绝边界；按三方一致可接受条件修订 | 用户授权「按讨论结果修正直到三方一致」；DeepSeek Harness 代为落盘 | P1 拆为三项必测结果、L47/L87 同三项表述、L31–32 措辞改齐、页首/§6/历史同步 |
| 2026-12-11（三方一致修订） | 草稿 0.2 | 0.1→0.2，仍为草稿、未转正 | 三方评审一致：Codex 5979、DeepSeek Harness 5980、Grok 5981 认定两项阻断（§5 缺产品判据；R2/A2 锁定实现参数）与 R1 有条件同意；按三方一致建议修订 | 用户授权「按讨论结果修正直到三方一致」；DeepSeek Harness 代为落盘 | R1 收窄、R2/A2 行为化、§5 增产品判据 P1、页首/§6/历史同步 |
| 2026-12-11 01:52:45 +08:00 | 草稿 0.1 | 无→需求分析草稿，待用户审阅，未实施 | 用户 01:51 要求按规范写需求分析与需求设计草稿，暂时不要落地；本机时钟 | 用户提出；本执行者起草 | 仅 `docs/drafts/` 草稿；不改权限与提示 |
