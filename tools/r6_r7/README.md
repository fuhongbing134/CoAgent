# R6/R7 隔离交付工具

> 本目录保留固定交付包的安全工具实现。下列步骤属于该包的历史操作流程，只有具备相符的 `source/`、`manifest.json` 及完整包布局时才适用；精简后的 Git 源码目录不是该交付包。已有 R6/R7 现场验收不因仓库整理而重跑。当前维护及交付范围见 [../../docs/guides/REPOSITORY_DELIVERY.md](../../docs/guides/REPOSITORY_DELIVERY.md)。

本工具只准备全新隔离副本、启动该副本、只读收集该副本证据。主项目及真实数据库不在工具的目标范围内。当前产品验收仍需同一次两位真实Agent运行的正重叠及2/2路结束前可见输出；导出成功不代表验收通过。

包根必须有`source/`和`manifest.json`，包ID为`REQ004_R6_R7_ISOLATED_V1`；`files`包含每份交付文件的`path`及`sha256`，包括正在执行的工具。使用Python3.11或更新的已验证基础解释器。包内不能包含数据库、用户CLI或私密配置。命令中的占位符必须先替换；本文件给出的示例不能被当成已执行结果。

## 1. 下载并核对包

先用交付消息中的ZIP摘要核对实际下载文件。解压到一个不存在的新目录，不使用`-Force`覆盖旧内容。下面假设`$R67Package`已填为解压后直接含`source/`和`manifest.json`的包根，脚本仍在`tools/r6_r7/`；若交付时提到`tools/`，仅相应调整`$R67Tools`。

```powershell
$R67Package = '<解压后的完整包根>'
$R67Tools = Join-Path $R67Package 'tools\r6_r7'
$R67Python = '<已验证基础Python的完整路径>'
$R67Target = Join-Path $env:USERPROFILE ('Documents\Codex\agent-lab-r6-r7-test-' + [guid]::NewGuid().ToString('N'))
$R67Port = 8898
```

沿用已验证的CLI路径和登录状态，不复制认证目录进包或隔离目录。端口只允许8800至8999中的隔离端口（不使用8877），实际服务固定绑定`127.0.0.1`；不修改主服务8765。

## 2. 创建全新副本及私有数据库

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $R67Tools 'prepare.ps1') -PackageRoot $R67Package -TargetRoot $R67Target -PyExe $R67Python -Port $R67Port
```

应看到`R67_PREPARE_OK=1`及`R67_PRIVATE_DB=...\runtime\workbench.db`。脚本拒绝已存在的目标、错误包摘要、链接目录、数据库硬链接及链接sidecar。它只初始化刚独占创建的空文件，写入本次私库标记；不会复制或升级现有数据库。出错时保留目录与输出，另选新目标，不删除锁、不清空或覆盖目录。

## 3. 在这个窗口启动隔离工作台

仅想使用缺省180秒时，不必设置时长。若本次明确选择300秒，可在启动前执行下一行；已有非空时长不会被覆盖回180。

```powershell
$env:AGENT_A4_WAIT_SECONDS = '300'
```

然后执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $R67Tools 'start.ps1') -PackageRoot $R67Package -TargetRoot $R67Target -PyExe $R67Python -Port $R67Port
```

工具显式设置`AGENT_BRIDGE_DB`为标记私库、`AGENT_R6_READONLY_PARALLEL=1`、`AGENT_R6_PARALLEL_WIDTH=2`、`AGENT_A4_DEADLINE=1`。A4真正的开关是`AGENT_A4_DEADLINE`，没有使用`AGENT_A4_ENABLED`。空时长使用180；非空非法值直接拒绝，不悄悄改成其他时长。

写入本次启动记录、启动工作台之前，工具先核对两端已安装CLI的精确SHA，并运行产品原生只读策略的有限本机元数据预检，不请求模型。默认先用当前CLI解析结果；不匹配时，只读发现已安装的Codex MSIX位置或Grok标准安装位置，选择已经匹配的二进制。不会安装、升级或复制CLI，不改全局PATH，不复制认证资料。显式指定CLI时，若SHA不匹配便失败，不偷偷替换。可按交付提供的已验证路径执行：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $R67Tools 'start.ps1') -PackageRoot $R67Package -TargetRoot $R67Target -PyExe $R67Python -Port $R67Port -CodexCli '<已验证codex.exe完整路径>' -GrokCli '<已验证grok.exe完整路径>'
```

预检只打印已选路径、二进制SHA及策略指纹，不打印完整环境、MCP清单或inspect配置。两端预检成功后，选中的CLI仅通过这次子服务的`CODEX_CLI`/`GROK_CLI`传入。预检失败时尚未消耗`launch.json`，保留错误输出并先核对原因，不发送任务碰运气。

本次`readonly_parallel_v1`受限Codex调用使用fresh `--ephemeral`，不恢复旧原生会话的工具状态；普通非受限调用仍遵循原有原生会话规则，不因这次隔离场景被修改。Grok的累计预览snapshot仅在对应run的来源链内处理，再生成安全预览；两路事件不能混成同一流。导出保留每条预览的`source_type`、`source_id`、`source_sha256`、`preview_truncated`，并在run中保留公开策略指纹及命令SHA；不导出原始环境或完整配置。

核对打印的URL、私库和源码路径；只能打开本次隔离URL。保持窗口运行。每个新目标只启动一次服务，不能拿旧现场反复试；本启动器不安装原生故障替身，不做自动模型重试。上面两个启动命令是默认发现和显式路径两种方式，选一种执行一次。

## 4. 只执行交付说明指定的一次联合现场

使用同包交付的场景原文，在新隔离页面发送一次。观察两位不同Agent的两项独立任务：保留各路仍在进行时可见的不同标记截图，再保留最终交付截图。不要在主工作台发送，不手改数据库、计划或状态，不用最终截图替代运行中观察。依赖、失败、冲突和停止等反例按交付的有限受控检查覆盖，不要求用户继续制造多轮真实失败。

## 5. 在第二个PowerShell窗口只读收集

第二个窗口需重新填写第1步的`$R67Package`、`$R67Tools`、`$R67Python`和**刚才同一个**`$R67Target`。不要生成新的目标GUID。

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $R67Tools 'collect.ps1') -PackageRoot $R67Package -TargetRoot $R67Target -PyExe $R67Python
```

私库恰有一个job时自动选它；多于一个时不会猜最新项，须按提示显式指定：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $R67Tools 'collect.ps1') -PackageRoot $R67Package -TargetRoot $R67Target -PyExe $R67Python -JobId '<本次job_id>'
```

若隔离服务仍运行，可加`-IncludeApi`收集它的`/api/messages`公开投影；仅访问记录中的本机隔离端口，不接受任意URL、代理或重定向。默认只读私库，不需要接服务。每次导出产生全新`logs/evidence-...`，打印`R67_EVIDENCE`。会话从该job的原始`collab_bindings`读取，不猜默认会话。导出关联job/attempt/run/消息、域状态及`r6_timing`、`r6_policy`、`r7_progress`（包括`first_visible`/`last_visible`）白名单字段；同时保留本次workbench业务原件：request/plan、call正文及协议payload、原任务Agent/instruction/deps/result、生命周期questions/reason/final_text。这样可以只用返回材料离线复算判定，无需信任summary布尔或索取私库。仍不导出完整`config_snapshot`、原始环境、headers或认证文件。

`R67_COLLECT_OK=1`表示收集成功；`summary.json`及`R67_JOINT_LIVE_STATUS`另列本次联合现场的有限判断。`accepted`只表示两位Codex/Grok原始任务、初次尝试、身份链、保守正重叠、两路paint后原生存活凭据、有效完成、唯一最终交付及域释放等本次子集有证据；仍须结合用户运行中截图和配套受控检查。缺项时是`not_accepted`并打印`R67_MISSING`，材料仍会导出，不自动新开任务或测试。最终数据库不能证明所有过程文本从未被当作正式协议接收，也不能倒推出全部取消迟到/依赖/冲突反例已验证；这些沿用本包独立受控检查证据，不伪称由终态导出重新证明。

## 6. 正常停止并保留材料

回到本次隔离服务的前台窗口按`Ctrl+C`，等待出现`PS`提示符。工具等待原服务清理，不强杀、不删除锁、不改预算或域状态。将收集输出、`R67_EVIDENCE`目录及运行中/最终截图一起交回；暂时缺的退出证据可以在停止后重新只读导出，无需重新发送任务。未取得证据要标未知，不伪造通过。

本阶段不含主项目同步、真实库迁移或R5复测。若有实际错误，只修受影响项并验证对应分支；已有充分证据后结束本阶段。

## 变更历史

本表按最新在前记录可核对的修订时间，不补造旧工具形成时刻。

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-05 02:52:23 +08:00 | 0.3／DT01-DT02证据修复 | summary依赖的原件未完整导出→保留原业务材料并精确绑定原任务、角色、Agent及源事件 | 非作者DT01/DT02及负责人采集范围确认；本机时钟+08:00 | 工具作者修复；非作者累计复查待办 | 仅交付工具，仍不导rawconfig/env/headers/auth，不新增场景或自批准 |
| 2026-12-05 02:41:11 +08:00 | 0.2／联合现场交付工具收口 | 初版隔离工具→补原job绑定、可见凭据、有限判定、原生策略预检及源事件关联 | 本阶段REQ-004 1.7授权、产品确认字段及工具静态检查；本机时钟+08:00 | 负责人确认；工具作者实现，完整单元交非作者审阅 | 仅隔离交付工具；主项目/真实库未操作，包级行为由负责人验证，不提前宣布验收通过 |
