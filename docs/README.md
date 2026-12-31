# 文档索引

本文件是**文档的唯一定位入口**：说明各文档写什么、什么时候看，以及它们之间的边界。新增、改名或调整文档角色时更新本索引及受影响的引用；活跃文档开头保留回指本文件的入口。冻结归档不补回指、不改正文。

## 1. 按角色分类

| 文档 | 写什么 | 什么时候看 |
| --- | --- | --- |
| [`README.md`](../README.md) | 面向读者（纯文本入口）：项目介绍、下载、反馈、版本对比与项目主页链接 | 了解 X 系列是什么、怎么获取 |
| [`site/`](../site/index.html) | 面向读者（GitHub Pages 静态主页）：图文版本对比、排版交互演示、收录进度（`catalog-data.js`）与阅读指南 | 维护项目主页内容，或新书入库／更新收录状态后同步书目数据时 |
| [`AGENTS.md`](../AGENTS.md) | 常驻核心边界与强制入口：项目定位、交互职责、系列编号、数据流、写入与版本控制边界 | 每轮在场；按任务读取其指向的执行正文 |
| [智能体资料访问与受阻说明](agents/reference-access.md) | 原文与外部材料的定位、可生成输入的恢复、证据覆盖及向使用者解释受阻；按角色准备资料 | 原文核对、外部证据／材料缺失或工具环境受阻时 |
| [EPUB 内容维护流程](agents/content-maintenance.md) | 内容修改的环境分支、写前／写后同步、门禁与本地提交步骤 | 修改任何 EPUB 内容前；只读问答不触发 |
| [克隆与运行环境配置](agents/environment-setup.md) | 轻量化克隆、`.venv`／`.venv-vector` 安装、ROCm GPU 验证与无日文参考起步 | 首次克隆、配置 Python／GPU／外部软件或准备只读日文参考前 |
| [工具与文档维护流程](agents/tool-maintenance.md) | 工具行为说明、脚本说明软门禁及复用工具／一次性产物边界 | 修改工具、测试、CI 脚本或规范说明前 |
| [彩插排版维护流程](agents/typeset-maintenance.md) | `typeset/` 模块职责、`.cache/typeset/` 隔离边界、视觉三栏验收与门禁 | 动 `typeset/` 模块、同步彩插文字或无字底图嵌字前 |
| [彩图修嵌与排版规范](typeset-typography-spec.md) | 全系列 `S1`–`S6` 彩插字体、标点/注音微调、矢量框与 ExtendScript 约束 | 彩插重嵌调字、写无字底图方案或改 `typeset/jsx/` 时 |
| [`typeset/README.md`](../typeset/README.md) | 彩插排版模块目录、环境配置与 `patch_text`/`plan_runner`/`deploy` 命令速查 | 使用或调试 `typeset/` 工具前 |
| [提交规范](commit-spec.md) | 提交单元、标题、正文字段、业务提交分支、执行核验与对话收尾格式 | 编写、检查或重写提交信息；各 skill 的提交格式只引用本规范 |
| [预发布维护](agents/prerelease.md) | 单卷预发布、[全库检查范围](agents/prerelease.md#全库检查范围)、共享资料归属与转正 | 未限定单卷的文本查询／排查，或维护预发布卷时 |
| [`tools/README.md`](../tools/README.md) | 工具入口、参数、数据流、判定口径与可验证行为 | 运行任何 `tools/` 命令前 |
| [`translation-term-unification/SKILL.md`](../.agents/skills/translation-term-unification/SKILL.md) | 流程：译名／术语统一**怎么做** | 收敛异译、统一角色口癖与专名、裁定敬称与术语分层 |
| [`proofread-review/SKILL.md`](../.agents/skills/proofread-review/SKILL.md) | 流程：批量译文改动**怎么复核** | 复核校对产出、判定误改并回改，完成后直接本地提交；或执行外部译本三方只读对比 |
| [`bw-source-import/SKILL.md`](../.agents/skills/bw-source-import/SKILL.md) | 流程：**日文 BW 源怎么导入** | 把某卷日文源做成工作源、BW 预处理与分页合并、交接给成品生成 |
| [`volume-import/SKILL.md`](../.agents/skills/volume-import/SKILL.md) | 流程：**新书成品怎么生成** | 交稿转成品、新书入库；材料核对与六步原子工具链 |
| [`typeset-text-sync/SKILL.md`](../.agents/skills/typeset-text-sync/SKILL.md) | 流程：**台词/译名修改怎么同步到彩图** | 正文修改命中彩插对白或译名需原地重渲并回流 `EPUB/` 时 |
| [`typeset-from-clean/SKILL.md`](../.agents/skills/typeset-from-clean/SKILL.md) | 流程：**无字底图怎么自动嵌字** | 从无字彩插与日文参考生成可编辑 PSD、成品 JPG 并入库时 |
| [`huijiwiki-maintenance/SKILL.md`](../.agents/skills/huijiwiki-maintenance/SKILL.md) | 流程：**灰机维基条目怎么核对、消红链与撰写** | 依托仓库工作源核对线上条目准确性与完整度、评估红链优先级、新建角色页或补全作中行动时 |
| [插图文字映射表](illustration-text-mapping.md)／[`illustration-text-mapping.tsv`](illustration-text-mapping.tsv) | **中日彩色插图上的文字 ↔ 中日双侧正文物理行号**的对照（576 条数据在 `.tsv`，口径／待重嵌清单／逐卷统计在 `.md`） | 查某张彩页上的字在正文哪一行；当修改命中清单正文／目录标题时同步行位原句并触发联动提醒（重嵌执行由 `typeset/` 承接） |
| [全系列作品对应与收录进度表](work-correspondence.md) | `S0`–`S6` 作品编号、[作品简称](work-correspondence.md#4-作品简称)、台版／日文工作源状态与未收录官方小说清单 | 查卷目、收录进度与底本，或按别称识别作品、确定输出简称 |
| [BOOK☆WALKER 日文简介原文收录](bw-introduction-originals.md) | **BOOK☆WALKER「あらすじ・内容」日文原文**（按 `S1`–`S6` 作品号索引 77 条目，含加粗导语与商品页链接） | 核对或补全各卷 `Introduction.xhtml` 日文参考来源；区分加粗导语与折页正文 |

## 2. 版式规范的分工

`EPUB/` 的版式规约按主题分四份维护；[`AGENTS.md`](../AGENTS.md)「版式规范」一节只留核心不变量与指向这四份的指针，不复制条文。

| 文档 | 写什么 | 什么时候看 |
| --- | --- | --- |
| [EPUB 命名规范](epub-naming-spec.md) | 中日配对的**表头形态**、中文 XHTML 文件名与包装后缀、图片资源命名与引用 | 新增／重命名／配对文件、导入图片、处理历史别名时 |
| [EPUB 结构规范](epub-structure-spec.md) | 固定行模板与 L5／L6 槽位、行对齐原子、标题分层、译注页结构、换页衔接、日文侧规范化、包装页与附录边界 | 改任何 XHTML 结构、合并分页源、修行对齐、写 Note 页时 |
| [EPUB 排版规范](epub-css-layout-spec.md) | 移动端多列分页与插图的 CSS 防御规则及其门禁 | 动书籍 `style.css`、插图分页表现或 Reasily 类阅读器版式时 |
| [EPUB 成品构成规范](epub-artifact-spec.md) | 成品的两种形态、部件清单与**必备性**、书目录名与 `dc:title`／`docTitle` 的对齐、目录条目口径、构成变更的执行前置 | 新增／改名书目录、动 `content.opf`／`nav.xhtml`／`toc.ncx`、补包装页时 |

## 3. 翻译类文档的分工

本索引统一登记文档职责；以下只描述各文件负责的主题，不复制规范条文：

| 文档 | 写什么 |
| --- | --- |
| [翻译规范（EPUB 成品层）](translation-spec.md) | 译文的标点、字形、注音、译注、语义与证据边界，含[日译中人工核对清单](translation-spec.md#日译中人工核对清单) |
| [译名选取规范](translation-name-selection-spec.md) | 一个译名在多个候选之间**怎么取舍**：从俗 → 从官 → 自拟、原语还原防日语中转、外文人名性别化选字 |
| [译名裁定总表](translation-name-rulings.md) | **已经作出过的裁定**：某锚点在多个成立候选间定了哪个、否决了什么、哪些不作统一；§6 为角色说话习惯唯一事实源（本地 CSV 派生说明见 [§12](translation-name-rulings.md#12-角色说话习惯表)），§8 是与灰机 Wiki 译名表的人为固有差异清单，同时作为 `tools/check_translation_table.py` 的**门禁**被机器读取 |
| [角色口癖位置索引](character-speech-occurrences.tsv) | 记录裁定表 §6 已核的日文位置和作品范围。[格式与核验](../tools/README.md#说话习惯表一致性检查) |

选译法的**原则**看前三份；**已决的取舍**看裁定总表；**这次改了什么、改了多少**看提交历史，记录要求见 [提交规范](commit-spec.md)。

## 4. 归档与冻结

| 文档 | 状态 |
| --- | --- |
| [`archive/legacy-changelog.md`](archive/legacy-changelog.md) | 原 `docs/changelog.md`，已冻结归档，**禁止继续编辑** |

## 5. 维护约定

- 本文件**不承载规范条文、裁定结论或工具参数**——那些仍在各自文档中维护，保持单一来源，不在本文件复制。
- 同一规则只在一处写正文，其余处只留指针：常驻边界在 `AGENTS.md`，资料访问、内容修改及工具维护步骤在上表登记的 `docs/agents/` 正文；译文规范以 `translation-spec.md` 为准，版式规范以 `epub-naming-spec.md`／`epub-structure-spec.md`／`epub-css-layout-spec.md`／`epub-artifact-spec.md` 为准，译名选取以 `translation-name-selection-spec.md` 为准，已决裁定以 `translation-name-rulings.md` 为准，机器可判定的词表以对应 `tools/check_*.py` 的常量为准。
- 职责变化只在本索引登记；其他入口保留指针，文件新增／改名时修复受影响的相对链接。工具行为变更更新 `tools/README.md` 合同和对应验证，不在索引复制参数。顶层文档登记与活跃文档回指由 `tools/check_project_docs.py` 机械检查，缺项在 CI 非零。
- 外部规范与译名表的动态定位、版本证据及缺失时的处理统一见 `translation-spec.md`「外部依赖与核验」；角色说话习惯已完全收归 [译名裁定总表](translation-name-rulings.md#6-角色口癖与自称)（本地派生 CSV 说明见 [§12](translation-name-rulings.md#12-角色说话习惯表)）。私人机器路径不写入活跃文档。
