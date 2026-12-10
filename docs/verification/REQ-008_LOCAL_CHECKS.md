# REQ-008 C1本地及托管Windows验收记录

| 字段 | 内容 |
|---|---|
| 版本／状态 | 1.0／既定A1–A8技术判据已验证，真实托管CI及产物独立核验通过 |
| 记录时间 | 2026-12-11 00:04:59 +08:00，本地收口记录；历史运行时点各自保留 |
| 范围及判据 | [需求1.1](../requirements/C1_REPRODUCIBLE_DEMO_CI_REQUIREMENTS.md) R1–R7／A1–A8，判据沿用用户已审1.0 |
| 源码基线 | bc3b36c2f7491c8648cf75ec5dc3bb0ec3e06c1d；隔离feat/reproducible-demo-ci-isolated，作者运行时dirty |
| 受测内容摘要 | `17ccabfe8ceb5d55eb74f18f4d8e2daaccaaf0ce3b9bb80acc5ec98cdfcdba0a`；runner的effective_files列出各受测文件原始字节SHA256，跨换行配置差异另辨认 |
| 平台／工具 | 本机Windows10.0.26200、Python3.13.7、Node22.20.0、Windows PowerShell5.1.26100.9711；不是hosted image结果 |

## 1. 原本地检查结果与停止边界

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

上述表为作者本地运行记录，不改写成托管CI。最终托管版本及结果见§6。

## 2. 首次非绿与修复

首次整套运行如实失败：10拒绝探针和全部退出确认通过；6个产品路径及部分新契约被新guard误伤。Popen替为函数破坏stdlib asyncio.windows_utils的继承，Windows审计提供命令行字符串也被原列表校验拒绝。

仅修新runner，保留Popen类、规范命令行／executable／cwd／env精确匹配；未放宽未知命令或改产品代码。另修未知退出前的结果漏计和顶层异常漏算errors，增加故障契约。先定向重验原失败6方法及相关12契约通过，再做一次上述整合，原失败未改写为通过。正常产品与故意拒绝探针分别计数。

## 3. 可复现步骤

在已审版本的独立副本，按[完整操作指南](../guides/REPRODUCIBLE_DEMO_CI.md)依次核Python、创建全新输出、运行固定入口并打包。核心命令是`python -B tools/ci/run_offline.py --output <全新绝对目录>`；Node和PS可通过明确参数定位。阅读summary.json的每ID、阶段、有效文件摘要及退出结果；命令非零就停止，不改清单求绿。

用Edge或Chrome直接打开新生成demo/index.html：E5核失败后后继待执行，E7核明确关闭决定先出现再取消，E9核三类状态和唯一部分成果；切换任务筛选后再返回全部，原依赖与材料应保持。浏览器开发工具的Network核无业务请求，事件文字只作文本。这个步骤不用启动原工作台。

## 4. A1–A8技术验收

| 判据 | 结果／证据 | 边界 |
|---|---|---|
| A1 干净复现 | 已验证；独立干净构建／runner通过，作者Chrome文件页完整9事件 | 无模型账号、工作台服务或业务库；动态Chrome复用同语义版本证据 |
| A2 只读演示 | 已验证；安全嵌入／CSP契约及真实Chrome正常／注入样例通过 | 0页面业务请求；不是全机网络防火墙 |
| A3 固定清单 | 已验证；托管16／16执行，failure／error／skip／missing／duplicate全0 | 产品13个subTest中旧表6个另列，不是6次模型调用 |
| A4 边界负例 | 已验证；托管10拒绝探针、18契约／35subTest通过，全部worker退出confirmed | 固定已审路径，非恶意原生代码隔离平台 |
| A5 真实远端 | 已验证；精确bbd5f31、run#2及环境／各step／产物见§6 | 只证明该源码与一个hostedWindows镜像组合 |
| A6 有限报告 | 已验证；四文件ZIP／manifest大小哈希及隐私范围实际独立核验 | 无SQLite／会话／凭据／原始stdout；每文件≤1MiB，7天保留 |
| A7 自足材料 | 已验证；非作者从干净副本复现构建／runner／打包并审核指南、2案例 | Chrome复用作者证据；HTTP案例只引用历史专测，不加入16 |
| A8 有限交付 | 已验证；1故事／16方法／1Windows job／2案例，已满足即停止 | 主项目／真实库／原运行层不动，未合main；C2C3未选、REQ-007暂停 |

这是技术判据完成记录，不代表用户亲自逐例操作或已合main／部署。后继文档提交只改变记录，不能将它标成同SHA受过托管CI。

## 5. 固定版本独立复核

非作者批准基线bc3b36c至`34d394b57692d3d4b1c5512620f8451dde6ed2c8`的完整累计改动，无阻断。独立干净副本实际运行报告revision=`34d394b57692d3d4b1c5512620f8451dde6ed2c8`、dirty=false：16／16产品、18契约／35subTest、10探针全部通过，所有退出confirmed，11.425秒；3个公开文件实际打包通过。

其有效字节摘要为`e945c9d9d809e8361643fd47ff4186774474c5d935cf3513fc510cb02d9cd8db`。与作者运行有7个新文本文件的换行差异；逐文件将CRLF规范为LF后完全一致，其余受测字节摘要一致。报告保留实际字节身份，不因复核“通过”合并两份摘要。

后继只更新本轮文档元数据和稳定锚点，不改变已测源文件；最终提交复核另记。批准不等于A5、主项目同步或远端操作授权。

## 6. 真实GitHub Windows CI

| 执行 | 受测源码／状态 | 实际结果 |
|---|---|---|
| [首轮run#1](https://github.com/fuhongbing134/CoAgent/actions/runs/48483803636) | db47c04127d0d80bab082b4a4d0db02da4e025e8，dirty=false，failure | 16发现执行；唯原日常启动两方法TimeoutExpired20秒，其余14产品／18契约／10探针通过，全部退出confirmed；打包／上传不掩盖失败 |
| [修复run#2](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403) | bbd5f31dbb325aa55a193e967524f6a7c9b17e23，dirty=false，success | 16产品／18契约／10探针全过，failure／error／skip／missing／duplicate全0，旧表6子场景另列，全部退出confirmed，检查13.719秒 |

两轮同为Windows10.0.26100、ImageOS win25-vs2026、实际image20261129.326.1、Python3.13.7、Node22.20.0、Windows PowerShell5.1.26100.33822。第二轮job149290059100全部step成功。新版本只收窄CI子进程的两内置模块目录及自有缓存，原产品源码、16清单、测试参数和20秒未改。该观测证明新环境在此镜像可用，不能把模块扫描猜测写成首轮超时的已证单因素根因。

报告有效源码摘要为`26467ad37bc820cde1606232aff4a0aa271d17df6803b472f3a876f0a9014ec7`。执行日志确认四action完整SHA与[工作流](../../.github/workflows/offline-ci.yml)相同、contents:read、checkout不持久化凭据；检查失败仍非零。独立核验者读取run／job／日志和ZIP后确认A5通过，并接受按影响复用其他判据，未重开产品现场。

[第二轮artifact16424245803](https://github.com/fuhongbing134/CoAgent/actions/runs/48585333403/artifacts/16424245803)的ZIP为12622字节，SHA256=`6c3fe42d658301d85ebe60c84779054abc0cca84270af5bd709774399269314b`，严格4文件、保留7天：

| 文件 | 大小（字节） | SHA256／用途 |
|---|---:|---|
| artifact-manifest.json | 455 | 约定3文件的大小与SHA清单；自身由ZIP摘要覆盖 |
| demo/index.html | 12016 | 4f5411e4b59e11147b9edccaf34e99b14b2878875b4e6c218ceadb31016ed15c |
| summary.json | 33411 | 13d5618246b4234544cc5b7fc95999edb5d350da8bb94e141cb99f37271c606e |
| summary.md | 2646 | 104f2c462bdc57e857c61a5ef598c7da412e2a17a062e05edef948f18625cd1c |

已逐文件核manifest大小／哈希一致、每文件≤1MiB，无个人绝对路径／私钥标记／业务库原件。原始ZIP不随仓库提交；本节保留自足结论及身份，artifact过期不等于可将历史通过改为未执行。按同源码与指南可以重新生成报告，未来版本／镜像发生变化须独立判断。

## 7. 交付状态与停止

技术验收绑定开发分支bbd5f31及run#2。后继用户已明确授权完整C1本地同步、推送及PR合main；Git操作与技术验收分别记录，实际分支／提交／PR及合入核验见[REQ-008交付记录](../requirements/tracking/REQ-008.md#git与后继)及对应PR。本文§1–§6保留历史运行版本，不把文档后继提交说成已受同一旧CI。真实数据库及原服务不动，不重跑产品现场；正常Git交付触发的现有CI单独观察。C2／C3未启动，REQ-007继续暂停。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 00:34:06 +08:00 | C1仓库交付授权 | 技术已验证、指南本地→明确授权本地同步、推送与PR合main，准备中 | 用户本轮原文；§17、远端及主项目只读核对 | 用户授权，Codex执行，非作者核对 | 仅C1已审集合；真实库／原服务不动，C2C3未选、REQ-007暂停 |
| 2026-12-11 00:03:48 +08:00 | REQ-008／托管Windows CI收口 | 待检视／待验收→已验证（A1–A8技术范围） | 修复bbd5f31获非作者批准，run48585333403成功且产物独立核验；形成稿§15 | 用户明确授权修复推送，非作者核验，Codex归档 | 仅本地文档收口；远端代码bbd5f31，未合main、未动主项目或真实库，REQ-007暂停 |
| 2026-12-10 12:57:30 +08:00 | C1／固定版本独立检视 | 待检视→待验收，剩A5 | 非作者累计30文件批准34d394b，干净副本16＋18＋10及打包通过 | 非作者c1_design_readonly结论，Codex归档 | 仅记录与入口修正；未推送／触发CI／合入，主项目和真实库不动 |
| 2026-12-10 12:49:43 +08:00 | C1／作者隔离实现与本地结果 | 实现中→待检视 | 固定16方法、18新契约、10拒绝探针及真实Chrome静态检查通过；形成稿§13 | Codex作者检查，非作者批准待执行 | 无产品运行层改动、真实库或远端操作；A5未执行，REQ-007暂缓 |
