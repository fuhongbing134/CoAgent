# 指定版本项目资料问答：验收与安全交付

| 字段 | 内容 |
|---|---|
| 版本／状态 | 1.1／功能已签收，本地集成已完成。远端交付见 [PR #10](https://github.com/fuhongbing134/CoAgent/pull/10)。 |
| 功能依据 | [需求0.4](../requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md)、[最终验收总表](../verification/PROJECT_DOCS_QA_ACCEPTANCE_CURRENT.md) |
| 使用说明 | [资料问答指南](PROJECT_DOCS_QA.md) |
| 形成记录 | [形成稿§23](../drafts/C2_PROJECT_DOCS_QA.md#23-最终验收整理与安全交付准备) |

**历史适用范围为 0.4。** 本文保留当时的真实使用配置及完成记录。0.5 的新用户默认目录、旧版登记和授权流程见[日常使用指南](PROJECT_DOCS_QA.md)。本轮无需重做本文的同步及集成步骤。

## 1. 功能验收已完成

用户已按最终 A1–A11 矩阵确认本次功能验收通过。现有技术证据足够，不重发原9问、重做摘要链或为消耗预算重复真实模型调用。产品签收、主项目集成、CI和Git交付分别记录，不互相代替。

## 2. 同步前核对

1. 记录固定交付提交、树标识、相对基线的完整文件清单及内容摘要，核对对应产品版本的非作者批准。保留C2完整必要提交，不只挑最后一笔体验提交。
2. 确认主项目没有未提交／未跟踪的开发工作。存在时停止，由原任务保存；不能自动stash、替其提交或强制切换。
3. 核对main仍是准备时基线。main已推进或不能快进时，暂停并重新评估合流，不强推、不以覆盖复制处理冲突。
4. 获得实际同步授权后，停止目标工作台，核对真实数据库路径，取得一致备份；不得复制验收数据库替换真实库。
5. Git交付只包含已维护源码、测试、文档及工作流，不包含数据库、资料问答状态、会话、登录配置、虚拟环境或整个.git目录。不要使用整目录复制来同步。

交付命令应显式选用支持所用参数的本地Git，不假定系统PATH首项足够新；固定程序更新或路径变化时先重新核对。同步阶段以命令级禁用隐式取网、fsmonitor／hooks，不更改全局Git配置；授权后的push单独允许目标远端访问。

本次新起点为 fb1cd1d，包含 Grok 的工作区写入改动。隔离候选汇合该起点与已验收的 831685d。四份公共索引保留双方条目和历史，两份索引补入缺失的匿名化记录。C4 登记已在新版计划§18 中保留。

备份和内容核对不能代替主目录的保存授权。实际切换前须按约定另行保存本地未提交工作，核对新起点仍是候选祖先，再从该起点建立单独的本地使用分支并快进。保留 main，避免强制切换。同步本身不迁移业务库。

## 3. 真实使用配置

所有配置在新的PowerShell窗口设置，避免把隔离验收窗口的变量带入真实使用。以实际确认的目录替换下列通用占位符；不要原样执行占位符。

```powershell
$ErrorActionPreference = 'Stop'
$C2Project = '<MAIN_PROJECT>'
$C2Python = '<BASE_PYTHON>'
$C2Git = '<SUPPORTED_LOCAL_GIT_EXE>'
$C2RealDb = '<EXISTING_REAL_DATABASE>'
$C2DocsData = '<PERSISTENT_DOCS_DATA_OUTSIDE_REPOSITORY>'
$C2Codex = '<VERIFIED_CODEX_EXE>'
if (-not (Test-Path -LiteralPath $C2RealDb -PathType Leaf)) { throw '原数据库不存在；停止，不新建替代。' }
if (-not (Test-Path -LiteralPath $C2Python -PathType Leaf)) { throw '基础Python不存在。' }
if (-not (Test-Path -LiteralPath $C2Git -PathType Leaf)) { throw '已核Git不存在；停止，不回退未知程序。' }
if (-not (Test-Path -LiteralPath $C2Codex -PathType Leaf)) { throw '已核Codex文件不存在；不自动换版本。' }
if ((Get-FileHash -LiteralPath $C2Codex -Algorithm SHA256).Hash.ToLowerInvariant() -ne 'c6daa68b459c8065c5b44209be4cdf3863e4faafa9a82de95e9f46a9cc732b4c') { throw 'Codex不是本功能已核映像。' }
$env:AGENT_BRIDGE_DB = $C2RealDb
$env:AGENT_DOCS_DATA_ROOT = $C2DocsData
$env:AGENT_DOCS_SOURCE_ROOT = $C2Project
$env:AGENT_EXECUTION_RECOVERY = '1'
$env:PATH = [IO.Path]::GetDirectoryName($C2Codex) + [IO.Path]::PathSeparator + [IO.Path]::GetDirectoryName($C2Git) + [IO.Path]::PathSeparator + $env:PATH
$env:PYTHONDONTWRITEBYTECODE = '1'
Set-Location -LiteralPath $C2Project
& $C2Python -u -B .\web_chat.py --port 8765
```

`AGENT_DOCS_DATA_ROOT`必须在源仓库外，保存本功能快照和问答，不能指向旧验收目录或真实数据库文件；资料功能没有该配置时不可用。`AGENT_BRIDGE_DB`保留确认过的原库路径，不得照搬隔离示例的isolated.db。启动输出的数据库必须与预期一致，确认后再打开页面。

正常使用时，工作台会在原库中记录资料来源和运行信息。C2 无需迁移业务表，本次集成确认现有 schema 5 可启动。若其他环境提示需要迁移或不兼容，请停止并另行核对。实际生成仍要校验账号和权限，遇到未知版本时保持禁用。

## 4. 同步后只做一次集成检查

| 操作 | 正常结果及停止边界 |
|---|---|
| 打开共享对话及`/docs` | 旧聊天仍在，出现资料问答入口；启动及页面无新的配置／存储错误 |
| 首次点推荐设置 | 显示该固定提交的可编辑文档清单；缺失明示，不自动创建或勾选授权。已有集合保持原范围 |
| 确认资料范围和生成状态 | 只选择已确认可发的公开资料；固定原生前提不满足则停在明确不可用，不换权限绕过 |
| 必要时提交1个问题 | 在明确授权发送后最多一次公开资料问答，回答可定位文件／版本／行范围；不继续8／9问或触发新摘要链来凑完整 |
| 打开引用及阅读历史 | 原文对应所选版本；问答区独立滚动，桌面摘要／输入仍可见，读旧轮不被更新拉走 |

集成检查只确认真实入口与配置接通，不代替既有检索、摘要、故障及三视口证据。实际若产生1次原生启动，按实际更新累计账本；当前28／31保持不变。出现具体新失败就保留信息停止，由对应缺陷处理，不自行反复提问或重跑整链。

## 5. Windows CI及远端交付

现有[离线工作流](../../.github/workflows/offline-ci.yml)在main、两条既有C1分支的push、目标为main的PR及manual触发。**只推一个新C2分支不会自动命中push过滤。**

后续获得推送／PR授权时，优先只推独立交付分支并创建指向main的draft PR，运行一次PR Windows CI；无需合入或修改工作流来触发，也不同时再manual运行同一套。CI在Windows2025上使用Python3.13.7／Node22.20.0，包含资料问答离线合同，显式关闭原生回环；不发送真实问题／资料、不访问真实数据库，不能代替真实功能验收。

只有该实际提交的CI通过、差异及有效审核确认、没有未解决阻断且获得合入授权后，才考虑合入main。C4分支保护仍只登记，不在本次设置远端强制门槛。旧失败和跳过不因新绿灯改写；合入后主项目工作区采用哪个分支、是否需要重启另作运行交接。

## 6. 本次交付记录

原有文档已单独留存。主项目在 220a8f5 完成一次集成，保留原库，未发送新的模型问题。Windows 工作树兼容性修复及验证见 [REQ-012](../requirements/tracking/REQ-012.md#工程交付记录)。以 [PR #10](https://github.com/fuhongbing134/CoAgent/pull/10) 的实际提交、检查结果和合并记录为准。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-17 20:55:57 +08:00 | REQ-012／历史标注 | 原交付步骤 → 限定原版本 | 形成稿 §29，0.5 目录规则变化 | 用户授权，Codex 整理，本机时钟 | 不改变原签收证据 |
| 2026-12-13 20:37:48 +08:00 | C2／交付指南 | 更新本地集成结论和远端记录入口 | [PR #10](https://github.com/fuhongbing134/CoAgent/pull/10)、REQ-012 | 用户授权交付，Codex 核对 | 仅 C2，原签收范围不变 |
| 2026-12-13 19:58:19 +08:00 | 1.1／同步条件 | 原基线→核对新主线 fb1cd1d | 用户确认本次功能验收通过，形成稿§24、831685d 验收总表 | 用户决定，Codex 记录，本机时钟 | 保留双方历史，主工作目录不动 |
| 2026-12-12 20:28:40 +08:00 | 1.0／安全交付指导 | 无→签收、同步前提、真实配置、一次集成及CI安排 | 用户批准准备，形成稿§23及实际Git／workflow只读核对 | Codex整理，协作者只读评估 | 不执行真实同步、迁移、模型或远端操作，目标未提交工作保留 |
