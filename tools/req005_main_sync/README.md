# REQ-005 主项目安全同步指南（V2）

当前用途：V2工具2803530已获非作者固定复审，精确换行前态、实际原件备份及中断继续已验证；未变升级证据复用。用户已执行原V2步骤，部署记录首次核验完成。本指南保留原固定部署契约，不要求重复执行。先核对[验收记录](../../docs/verification/REQ-005_ACCEPTANCE.md)和[统一状态](../../docs/requirements/tracking/REQ-005.md)。形成及取舍见[形成记录](../../docs/drafts/EXECUTION_OCCUPANCY_RECOVERY.md)§19–§20。

本指南适用于原release/req004-routing-delivery@036到冻结FD的首次部署。Git提交／切分支或后继源码变化后，不再用旧清单对新树作全源核验或重复覆盖；本次公开Git修正只涉及开发工具／测试／文档，运行应用不变，无需重新部署。已经通过的三家模型及REQ-004现场无需重测。日常恢复无需重启工作台；本次第一次部署涉及schema4→5，必须先停工作台及使用同一数据库的MCP写入者。工具不自动结束进程、不删除锁、不改Git分支、不还原旧库、不自动启动服务。

| 文件 | 用途 |
|---|---|
| [req005_sync.py](req005_sync.py) | 自包含交付工具；构建、只读源码预检、源码同步、显式升级、核验 |

## 1. 解压到固定短目录

下载本次完整包及包外校验说明。包外说明给出ZIP和manifest的SHA-256；不要用包自己声称的摘要作为唯一依据。工具仅支持本机批准目标：用户目录下的`Documents\Codex\agent-lab\step1`，原Git分支`release/req004-routing-delivery`、HEAD `036154ff2e4236aa255ce8bba63b8f9709bc2160`。不匹配就停止，不为过预检切分支、reset或覆盖本地修改。

1. 在资源管理器检查最终目录应为`Documents\Codex\REQ005_MAIN_SYNC_V2`。
2. 目录中应直接包含`manifest.json`、`tooling`、`payload`，不能再嵌套一层同名目录。
3. 如果同名目录已存在，保留它和其中的`run`；先核对是否本次包，不解压覆盖旧操作记录。

推荐使用下面命令解压，避免多一层目录。先把ZIP摘要占位符替换为包外说明中的64位ZIP摘要；若已经按上述结构解压，跳过此段，直接继续入口检查。

```powershell
$ErrorActionPreference = 'Stop'
$ReqZip = Join-Path $env:USERPROFILE 'Downloads\REQ005_MAIN_SYNC_V2.zip'
$ReqZipSha = 'REPLACE_WITH_THE_64_CHARACTER_ZIP_SHA256_FROM_DELIVERY'
$ReqParent = Join-Path $env:USERPROFILE 'Documents\Codex'
$ReqPackage = Join-Path $ReqParent 'REQ005_MAIN_SYNC_V2'
if ($ReqZipSha -notmatch '^[a-f0-9]{64}$') { throw 'Copy the external ZIP SHA256 first.' }
if ((Get-FileHash -LiteralPath $ReqZip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ReqZipSha) { throw 'ZIP SHA256 mismatch.' }
if (Test-Path -LiteralPath $ReqPackage) { throw 'Keep the existing package; do not overwrite it.' }
Expand-Archive -LiteralPath $ReqZip -DestinationPath $ReqParent
if (-not (Test-Path -LiteralPath (Join-Path $ReqPackage 'manifest.json') -PathType Leaf)) { throw 'Archive layout is incorrect.' }
```

另开Windows PowerShell 5.1，逐行执行。后续各段均在这个操作窗口执行；任何红字或退出码非0都停止依赖步骤，保留完整输出。

```powershell
$ErrorActionPreference = 'Stop'
$ReqPy = 'E:\Python\python.exe'
$ReqPackage = Join-Path $env:USERPROFILE 'Documents\Codex\REQ005_MAIN_SYNC_V2'
$ReqMain = Join-Path $env:USERPROFILE 'Documents\Codex\agent-lab\step1'
$ReqTool = Join-Path $ReqPackage 'tooling\req005_sync.py'
$ReqManifest = Join-Path $ReqPackage 'manifest.json'
if (-not (Test-Path -LiteralPath $ReqPy -PathType Leaf)) { throw 'Python entry missing.' }
if (-not (Test-Path -LiteralPath $ReqTool -PathType Leaf)) { throw 'Package root or complete tooling is incorrect.' }
if (-not (Test-Path -LiteralPath $ReqManifest -PathType Leaf)) { throw 'manifest.json is missing.' }
if (-not (Test-Path -LiteralPath (Join-Path $ReqMain 'agent_bridge.db') -PathType Leaf)) { throw 'Existing main database is missing. Do not create a new one.' }
$ReqManifestSha = 'REPLACE_WITH_THE_64_CHARACTER_MANIFEST_SHA256_FROM_DELIVERY'
if ($ReqManifestSha -notmatch '^[a-f0-9]{64}$') { throw 'Copy the manifest SHA256 from the external delivery note first.' }
if ((Get-FileHash -LiteralPath $ReqManifest -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ReqManifestSha) { throw 'Manifest SHA256 mismatch.' }
$ReqInfo = Get-Content -LiteralPath $ReqManifest -Raw -Encoding UTF8 | ConvertFrom-Json
if ($ReqInfo.tool_sha256 -notmatch '^[a-f0-9]{64}$') { throw 'Manifest tool SHA256 is invalid.' }
if ((Get-FileHash -LiteralPath $ReqTool -Algorithm SHA256).Hash.ToLowerInvariant() -ne $ReqInfo.tool_sha256) { throw 'Tool SHA256 mismatch. Do not execute it.' }
& $ReqPy -I -X utf8 -B -c "import sys; print(sys.executable); print(sys.version)"
if ($LASTEXITCODE -ne 0) { throw 'Python check failed.' }
```

将`REPLACE_WITH...`整段替换为本次包外说明的64位manifest摘要。工具使用标准库和包内应用，不要求安装PyYAML；PyYAML只是前一隔离验收工具的依赖。无需修改执行策略或永久环境变量。

在首次执行工具前，上面必须先用包外摘要核manifest，再用已核manifest的tool_sha256核脚本；脚本运行后的自检不能代替这个前置校验。也可在解压前检查下载ZIP：

```powershell
$ReqZip = Join-Path $env:USERPROFILE 'Downloads\REQ005_MAIN_SYNC_V2.zip'
Get-FileHash -LiteralPath $ReqZip -Algorithm SHA256
```

结果须与包外ZIP摘要相同；实际下载文件名若带编号，只修改`$ReqZip`，不修改工具固定包根或目标。

## 2. 只读源码预检

此步只检查Git、文件和包摘要，不打开真实数据库，不同步文件，也不启动后端。Git基线文本在Windows工作树可能采用LF或CRLF，V2仅接纳从批准基线派生的两种精确全文件字节摘要；不忽略内容、编码或空白变化。此前8份已同步文档仍按原批准raw摘要唯一核对。

```powershell
& $ReqPy -I -X utf8 -B $ReqTool preflight --package $ReqPackage --manifest-sha256 $ReqManifestSha
if ($LASTEXITCODE -ne 0) { throw 'Preflight failed. Stop and retain the output.' }
```

应看到`status=source_preflight_passed`、`database_opened=false`、`target_files_changed=false`。它识别此前已经同步的8份文档，包含尚未跟踪的新主题文档，按批准后的内容摘要核对；不把这些文档当作不存在，也不覆盖不同的本地修改。包、上下文、目标文件、链接、分支或版本不匹配都会拒绝。

## 3. 停止实际写入者

1. 在运行8765主服务的原窗口按一次Ctrl+C，等回到`PS ...>`提示符；原本已停止则不重复启动。
2. 停止已连接本项目同一`agent_bridge.db`的MCP／CLI会话，或在相应客户端断开这项连接。不要仅关闭浏览器标签就当服务已停止。
3. 保存正在编辑的项目文件，暂停外部编辑器、同步或自动任务对目标源码的修改。
4. 不要求重启Windows，不按进程名称批量结束Python、Codex、Grok或DeepSeek。不能确认某个写入者是否停止时，先停止部署，保留现状。

`--writers-stopped`表示你已完成上述停止，不是工具替你结束所有写入者。工具另取原服务锁，锁忙就拒绝；不能删除锁文件绕过。旧unknown业务行本来就是本功能要保留的历史，不要求先清理这些记录。

## 4. 同步源码并保留原件

```powershell
& $ReqPy -I -X utf8 -B $ReqTool sync --package $ReqPackage --manifest-sha256 $ReqManifestSha --writers-stopped
if ($LASTEXITCODE -ne 0) { throw 'Source sync stopped. Keep the package and run directory; do not start the workbench.' }
```

应看到`status=source_synced`、`database_opened=false`和源码备份目录。工具首次接纳后先在journal冻结实际原字节摘要，随后完整备份所有要替换的原源码到包内`run\source-before`，再逐文件原子替换并记录`run\journal.json`。不改Git HEAD，不提交或推送，不同步数据库、认证或运行记录。

整个文件集合不是一次操作系统原子事务。若中断，保留同一包和journal，修明具体冲突后可再次执行本步向前完成；不会重新用已经替换后的文件覆盖原备份，也不能在LF／CRLF两个前态之间重新选取来覆盖第一次原件。不要删`run`、重新解压覆盖、git reset、自动还原旧源码或进入下一步。源码同步完而数据库未升级前，不能启动工作台。

## 5. 单独显式升级现有数据库

保持所有写入者停止。只有这一步会调用正式数据库升级入口；它只接受既有v4或有效v5，不能把主库当新库重建。

```powershell
& $ReqPy -I -X utf8 -B $ReqTool migrate --package $ReqPackage --manifest-sha256 $ReqManifestSha --writers-stopped --allow-legacy-upgrade
if ($LASTEXITCODE -ne 0) { throw 'Migration stopped. Keep all outputs and backups; do not start or restore an old database.' }
```

应看到`status=migration_committed`、`schema=5`、`database_restored=false`。从v4正常升级时，`database_backup`指向主库旁由正式入口生成的`.pre-v5-....backup`；保留它及包内journal。已经为v5时不再制造一次升级。若提交后中断导致journal未记到备份路径，后续可能显示null，不能据此断言未备份，也不要用旧库覆盖当前v5。

正式入口在迁移前备份，以事务处理DDL、数据和版本；迁移失败时事务回滚。WAL设置发生在事务前，因此不承诺失败后数据库文件字节完全不变。工具不恢复数据库，不回滚已经发生的业务文件修改，不清旧unknown占用。备份供必要时另行分析，不是让用户直接覆盖线上新数据。

## 6. 首次启动前完成一次集成核验

```powershell
& $ReqPy -I -X utf8 -B $ReqTool verify --package $ReqPackage --manifest-sha256 $ReqManifestSha --writers-stopped
if ($LASTEXITCODE -ne 0) { throw 'Verification failed. Keep the workbench stopped and retain the outputs.' }
```

应看到`status=verified`、`schema=5`，第一次`first_data_preservation=proved_now`。它核对源码、数据库身份、schema／必要结构及integrity_check，并比较升级前既有表／既有列的内容摘要；不打印业务正文。原数据保留证据写入`run\first-verification.json`，不可覆盖。

只有Git基线／分支及源码摘要仍符合原包时，以后正常使用后再执行核验，返回`first_data_preservation=reused`，复用首次数据保留证明并查当前结构／源码，不把正常新增或修改业务行误判为升级损坏。本次只需在首次启动前核验一次，三家模型和REQ-004现场不重跑。

## 7. 启动主工作台，启用本功能

另开一个PowerShell服务窗口，执行下列命令，并保持窗口运行。原有A4等待时长等设置按你的现有使用习惯保留；它与后端执行超时是两项设置。

```powershell
$ErrorActionPreference = 'Stop'
$ReqMain = Join-Path $env:USERPROFILE 'Documents\Codex\agent-lab\step1'
$ReqPy = 'E:\Python\python.exe'
Set-Location -LiteralPath $ReqMain
$env:AGENT_BRIDGE_DB = Join-Path $ReqMain 'agent_bridge.db'
$env:AGENT_EXECUTION_RECOVERY = '1'
& $ReqPy -u -B (Join-Path $ReqMain 'web_chat.py') --port 8765
```

不要在启动命令加`--allow-legacy-upgrade`，显式升级已在第5步完成。打开`http://127.0.0.1:8765`，只查看页面、已有对话和启动输出即可，不发测试任务。

之后日常遇到唯一可识别的脱管旧占用，新的明确请求自动关闭旧管理权并继续，页面保留失败和“退出未确认，可能仍有文件或外部操作”。正常活动任务仍受保护。不要将管理关闭理解成所有旧进程及远端操作已停止，也不需要再点独立风险确认。若需检查半成品，另发一个明确的新任务。

## 8. 失败、暂停和禁用

- 任一步非0：停止依赖步骤，保留包、journal、源码原件和数据库备份，回传该步完整输出；不要清库、清锁或在旧库上反复升级。
- 升级已提交v5后不能换回只支持v4的旧应用；本工具不提供Rollback。中断默认沿同一批准包向前完成。
- 需要暂停新恢复入口时，在下次正常重启服务前把该服务窗口的`AGENT_EXECUTION_RECOVERY`设为`0`；这只停新的自动处置，不复活已关闭旧任务，不移除写回隔离或fresh护栏，不回退schema。
- 重新打开PowerShell后临时变量不会保留；恢复操作时按第1步重新设变量及相同外部摘要，不删除既有包和`run`。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-07 00:07:09 +08:00 | REQ-005／主部署及Git交付 | 隔离验收时点→主源码46文件及部署记录首次核验归位，准备公开Git分支 | [验收记录](../../docs/verification/REQ-005_ACCEPTANCE.md)§8、形成稿§22.1及用户新授权 | 根只读摘要／阶段核对；用户报告成功 | 不新开真实DB、不重跑模型；旧包不覆盖新发布树，main不合入 |
| 2026-12-06 23:35:37 +08:00 | A8／V2换行交付收口 | V1只读预检拒绝→V2／280固定批准，隔离已验证／未部署 | [验收记录](../../docs/verification/REQ-005_ACCEPTANCE.md)§7、形成稿§21.1及新2项／独立1项EOL证据 | 唯一作者修正，非作者批准；根归位 | 保留旧V1与实际raw原件，不改Main／Git设置／真实库，不重跑模型 |
| 2026-12-06 23:15:34 +08:00 | REQ-005／隔离技术收口 | A7已过／A8待审→A1–A8隔离证据齐、未部署 | [验收记录](../../docs/verification/REQ-005_ACCEPTANCE.md)、形成稿§20.4、580固定非作者批准 | 根实测及交付核对；非作者审阅 | 生产操作另授权，已过现场及模型不重跑；首次主库影响未知保留 |
| 2026-12-06 23:01:35 +08:00 | 0.1／安全交付操作稿 | 无→固定短包根、自包含CLI、预检／备份／显式升级／核验／启动逐步命令 | 形成稿§19–§20、冻结CLI及已过A1–A7；本次记录时间 | 根编写，非作者后继复核 | 未执行生产同步或真实迁移，不要求重复现场 |
