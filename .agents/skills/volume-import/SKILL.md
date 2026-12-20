---
name: volume-import
description: index-X 新书成品生成工作流（交稿 docx＋图片素材＋制作信息＋简介＋日文原文 → EPUB/ 成品）。用于「把某卷做成成品／交稿转成品／入库」：先核对材料，定位并恢复可生成输入，用户材料确缺才索取，齐备前不生成成品，不编造封面、简介或制作信息；齐备后按日文工作源逐行比对中日结构，把取舍写进导入计划，再用原子工具链分别渲染正文、图片、包装页与容器文件，跑门禁、发布并提交。触发词：新书导入、成品生成、交稿转成品、入库、把某卷做出来、volume import。
---

# 新书成品生成（index-X）

文档职责与入口见 [文档索引](../../../docs/README.md)。命令合同见 [工具说明](../../../tools/README.md)，
仓库级规约（编号、表头、固定行模板、写入边界）见 [AGENTS.md](../../../AGENTS.md)，版式条文见 [命名规范](../../../docs/epub-naming-spec.md)、[结构规范](../../../docs/epub-structure-spec.md)、[排版规范](../../../docs/epub-css-layout-spec.md) 与 [成品构成规范](../../../docs/epub-artifact-spec.md)。

录入时先在交稿工作副本中落实[翻译规范](../../../docs/translation-spec.md)和[已有译名裁定](../../../docs/translation-name-rulings.md)，
再按日文工作源对齐段落、空行、插图与注脚。**只动结构**的限制仅适用于第 2 步的对齐操作。
新译名取舍和整卷通校分别走 [术语统一](../translation-term-unification/SKILL.md) 与 [校对复核](../proofread-review/SKILL.md) 流程。

材料或工具受阻时，先按 [资料访问与受阻说明](../../../docs/agents/reference-access.md) 定位现有来源、恢复可生成输入，再由智能体解释仍需补充的最小材料。

## 1. 材料核对（不齐不动手）

成品需要**七项材料**。先定位并恢复可生成的输入；用户独有材料确缺时再集中索取，全部齐备前不生成成品，不编造材料：

| 材料 | 说明 | 缺失时的典型坏做法（禁止） |
| --- | --- | --- |
| 交稿正文 | `.docx`，带 Heading 1 章标题、`\|基文[注音]`、`【*译注：…】`、`【*插图】` | 用上一卷正文凑、自己转写 |
| 图片素材 | 目录，含封面、彩页（Contents／Illustrations）、正文插图 | 用日文原图顶替用户指定的压缩版、漏掉封面 |
| 制作信息 | 制作信息页正文块（L4 起，含「翻译：／校对：／美工：」署名） | 抄上一卷的署名、留空占位 |
| 简介 | 简介页正文块（L4 起：h1 ＋ 空行 ＋ 导语 ＋ 正文段） | 自己写简介、拿后记凑 |
| 作品号与书目录名 | 如 `S4_04` 与 `【S4_04】某暗部的少女共栖 4` | 猜卷号、按中文标题编目录名 |
| 日文原文 | 已同步进 `.cache/epub-work/japanese-text` 的该作品号书目录 | 拿另一卷日文对齐、跳过对齐直接写 |
| 模板书 | 同系列已入库的一卷（取样式表、容器形状与 calibre 元数据块） | 凭空写 style.css／content.opf |

核对命令（缺项非零退出，输出由智能体按下述流程处理）：

```powershell
python tools/import_materials.py --docx 交稿.docx --images 图片素材目录 `
    --info 制作信息.txt --intro 简介.txt --work S4_04 `
    --book-dir "【S4_04】某暗部的少女共栖 4" `
    --jp-root .cache/epub-work/japanese-text --template "EPUB/【S4_03】某暗部的少女共栖 3"
```

**缺项时的动作**：先定位已有资料并恢复可生成项；仍缺交稿、指定图片、制作信息、简介或无法确认的作品身份时，由智能体一次列清所需材料并暂停成品生成，不原样转发工具错误，不用占位图或自拟简介开工。
日文原文缺失时：源还没加工过（只有 BW 分页源）就先走 [日文源导入 skill](../bw-source-import/SKILL.md)；
源已在 OneDrive 日文目录则按 [工具说明](../../../tools/README.md) 的 C1「拉取」同步进缓存，再重跑核对。

另需人工确认（工具不代查）：`python tools/publish_auto.py --only-books "<本次导入的 side/书目录,...>" --dry-run` 显示本次范围的三副本无待发布改动；同书交接按 `AGENTS.md`「共享工作区协调」执行，范围外任务不作为本次输入。

## 2. 六步流程（每步一个原子入口）

| 步骤 | 入口 | 写什么 | 失败怎么办 |
| --- | --- | --- | --- |
| 1 交稿规范化与清单 | `import_docx_outline.py` | 只写显式清单和摘要 | 修正工作副本中的结构问题与核实的规范问题，再生成清单 |
| 2 结构比对 | `import_align_plan.py` | 计划骨架 `plan.json` ＋ 缺口报告 | 章节数对不上 → 交稿或日文源有问题，先查清 |
| 3 正文 | `import_build_text.py` | `<书目录>/OEBPS/Text/*.xhtml` | 行数不齐 → 补计划改动，**不写盘** |
| 4 图片 | `import_images.py` | `<书目录>/OEBPS/Images/*` | 指纹低置信 → 打开图看过再落位 |
| 5 包装页与容器 | `import_build_wrappers.py` | 包装页 ＋ nav/ncx/opf/mimetype/container/style.css | 缺正文或缺图 → 先补前两步 |
| 6 规范化与门禁 | `text_norm.py` 等既有门禁 | 字符级规范化 | 门禁非零 → 按报告修，不许放宽门禁 |

### 2.1 交稿规范化与清单

保留收到的原件。以下命令中的 `交稿.docx` 均指工作副本，TXT 转成的交稿也按同一流程处理。
先用 `--check` 查看段号和疑点，对照原文、上下文与现行规范逐项判断。语义疑点查[日译中人工核对清单](../../../docs/translation-spec.md#日译中人工核对清单)。核对后用修正过的工作副本生成清单和对齐计划。

- **已有明确规则或裁定**：确认适用后在录入时修正，包括标点、字形、单位、译注用语和已有裁定的专名。按日文锚点核实义项，并核对正文、标题与译注中的同一用法。检查器不能自动判定全部译名和语义。
- **需要结合语境判断**：保留合法例外，如「十公里长跑」的项目名、译注引用的日文原词。遇到证据不足、疑似漏译或需要新裁定的内容，列明位置与待确认点，避免批量替换或擅自补译。

常见处理示例如下。

- **重量单位**（[翻译规范 1.6](../../../docs/translation-spec.md#1-标点与字形)）：重量用「千克」，不用「公斤」。对照日文核实数量及约数，先区分 `キロ` 表示重量还是距离。
- **译注中的出处推测**（[翻译规范 3.2](../../../docs/translation-spec.md#3-注音译注与换页成品表现)）：检查行内和独占成段的译注。将 `neta` 按所指写成「名称可能取自……」「原型可能是……」等书面表达，保留推测语气。被注词与正文用字要一致。注内另有全角圆括号时，外层用 `【*译注：…】`，避免注释在内层右括号处被截断。

```powershell
python tools/import_docx_outline.py 交稿.docx --check
python tools/import_docx_outline.py 交稿.docx --out .cache/epub-work/import/outline.tsv
```

工具只读交稿。翻译规范提示按清单的 `idx` 定位，译注序号在每段内从 1 开始。结构阻断项包括没有 Heading 1、
**段内换行（`w:br`）**、注音或译注记号未闭合；提示项包括全角空格、段内制表符、独占成段的译注。
段内换行必须先回交稿拆段——固定行模板一段一行，工具不会替你猜。

第 1、2 步的全部输出参数先按 [工具合同 C2](../../../tools/README.md#c2-导入与交稿往返) 核对路径；目标冲突时调整报告位置后重跑，保全输入材料。

### 2.2 结构比对与计划

```powershell
python tools/import_align_plan.py 交稿.docx --work S4_04 --book-dir "【S4_04】某暗部的少女共栖 4" `
    --out .cache/epub-work/import/plan.json --report .cache/epub-work/import/gaps.txt
```

把交稿按 Heading 1 切章，与日文工作源内容文件一一对应，再按**日文物理行**逐行比对，
输出缺口窗口与建议改动。对齐口径与外部对齐工具的跨语言对齐同形：日文一行＝一个行单元，
中文侧允许 1:2，绝不允许多段日文并成一行；关系词表就是计划里该填的改动：

| 关系 | 含义 | 建议 op | 判据 |
| --- | --- | --- | --- |
| `1:1` | 一一对应 | — | 不动 |
| `1:0`（日文是 `<br/>`） | 日文有场景分隔行、中文没有 | `insert_br_after` | 补在该行之前的正文段之后 |
| `1:0`（日文是 `<p>`） | 日文这段被并进了相邻中文段 | `split` | 按语义边界拆回两段，`into` 必须来自译文本身 |
| `0:1`（中文是空段） | 中文多出排版空段 | `drop` | 插图前后、章末的多余空段 |
| `0:1`（中文是独占译注） | 独占成段的译注 | `note_to_prev` | 挂回上一段后须再核对注标位置（见4.1）；若确认是制作指示则改 `drop` |
| `1:2`／`2:2` | 中文侧多出一行 | `merge_prev`／`split` | 中文多拆的并回上一段；日文两段被并成一段的拆开 |

**纪律**：

1. 本步只动结构。`split` 的 `into` 只能按语义切分第 1 步处理后的原句（最多补一个句末「。」），
   不得改写、增译、漏字。
2. 不为凑行数添加原始作品里不存在的空行或标签；`insert_br_after` 只在日文真有 `<br/>` 时用。
3. 日文原文是只读参考，不修改；不齐的账记在计划里，不记在日文侧。
4. 拿不准的（换序、疑似漏译、制作指示）先问用户或留待后续校对，不要在计划里蒙一条。
5. 计划文件是任务工作产物，放 `.cache/epub-work/import/`，**不提交**；结论由成品与提交承载。

### 2.3 正文

```powershell
python tools/import_build_text.py .cache/epub-work/import/plan.json `
    --out "EPUB/【S4_04】某暗部的少女共栖 4" --apply
```

写盘前逐章比对物理行数：**任何一章与日文不符就整批不写**，非零退出。段落首尾的 ASCII 空格
与不换行空格会被清掉（交稿排版噪声）；段内的全角空格是排版意图（分字、对齐），原样保留。

计划章节 `fname` 填单个 `.xhtml` 文件名，大小写变体也须唯一。正文与显式报告先核对全部目标，报告避开输入材料及书籍目录；路径冲突时修正计划或报告位置后重跑，保留原材料。

### 2.4 图片

```powershell
python tools/import_images.py suggest --src 图片素材目录 --jp-dir .cache/epub-work/japanese-text/【S4_04】…/item/image --work S4_04
python tools/import_images.py apply .cache/epub-work/import/plan.json --out "EPUB/【S4_04】某暗部的少女共栖 4" --apply
```

`dst` 必须带作品号前缀（`S4_04-cover` 形式）；封面／彩页／正文插图在计划里用
`role` 分别标成 `cover`／`illustration`／`body`，正文插图按出现顺序落行。指纹距离大的建议
必须打开图看过后再落位。

### 2.5 包装页与容器

```powershell
python tools/import_build_wrappers.py .cache/epub-work/import/plan.json `
    --template "EPUB/【S4_03】某暗部的少女共栖 3" --info 制作信息.txt --intro 简介.txt `
    --out "EPUB/【S4_04】某暗部的少女共栖 4" --apply
```

生成 Cover／Illustrations／Information／Introduction 四个包装页与 `nav.xhtml`、`toc.ncx`、
`content.opf`、`mimetype`、`META-INF/container.xml`、`OEBPS/Styles/style.css`。
前置是正文与图片都已就位，缺一即阻断不写盘。`--info`／`--intro` 是页面 **L4 起**的内容行
（第 1 行 h1、第 2 行空行占位），由用户素材决定，工具不内置署名或简介。
`--calibre-id` 是可选的 calibre 库号，会写成 OPF 里的 `<dc:identifier>calibre:<号></dc:identifier>`；
**由智能体生成成品时默认不写这一行**（不传 `--calibre-id`，不照抄模板书的号，也不自行编造或索取），
仅在用户明确指定写入某个 calibre 库号时才传入。

### 2.6 规范化与门禁（`G3` 重改动）

```powershell
python tools/text_norm.py --root "EPUB/【S4_04】某暗部的少女共栖 4" --apply   # 或 --staging 处理暂存
python tools/publish_preflight.py --source EPUB --jp-root .cache/epub-work/japanese-text --only-books "chinese-text/【S4_04】某暗部的少女共栖 4"
python tools/check_epub_validity.py "EPUB/【S4_04】某暗部的少女共栖 4" --structural --strict
python tools/check_translation_spec.py --root EPUB --pattern "*S4_04*"    # 审阅本卷完整报告
```

- `publish_preflight.py`（带 `--jp-root`）已一次涵盖字符规范化 0 命中、中日行模板与对齐、健康检查、译注顺序与结构、翻译规范 error 级、术语锚点、整句截断与插图映射核对；若新卷彩图含对白／引文，须同步补入 `docs/illustration-text-mapping.tsv` 正文行位／原句（涉及待重嵌状态或清单时同步 `.md`），并再跑一次预检确认 0 问题。
- **回查第 1 步**：即使预检通过，也要审阅本卷完整的翻译规范报告，含 warning 和 info。检查级别决定工具是否阻断，录入时仍须修正核实的规范问题，不能仅因提示不阻断就留待通校。合法例外按语境保留，无须为清零而改写。
- 交稿有遗漏时回到工作副本修正，更新清单与计划，复核受影响的段号及 `split` 内容，重新生成相应文件并复检。包装页问题回查对应输入。门禁非零时查明原因并重跑，不得放宽门禁。

## 3. 发布与提交

```powershell
python tools/publish_auto.py --only-books "chinese-text/【S4_04】某暗部的少女共栖 4"  # 仅发布本次导入书
```

* 无论单本或跨本，修改范围、依据与验证结果均由提交承载。
* 同步成功后，按 [提交规范](../../../docs/commit-spec.md) 的成品导入分支完成本地提交。
* 预发布制作、独立 worktree 同步与转正按[预发布维护](../../../docs/agents/prerelease.md)执行；正式入库后，同步更新 [全系列作品对应与收录进度表](../../../docs/work-correspondence.md) 与 [`site/catalog-data.js`](../../../site/catalog-data.js)。
* 图片素材、交稿、计划文件等外部输入不进仓库。

## 4. 实测坑位（都踩过）

1. **独占成段的译注与段尾注标位置**：整段只有 `【*译注：…】` 或 `（*译注：…）` 时，直接渲染会多出一行；必须 `note_to_prev`。因 `note_to_prev` 默认只追加到上一段末尾，且部分交稿也会把行内译注统一放在句尾或外层引号之外，渲染出成品后务必回查段尾注标（对照 [翻译规范 3.2](../../../docs/translation-spec.md#3-注音译注与换页成品表现)）：凡解释具体词句的 `<sup>㊟</sup>`，须移回紧跟被注词句之后（整句或整段背景注释除外），避免整批注标停留在 `</p>` 前。
   其中「居中。上下各空三行。」这类是**制作指示**，确认后 `drop`。
2. **插图前后的空段**：交稿常在 `【*插图】` 前后留空段，日文没有对应行 → `drop`。
3. **章末空段**：下一章标题之前的尾随空段 → `drop`。
4. **`<b>` 段内标点**：渲染后跑 `text_norm.py`，加粗段里的标点会被移到加粗外；
   不要为了好看在渲染期手改标签，否则 `check_epub_health` 的 `bold-punct` 会阻断发布。
5. **OPF 的 id 冲突**：manifest 的 item id 不要用 `id-1`／`id-2`（metadata 已占用），
   否则 calibre 报 `DuplicateId`。包装页工具统一用 `id-t{n}`。
6. **引号与注脚**：注脚引用必须是 `<a class="nodeco" epub:type="noteref" href="S4_04-Note.xhtml#noteN">`，
   Note 页条目按正文首次引用顺序排列，已有 id 保持不变；具体规则见 [EPUB 结构规范](../../../docs/epub-structure-spec.md)，`check_note_order.py` 会核对。
7. **全角空格**：段内的 `U+3000` 可能是对齐或分字效果，不要「顺手清理」。
8. **对齐工具不是语义判据**：`import_align_plan.py` 用「汉字重叠＋长度比」替代外部对齐工具的
   多语言向量打分，只为离线可用；语义级复核使用 `check_semantic_alignment.py --strict`，环境按 [工具合同](../../../tools/README.md#克隆后的运行环境) 配置。
9. **插图文件名正确但引用位置互换**：行对齐与单侧健康检查只看图片行存在性，不比较画面内容；
   导入或复核后须用 `compare_epub_images.py` 或视觉对照日文同位置原图确认一一对应（历史先例：`S1_19`、`S3_04` 第三章两张插图曾互换）。
10. **交稿上下标与模板 `nav` 残余**：交稿中的化学式等上下标（如 `HNO<sub>3</sub>`／`H<sub>2</sub>O`）
    渲染后须核验完整保留；生成或复用模板的 `nav.xhtml` 时不得带入杂散裸 `<br/>`（`check_epub_health` 的 `nav-structure` 会阻断）。
