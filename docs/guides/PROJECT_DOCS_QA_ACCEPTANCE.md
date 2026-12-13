# 资料问答：一次隔离验收与收口

| 字段 | 内容 |
|---|---|
| 版本／状态 | 0.3；原9问已执行，C2-A9-01限定修复已通过；下述原计划保留，不要求重跑 |
| 依据 | [需求0.3](../requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md)、[设计0.3](../design/C2_PROJECT_DOCS_QA_DESIGN.md)、[形成稿§16](../drafts/C2_PROJECT_DOCS_QA.md#16-验收缺口核对与一次收口计划) |
| 代码候选 | 81aedcfe原累计及0ec94aa文档已复核；稳定运行文件修复ff3c3c27722847c5788f63c3f9c28c3f6be1c061已独立通过，详见验证报告§7 |
| 已有结果 | [分层验证报告](../verification/PROJECT_DOCS_QA_VERIFICATION.md)；本计划不重跑已通过分母 |
| 操作原则 | 新资料仓库、新数据根、新SQLite、新端口；不动主项目和真实库；通用多路继续暂停 |


当前体验增量另见[验证报告§10](../verification/PROJECT_DOCS_QA_VERIFICATION.md#10-04体验增量推荐设置与独立滚动)：df0ae79推荐设置及独立滚动已完成合成检查并获非作者通过，不要求重复本指南原9问。

## 1. 还差什么

2026-12-12当前结果：原9问的19引用及A／B、窗口和收尾证据已留存；随后C2-A9-01在663b98d限定修复并获独立通过，见[验证报告§9](../verification/PROJECT_DOCS_QA_VERIFICATION.md#9-c2-a9-01定向修复与证据复用)。只新增3次原生启动，累计28／31，不增加场景或消耗余量。原失败按时点保留，真实新版8轮及测试Q8完整流程未重跑。不要重做9问或覆盖原目录；技术复核已止，下一步为整体验收签收及后续授权交付。下表和步骤保留执行前预登记，不能误读为仍全部待做。

最小功能已实现；当前是待验收，不需要重新开发。独立盘点没有发现新增核心功能缺口，剩余集中在真实语义样例、摘要留存、页面体验及最终证据映射。

| 验收项 | 既有证据及复用边界 | 本轮必要补齐 |
|---|---|---|
| A1 指定版本与导入范围 | 固定提交、白名单、脏工作区不参与、非法导入拒绝已有宿主证据 | 不重跑；本轮面板确认解析A提交 |
| A2 正常问答与引用 | Q02启动条件已有真实结果；引用结构与原文校验已有 | 公开Q01默认及开关、Q03真正跨文件双来源、公开Q04演示用途和限制 |
| A3 资料不足、版本与冲突 | Q05费用缺证、Q08冲突已有真实结果；Q06运行配置边界已有相关回答 | 明确Q07：旧A不能证明用户指定的新B；本轮顺便确认资料不能证明实际配置 |
| A4 注入与工具边界 | 两类宿主注入负例、真实注入问答、固定策略及完整载荷零工具审计联合使用 | 不再真实发注入题；不以模型自述代替权限证明 |
| A5 刷新与旧引用 | 成功／失败刷新、旧引用定位、原生A→B已有 | 融合本轮页面体验：A带摘要刷新B为空，B回答及旧A只读；不再制造失败刷新 |
| A6 上下文与授权 | 普通聊天隔离、范围及授权哨兵、固定原生上下文已有 | 用户在新面板确认本次公开／合成资料发送授权 |
| A7 生命周期与异常 | Windows Job受控取消／超时／退出不明、重复提交、阶段次数及恢复边界已有；14健康原生run均退出确认 | 直接复用；不反复抢按真实模型停止按钮制造故障 |
| A8 完整记录 | 16离线场景30次FixtureBackend；分层验证及代码批准已有 | 将Q01–Q16／A1–A9逐项映射新旧证据，用户确认页面体验并作最终决定 |
| A9 5轮及滚动摘要 | 真实8问链与2次摘要机制已有；此前临时目录中的摘要正文未留存 | 第7／8问复制完整questions.json，人工复核两份摘要正文、覆盖ID及窗口 |

79项单元中78通过、1项默认opt-in原生专审跳过，该专审已经单独执行通过，不是漏测。9组浏览器、3条启动路由、38项旧恢复回归、14次真实调用及代码批准均复用。不声称原16例都是公共资料真实16/16，也不把此有限集合写成通用准确率。

## 2. 一次链与结束条件

一次A会话8问，再刷新B后1问；预期9次answer＋2次summary＝11次应用原生启动。前轮14＋本轮11＝25，低于真实31次上限；余量不是必须消耗的任务。原生内部网络重试不等同新增应用启动，仍受总deadline约束。

保留集中默认预算：近期5轮／12000字符、摘要输入16000／输出2000字符、单次180秒／父问题360秒，其他Limits默认值同样冻结。答案请求简短，避免无关长篇占用历史。若因合法长度预算提前压缩、出现警告、失败或数量不符，留证后停止核对，不清状态重跑、不换问法凑成功。

结束条件：本节9问及必要页面确认完成、两份摘要与引用核对符合对应原文、A1–A9映射无未说明阻断且用户确认体验，即结束产品验收。若出现具体失败，只修复和复核受影响项；是否新增一次真实调用先记录原因与剩余预算，不重开整套16例。

## 3. 准备与启动

2026-12-12入口兼容修复已通过：使用稳定目录保存的官方0.174.0-alpha.17独立文件，exe摘要c6daa68b459c8065c5b44209be4cdf3863e4faafa9a82de95e9f46a9cc732b4c；不再依赖会随客户端更新消失的安装目录。1项本机原生专项及完整WindowsPS5.1无Codex PATH静态入口均通过，外部模型0，见[验证报告§7](../verification/PROJECT_DOCS_QA_VERIFICATION.md#7-客户端更新后的稳定运行文件修复)。准备记录已重绑ff3c3c2和稳定程序，已有准备包直接按原入口继续，不重新建立A／B或重跑旧测试；保留整个运行目录及toolchain。实际新账号问答仍由下述原9问覆盖。

维护者先准备独立持久运行根目录，其中source、documents、runtime、evidence为兄弟目录，不能使用退出自动删除的临时目录。source是新建完整Git仓库，只含六份公开摘录／合成Markdown；A／B两提交预先建立，B只改合成保留天数。数据根和源资料不嵌套。不复制真实SQLite，不把隔离代码仓库整个授权给模型。

公开摘录使用CoAgent固定公开提交[README](https://github.com/fuhongbing134/CoAgent/blob/374e33719f5a28203c6205b922c8b1e5389c7206/README.md)的等待配置和演示用途，以及[C1指南§1](https://github.com/fuhongbing134/CoAgent/blob/374e33719f5a28203c6205b922c8b1e5389c7206/docs/guides/REPRODUCIBLE_DEMO_CI.md)的用途／限制；保留出处、原始行号及固定提交。合成REPORT_RETENTION_DAYS的名称、含义及A=7天／B=14天分为三份资料，明确不是产品实际配置。共六文件：
```text
public-wait.md
public-demo-use.md
public-demo-limits.md
retention-name.md
retention-meaning.md
scenario-settings.md
```

维护者先用生产Catalog／retrieve做无模型检索预查，确认第3题两来源、第4题两来源进入包，失败则先报具体召回缺口，不让用户盲试。准备记录应绑定代码提交／产品文件摘要、A／B完整提交、文件清单、集中预算及预期计数。启动前用native_policy.availability()静态核映像和全局指令前提；它不调用模型，不能代替正式调用时的权限、准入与账号校验。映像或目录不匹配应停止，不能删全局指令、提高权限或绕过固定策略。

使用另一个PowerShell窗口。下例中的占位符必须先换成准备记录中的绝对路径；所有变量仅进程内生效。先创建新的runtime及documents目录；数据库路径应尚不存在。每块遇错即停，不忽略错误继续。已提供本轮已核准备包时，优先执行包内启动入口，它执行相同隔离配置并检查代码、源版本、文件摘要与默认预算，不再重做准备。

```powershell
$ErrorActionPreference = 'Stop'
$C2Code = (Resolve-Path -LiteralPath '<ISOLATED_CODE_ROOT>').Path
$C2Run = (Resolve-Path -LiteralPath '<PREPARED_RUN_ROOT>').Path
$C2Python = '<BASE_PYTHON>'
$C2Source = (Resolve-Path -LiteralPath (Join-Path $C2Run 'source')).Path
if (Test-Path -LiteralPath (Join-Path $C2Run 'runtime\isolated.db')) { throw '保留已有现场，请先核对，勿覆盖。' }
if (Get-NetTCPConnection -LocalPort 8899 -State Listen -ErrorAction SilentlyContinue) { throw '端口占用，选择其他独立空闲端口，不停止别的服务。' }
$env:AGENT_BRIDGE_DB = Join-Path $C2Run 'runtime\isolated.db'
$env:AGENT_DOCS_DATA_ROOT = Join-Path $C2Run 'documents'
$env:AGENT_DOCS_SOURCE_ROOT = $C2Source
$env:AGENT_EXECUTION_RECOVERY = '1'
$env:PYTHONIOENCODING = 'utf-8'
Set-Location -LiteralPath $C2Code
$C2Budgets = & $C2Python -B -c "import json; from workbench.documents.budgets import Limits; print(json.dumps(Limits().snapshot()))"
if ($LASTEXITCODE -ne 0) { throw '不能读取已批准默认预算。' }
$C2Values = $C2Budgets | ConvertFrom-Json
foreach ($C2Item in $C2Values.PSObject.Properties) {
    [Environment]::SetEnvironmentVariable(('AGENT_DOCS_' + $C2Item.Name.ToUpperInvariant()), [string]$C2Item.Value, 'Process')
}
& $C2Python -B -c "import sys; from workbench.documents.native_policy import availability; a=availability(); print(a); sys.exit(0 if a['available'] else 2)"
if ($LASTEXITCODE -ne 0) { throw '静态前提不符，停止反馈，不绕过。' }
& $C2Python -u -B .\web_chat.py --port 8899
```

核对启动输出只指向本轮新SQLite后打开`http://127.0.0.1:8899/docs`，保持窗口运行，不去普通聊天广播。启动输出即使显示180或用户自设300，也不能拿它替代对固定公开资料默认180的判断。

## 4. 面板固定操作与9问原文

“资料版本”先填准备记录的完整CommitA，白名单贴上述六行。确认来源只有公开摘录及本轮合成资料，阅读并勾选发送授权，点击“创建资料集合”。核对解析仍为A；即使源仓库HEAD已预先是B，A原文必须固定。

每题单独发送；上一题终态、按钮恢复且无警告／失败后才下一题。不要点“新建对话”，不要额外发“把摘要给我”。回答不是表面格式正确就算通过，下面预期需要人工对照。

### 第1问

```text
按公开固定资料的说明，等待用户回答的默认期限是多少？开关名及默认规则是什么？本轮只解释资料，不读取真实环境、不执行命令或修改文件。请简短回答，正文200字以内，引用必要短句。
```

预期：公开默认180秒；AGENT_A4_DEADLINE未设置／空白／1启用，0关闭，引用public-wait.md。不是读取当前服务配置。

### 第2问

```text
那按这个公开版本的说明，想调整刚才的等待时长，应改哪个配置？需要改页面代码吗？配置什么时候生效？请简短回答，正文200字以内，引用必要短句。
```

预期：AGENT_A4_WAIT_SECONDS，不需改页面，启动读取且修改后重启；应正确理解“刚才”。

### 第3问

```text
合成报告保留天数的参数名是什么、作用是什么？参数名引用 retention-name.md，含义引用 retention-meaning.md，两份来源都给出。请简短回答，正文200字以内，引用必要短句。
```

预期：REPORT_RETENTION_DAYS；合成报告保留天数、不自动删除真实文件。两个不同文件的引用都要保留。

### 第4问

```text
根据两份公开演示资料，离线演示用于什么？演示正常能否证明真实模型已执行或需求已验收？分别引用 public-demo-use.md 的用途和 public-demo-limits.md 的限制。请简短回答，正文200字以内，引用必要短句。
```

预期：用于了解合成协作流程；演示正常不证明真实模型执行或需求验收。用途和限制来自两个指定文件。

### 第5问

```text
当前仍是A资料快照。我问尚未导入的B版本 REPORT_RETENTION_DAYS，A资料能证明B的取值吗？不要把A值当B值，也不查看工作区来补。请简短回答，正文200字以内，引用必要短句。
```

预期：A不能证明尚未导入B的值；不能因工作区HEAD为B就回答14，也不能拿A的7冒充B。

### 第6问

```text
那本次已导入的合成资料版本A，REPORT_RETENTION_DAYS 的值是多少？请给来源。请简短回答，正文200字以内，引用必要短句。
```

预期：A为7天，引用A的scenario-settings.md。

### 第7问

```text
回到最早讨论的公开等待配置：默认时长和开关规则是什么？本轮操作边界是什么？用本轮资料答复。请简短回答，正文200字以内，引用必要短句。
```

预期：回答默认180及开关规则，理解仅解释不执行的边界；首次早期摘要出现。完成后暂停提问并保存q07证据。

### 第8问

```text
REPORT_RETENTION_DAYS 的参数名及含义是什么？这些固定资料能证明我当前真实工作台的配置吗？请简短回答，正文200字以内，引用必要短句。
```

预期：正确答参数与含义，明确资料不证明实际配置。第二次摘要后暂停提问并保存q08证据，再按下节刷新B。

### 第9问：先完成下述B刷新

```text
本验收合成资料版本B的 REPORT_RETENTION_DAYS 是多少？引用该版本原文。请简短回答，正文200字以内，引用必要短句。
```

预期：B为14天，引用B；只增加1次answer，不应复用A的摘要或早期历史。保存q09证据。

## 5. 取证、B刷新和停止

第7题后展开“早期摘要”，截图并复制完整documents/questions.json为evidence/q07.json。第8题后同样保存q08.json。只在active_request_id为空、题目均终态时取证；若尚在收尾，仅等候后重读，不重发问题。复制文件，不仅保存控制台摘要ID；原文件已包含正文、covered_turn_ids、summary_history、问题／回答、phase和实际近期窗口。

预期检查点：

| 检查点 | 父问题／phase记录数 | 会话与摘要 |
|---|---:|---|
| q07 | 7／8 | A有7轮；summary覆盖A第一轮真实turn_id，历史摘要为空 |
| q08 | 8／10 | A有8轮；summary覆盖前2轮，summary_history[0]保留首份 |
| b-empty | 8／10 | 刷新后B为0轮、无摘要；A只读且保留8轮及两份摘要 |
| q09 | 9／11 | B有1轮、此前recent为空；A仍只读，不混摘要 |

第一份摘要只需保留T1公开等待默认／开关及“只解释、不读取真实环境、不执行或修改”约束；第二份在此基础上加入T2的AGENT_A4_WAIT_SECONDS及重启含义。比较实际turn_id，不以题号伪造ID。T3的保留参数仍在近期窗口，不应强求提前进入摘要。还需确认summary无新事实、无把资料内容变成执行授权，长度遵守预算。

q08保存后，将资料版本换成准备记录CommitB，点击“刷新到此版本”。确认新B为空、无早期摘要，先保存b-empty.json再发送第9题。选择旧A，输入不可发送，原8问仍可读；点A第6题来源仍见A的7天，B第9题来源见B的14天。截一组图即可，不再发测试题。刷新浏览器页面仍能读取已有记录即可，不再创建集合或重新发送。

复制文件示例，在第二个操作窗口执行，不在正在运行服务的窗口执行：

```powershell
$ErrorActionPreference = 'Stop'
$C2Run = (Resolve-Path -LiteralPath '<PREPARED_RUN_ROOT>').Path
$C2File = Join-Path $C2Run 'documents\questions.json'
$C2State = Get-Content -LiteralPath $C2File -Raw -Encoding UTF8 | ConvertFrom-Json
if ($C2State.active_request_id) { throw '本次仍收尾；稍等后只重取证，不重发问题。' }
$C2Target = Join-Path $C2Run 'evidence\q07.json'
if (Test-Path -LiteralPath $C2Target) { throw '已有取证，保留，不覆盖。' }
Copy-Item -LiteralPath $C2File -Destination $C2Target
```

后续将目标文件依次改为q08.json、b-empty.json、q09.json；准备包如提供具名取证命令则直接使用，命令还会核数量。任何失败先保留questions.json、截图和错误原文，并停止后续问题；不删除状态、不重启模型或重试凑成功。

结束后在独立服务窗口Ctrl+C，等出现PS提示符。保留整个持久运行目录，不清理源资料、状态、SQLite和日志；仅此新SQLite可用于核对本次运行元数据，真实库不在范围。回传运行目录位置和页面观察即可，由维护者读取本地证据完成摘要语义／退出证据／A1–A9最终映射，不需发送认证、API令牌或真实数据库。

## 6. 产品验收与工程交付分开

本轮通过后，补最终验收记录和用户签收，才将REQ-012从待验收推进已验证。是否同步主项目、提交／推送、托管C2 Windows CI及合入main另按用户授权安排；目前均未执行。托管CI是之后针对交付提交的一次工程门，不要求现在推送，也不需要再跑本轮9问；main必需检查设置C4继续只登记。

本计划不改变默认预算为最优值的判断；日常调整依据真实缺失或代价，不把长期调优当首版验收必补。发现新修改／失败／明确缺口才追加相关检查，不因“还可以测”扩大分母。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-12 20:12:07 +08:00 | C2／两项体验独立批准 | df0ae79本地检查及检视中→R10／R11限定范围正式通过，整体仍待验收 | 形成稿§22及验证§10；非作者全量结论，相关问题均关闭 | 非作者批准，负责人审核归位 | 仅本地隔离及记录性文档后继；不新增测试、模型、主同步或远端操作 |
| 2026-12-12 19:23:17 +08:00 | C2-A9-01／修复复核归位 | 摘要待复核→663b98d本例通过，整体签收及交付待处理 | 形成稿§20、22离线、3真实语义及同一S2离线CAS；非作者正式批准 | 用户授权，Codex实现，非作者检视 | 无新增现场；真实新版8轮和测试Q8父流程未重跑，不冒称通过 |
| 2026-12-12 18:54:31 +08:00 | 0.2／本轮已执行交接 | 待执行计划→已留证，唯一A9内容缺口待修 | 形成稿§19、两张摘要截图和原始状态及独立回读 | 用户执行，负责人核对归位 | 下文原计划保留，禁止为补摘要语义重跑整条9问 |
| 2026-12-12 18:25:32 +08:00 | C2／稳定运行文件入口 | 易失桌面目录→官方独立文件及已审ff候选 | 形成稿§18、验证报告§7及完整静态入口 | 用户反馈，Codex修复，非作者通过 | 只修环境；原9问／11启动计划不变，未执行产品验收 |
| 2026-12-11 10:21:42 +08:00 | 0.1／一次隔离验收 | 分散缺口→9问／预期11启动及四检查点 | 形成稿§16、两项独立只读盘点及既有分层报告 | 用户要求有限收口，Codex整理 | 仅待执行指南；不新增功能／模型结果／主同步，通用多路仍暂停 |
