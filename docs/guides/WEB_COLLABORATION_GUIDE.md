# Web 协作联调指南

从仓库根目录运行以下命令。日常 Web 宿主与依赖统一按 [README 的宿主说明](../../README.md#web-宿主与依赖)选择已验证基础 Python；项目虚拟环境继续用于下列回归测试。

## 单次 Agent 调用超时配置

Codex 和 DeepSeek Harness 默认均为 1200 秒（20 分钟）。分别读取
`AGENT_CODEX_TIMEOUT_SECONDS` 和 `AGENT_DEEPSEEK_TIMEOUT_SECONDS`，单位秒。
只接受正整数，空值或非法值回退默认值（非法值打印警告）。启动时读取，修改后需重启工作台。

```powershell
$env:AGENT_CODEX_TIMEOUT_SECONDS = "1200"
$env:AGENT_DEEPSEEK_TIMEOUT_SECONDS = "1200"
```

设置后在同一 PowerShell 窗口执行 [README 的启动步骤](../../README.md#启动并完成第一次对话)，显式保留原数据库、原端口和 CLI 选择。

不设置变量也使用 20 分钟。此设置覆盖普通聊天和协作中的同类 CLI 调用；
手动停止仍可用，超时不自动回退文件。独立 live 测试的 180 秒上限不随此配置改变。
## A4用户回答等待时长

先按[README公共启动配置](../../README.md#启动并完成第一次对话)显式设置 `AGENT_A4_DEADLINE='1'`，期限功能才会启用；只设置等待秒数不会启用它。`AGENT_A4_WAIT_SECONDS`控制问题卡片的回答窗口，默认180秒。服务启动时读取，接受正整数秒，非法值打印警告并回退默认值。它独立于前一节的Agent调用执行超时。

在启动工作台的同一个PowerShell窗口设置一次环境变量，例如5分钟为：

```powershell
$env:AGENT_A4_WAIT_SECONDS = "300"
```

随后按[README公共配置及原库启动步骤](../../README.md#启动并完成第一次对话)显式指定该服务数据库和端口；公共配置会保留这里已设置的300秒，不会再覆盖回180。要恢复180秒，在启动前把同一环境变量设为 `'180'`。修改此值后重启服务，新发布的问题采用新值。已有问题继续使用发布时保存的固定截止。前端显示与到期说明根据各卡片保存值生成，后续调整时长在这个启动配置项集中进行。

卡片等待时显示剩余分钟和秒，页面每秒局部更新，服务端时间由原三秒任务轮询校准。开始与截止可在“时间详情”中展开查看。回答被有效受理、到期和任务结束时转为相应状态。界面倒计时估算用于显示，服务端持久受理确认和原截止继续决定授权。

## 当前回归命令

```powershell
.\.venv\Scripts\python.exe -m unittest tests.unit.test_collaboration_foundation tests.unit.test_collaboration_entry tests.unit.test_collaboration_batches tests.unit.test_collaboration_lifecycle tests.unit.test_collaboration_actions tests.unit.test_collaboration_service -v
```
## 启动（用户本机 PowerShell）

先正常停止旧工作台，再启动当前代码。不要同时开多个工作台操作同一个数据库。`<project-root>` 替换为项目根目录绝对路径：

```powershell
Set-Location -LiteralPath '<project-root>'
Remove-Item Env:RUN_LIVE_AGENT_TESTS -ErrorAction SilentlyContinue
```

随后在同一窗口执行 [README 的已有工作台启动步骤](../../README.md#启动并完成第一次对话)：使用已验证 `<BASE_PYTHON>`，检查原数据库存在并显式设置 `AGENT_BRIDGE_DB`，沿用原端口和 CLI 配置。当前原库已是schema4时按普通启动处理，无需重复迁移；非空schema3及更早旧库按README所列一次协调升级边界处理，不能给日常命令添加升级参数；基础解释器的依赖检查已通过时无需重装。

浏览器打开启动输出中的地址（默认 `http://127.0.0.1:8765`），强制刷新。真实调用会产生费用。

历史实测和待验收场景见[Web 联调验收记录](../verification/WEB_COLLABORATION_ACCEPTANCE.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-05 01:15:24 +08:00 | REQ-004／统一等待及schema4 | 旧阶段口径→按现行1.7及实际部署范围修订 | [REQ-004工程决策](../drafts/REQ-004_ENGINEERING_DECISIONS.md)、README统一入口；本机时钟+08:00 | 用户授权；Codex文档修订 | 期限启用、已有秒数保留及日常/升级分开；不改独立live测试180秒上限 |
| 2026-12-03 21:54:34 +08:00 | A4等待配置说明 | 新增单一环境变量及倒计时使用方式 | 用户同意统一时长配置、局部倒计时及折叠时间详情，默认180秒沿用既有基线 | 用户授权，Codex实施；执行环境时钟换算+08:00 | 启动配置、历史卡片兼容、卡片详情与显示边界 |
| 2026-12-01 18:24:09 +08:00 | 日常 Web 宿主入口统一 | 两处 venv Web 命令→回链 README 基础宿主与原库流程 | [Windows宿主与环境选择](../drafts/REQ-004_ENGINEERING_DECISIONS.md#windows-宿主与环境选择)；Python 执行环境时钟 | 用户既有授权；a3_code_author 维护 | 超时设置后的启动与用户本机启动；venv 回归命令不变；静态检查及负责人复核待完成 |
| 2026-11-20 11:21:44 +08:00 | entry-3821／Web 联调指南 | 原联调记录操作章节→现行指南 | 用户批准，目录重组草稿 §17。本机时钟 | Codex 实施 | 启动、超时和回归命令 |
