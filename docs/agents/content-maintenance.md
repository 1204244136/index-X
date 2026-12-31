# EPUB 内容维护流程

文档职责与入口见 [文档索引](../README.md)。本文件承载内容修改的执行步骤；写入、共享工作区与版本控制边界见 [AGENTS.md](../../AGENTS.md)。只读原文查询与材料受阻先按 [智能体资料访问与受阻说明](reference-access.md) 处理，不触发本文件的修改、同步或提交流程。

本流程只适用于 EPUB 内容修改。工具和文档改动按 [工具合同](../../tools/README.md) 中的门禁与测试验证，不执行内容同步。

先确认运行环境：已配置外部发布源与同步基线的维护工作站执行正式三副本流程；普通克隆环境按 [克隆与运行环境配置](environment-setup.md) 运行。普通克隆尚未配置外部源与同步基线时，可在 `EPUB/` 本地修改、检查并提交，结果中明确「未同步／未发布」及未完成的日文核验；有日文工作源时仍执行适用的双语门禁。接入发布工作站前按现有冲突流程合并。该分支不适用于已有未发布同步产物的工作站，也不能据此跳过已配置环境的同步。预发布卷的分支、独立 worktree、缓存隔离与转正口径见 [预发布维护](prerelease.md)。

1. **写前同步**：先确定本任务作品范围，用 `python tools/publish_auto.py --only-books "<side/书目录,...>" --dry-run` 核对计划（独占工作区可用 `--from-git`）。若输出「没有检测到需要发布的内容」，即已完成写前核对，**无需空跑第二遍**；仅在检测到有未发布改动或外部更新时再以相同范围执行。单本可用 `--pattern "*S3_09*"`，须确认没有命中其他作品。同步冲突按 [AGENTS 的数据流与编辑边界](../../AGENTS.md#数据流与编辑边界) 逐书、逐文件分析，协作归属按其「共享工作区协调」执行。
2. **分析与写入**：分析优先读缓存；已确认的内容只写 `EPUB/`。新书导入可在显式暂存目录预处理，最终结果必须落到归档；成品生成按 [新书导入 skill](../../.agents/skills/volume-import/SKILL.md) 核对材料，先定位与恢复可生成输入，用户材料确缺时再集中索取，齐备前不生成成品。规范化、修复等写工具默认预览，明确 `--apply` 才写入；暂存模式与路径限制见工具合同。
3. **风险分档与单入口验证**：写盘后直接运行单入口门禁：
   ```powershell
   python tools/publish_preflight.py --from-git
   ```
   共享工作区多任务并行时追加 `--only-books "chinese-text/书目录"` 仅检验本任务书目；普通克隆若无日文缓存会自动按单侧预检执行（要求严格双语时加 `--require-jp`）。该入口内部按 `tools/change_tier.py` 的「**只升不降**」规则自动输出改动风险档位（`G0`–`G3`），并在单次调用内完成容器／资源／单侧体检／**字符级规范化 0 命中**／译注顺序与结构／翻译规范 error 级／中日模板与对齐／术语锚点／整句截断／插图映射双向核对与 `--diff HEAD` 联动提醒（同批涉文档或裁定表／说话习惯表时同步联动检查）。按输出档位仅补跑对应附加核对，不再重复手跑已内嵌的子命令：

   有正文改动时按[裁定与呼应改动复核](../../tools/README.md#裁定与呼应改动复核)核对原文、两版译文与提示。G1 自动查卷内及已登记关系，需另查跨卷同句时加 `--cross-book`。G2、G3 和整卷校对保留跨卷自动检索。提醒不改变发布判定。

   | 档位 | 自动判定边界（只升不降） | 单入口外必做／建议附加核对 |
   | --- | --- | --- |
   | `G0` | 无 `EPUB/` 改动（仅工具／文档／彩插） | 由单入口自动联动 `check_project_docs.py`／`check_speech_habits.py`；改工具另跑定向单测与 `run_tests.py` |
   | `G1` | 单本 1–2 个正文文件、≤ 5 行纯行内文字订正（无结构／模板／注音／大幅改写／嵌套引述） | 无额外阻断命令；**须执行 `[G1 软升级自检]`**：若涉及角色称谓、专名／店名、固定口癖或被后文引用的台词，**人为升格按 `G2` 核查同卷复现**（`rg` 或 `check_echo.py --book <卷>`） |
   | `G2` | 跨卷、> 5 行、≥ 3 文件、注音变动、大幅改写／删减、「我们／咱们」减少且新增其他带「们」的称呼、含 `『』`／多行引号、改 `Note`／`Introduction` 或同批改裁定表 | 必跑 `python tools/check_echo.py --book <作品号>` 排查呼应与术语多译（高频定型加 `--convention` 查全库惯例）。按人称提示核对说话人和实际成员，改 `Introduction` 时核对 `content.opf` 同文简介 |
   | `G3` | 新增删／未追踪文件、容器／OPF／CSS／图片／图片包装页、物理行数增删、L1–L5 槽位或 `<h1>`–`<h3>`／结构标签变动 | 按实际信号补跑 `check_epub_validity.py`（calibre）、`compare_epub_images.py`（核图）、`check_echo.py --book <卷>` 与 `check_translation_spec.py --pattern "*<卷>*"`（审阅 warning 项） |

   - 若预检因 `text-norm` 阻断（含 `bold-punct` 等加粗与字符规则），运行 `python tools/text_norm.py --pattern "*<作品号>*" --apply` 修复后重跑预检即可；加粗口径见 [翻译规范 §1.8](../translation-spec.md#1-标点与字形)。
   - 批量校对产出按 `.agents/skills/proofread-review/SKILL.md` 复核；术语收敛按 `.agents/skills/translation-term-unification/SKILL.md` 执行；通校／重译整批 `rewrite` 里的用词仍须人工对照 `docs/translation-name-rulings.md` 与 `docs/translation-name-selection-spec.md`。
   - **插图文本联动**：命中映射清单时须同步更新 `docs/illustration-text-mapping.tsv`（涉及待重嵌状态或清单时同步 `.md`）并提醒受影响彩图；未命中时的静默口径见 [AGENTS.md](../../AGENTS.md#agent-操作边界)。
   - 检查 `git status`、变更文件数、`git diff --stat` 并抽查 diff。
4. **写后同步**：立即以写前核定的作品范围再次运行 `python tools/publish_auto.py --only-books "<side/书目录,...>"`（独占工作区确认无无关未提交书目时可用 `python tools/publish_auto.py --from-git`），把本次修改发布到 OneDrive，并更新缓存、清单与拉取状态。当前处于 `prerelease/*` 预发布分支时，同步工具会自动阻断 OneDrive 上传，只更新本地缓存与清单；提交「同步」字段如实写「未上传」（见 [工具合同](../../tools/README.md#底层-abc)）。
5. **提交**：单本与跨本修改均按 [提交规范](../commit-spec.md) 在提交信息中描述修改。候选取舍登记 `docs/translation-name-rulings.md`（提交归属见 [预发布维护](prerelease.md#职责分工)）。明显错误订正与规范执行不算裁定。只暂存本任务文件，完成对应环境的验证与同步后直接提交，不 push。新书入库或更新台版修订署名后，同步更新 [全系列作品对应与收录进度表](../work-correspondence.md) 与主页书目数据 [`site/catalog-data.js`](../../site/catalog-data.js)。

拉取、A/B/C 单方向发布、初始设置与全量重建的命令合同见 [工具合同](../../tools/README.md) 的 C1（同步与发布）。
