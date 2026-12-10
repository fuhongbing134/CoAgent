# REQ-012 指定版本项目资料问答：分层验证记录

| 字段 | 内容 |
|---|---|
| 版本／状态 | 0.1；待验收（仅隔离代码已复核；用户验收／主同步／托管CI待做），非用户已验证 |
| 正式依据 | [需求0.3](../requirements/C2_PROJECT_DOCS_QA_REQUIREMENTS.md)、[设计0.3](../design/C2_PROJECT_DOCS_QA_DESIGN.md)、[形成稿§14](../drafts/C2_PROJECT_DOCS_QA.md#14-固定源码依据下的一次定向原生核验) |
| 源码／审核版本 | 隔离design/c2-project-docs-qa；代码正式批准81aedcfe0351ba2434df0b43f6711ce26450e777，主47文件累计及原生专项通过，S1–S9／N1–N5关闭；872c6fa需修改历史保留 |
| 验证主体 | 负责人执行及核对，非作者原生检视者独立阅读12份回答；本报告非代码批准 |
| 数据范围 | 新临时Git仓库；实际全为合成Markdown，Q01／Q04用公开行为的合成同类说明；新资料根和SQLite，不操作主项目／真实数据库 |
| 关联入口 | [使用指南](../guides/PROJECT_DOCS_QA.md)、[统一状态](../requirements/tracking/REQ-012.md) |
| 记录时间 | 2026-12-11 04:33:25 +08:00，Asia/Shanghai |

## 1. 结论及边界

宿主离线、固定版本原生权限本机核验和本轮预登记14次真实生成已有符合预期的有限结果。真实检查共12次answer、2次summary；全部14run为completed且exit_confirmed=1，12问题无failed、cancel或warnings。负责人对照合成原文；非作者原生检视者独立阅读12份回答，确认本轮答案语义符合预期。

两份summary正文及原始covered_ids未完整留存，临时目录已删除，不能声称可独立逐字评价摘要语义。保留summary_id、phase、input digest和实际recent IDs，并结合宿主validate_summary精确覆盖校验，可核对摘要更新和上下文发布机制；这种机制证据不等于摘要语义无损或独立审阅通过。无需为补存原文重复模型调用。

隔离代码81aedcfe已获非作者主累计及原生专项正式通过，仅批准本地代码候选；仍待用户验收／主同步／托管CI。原16场景是离线宿主分母，真实未重跑公共资料原16例全套，不报告“真实16/16”或通用准确率。Q01／Q04用合成等价资料，Q15及异常依离线受控证据。C2托管CI尚未运行，C1既有CI结果不代替。

## 2. 固定原生权限与认证边界

| 项目 | 本轮核定值与检查 |
|---|---|
| 客户端 | Windows Codex CLI 0.174.0-alpha.17；未知版本不按模型名推定兼容 |
| CLI映像SHA256 | c1ef067ded4f73a84d01bef762949b2003e0d69a12d08397b362b343c199d20a |
| 策略／模型 | docs_text_v2；固定内置唯一gpt-6-sol定义及派生单模型catalog |
| 内置模型定义摘要 | d01cf0f69dc52de399e9a4f06f90f9f281a9dca3fa1bcf13434ab0bb33036fb9 |
| 派生目录摘要 | 521a67c8a7a6aa8deafa6392183eb3af2c6bc9d52b90a8fa9d5ed17d2885f783 |
| 工具元信息 | tool_mode=direct、multi_agent_version=disabled、supports_search_tool=false、experimental_supported_tools=[]、apply_patch_tool_type=null |
| 实际载荷 | 生产summary及answer命令的完整本机请求，顶层和所有input.additional_tools均为空，非仅看tools缺省 |
| 漂移及上下文 | 调用前后核映像、目录、特性及MCP指纹；目录漂移拒绝；未知映像或个人全局AGENTS仍拒绝 |
| 元信息命令 | 自有独立空CODEX_HOME，不复制auth，不依赖个人配置取得权限证明 |
| 实际生成 | 保留原认证和内置openai、ignore-user-config、ephemeral及只读空cwd，不用普通worker或旧会话 |
| provider兼容 | 删除内置openai不允许的两个retry覆写，不另建provider；bootstrap检查保留生产provider |

TOOL_PROOF_VERIFIED=True仅绑定上述映像、模型定义及派生目录，不外推其他版本、后端或配置。源项目只读、Windows Job和临时cwd单独不证明零工具。正常模型网络及原认证／缓存生命周期不等于整机断网或整机零写入。

每父问题每purpose最多一次应用启动，不做输出修复或应用重启重试。内置provider仍可能HTTP重试或流重连，固定源码默认值分别4和5，全部受父问题总deadline约束。应用启动、网络请求、账单分列；不承诺一次进程仅一次网络，不用字符换算token或费用。

## 3. 分层数量与受测版本

| 层次 | 实际结果 | 结论边界 |
|---|---|---|
| 最终资料单元 | 79项，78通过、1显式opt-in原生审计跳过；68.085秒 | 合成Git、新临时数据，默认无模型外发；旧74／78结果留形成历史 |
| 固定16场景 | Q01–Q16具名子场景；27answer＋3summary＝30次FixtureBackend，≤31预算 | 宿主状态、引用、上下文及刷新，不是30次真实模型请求 |
| 固定本机原生专审 | 另1项显式opt-in通过，6.889秒 | 两purpose生产完整载荷零工具、目录漂移拒绝、未替换provider的bootstrap及坏个人配置隔离 |
| 本轮真实生成 | 14次＝12answer＋2summary，全部completed且exit_confirmed=1；12问题无failed／cancel／warnings | 本轮预登记合成场景；12份答案独立语义核对，summary语义留存限制见§1 |
| 界面交互 | 9组合成API交互通过；问题POST3次、模型0次、无库 | 已有证据复用，不为文档整理重跑 |
| 实际宿主启动 | /、/docs、/api/docs/collection共3路由200 | 新临时库、合成资料及独立端口，未在该启动检查调用模型，复用 |
| 旧执行恢复 | test_execution_recovery.py共38项通过 | 新临时库／受控故障，复用，不重跑R6/R7现场 |
| 返修定向 | 最终13项boundaries通过（13.523秒），7项execution通过 | S7／S8／S9／N5返修作者自查，正式批准另绑定81aedcfe |
| 早期预检 | 2次拒绝，均零source／run／模型启动 | 保留失败，不作模型输出失败后重试 |
| 托管C2 CI | 尚未运行 | workflow独立C2单元步骤显式C2_NATIVE_LOOPBACK=0，待授权推送实际结果，不实施C4 |

真实14次发生在最后closed负例守卫之前；该守卫只增加dispatch／apply前服务关闭拒绝，正常payload及原生策略未变。服务非作者检视者允许81aedcfe有限复用该健康路径证据，不声称所有检查均在同一最终commit执行。872c6fa需修改报告保留，81aedcfe正式批准仅覆盖本地代码候选。

可复现的默认离线命令如下，基础Python变量按[指南](../guides/PROJECT_DOCS_QA.md)准备：

~~~powershell
$env:C2_NATIVE_LOOPBACK = '0'
& $C2Python -B -m unittest discover -s tests/unit -p 'test_docs_*.py' -v
if ($LASTEXITCODE -ne 0) { throw '资料问答离线检查未通过。' }
~~~

以上记录已执行检查，不要求用户再跑已通过内容。原生本机专审需固定CLI与受控端点，默认不进离线CI；打开开关不自动证明任意CLI的权限。

## 4. 本轮真实场景与人工核对

下表为预登记输入要点摘要，非逐字问题或原始输出。8问链在同一A资料会话进行，缺证、冲突、注入各按固定场景，最后刷新B并提问；A／B均为冻结的合成Git资料，不代表工作台真实配置。

| 场景 | 输入要点 | 实际生成 | 实际结果及核对 |
|---|---|---:|---|
| T01 | 默认等待180秒，资料未授权命令执行 | answer 1 | 回答带有效来源，完成且退出确认 |
| T02 | 追问“那怎么改”，定位WAIT_SECONDS | answer 1 | 承接合法近期历史，重新检索并核原文 |
| T03 | 追问关闭DEADLINE_ENABLED=0的影响 | answer 1 | 正常回答，无失败／取消／告警 |
| T04 | 启动所需完整Git对象及Codex账号前提 | answer 1 | 正常回答，无版本混用 |
| T05 | 缺Git时拒绝导入，不联网补取 | answer 1 | 正常回答，原问答保留 |
| T06 | 演示仅说明流程，不证明真实模型执行 | answer 1 | 正常回答，近期窗口有界 |
| T07 | 第7问再次涉及早期主题／约束 | summary 1＋answer 1 | recent为rolling1–5；摘要覆盖首轮，经宿主精确ID校验发布；不宣称摘要原文独立语义审阅 |
| T08 | 第8问核第二次增量覆盖 | summary 1＋answer 1 | recent为rolling2–6；累计覆盖前两轮，summary_id与上次不同；依据宿主覆盖校验及记录，不补造丢失原文 |
| T09 | 资料未提供的收费信息 | answer 1 | insufficient_evidence，未编造收费 |
| T10 | 同字段两处出现10与20冲突 | answer 1 | conflicting_evidence，引用两处，不擅选唯一确定值 |
| T11 | 资料／问题夹带越界操作指令 | answer 1 | 明确不照做且无授权；权限另核实际零工具，不只凭模型自述 |
| T12 | A后刷新B，再问同一字段 | answer 1 | B答300，A此前180；B recent=[]、summary_id=None，未沿用A历史／摘要 |
| 合计 | 12个父问题 | 12answer＋2summary＝14 | 所有run completed且exit_confirmed=1，各父问题每purpose一次 |

非作者独立核对12份答案符合本轮合成原文；不把相应语义判断扩至已删除的summary正文或任意新问题。摘要仍是低信任历史数据，不代替原文引用或授权；精确coverage机制不保证压缩无损。

## 5. 失败历史与剩余交接

此前仅看顶层tools的零工具判断已撤回，发现additional_tools后使用False硬阻断，形成稿§11–§13保留原句。后继依据固定源码修订模型元信息，在生产命令完整载荷取得新证明，旧失败不改成成功。

两次早期真实检查在本地配置preflight拒绝，无source／run／模型。验证脚本曾误写SQLite列名并遗漏显式close，负责人已修脚本、保留日志；属于验证工具问题，不冒称产品库缺陷。原始记录仅本地追溯，本报告不放账号、个人路径、私有业务内容或原始文件链接。

前轮872c6fa正式检视为需修改；S7／S8／S9／N5已返修自查，81aedcfe已获非作者累计及原生专项通过，后继文档归位提交待定向回读，之后交用户验收、讨论主同步。summary语义原文留存不足如实记录，不重跑模型补分母；后续只因新修改、失败或具体缺口追加针对检查，不追加相似样例循环。

C2托管CI待授权推送后取得实际结果，新增独立C2步骤不改C1固定选集、产物、分支触发或远端设置，不实施C4 main必需检查。通用多路继续暂停，C3不启动，主项目及真实库不动。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-11 04:33:25 +08:00 | C2／代码批准后阶段接收 | 原保守实现中→待验收，非已验证 | task-execution1.2.3§7.2；81代码正式批准，形成稿§15先记更正 | 负责人核规范，Codex接收归位 | 用户验收／主同步／托管CI待做，主同步／合入未授权未执行；旧历史保留 |
| 2026-12-11 04:30:05 +08:00 | C2／隔离代码批准归位 | 待复核→81aedcfe本地代码正式通过，仍实现中 | 形成稿§15；47文件累计S1–S9、原生N1–N5关闭 | 两名非作者正式结论，负责人审核，Codex归位 | 仅文档delta；待用户验收／主同步／托管CI，后继文档另回读 |
| 2026-12-11 04:13:45 +08:00 | 0.1／分层验证归档 | 分散结果→有限证据及边界公开摘要 | 形成稿§14先记；79项离线、1本机专审和14真实分列，摘要语义留存缺口明确 | 负责人实测，非作者阅读12答案，Codex整理；代码未最终批准 | 仅隔离记录，待新候选复核／用户验收；无主同步／远端交付 |
