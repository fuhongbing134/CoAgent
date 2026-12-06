# 固定版本 R3 同步工具

此目录保留已交付同步包的构包与安全检查实现，供维护、审阅及契约回归使用。它不是精简后 Git 仓库的通用升级入口。运行中的既有包及其固定源码清单保持原样。

## 工具范围

| 文件 | 用途与条件 |
|---|---|
| [bootstrap_main.py](bootstrap_main.py) | 由已校验包启动工作台，明确传递开关与时长。 |
| [build_package.py](build_package.py) | 依据明确提供的冻结基线、路径清单与前级交付记录构包；不是根据当前仓库自动生成新发布。 |
| [integration.py](integration.py) | 已标记交付会话的一次性受控集成；已有意图记录时拒绝重复执行。 |
| [native_preflight.py](native_preflight.py) | 核对已安装原生 CLI 的只读前提，不发送模型请求。 |
| [parent_chain.py](parent_chain.py) | 验证原包及前级会话的关联。 |
| [private_cases.py](private_cases.py) | 针对专用、已标记演练环境的历史故障场景；不属于默认测试入口。 |
| [r3_main.ps1](r3_main.ps1) | Windows PowerShell 5.1 包装器，必须显式传入已验证解释器的 `-PyExe`；仓库布局不能直接当成解压后的交付包布局。 |
| [rehearsal.py](rehearsal.py) | 依赖精确历史基线及专用构包上下文的演练；使用调用它的 Python，不绑定个人安装盘符。 |
| [startup_checks.py](startup_checks.py) | 启动前后的只读状态检查，恢复操作仍由产品执行。 |
| [sync_cli.py](sync_cli.py) | 固定包内的检查、同步、状态及回退命令分发。 |
| [sync_core.py](sync_core.py) | 固定清单、目标、运行状态及数据库保护契约。 |
| [writers.ps1](writers.ps1) | 已校验包的运行状态写入。 |

源码整理会改变文件集合，不能沿用旧包摘要，也不能降低固定清单检查以适配新目录。需要新部署包时，应先确定实际发布版本、目标基线和独立构包契约。不要从此目录直接对正在使用的项目或数据库执行同步、演练或迁移。

## 默认回归

公开仓库中的 [../../tests/unit/test_r3_delivery_contracts.py](../../tests/unit/test_r3_delivery_contracts.py) 使用临时目录、临时清单和受控调用验证包根拒绝及一次性意图规则；不依赖历史交付原件，不调用真实模型。其他单元测试按各自临时数据库夹具运行。历史演练入口不被默认单元发现调用。

本次交付整理及规则形成见 [../../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md](../../docs/drafts/REPOSITORY_DELIVERY_SCOPE.md)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-06 10:21:12 +08:00 | 0.1／固定工具边界 | 无说明→区分冻结包、默认契约测试和专用演练 | 用户授权仓库交付整理；工具时钟换算+08:00 | 用户授权；交付工具作者记录 | 仅独立候选说明；既有包和真实库不变 |
