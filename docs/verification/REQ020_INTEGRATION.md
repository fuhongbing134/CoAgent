# REQ-020 源码集成核对

[使用指南](../guides/DESKTOP_FIRST_RUN.md) · [验收结果](DESKTOP_FIRST_RUN_FEASIBILITY.md#35-正式验收) · [形成记录](../drafts/REQ020_INTEGRATION.md) · [交付设计](../design/REQ020_INTEGRATION.md) · [阶段](../requirements/tracking/REQ-020.md)

## 1. 如何阅读结论

0.4.21 r20b 的业务验收见上文链接的 §35。按 41 个编号计，31 项沿用通过，8 项定向通过，A3 仅豁免真实缺件系统的补装场景，A13 由逐项材料和验证综合签收。保留 A16 的登录限制和 A21 曾发生登录未确认的记录。A30 的两份现场分列。以上不能推导出任何账号、服务或分发的额外授权。

本次只验证这份实现放回主线后产生的影响，不重复真实问答。以集成请求的源提交与目标提交、检查结果、独立意见和最终合并记录为准。仓内保留可复查的方法，避免在提交内自指一个尚未生成的提交号。源码核对不包含安装到日常目录、数据迁移或对外发布。

## 2. 已核实的组装依据

| 核对项 | 结果 |
|---|---|
| 起点 | `main` 在组装时为 `1ff5cf05da07bf3508b12999945bf52f0b86c8aa`，与受验源的基线相同 |
| 原始范围 | 670 条不同路径，527 条相同，7 条主线独有且保留，73 条修改，63 条新增。另有本次编写的精确检出属性、图文和交付说明 |
| Windows 初次装配 | 从应用清单复核 186 个应用文件和 1 个模板，另对照 5 个构建文件。192 个输入与验收版逐字节相同。按锁文件比对 36 个离线原件，均匹配 |
| 原包 | 0.4.21 r20b 的 SHA-256 为 `89c2bf987f7e606b06641683b6401f65b977f9a76345a6f9478cf53138cf62d1` |
| 原清单 | 格式 2，含 1,198 项。SHA-256 为 `690db8fd97e779e66984a3ace75b0bd79c86d0fd3b5cd33dc506c97b59191c49` |

原件仅用于本地复核，仓库不收录这些依赖包。本次组装前从授权来源逐项核对，上游版本与依赖范围见[设计 §25](../design/DESKTOP_FIRST_RUN_DESIGN.md#25-独立版依赖与声明)、[声明](../../THIRD_PARTY_NOTICES.txt)和[锁文件](../../tools/standalone-lock.json)。

## 3. 复核方法

在新的 Windows x64 独立检出中检查 Git 对象和实际文件。固定本次目标和待审版本，不复用日用配置或账号。所有会创建数据库、模拟进程和启动服务的验证都只使用合成数据和全新临时目录。不要把既有库、真实库的副本或备份拿来做测试。

| 场景 | 重点 | 复查入口 |
|---|---|---|
| 原有入口 | 有效、缺失和被替换的库，旧配置、停止和退出确认，拒绝意外建库 | [旧入口](../../tests/unit/test_daily_startup.py)、[桌面](../../tests/unit/test_desktop_shell.py)、[已有工作区](../../tests/unit/test_desktop_existing.py) |
| 独立入口 | 首开、取消、端口重选、成员导入和授权隔离。启动与维护时不回退已写入的历史 | [首开](../../tests/unit/test_desktop_first_run.py)、[端口](../../tests/unit/test_desktop_port_recovery.py)、[维护](../../tests/unit/test_desktop_maintenance.py) |
| 数据兼容 | 主版本仍为 5。对照新旧库的表、历史、身份、受理次数与恢复后占用，不以版本号推定未增表 | [库定义](../../tests/unit/test_database_schema.py)、[共享历史](../../tests/unit/test_req020_shared_rooms.py)、[中断回执](../../tests/unit/test_req020_interrupted_receipts.py) |
| 普通文本和共享 | 临时连接、断开、历史和工具能力隔离。未选或停用成员不得派发，收紧权限及旧草稿需重核 | [受控 API](../../tests/unit/test_api_chat_service.py)、[权限](../../tests/unit/test_req020_file_permissions.py)、[页面](../../tests/integration/README.md) |
| 协作 | 规范来源、接收与纠正、失败关闭、复核及历史展示。重试和纠正不能重复执行已经完成的业务 | [规范](../../tests/unit/test_req020_project_specs.py)、[回执](../../tests/unit/test_req020_receipts.py)、[纠正](../../tests/unit/test_c02_correction.py) |
| 相邻功能 | 原有资料、模型设置、交付面板及流式输出保留。受管 Grok 只允许约定的请求重试，不向其他成员扩散 | [资料](../../tests/unit/test_docs_workbench.py)、[交付](../../tests/unit/test_req018_routes.py)、[成员命令](../../tests/unit/test_desktop_member_command.py) |
| 构建与文档 | 源码清单、依赖锁与声明匹配，安装入口、私有运行时和路径校验。检查链接、图示渲染并按实际条件检查图文 | [独立包](../../tests/unit/test_desktop_standalone.py)、[架构](../architecture/README.md)、[测试说明](../../tests/README.md) |

### 构包复查

在仓库根目录使用 PowerShell。先替换占位符，指定已核对的依赖原件目录、Python 和源码目录之外不存在的输出文件。旧版 `tools/build_desktop.py` 提供共用函数，不能用其旧版命令重建独立版。

```powershell
$Python = '<已核实的 Python 可执行文件>'
$Archives = '<与锁文件匹配的本地原件目录>'
$Output = '<隔离输出目录中不存在的 exe 文件完整路径>'
& $Python -I -B -X utf8 tools/build_standalone.py --archives $Archives --output $Output
if ($LASTEXITCODE -ne 0) { throw '构建失败' }
Get-FileHash -LiteralPath $Output -Algorithm SHA256
```

先核对嵌入资源的摘要绑定，再按格式 2 清单逐个核对名称、分类、大小和 SHA-256。应用与模板之外还有 35 个运行时文件和 976 个依赖文件。检查安装入口和维护逻辑，使用展开后的私有解释器以 `-I -S -B` 执行[窗口组件检查](../../tests/verify/verify_standalone_webview.py)。该检查不能替代真实首开。分别记录外层程序和内部内容，逐项解释差异。只要影响功能或来源的差异未解决，就不能直接沿用原结论。

## 4. 评审和交付

对目标至候选的全部差异执行独立检视，同时报告原始统计和忽略行尾 CR 后的统计。对照声明中上游保留的尾空格和两个标题分隔行、三个已打包模块的文末空行，排除合并标记与异常改写。行尾差异不应掩盖实质变化。每次返修重新绑定版本、复查累计内容。

缺少有效批准、目标变动未复核、出现不明文件或回归时停止交付。合并后核对主线包含已审提交、树内容相同、自动检查完成，并确认本地主线可安全快进。合并失败与实际部署回退分开处理，见[交付设计 §3](../design/REQ020_INTEGRATION.md#3-验证与恢复)。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2027-01-01 01:39:34 +08:00 | 集成核对 1.0 | 已验收 → 记录组装基线、复查方法和交付边界 | 文档 §35、原件摘要和装配文件逐项对照 | 用户授权，Codex 按本机时钟记录 | 源码交付，不改变 A1–A41 |
