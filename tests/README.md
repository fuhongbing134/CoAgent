# 测试入口

默认回归使用临时数据库和受控传输，不需要发送真实模型请求。测试应从独立源码副本的仓库根目录运行，不对正在使用的项目数据库执行操作。

| 目录 | 用途 |
|---|---|
| [fixtures/](fixtures/) | 受控进程、链接及并发输入夹具。 |
| [integration/README.md](integration/README.md) | 显式选择的本机页面和浏览器集成夹具。 |
| [unit/](unit/) | 状态、协议、数据库、执行与页面单元回归。 |
| [verify/](verify/) | 专项验证入口；真实后端脚本按各自前提显式执行。 |

## 验证独立桌面及共享对话

[交付核对](../docs/verification/REQ020_INTEGRATION.md)列出构包、现有库兼容性及页面检查边界。[浏览器夹具](integration/README.md)需要单独执行。以下是从独立检出根目录运行的部分示例，不能单独代表全部验收。先把占位符换成本机已有解释器路径。保持真实调用关闭。

```powershell
$Python = '<已验证基础Python解释器的完整路径>'
$env:PYTHONUTF8 = '1'
$env:RUN_LIVE_AGENT_TESTS = '0'
& $Python -X utf8 -B -m unittest tests.unit.test_desktop_first_run tests.unit.test_desktop_standalone tests.unit.test_req020_shared_rooms tests.unit.test_req020_file_permissions tests.unit.test_req020_receipts tests.unit.test_req020_interrupted_receipts
node tests/unit/test_req020_members.cjs
node tests/unit/test_req020_members.cjs --history
```

两个 Node 命令分别检查默认与已有历史场景。检查每条命令的退出码和跳过原因。真实账号、断网和系统补装等前置条件见[验收记录](../docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)。

## 默认本地替代检查

在项目支持的 Windows 环境中，使用已验证的基础 Python 和 PATH 中的 Node.js。PowerShell 示例：

```powershell
$Python = '<已验证基础Python解释器的完整路径>'
$env:PYTHONUTF8 = '1'
$env:RUN_LIVE_AGENT_TESTS = '0'
$env:C2_NATIVE_LOOPBACK = '0'
& $Python -X utf8 -B -m unittest discover -s tests/unit -p 'test_docs_*.py' -v
```

此命令举例运行文档相关单元测试。按模块扩展时，部分旧测试将同目录夹具作为顶层模块导入。若用 `-t .` 或带 `tests.unit.` 前缀的名称，先在独立测试进程的 `PYTHONPATH` 中加入仓库的 `tests/unit` 绝对路径，保留测试所需依赖。不要修改全局搜索路径。`test_req005_acceptance` 和 `test_req005_delivery` 对照的是 REQ-005 固定交付清单，复核方法见[集成核对](../docs/verification/REQ020_INTEGRATION.md#5-首次组装与受影响项返修)。请单列这两组结果，不要修改白名单来适配新源码。

`PYTHONUTF8` 让受控 Python 子进程的中文诊断与父进程保持一致，避免 Windows 本地代码页造成解码错误。缺少 Node.js 时，页面回归按测试自身条件跳过，必须在报告中披露。涉及 Windows Job、命名互斥体、真实链接或本机端口的测试需要相应平台权限；权限失败不能记为通过。真实 CLI 测试仅在 `RUN_LIVE_AGENT_TESTS=1` 时启用，不属于上述默认批次。

页面单元测试实际运行产品内联脚本，并拦截网络调用；它与显式浏览器集成、真实 Agent 现场验收是不同证据。历史现场已经通过时，不因文档归档或仓库整理自动重跑。

固定版本交付工具的契约测试仍引用 [../tools/r3_main_sync/README.md](../tools/r3_main_sync/README.md) 中的必要模块，不能只删除工具而保留失效测试。构包演练及真实后端验证不被默认单元发现执行。

本次交付整理形成记录见 [../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md](../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 02:34:53 +08:00 | 交付复查 | 补入授权、交接与回滚用例，说明发现范围与旧版前提 | 回归复现时的夹具路径和固定历史清单 | 独立检视提出，集成作者按原范围复核 | 本地回归 |
| 2027-01-01 01:37:46 +08:00 | REQ-020 源码交付 | 默认回归 → 增加独立版及共享对话的定向入口 | [验收结论](../docs/verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收)及交付设计 | 用户授权，Codex 按本机时钟记录 | 离线测试 |
| 2026-12-06 10:21:12 +08:00 | 0.1／交付测试边界 | 无统一入口→区分默认回归、显式集成与真实现场 | 用户授权交付整理；工具时钟换算+08:00 | 用户授权；交付工具作者记录 | 独立候选测试说明；不扩大产品验收 |
