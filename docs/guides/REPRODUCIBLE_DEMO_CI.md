# 可复现演示与离线检查：使用指南

| 字段 | 内容 |
|---|---|
| 版本／状态 | 1.2／既定A1–A8技术范围已验证；本版补充使用与正常判据，未改变已测实现 |
| 范围 | REQ-008 C1：1条合成故事、16个具名产品方法、1个Windows作业、2个工程案例 |
| 依据／结果 | [需求](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md)、[设计](../design/C1_REPRODUCIBLE_DEMO_CI_DESIGN.md)、[需求状态](../requirements/tracking/REQ-008.md)、[验收记录](../verification/REQ-008_LOCAL_CHECKS.md) |

## 1. 这项功能做什么，先选哪条路径

本项提供一个免模型账号的协作故事，以及一套固定的开发检查入口。使用者可以了解“保留独立成果、原任务失败、明确关闭后继、部分交付”的流程；维护者可以用同一清单核对一组真实产品行为。它不是工作台聊天界面里的新按钮，也不要求把日常工作台停下来。

| 想做的事 | 阅读和执行顺序 | 需要什么 | 正常结果 |
|---|---|---|---|
| 只了解协作流程 | 第2章准备→第3章 | Git源码副本、Python3.13.7、Edge或Chrome | 生成并直接打开自包含HTML，9个模拟事件可查看 |
| 在本机检查固定产品行为 | 第2章→第4章；需要交付产物再看第5章 | Windows、Python3.13.7、Node22.20.0、Windows PowerShell5.1 | 16产品方法、18新契约方法、10预期拒绝探针分别通过，并生成报告和演示 |
| 查看已经完成的托管检查 | 直接第6章 | 浏览器、对应GitHub运行记录 | 代码提交、Windows作业、摘要、退出证据和有限产物相互一致，无需再次运行 |

仅看演示不需要Node、PowerShell、模型CLI、账号、pip／npm安装、工作台服务、端口或数据库。固定检查也无需安装整个项目依赖清单，不调用真实模型；SQLite事务和Windows Job受管进程使用受控夹具及新临时目录。

“离线”限定为演示和固定产品检查不依赖真实模型、业务接口、账号或业务数据库。取得源码、准备工具和上传产物可能联网；这里没有承诺整机断网或任意恶意代码的系统级隔离。

演示播放正常、本地检查通过、特定提交的托管CI通过是三种分别判断的结果。本项既定技术范围已验证，源码已在隔离开发分支公开；仓库合入及本地同步结果单列在REQ-008与对应PR，本版指南不要求使用者重复已通过的验收。

## 2. 准备独立源码和输出位置

以下命令适用于Windows PowerShell5.1。把所有`<...>`占位符替换后再执行；在同一窗口按所选路径顺序执行。任一步报错就停止，保留输出；不要整段忽略错误继续，不加`-Force`覆盖旧目录。

### 2.1 选择源码副本

已有包含本项工具的独立源码副本时，先进入其仓库根目录，再执行第2.2节。不要把日常工作台运行目录切到另一个版本。若main或旧源码副本尚无这套工具，请使用下方已验证提交；脚本不存在时不能靠启动工作台解决。

需要取得可复现副本时，下面会在指定的已有父目录中新建唯一目录，并只在该副本检出已通过托管CI的完整提交。`<SOURCE_PARENT>`填已有、可写的绝对目录；新子目录不要提前创建。取得源码需要网络和Git，不需要模型登录。

```powershell
$ErrorActionPreference = 'Stop'
$VerifiedRevision = 'bbd5f31dbb325aa55a193e967524f6a7c9b17e23'
$SourceParent = (Resolve-Path -LiteralPath '<SOURCE_PARENT>').Path
if (-not (Test-Path -LiteralPath $SourceParent -PathType Container)) { throw '源码父目录不是目录。' }
$SourceCopy = Join-Path $SourceParent ('coagent-c1-' + [guid]::NewGuid().ToString('N'))
if (Test-Path -LiteralPath $SourceCopy) { throw '请保留已有目录，改用新目录。' }
git clone --no-checkout --single-branch --branch feat/reproducible-demo-ci-isolated https://github.com/fuhongbing134/CoAgent.git $SourceCopy
if ($LASTEXITCODE -ne 0) { throw '取得独立源码失败，请停止。' }
git -C $SourceCopy checkout --detach $VerifiedRevision
if ($LASTEXITCODE -ne 0) { throw '无法检出已验证提交，请停止。' }
Set-Location -LiteralPath $SourceCopy
```

这是只用于复现的独立检出，不切换原项目分支。上述固定代码提交附带的旧版指南与本版说明可能不同；已验证的源码身份仍以完整SHA为准。

### 2.2 共同准备

`<BASE_PYTHON>`填Python3.13.7可执行文件的绝对路径；`<OUTPUT_PARENT>`填已有的独立输出父目录，不能在源码目录内部。只准备父目录，后续`c1-demo-*`、`c1-check-*`、`c1-artifacts-*`子目录由工具新建。

```powershell
$ErrorActionPreference = 'Stop'
$DemoPython = '<BASE_PYTHON>'
$OutputParent = (Resolve-Path -LiteralPath '<OUTPUT_PARENT>').Path
if (-not (Test-Path -LiteralPath $DemoPython -PathType Leaf)) { throw 'Python路径不正确。' }
if (-not (Test-Path -LiteralPath $OutputParent -PathType Container)) { throw '输出父目录不是目录。' }
& $DemoPython -B -c "import sys; assert sys.version_info[:3] == (3,13,7); print(sys.version)"
if ($LASTEXITCODE -ne 0) { throw 'Python版本不符合本检查组合。' }
$GitRoot = git rev-parse --show-toplevel
if ($LASTEXITCODE -ne 0) { throw '当前目录不是Git源码副本。' }
$RepoRoot = (Resolve-Path -LiteralPath $GitRoot).Path
if ((Get-Location).Path -ne $RepoRoot) { throw '请先进入独立源码副本的仓库根目录。' }
if ($OutputParent -eq $RepoRoot -or $OutputParent.StartsWith($RepoRoot + [IO.Path]::DirectorySeparatorChar, [StringComparison]::OrdinalIgnoreCase)) { throw '请将输出父目录放在源码目录之外。' }
foreach ($Entry in @('tools/demo/build_demo.py', 'tools/ci/run_offline.py', 'tools/ci/package_artifacts.py')) {
    if (-not (Test-Path -LiteralPath $Entry -PathType Leaf)) { throw ('本副本缺少入口：' + $Entry) }
}
$GitRevision = git rev-parse HEAD
if ($LASTEXITCODE -ne 0) { throw '无法读取源码提交。' }
$SourceRevision = $GitRevision.Trim()
if ($SourceRevision -notmatch '^[a-f0-9]{40}$') { throw '源码提交标识不完整。' }
$DirtyLines = @(git --no-optional-locks status --porcelain)
if ($LASTEXITCODE -ne 0) { throw '无法读取源码状态。' }
if ($DirtyLines.Count -ne 0) { $DirtyLines; throw '复现副本存在未提交改动；请保留，另取干净副本。' }
$env:PYTHONIOENCODING = 'utf-8'
Write-Output ('本次源码：' + $SourceRevision)
```

不要手填一个旧SHA来替代真实HEAD。演示页的SHA来自传入参数，并非页面自行证明源码无改动；检查报告还会记录`dirty`和有效文件字节摘要。不要用reset／自动stash清理日常工作目录来取得“干净”状态。

## 3. 只看静态演示

### 3.1 构建和打开

```powershell
$DemoOutput = Join-Path $OutputParent ('c1-demo-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\demo\build_demo.py --output $DemoOutput --source-revision $SourceRevision
if ($LASTEXITCODE -ne 0) { throw '演示构建失败，请停止。' }
$DemoPage = Join-Path $DemoOutput 'index.html'
if (-not (Test-Path -LiteralPath $DemoPage -PathType Leaf)) { throw '没有生成完整演示。' }
Invoke-Item -LiteralPath $DemoPage
```

成功时终端显示`Synthetic demo built: ...index.html`。用Edge或Chrome打开生成的`index.html`，不是模板或`story.json`。页首应显示“受控演示数据，不是实时模型执行”以及本次源码版本。文件内嵌数据，不需要架HTTP服务。

### 3.2 如何确认演示正常

在“全部事件”下，点击时间线或“下一事件”逐项查看。下表使用原始记录的状态值；界面对应显示待执行、进行中、已完成、失败、已取消／未执行。三项任务的正常状态如下：

| 事件 | `demo-note`独立说明 | `demo-original`原任务 | `demo-dependent`后继 | 重点观察 |
|---|---|---|---|---|
| E1计划 | pending | pending | pending | 仅后继依赖原任务，未发起真实调用 |
| E2独立说明开始 | running | pending | pending | 独立任务可以单独开展 |
| E3独立说明完成 | completed | pending | pending | 保留“独立工程说明已整理” |
| E4原任务开始 | completed | running | pending | 后继不能提前执行 |
| E5原任务失败 | completed | failed | pending | 失败原因保留；失败没有自动取消后继 |
| E6负责人复核 | completed | failed | pending | 独立成果不替代原任务成功，恢复仍开放 |
| E7明确关闭后取消 | completed | failed | cancelled | 先有关闭决定，再取消未执行的后继 |
| E8汇总 | completed | failed | cancelled | 完成、失败、未执行且取消分别说明 |
| E9唯一最终交付 | completed | failed | cancelled | 只有一次部分交付，没有把取消写成成功 |

还可核对这些界面行为：

- 第一事件的“上一事件”、最后事件的“下一事件”不可继续越界；点击时间线可以回看。
- “查看范围”可筛选任务，仍保留全局计划／复核／汇总等事件；筛选只改变可见范围和当前选择，不改写任务结果。切回“全部事件”应恢复9事件。
- 展开“查看本事件的模拟记录”能看到对应事件原始数据。后继的依赖仍是`demo-original`，不会改接独立说明。
- 操作只更新浏览器内存，重新打开回到初始展示；不创建真实会话，不发送业务请求。需要排查时可看浏览器Console及该页Network：不应有脚本异常、模型请求或工作台API请求。本地HTML载入本身不算业务外联。

事件序号表示因果顺序，不是实际时间或并行性能。页面不提供发送、停止真实任务等动作；记录内的HTML、URL和命令只作文字展示。演示正常不能代替第4章产品检查。

## 4. 固定离线产品检查

### 4.1 工具核对和执行

本节额外需要Node22.20.0和Windows PowerShell5.1；`pwsh`7不能替代。`<NODE_EXE>`填Node可执行文件绝对路径；标准系统位置的Windows PowerShell由命令取得。版本不符或缺工具应停止，不回退真实CLI。

```powershell
$NodeExe = '<NODE_EXE>'
$WindowsPowerShell = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
if (-not (Test-Path -LiteralPath $NodeExe -PathType Leaf)) { throw 'Node路径不正确。' }
if (-not (Test-Path -LiteralPath $WindowsPowerShell -PathType Leaf)) { throw 'Windows PowerShell5.1缺失。' }
$NodeVersion = & $NodeExe --version
if ($LASTEXITCODE -ne 0 -or $NodeVersion -ne 'v22.20.0') { throw '需要Node22.20.0。' }
& $WindowsPowerShell -NoProfile -NonInteractive -Command 'if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) { exit 1 }; $PSVersionTable.PSVersion.ToString()'
if ($LASTEXITCODE -ne 0) { throw '需要Windows PowerShell5.1。' }
$OfflineOutput = Join-Path $OutputParent ('c1-check-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\ci\run_offline.py --output $OfflineOutput --node $NodeExe --powershell $WindowsPowerShell
$OfflineExitCode = $LASTEXITCODE
if ($OfflineExitCode -ne 0) { throw ('固定检查未通过，退出码：' + $OfflineExitCode + '。按第4.3节读取已有输出后停止。') }
Get-Content -LiteralPath (Join-Path $OfflineOutput 'summary.md') -Encoding UTF8
```

成功退出码为0，终端显示`C1 checks: passed`，正常输出为`summary.json`、`summary.md`、`demo/index.html`。失败不能当通过：退出码1表示准备或检查失败，2表示输出目录等入口被拒绝；有效输出目录下的失败报告应保留，部分失败阶段没有演示文件。

入口只运行[固定16个方法](../../tools/ci/manifest.py)，不全量discover。各产品方法使用独立worker，导入测试前装入guard；SQLite、临时文件及受控子进程使用新临时根。超时只收尾本入口创建的Job，不按进程名称终止其他工作台。它不改变原产品代码、运行层、PAGE或schema。

### 4.2 读取报告及正常判据

以下只读报告，不再次执行检查。在第4.1节成功后执行；对下载的产物或另一个窗口，请先把`$OfflineOutput`设为相应报告所在目录。

```powershell
$ReportPath = Join-Path $OfflineOutput 'summary.json'
$Report = Get-Content -LiteralPath $ReportPath -Encoding UTF8 -Raw | ConvertFrom-Json
$Report | Select-Object schema_version, status, duration_seconds
$Report.source | Select-Object revision, dirty, effective_sources_sha256
$Report.environment | Format-List
$Report.phases | Format-List
$Report.products | Select-Object status, discovered, executed, failures, errors, skipped, missing, duplicates
$Report.contracts | Select-Object status, discovered, executed, failures, errors, skipped, missing, duplicates
$Report.products.methods | Select-Object name, status
$Report.guards.probes | Select-Object name, status, rejected
$Report.supervision | Format-List
$LegacyMethod = @($Report.products.methods | Where-Object { $_.name -like '*test_legacy_extension_column_preserved_on_first_binding_and_resume' })
$LegacyMethod.subtests | Format-List
```

必须结合下表判正常，不能只看某一行“passed”：

| 报告位置 | 本版本的正常值／含义 |
|---|---|
| 根`status`及退出码 | `passed`并且进程退出码0 |
| `source` | revision与实际本次HEAD相符；干净复现时dirty=false；有效源码摘要存在 |
| `environment` | Windows及实际工具／镜像均已记；Python3.13.7、Node22.20.0、Windows PowerShell5.1。local环境不冒称托管镜像 |
| `manifest`及`products` | 期望16、发现16、执行16；每个具名方法passed；failures／errors／skipped／missing／duplicates全0 |
| 旧表兼容方法 | 单独列出6个成功subTest，覆盖3种适配器的首次／已有绑定；使用合成库，不是6次真实Agent请求 |
| `contracts` | 18方法发现并执行、35个subTest；各方法passed，异常计数全0；与16产品方法分别计数 |
| `guards` | status=passed，10个探针各自passed且rejected=true；表示预期越界被拒绝，不是产品出现10次失败 |
| `phases` | preparation／guards／products／contracts／demo均passed |
| `supervision` | all_exits_confirmed=true；逐worker退出证据confirmed，不能把“请求停止”当退出确认 |
| 公开文件 | 两份摘要可读且内容相符，正常演示存在；没有业务数据库、会话、凭据或原始stdout |

16产品方法内部还有单列子场景，不能把它们、新契约和拒绝探针加总宣传成更多产品方法或模型调用次数。受控的非零退出、缺工具等负例预期被捕获；整体是否成功以方法状态、异常计数、阶段及退出证据为准。失败、skip、缺失／重复方法、超时、意外guard拒绝或退出未确认均不能验收为通过。

有效摘要按原始文件字节计算，不同Git换行策略可能改变字节摘要；有差异需逐文件核对，不能仅凭HEAD就声称受测字节完全相同，也不要手工把报告哈希改成既有托管值。

### 4.3 失败后如何读取，不要盲目重跑

第4.1节非零会停止后续命令。原窗口已经保留`$OfflineOutput`，直接执行下面第二段只读命令。仅当换了窗口时，先把`<EXISTING_CHECK_OUTPUT>`替换为那次实际输出目录，并执行这一段恢复变量：

```powershell
$OfflineOutput = '<EXISTING_CHECK_OUTPUT>'
```

然后读取已存在的摘要；本段不启动任何检查：

```powershell
$ExistingSummary = Join-Path $OfflineOutput 'summary.md'
if (Test-Path -LiteralPath $ExistingSummary -PathType Leaf) {
    Get-Content -LiteralPath $ExistingSummary -Encoding UTF8
} else {
    Write-Output '没有摘要：先保留并检查原终端的路径或准备阶段错误。'
}
```

存在`summary.json`时再按第4.2节读取，定位失败阶段和具名方法的status／reason／reason_types／supervision。保留原报告；不通过放宽白名单、移除方法、提高原测试超时或重复启动工作台来求绿色。

## 5. 准备有限产物

需要把检查结果交给他人时，在已有报告目录基础上执行；不需要分享时可跳过。本节不重新运行产品检查。

```powershell
$ArtifactOutput = Join-Path $OutputParent ('c1-artifacts-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\ci\package_artifacts.py --source $OfflineOutput --output $ArtifactOutput
if ($LASTEXITCODE -ne 0) { throw '产物检查拒绝；请停止，不要打包整个测试目录。' }
Get-Content -LiteralPath (Join-Path $ArtifactOutput 'artifact-manifest.json') -Encoding UTF8
```

正常成功输出`Packaged 3 public files; no test workspace included.`。这表示复制3份文件，另生成1份manifest，最终共4文件：

```text
artifact-manifest.json
summary.json
summary.md
demo/index.html
```

打包器只接受固定文件名、有限大小及无软链接／junction的目录，单文件上限1MiB。额外数据库、伴随文件、日志、私人绝对路径或私钥标记会被拒绝；输出目录不得与输入目录重叠。失败报告允许缺少演示，因此“打包成功／上传成功”并不等于测试通过，应先看摘要status。生成目录不应复制进源码仓库提交。

需要核对复制或下载后的内容时，先将`<ARTIFACT_DIRECTORY>`替换为manifest所在的已解压目录，再只读检查每份公开文件的大小和SHA256：

```powershell
$ArtifactDirectory = (Resolve-Path -LiteralPath '<ARTIFACT_DIRECTORY>').Path
$ArtifactManifest = Get-Content -LiteralPath (Join-Path $ArtifactDirectory 'artifact-manifest.json') -Encoding UTF8 -Raw | ConvertFrom-Json
foreach ($FileEntry in $ArtifactManifest.files.PSObject.Properties) {
    $ArtifactFile = Join-Path $ArtifactDirectory $FileEntry.Name
    if (-not (Test-Path -LiteralPath $ArtifactFile -PathType Leaf)) { throw ('缺少文件：' + $FileEntry.Name) }
    $ActualBytes = (Get-Item -LiteralPath $ArtifactFile).Length
    $ActualSha = (Get-FileHash -LiteralPath $ArtifactFile -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($ActualBytes -ne $FileEntry.Value.bytes -or $ActualSha -ne $FileEntry.Value.sha256) { throw ('文件核对失败：' + $FileEntry.Name) }
    Write-Output ('一致：' + $FileEntry.Name)
}
```

该段只核对清单所列文件的一致性，不替代产物打包器的白名单／隐私检查，也不提供来源签名。对陌生来源的产物，应先按固定四文件范围检查，不直接信任任意manifest。

## 6. 查看既有Windows CI，如何确认远端正常

已通过的源码完整SHA是`bbd5f31dbb325aa55a193e967524f6a7c9b17e23`，对应[开发分支run#2及步骤](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403)。不必为了阅读本指南重新触发CI。

1. 打开该记录，核对提交SHA和分支`feat/reproducible-demo-ci-isolated`，不是仅按最近一条绿色记录判断自己的新代码。
2. 展开唯一的`offline-windows`作业。准备、固定检查、打包、上传、收尾步骤应成功；整体结论应为success。失败时打包／上传仍可能成功，首轮失败记录已保留。
3. 读取该次`summary.json`／`summary.md`，按第4.2节核对16／18／10、旧表6子场景、阶段和退出证据。run#2实际Windows为10.0.26100，ImageOS为`win25-vs2026`、镜像`20261129.326.1`；工具版本见报告。
4. 在运行页Artifacts中取得该提交对应的[有限产物](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403/artifacts/16424245803)，解压到新目录。正常仅有第5章的4文件；核对manifest大小／SHA256。下载时可能需要GitHub登录，但不需要模型账号。
5. 若产物已超过7天保留期，读取[自足验收记录](../verification/REQ-008_LOCAL_CHECKS.md)，其中保存该次代码、环境、结果及产物哈希；要亲自复现可选择第2–5章，不能把新的本地报告说成旧托管运行。

[工作流](../../.github/workflows/offline-ci.yml)只有一个`windows-2025`作业，固定Python／Node版本和官方action完整SHA，`contents: read`且不保留checkout凭据；无模型密钥、部署或自动合入。OS标签不是永久固定镜像，因此每次都记录实际镜像。新提交需要自己的CI结果，旧run#2只证明当时该提交和环境。

后续已获授权的代码交付可由工作流指定分支的push或面向main的普通PR触发；`workflow_dispatch`要求工作流已存在默认分支，不能为了出现手动按钮提前合main。只有文档的后继提交须与受测源码分别标明，不因这次说明书整理再跑已通过的产品检查。远端发送或合入另按交付授权处理。

## 7. 常见问题

| 现象 | 先看什么、如何处理 |
|---|---|
| 找不到工具或“不是仓库” | 确认在包含C1工具的独立源码根目录；main可能尚无本项，按第2.1节取固定副本，不启动业务服务补救 |
| Python／Node／PowerShell不符或缺失 | 用绝对可执行路径核对固定版本；`pwsh`7不替代Windows PowerShell5.1；不要放宽检查或使用真实CLI回退 |
| 输出已存在、相对路径、软链接／junction被拒绝 | 只预建真实父目录，用新的唯一子目录；保留原结果，不覆盖、不删除旧输出求通过 |
| 演示页面空白或脚本报错 | 打开生成的index.html，核Console及文件是否完整；不要关闭CSP、改模板安全策略或额外架服务绕过 |
| 筛选后事件数量变化 | 这是可见范围变化；切回“全部事件”应恢复9事件，状态按事件回放，不是取消真实任务 |
| 报告dirty=true | 源码存在未提交改动；保留原工作，另取对应提交的干净副本，不把HEAD当全部受测内容 |
| 非零退出后没看到摘要 | 原命令已停止；按第4.3节单独读取那次输出；若无summary，保留原终端的入口／准备错误 |
| 某方法超时、skip、缺失或退出unknown | 读取具体方法和supervision；该次未通过，保留失败报告，先定位原因，不无限重跑或提高原产品超时 |
| 探针rejected=true或夹具含非零退出 | 看其预期和方法最终状态；10探针成功拒绝才正常，不能等同真实模型故障 |
| 打包出现unexpected／size_limit／private_material | 检查第5章允许文件、大小、私人路径；不要将整个工作区、数据库或原始日志塞入产物 |
| 本地通过但GitHub没有新运行 | 核对实际是否已有获授权的push／PR、分支触发条件及对应SHA；本地命令不创建托管记录，不为排查制造空提交反复触发 |
| Artifacts过期 | 7天保留是既定行为；使用自足验收记录和固定源码复现，过期不等于原CI失败 |

## 8. 实现边界与工程案例

```text
合成JSON → 标准库校验／安全嵌入 → 新index.html → 浏览器内存回看
固定16方法 → supervisor／owned Job → 导入前guard的worker → 脱敏摘要
摘要＋静态演示 → 白名单／大小／别名检查 → 有限公开产物
```

演示不导入web_chat、存储或worker，不含真实会话。产品检查保留产品函数，只约束受控输入和外部边界。Node小DOM夹具不是完整浏览器测试；16方法不覆盖完整Markdown／Mermaid或统一过程，不重跑旧R6/R7现场。源码和规范依据以关联需求／设计为准。

| 案例 | 判断及限制 |
|---|---|
| [旧会话表扩列](../code-examples/C1_LEGACY_SESSION_COLUMNS.md) | 显式写入列名，保留扩展数据与收尾事务；固定清单包含合成6子场景 |
| [HTTP断连](../code-examples/C1_HTTP_DISCONNECT.md) | 响应边界区分断连，保留一次派发；引用历史修复，专测不加入16方法 |

最小范围到此为止。C2／C3未启动，通用多路并行REQ-007继续暂缓，不作为本项必须补齐的内容。使用本指南不需要修改日常项目、真实数据库或运行中的工作台。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 00:34:06 +08:00 | C1交付说明 | 技术已验证、指南本地→明确授权本地同步、推送与PR合main，准备中 | 用户本轮原文；§17、远端及主项目只读核对 | 用户授权，Codex执行，非作者核对 | 仅C1已审集合；真实库／原服务不动，C2C3未选、REQ-007暂停 |
| 2026-12-11 00:18:57 +08:00 | 1.2／C1使用指南 | 核心命令及边界→功能分路、完整步骤、正常判据与排错 | 用户本轮要求及形成稿§16；逐项对照既有CLI／故事／报告 | 用户提出，Codex整理 | 仅本地说明与导航；复用既有验收，不重跑CI、不推送或合main |
| 2026-12-11 00:03:48 +08:00 | REQ-008／托管Windows CI收口 | 待检视／待验收→已验证（A1–A8技术范围） | 修复bbd5f31获非作者批准，run48585333403成功且产物独立核验；形成稿§15 | 用户明确授权修复推送，非作者核验，Codex归档 | 仅本地文档收口；远端代码bbd5f31，未合main、未动主项目或真实库，REQ-007暂停 |
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:39:02 +08:00 | 0.1／C1配套说明 | 无→实现配套文档，待检视 | 已审需求／设计1.0及形成稿§13；系统时钟换算 | 用户接受隔离下一步，Codex整理 | 仅使用材料与案例；执行和验收另见REQ-008，不表示远端CI通过 |
