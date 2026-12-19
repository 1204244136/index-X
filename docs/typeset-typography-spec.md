# 彩图修嵌与排版技术规范

文档职责与入口见 [文档索引](README.md)；模块维护与视觉验收流程见 [彩插排版维护流程](agents/typeset-maintenance.md)。本规范定义 `typeset/` 模块对全部非封面及无字彩插（`S1`–`S6`）执行修嵌、字体替换、坐标对齐与 Photoshop 脚本合成的统一标准。

---

## 1. 总则

1. **按系列内部统一**：`S1`–`S6` 各自向本系列日文原版与既有正版风格看齐，不跨系列强行统一字体。
2. **结构、页码、节选边界与副封面词条重译遵循日文原版**：全库目录页、斜带页与插图页码一律对齐日文原版，纠正常见台版错位页码；正文文本与特殊术语以主库 ``EPUB/`` 现行正文及 `docs/translation-name-rulings.md` 为准。**若日文原版彩插对小说正文做了节选（省略句首、句中或句末词句），须严格以日文原图实际出现的起止范围为边界，从主库正文中截取对应译文**，严禁把映射表「对照正文」整句中已被日版裁掉的前后缀、插句或示意省略号回填进彩插（如 `S1_03-Illustrations3.jpg` 日版省去 `はっはァ！`，中文不得补回 `哈哈！`）。**此外，所有 `Deputy_cover` 中带有设定／灵装／背景描述且未在主库小说正文中逐字出现的词条文本（如 `S1_09`/`10`/`19`/`20`/`24`），须在排版前先对照日文原图与主库现行术语重译润色**（按设定词条重译口径校准），消除遗漏、误译与生硬台式句法后，再按日版字号与避障结构排版。
3. **日文原图叠位对齐与裁剪自适应算法**：书名徽标、五芒星、页码、作者栏、人物介绍框与对话位置应与日文原图对应区域保持一致。当中文无字底图与日文原图存在缩放或裁切偏移（例如日版四周裁边更紧导致 `crop_deltas > 0`，常见 `+20..+80 px`）时，**禁止仅凭肉眼估算坐标**，须通过 日文叠图配准执行确定性相对定位求解：
   - **去字全分辨率配准与差分补全**：基于无字 PSD `Layer 0` 底图，以 NDLOCR-Lite 置信度下限 `0.20` 检出的日文区域为掩膜屏蔽字迹差异，经 `1/8 -> 1/2 -> 1×` 两阶段模板匹配求取 `(scale, tx, ty)` 与四边裁剪差 `crop_deltas`；对漏检伴随框或整块漏检白字，利用干净 `Layer 0` 与配准日图的局部色阶归一化像素差分 `|jp_warped - bg_rgb|`（配合 `5×5` 腐蚀膨胀抑制画作边缘微抖）自动补全日文真实字迹框。
   - **框体优先语义锚点与克制裁边插值**：将伴随 `正文`、`名称` 与 `框`/`竖排` 编组为刚性单元；竖排编组默认顶对齐（避免中文字数折列变短触发底对齐下坠），优先按人物框中心/共享对齐边锚定；仅当某侧裁剪差 `crop_delta > 14 px` 且日版原框贴近该侧（`< 18%` 边长）时，按指数衰减权重 `beta = 0.45 * exp(-d / (0.14 * W))` 融合 `p_art` 与 `p_ratio`，并启用安全边距钳位。
   - **日文基准相对超额惩罚与零滑移锁定**：在 `Layer 0` 上同步测算日文原位参考能量 `jp_bg` 与反光率 `jp_glare`，目标函数仅惩罚超出 `max(jp_bg, 0.45)` 的新增干扰；凡先验位 `p_prior` 满足相对容差且无新增撞色/重叠即零漂移锁定，仅在新增碰撞或距最优位 `>= 25 px`（已有旧算法规则的单元 `>= 12 px`）且满足相对可读性保护时输出 静态布局与方案配置 的声明式 `move_group` 算子（保留既有样式、标点压缩与等宽描边不变）。
4. **特殊语义注音规则**：
   - **基文与注文取值**：先查主库的《译名裁定总表》，再查主库规范指定的项目译名表。命中带注文的条目时，以 `Base_Trans` 为基文、`Ruby_Trans` 为注文，译名表用来标记注文范围的 `【】` 不入图。例如 `検体番号`／`シリアルナンバー` 对应 `样品编号`／`Serial Number`，日文原图为行内括注时排作「样品编号（Serial Number）」。
   - **适用范围**：常规汉字人名振假名（如 `御坂美琴(みさかみこと)`、`上条当麻`、`姫神秋沙`）继续省略；仅在**日文原图实际印出特殊语义注音**（与主仓库 `<ruby>` 术语一致，如 `超能力者 → Level 5`、`一方通行 → Accelerator`、`最后之作 → Last Order`、`无能力者 → Level 0`、`大能力者 → Level 4`、`未元物质 → Dark Matter`、`风纪委员 → Judgment`、`必要之恶教会 → Necessarius`）时按日文原图形式还原。
   - **双形态按日版原图还原**：
     1. **字上/字右真注音（独立可编辑文本层）**：当日文原图采用字上（横排）或字右（竖排）真注音时（如 `S1_03-Illustrations3.jpg` 的 `超能力者/Level 5` 与 `一方通行/Accelerator`），通过 `typeset/plans/` 的声明式 `ruby` 算子在底字层上方生成独立可编辑文本层（命名 `<底字层名>_注音_<序号>`，置于底字层正上方 `PLACEBEFORE`），精准居中对齐被注音子串裸墨迹中心，继承底字配色与缩放特效；**加注音后必须按「底字 + 注音」联合外框同步扩大独立矢量人物框（`resizeVectorFrameBox(..., scaleStyles=false)`）并重校准框体与伴随对话的位置与间距**，保证四边留白均衡且不压对话、不触画布边缘。
     2. **行内括号小字注音**：当日文原图采用行内括号小字形式时（如 `S1_08-Illustrations5`、`S1_14-Deputy_cover`、`S1_18-Illustrations1`），在竖排与横排人物框/对白中均保留全角括号＋ `0.68×` 小字号紧排，并由 `fitS1EqualPadFrame` 随扩宽/扩高后的文字自动缩放外框。
5. **人物介绍框边界**：
   - 独立矢量形状框（`LayerKind.SOLIDFILL`）：通过 `resizeVectorFrameBox(..., scaleStyles=false)` 随文字宽高自动缩放贴合，保证描边粗细不变形；其中 `S1` 标准单行人物框（`竖排` / `框`，不含 `S1_18-*`）统一调用 `fitS1EqualPadFrame` 做基于视觉墨迹的四边等宽自适应缩放（保留原短边宽度/高度与 `AGMStrokeStyleInfo` 内侧 `1.25 px` 描边（黑/白与日文原图一致），补偿多字混排外框虚高并偶数对齐，使四边文字墨迹至框线内缘保持约 `4.5–6 px` 等宽边距）。
   - 合并入 `背景` 图层的写死底框：禁止涂抹或修改原底图；仅尽量在框内居中优化文字，并在 记录对应坐标以待后期重构为独立矢量框。
6. **竖排西文、希腊字母与数字方向**：连续 `>=2` 个英文字母的词组（如 `ITEM`、`SCHOOL`、`Skill-Out`、`Level 5`、`Dark Matter`、`Judgment`）顺时针横转 90°（`baselineDirection = "rotated"`，`tracking = 0`）；孤立单字母或非词组数字保持直立（`baselineDirection = "withStream"`）。竖排希腊字母及 `+α` 等符号组合亦保持直立（`baselineDirection = "withStream"`），避免顺时针倾倒影响辨读（如 `S2_20-Illustrations1`、`S2_23-Illustrations1`）。
7. **文字与人物框配色遵循日文原图**：对话正文（`正文`）、人物介绍框文字（`名称`）及独立矢量人物框描边/填充（`框`/`竖排`）的颜色（如纯白 `RGB(255, 255, 255)`、纯黑 `RGB(0, 0, 0)` 或特定主题色）须与日文原图对应位置保持一致，不得沿用原中文 PSD 中与日版相反的黑/白配色（例如暗色/暖色底图上日版为白字白框而旧中版误作黑字黑框，如 `S1_03-Illustrations2.jpg` 底部御坂组）。独立目录页（见 §4.1，沿用各卷原中文成品配色）与受保护装饰/徽标层除外；常规对白、人物名及矢量框的配色纠偏统一通过 静态布局与方案配置 的 `recolor` 声明式算子完成，严禁破坏原有混排字体、标点压缩与矢量描边规格。
8. **非装饰文字层图层样式洁净性边界**：常规对话、人物名、称呼与目录文字层严禁携带源 PSD 误加的 `bevelEmboss`（斜面和浮雕）、`innerShadow`（内阴影）、`chromeFX`（光泽）、`patternFill`（图案叠加）等脏图层样式；[typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx) 的 `sanitizeDirtyLayerEffectsAM` 在批渲前自动剥离非封面/非卷号文字层的异常样式（保留显式声明的 `layer_fx`、`stroke`/`outerGlow` 及装饰性字体层），[typeset/scripts/lib/psd_binary.py](../typeset/scripts/lib/psd_binary.py) 与 `typeset/scripts/workflow.py verify` 以 `DIRTY_LAYER_FX` 永久门禁拦截回归。

---

## 2. 全系列字体规范与映射表

### 2.1 主力字体配置（`S1`–`S6`）

> 以下对应 [typeset/patch_text.jsx](../typeset/patch_text.jsx) 中 `buildLayerSpans` 及各系列专有处理函数的实际 PostScript 字体名；所有字体均已安装于本机 Photoshop 环境（`FONT_CACHE`）。

- **`S1` 归一化标准字号（基于画布高度 `H = 1600 px`，登记于 [typeset/data/rules_config.json](../typeset/data/rules_config.json) `font_size_standards`）**：对白正文 `33.33 px`、人物介绍框 `25.00 px`、拆分目录正文/章号 `28.00 px`（`S1_03` 全英文 `29.00 px`）、副封面作者栏 `56.00 / 29.00 / 34.00 px`（行距 `40.00 px`）。**自由对白（非写死底框）严禁通过 `fitIntoBoxIfOverflowed` 静默缩字或加负字距**；定稿字号偏差容限 `±4%`、同图同类最大偏差比 `<= 1.04×`。
- **`S2` 归一化标准字号（基于画布高度 `H = 1600 px`）**：对白正文 `35.0 px`（`FZFW-ZhuZiMinchoS-H--GB1-0`，方正FW筑紫明朝 简 H，消除源 PSD 遗留的 `-300/+300` 挤压字距、`baselineShift` 与 `「」` 黑体假粗）、人物框内称呼 `25.0 px`（`SourceHanSansCN-Bold`，竖排 `·` 启用 `mojiZume = 0.50`、横排 `0.0` 并保持 `autoKern = "metricsKern"`，配套矢量 `框` / `框 拷贝*` 短边基准 `33 px` 按四边等宽动态缩放并 `scaleStyles = false`）、人物框外名字 `32.0 px`（`FZFW-ZhuZiMinchoS-H--GB1-0`，行内括号注音使用 `SourceHanSerifCN-SemiBold` `0.68×` 紧排）；常规竖版目录 `序　章`/`终　章` 以 `\u3000` 齐平为 `3 em`，灰粗章号与黑字标题统一采用 `SourceHanSerifCN-Bold` 并禁用度量字偶距（`autoKern = "manual"`，`mojiZume = 0`），使全部汉字与全角标点保持 `1.0 em` 等宽、同字数章节名末端齐平；`章节` 置顶于 `页码`/`小标题` 之上，页码与英文正体副标题均保持正体 `Didot`（`Didot Regular.ttf`，向后兼容 `DidotLTStd-Roman` → `BodoniModa-Regular` → `GFSDidot-Regular`，**不更换字体本身**，其中 `S2` 英文副标题对西文 span 启用加粗字体样式 `syntheticBold = true`，非拉丁回退字符 `SourceHanSerifCN-SemiBold` 与页码/合层数字前缀保持 `syntheticBold = false` 不叠粗），底部居中补齐可编辑署名 `Designed by Hirokazu Watanabe(2725 Inc.)`（`ArialMT` + `H`/`W` `Arial-BoldMT`，支持通过 `s2_toc_polish` `credit_stroke` 按需施加如 `S2_21-Contents` `3.0 px` 白色描边）；**`S2` 副封面设定词条与作者栏版式规范**：带文本设定/简介词条统一左对齐（同步写入 `impliedStartIndent`）并采用「粗衬线标题 + 无衬线正文」（长篇幅或 L 型避障可按图显式断行，如 `S2_23`「温莎堡」），徽标标题外发光按底色反演校色，`INDEX` 渐变球维持 `72%–78%` 半透明与黄金停靠点 `1863`，作者署名 `TTMingSongJ-W9-SemiBlack` 描边须对照日文原图逐卷采用**整数像素**（如 `2/3/4 px`，规避 Photoshop `frameFX` 描边尺寸向下取整导致偏细）；专项结构包括 `S2_09-Contents` 竖排分隔省略点（`SourceHanSansCN-Regular 22 px` 并经 `s2_toc_polish` `dots_targets` 精准居中定位）与「主神之枪」设定词条（`SourceHanSerifCN-Bold 33 px` 标题 + `Medium 22.5 px` 正文）、`S2_10-Contents` 跨页地图目录全 48 隐藏可编辑层激活（8 地名切 `FZFW-ZhuZiMinchoS-H--GB1-0`、PUA 页码修为 `104`、`第〇九章`/`第〇十章` 与合层数字 `Didot` 保留原大字号），以及 `S2_10-Deputy_cover` 白衬线标题（`SourceHanSerifCN-Medium 39 px`）+ 白无衬线正文（`SourceHanSansCN-Medium 24 px`）词条；常规拆分目录亦已泛化支持根目录未命名单/多行纯数字页码（`Didot`）、含西文弯引号 `‘’“”` 副标题（留 `Didot` 窄引号）及 `s2_toc_polish` 按内容兜底置顶章节层。

| 系列 | 对话正文 (`正文`) | 人物框前缀 (`——` 前) | 人物框人名 (`——` 后) | 拆分目录：章号 / 中文标题 | 拆分目录：页码 / 英文副标题 |
| --- | --- | --- | --- | --- | --- |
| **`S1`（旧约）** | `TTMingSongJ-W9-SemiBlack` | `SourceHanSansCN-Regular` | `TTMingSongJ-W9-SemiBlack` | `STKaiti` (`FauxBold=true`) | 页码 `GaramondThree-Italic`，标题 `c o n t e n t s` 与英文副标题 `Century`（~`0.93×` 行字号；`S1_11` 保留已定稿 `GaramondThree`；符号 `STKaiti`） |
| **`S2`（新约）** | `FZFW-ZhuZiMinchoS-H--GB1-0` | `SourceHanSansCN-Bold`（含独立框内 `称呼`/`中` `25 px`） | `FZFW-ZhuZiMinchoS-H--GB1-0`（`32 px`，括号注音 `SourceHanSerifCN-SemiBold` `0.68×`） | `SourceHanSerifCN-Bold` / `SourceHanSerifCN-Bold`（禁用 `metricsKern`，等宽齐平） | 页码与副标题均保持正体 `Didot` → `DidotLTStd-Roman` → `BodoniModa-Regular` → `GFSDidot-Regular`（副标题西文 `syntheticBold=true`，页码 `false`；符号 `SourceHanSerifCN-SemiBold`） |
| **`S3`（创约）** | `FZFW-ZZABTMC--GB1-0`（标点 `TsukuMinPro-L`，英文 `SourceHanSansCN-Medium`） | `SourceHanSansCN-Regular` | `SourceHanSansCN-Bold` | 章号 `FZFW-ZhuZiMinchoS-H--GB1-0`；标题 `FZFW-ZZABTMC--GB1-0` | 页码按日版字形分段，`S3_01`–`S3_07` 用 `ITCGaramondStd-LtIta`，`S3_08` 起用 `TimesNRSevenMTStd-Italic`。副标题 `GaramondPremrPro-It`（符号 `SourceHanSerifCN-SemiBold`） |
| **`S4`（某暗部）** | `FZFW-ZhuZiAOldMin-B--GB1-0`（标点 `TsukuMinPro-L`，英文 `SourceHanSansCN-Medium`） | `FZFW-ZhuZiAOldMin-B--GB1-0` | `FZFW-ZhuZiAOldMin-B--GB1-0` | `FZFW-ZhuZiAOldMin-B--GB1-0` | 沿用原 `GaramondPremrPro` 页码字形与黑紫配色，仅按日版校正有差异的数值；英文正标题保留直立的 `FZFW-ZhuZiAOldMin-B--GB1-0`。 |
| **`S5`（外典）** | 常规 `SourceHanSansCN-Medium`；加粗 `SourceHanSansCN-Bold` | `SourceHanSansCN-Regular` | `SourceHanSansCN-Bold` | `SourceHanSerifCN-Regular` / `SourceHanSerifCN-Bold` | 页码 `GFSDidot-Regular`；副标题 `GaramondPremrPro-It` |
| **`S6`（特别短篇）** | `S6_22` 同 `S2`；`S6_24` 用 `FZFW-ZhuZiAOldMin-D--GB1-0`（标点 `TsukuMinPro-L`） | `S6_22` `SourceHanSansCN-Regular`；`S6_24` `FZFW-ZhuZiAOldMin-D--GB1-0` | `S6_22` `SourceHanSansCN-Bold`；`S6_24` `FZFW-ZhuZiAOldMin-D--GB1-0` | `S6_22` 思源宋体 Bold；`S6_24` 思源宋体 Heavy | `S6_22` 页码与副标题用 `GaramondPremrPro-It`；`S6_24` 页码用 `TsukuAOldMinPr6N-B` |

`S6_22.06.10` 竖排目录保留粉黑双色 `110/80 pt` 标题和独立星号，页码使用 `GaramondPremrPro-It`，页脚补齐日版设计署名。六张彩插署名用思源黑体 Medium，冒号两侧留半角空格，按日版配准后的裸墨迹位置校准字号与锚点。

`S6_24.06.07` 目录保留思源宋体 Heavy 章名及筑紫 A 老明朝 B 页码，副封面保留原有书名与署名样式。彩插正文去除源工程的 `-25` 基础字距。字右 `Railgun` / `Mental Out` 用思源黑体 Medium，`Railgun` 收至 `24.5 pt` 以留出两侧列间隙。横排字上 `Level 5` 沿用筑紫 A 老明朝 D，大字「异世界？！」使用原问叹号字形并拉开笔画间隙。彩插 1 导语最后一列与破折号同用筑紫 A 老明朝 D，使破折号衔接为连续竖线。

### 2.2 版面专有部件字体

| 部件 | 锁定字体 | 规范说明 |
| --- | --- | --- |
| `S1` 副封面作者/画师栏（`镰池和马\r插画/灰村清孝`） | `DengXian`（常规体，非 Light） | **全 `S1` 通用规则**（排除 `S1_25` 多行版与版权小字）：清除前导空格并统一正斜杠 `/`；按第 2 行宽度求解第 1 行前 3 字 `tracking`（末字 `0`）使两端齐平；字号与行距按原文宽度比例 `w / 281.0` 自适应（`[0.85, 1.15]`）并按文档 DPI 换算 |
| `S1` 副封面 `SS` / `SS2` 大字 | `Souvenir-Light` | 先关闭图层效果测裸字外框校准 `sizeVal` / `vScale`，再配置柔和内斜面、`dropShadow` 及按底色开关 `outerGlow`；保留原始 `fx.scale` |
| `S1` 斜带/插图页码（`S1_18` 等） | `GaramondThree-Italic` | 无假粗斜，暖香槟金 `RGB(196, 181, 136)`，图层置于背景/填充层之上、章标题与人物层之下 |
| `S1` 术语简介副封面（`S1_09`/`10`/`19`/`20`/`24`） | 标题 `SourceHanSerifCN-Medium`；副标题与正文 `SourceHanSerifCN-Regular` | 先对照日图与主库重译润色再排版；标题 `35.0 px`（贴合日版 `31–33 px` 字面高）、副标 `21.5 px`、标题段后距 `8.0 px`、正文 `20.5 px`，启用 `PhotoshopKinsokuSoft` 与 `textEveryLineComposer: true` |
| `S1` 绘本／童话故事旁白彩插（`S1_19-Illustrations1/2` 及后续同类故事图） | `STKaiti`（华文楷体，禁假粗斜） | 对应日版绘本楷书／教科书体风格，采用约 `45.8 px` 竖排旁白字号（贴合日版字面高度），竖排正文施加 `tracking = -300`（补偿 `STKAITI.TTF` `1.301 em` 过宽垂直字格至标准 `1.00 em` 间距），竖排标点套用 `STKaiti` 半角压缩（`0.40`）与低标点居中补偿（`VERT_MARK_NUDGE`） |
| `S1_16` 阶段关系图（`S1_16-Phase1`–`5`） | `DFZongYiGB-W7`（华康新综艺 Std W7） | 清除源图 `130%` 纵拉与 `UNKNOWN` 矩阵双重缩放，使用 `#Pxl` 直接指定视觉字号：左侧组织标题 `29.0 px`（双字 `tracking=240`）、人物名 `22.0 px`（`（首领）` 拆字缩放 `0.74×`，其余括号副标 `0.88×`，括号前末字 `tracking=-70` 且全角括号 `mojiZume=0.45`）、`UNKNOWN` `22.0 px`（`tracking=135`），并按 `2240×1600` 黑框/黑条网格居中与左缘对齐 |
| `S2_04` Phase 卡片 | 首行角色 `SourceHanSansCN-Regular`；次行姓名 `SourceHanSansCN-Bold` | 关闭假粗；经 `pushVerticalSmartSpans` 启用竖排 `·` `0.50` 压缩与 `metricsKern`，单行角色 `头盔男` 保持 `SourceHanSansCN-Regular`；并豁免 fitIntoBoxIfOverflowed 静默缩字以保持全图 10 张人物卡字号一致 |
| `S2_18-Illustrations2` 古典衬线旁白页 | `FZFW-ZhuZiGuDianS-SMC--GB1-0`（方正FW筑紫古典S明朝 简） | 贴合日版古典明朝字重与笔画风貌（`0` 缺字），其余 `S2` 常规插图继续保持 `FZFW-ZhuZiMinchoS-H--GB1-0` |
| `S3` 副封面作者/画师栏（`镰池和马\r插画/灰村清孝`） | `TTMingSongJ-W9-SemiBlack` | **全 `S3` 通用规则**：替换缺失 `Tensentype-MingSongJ-W9`；双行作者栏统一将第 2 行固定行距提升至 `>= 1.38 × 第 2 行最大字号`（`S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO`，抵消 ActionManager 重置 `leadingType` 导致的间距塌缩并按 `matScale` 自动适配各分辨率），单行版（如 `S3_11`/`S3_13`）保持原样 |
| `S3` 副封面设定词条（`尼古拉斯金币`/`物流黄蜂` 等） | 标题 `TTMingSongJ-W9-SemiBlack`；正文 `SourceHanSansCN-Bold` | 统一替换缺失 `Tensentype-MingSongJ-W9` / `DFMing-UB-80-WIN-GB` / `FZLANTY_ZHONGK--GBK1-0` 并关闭假粗，保留各卷原始外发光与排版坐标 |
| `S3_11-Illustrations2` 三行导语 | `FZFW-ZhuZiMinchoS-H--GB1-0` | 保留源字形、字号、字距及描边和外发光，定位由 `move` 单独处理。`R_FONT` 核对成品字体。 |
| `S3_03` 阶段图（`S3_03-Phase1`–`6`） | 地点与胶囊 `SourceHanSansCN-Bold`；人名 `SourceHanSerifCN-Bold` | 豁免 `S3_03-Phase` 中缺失字体 `FZLTCHJW--GB1-0` 的保护，统一替换为 `SourceHanSansCN-Bold`；竖排人名保持 `SourceHanSerifCN-Bold` 并经 `pushVerticalSmartSpans` 启用 `·` `0.50` 压缩与 `metricsKern`，横排维持原生 `·` |

### 2.3 缺失字体、受保护装饰字体与错号映射

- **触发批量替换的缺失字体（`MISSING_PS_FONTS`）**：`DFMing-UB-80-WIN-GB`、`HYb2gj`、`DidotLTStd-Roman`、`ITCGaramondStd-BkIta`、`NiveauSerifMedium`、`AdobeHeitiStd-Regular`、`SourceHanSansSC-*`、`SourceHanSansHWTC-Bold`、`DFPYuanW3`、`SimSun`、`NSimSun`。即使文本内容未变更，命中上述字体时仍按系列规范重写样式。
- **单字缺字自动回退（`applyMissingGlyphFallbacks` / `CASE 3` 非拉丁分流）**：
  - `TTMingSongJ-W9-SemiBlack` 为 GB2312 子集（实测 7,973 字），缺失 `♪♫♥♡♠♣♦咲` 时在 `buildLayerSpans` 末尾按字符拆分 `span` 自动切换至字重匹配的 `SourceHanSerifCN-Heavy`（覆盖 `S1_12-Illustrations1.jpg` 的 `「惩罚游戏♪」` 与 `S1_05-Illustrations5.jpg` 的 `暗咲逢魔`，防止输出 `☒` 豆腐块或被系统暗中降级为细宋体）。
  - `S2`–`S6` 目录副标题（`CASE 3`）同步扩展非拉丁字符分流正则（含假名 `\u3040-\u30FF`、汉字 `\u4E00-\u9FFF` 及全角符号），将 `S2_04-Contents.jpg` 副标题中的片假名 `ル9ニ1bカケrサ991マ` 路由至 `SourceHanSerifCN-SemiBold`，并在清单中将 `S2_02`/`S2_22` 英文副标题的误用全角括号规范为与日版一致的半角 `(...)`。
- **受保护禁止改写文本的装饰字体（`PROTECTED_FONTS`）**：`CopperplateGothicBT-BoldCond`、`TsukuAOldMinPr6N-B`、`ShinseiKaiPr5-CBSK1`、`RangyaGothic`（Logo/装饰层仅允许整体 `Trnf` 缩放，但可编辑的 `S1` 副封面作者栏需替换为 `DengXian`）、`Lilt-Light-Condensed`、`XAria`、`Test`、`Tensentype-MingSongJ-W9`、`FZLANTY_*`、`FZLT*`、`DFPShaoNvW5` / `DFShaoNvW5`、`DFPHeiW12`。
- **PSD 与成品图错号映射（`PSD_OVERRIDE`）**：
  - `S1_12-Illustrations1/2.jpg` ↔ `S1_12-Illustrations2/1.psd`
  - `S1_17-Illustrations2/3/4.jpg` ↔ `S1_17-Illustrations4/2/3.psd`
  - `S1_18-Illustrations1/2/3/4.jpg` ↔ `S1_18-Illustrations2/3/4/5.psd`

---

## 3. 竖排标点、注音与破折号微调规范

### 3.1 竖排标点半角压缩（`VERT_PUNCT_TSUME`）

对竖排文本中的 `「` `」` `『` `』` `。` `，` `、` `：` `；` `？` `！`，每个标点拆分为独立 `span` 并按字体设置 `mojiZume`：

| 字体组 | 原生占位 | `mojiZume` | 压缩后占位 | 说明 |
| --- | --- | --- | --- | --- |
| `TTMingSongJ-W9-SemiBlack` / `FZFW-ZhuZiMinchoS-H--GB1-0` / `STKaiti` / `DengXian` / `BaskOldFace` 及未列表非思源字体 | ~89–92% em | **0.40** | ~63–67% em | 控制在 `0.40` 以保留标点与前字的墨迹间隙（`0.50` 以上会导致句号粘连前字） |
| `SourceHanSansCN-*` / `SourceHanSerifCN-*` | ~47–51% em | **0.0（保持）** | ~47–51% em | 原生已是半角占位；对其设置 `>=0.60` 会产生负间距重叠；**非 `S2` 目录章节强制写入 `autoKern = metricsKern`**，防止继承源 PSD `manual` 导致 OpenType `vpal` 半角失效 |
| `SourceHan*` 内的 `？` / `！` | ~99% em | **0.25** | — | 思源系列仅 `？`/`！` 仍为全宽，需按 `0.25` 压缩 |

> 说明：受 Photoshop 竖排标点悬挂（ぶら下げ）机制影响，处于行首或行尾换行前的标点仅能微量压缩，属 Photoshop 正常行为；不得通过关闭禁则或堆叠空格人工凑距。两列及以上对白次行起首的单枚全角挂行空格 `\u3000` 因 `TTMingSongJ` 缺字且 Photoshop 的 `mojiZume` 对空白占位无效，统一禁用 `mojiZume` 并在 `TTMingSongJ` 下切至非缺字 `SourceHanSerifCN-Heavy`，同时按 `VERT_HANG_SPACE_TRK` 施加精确负字距（`TTMingSongJ`/`STKaiti` 约 `-270`、`FZFW-ZhuZiMinchoS-H--GB1-0` 实测 `-310`、`SourceHan*` 约 `-500`），使续行首字上沿与首行开引号后首字精确齐平（误差 `<= 1 px`）。

### 3.2 低标点格内纵向居中补偿（`VERT_MARK_NUDGE`）

句号、逗号、顿号在非思源字体的字格内天然偏上，通过「前字加正字距 `+N`、标点自身加负字距 `-N`」将其下移居中，并严格**解耦前侧与后侧约束**：
- **前侧 `+prev`（向下推标点）**：只要标点前存在非换行/非悬挂空白/非标点且同字体（非 `cross`）的字符，即使该标点处于行尾换行前或字符串末尾，**仍须对前字施加 `+prev`**（并在前字已作为独立区间入栈时回溯拆分其末字符，如竖排英文词尾 `g。」`）；但闭合引号/括号（`」` `』` `）`）自身墨迹偏顶、下方留白已足（`11–13 px`），跳过 `+prev`。
- **后侧 `-self`（向下抵消后随字符位置）**：仅当标点非行尾（其后仍有字符，如行中或闭合引号前 `。」`）且前侧有效或前字为同字体闭合引号（`』。」`）时，才对标点自身施加 `-self`；行尾标点不加 `-self`。
- **`TsukuMinPro-L` 例外**：仅 `S3`/`S4`/`S6_24` 标点走独立 `TsukuMinPro-L` 分流，暂不施加 `VERT_MARK_NUDGE`。
  `S4_05-Illustrations2` 下方「我还是更适合这边，麦野。」的逗号与句号清除源 `-500` 字距，以免与后面的字或闭引号重叠。

| 标点 | 前字 `tracking`（含行尾） | 标点自身 `tracking`（仅非行尾） | 说明 |
| --- | --- | --- | --- |
| `。` | `+150` | `-150` | 居中句号与前后字间隙；行尾仅前字 `+150` |
| `，` | `+200` | `-200` | 逗号偏高且带下伸笔画，需更大补偿；行尾仅前字 `+200` |
| `、` | `+120` | `-120` | 顿号字格天然较逗号偏低且 `\` 笔形重心偏下，独立补偿 `+120/-120` 避免下沉贴近后字；行尾仅前字 `+120` |
| `：` / `；` / 引号 | `0` | `0` | 仅做压缩，不做上下补偿；其中竖排 `SourceHanSansCN-*` 中的全角冒号 `：` 自动切换至日文字体（`SourceHanSansJP-*` / `NotoSansJP-*`）以呈现与日文原版一致的横排双点 `··` |
| `？` / `！`（仅 `FZFW-ZhuZiMinchoS-H--GB1-0`） | `+80` | `-80` | 筑紫明朝 H 原生竖排 `vert` 字形极度贴顶（`tsb = 5 / bsb = 194`），通过 `VERT_MARK_NUDGE_BY_FONT` 补偿 `+80/-80` 将其拉向格中；其余字体保持 `0/0` |

`FZFW-ZZABTMC--GB1-0` 竖排中，前后为汉字或全角拉丁字母的逗号使用 `+125/-125`。原补偿会使逗号偏向后字，60 px 的「了，剩」实测前后裸墨迹间隙由 `21/11 px` 调为 `16/16 px`。行尾、引号邻接和其他字体沿用各自的规则。

### 3.3 问号与叹号格内水平居中（`VERT_MARK_HSHIFT_EM` / `VERT_MARK_HSHIFT_EM_BY_FONT`）

竖排中的 `？` 与 `！` 在字格内水平偏移随字体字形而异，而 Photoshop 竖排的 `baselineShift` 沿水平轴偏移（写入单位须与 `sizeUnit` 一致，避免非 72 DPI 文档单位偏差），因此按字体查表施加居中偏移：

| 字体组 | `？` (`hShiftEm`) | `！` (`hShiftEm`) | 实测说明 |
| --- | --- | --- | --- |
| 默认 / `TTMingSongJ-W9-SemiBlack`（`S1`）/ `SourceHan*` | `-0.22` | `-0.22` | 字形重心整体偏右约 `+0.22 em`，左移居中 |
| `FZFW-ZhuZiMinchoS-H--GB1-0`（`S2`） | **`-0.10`** | **`-0.24`** | 筑紫明朝 H 的 `？` 仅偏右 `+0.175 em` 且底点偏左，`-0.10 em` 使底点严格压于汉字中线；`！` 用 `-0.24 em` |
| `TsukuMinPro-L`（`S3`/`S4`/`S6_24` 标点） | **`0.0`** | **`0.0`** | 实测原生已居中（`dx = -0.5 px`），严禁附加偏移 |

### 3.4 特殊语义注音紧排与真注音排版（`pushVerticalGlossSpans` / `ruby` 算子）

- **行内全角括号小字注音（`pushVerticalSmartWithGlossSpans` / `pushVerticalGlossSpans`）**：同时支持**竖排（`rotated`）与横排（常规水平基线）**人物框及对白中的 `（Level 0）`、`（Level 5）` 等西文括号注音，字号统一约为正文字号的 `0.68×`（单图可按版面指定 `glossSz`），其中 `S1` 人物框 `——` 两侧的括号注音统一使用无衬线 `SourceHanSansCN-Regular`（`boxPreF`），与日版黑体小字注音视觉一致并复用其原生半角括号；此外人物框 `——` 后人名槽位（`CASE 8` 启用 `allowCjkGloss=true`）同样支持短汉字语义括号注音（如 `S1_23-Illustrations3` 的 `神之力（加百列）`），而 `——` 前描述与对白中的常规中文括号说明（如 `（现英国清教）`、内心独白等）保持正文字号不变；按字体分别设定括号压缩与字距：

| 字体组 | 竖排 `parenTsume` | 横排 `parenTsume` | `openTrk` | `closeTrk` | `glossTrk` |
| --- | --- | --- | --- | --- | --- |
| `SourceHan*` | `0.0` | `0.0` | `0` | `0` | `20` |

> 说明：思源字体 `SourceHan*` 依赖 OpenType `vpal`/`palt` 表保持括号与 `·` 半角占位，引擎 `buildLayerSpans` 与 `writePlanStyledSpans` 对非 `S2` 目录章节统一归一化 `autoKern = metricsKern`（`S2` 目录章节号与标题按日版等宽需求显式锁定 `manual`）。
| `TTMingSongJ*` 等非思源字体 | `0.78` | `0.45` | 竖 `10` / 横 `0` | 竖 `-70` / 横 `0` | `0` |

创约独立竖排人名「一方通行（Accelerator）」和「最后之作（Last Order）」对照日版使用正文 `0.55×` 的括注字号，批渲与无字底图合成共用该值。不同系列的小字黑框和框外人名按各自定稿字体、字号比例及日版形式排版。

- **字上/字右独立真注音（`layout_overrides.json` `ruby` 算子）**：当日文原图使用独立字上/字右小字注音而非行内括号时，声明 `ruby` 算子生成可编辑文本层 `<底字层名>_注音_<序号>` 并同步缩放外框：
  - **字号、字体与汉字疏排**：默认字体 `SourceHanSansCN-Medium`（兼容多字英文与数字），默认 `ruby_size_ratio = 0.54`（约正字 `25 px` 的 `13.5 px`，亦可显式指定 `ruby_px`），关闭假粗斜，继承底字 `colorRGB` 与缩放图层特效（`copyScaledLayerEffectsForBouten(..., 0.55)`）；纯汉字/假名多字注文（如 `本体`、`我们`）按底字跨度与字数比例自动计算字距疏排（上限 `0.90 em`，末字固定 `tracking = 0` 避免末尾虚空；支持 `ruby_tracking` / 单条 `tracking` 显式覆写），英文/拉丁注音维持 `tracking = 0`；
  - **裸墨迹对位**：与 `applyBoutenForTask` 共用临时草稿层关闭特效测裸墨迹逻辑，精准测出被注音子串（如 `超能力者`、`一方通行`）的实际水平/垂直中心与顶/右缘，横排居中置于字上 `ruby_gap = 3.5 px` 处、竖排居中置于字右 `ruby_gap = 3.5 px` 处；重跑前自动移除旧 `_注音*` 图层实现幂等覆盖；
  - **框体联动扩容与对位**：默认将独立矢量框按「底字 + 全部注音」的联合外框重算尺寸（默认 `frame_pad_x = 6.0 px`、`frame_pad_y = 5.0 px`，竖排为 `5.0 / 6.0`），横排默认锚定框体上缘 `frame_edge_y = "top"`（向下扩容，避免撞上上方伴随对话）与指定水平对齐基准 `frame_edge_x`（如 `right`），并将底字层与全部 `_注音` 层**等向量平移**居中至新框。

### 3.5 人名间隔号 `·`（`U+00B7`）占位压缩（`MIDDLE_DOT_TSUME_VERT` / `MIDDLE_DOT_TSUME_HORIZ`）

针对全库人名与术语中的半角间隔号 `·`（`U+00B7`，严禁替换为在铭宋/楷体/方正筑紫系中缺字的日文 `U+30FB` `・`），竖排经 `pushVerticalPunctAware`、横排经 `pushHorizontalDotAware`（及 `rewriteHorizontalTTMingDialogue` / `handleS125Contents`）按字体与排列方向查表设置独立 `mojiZume`，将原生全宽字体压缩至约 `56–60% em`（实测于 20pt/300dpi 下对照 `上上` / `上上上`）：

| 字体 | 竖排原生 | 竖排 `mojiZume` | 竖排压缩后 | 横排原生 | 横排 `mojiZume` | 横排压缩后 | 说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `TTMingSongJ-W9-SemiBlack` | `100%` | **0.55** | `56.0%` | `100%` | **0.55** | `56.0%` | 前后间距由 `13px/5px/13px` 缩至约 `6–7px/5px/8px`（含 `+80` tracking） |
| `STKaiti` | `100%` | **0.45** | `~58.4%` | `100%` | **0.45** | `~60.1%` | 楷体墨迹较细（`11.5% em`），`0.45` 保留对称留白 |
| `FZFW-ZZABTMC--GB1-0` / `FZFW-ZhuZiAOldMin-B/D--GB1-0` | `100%` | **0.50** | `57.1–59.0%` | `100%` | **0.50** | `58.3%` | 竖横均对称居中（`crossDelta <= 1px`） |
| `SourceHanSansCN-Regular` / `Medium` | `49.4%` | **0.0（保持）** | `49.4%` | `50.0%` | **0.0（保持）** | `50.0%` | 竖横原生均已半角，禁止再压 |
| `SourceHanSansCN-Bold` | `100%` | **0.50** | `59.0%` | `59.5%` | **0.0（保持）** | `59.5%` | **竖横不一致**：竖排全宽需压至与横排一致，横排维持原样 |
| `SourceHanSerifCN-Regular/Medium/SemiBold/Bold` | `100%` | **0.50** | `56.6–57.8%` | `33.3%` | **0.0（保持）** | `33.3%` | 横排原生极窄（`33.3%`）禁止再压，竖排全宽需压 |
| `DengXian` | `100%` | **0.45** | `~59.0%` | `22.6%` | **0.0（保持）** | `22.6%` | 横排原生仅 `22.6%` 禁止再压 |
| `TsukuMinPro-L` | `75.9%` | **0.0（保持）** | `75.9%` | `76.2%` | **0.0（保持）** | `76.2%` | 原生格内偏移约 `+11% em` 且对 `mojiZume` 响应有限，暂维持 `0.0` |

> 说明：人名 `·` 在竖排与横排中均天然居中（无需 `VERT_MARK_NUDGE` 或 `hShiftEm`），`SourceHan*` 强制归一化 `autoKern = metricsKern` 以激活半角 `vpal`/`palt`；未知 `SourceHan*` 变体兜底 `0.0`，其余未列表字体兜底 `0.50`。

`S4` 中「芙兰达·塞维伦」的间隔号与同列汉字共用 `FZFW-ZhuZiAOldMin-B--GB1-0`，采用该字体的 `0.50` 压缩。`TsukuMinPro-L` 的间隔号在这列中会偏左。麦野沉利、绢旗最爱、芙兰达·塞维伦、泷壶理后、华野超美和木原脑干的人名沿用源字号，字距归零。

### 3.6 竖排双标点纵中横排（`baselineDirection: "cross"` / `vertTcySpecFor`）

全系列竖排文本中的双字符问叹组合（`？！`、`！！`、`？？`）统一在**单图层内**通过 ActionManager 写入 `baselineDirection: sID("cross")` 实现原生竖中横排，逐步替代旧 PSD 中拆出独立 `？！`/`!!`/`！！！` 图层拼接的做法（已在清单中将 `S2_21`/`S2_23`/`S3_03`–`S3_07` 的冗余独立标点图层合并并设 `__HIDE_LAYER__`）；分字体参数统一由 [typeset/data/rules_config.json](../typeset/data/rules_config.json) 的 `vert_tcy_specs` 编译至 `VERT_TCY_SPECS`：

| 字体组 | `？！` (`zume` / `trk` / `trk2` / `HrzS`) | `！！` (`zume` / `trk` / `trk2` / `HrzS`) | `？？` (`zume` / `trk` / `trk2` / `HrzS`) | 实测机制说明 |
| --- | --- | --- | --- | --- |
| `TTMingSongJ-W9-SemiBlack`（`S1`） | `1.0 / +100 / +100 / 100%` | `1.0 / +200 / +200 / 100%` | `1.0 / +40 / +40 / 88%` | 全宽字格需 `mojiZume=1.0` 合拢；`！！` 按日版 `8 px` 隙对齐加宽至 `+200`；`？？` 横缩 `88%` 防超框 |
| `FZFW-ZhuZiMinchoS-H--GB1-0`（`S2`） | `1.0 / +100 / 0 / 100%` | `1.0 / +100 / 0 / 100%` | `1.0 / +100 / 0 / 100%` | 筑紫明朝 H 横排原形居中，末字 `trk2=0` 避免纵中横尾部对闭合引号 `」` 多推留白 |
| `FZFW-ZZABTMC--GB1-0`（`S3`） | `1.0 / +100 / 0 / 100%` | `1.0 / +100 / 0 / 100%` | `1.0 / +100 / 0 / 100%` | 常规批渲沿用这组参数。无字底图计划经出图实测后可设 `tcy_first_tsume`，由自动竖中横对内首字应用该值。`S3_16` 彩插 1 设为 `0.85`，在 60 px 对白中复现日版比例对应的约 6 px 主笔画间隙 |
| `SourceHan*` 思源黑/宋（`S2`/`S5`/`S6_22`） | `0.0 / -140 / 0 / 100%` | `0.0 / -200 / -200 / 100%` | `0.0 / 0 / 0 / 100%` | **禁止在 `cross` 设 `zume > 0`**（原生比例宽会重叠）；`？！` 仅前字负字距 `-140` 保持同轴居中 |
| `TsukuMinPro-L` | `0.0 / -100 / 0 / 100%` | `0.0 / -180 / -180 / 100%` | `0.0 / -60 / -60 / 92%` | `zume > 0` 会坍缩重叠，维持 `0.0` + 负字距 |

`S4` 纵中横 `？！` 与单问号统一使用 `TsukuMinPro-L`，并沿用上表的问叹号间距。

- **多连标点堆叠策略（`insertVerticalTcyBreaks`）**：连续偶数个（`>=4`，如 `？？！！`、`？？？！！！`、`！！！！！！`）的标点串每 2 字插入一个 `baselineDirection = "rotated"`、`mojiZume = 0` 的零宽空格 `\u200b`（实测全部主力字体 0 px 占位、无豆腐块），防止 Photoshop 将相邻两个 `cross` run 自动并成一行 4–6 字；连续奇数个（`>=3`，如 `？？？`、`！！！`）不拆对，维持逐字竖排叠放，且统一取消半角压缩（`mojiZume = 0.0`）并做零和对称间距补偿，避免三连问号/叹号在非纵中横排下纵向过挤（如 `S2_14-Illustrations1`、`S2_21-Illustrations2`）。
- **硬性禁止 `cross` 写入 `baselineShift` 与溢出截断 `tracking`**：在 `cross` 模式下 `baselineShift` 控制**纵轴上下偏移**而非水平偏移，`pushVerticalPunctAware` 与 `writeStyledSpans` 强制禁止对 `cross` 区间施加 `hShiftEm = -0.22`；同时 [typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx) 与 `writeStyledSpans` 严禁截断 `baselineDir === "cross"` 区间的 `tracking`（亦须通过 `nudgeDelta` 保留 `VERT_MARK_NUDGE` 低标点 `+N/-N` 零和居中偏移），防止纵中横标点在调整时粘连或低标点补偿失衡。
- **竖排带点单字母缩写维持顺排旋转 90°（不启纵中横）**：遵循主库 `translation-spec.md`（保留西文下脚点，如 `莎洛妮亚·A.以黎维卡`、`克兰斯·R.札尔斯基`、`H.T.特利斯墨吉斯忒斯`）及汉化组修嵌规范带 `.` 缩写特例，不强行以 `cross` 纵中横排或拆开直立，保持默认 `rotated` 顺时针旋转 90° 与同页 `Mr.` 等西文缩写一致。

### 3.7 破折号衔接、分字体横排对话间距与省略号（`R_HORIZ_PUNCT` / `R_EM_DASH`）

`S4_05-Illustrations1` 保留芙兰达首列「真——可——爱——哇——」的原文字层，四组延音使用原有的连续竖线。

- **竖排人物框 `——`**：`SourceHanSansCN-Regular` 首字 `—` 设为 `tracking = -10`、`baselineDirection = "rotated"`，消除双横线中缝；`S2`–`S6` 的 `……`、`——`、`×`、`≠` 等统一按字体支持情况设定方向。
- **横排对话分字体规范（`S1` 原生 vs `S2` 压缩）**：
  - **`S1`（`TTMingSongJ-W9-SemiBlack` 保持原生自然间距）**：日文旧约侧横排并无特殊压缩或挂行微调，因此 `TTMingSongJ` 横排对话（含 `DIALOGUE_HORIZ` 与无字底图横排）保持标点 `mojiZume = 0.0`、末引号 `0` 与续行挂行 `0`，仅保留连续破折号 `——` 首字 `-100` 消缝（`R_EM_DASH`）、人名间隔号 `·` 压缩（`R_MIDDLE_DOT`）及将缺字 `\u3000` 自动回退至 `SourceHanSerifCN-Heavy`（防退化为 `SimHei`）。
  - **`S2`（`FZFW-ZhuZiMinchoS-H--GB1-0` 启用横排标点压缩与挂行对齐）**：新约字体横排全角标点原生为全宽占位，实测 35 px 下启用常规标点（`「」『』（）。，、：；`）`mojiZume = 0.50`、问叹号（`？！`）`mojiZume = 0.70`、问叹号后紧跟 `」`/`』`/`）` 附加 `tracking = -100`、续行全角挂行空格（`\r\u3000`）施加 `tracking = -300`（对齐首行引号后首字，`delta <= 1 px`）；`——` 原生无缝维持 `tracking = 0`。

### 3.8 竖排傍点／着重号（`BOUTEN_SPECS` / `applyBoutenForTask`）

Photoshop 无原生 Kenten／傍点排版接口，全库严禁以假粗体（`syntheticBold`）替代实绘傍点，而是在清单 `BOUTEN_SPECS` 中显式声明需加点的目标短语，并由 `applyBoutenForTask` 在对应竖排文字层**正上方**（`ElementPlacement.PLACEBEFORE`）生成单个可编辑复合矢量形状层（`LayerKind.SOLIDFILL`，命名 `<原文字层名>_傍点`）：

- **裸墨迹逐字测位**：复制目标文字层至临时草稿层后通过 ActionManager 关闭图层样式开关（`clearLayerEffectsAM`，`masterFXSwitch = false`），屏蔽外描边／阴影导致的边界膨胀；按 `\r` 分列并用同字号全角空白 `\u3000\r` 前置占位保持列水平坐标不变，在强制顶部对齐（`Left`）下逐字写入前缀切片并测量相邻字块底缘与单字高度，再对连续文字串的中心 Y 坐标做最小二乘线性回归，消除汉字字面高低导致的 `±1–2 px` 抖动。
- **圆点规格与列距策略**：单点直径取 `Math.max(4.5, emPx * 0.17)`，自动继承所属片段填充色与文字层特效（其中 `frameFX.size` 按 `0.50` 缩比且下限 `Math.min(v, 2.0)`，防止细点被白边吞没）。外侧最右列（`colIdx == 0`）傍点中心位于 `targetRight + emPx * 0.27`；内侧列（`colIdx > 0`）在 `buildLayerSpans` 阶段通过 `min_lead_ratio = 1.55` 预先拉宽列距，并将傍点中心置入列间安全位置 `targetRight + Math.min(emPx * 0.27, colGap * 0.44)`。重跑前自动删除同名旧 `_傍点` 矢量层实现幂等覆盖。
- **全库 300/300 日文彩图实证清单（共 4 处）**：
  - `S1_03-Illustrations5.jpg`：`我不跟你打`（5 点，黑点）
  - `S1_07-Illustrations4.jpg`：`你赢不了我的`（6 点，白点，`min_lead_ratio = 1.55`）
  - `S2_07-Illustrations1.jpg`：`吃了不亏的`（5 点，黑点配细白外描边，`min_lead_ratio = 1.55`）
  - `S2_13-Contents.jpg`：`小弟弟`（3 点，黑点）

---

## 4. 特殊版式组件规范

### 4.1 `S1` 目录页分层与日版对位

清单含 24 张独立目录页。`splitMergedS1ContentsToc` 将常规目录拆为可编辑图层，并按 `S1_TOC_LAYOUTS` 的逐卷日版坐标排版；全部目录度量均统一调用 `getLayerBBoxNoEffects` 排除 `outerGlow` 光晕干扰，`目录-标题` 强制归一化为 `"c o n t e n t s"` 与 `tracking=150`。章号和题名默认用 `28 px`，大画幅的 `S1_15` 用 `31 px`。各卷沿用原中文成品的配色，行距按日版实图测量；`fitIntoBoxIfOverflowed` 不将无框目录视作固定容器，防止误触发负字距挤压与缩字。

| 图层 | 对齐方式 | 核心规则 |
| --- | --- | --- |
| `目录-标题` | 左对齐 | `c o n t e n t s`，统一采用与日文原图一致的 `Century`（关闭假粗斜，强制 `tracking=150`），去除前导多余空格，按纯墨迹宽度和左上角定位 |
| `目录-页码` | **右对齐 (`Justification.RIGHT`)** | 使用 SS2 同款 `GaramondThree-Italic`，以纯墨迹右缘为锚，放在章号下方并按日版交叠 |
| `目录-章节` | 左对齐 | `STKaiti` (`FauxBold=true`)；`序　章` / `终　章` 用全角空格 `\u3000` 补足为 `3 em`，与 `第X章` 严格等宽；含四字章名（如 `S1_24`）时统一至 `4 em`（两字章前两字 `tracking=500`，`终　　章` 用双 `\u3000`） |
| `目录-正文` | 左对齐 | 常规中文标题使用 `STKaiti` (`FauxBold=true`)；若某卷主标题按日版改为纯英文（如 `S1_03-Contents.jpg`），则改用 `GaramondPremrPro-Smbd`（`29 px`，关闭假粗）并按配准首行位置与统一行距排布 |
| `目录-副标题` | 左对齐 | 常规卷统一采用与日文原图一致的 `Century`（关闭假粗斜，字号 `Math.round(rowSize * 0.93)`：常规 `28 px` 行用 `26 px`、`S1_15` `31 px` 行用 `29 px`，替代数字 `5`/`0`/`2` 带斜切失真的 `BaskOldFace`；`×≠∞…—？！∴Ⅲ` 分流 `STKaiti`）；中文题名按汉字字数接续，纯英文主标题（如 `S1_03`）按每行实测墨迹宽度 `+ 24 px` 错落排布（复刻日版 `S1_03` 节奏），`S1_19` 在各章题名下单排；`S1_04` 原版无副标题，`S1_11` 保留已定稿 `GaramondThree` 绿色目录 |

`S1_01` 样张的行距为 `74.5 px`，页码墨迹右缘 `x=290`，叠入章号约 `43 px`。`S1_11` 沿用已有的五层绿色目录和意大利语副标题。`S1_25` 保留原版横排布局（行距 `70.3 px`），按日版实图精修：标题 `CONTENTS` 采用 `Georgia` `32 px` 深红 `RGB(225, 0, 2)` 锁字高调字距对齐 `[716, 1043]`、`319×22 px`；页码采用 `Constantia` `47 px` 正体旧式数字深红 `RGB(225, 0, 0)` 右齐 `[782, 1135]`；故事标题采用粗明朝 `FZFW-ZhuZiMinchoS-H--GB1-0` `32 px` 纯黑 `[0, 0, 0]`（关闭假粗，`·` 启用 `0.5` 压缩）左顶对齐 `[798, 1147]`；并在底部参考 `S3` 创约创建独立可编辑署名层 `Designed by Hirokazu Watanabe(2725 Inc.)`（`ArialMT`，`H`/`W` 使用 `Arial-BoldMT`，`RGB(161, 161, 161)`，水平居中对齐 `[433, 1520, 693, 1533]`）。`S1_18` 的目录分布在彩插，继续使用已定稿的独立版式。

### 4.2 `S1_18`（SS2）人物框与多列字号层级

- **矢量底框**：20 个人物框全部采用 `LayerKind.SOLIDFILL`（填充 `RGB(4, 69, 101)`，描边 `2px RGB(0, 0, 0)`，带 `outerGlow`），紧贴置于对应文字层下方（`PLACEAFTER`），四边留白统一 `12–13px`，左右停靠框保持贴边不动、其余随文字中心重算。
- **字号层级**：人物简介描述列为 `25pt / 行距 30pt`（`SourceHanSansCN-Regular`）；末列人名为 **`33pt / 行距 37pt / 字距 40`**（`TTMingSongJ-W9-SemiBlack`），保持列间距对称（`~7px`）。

### 4.3 `S1` 标准单行矢量人物框四边等宽自适应（`fitS1EqualPadFrame`）

除 `S1_18` 独立的深蓝多列框外，`S1` 全系列 `90` 张彩插共 `187` 枚单行人物介绍框（`竖排` `122` 枚 + `框` `65` 枚）均为 `LayerKind.SOLIDFILL` + 内侧 `1.25 px` 描边（`AGMStrokeStyleInfo`，黑/白与日文原图一致），由 `fitS1EqualPadFrame` 统一执行四边等宽缩放与锚边对齐：

- **墨迹等宽公式**：保留原框短边厚度（通常 `32 px`；`S1_02-Illustrations1` 设 `minCross=35`、`S1_01-Illustrations1` 横排 `34`、`S1_16-Illustrations1` `29`、`S1_11-Contents` `28`）。因多字混排图层外框的交叉轴比正字视觉墨迹并集虚高 `~2–3 px`，计算主轴总留白时在 `(targetCross - textCross)` 基础上分别补偿 `+2.0`（竖排）/ `+3.0`（横排），并取 `minPad = 10.0`（`S1_11` `28px` 框取 `8.0`）后对齐到最近偶数：`padTotal = 2 * Math.round(rawPad * 0.5)`，主轴目标尺寸为 `Math.round(textMain) + padTotal`，再将文字层居中至新框 `(cx, cy)`。实测墨迹至白线边距：`S1_07-Illustrations1` 横排 `L=5 / R=6 / 中位T=5.0 / 中位B=4.5 px`、`S1_06-Illustrations5` 横排 `L=5 / R=6 / 中位T=5.0 / 中位B=5.0 px`、`S1_02-Illustrations2` 竖排 `T=6 / B=6 / 中位L=5.0 / 中位R=5.0 px`。
- **伴随对话锚定**：竖排框锚定原框顶边（`origFrame.top`）与水平中心；横排框按 `<= 120 px` 范围内的最近可见 `正文` 判断左齐（`origFrame.left`）、右齐（`origFrame.right`，如 `S1_02-Illustrations1` 右上框、`S1_05-Illustrations5`、`S1_10-Illustrations2`、`S1_11-Illustrations1/4`、`S1_12-Illustrations1`）或无近邻台词时的居中锚定，并带画布 `[6, docW-6]` × `[6, docH-6]` 安全钳位。
- **字上/字右真注音外框联动**：当人物框经 `layout_overrides.json` 的 `ruby` 算子附加字上/字右真注音时（如 `S1_03-Illustrations3.jpg`），外框尺寸基于「底字 + 全部 `_注音` 层」的**联合外框**重算（保持 `1.25 px` 内描边 `scaleStyles=false`），横排框顶边与伴随对话保持洁净间距并向下扩容，再将底字与注音整体平移居中，确保四边视觉留白对称且不压对话、不触底边。

### 4.4 `S1` 副封面徽标与五芒星

使用 `scaleAndCenterS1LogoPair` 独立缩放上方/底部主书名徽标（`某魔法的禁书目录 + INDEX`）与 `五芒星`，缩放前先栅格化渐变圆与智能对象（`S1_10` 属「`五芒星` + 卷号 `10`」锁定徽章，编组同比例缩放）；常规单卷副封面可在 静态布局与方案配置 通过声明式 `s1_logo_emblem` 算子按日版比例独立缩放书名徽标与「`五芒星` + 卷号」锁定徽章。`S1_25` 副封面左侧竖排主标题采用官方简化字封面标题字体 `Test`（红字 `RGB(245, 0, 16)` + `3.5 px` 黑描边）、右侧伴随可编辑竖排注音 `INDEX`（`SourceHanSansCN-Heavy` + `2 px` 黑描边）、下方 `SP` 采用 `GaramondPremrPro-Smbd`。

---

### 4.5 `S5_01_03` 恩底弥翁纸版彩页

副封面和目录分别对照 对应的日文印刷版彩页参考图（`S5_01_03` 副封面与目录）。目录沿用源 PSD 选文及双列竖排，右侧对白使用 `SourceHanSerifCN-Bold` `35 px` 和细白描边，中间竖排简介使用 `SourceHanSansCN-Bold` `25 px`，单列左侧姓名采用 `SourceHanSerifCN-Bold` `30 px`。人物简介沿用独立矢量框。五组页码与章名逐组独立可编辑，页码以 `Didot` `66 px` 右齐，章名以 `SourceHanSerifCN-Bold` `31 px` 左齐。页脚设计署名沿用日版文字，参照创约目录使用 `CaledoniaBQ-Roman`，`17 px`，居中置于 `y=1536`。

副封面复用 `S1_09` 副封面的可编辑主标题组，按两行实际字面等比对位，采用白字与粉色外发光，并用组蒙版遮掉源标题笔画蒙版的孤立像素。副标题保留源 PSD 字形、字号、字距和位置，两端各加一个独立可编辑的「—」。`INDEX` 和正常署名沿用源 PSD，底边重复署名设为隐藏。目录和副封面分别由 `R_S5_CONTENTS` 与 `R_S5_LAYOUT` 记录专项版式版本。

## 5. Photoshop ExtendScript 工程约束与组件索引

### 5.1 脚本组件覆盖对照

[typeset/patch_text.jsx](../typeset/patch_text.jsx)（`#include "jsx/*"` 批处理入口）与 [typeset/scripts/compose_from_plan.jsx](../typeset/scripts/compose_from_plan.jsx)（`#include "../jsx/*"` 无字图合成入口）已共用同一套 `jsx/` 排版与矢量引擎（[typeset/jsx/rules_config.jsx](../typeset/jsx/rules_config.jsx)、[typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx)、[typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx)、[typeset/jsx/bouten_engine.jsx](../typeset/jsx/bouten_engine.jsx)、[typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx)），规则与声明式布局数据分别由 [typeset/data/rules_config.json](../typeset/data/rules_config.json) 单一源编译生成：

| 功能模块 | 存量引擎 (`patch_text.jsx`) | 无字图合成 (`typeset/scripts/compose_from_plan.jsx`) | 所在模块与说明 |
| --- | --- | --- | --- |
| 字体缓存与回退 (`resolveFontPS`) | ✅ | ✅ | [typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx)：按精确 PS 名匹配，缺失时做家族前缀匹配 |
| 单字缺字自动回退 (`applyMissingGlyphFallbacks`) | ✅ | ✅ | [typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx)：对 `TTMingSongJ-W9-SemiBlack` 缺失的 `♪♫♥♡♠♣♦咲` 按字切换 `SourceHanSerifCN-Heavy` |
| 特殊注音紧排 (`pushVerticalSmartWithGlossSpans` / `pushVerticalGlossSpans`) | ✅ | ✅ | [typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx)：同时支持竖排与横排 `（...）` `0.68×` 缩字紧排，并内置 `SourceHan*` 与非思源分流防负重叠保护 |
| 竖/横排标点与 `·` 压缩补偿 (`VERT_PUNCT_*` / `HORIZ_PUNCT_*` / `MIDDLE_DOT_*`) | ✅ | ✅ | [typeset/jsx/rules_config.jsx](../typeset/jsx/rules_config.jsx) + [typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx)：共用竖/横排标点压缩与间隔号压缩表（`pushVerticalPunctAware` / `pushHorizontalPunctAware`） |
| 竖排双标点纵中横排 (`vertTcySpecFor` / `insertVerticalTcyBreaks`) | ✅ | ✅ | [typeset/jsx/typography_engine.jsx](../typeset/jsx/typography_engine.jsx)：连续 2 字符 `[？！]` 写入 `baselineDirection: "cross"`，偶数 `>=4` 连字插 `\u200b` 纵向堆叠 |
| 竖排傍点矢量着重号 (`applyBoutenForTask`) | ✅ | ✅ | [typeset/jsx/bouten_engine.jsx](../typeset/jsx/bouten_engine.jsx)：`BOUTEN_SPECS` 或 `COMPOSE_PLAN.bouten` 驱动生成复合 `SOLIDFILL` 圆点层并继承缩放描边 |
| 矢量框无损缩放 (`resizeVectorFrameBox`) | ✅ | ✅ | [typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx)：`Trnf` 时强制 `scaleStyles: false` |
| 通用 `S1` 作者栏与声明式布局 (`applyDeclarativeLayoutOps`) | ✅ | 按规划 JSON 构建 | [typeset/jsx/core_ps.jsx](../typeset/jsx/core_ps.jsx) + 静态布局与方案配置：内置 `fitS1EqualPadFrame`、`applyS1DengXianAuthorBar`、`rewriteHorizontalTTMingDialogue`，支持 `move` / `move_group` / `align_to_frame` / `dock_body_and_frame` / `fit_s1_frames` / `author_bar` / `s1_logo_emblem` / `recolor` / `ruby` 9 类声明式算子 |
| 横排目录拆层 / `S1` 重型特例 | ✅ | 按规划 JSON 构建 | `S1` 目录规格（`S1_TOC_LAYOUTS`、`splitMergedS1ContentsToc`、`handleS125Contents`）与 `S1` 重型特例规格（`S1_10` / `S1_11` / `S1_14` / `S1_16` / `S1_18` 重型特效与底层重建） |

### 5.2 硬性工程约束（修改脚本必查）

1. **ExtendScript ES3 与 UTF-8 BOM**：Photoshop ExtendScript 不支持 `JSON.stringify` / `JSON.parse`，且**全部 `.jsx` 文件**（含 `patch_text.jsx`、`jsx/**/*.jsx`、`.cache/typeset/active_patch.jsx`、`typeset/scripts/compose_from_plan.jsx`、`.cache/typeset/active_plan.jsx`）在中文 Windows 下必须保留 **UTF-8 BOM (`0xEF 0xBB 0xBF`)**；改写任意 `.jsx` 后须立即校验 BOM。
2. **模块拼装使用 `#include`，外部调用使用 `LIB_ONLY` 守卫**：公共模块间通过相对 `#include` 在同作用域展开；外部通过 `$.evalFile()` 仅加载函数库而不触发批处理时，先在全局设 `LIB_ONLY = true`，再加载并调用 `main(targetNames, forceRewrite)` 或 `initFontCache()`。
3. **横排图层禁止写竖排段落属性**：`leadingType=leadingAbove` 与 `kinsokuSetName` / `textEveryLineComposer` 仅适用于 `Direction.VERTICAL`；写入横排图层前必须检查 `snap.orientation === "vertical"`。
4. **畸形样式区间降级保护**：部分原始 PSD 存在区间重叠或越界的 `textStyleRange`（如 `S1_19-Contents` 原外文层）；`writeStyledSpans` 在 ActionManager 写入失败时自动降级为 DOM `layer.textItem.contents` 写入并记录 `WARN_TEXT_WRITE_FALLBACK`。
5. **DPI 与样式缩放系数 (`fx.scale`)**：仓库混存 `72` / `96` / `300 DPI` PSD；文本字号需区分 `#Pnt` 与 `#Pxl`（按 `doc.resolution / 72.0` 换算），读写图层效果时严禁将 `fx.scale` 硬编码为 `100.0`。
6. **`Trnf` 前栅格化渐变与智能对象**：渐变填充圆球或智能对象在执行倾斜或局部比例变换前必须先栅格化，防止渐变角度与矢量蒙版偏移。

### 5.3 改后快速验证

```powershell
# 一键编译 rules_config.jsx、重建 batch_tasks_data.jsx 并校验全库 .jsx UTF-8 BOM
python scripts/workflow.py build
```

在 `photoshop_execute_script`（`document_id: null`）中执行函数库冒烟检查（需显式 `return`，将 `<REPO_ROOT>` 替换为当前仓库正斜杠路径）：

```javascript
LIB_ONLY = true;
$.evalFile(File("<INDEX_X_ROOT>/typeset/patch_text.jsx"));
initFontCache();
return { ok: (typeof pushVerticalPunctAware === "function"), fonts: FONT_LIST.length, docs: app.documents.length };
```

凡修订竖排标点或 `VERT_MARK_NUDGE` 相关规则后，须额外在 Photoshop 实机执行边界组合矩阵测试夹具并校核全边界墨迹间隙：

```powershell
# Photoshop 内执行 scripts/fixtures/render_vert_punct_matrix.jsx 后运行：
python scripts/check_vert_punct_matrix.py
```

---

## 6. 补充系列工艺定标（创约 / 外典）

- **创约目录与作者栏**：`S3_01`–`S3_07` 目录页码使用 `ITCGaramondStd-LtIta`，`S3_08` 起使用 `TimesNRSevenMTStd-Italic`；双行作者栏采用 `TTMingSongJ-W9-SemiBlack`，第二行行距至少为字号的 `1.38×`。
- **创约副封面与五芒星**：副封面「创约」圆角红框按日版叠图配准；五芒星采用 [typeset/data/assets/](../typeset/data/assets/) 闭合穿插矢量 SVG，由 `refreshS3Pentagram` 按原墨迹边界置入并保留原有图层样式。
- **创约竖排人名括注**：独立竖排人名括注字号为正文 `0.55×`。
