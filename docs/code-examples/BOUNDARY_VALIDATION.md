# 边界校验：解码不是字段契约


交付导航说明：代码与测试链接定位现行模块路径；文中的旧摘录哈希、行号和实验结论仍属于原记录时点，不表示本次重新运行或逐字核验现行实现。

版本0.6；0.1两端独立检视无阻断；教学展示已作者自查；真实案例0.4经DeepSeek静态独立检视无阻断，本次说明澄清未另行独立复查。**前半篇强转反例是教学改写；文末REAL-INV-001是真实源码问题，建议改写未落地。**

适用：外部JSON或公开Python对象入口要求非空字符串，类型错误应拒绝而非自动修复。不适用：产品契约明确允许数字转文本，或已证明同一对象的同一事实经过验证且保证未失效的内部路径；不能以此要求每个内部函数重复校验。

## 来源、契约与项目摘录

[collaboration_protocol.py](../../workbench/collaboration/collaboration_protocol.py)的`_text`、`validate_payload`、`loads_payload`。SHA256：`74929c29854c3444a03775df4a682eced641d60b54d4611f649faaf10ce13c44`。辅助测试[test_collaboration_foundation.py](../../tests/unit/test_collaboration_foundation.py)，SHA256：`4ab37f6236290c322780495a1c0a76fbe33927cc82641c8afee65327cbeaa8ef`。哈希绑定本次读取的整个文件，行号变化不单独推翻判断。

### 好例：项目推荐写法（原文）

```python
def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected nonempty text")
```

`loads_payload`经JSON解码后进入`validate_payload`；后者也可直接接收Python对象。凡经`_text`的字段均受同一非空字符串契约约束，包括handoff值、questions项、blocked状态下的blocked_reason，以及计划结构中的task_id和instruction；这些调用分别位于`validate_payload`和`_validate_plan_structure`。JSON可合法表示数字、空字符串，解码只解决语法，不能建立此处非空文本保证。这里保留检查有明确契约依据，不是因为“多一道检查总更安全”。

### 反例：教学问题写法

```python
def bad_text(value):
    value = str(value)
    if not value.strip():
        raise ValueError("expected nonempty text")
```

`17`会成为`"17"`通过；它改变了应拒绝非字符串的契约。好处是原写法直接表达拒绝条件且不隐式转换；仅在上述契约下推荐，不声称所有系统都应拒绝转换。

### 教学改进对照：优缺点与场景后果

“改进后”即上方好例；不是项目真实修复时间线。

| 写法 | 优点 | 缺点／代价 | 适用条件 |
|---|---|---|---|
| 教学反例：先str强转 | 在明确允许转换的另一种契约下可接受数字输入 | 在本例严格文本契约下掩盖类型错误；多一次隐式转换 | 仅适合另行明确允许转换的接口，不能照搬到本例 |
| 项目好例：先判类型及非空 | 直接拒绝违约输入，判断与契约一致 | 调用者须自行提供字符串；不代替字段定位、业务含义校验 | 公开对象或JSON入口要求非空字符串 |

| 触发输入／场景 | 反例错误机制与可能后果 | 改进后行为 | 证据及剩余限制 |
|---|---|---|---|
| 字段值为整数17，但契约要求字符串 | str变为非空的"17"，本应拒绝却通过；可能使调用者类型错误更晚暴露或丢失明确诊断 | 原_text立即抛ValueError | 整数差异已内存验证；下游实际事故未发生验证，不声称必然错误调度 |
| 字段为空白字符串 | 两版strip后均为空并拒绝；此输入不能区分两版 | 同样拒绝 | 已验证原版拒绝；教学代码静态可见，不把相同结果说成改进收益 |

## 判断证据及限制

本次通过`python -B -`从源码AST抽取`_text`，内存编译：`'ok'`通过，`17`与`' '`均抛ValueError；教学强转的`str(17).strip()`为非空。可用原函数分别调用这三个值复核该差异。另运行基础测试`test_valid_payload_and_copy`、`test_omitted_dependencies_normalize_without_mutating_payload`、`test_invalid_dependencies_still_rejected_without_input_mutation`，三项通过；这些不是完整输入组合覆盖，也未声称删除检查会使这三项必然失败。

相关辨析：`normalize_owner_plan`先验证已有计划副本，检查增量结构，再验证合并图。对象与保证不同，不能数调用次数就判冗余；例如增量可依赖旧任务，完整引用关系需在合并后核对。本篇未证明每次校验在所有调用环境均不可删除，更未审计全仓入口。

## 改进空间与代价

可改善错误消息中的字段定位，但需传递上下文并维护调用点；当前无充分依据推荐更复杂的校验框架。只有先建立全部调用入口及保证未失效的证据，才讨论内部复用或删重；其余必要性待判断。参考[CODE_WRITING_SPEC.md](../../specs/CODE_WRITING_SPEC.md)§5.1—§5.2。

## REAL-INV-001：围栏结束判断只比较前缀


收录／观察时间：2026-11-15 22:47:31+08:00（同次快照；非首次引入时间）。Git HEAD：`61695a41274676d57dc1dee3c9393352ddca320a`；工作区有既有修改及未跟踪文档，以下来源以文件哈希绑定，不以HEAD冒充工作区内容。状态：收录时存在，正式代码未改；作者复现；0.4经DeepSeek静态独立检视无阻断，本次说明澄清已作者自查、未另行独立复查。修复时间／版本：待后续实际修复后追加。首次引入时间：未查证。修复后保留本摘录和原结论，再追加修复版本、时间及复核结果。

适用：邀请解析承诺代码围栏内的名字不起邀请作用。不适用：明确采用不同围栏语法的专用协议；下列建议仅修复当前结束行判断，不声称实现完整Markdown解析。

来源：[collaboration_invitation.py](../../workbench/collaboration/collaboration_invitation.py)`terminal_invitation`第19—20行，SHA256 `b70d1fac8782740dfeacd62f0a9b76fdc9c7a7e8b3ba385d0f3d45426bb72084`。模块说明写明fenced code inert。调用者[collaboration_entry.py](../../workbench/collaboration/collaboration_entry.py)`parse_entry_response`将其targets传入载荷验证；端到端还受协议块及status检查限制。相关测试[test_collaboration_batches.py](../../tests/unit/test_collaboration_batches.py)§对应邀请测试只作阅读依据，不据测试缺失判坏。

项目问题原文（已有fence时的分支）：

```python
            elif mark[0] == fence[0] and len(mark) >= len(fence):
                fence = None
```

terminal_invitation仅扫描`lines[:-1]`维护围栏状态；本例疑似关闭行必须位于末行邀请之前，才会影响末行识别。触发文本按行是：开头三个反引号加text；第二行三个反引号加python；第三行`@Grok`。第二行有非空后缀，不是正常关闭围栏，末行仍应属于未闭合代码块。现有正则只取反引号前缀，第二行却清空fence，返回grok邀请。

建议改写（未实施；替换上述分支，沿用现有match、mark及line）：

```python
            elif (mark[0] == fence[0] and len(mark) >= len(fence)
                  and not line[match.end():].strip()):
                fence = None
```

| 写法 | 优点 | 缺点／代价 | 条件 |
|---|---|---|---|
| 项目原文 | 判断短，正常裸结束行可工作 | 忽略结束标记后的内容，可能把块内名字识别为邀请 | 只有结束候选无非空后缀时该路径才符合围栏语义 |
| 建议 | 增加后缀空白条件，阻止此误识别 | 多一个条件；仍不是完整Markdown解析器 | 沿用当前围栏识别范围，关闭行只允许尾部空白 |

| 触发／机制 | 后果 | 建议行为与限制 |
|---|---|---|
| 已打开围栏内出现同类、足够长标记且后跟python | 原函数局部返回grok，违背代码块内容不起邀请作用的承诺 | 建议返回空；裸关闭行后邀请仍返回grok |
| targets进入上层解析 | 在其余协议、status和授权门槛均满足时可能影响邀请识别；也可能被上层拒绝 | 未执行实际调度，不能称已发生越权或启动事故 |

已执行：AST抽取原函数，以只解析Grok的内存假registry运行上述两种文本；原版两者均返回('grok',)，建议有后缀时返回()、裸关闭时仍返回('grok',)。不导入工作台、不运行CLI。静态依据：结束行有非空后缀却被清空状态。未验证：完整Markdown各种缩进、嵌套、引用及实际协议全链路。扩大为完整解析库比本次局部修正成本高，留待正式优化时评估。

本次仅整理历史位置和格式；原判断、收录时间、证据及原检视范围保留，整理版已作者检查、未另行独立复查。前置修订依据见[文档治理草稿](../drafts/DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md)。既有未确认的秒级时间不补造。

## 变更历史

历史排序说明：已知事件时间按近到远；旧时间精度保留，版本或阶段关系仅用于定位，不推断秒数。未确认先后的旧记录保持原相对顺序；本次补录/整理时间不作为旧事件时间。

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-11-15 23:21:27 +08:00 | entry-3244／历史倒序整理 | 原历史展示→最新在前、文末六列 | 用户最新要求；合并前置稿见DOCUMENT_LIFECYCLE_HISTORY_DISCUSSION.md§6；时间来源Python本机时钟 | 用户；Codex整理 | 仅历史结构与排序，旧证据和批准边界保留；待两端检视 |
| 2026-11-15 23:07:05 +08:00 | entry-3234／历史整理 | 历史散落或格式不同→文末统一六列 | 用户要求及文档治理草稿 | 用户；Codex | 仅历史位置和格式；旧时间不追补，未独立复查 |
| 历史原记录（原精度保留，秒级未确认） | 既有版本 | 沿用原记录 | 2026-11-15，0.5：按D-D1／D-D2澄清既有契约及触发范围；建议代码与问题定性未改。0.4独立检视无阻断，本次文字修改已自查、未另行独立复查，处理见[主题记录](../drafts/CODE_EXAMPLE_LIBRARY_DISCUSSION.md)§13。 | entry-3209；原记录 | 原主题范围 |
| 历史原记录（原精度保留，秒级未确认） | 既有版本 | 沿用原记录 | 变更：本版首次收录REAL-INV-001；原教学强转案例及其历史证据保留。 | entry-3209；原记录 | 原主题范围 |
| 历史原记录（原精度保留，秒级未确认） | 既有版本 | 沿用原记录 | 2026-11-15，entry-3209：0.2按G-F1／D-F3补充同契约调用点；原判断、摘录及验证结论不变，未再次独立复查。 | entry-3209；原记录 | 原主题范围 |
| 历史原记录（原精度保留，秒级未确认） | 既有版本 | 沿用原记录 | 2026-11-15，entry-3209：首次建立；原文与教学改写分开，未判定真实项目坏例，实际使用收益未验证。 | entry-3209；原记录 | 原主题范围 |
