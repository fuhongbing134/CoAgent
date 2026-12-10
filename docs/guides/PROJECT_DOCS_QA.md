# 指定版本项目资料问答

| 字段 | 内容 |
|---|---|
| 版本／范围 | 0.1；REQ-012隔离开发版，产品验收尚未完成 |
| 需求与设计 | [需求0.3](../requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md)／[设计0.3](../design/C2_PROJECT_DOCS_QA_DESIGN.md) |
| 当前结果 | 待验收；隔离代码81aedcfe已独立通过，用户验收／主同步／托管CI待做，详见[验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md) |

**本隔离版已有固定权限及有限真实问答检查，尚待用户验收／主同步／托管CI。** 支持Codex CLI 0.174.0-alpha.17及已核映像、docs_text_v2和派生目录；未知映像、目录漂移或个人全局AGENTS仍显示生成不可用，不以提高权限绕开。摘要和限制见[验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md)。未同步主项目，以下命令仅供已包含本功能的隔离副本。

## 1. 功能与边界

从工作台的“资料问答”进入独立面板。左侧选择本机Git仓库中的资料版本和Markdown文件白名单，中间连续提问，右侧查看回答引用的原文。资料版本最终解析为完整提交标识，未提交的工作区内容不会混入。

首版只有一个资料集合，生成后端只有Codex。每轮重新检索资料；近期最多5轮已校验的完整问答用于理解追问，更早的轮次压成一份有界摘要。5是上下文窗口，不是总提问次数。压缩可能丢失细节；原始问答仍可查看。摘要不作为项目事实引用或操作授权，也不会带入共享对话历史。

“资料不足”和“资料冲突”是正常结果。引用校验保证引文属于本轮选定原文，不能代替对回答含义的人工判断。资料版本无法证明工作台当前环境变量、运行状态或数据库内容。

只有已匹配并核实原生工具限制的Codex策略才能生成。不匹配时显示生成不可用，保留资料及历史查看能力；不会退回普通聊天权限、恢复旧原生会话或改投其他Agent。资料中的命令和邀请只是文字。本功能不编辑资料、不执行命令、不联网检索，也不建立多Agent协作任务。应用自身会保存资料快照、问答及执行元数据，不能称整机零写入。

## 2. 在独立副本准备运行

以下命令用于隔离副本。不要在真实工作台的操作窗口设置这些变量，不复制真实数据库。用普通PowerShell打开已经包含本功能的独立项目副本，再逐块执行；每块无报错后继续。`<BASE_PYTHON>`必须替换为已验证的基础Python完整路径。

```powershell
$ErrorActionPreference = 'Stop'
$C2Project = (Get-Location).Path
$C2Python = '<BASE_PYTHON>'
if (-not (Test-Path -LiteralPath (Join-Path $C2Project 'web_chat.py') -PathType Leaf)) { throw '请先进入隔离项目根目录。' }
if (-not (Test-Path -LiteralPath $C2Python -PathType Leaf)) { throw '请填写有效的基础Python路径。' }
& $C2Python -B -c "import sys, sqlite3; import mcp; print(sys.executable)"
if ($LASTEXITCODE -ne 0) { throw '基础环境检查未通过。' }
git --version
if ($LASTEXITCODE -ne 0) { throw '未找到Git。' }
$C2Commit = (git rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $C2Commit -notmatch '^[a-f0-9]{40,64}$') { throw '没有可读取的Git提交。' }
```

建立新的运行目录。源资料与运行数据必须分开；每次试验使用新名称，已有目录不覆盖。

```powershell
$C2Run = Join-Path $env:TEMP ('coagent-docs-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $C2Run) { throw '运行目录已存在，请保留并重新选择新名称。' }
New-Item -ItemType Directory -Path $C2Run | Out-Null
$env:AGENT_BRIDGE_DB = Join-Path $C2Run 'isolated.db'
$env:AGENT_DOCS_DATA_ROOT = Join-Path $C2Run 'documents'
$env:AGENT_DOCS_SOURCE_ROOT = $C2Project
$env:AGENT_EXECUTION_RECOVERY = '1'
Write-Host ('ISOLATED_DB=' + $env:AGENT_BRIDGE_DB)
Write-Host ('DOCS_DATA=' + $env:AGENT_DOCS_DATA_ROOT)
Write-Host ('SOURCE_COMMIT=' + $C2Commit)
& $C2Python -u -B .\web_chat.py --port 8899
```

先核对启动输出的数据库位于刚创建的`$C2Run`中，再访问`http://127.0.0.1:8899/docs`。8899仅为示例独立端口；如果已被占用，选择其他空闲端口，不结束其他服务。保持此窗口运行。通过Ctrl+C停止；这些环境变量只存在于该PowerShell及其子进程，关闭该窗口即可结束本次配置。

源仓库必须是完整本地对象库。部分克隆、外部对象替代路径、受控Git无法排除的配置或缺失对象会被拒绝，不会自动fetch。Codex生成另要求已核Windows映像、可用原认证和匹配策略／目录；元信息用自有空配置目录，实际生成保留原认证并忽略个人配置，不复制认证。`codex --version`成功不代表生成权限或账号调用已经验证。不要为消除提示删除用户全局指令或放宽工具权限，先核对统一状态中的支持边界。

## 3. 操作顺序与正常结果

1. 在左侧“资料版本”填上一步的完整`$C2Commit`，文件每行一个，例如`README.md`与`docs/guides/REPRODUCIBLE_DEMO_CI.md`。只填写愿意纳入集合的已提交Markdown文件，不能输入目录通配符。
2. 阅读发送授权：Codex将收到本次问题、检索片段以及该资料对话的有限历史和摘要。确认文件可发送后才勾选，点击“创建资料集合”。不勾选也可以建立资料快照，之后通过“保存发送授权”明确授权。
3. 核对左侧解析后的提交标识和白名单。生成可用且已授权时才提问，例如“这份资料中的演示用途是什么？”。不点击共享对话的广播按钮。
4. 发送后会显示准备上下文、整理摘要或生成回答。同一集合只执行一个问题，不隐式排队；每父问题每purpose至多一次应用启动，不做应用重启／输出修复重试。原生HTTP重试或流重连可能且受问题总时限约束；断连后查询原请求，不重新发送来重跑。
5. 回答下点击来源，应显示该提交的文件、章节和行号原文。原文中的脚本或HTML按普通文字显示。回答缺少有效引用或格式错误时应明确失败，不能显示成已核实结论。
6. 可直接追问“它有什么限制？”。达到窗口上限后，早期摘要可以展开查看。摘要更新失败但原生调用已合法退出时，页面提示仅使用近期窗口；超时、取消或退出未知则不继续启动后继回答。
7. 点击“停止本次问题”只停止当前请求。确认停止后不发布迟到回答；若进程退出仍未知，会保留原执行占用并给出明确失败，不能因页面按钮恢复就假装安全释放。
8. 需要新资料时，在“资料版本”填写目标提交或分支，点击“刷新到此版本”。成功后新建B版对话，历史和摘要从空开始；旧A版对话只读，其引用仍定位A。刷新失败保留A，不切换到半成品。

“新建对话”清空新对话的上下文，仍使用同一个资料版本；它不会删除旧记录。更换仓库或扩大白名单不属于现有集合的刷新，使用独立运行目录重新建立集合并确认授权。

## 4. 预算在哪里调整

统一默认值位于[Limits](../../workbench/documents/budgets.py)，环境变量为`AGENT_DOCS_`加大写字段名。只接受正十进制整数；非法值使资料服务不可用，避免悄悄使用另一组值。修改后重启隔离工作台生效，不做后台热更新。每个请求保存实际预算。

| 项目 | 默认值 | 环境变量 |
|---|---:|---|
| 近期完整历史轮数／正文字符 | 5／12000 | `AGENT_DOCS_HISTORY_TURNS`／`AGENT_DOCS_HISTORY_CHARS` |
| 摘要输入／输出字符 | 16000／2000 | `AGENT_DOCS_SUMMARY_INPUT_CHARS`／`AGENT_DOCS_SUMMARY_OUTPUT_CHARS` |
| 本次问题字符 | 2000 | `AGENT_DOCS_QUESTION_CHARS` |
| 检索片段数／字符 | 6／8000 | `AGENT_DOCS_EVIDENCE_CHUNKS`／`AGENT_DOCS_EVIDENCE_CHARS` |
| 宿主序列化输入字符／字节 | 32000／131072 | `AGENT_DOCS_INPUT_CHARS`／`AGENT_DOCS_INPUT_BYTES` |
| 原始结果字节 | 65536 | `AGENT_DOCS_RESULT_BYTES` |
| 每次生成／整个问题秒数 | 180／360 | `AGENT_DOCS_CALL_SECONDS`／`AGENT_DOCS_REQUEST_SECONDS` |
| 问答状态文件字节 | 16777216 | `AGENT_DOCS_STATE_BYTES` |
| 文件数／每文件字节／集合字节 | 64／262144／4194304 | `AGENT_DOCS_MAX_FILES`／`AGENT_DOCS_MAX_FILE_BYTES`／`AGENT_DOCS_MAX_TOTAL_BYTES` |
| 保留快照数 | 10 | `AGENT_DOCS_MAX_SNAPSHOTS` |

例如在启动前设置`$env:AGENT_DOCS_HISTORY_TURNS = '5'`。通常先保留默认值；出现明确缺失上下文、摘要代价或状态容量问题后，只调整相关预算并记录体验。扩大字符预算不等于模型支持相同token数。原生客户端还会附加固定上下文，因此宿主32k字符不是完整模型API输入上限，也不是费用保证。宿主补入引用后的规范化结果另有原始结果预算4倍的上限。

## 5. 如何核对与排错

只在隔离副本运行离线检查，无需账号，不外发资料：

```powershell
& $C2Python -B -m unittest discover -s tests/unit -p 'test_docs_*.py' -v
if ($LASTEXITCODE -ne 0) { throw '资料问答离线检查未通过，先检查失败项。' }
```

本轮同命令79项：78通过、1显式opt-in本机原生审计跳过（68.085秒），原生专审另1通过（6.889秒）。默认跳过避免离线CI要求特定CLI。独立C2 CI步骤显式C2_NATIVE_LOOPBACK=0；托管C2 CI尚未运行，待授权推送确认，不以C1已完成CI替代。纯离线夹具不能证明真实Codex的回答含义、权限或网络行为；不要把模拟31次以内的场景检查记成实际API调用。需要核对界面且具备Node和Chrome时，可单独运行`node tests/integration/docs_panel.cjs`；它使用合成API，仍不调用模型或真实数据库。

| 提示／现象 | 含义与处理 |
|---|---|
| 未配置独立运行目录 | 设置`AGENT_DOCS_DATA_ROOT`，确认在源仓库之外，再重启隔离服务 |
| 未授权发送 | 核对白名单后保存明确授权；不需要重建集合 |
| 原生版本／工具限制未验证 | 当前策略不能证明所需限制；保持生成关闭，核对版本适配记录，不能通过提高权限绕开 |
| 文件或Git对象拒绝 | 检查固定提交、Markdown路径、完整对象及仓库配置，不以工作区文件替代 |
| 当前问题仍在执行 | 等待或停止当前请求，通过状态查询查看结果，不重复提交 |
| 回答引用／模型格式无效 | 本次失败且不会自动重试；检查具体结果，不将无依据文字发布为答案 |
| 退出未确认 | 执行占用保留，不继续summary或answer；按已有执行恢复机制核验，不能手改数据库释放 |
| 接近状态容量 | 原记录仍可查看；保留旧运行目录，选择新目录，或在确认空间后提高状态预算并重启；不自动删除历史 |

14次受控真实生成及人工核对见[验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md)，非原16场景公共资料真实全量语义评估。前轮872c6fa需修改报告保留，代码81aedcfe已独立复核通过，后续交用户验收，并按授权处理主同步／托管CI。主同步、日常使用及远端交付另行交接，不重复已收口R6/R7现场。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 04:33:25 +08:00 | C2／代码批准后阶段接收 | 原保守实现中→待验收，非已验证 | task-execution1.2.3§7.2；81代码正式批准，形成稿§15先记更正 | 负责人核规范，Codex接收归位 | 用户验收／主同步／托管CI待做，主同步／合入未授权未执行；旧历史保留 |
| 2026-12-11 04:30:05 +08:00 | C2／隔离代码批准归位 | 待复核→81aedcfe本地代码正式通过，仍实现中 | 形成稿§15；47文件累计S1–S9、原生N1–N5关闭 | 两名非作者正式结论，负责人审核，Codex归位 | 仅文档delta；待用户验收／主同步／托管CI，后继文档另回读 |
| 2026-12-11 04:14:42 +08:00 | C2／最终统计与摘要证据边界 | 前轮统计→79项78通过／1跳过；摘要机制与语义分列 | 形成稿§14及验证报告；13项boundary、真实14次有限复用 | 负责人实测，非作者核对12答案，Codex归位 | 旧74／78保留历史；摘要原文未留不补造，仍待新候选复核／用户验收 |
| 2026-12-11 04:10:48 +08:00 | C2／固定权限与有限真实验证 | 原生阻断旧状态→有限验证已有，仍实现中 | 形成稿§14及公开分层验证报告，旧证据按时点保留 | 负责人报告，Codex同步，新候选复核待完成 | 未用户验收／主同步／远端交付；C2托管CI待授权推送运行 |
| 2026-12-11 03:29:53+08:00 | 0.1／隔离实现使用交接 | 无→功能、操作、集中预算和正常判据说明 | 已批准需求／设计0.3；形成稿§12前置记录 | 用户授权开发，Codex整理 | 仅隔离版本指南；不表示真实生成或产品验收通过 |
