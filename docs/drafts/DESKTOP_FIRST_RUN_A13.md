# REQ-020 A13 · 第三方材料与服务使用边界

| 字段 | 内容 |
|---|---|
| 状态 | §1–7 保留 0.2 预审。§8 记录用户授权和整改结果，0.5 交接核对，整项未签收 |
| 预审对象 | Windows x64 0.4.20 r19，安装程序 SHA-256 `57d786cf0bd8b3c5cc8940ea5b15faca15cd509eea4b02eea6a316a354a6180e` |
| 整改对象 | Windows x64 0.4.21 r20b，见[结果与摘要](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#33-独立版来源整改) |
| 预审依据 | [需求 0.13.6](../requirements/DESKTOP_FIRST_RUN_REQUIREMENTS.md) R8、U5、U6、A13、A14 和 §8，[设计 0.11.26](../design/DESKTOP_FIRST_RUN_DESIGN.md)，[验证 §32](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md)，[当前阶段](../requirements/tracking/REQ-020.md) |

## 1. 任务约定与核实办法

1. **来源**　用户在 0.4.20 阶段要求先在隔离环境逐一核实许可、署名和服务范围，说明哪些可确认、哪些要调整安装包并给出办法。沿用已冻结的验收范围，保留 A3、A21、A30 的记录。上轮已核实来源与随包声明，但仍缺授权和嵌套内容的判断。
2. **使用者与目的**　让维护者决定怎样向新电脑交付，区分内部验证、分发桌面程序和提供在线服务。让用户能用本人账号连接自选服务，不因代码开源就推定第三方账号和商用授权。
3. **对象**　A13.1 主包与来源、A13.2 合并脚本和原生组件、A13.3 三个按需程序与独立文本 API、A13.4 处置顺序和验收影响。包含间接分发、有条件条款、异常及证据缺失。按证据分层，标明事实与建议。
4. **范围**　优先处理会影响出包和功能开放的差异。保留已有验证。只核实与提案，不更改判据、产品、安装物、主项目或真实库，不安装、调用账号、验证密钥、推送、发布或代表任何人同意条款。
5. **目标和计数**　对已知 37 个来源、1,012 个归属文件及 51 份声明逐项比对，分层记录另行发现的组件。三端加普通文本 API 共四条主要路径均要给出适用情形、未决点、建议动作与核验条件。材料计数说明本轮调查范围，不把未知记为已获许可，不以数量替代签收。
6. **验收与交接**　逐项回答能否保留、改什么、由谁核实、怎么验证。未知适用主体、地域、服务计划、嵌套来源或条款冲突时，暂缓依赖它的结论。已具备比对和提案依据。用户未授权替换组件、变更产品功能或决策分发方式。

### 1.1 规范判定和拟改范围

- 遵从 [执行 1.2.3](../../specs/TASK_EXECUTION_SPEC.md) 的证据复用及停止条件、[需求 1.2.6](../../specs/REQUIREMENTS_ANALYSIS_SPEC.md) 的来源与范围、[设计 1.5.7](../../specs/DESIGN_DECISION_RECORD_SPEC.md) 的方案比较和验证、[文档 1.7.2](../../specs/DOCUMENT_MANAGEMENT_SPEC.md) 的草稿、入口、版本和历史。单人核查，无协作讨论、产品或测试代码变更与合入，讨论 1.3.1、编写 1.0.2、检视 2.0.0 在本阶段不适用。无未决规范归类。实施前重新判定。
- 已在[草稿入口](README.md)按文件名加入本稿，在[文档入口](../README.md)的 REQ-020 条目增加对应入口。原依据保留。用户要求调查及方案，当前仅交付研究、方案草案与复核材料。

### 1.2 本轮补充

用户随后提出 A13 验证顺利再考虑 A30，A3 不强求缺少 WebView2 的真实机器。执行上停止寻找这类机器。已做的正常环境、模拟、诊断和剩余风险分别保留。A30 本轮仅核实既有结论并整理后续操作，没有重新认证。A21 的本机 Codex 断网恢复仍放在最后。调整建议见第 7 节，原条目内容和签收状态保持原样。

## 2. 结论与决策次序

**暂缓签收。** 已核实这一版安装文件的来源和现有声明，确认有需要补入安装包的内容。当前没有替换程序、修改二进制或取得厂商书面确认。本稿给出具体处置建议。授权判断需由权利审核人结合实际发行主体、渠道、账号计划、地区和当时有效的条款作出。

| 先后 | 现在可以决定的事 | 完成条件 |
|---|---|---|
| 先定分发范围 | 维持本人使用、本人取得外部程序、本人登录的验证方式。区分组织内部交付、向第三方赠送安装包和运营在线服务 | 记录接收者与发行主体的关系、是否跨组织、授权主体、地区和分发方式。免费交付也涉及复制和提供程序 |
| 先解决三个影响方案的点 | 确认 proxy_tools 原许可、随 Windows 解释器交付的 Microsoft 代码条件、MPL 对应源码取得方式 | 形成可追溯的许可取舍与保护条款，指定获取源码的可用位置。证据不足时保留为未决 |
| 同步分端核实 | 分别审查 Codex、DeepSeek Harness、Grok Build、DeepSeek API。保持外部程序与工作台分发件分离 | 逐端明确可用主体、接口、跨服务数据、署名和品牌。没有依据的端按 U6 暂缓对应开放 |
| 再集中出一版 | 优先补声明、署名、对应源码说明和构建校验。按适用条件决定是否需要改产品 | 先处理来源、条款及必要界面方案。统一核对新候选的来源和变更范围，避免每份声明都单独换包 |
| 最后签收 | 补齐剩余验收或完成正式的范围调整 | 区分实测、复用、受控验证和未测。A13 还包括整项追溯。正式许可、签名和公开渠道的另外决策仍归 U5 |

分类按主包的首要动作互斥。**24 项保留、9 项补件、3 项补核、1 项待裁定，共 37 项。** “保留”指该来源现有声明未发现需要替换之处，仍须保留其要求的材料。“补件”包含已发现缺口和有实物线索的保守补入。“补核”要先查该版本和文件的权利来源。一个主包可能还涉及多个子项。Mermaid 在应用文件中，另算。按需取得的三端程序、独立 API 及外部服务也另算。不同层次不能相加为缺失许可数。

### 2.1 实际核对对象

| 项目 | 本版结果 | 限度 |
|---|---|---|
| 安装文件 | 0.4.20 第十九版，23,379,968 字节。SHA-256 `57d786cf0bd8b3c5cc8940ea5b15faca15cd509eea4b02eea6a316a354a6180e` | 校验封装长度和载荷摘要，静态读取，不执行。相同大小不足以识别版本 |
| 内嵌清单 | `manifest.json`，SHA-256 `1082b53272c82ee46d429ba284451a125c229dbefc17ce1e94218ba66d486c4a` | 加 `setup.pyw` 共两个安装阶段文件，另有 1,200 个应用树文件逐项与清单和展开物相符 |
| 应用树 | 58,267,655 字节。应用 186、依赖 978、运行时 35、模板 1 | `runtime/components.json` 为构建清单。第三方归属复算为 978 加 34。工作台自有材料另按来源处理 |
| 37 项来源 | 35 个 wheel、1 个源码发行件、1 个 CPython Windows 嵌入包。36 个 PyPI 项与发行元数据的摘要吻合。CPython 对照签名材料所列摘要及官方 SPDX | 核的是内容和身份对应，未验证整条发布者签名链。既有签名观察只按原时点引用 |
| 1,012 个归属文件 | 976 个 wheel 文件与原字节及 RECORD 相符，2 个对应源码包，33 个对应原运行时。另 1 个 `python313._pth` 为构建时配置 | 1,011 个源文件字节相同。运行时搜索路径改动需说明。软件包标注的许可不覆盖所有嵌套内容 |
| 51 份已有材料 | 44 份依赖和运行时文件、1 份 Mermaid 主库许可、6 段随包补充。逐项核对原件、正文或指定段落 | 包括作者清单、同一组件多个文件和不同授权选择。相同许可标题不能替代不同著作权人 |
| 外部程序 | 三份指定发行物，按原件、文件清单、整树及主程序核对，分别 46、12、1 个文件。59 项与上述安装树没有相同文件摘要 | 结合安装树、固定入口和命令构造核实分离方式。不由摘要推断机器上其他程序或账号资格 |

### 2.2 主包逐项处置

以下逐项对照本批次的实际文件。MIT、ISC 等各自保留声明、适用许可和免责。BSD 须按相应版本保留附加条件，包括适用的不背书条款。Apache 涉及的许可副本、署名、适用的 NOTICE 和修改标记分别核对。PSF 保留历史协议与适用的改动说明。双许可记录所选路径，要求并用的条款全部覆盖。保留上游原文与拼写，不用当前年份替换历史年份。下表的 N 编号是本次对照顺序，没有改动随包文件。

| 来源与版本 | 许可及例外 | 主要署名线索 | 原材料 | 首要动作 | 处置依据 |
|---|---|---|---|---|---|
| P01 [annotated-types 0.8.0](https://pypi.org/pypi/annotated-types/0.8.0/json) | MIT | 项目贡献者 2022 | N01 | 保留 | 协议正文随包，保留原文。 |
| P02 [anyio 4.10.0](https://pypi.org/pypi/anyio/4.10.0/json) | MIT | Alex Grönholm | N02 | 保留 | _backends/_asyncio.py 明示 CPython 3.11 片段，连同原注释和 N44 保留。 |
| P03 [attrs 25.3.0](https://pypi.org/pypi/attrs/25.3.0/json) | MIT | Hynek Schlawack 及贡献者 | N03 | 保留 | 不删除署名与免责。 |
| P04 [bottle 0.13.5](https://pypi.org/pypi/bottle/0.13.5/json) | MIT | Marcel Hellkamp | N04 | 保留 | 单文件库也须保留独立许可。 |
| P05 [certifi 2025.8.3](https://pypi.org/pypi/certifi/2025.8.3/json) | MPL-2.0（证书集合特别说明） | Mozilla 根证书资料与 certifi | N05 | 保留 | cacert.pem 与 Python 明文同原包，N05 写明修改过的证书集合和 MPL 入口。保留可读材料，补版本化原件入口并核实是否另有改动。 |
| P06 [cffi 2.1.1](https://pypi.org/pypi/cffi/2.1.1/json) | MIT-0，逐文件有例外 | CFFI 作者及 Rose Davidson | N06 | 补件 | _cffi_gen_src.py 的 MIT 片段正文已在。_imp_emulation.py 说明取自 CPython。_cffi_backend 有 libffi_x86_x64 的 ffi.c 路径，该文件另有版权声明，需单独补入。 |
| P07 [click 8.5.0](https://pypi.org/pypi/click/8.5.0/json) | BSD-3-Clause | Pallets，Gregory P. Ward 与 PSF | N07 | 保留 | parser.py 有 optparse 的单独来源及署名，连同 N44 一起保留。 |
| P08 [clr_loader 0.3.1](https://pypi.org/pypi/clr-loader/0.3.1/json) | MIT | Benedikt Reinartz | N08 | 补核 | 两种架构 ClrLoader.dll 同轮包。保留 MIT，向发布方核对生成或嵌入的托管代码清单。 |
| P09 [cryptography 50.0.2](https://pypi.org/pypi/cryptography/50.0.2/json) | Apache-2.0 OR BSD-3-Clause | 各贡献者，另有 OpenSSL 与原生组件 | N09，N10，N11 | 补件 | 两种原许可都在。_rust.pyd 中 OpenSSL 4.0.3 可复用 Apache 正文，须标明该版本。另补 asn1 的 BSD 声明及实际链接组件。 |
| P10 [h11 0.16.0](https://pypi.org/pypi/h11/0.16.0/json) | MIT | Nathaniel J. Smith 及其他贡献者 | N12 | 保留 | 保留原许可。 |
| P11 [httpcore 1.0.9](https://pypi.org/pypi/httpcore/1.0.9/json) | BSD-3-Clause | Encode OSS Ltd | N13 | 保留 | 保留作者和二进制分发条款。 |
| P12 [httpx 0.28.1](https://pypi.org/pypi/httpx/0.28.1/json) | BSD-3-Clause | Encode OSS Ltd | N14 | 保留 | 与 httpcore 版本和署名年份不同，各自保留。 |
| P13 [httpx-sse 0.4.3](https://pypi.org/pypi/httpx-sse/0.4.3/json) | MIT | Florimond Manca | N15 | 保留 | 独立于 httpx，保留 MIT。 |
| P14 [idna 3.10](https://pypi.org/pypi/idna/3.10/json) | BSD-3-Clause，另核 Unicode 数据 | Kim Davies 及贡献者，Unicode 数据 | N16 | 补件 | 元数据 BSD 已由正文细化。idnadata.py 与 uts46data.py 指向 15.1.0，补相应数据条款、版本和出处。 |
| P15 [jsonschema 4.25.1](https://pypi.org/pypi/jsonschema/4.25.1/json) | MIT | Julian Berman | N17 | 保留 | 与下列规范包分列，另查 rpds-py。 |
| P16 [jsonschema-specifications 2025.4.1](https://pypi.org/pypi/jsonschema-specifications/2025.4.1/json) | MIT | Julian Berman | N18 | 补核 | 包的 MIT 已随附。20 份元模式均与发行仓库相符，17 份与规范网站内容有差异。逐代核对原来源与权利。 |
| P17 [mcp 1.30.0](https://pypi.org/pypi/mcp/1.30.0/json) | MIT | Anthropic, PBC | N19 | 保留 | 仅说明本地库。外部服务、品牌或模型均不据此取得使用权。 |
| P18 [proxy_tools 0.1.0](https://pypi.org/pypi/proxy-tools/0.1.0/json) | 发布元数据 MIT，源码 BSD，另涉 Werkzeug | Armin Ronacher、Jonathan Tushman、Werkzeug 团队待核 | N48（补录） | 待裁定 | N48 与固定仓库两条件 BSD 正文吻合，尚不能说明 Werkzeug 三条件 BSD 已覆盖。须确认适用来源，冲突未决时保留在内部。 |
| P19 [pycparser 3.12](https://pypi.org/pypi/pycparser/3.12/json) | BSD-3-Clause | Eli Bendersky | N20 | 保留 | 逐字保留上游 2008–2027 标记，勿自行改年。 |
| P20 [pydantic 2.14.1](https://pypi.org/pypi/pydantic/2.14.1/json) | MIT | Pydantic Services Inc. 及个人贡献者 | N21 | 保留 | _internal/_typing_extra.py 标注 typing 片段，保留原注和 PSF 材料。原生模块另列。 |
| P21 [pydantic_core 2.50.1](https://pypi.org/pypi/pydantic-core/2.50.1/json) | MIT，原生依赖另计 | Samuel Colvin，Unicode 等 | N22 | 补件 | 模块内有 icu_normalizer 1.5.0 的路径，须补 Unicode 许可和其他实际链接组件。 |
| P22 [pydantic-settings 2.16.1](https://pypi.org/pypi/pydantic-settings/2.16.1/json) | MIT | Samuel Colvin 及其他贡献者 | N23 | 保留 | 独立许可原文保留。 |
| P23 [PyJWT 2.15.1](https://pypi.org/pypi/pyjwt/2.15.1/json) | MIT | José Padilla 与 AUTHORS 贡献者 | N24，N25 | 保留 | AUTHORS 不能替代许可，现有两份一起保留。 |
| P24 [CPython 3.13.7](https://www.python.org/ftp/python/3.13.7/python-3.13.7-embed-amd64.zip.sigstore) | PSF-2.0 与历史许可、Windows 附加条件及各子项 | PSF、BeOpen、CNRI、CWI、Microsoft 等 | N44 | 补件 | 仅改 python313._pth 搜索路径。补运行时例外及对应变动说明，确认外部分发的保护条款。见第 4.2 节。 |
| P25 [python-dotenv 1.2.4](https://pypi.org/pypi/python-dotenv/1.2.4/json) | BSD-3-Clause | Saurabh Kumar 和 Ted Tieken | N26 | 保留 | 保留 python-dotenv 与 django-dotenv-rw 双来源。 |
| P26 [python-multipart 0.0.32](https://pypi.org/pypi/python-multipart/0.0.32/json) | Apache-2.0 | Andrew Dunham 及参与者 | N27 | 保留 | 原件含 Apache 正文，__init__.py 保留作者。multipart.py 有标准库片段，保留原注和 N44。 |
| P27 [pythonnet 3.2.1](https://pypi.org/pypi/pythonnet/3.2.1/json) | MIT | Python.NET 贡献者和 AUTHORS | N28，N29 | 补件 | 9 个普通 NuGet 引用已分列。另有 Lost.Compat.NullabilityAttributes 0.0.4 的源码内容，9 个属性类名均匹配，建议补 Victor Nova 的 MIT 声明并向构建方核对。 |
| P28 [pywebview 6.2.1](https://pypi.org/pypi/pywebview/6.2.1/json) | BSD-3-Clause，子组件另计 | Roman Sirokov，其他作者见专项 | N30，N46，N47 | 补件 | WebView2 SDK 已核。另补 domJSON 和兼容脚本，核实 WebBrowserInterop 来源。依赖 proxy_tools，不能直接删。 |
| P29 [pywin32 311](https://pypi.org/pypi/pywin32/311/json) | 元数据 PSF，实物为两段 BSD 类及逐文件例外 | Mark Hammond、Greg Stein、Enthought、Motek、Cisco、PSF 等 | N42，N43，N49，N50，N51 | 补核 | 给出分模块适用表。Enthought 移植基线和 netbios.py 示例来源待确认，勿覆盖原元数据。 |
| P30 [referencing 0.36.2](https://pypi.org/pypi/referencing/0.36.2/json) | MIT | Julian Berman | N31 | 保留 | 包装层 MIT 保留，rpds-py 独立处理。 |
| P31 [rpds-py 0.27.1](https://pypi.org/pypi/rpds-py/0.27.1/json) | MIT，rpds 与 archery 涉 MPL-2.0 | Julian Berman，另涉 Diogo Sousa 等贡献者 | N32 | 补件 | 包装层许可已在。补 rpds 1.1.1 的 MPL、源码取得办法，核实并保守纳入 archery 1.2.1。 |
| P32 [sniffio 1.3.1](https://pypi.org/pypi/sniffio/1.3.1/json) | MIT OR Apache-2.0 | 以该版本项目与两份条款原文为准 | N33，N34，N35 | 保留 | 主声明和两份许可完整保留，MIT 文件未给单独作者行，不补造署名。 |
| P33 [sse-starlette 3.5.1](https://pypi.org/pypi/sse-starlette/3.5.1/json) | BSD-3-Clause | sysid 与 AUTHORS 贡献者 | N36，N37 | 保留 | _utils.py 明示 Starlette 代码，N38 一并保留。 |
| P34 [starlette 1.10.0](https://pypi.org/pypi/starlette/1.10.0/json) | BSD-3-Clause，另涉 Django | Encode OSS Ltd、Django Software Foundation 及贡献者 | N38 | 补件 | requests.py 的 cookie_parser 明示改编自 Django 3.1.0。保留注释，补相应三条件 BSD 全文。 |
| P35 [typing_extensions 4.16.0](https://pypi.org/pypi/typing-extensions/4.16.0/json) | PSF-2.0 | PSF 及历史许可方 | N39 | 保留 | 保留本包自己的历史文本，不用另一个 PSF 文本替换。 |
| P36 [typing-inspection 0.4.4](https://pypi.org/pypi/typing-inspection/0.4.4/json) | MIT | Pydantic Services Inc. | N40 | 保留 | 保留原件。 |
| P37 [uvicorn 0.54.0](https://pypi.org/pypi/uvicorn/0.54.0/json) | BSD-3-Clause | Encode OSS Ltd | N41 | 保留 | 源码与分发材料保留声明。 |

## 3. 优先解决的三件事

### 3.1 proxy_tools 的三种说法

`0.1.0` 的[发行元数据](https://pypi.org/pypi/proxy-tools/0.1.0/json)和[打包代码](https://github.com/jtushman/proxy_tools/blob/f82ae43524fd6d9917b0e9490c7d0394dff8d155/setup.py)写 MIT。[模块自身](https://github.com/jtushman/proxy_tools/blob/f82ae43524fd6d9917b0e9490c7d0394dff8d155/proxy_tools/__init__.py)写 BSD，注明从 Werkzeug 提取和改编。[同一仓库的文本](https://github.com/jtushman/proxy_tools/blob/f82ae43524fd6d9917b0e9490c7d0394dff8d155/LICENSE.txt)为两条条件，署名 Armin Ronacher 和 Jonathan Tushman，已有 N48。原源码发行件没有同名许可文件。[Werkzeug 0.9.4 的源码](https://github.com/pallets/werkzeug/blob/0.9.4/werkzeug/local.py)可作早期实现对照，其[三条件许可](https://github.com/pallets/werkzeug/blob/0.9.4/LICENSE)还含 Werkzeug Team 的版权和不背书条件。相似实现支持查源，不能仅凭相似性指定唯一祖先版本。

- **优先**　请维护者或权利审核人明确所用版本的授权和继承义务。保存 N48，按确认结果并列保留相应 Werkzeug 作者、完整条件与免责，记录为何适用。写明 MIT 元数据冲突，不能只挑较宽松的标识。多放一个文本本身也不能建立授权。
- **备选**　如果仍无可依赖的权利依据，评估带清晰来源的受支持实现，或独立实现所需的最小功能。`webview/__init__.py` 仍用到 `module_property`。同一版的受控加载已观察到 `OPEN_DIALOG`、`FOLDER_DIALOG`、`SAVE_DIALOG`、`DRAG_REGION_SELECTOR` 和 `screens` 共五个代理对象。直接删除会破坏导入。替换须核五个属性的访问、初始化、页面桥接、异常和打包后冷启动。
- **本轮边界**　不向外发送项目信息，不代表维护者作授权声明，不为了解决材料问题直接更换运行库。

### 3.2 Windows 解释器的对外交付条件

[CPython 3.13.7 的 Windows 附件](https://github.com/python/cpython/blob/v3.13.7/PC/crtlicense.txt)已在 N44 内。再次分发时涉及要求分发者和外部最终用户同意足以保护 Microsoft 可分发代码的条款。保留原版权、商标和专利标识，遵守平台限制，避免暗示 Microsoft 背书及恶意、欺骗或违法使用。这一段限于相关 Microsoft 代码。不能将其概括为整套 CoAgent 的新许可证。

`tools/StandaloneSetup.cs` 在启动安装逻辑前已将载荷展开，`workbench/desktop/maintenance.py` 的确认内容说明本地试用、未签名、安装位置和自检。候选自身没有证明第三方在接收时已受对应保护条款约束。应先找现有合同或交付流程是否已经覆盖。若有，记录文本版本、适用主体和接受方式。若没有，优先在分发前建立可证明的协议和交付渠道。仅在必要时调整安装流程，评估安装包在安装前已被交付的时点。避免将所有保护条款施加到其他许可的源代码权利上。个人本机验证不应仅因这一问题增加安装确认次数。

### 3.3 Rust 模块中有适用 MPL 的实现

`rpds-py 0.27.1` 的外层是 MIT。其[工程声明](https://github.com/crate-py/rpds/blob/v0.27.1/Cargo.toml)、[版本锁定](https://github.com/crate-py/rpds/blob/v0.27.1/Cargo.lock)和[公开源文件](https://github.com/crate-py/rpds/blob/v0.27.1/src/lib.rs)指向 Rust 实现。实际扩展中能定位 `rpds 1.1.1` 版本路径。[rpds 许可](https://github.com/orium/rpds/blob/v1.1.1/LICENSE.md)和[archery 1.2.1 许可](https://github.com/orium/archery/blob/v1.2.1/LICENSE.md)均为 MPL-2.0。后者还在[实现中被引用](https://github.com/orium/rpds/blob/v1.1.1/src/map/hash_trie_map/mod.rs)，本次未取得能证明最终选入范围的完整构建清单。按需核实特性、补丁和实际链接，先保守纳入两项。

[Mozilla 的分发条款](https://www.mozilla.org/en-US/MPL/2.0/#distribute)与[官方问答](https://www.mozilla.org/en-US/MPL/2.0/FAQ/)区分内部使用和向组织外提供副本。按问答第 7 项，完整、未更改的程序若上游已履行义务，通常核实已有通知和源码仍可取得即可。只取库或部分文件要额外检查。本包选取轮包中的部分内容，不能假定原有通知一定完整保留。向外提供受覆盖的可执行形式时，应使接收者能获得相应的受覆盖源文件和修改，明确告知合理的取得途径并保留相应权利。更大作品中的其他独立文件可有自身许可。没有据此要求公开整个 CoAgent。

- 先对照 [rpds 原件](https://static.crates.io/crates/rpds/rpds-1.1.1.crate)和 [archery 原件](https://static.crates.io/crates/archery/archery-1.2.1.crate)，核对清单摘要和实际使用的版本。若构建使用补丁或定制源，另附相应变动与实际源，单有上游链接不足。
- 随程序提供原许可、受覆盖部分名称和版本、对应源码位置、摘要和取得说明。验证普通接收者是否可以取到。若依赖外站，保存有权提供的备份及失效替代办法。核对项目条款未限制接收者取得和使用这部分源码。
- `certifi` 另带可读的证书集合与 Python 源，N05 说明集合来源和修改。保留同版原件、原许可和未另改的依据，不把此结论套用于整合到另一二进制中的 Rust 组件。

## 4. 还要怎样补足随包材料

### 4.1 合并脚本里的许可

将应用内的 `mermaid-11.12.2.min.js` 与主库许可统一换行后，和 [npm 11.12.2](https://registry.npmjs.org/mermaid/11.12.2) 对应内容匹配。原件 SHA-256 为 `c4ab1840638b1735135090c667382e89cc353b46b56761514a3d0a8a80963832`。核过发行件完整性、相同版本的来源映射和[依赖锁定表](https://github.com/mermaid-js/mermaid/blob/mermaid%4011.12.2/pnpm-lock.yaml)。[主库 MIT 声明](https://github.com/mermaid-js/mermaid/blob/mermaid@11.12.2/LICENSE)只覆盖对应材料。

- 606,534 个带来源位置的映射段覆盖 1,133 个文件条目。主库 331 条，带版本路径 778 条，仓库解析器 16 条，内层打包来源 8 条，其中 4 条为生成辅助项。合计 798 条外来代码来源均能通过发行原件、换行归一或上游子映射找到对应内容。映射是代码来源证据，不能证明各包全量交付。
- 67 个可直接定版本的组件，再加 [parser 0.6.3](https://github.com/mermaid-js/mermaid/blob/mermaid@11.12.2/packages/parser/package.json)。内层 `path-browserify` 的 1.0.0、1.0.1 和 `vscode-uri` 的 3.0.8、3.1.0 各有两个候选，故列 72 行。70 行有同版锁定摘要，另两行比对公开发行件。后两组不声称四个版本都实际出现。必要时保留候选材料并说明差异。
- 核实 72 组的原件声明并搜索归一化连续正文，5 组有匹配，命中的是另外两包所附 Apache 正文。其余 67 组未命中，搜索无法覆盖改排、摘录和内联头。这个数只表示文本搜索的结果。应据每个组件、文件头和实际分发条件复核。
- 可直接确认的例子是 [d3-array 2.12.1](https://github.com/d3/d3-array/blob/v2.12.1/LICENSE) 的 BSD 三条条件与 [3.2.4](https://github.com/d3/d3-array/blob/v3.2.4/LICENSE) 的 ISC 同时出现。两版的作者年份不同，现有 N45 只有主库作者。两版适用文本应并列。类似核对其他 D3、MIT、ISC、BSD、Chevrotain 的 Apache、[DOMPurify 3.2.6](https://github.com/cure53/DOMPurify/blob/3.2.6/LICENSE) 的两条可选路径。后者建议选 Apache 路径并记明选择。
- 再核脚本自带的许可注释，包括 js-yaml、lodash-es 及其自带来源、cytoscape 等。保留必须的作者链与标识。仅为补声明时不重构或替换现有脚本，减小功能回归范围。

### 4.2 解释器、数据和原生依赖

| 位置 | 核对结果及应做的事 |
|---|---|
| CPython 3.13.7 | [官方 SPDX](https://www.python.org/ftp/python/3.13.7/python-3.13.7-embed-amd64.zip.spdx.json) 主件和材料一致。15 项里有 14 项许可字段是 NOASSERTION，指未作断言。按实际模块、[构建取源](https://github.com/python/cpython/blob/v3.13.7/PCbuild/get_externals.bat)、版本标记和原文件再核。保留 N44 的历史及子组件声明 |
| Expat | 清单报 2.6.3。实际 `pyexpat.pyd` 版本标记及同标签 [expat.h](https://github.com/python/cpython/blob/v3.13.7/Modules/expat/expat.h) 指向 2.7.1。保留两个线索，优先按实物匹配的 [COPYING](https://github.com/python/cpython/blob/v3.13.7/Modules/expat/COPYING) 补 Thai Open Source、Clark Cooper、维护者等权利信息。请构建方确认差异，勿改上游记录 |
| mpdecimal 与 HACL | `_decimal.pyd` 有 4.0.0，Windows 工程与此一致，补 [4.0.0 的二条件 BSD](https://github.com/python/cpython-source-deps/blob/mpdecimal-4.0.0/COPYRIGHT.txt)。清单还列 2.5.1，未据此认定为另一份实装。四份 HACL 源文件有共同的 [MIT 文件头](https://github.com/python/cpython/blob/v3.13.7/Modules/_hacl/Hacl_Hash_MD5.c)，含 INRIA、CMU、Microsoft 和贡献者，支持头另核 Apache 路径 |
| Unicode 表 | [15.1.0 数据说明](https://www.unicode.org/Public/15.1.0/ucd/ReadMe.txt)、[生成代码](https://github.com/python/cpython/blob/v3.13.7/Tools/unicode/makeunicodedata.py)与运行时标记相互对照。`idna 3.10` 的两份生成表也指向此版。按原年代和数据来源补相应授权与说明，参考 [Unicode FAQ](https://www.unicode.org/faq/unicode_license.html)。现行在线正文会更新年份，不能直接当作历史文件。ICU 组件另列 |
| CFFI | `_cffi_backend` 中能定位 `libffi_x86_x64/ffi.c`。[构建分支](https://github.com/python-cffi/cffi/blob/v2.1.1/setup.py)与[这份源文件](https://github.com/python-cffi/cffi/blob/v2.1.1/src/c/libffi_x86_x64/ffi.c)对应。补 Red Hat、Ranjit Mathew、Bo Thorsen、Roger Sayle 等原署名及适用头。另核 win64 目标文件和其他编入源。与 CPython 的 libffi 3.4.4 分开 |
| OpenSSL | 运行时的 3.0.16 和 cryptography 的 4.0.3 分开标识，保留适用版权、变更与 NOTICE。相同 Apache 正文可用一份并明确适用对象 |
| 其他运行时材料 | 保留 bzip2、libffi 及 macholib 的现有说明和相应许可选择。记录 libb2、SQLite、XZ、zlib 的出处和具体组件条件。没有交付依据的 Tcl、Tk 不计入实装。不将个别项目的奉献或宽松条件外推到其他库 |
| 移植片段 | `starlette/requests.py` 的解析函数明示改编自 Django 3.1.0。保留原注，并补 [Django 许可](https://github.com/django/django/blob/3.1/LICENSE)与[代码来源](https://github.com/django/django/blob/3.1/django/http/cookie.py)。原文件带有其他项目说明的 Python 片段保持声明关联，勿只留包装层作者 |

三份 Rust 扩展合并得到 150 对名称版本。39 项在二进制有路径，1 项另有直接源码引用，110 项仅为锁定候选。146 项摘要与锁记录吻合。另 4 项没有同版本地锁摘要，已用 crates.io 对应版本的校验值和许可标识复核，均与原件相符，分别为 hashbrown 0.15.4 与 rustc-demangle 0.1.25、0.1.27、0.1.28。四项的实际构建来源仍需说明。定位 268 份声明类文件。路径和源码能证明来源线索，精确静态链接范围仍需编译目标、特性、实际构建记录和补丁说明。实际版本有差异时按目标平台和构建证据更新。

优先补 [asn1 0.24.1](https://docs.rs/crate/asn1/0.24.1/source/LICENSE) 的 BSD 和 [icu_normalizer 1.5.0](https://docs.rs/crate/icu_normalizer/1.5.0/source/LICENSE) 的 Unicode 材料。对其余项也须逐项确认，特别是组合许可、原文件头和适用 NOTICE。`r-efi` 的 LGPL 选择和 `self_cell` 的 GPL 选择都只在候选集合，且有其他许可分支。不能据此推论整个应用要适用这些许可。

### 4.3 页面、托管引用与不确定来源

1. **可直接保留的 SDK**　[Microsoft.Web.WebView2 1.0.3856.49](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.3856.49) 同版的两个托管库及三种架构加载器共五份，另含 N46、N47，两份文本也与原件匹配。保留许可和 NOTICE 原文及调试相关保留条款。不能由通用 NOTICE 反推另外实装了某个库。
2. **另补页面组件**　[dom_json.js](https://github.com/r0x0r/pywebview/blob/6.2.1/webview/js/lib/dom_json.js) 保留 Alex Zaslavsky 的 2013 文件头及 [2014 的许可原件](https://github.com/azaslavsky/domJSON/blob/1ebdaf47e8229eac2ec2e7c98660fe724594afd0/LICENSE.md)。[兼容脚本](https://github.com/r0x0r/pywebview/blob/6.2.1/webview/js/lib/polyfill.js) 中 Native Promise Only 0.8.1 与候选比较有 318/319 个非空行相同，另有注释拼写差异，按 [Kyle Simpson 的说明](https://github.com/getify/native-promise-only/blob/519d1cddb1128e3c51e93f5f4ec03460c42b51e9/README.md)补对应 MIT。symbol-es6 0.1.2 有 526/526 个非空行相同，保留 Rousan Ali 2017–2018 的原头并核对[原始许可](https://github.com/rousan/symbol-es6/blob/0d33ba8a3830f5f97421f2963891421edf5f6332/LICENSE)的 2017 记录。不能把相近版本写成未经修改的逐字节原件。
3. **仍需追溯**　兼容脚本起始 1–69 行的出处、两个 `WebBrowserInterop` 库的构建来源尚不充分。两份库与前项 SDK 分开核实。[脚本选择](https://github.com/r0x0r/pywebview/blob/6.2.1/webview/util.py)与[后端入口](https://github.com/r0x0r/pywebview/blob/6.2.1/webview/platforms/winforms.py)显示旧后端使用条件。同一安装文件的既有受控加载记录显示，Edge Chromium 和 MSHTML 都读入这两个脚本，前者只将 domJSON 拼入，后者还拼入 polyfill。该记录没有打开真实窗口。即使未拼入，仍应核实随包文件的分发条件。若决定剔除，先证明确实不影响导入和回退，再测启动、渲染、组件诊断及升级。不能据此删掉正常路径需要的 domJSON。
4. **托管依赖**　`Python.Runtime.deps.json` 的九个引用对应 NuGet 内容摘要均一致。使用 NuGet.Packaging 的 GetContentHash 口径，区别于原始包字节摘要。未发现对应的同摘要单独 DLL，不据此排除生成代码或内嵌片段。[Python.Runtime 工程](https://github.com/pythonnet/pythonnet/blob/v3.2.1/src/runtime/Python.Runtime.csproj) 还有 [Lost.Compat.NullabilityAttributes 0.0.4](https://www.nuget.org/packages/Lost.Compat.NullabilityAttributes/0.0.4) 源码引用，九个特性类名与程序集类型记录吻合。建议保守补 2021 Victor Nova 的 MIT，并核实最终编入。`clr_loader` 两架构库未见另列资源，按[工程](https://github.com/pythonnet/clr-loader/blob/v0.3.1/netfx_loader/ClrLoader.csproj)复核 NXPorts 1.1.0 导出工具和条件引用，不把工具一概视为发行件。
5. **元模式**　[包装库](https://github.com/python-jsonschema/jsonschema-specifications/blob/v2025.4.1/README.rst)的 [MIT](https://github.com/python-jsonschema/jsonschema-specifications/blob/v2025.4.1/COPYING) 已在。六代 20 份文件的 Git 文件标识全部与 v2025.4.1 对上。按文件各自标识去规范站复核，3 份字节相同，14 份词汇表差异在 `$vocabulary`，另 3 份涉及属性定义。差异在包装库对应版本中已存在。按标识追踪来源，包含放在 2020 目录的 2019 格式词汇表。结合[规范仓库声明](https://github.com/json-schema-org/json-schema-spec/blob/main/README.md)、[仓库许可](https://github.com/json-schema-org/json-schema-spec/blob/main/LICENSE)和[规范文本中代码提取条件](https://json-schema.org/draft/2020-12/json-schema-core)核实具体来源和适用代际，不将后者直接套用于所有 JSON 文件。
6. **pywin32 311**　保留 Win32、COM、Enthought、Motek、Cisco 原文。Enthought 只确认到上游快照，仍核移植来源。另核 [win32rcparser](https://github.com/mhammond/pywin32/blob/8b328dffac71b7afaf2d72f47c4048f27a32f6c8/win32/Lib/win32rcparser.py) 和 [netbios 的示例来源](https://github.com/mhammond/pywin32/blob/8b328dffac71b7afaf2d72f47c4048f27a32f6c8/win32/Lib/netbios.py)。原轮包里 adodbapi 和 Pythonwin 各有独立声明，当前交付树未带相应目录，若扩展选入范围再明确覆盖。

## 5. 程序、品牌、账号和在线服务分别核实

核对时间为 2026 年 12 月 31 日（UTC+08）。网站可能更新。固定版本以实际发行件、条款生效日和具体用户的协议为准。无论个人、企业还是公开提供，均应确认支持地区、账户与组织政策、实际用途和可发送材料。第三方账号授权不会随安装包转让。

### 5.1 Codex

- **已确认**　工作台引导用户自行取得 0.177.3 原件并完整导入。根据 `workbench/desktop/member_command.py`，受管模式使用 `codex exec`、只读沙箱和 JSON 输出。[官方非交互运行](https://developers.openai.com/codex/noninteractive)有脚本和持续集成用例，[登录说明](https://developers.openai.com/codex/auth)覆盖本机 CLI 的本人登录。[此标签许可](https://github.com/openai/codex/blob/rust-v0.177.3/LICENSE)为 Apache-2.0，并有[独立 NOTICE](https://github.com/openai/codex/blob/rust-v0.177.3/NOTICE)和其他来源。发行件中语音目录另有八个声明类文件，包括 LGPL-2.1 文本。保留原件结构。
- **仍需决定**　[个人使用条款](https://openai.com/policies/terms-of-use/)限制共享账号、自动抽取数据或输出等行为。需按实际用途区分本人启动的官方脚本、工作台持续收集与转供结果、向他人提供服务。不能仅凭非交互命令可用就认定所有用途获准，也不能由概括性限制直接认定官方脚本用例一概不可用。正式开放前核实适用计划、管理策略、结果留存和跨服务转交。
- **方案**　现阶段维持外置和用户本人授权。企业或终端用户产品按[商业协议](https://openai.com/policies/services-agreement/)核实 API 集成和实际采购权益，避免账号共享、转售登录或密钥。需要更深集成时另评[官方平台接口](https://developers.openai.com/blog/codex-as-a-platform)，按[品牌指南](https://openai.com/brand/)复核呈现方式。现有 CLI 授权与为工作台自建登录入口分开评估。

### 5.2 DeepSeek Harness

- **已确认**　0.3.0-rc.2 的 [Windows 发行记录](https://pypi.org/pypi/deepseek-harness-runtime-bin/0.3.0rc2/json)和 [MIT 许可](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.2/LICENSE)可定位，轮包内另有第三方声明。保持完整导入。此前签名检查为未签名，不能把手动验证的摘要写成发布者签名。`dsh-headless-auth.patch.yml` 只启用三项配置，和[该版本的官方凭据说明](https://github.com/deepseek-ai/deepseek-harness/blob/dsh-v0.3.0-rc.2/packages/bundle/headless/README.md#credentials)相符。受管运行使用 headless、独立工作目录和工具策略。
- **需要核实**　[Harness 用户协议](https://www.deepseek.com/harness/terms-of-use/)（2026-09-27）第一、三、四部分涉及 SDK、第三方工具、不可转让的使用权及保留权利。核实 CoAgent 提供的官方入口、名称和链接、真实账号调用及协作转交的范围，超出明示授权的部分需取得相应书面许可。公开传播输出前核实内容并清晰标明 AI 生成。对输入的权利和保密限制另据[隐私政策](https://www.deepseek.com/harness/privacy/)及协议核实。
- **方案**　继续用户取得原件、独立登录及按项目启用的模式。预发行版本与账号资格、商标使用和用户资料范围分别留决策。普通文本 API 协议不能替代这项判断。缺依据时暂停对应开放，不把预登录环境交给其他人。

### 5.3 Grok Build

- **已确认**　工作台关联用户持有的 1.0.77 可执行文件，核实路径、摘要与版本，未把该程序放进安装树。受管运行使用提示文件和流式 JSON。[官方脚本说明](https://docs.grok.com/build/cli/headless-scripting)说明了无界面用法。[当前公开仓库许可](https://github.com/xai-org/grok-build/blob/main/LICENSE)不能单独证明历史 Windows 二进制和其中第三方代码的再分发权。
- **需要核实**　[个人服务条款](https://spacexsi.com/legal/terms-of-service)（2026-10-27）及[可接受使用政策](https://x.ai/legal/acceptable-use-policy)涉及许可、输出与品牌、未经授权的自动访问等限制。对照[品牌指南](https://spacexsi.com/legal/brand-guidelines)检查含 Grok 生成材料的发布或分发位置。示例用语为 “Written with Grok”。其中单一模型名标签是否足够，须按实际对外呈现和适用条款确认。
- **方案**　保持关联方式。分别查普通答复、历史、导出或转交、负责人混合总结中实际含 Grok 材料的情况。准确标出贡献，不把多人结果归给一方。核查个人自用与对外分发的区别。企业组合服务按[企业协议与订单](https://spacexsi.com/legal/terms-of-service-enterprise)核定实际许可和责任。不以单机资格推定可托管或分销。

### 5.4 DeepSeek API 普通文本对话

- **已确认**　[开放平台协议](https://cdn.deepseek.com/policies/zh-CN/deepseek-open-platform-terms-of-service.html)（2026-04-29）第 1.1 条说明面向内外部终端用户的下游应用路径。`workbench/api_chat/provider.py` 在本机后台按[官方 API](https://api-docs.deepseek.com/zh-cn/)请求模型目录和聊天接口。当前实现采用使用者自带密钥，可选通过 `workbench/api_chat/vault.py` 存入 Windows 凭据管理器。
- **具体争点**　同一协议第 2.4 条涉及密钥在浏览器或其他客户端代码中的暴露。`workbench/web/page.py` 的隐藏输入框收取用户输入，页面脚本将值交给本机后台并清除字段。当前路径没有把发布方公用密钥预置到页面，但脚本在提交时能接触用户输入。清除操作不能证明所有内存副本已消失。本轮未使用密钥，也没有证据表明发生了泄漏。
- **方案**　先按真实产品形态核实自带密钥和下游服务主体的适用解释。若不能满足要求，可先评原生受控输入、受保护的本机存储和后台按不透明标识取用，网页不接触明文。此方案仍需核准。若条件要求仅服务器保管，再独立评估运营方后台、费用、数据与密钥托管，不在本需求默认引入云代理。按第 3.1–3.7 和第 5.2–5.3 条结合实际身份核对约定、数据处理、内容管理、标识、适用手续及品牌。不要把所有本机自用者自动视作运营方。

### 5.5 共用交接与可选服务

| 场景 | 保持与核实 |
|---|---|
| 共用项目和成员交接 | 用户给本机工具授予文件权限，仍需判断项目内容、历史和协作成果能否发给对应厂商。把每条路径涉及的用户输入、所选历史、适用规范、文件内容、工具参数和其他模型输出列明。确认必要范围、接收方、保留与删除、个人信息、商业秘密、组织限制和提供结果的标识。角色更换不能抹去原有限制 |
| Git、GitHub CLI 和 GitHub | `workbench/delivery/reader.py`、`remote_auth.py` 与 `actions.py` 有外置程序和 API 路径。未见安装包捆入 git、gh。[Git](https://raw.githubusercontent.com/git/git/master/COPYING) 和 [GitHub CLI](https://github.com/cli/cli/blob/trunk/LICENSE) 的许可分别核实。另按[服务条款](https://docs.github.com/en/site-policy/github-terms/github-terms-of-service)与[接口规则](https://docs.github.com/en/rest)核对仓库、组织政策、权限和操作授权。本次没有执行交付 |
| WebView2 和 Windows | 保留同版 SDK 条款和原有系统组件检测。Evergreen 运行时单独提供。若改成随包分发运行时、引导程序或固定版，再按[微软分发说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)单独核实来源、更新及再分发条件 |
| 工作台本身 | 项目自有代码、应用图标、名称、最终用户许可、签名和渠道由项目所有者核实。图标与项目输入同摘要，只能确认对应关系。未经项目权利审查，不据此对外授予整个产品的许可 |

### 5.6 形成可确认的服务决定

每端分别记录六类信息。第一，谁发行、谁持有账号、使用地区、版本与套餐。第二，适用条款的生效日、具体约定、书面确认或可重查来源。第三，获取外部程序、登录、非交互调用、项目工具、输出处理和跨成员转交的准确范围。第四，哪些数据可以给哪个厂商，如何告知和限制。第五，界面、发布材料、对外输出的品牌、署名和标识要求。第六，决定人、时间、批准或暂缓范围，版本、产品用途或条款变化时重核。一个服务未决，应明确会影响哪些场景，不能把可用性测试写成合同许可。

## 6. 安装包调整方案

**建议先整理材料和取舍，再集中构建。** 已可确定需更新随包声明。暂时没有充分证据要求全面换依赖或重新设计安装程序。是否需要修改业务代码，取决于冲突许可、交付方式、密钥处理和输出标识四类决定。

| 方案 | 收益 | 代价与触发条件 |
|---|---|---|
| A　沿用一份补充声明，优先 | 保留运行时原文、各包声明、Mermaid 主库原文及 N46–N51。把需要新增的作者、许可、原件定位、适用模块、变更和源码取得说明集中到 `THIRD_PARTY_NOTICES.txt` | 改动小，仍须更新构建摘要、清单及覆盖测试。长度增加时增加目录和组件对应表。没有授权的材料仍需单独解决 |
| B　单设许可目录 | 更便于独立更新、阅读和按模块分组 | 新顶层文件当前不在准入范围。若原文组织、查阅或体量确实有需要，再改打包及维护白名单，复核升级、卸载和回退 |
| C　改交付、调整入口或替换依赖 | 可以处理声明文件解决不了的问题 | 仅在授权、保护条款、品牌、密钥处理或来源核实有明确结论后实施。记录收益及被影响的功能，另行确认需求并扩大对应回归 |

### 6.1 静态体量与构建约束

`tools/build_standalone.py` 在构建前统一换行为 LF，核实声明的 SHA-256。现有 12,545 字节，摘要 `f8929f8b2d1a91453f2d091f2c60c75b2d58d2d3a852c433d27058702c180495`。`workbench/desktop/package_layout.py` 给应用类文件的限制为单件 12 MiB、合计 40 MiB。构建后改文件会破坏完整性，不能通过直接修改已安装目录交付。

测算仅覆盖 72 份脚本候选原文和 268 份 Rust 声明类文件，原字节合计 1,553,022。若不去重，原声明加上述文本为 1,565,567 字节，应用类别由 5,134,769 增至 6,687,791 字节。若只合并逐字节相同的文本，340 项共 114 份不同原文，合计 334,586 字节。两种情况均低于上述限制。计算未含其他补件、目录、行尾转换、补丁、源码及新增说明，不是最终安装包大小预测。相同原文仍逐一对应组件和作者，不把所有候选当成选入清单。

### 6.2 实施时的验收办法

1. 按组件、版本、平台、来源地址和原始摘要绑定实物与许可。记录交付文件、原文位置、作者、适用条款、选择理由、改动、取得源码的方式、核实人及日期。只去除字节相同的重复正文，保留每条反查关系。原件与换行归一后的比较分别记录。
2. 先判断是否实际进入该构建。直接选入、源码移植、静态链接、生成物、仅工具、可选和未确认逐项区分。未确认的组件不自动计作符合。选择替代软件或删减文件时重建依赖和来源清单。锁文件或官网现在的最新版均不能单独确定实装。
3. 核准后更新构建固定摘要，保留 `tests/unit/test_desktop_standalone.py` 现有缺失、篡改及原段落保护。增加不同版本同包、重复正文不同权利人、丢作者、条款漏项、必需 NOTICE、MPL 源码不可用、强制选择未记录和未知版本的反例。不要只检验一串摘要相等。
4. 单次生成新候选。重新核对封装、清单、分类限额、完整性与源文件差异。确认已有许可和其他文件未被意外删除，受管程序仍未被捆入，未改变的程序文件按清单复用证据。安装后可离线读取声明，源码可按承诺取得。
5. 若只动声明、版本和构建校验，验证打包拒绝缺件、标准用户离线安装、取消升级、手动升级、历史与原登记保留、退出重开和声明可访问。无需重跑未变的三端问答、文件操作或 API 计费调用。若涉及界面、外部程序、凭据、加载器、许可约定或文件准入，再分别补受影响的启动、渲染、授权、回退或用户决定。按真实差异冻结复测清单。
6. 生成前保留原候选和测试样本，记录新旧身份、材料来源和结论。新候选核验失败时停止交付，使用原隔离样本分析。保留失败记录。不得通过覆盖旧候选、修改旧证据或对真实库降级来处理。

## 7. 与其余验收的关系

### 7.1 A3 只建议免去真实缺失系统这一段

[微软说明](https://learn.microsoft.com/en-us/microsoft-edge/webview2/concepts/distribution)说明 Windows 11 通常预装 Evergreen WebView2 Runtime，也建议覆盖组件不可用的环境。系统常带运行时，安装包仍依赖加载器、运行时检测和实际渲染。缺失、损坏和渲染异常是不同情况。

建议把 A3 的取证说明改为下段，待纳入正式标准再按例外归档。

> 本轮以支持范围内已带稳定版 WebView2 Runtime 的 Windows 11 x64 为真实安装环境。保留已有组件不重复安装的实测和安装包损坏、加载器损坏、运行时缺失、取消、复查、渲染失败的受控验证。原生缺失环境中的取消、补装、复查和实际渲染列为本轮未实测的例外，不为此卸载系统组件，不计为实测通过。日后支持精简镜像、调整运行时分发方案或变更相关启动路径时复评。

旧版受控记录 61 个检查点，另有 3 个独立观察，已有正常环境的实测依据。`components.py`、`maintenance.py`、`shell.py` 与 x64 加载器在 0.4.16 r15c 和 0.4.20 r19 间逐件一致。没有进行本轮真实补装。

另记诊断文案。读取登记被拒，或没有登记同时版本查询返回其他错误时，两个既有样本返回 WV-RUNTIME，均未打开下载页，但提示“已登记”超出了可确认事实。建议改为“无法确认 WebView2 可正常加载，请检查系统组件后重试”。第三个样本返回 ready，探测可用不等于实际渲染成功。此处仅记录提示准确性风险，不因拟免去实机补装而删除。若修改，补这三个受控样本和正常、确实缺失、加载器损坏的分流。

### 7.2 A30 只留原三室的 Codex 查看

A13 物料尚有缺口。本轮仅核对原证据。原 0.4.16 r15c 重启后的检查中有 8 个对话、31 条消息，切换前后计数一致、没有发消息，原权限未改。三室和成员切换的原有观察一致，另有九组受控样本。DeepSeek Harness 和 Grok 当时可用。Codex 当时受官方地区提示影响，旧消息可见不能证明已核实本次身份。

`workbench/web/page.py` 整体已有变化。比较两版的 `receiveMembership`、`renderRoomControls`、`saveRoom` 和 `updateComposer` 四段，统一换行后相同。`member_command.py`、`web_store.py` 等有其他改动。片段相同只能支持沿用相关历史观察，不能替代实机身份变化后的检查。

| 原对话 | 持久化上限 | 之后核对什么 |
|---|---|---|
| 2 · 开发 | 跟随项目（读写） | 核对项目与成员实际可用权限。单选有读写资格的 Codex 时不应仍受多选提示限制。普通多选仍只读。没有限制提示本身不能证明能写 |
| 4 · 检视 | 只读 | 选择 Codex 后显示本次只读，往返切换仍一致 |
| 5 · 讨论 | 无文件工具 | 选择 Codex 后不提供文件工具，不因前一个对话读写而放宽 |

后续只有在原样本能正常完成受支持的官方授权、本人同意原项目授权时，才在该样本核对上述三室。记录原对话数和权限、当前成员、单选与多选提示，恢复原选择，核对计数没有新增。不要在空白项目或不同机器的新对话里替代这一项。无需再问另外两端，登录期间不截图，结果截图不含账号或项目私密内容。

### 7.3 A21 和 A13 签收

保留用户指定的最后一步。在本人方便、有受支持的本机测试环境时再做单独 Codex 断网发送、退出、恢复网络后核实没有重新派发，再手动提交不同新题。不得用已登录的日常项目代替独立样本。本次没有启动该测试。

按原 41 项记录，37 项已有分项依据，A3、A13、A21、A30 四项仍列未决。即使后续正式采纳 A3 例外，也要保留未实测说明。A13 可先完成许可与服务范围核实，其他必要项齐备后才作整项签收。不能因 A13 最终签收依赖 A30，就要求先签收 A13 才能做 A30。A25 与 A27 按既有记录复用，不因本次材料核实重复执行。

## 8. A13 隔离整改授权与交接

### 8.1 目的与范围

用户在预审后明确要求“先在隔离环境进行 A13 的整改吧，优先解决 proxy_tools 的许可冲突，再集中补齐随包材料，统一生成新的候选版本，只复测受影响的部分，验证完成之后再进行一次独立检视，记得截图并更新验收报告，还是不动主项目和真实数据库”。沿用[需求 R8、A13、§8](../requirements/DESKTOP_FIRST_RUN_REQUIREMENTS.md)。本轮判断新安装包能否消除有争议的源代码并提供可复核的第三方材料。依赖版本和原件需能从包内定位，保留必要的作者、条件和变更说明。现有功能、正式判据与用户数据边界保持。仅处理软件随包交付问题，不扩大服务或对外分发许可。

独立版的新安装树不得含有争议模块、其元数据、活动导入或依赖声明。上游源码安装路径按原有方式工作，不替换本机依赖。完整性检查不得放宽。按五个属性、正常及异常加载、旧版识别、取消、升级、重开、逐件比对和声明损坏检查收集证据。以本节与 §2–6 记录为依据回到方案设计。已核实来源、可保守补入的候选和无法判定的实际编入范围分开。声明无法证明的使用权仍交项目所有者与适用协议核实。

### 8.2 拟改位置与选择

- [设计 §25](../design/DESKTOP_FIRST_RUN_DESIGN.md#25-独立版依赖与声明)拟增独立版构建选择及材料核对方案。上游[合并记录](https://github.com/r0x0r/pywebview/pull/1872)已有模块级属性方案。使用 [PEP 562](https://peps.python.org/pep-0562/) 和固定 6.2.1 发行物中现有的五个取值函数。只在组装时去掉专用依赖，给固定的初始化脚本和 METADATA 做有标记的变换。原授权保留。避免替换整个运行库或引入其他代理框架。旧版清单中的路径必须仍能验证，旧版已部署副本的来源风险不会自动消失。
- 采用 §6 方案 A。保留现有 SDK、pywin32 与其他组件原文，移除仅用于解释原冲突模块的段落。将适用的许可、署名、组件和版本、源码地址、修改、选择及附加条件合并到现有声明。对不能证明实际链接的候选另列。重复正文按原文对应，保留每条出处。缺件在构建或受影响的检查里发现，不扩大运行时文件白名单。暂不改交互、不在安装器中代用户接受条款。
- [验证记录 §33](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#33-独立版来源整改)拟增构建、测试、原件和差异、实际打开与复用依据，检视反馈后补结果。[阶段状态](../requirements/tracking/REQ-020.md)及两处入口按进度同步。原验收记录继续有效的依据逐项核对。未改的模型、权限与真实 API 不重复调用。A3 的建议、A21 与 A30 按 §7 保留，不提前关闭。
- 本轮批准的是隔离整改、打包、验证及独立检视。未授权合入或发布。案由和方案具备进入设计的条件。合同、外部分发的批准和缺失的真实环境证据仍属未决。

### 8.3 第二十版核对结果

采用 §8.2 的固定版本适配。在新包移除 P18 和 N48，不替旧来源推定许可。合成安装、回退、卸载及重开核对完成。旧版独立保留。对 [补充声明](../../THIRD_PARTY_NOTICES.txt) 的原件、版本、选择、额外条款和获取路径做了正反核对。落地位置见[设计 §25.4](../design/DESKTOP_FIRST_RUN_DESIGN.md#254-实施差异与维护)，分项证据见[验证 §33](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#33-独立版来源整改)。原 §1–7 的“缺”“待补”按 0.4.20 解读。

| 预审处置 | 对应结果 |
|---|---|
| 原模块许可冲突 | 新独立包不再分发该实现。旧开发入口、旧安装及回退副本须单独管理。 |
| 已定位的补件 | 已纳入版本、出处、许可、署名、适用的补充通知和明确的选择。两项 Rust 源码与证书集留有核过的取得路径与归档。具体二进制的上游补丁情况另核。 |
| 不能从实物确认的部分 | 保留构建引用和不确定版次标识。需上游提供编译清单或源文件沿革的项目，不能以附上相近许可结案。 |
| 外部使用 | §5 的服务边界保留。实际主体、分发协议、Windows 附加条件、凭据使用模式、标识与服务范围另行确认。本轮不引入任何在线变更。 |
| 原验收缺项 | 按 §7 保留真实缺口及例外建议。A13 最终签收仍依赖其余必要项。 |

**后续接手**　归档新候选与可核对的对应源码。交由非作者检视累计差异。未获得足够依据前仅作受控测试。发布决定按 U5 另行办理。

### 8.4 首轮检视后的补件

首样 r20 仅保留内部比对。按原授权修订后统一核对 r20b，未增加产品功能或重新运行模型。§6.2 是当时建议。本轮独立文件按原字节交付，新增文本按解码、换行与行尾空白规范化后的摘要归并，原始摘要和对应关系不丢弃。

补充了 295 处 Rust 文件摘录、94 处脚本摘录和 27 处改编或引用参考。P06、P07、P29、P37 指向随包原注。J59 的 [JamaJS](https://github.com/dragonfly-ai/JamaJS) 改编出处和修改说明按实际源文件保留。J58、J59 另保留 RandomSeed 的 [答复](https://stackoverflow.com/a/19303725)和[修订线索](https://stackoverflow.com/posts/19303725/revisions)。按[站点许可说明](https://stackoverflow.com/help/licensing)分别引用 2013 年与 2018 年版本的 CC BY-SA 3.0、4.0 文本。短片段所用修订、是否适用与覆盖范围尚待核，未推定项目整体许可。对外分发前核实具体归属与使用方式，必要时替换受影响部分并重测渲染。

[设计 §25.5](../design/DESKTOP_FIRST_RUN_DESIGN.md#255-源文件归属与维护检查)和[验证 §33.5](../verification/DESKTOP_FIRST_RUN_FEASIBILITY.md#335-检视退回与复查)分列保护措施、检视退回、修订证据和复用边界。早期处置记录按当时版本解读。A13 整体及发布条件仍未签收。

## 变更历史

| 时间 | 版本／议题 | 原状态或决定→新状态或决定 | 原因与证据 | 提出／决定者及来源 | 影响范围 |
|---|---|---|---|---|---|
| 2026-12-31 11:57:01 +08:00 | 0.5 | 0.4 → §8.4 源文件补件 | 首样检视与原档、源码映射补查 | 用户授权，Codex 记录，本机时钟 | A13，保留原预审及对外条件 |
| 2026-12-31 11:04:44 +08:00 | 0.4 | §8 授权 → §8.3 实施结果 | 同包实物、补件与差异保存 | 用户授权，Codex 记录，本机时钟 | 保留原预审与未确认范围 |
| 2026-12-31 10:07:57 +08:00 | 0.3 | 预审 → 授权隔离整改 | §8 用户原意、上游变更和范围核对 | 用户授权，Codex 记录，本机时钟 | R8、A13、D1–D6 |
| 2026-12-31 02:56:06 +08:00 | 0.2 | 范围草案 → 增列逐包核实、服务场景、处理选项和 A3 例外建议 | 候选逐件核对、上游原文和用户补充意见 | 用户提出，Codex 核对，本机时钟 | REQ-020 A13、U6，未改生效判据 |
| 2026-12-31 01:59:06 +08:00 | 0.1 | 无 → 建立调查范围和取证依据 | 用户要求逐项核实，按原验收基线核对 | 用户提出，Codex 整理，本机时钟 | REQ-020 A13、U6 |
