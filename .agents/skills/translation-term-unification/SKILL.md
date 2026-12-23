---
name: translation-term-unification
description: index-X（某系列 EPUB 档案）译名／术语统一工作流。用于收敛同一日文锚点的多种中文异译、统一角色口癖与专有写法、裁定敬称与术语分层：以日文写法为锚逐点定位、显式映射逐条预检、只改 EPUB/ 行内文字、跑门禁并提交。触发词：译名统一、术语统一、译法不一致、异译、口癖统一、译名订正、敬称统一、术语审计、term unification、translation consistency。
---

# 译名／术语统一工作流（index-X）

文档职责与入口见 [文档索引](../../../docs/README.md)。

本 skill 是**读改译文用词**这一类任务的操作正文。仓库级规约仍以 `AGENTS.md` 为准；译文该写成什么样以 `docs/translation-spec.md`（尤其「五、译名与专有写法」）为准；本文件只写「怎么做」。

术语证据、原文或外部表缺失及工具受阻时，先按 [资料访问与受阻说明](../../../docs/agents/reference-access.md) 定位、恢复与说明；只读词义核对不自动授权术语替换、同步或提交。

## 1. 先分清任务类型

| 任务 | 归属 |
| --- | --- |
| 同一日文锚点的多种中文异译收敛、角色口癖、专名／敬称、术语分层（阵营／侧 这类） | **本 skill** |
| 标点、字形、加粗移出标点等字符级规范化 | `tools/text_norm.py`（有固定规则表，不要手改） |
| 结构、行模板、中日对齐、图片行 | [EPUB 结构规范](../../../docs/epub-structure-spec.md)＋ `tools/check_alignment.py` |
| 错字／病句／整卷重新校对 | 逐条回原文判断，走 `tools/proofread_review.py` 复核口径，不是本 skill |

判据：**改动是否需要一个「日文锚点」才能判定**。需要锚点就是本 skill 的活。

## 2. 六条铁律

1. **以日文写法为锚**，逐点替换。`科学.?势力 → 科学阵营` 式无锚点全局替换会误伤真实的「势力」义项，必须逐条回日文判断。
2. **显式映射 + 逐条预检**：每条映射写死「书籍、文件、行号、原串、新串」；预检要求文件唯一、行号有效、**原串在该行恰好出现一次**。任一不满足 → **整批不写盘**，报出来交人工。
3. **只改行内文字，不增删物理行**，不动标签、属性、注音、资源引用、标题结构；标题语言保护规则见 `docs/translation-spec.md` 5.6；改完中日行数必须不变。
4. **写入落点只有 `EPUB/`**（内容写入的唯一权威落点）。`.cache/` 一律只读，仅用于分析与中日对照。改完由 `publish_auto.py` 回流 OneDrive 与缓存。
5. **任务脚本与映射数据不留仓库**：一次性修订属 `AGENTS.md`「工具与记录的边界」，不新增 `tools/fix_*.py`、`tools/*_overrides.json`。定位／替换脚本放在临时目录，跑完删除；复核与回退用 `git show` / `git revert`。
6. **提交与裁定登记分工**：本次修改事实统一由提交承载，格式见 [提交规范](../../../docs/commit-spec.md)。「什么算裁定」的判据见 `docs/translation-name-rulings.md` §1，本文件不复述。**新增裁定条目必须经维护者确认；agent 只能提出候选与依据，不得自行写入裁定表**。涉及预发布卷的分树修改与共享裁定归属见[预发布维护](../../../docs/agents/prerelease.md)。

## 3. 判定口径

### 3.1 锚点与分层

- 锚点是日文写法；先读裁定与现译名表。语料频次和覆盖率用于发现冲突及估算改动面，不能据此决定候选优劣；取舍按 `translation-name-selection-spec.md`，查独立权威资料。
- 分层锚点按裁定表分别定位；同一行有两个锚点时分别判定，不能因同处一行就套同一个目标译法。
- 角色口癖按对应角色与日文锚点执行；同卷出现带口癖角色时，其余角色或非该锚点处仅在上下文无法快速分辨说话人时才作避险调整，不得无条件全卷或跨卷禁用常见中文表达（判据与边界见 `docs/translation-spec.md` 5.14）。
- 标题命中使用独立人工核对报告，普通正文映射排除 h1/h2/h3；标题确需调整时单独核对原文及题名语境，经维护者确认后映射，并同步目录。判据见 `docs/translation-spec.md` 5.6。
- 译名表是锚点的**默认取形来源**（见 §3.3），但**裁定表已登记的取舍优先于译名表**（判定顺序见裁定表 §3）；译名表没有条目、裁定表也未登记时，才走「日文原文 + 语料统计」裁定，并把结论与理由登记进 `docs/translation-name-rulings.md`。
- 日文锚点写法、查询折叠和逐字引证的规则正文见 `docs/translation-spec.md` 6.5。核注音／码位时读取原始 BW 分页源；缓存是工作产物。

### 3.2 检索时的三个必守口径

- 全库检索和计数按[全库检查范围](../../../docs/agents/prerelease.md#全库检查范围)选书。
- **剥离标签先剥 `<rt>`**：`<ruby>魔術<rt>まじゆつ</rt></ruby>サイド` 若只去标签会变成 `魔ま術じゆつサイド` 而**漏检**（`xhtml_text.text_of` 就是只去标签的那种，用它之前必须先剥注音）。这个口径 bug 曾导致「科学阵营」改完而「魔法阵营」漏改 31 处。
- 证据强度与风格化行的准入按 `docs/translation-spec.md` 5.4／5.5；先标记跳过范围再产出映射，不把短词或刻意风格自动当异译。


### 3.3 锚点数据源

按 `docs/translation-spec.md`「外部依赖与核验」动态定位译名表与 BW 原始源，并在工作报告记录版本／哈希；译名表默认在当前用户的「下载」文件夹查找（`Data_Translation*.xlsx`），**找不到或候选不唯一时提醒用户**，不得静默改用其他来源。读表字段通常为 `Base_Ori`、`Ruby_Ori`、`Base_Trans`、`Ruby_Trans`、`Type`，以当前表头为准。角色说话习惯统一维护在 `docs/translation-name-rulings.md` §6，本地 7 列 CSV 由钩子或 `python tools/check_speech_habits.py --export` 自动生成至 `.cache/character-speech-habits.csv`，说明见 [译名裁定总表](../../../docs/translation-name-rulings.md#12-角色说话习惯表)。

口癖类任务先查说话习惯与已裁定条目。线上魔禁维基的 [译名表](https://toaru.huijiwiki.com/wiki/Project:%E8%AF%91%E5%90%8D%E8%A1%A8) 可帮助定位词条，但它与项目表共享来源，不能作为候选取舍的独立证据。Wiki 文件由站点维护，本仓库不保留副本或部署状态；外部表／档案无法读取时明确未核验范围。

### 3.4 注音相关任务

涉及注音增减时按 `docs/translation-spec.md` 3.1 回 BW 原始分页源核特殊读音；单纯换基文不动 `<rt>`。

## 4. 执行流程

### S0 读既有裁定，避免重开已决口径

先查 `docs/translation-name-rulings.md`（已裁定总表，§6 为其入口）；提交历史只用于追溯修改事实，不用来重开取舍。**已裁定过的锚点不得再换目标译法**；同一锚点二次统一要说明前次结论哪里不适用。

### S1 写前同步

```powershell
python tools/publish_auto.py --only-books "<本任务 side/书目录,...>" --dry-run
python tools/publish_auto.py --only-books "<同一范围>"
```

确认本任务范围的三副本（`EPUB/`、`.cache/`、OneDrive）在最新状态；范围与同书交接按 `AGENTS.md`「共享工作区协调」执行。**有冲突先按 `AGENTS.md` 合并，不得选边覆盖。**

### S2 锚点检索（只读）

- 分析源优先 `.cache/epub-work/japanese-text/`（日文完整）与 `chinese-text/`；写作目标是 `EPUB/`。
- 检索一律用 `rg` 或直读，**不用 CodeGraph**：正文是字面文本，不构成符号。
- 中日配对：同作品号目录；文件按**表头 + 内容序**对齐（内容序只表达对齐顺序，章节语义以文件内容与导航为准）。作品号／表头解析用 `tools/epub_ids.py`（`book_id`／`work_id`／`header_of`／`content_sequence`），不要自己写正则。
- 逐点产出三列：日文锚点位置 → 中文同行现状 → 判定（应改 / 保留 / 待人工）。**中文未收录的作品不纳入**，在统计中单列。
- **整卷术语盘点（通校／重译后必做）**：`python tools/check_echo.py --book <作品号>` 的「类 5 术语多译」按日文术语聚合，列出同一术语在卷内的不同中文写法；逐组回原文判定，取形按 §S3。该类只收出现 3–60 行的片假名／汉字术语，单次术语、译名表条目与拆分形仍按 §S0／§S5 另行核对，不能只跑工具就算完成。

### S3 裁定目标译法

先沿用已决裁定和当前译名表；缺项时按译名选取规范查证独立来源，再比较候选与原文的所指、义项冲突及作品语域。全库频次只用来发现不一致、测定修改规模，不能替代取舍依据。多个候选都成立时登记裁定；明显错误或规范执行直接订正，修改事实记入提交。

### S4 生成显式映射并预检

按 §5 的命令生成业务映射（书籍、文件、行号、原串、新串）。执行器用本 skill 附带的模板：

```powershell
Copy-Item .agents/skills/translation-term-unification/references/unify_terms_template.py (Join-Path $env:TEMP "unify_terms_task.py")
# 填 MAPPINGS 后：
python (Join-Path $env:TEMP "unify_terms_task.py")                  # 预检：只打印，不写盘
python (Join-Path $env:TEMP "unify_terms_task.py") --apply           # 预检全过才写 EPUB/
python (Join-Path $env:TEMP "unify_terms_task.py") --apply --tsv (Join-Path $env:TEMP "unify_terms_task.tsv")   # 产出本地核验明细，供汇总提交信息
Remove-Item -LiteralPath (Join-Path $env:TEMP "unify_terms_task.py")             # 用完删除，不提交
```

模板自带回归测试（改动模板后跑一次；无第三方依赖、不触碰 `EPUB/`）：

```powershell
python .agents/skills/translation-term-unification/references/test_unify_terms_template.py
```

预检不通过时**不要**放宽条件（改成模糊匹配、加 `--force`）：把该条移到「保留项／待人工」，其余照常。

### S5 写入与自检

执行器已内置写前自检：行数不变、XML 可解析、同一行的多条映射逐条重校验（互不干扰）。写盘后自查：

- `git diff --stat` 的 `+/-` 行数**必须相等**（纯行内替换的特征）；
- 抽查 `git diff` 若干条，确认方向没有译反（历史先例：`S2_18-05:481` 曾把「科学サイド」译成「魔法阵营」）；
- 同一台词／口癖的重复句改后应逐字相同。
- **人名／专名按「全名／裸名／裸姓」三种形态一起核**：写盘后对每个旧形成分在本作品范围内分别计数（`rg -o --no-filename "<旧形成分>" "EPUB/【<作品号>】*"`），残留必须为 0；同形他名（如 `艾丽莎` 里的 `艾丽`）按上下文排除，不计为残留。只核全名会漏掉拆分形——裸名占人名出现次数的大头，旧形常常正藏在那里。

### S6 门禁

```powershell
python tools/publish_preflight.py --from-git       # 单入口覆盖分档、字符规范化 0 命中、术语锚点、对齐、健康与插图联动（共享工作区加 --only-books）
python tools/check_echo.py --book <作品号>         # G2 必跑：排查卷内呼应断裂与术语多译
```

- 涉及标点／注音／单位／日期或大量新词时另跑 `python tools/check_translation_spec.py --pattern "<本任务书名匹配式>"` 审阅提示项；若 `publish_preflight.py` 报字符规范化命中，用 `python tools/text_norm.py --pattern "<本任务书名匹配式>" --apply` 修复后重跑单入口预检。
- 若本批处于 `G1` 轻改动且未通过 `check_echo.py`，仍须执行 `[G1 软升级自检]`，对修改到的专名、称谓或口癖做同卷 `rg` 复现与旧形归零确认。

> 命中 `【插图文本联动提醒】` 时须同步更新 `docs/illustration-text-mapping.tsv`（涉及待重嵌状态或清单时同步 `.md`）并在回复末尾提醒受影响彩图；未命中静默口径见 [AGENTS.md](../../../AGENTS.md#agent-操作边界)。

记录本次选定范围的实际文件数、未配对范围与问题数；数量变化先核对输入范围和收录状态，不能套用历史全库数字。

### S7 写后同步与提交

```powershell
python tools/publish_auto.py --only-books "<写前核定的同一范围>"  # 打包上传并回流缓存
```

- 无论单本或跨本，修改事实均按 [提交规范](../../../docs/commit-spec.md) 的术语统一分支写入提交信息。
- 无论跨本与否，**只要在多个都成立的候选间作出了新选择，先向维护者提出候选与依据，经确认后再登记进 `docs/translation-name-rulings.md`**；未经确认不得自行写入裁定。明显错误直接订正，不算裁定、不登记（判据见该表 §1）。
- 提交与登记的同批关系按 `AGENTS.md`「版本控制边界」执行。
- 工作区夹杂其他任务的未提交改动时，提交范围与执行核验按提交规范处理，对话收尾交代剩余改动。

## 5. 常用命令

```powershell
# 统计当前日文工作源中的命中行数
rg -n --no-heading "サイド" .cache/epub-work/japanese-text --glob "*.xhtml" | Measure-Object -Line

# 查看当前工作树中文归档中的译法分布
rg -n --no-heading "科学势力|科学侧|科学方" EPUB --glob "*.xhtml"

# 剥标签后比对（务必先剥 <rt>）
# `xhtml_text.text_of` 只剥标签、**不剥注音**，直接用它检索会把「魔術サイド」拆成「魔術 まじゆつ サイド」
# 现成实现：`xhtml_text.text_of_without_ruby`（先剥 <rt>/<rp> 再按同一口径提取，规则的唯一实现）
# 逐行取纯文本时（复用既有口径，不另写一套剥离逻辑）：
#   from xhtml_text import strip_ruby_annotations, text_of
#   lines = [text_of(ln.encode("utf-8")) for ln in strip_ruby_annotations(raw).split("\n")]
# 按内容序定位并取行的现成入口：见 proofread-review skill 的 references/lookup_source.py

# 只读审计
python tools/check_translation_spec.py --pattern "*S3_10*"

# 复核某次改动的语义影响（提交级）
python tools/proofread_review.py <commit>       # 产物 .cache/epub-work/proofread-review/
```

元数据不在正文行配对范围内，但术语修改涉及同文简介时同步判定 `content.opf` 与 `*-Introduction.xhtml`；标题与 nav/NCX 的语言保护规则见 `docs/translation-spec.md` 5.6。没有日文参考的作品单列未核验范围。

## 6. 已裁定结论索引

**已生效的译名裁定集中在 `docs/translation-name-rulings.md`（译名裁定总表）**：只收「多个都成立的候选之间必须选一个」的决定，逐条给出「日文锚点 → 裁定 → 被否决或并存的候选 → 备注」，并列出裁定为「不作统一／按语义分轨」的锚点，以及**不算裁定的纠错与规范执行**清单（该表 §1.2／§1.3）。

做新任务前先查该表；命中就沿用，不要在无关任务里顺手改动。标「不作统一／按语义分轨」的锚点，复核时不得再当异译翻出；「被否决或并存的候选」列列出的写法不得沿用。

本节只留入口，**不重复维护结论表**：新裁定落盘后同步更新 `docs/translation-name-rulings.md`，避免两处漂移。

## 7. 提交信息

按 [提交规范](../../../docs/commit-spec.md) 的术语统一分支记录本次修改；本地映射与核验明细只作为工作产物，不提交。翻译方案仍以 `docs/translation-name-rulings.md` 为准。

## 8. 坑清单

| 坑 | 规避 |
| --- | --- |
| 同一裁定行的复合锚点只改一半 | 裁定行内以 `／` 分隔的锚点须**整组处理**（如 `魔術`／`魔術師`），写盘后跑 `check_term_anchors.py` 确认各旧形均不再出现 |
| 人名只按全名收敛，漏掉拆分形（裸名／裸姓） | 按「全名／裸名／裸姓」整组定位并在写盘后分别计数归零（见 §S5）；裁定表登记优先用裸名组件作锚点 |
| 剥标签忘剥 `<rt>` 导致漏检 | **先剥 `<rt>` 再** `xhtml_text.text_of`（或直接用 `xhtml_text.text_of_without_ruby`／`lookup_source.py`） |
| 把口癖避嫌扩大为全卷／跨卷一刀切禁用 | 仅在同卷出场该口癖角色且上下文无法快速分辨说话人时才避险（`docs/translation-spec.md` 5.14） |
| 只改正文，漏了元数据／后记／标题目录／并列敬称 | 一并核对 OPF 简介、`*-Introduction`、`*-Afterwords` 及章标题变动时的 `nav.xhtml`／`toc.ncx`；并列称谓须逐人补全后项敬称（`docs/translation-spec.md` 5.12） |
| 同姓不同身份角色机械套用称呼 | 批量收敛「角色名＋さん」时逐条回上下文核实身份，避免误伤同姓成年人／家长 |
| 把未配对作品当「无问题」 | 统计时单列「中文未收录」，不得静默丢弃 |
| 改动前不查既有提交决定，把刻意分层改回异译 | 写盘前对每条原串跑 `git log -S '<原串>' -- <文件>`，命中非批量导入提交时先读提交信息再决定动不动（如已分层处理的感叹词或口癖） |
| 取形与「库内多数形」相反或同源词漏改 | 写盘后按 §3.2 对新形／旧形做全库计数，确认新形 ≥ 旧形且旧形归零。残留先查是否为同源词异译或既有统一回退 |
| 按角色本名定位口癖，漏掉无本名出场章节 | 角色可能仅以亲属称谓、年龄或特征词（如 `妹／七歳／お姉ちゃん`）出现在章节中；先全库扫日文锚点并按说话人归属复核，再筛选命中行，勿先按本名缩小文件范围 |
