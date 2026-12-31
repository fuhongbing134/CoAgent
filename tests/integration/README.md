# 受控页面集成夹具

这些夹具使用新建临时目录及私有数据库，替代传输返回受控文本，不会调用真实模型。它们用于维护页面、调度与执行观察之间的集成契约，不能代替两位真实 Agent 现场验收。默认单元测试发现不会启动它们。

| 文件 | 用途 |
|---|---|
| [c02_ui_runtime.cjs](c02_ui_runtime.cjs) | 受控页面中的协作接收、交付和恢复。 |
| [dsh_progress_bridge.cjs](dsh_progress_bridge.cjs) | DSH桥合同测试及本机安装版Electron/Cordis离线装载探针，不调用模型 |
| [mermaid_rendering.cjs](mermaid_rendering.cjs) | 用仓库自带脚本核对图示渲染和回退。 |
| [message_incremental_rendering.cjs](message_incremental_rendering.cjs) | 真实浏览器中核对消息增量更新。 |
| [r6_r7_joint_dom.cjs](r6_r7_joint_dom.cjs) | 在 Playwright 浏览器中运行页面、发送受控任务并保留观察。 |
| [r6_r7_joint_server.py](r6_r7_joint_server.py) | 创建临时数据库及本机随机端口服务，受控传输只启动夹具 Python 子进程。 |
| [req020_members.cjs](req020_members.cjs) | 启用、共享对话和权限操作，可关闭普通文本入口。 |
| [req020_members_server.py](req020_members_server.py) | 成员页面夹具配套的临时库与本机 HTTP 服务。 |
| [text_chat.cjs](text_chat.cjs) | 普通文本的本机页面操作和历史。 |
| [text_chat_server.py](text_chat_server.py) | 普通文本夹具专用的临时服务。 |
| [unified_progress_runtime.cjs](unified_progress_runtime.cjs) | 三家同次受管进程→私有HTTP→实际页面→alive回执联合测试入口 |
| [unified_progress_server.py](unified_progress_server.py) | 联合测试私有服务与三家形状受控子进程；临时库，禁止真实模型 |

## 显式运行

需要 Node.js、Python 3.11 或更新版本，以及能够解析 `playwright` 的 Node 环境和已安装的浏览器。普通调用：

```powershell
$Python = '<已验证Python解释器的完整路径>'
node tests/integration/r6_r7_joint_dom.cjs $Python
```

本夹具仅在临时服务中用两个固定 Python 子进程模拟具备双路资格的成员，在双方到达后复核工作区标志及脚本摘要。它验证存活期间可见的输出、正式交付和停止，不能证明真实 CLI 的并行资格。

可在解释器参数后添加 `--stop` 选择受控停止场景。Python 参数省略时，先读取 `PYTHON` 环境变量，否则使用 PATH 中的 `python`。要使用已有的 Playwright 安装或自选浏览器，可以显式设置：

```powershell
$env:COAGENT_PLAYWRIGHT_MODULE = '<Playwright模块可被require解析的路径>'
$env:COAGENT_BROWSER_EXECUTABLE = '<已有浏览器可执行文件完整路径>'
```

两个变量均可省略，默认分别使用普通 Node 模块解析和 Playwright 已安装的 Chromium。脚本不会下载依赖或浏览器。结束时会关闭自己启动的浏览器及夹具服务；生成的临时证据按脚本输出定位。不要把运行产物提交到源码仓库。

### REQ-020 涉及的页面

设置好上述变量，在独立源码检出的根目录使用以下命令。两次成员检查覆盖普通文本入口可用和未提供的场景。要求每条命令正常退出，保留实际执行与跳过记录。

```powershell
$env:PYTHON = $Python
$env:PYTHONUTF8 = '1'
$env:RUN_LIVE_AGENT_TESTS = '0'
node tests/integration/req020_members.cjs
node tests/integration/req020_members.cjs --no-api
node tests/integration/c02_ui_runtime.cjs $Python
node tests/integration/message_incremental_rendering.cjs
node tests/integration/mermaid_rendering.cjs
```

另测普通文本时，先让 Node 可直接解析 `require('playwright')`，例如将本机已有的 `node_modules` 父模块搜索目录设为 `NODE_PATH`，令 `CHROME_EXE` 指向浏览器可执行文件，再执行 `node tests/integration/text_chat.cjs`。如需截图，`CHAT_SCREEN` 指定新文件路径，保存在仓库外。只使用合成输入，不复用日常浏览器资料。

本次整理范围见 [../../docs/guides/REPOSITORY_DELIVERY.md](../../docs/guides/REPOSITORY_DELIVERY.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 02:01:14 +08:00 | REQ-020 进度回归 | 补充受控双路的证据限制 | 交付设计 §6 和真实 DOM 预演 | Codex 据本机时钟记录 | 受控传输，原页面断言不变 |
| 2027-01-01 01:37:46 +08:00 | REQ-020 源码交付 | 原受控夹具 → 补充独立版、成员、协作及渲染入口 | [验收结论](../../docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)及交付设计 | 用户授权，Codex 按本机时钟记录 | 浏览器测试 |
| 2026-12-10 02:01:38 +08:00 | REQ-011／开发检查 | 设计就绪→实现及受控检查完成 | 形成稿实施记录与受控场景，真实账号待确认 | Codex 负责人归位 | 未提交、推送或合入，不宣称真实验收 |
| 2026-12-06 10:21:12 +08:00 | 0.1／可移植运行入口 | 无说明→明确可配置依赖及受控测试边界 | 用户授权交付整理；工具时钟换算+08:00 | 用户授权；交付工具作者记录 | 独立候选测试；不重跑真实现场 |
