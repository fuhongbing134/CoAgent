# 可复现演示与离线检查

| 字段 | 内容 |
|---|---|
| 版本／状态 | 1.1／既定A1–A8技术范围已验证；真实托管Windows CI及产物核验通过 |
| 范围 | REQ-008 C1：1条合成故事、16个具名产品方法、1个Windows作业、2个工程案例 |
| 依据／当前结果 | [需求](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md)、[设计](../design/C1_REPRODUCIBLE_DEMO_CI_DESIGN.md)、[需求状态](../requirements/tracking/REQ-008.md) |

## 1. 入口及证据

| 目的 | 入口及前提 | 得到什么 |
|---|---|---|
| 免账号了解协作流程 | [静态构建器](../../tools/demo/build_demo.py)，Python标准库、新输出目录、Edge或Chrome | 可直接打开的自包含HTML；不需CLI、模型账号、工作台服务、端口或数据库 |
| 检查少量真实产品行为 | [固定检查入口](../../tools/ci/run_offline.py)，Windows、Python3.13.7、Node22.20.0、Windows PowerShell5.1 | 16个现有方法及单列的新契约／拒绝探针结果，另外构建演示 |
| 准备有限公开产物 | [白名单打包器](../../tools/ci/package_artifacts.py) | 只复制脱敏摘要及静态演示，不打包测试工作目录 |

仅构建或阅读演示不需要Node、PowerShell、pip或npm安装。固定检查入口使用真实SQLite事务及Windows Job受管进程，但输入是受控夹具，不调用真实模型；无需安装整个项目依赖清单。

演示是合成资料；两个案例描述既有工程修复；检查报告只证明它记录的源码、工具及清单。演示播放成功不等于产品测试通过，本地通过也不等于远端Actions已运行。当前既定技术范围已验证，已执行范围与限制以需求状态和验收记录为准；主项目未同步。

## 2. 准备独立源码和输出位置

进入包含本项文件的已审源码副本根目录。不要在日常工作台运行目录做复现；不用停止或重启日常工作台。验收应使用对应已审提交的干净副本；开发中的未提交改动会标为dirty，不能只凭HEAD声称受测内容完全相同。

`<BASE_PYTHON>`替换为已验证的Python3.13.7可执行文件绝对路径，`<OUTPUT_PARENT>`替换为已存在的输出父目录绝对路径。不要原样执行占位符。在同一个PowerShell窗口顺序执行；任一步报错就停止，保留原输出，不加`-Force`重试。

```powershell
$ErrorActionPreference = 'Stop'
$DemoPython = '<BASE_PYTHON>'
$OutputParent = (Resolve-Path -LiteralPath '<OUTPUT_PARENT>').Path
if (-not (Test-Path -LiteralPath $DemoPython -PathType Leaf)) { throw 'Python路径不正确。' }
& $DemoPython -B -c "import sys; assert sys.version_info[:3] == (3,13,7); print(sys.version)"
if ($LASTEXITCODE -ne 0) { throw 'Python版本不符合本检查组合。' }
$SourceRevision = (git rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0 -or $SourceRevision -notmatch '^[a-f0-9]{40}$') { throw '请在已审源码的仓库根目录执行。' }
git --no-optional-locks status --short
if ($LASTEXITCODE -ne 0) { throw '无法核对源码工作树。' }
$env:PYTHONIOENCODING = 'utf-8'
```

验收干净副本的Git状态不应显示源码改动。这里仅读取版本，不创建／切换分支，不提交、推送或修改main。

## 3. 只看静态演示

```powershell
$DemoOutput = Join-Path $OutputParent ('c1-demo-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\demo\build_demo.py --output $DemoOutput --source-revision $SourceRevision
if ($LASTEXITCODE -ne 0) { throw '演示构建失败，请停止。' }
$DemoPage = Join-Path $DemoOutput 'index.html'
if (-not (Test-Path -LiteralPath $DemoPage -PathType Leaf)) { throw '没有生成完整演示。' }
Invoke-Item -LiteralPath $DemoPage
```

用Edge或Chrome打开，页首应有“受控演示数据，不是实时模型执行”及源码版本。HTML内嵌数据，前后查看／筛选只更新浏览器内存；重复打开也不发送业务请求，无需HTTP服务。

故事按9个事件展示：三项计划→独立说明完成→原任务失败→负责人复核→明确关闭决定→未执行后继取消→唯一部分交付。`demo-dependent`始终依赖`demo-original`，独立成果不替它满足依赖，失败也不直接取消后继。事件顺序不是性能或真实并行测量。

页面不提供发送、停止真实任务或调用Agent的动作；资料中的HTML、URL和命令只作文字展示。它不是原PAGE的离线副本，不含真实会话。

## 4. 固定离线产品检查

确认Node22.20.0及Windows PowerShell5.1存在；`pwsh`7不能替代该前提。入口只运行设计冻结的16方法，不全量discover，不自动回退真实CLI。

```powershell
$OfflineOutput = Join-Path $OutputParent ('c1-check-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\ci\run_offline.py --output $OfflineOutput
if ($LASTEXITCODE -ne 0) { throw '固定检查未通过，请阅读摘要后停止。' }
Get-Content -LiteralPath (Join-Path $OfflineOutput 'summary.md') -Encoding UTF8
```

需要消除PATH歧义时，附加`--node '<NODE_EXE>' --powershell '<POWERSHELL_51_EXE>'`，都填已核实的可执行文件绝对路径。版本不符、缺工具、缺失／重复方法、skip、失败、超时、guard拒绝或退出未确认均不能算通过。不要放宽白名单或移除必选方法来求绿色结果。

报告分开阅读：

- 产品：16个ID逐项发现／执行，失败、错误和跳过为0。旧表兼容6个subTest另计，不是6次真实Agent调用。
- 新契约：演示、runner和产物边界单列，不加入16分母。
- 刻意拒绝探针：数据库逃逸、业务网络、意外进程和缺工具的预期拒绝，不是正常产品方法失败。
- 来源及收尾：源码SHA／dirty、实际工具／镜像、各阶段状态、退出确认。

每产品方法独立worker，导入测试前安装guard；SQLite、临时文件及受控子进程只使用新临时根，原生ManagedProcess也单独校验。超时只收尾本入口创建的Job，不按进程名称终止其他工作台。保证限于固定清单已知路径，不是运行任意恶意代码的系统级隔离。

正常公开输出为`summary.json`、`summary.md`及`demo/index.html`。失败阶段可能没有完整演示，摘要须如实保留失败；测试临时库、会话、凭据、环境全量、原始stdout均不属于公开产物。

## 5. 白名单产物和远端边界

```powershell
$ArtifactOutput = Join-Path $OutputParent ('c1-artifacts-' + [guid]::NewGuid().ToString('N'))
& $DemoPython -B .\tools\ci\package_artifacts.py --source $OfflineOutput --output $ArtifactOutput
if ($LASTEXITCODE -ne 0) { throw '产物检查拒绝；请停止，不要打包整个测试目录。' }
Get-Content -LiteralPath (Join-Path $ArtifactOutput 'artifact-manifest.json') -Encoding UTF8
```

打包器只接受固定文件名、无软链接／junction的目录和有限大小，生成每文件大小及SHA256；任一文件上限1MiB。额外数据库、伴随文件、日志或私人路径使打包失败。生成目录不是源码交付对象，不应手工复制进仓库提交。

[工作流](../../.github/workflows/offline-ci.yml)只有一个`windows-2025`作业，固定Python／Node版本和官方action完整SHA，`contents: read`且不保留checkout凭据；不注入模型密钥，不部署或自动合入，产物保留7天。准备工具与上传可能联网，“离线”限定为演示和产品检查不依赖真实模型、业务接口、账号及业务库。实际hosted镜像须记录，OS标签不代表镜像永远不变。

已发布代码`bbd5f31dbb325aa55a193e967524f6a7c9b17e23`在[开发分支run#2](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403)实际通过，A5及其他技术判据已由独立核验收口，见[验收记录](../verification/REQ-008_LOCAL_CHECKS.md)。首轮失败保留，main未合入。未来首跑可用明确分支push或普通PR；`workflow_dispatch`仍须工作流已存在默认分支，不能为首跑提前合main。后继只有文档的提交与已受测源码SHA应分别标明。

## 6. 两条路径及案例

```text
合成JSON → 标准库校验／安全嵌入 → 新index.html → 浏览器内存回看
固定16方法 → supervisor／owned Job → 导入前guard的worker → 脱敏摘要
摘要＋静态演示 → 白名单／大小／别名检查 → 有限公开产物
```

演示不导入web_chat、存储或worker。产品检查保留产品函数，只约束受控输入和外部边界；原运行层、PAGE及schema不因C1改动。Node小DOM夹具不是完整浏览器测试；16方法不覆盖完整Markdown／Mermaid或统一过程，不重跑旧R6/R7现场。

| 案例 | 判断及限制 |
|---|---|
| [旧会话表扩列](../code-examples/C1_LEGACY_SESSION_COLUMNS.md) | 显式写入列名，保留扩展数据与收尾事务；固定清单包含合成6子场景 |
| [HTTP断连](../code-examples/C1_HTTP_DISCONNECT.md) | 响应边界区分断连，保留一次派发；引用历史修复，专测不加入16方法 |

最小范围到此为止。C2／C3未启动，通用多路并行REQ-007继续暂缓，不作为本项必须补齐的内容。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 00:03:48 +08:00 | REQ-008／托管Windows CI收口 | 待检视／待验收→已验证（A1–A8技术范围） | 修复bbd5f31获非作者批准，run48585333403成功且产物独立核验；形成稿§15 | 用户明确授权修复推送，非作者核验，Codex归档 | 仅本地文档收口；远端代码bbd5f31，未合main、未动主项目或真实库，REQ-007暂停 |
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:39:02 +08:00 | 0.1／C1配套说明 | 无→实现配套文档，待检视 | 已审需求／设计1.0及形成稿§13；系统时钟换算 | 用户接受隔离下一步，Codex整理 | 仅使用材料与案例；执行和验收另见REQ-008，不表示远端CI通过 |
