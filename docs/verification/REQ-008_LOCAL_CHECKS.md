# REQ-008 C1本地实现与检查记录

| 字段 | 内容 |
|---|---|
| 版本／状态 | 0.1／作者本地检查通过，待非作者固定版本检视；远端A5未执行 |
| 记录时间 | 2026-12-10 12:49:43 +08:00，系统时钟换算；不是历史事件秒数 |
| 范围及判据 | [需求1.1](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md) R1–R7／A1–A8，判据沿用用户已审1.0 |
| 源码基线 | bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d；隔离feat/reproducible-demo-ci-isolated，作者运行时dirty |
| 受测内容摘要 | `17ccabfe8ceb5d55eb74f18f4d8e2daaccaaf0ce3b9bb80acc5ec98cdfcdba0a`；runner的effective_files列出各受测文件原始字节SHA256，跨换行配置差异另辨认 |
| 平台／工具 | 本机Windows10.0.26200、Python3.13.7、Node22.20.0、Windows PowerShell5.1.26100.9711；不是hosted image结果 |

## 1. 实际结果与停止边界

| 检查 | 实际结果 | 证明范围 |
|---|---|---|
| 既有产品方法 | 固定16／16发现并执行；失败0、错误0、skip0、缺失0、重复0 | [清单](../../tools/ci/manifest.py)逐ID执行真实产品代码，非全仓discover |
| 产品subTest | 总计13个均通过，其中旧会话兼容6个另列 | 三适配器×首次／已有绑定都是合成SQLite，不是6次真实模型调用 |
| 新契约 | 18个方法、35个subTest，失败／错误／skip均0 | 演示、runner和产物边界，单列不加入16分母 |
| 刻意拒绝探针 | 10个全部按预期拒绝 | SQLite逃逸／URI／saved alias／constructor、socket／HTTP、普通／原生意外进程、缺Node／PS |
| 收尾 | 所有worker退出confirmed；整套11.135秒 | 自有Windows Job内的已知受控进程，不证明任意外部守护进程状态 |
| 静态构建及Chrome | 本地file页面9事件、按钮／筛选、失败后继仍待执行、明确关闭后取消、唯一部分交付通过；0业务请求、0JS异常 | 真实浏览器文件页，免账号／服务／数据库；不是完整业务PAGE |
| 注入负例 | HTML img／script闭合及Unicode文字只显示，未执行／未外联 | JSON安全嵌入、textContent和CSP的组合；不等于模型输入安全评估 |
| 有限产物 | 实际打包summary.json、summary.md、demo/index.html和生成的哈希清单；3个产物契约通过 | 白名单、1MiB、私人路径／额外DB拒绝；目录别名另有真实Windows junction负例 |

## 2. 首次非绿与修复

首次整套运行如实失败：10拒绝探针和全部退出确认通过；6个产品路径及部分新契约被新guard误伤。Popen替为函数破坏stdlib asyncio.windows_utils的继承，Windows审计提供命令行字符串也被原列表校验拒绝。

仅修新runner，保留Popen类、规范命令行／executable／cwd／env精确匹配；未放宽未知命令或改产品代码。另修未知退出前的结果漏计和顶层异常漏算errors，增加故障契约。先定向重验原失败6方法及相关12契约通过，再做一次上述整合，原失败未改写为通过。正常产品与故意拒绝探针分别计数。

## 3. 可复现步骤

在已审版本的独立副本，按[完整操作指南](../guides/REPRODUCIBLE_DEMO_CI.md)依次核Python、创建全新输出、运行固定入口并打包。核心命令是`python -B tools/ci/run_offline.py --output <全新绝对目录>`；Node和PS可通过明确参数定位。阅读summary.json的每ID、阶段、有效文件摘要及退出结果；命令非零就停止，不改清单求绿。

用Edge或Chrome直接打开新生成demo/index.html：E5核失败后后继待执行，E7核明确关闭决定先出现再取消，E9核三类状态和唯一部分成果；切换任务筛选后再返回全部，原依赖与材料应保持。浏览器开发工具的Network核无业务请求，事件文字只作文本。这个步骤不用启动原工作台。

## 4. 逐项验收边界

A1／A2作者构建与浏览器检查通过；A3／A4作者固定清单与拒绝负例通过；A6本地报告及打包通过。A7两个[工程案例](../code-examples/README.md)已自足交付，非作者干净副本复现／固定commit代码审核尚未完成。A8本轮有限范围已遵守。

**A5未执行**：工作流仅在隔离分支准备，未推送、触发GitHub Actions或合main。需要后续操作授权后，用已审源码在明确开发分支运行一次hosted Windows job。缺少此记录时，C1整体保持待验，不能称“CI已绿”或“整项已验证”。不重跑旧R6/R7现场，不启动C2／C3或通用并行REQ-007。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-10 12:49:43 +08:00 | C1／作者隔离实现与本地结果 | 实现中→待检视 | 固定16方法、18新契约、10拒绝探针及真实Chrome静态检查通过；形成稿§13 | Codex作者检查，非作者批准待执行 | 无产品运行层改动、真实库或远端操作；A5未执行，REQ-007暂缓 |
