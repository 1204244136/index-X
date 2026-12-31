# 校对复核子智能体执行速查卡

文档职责与入口见 [文档索引](../../../../docs/README.md)。本文件是切片子智能体的独立执行速查卡；完整流程与主报告契约见 [SKILL.md](../SKILL.md) 与 [复核契约](review-contract.md)。

## 1. 核心判据（只回原文）

- **整句核对**。按[日译中人工核对清单](../../../../docs/translation-spec.md#日译中人工核对清单)逐 ID 对照冻结取证包中的整行日文、整行新译和上下文。`local`、`tiny` 也要查同句未改部分，保留原文刻意省略的主语或宾语。
- **数字与单位**。核实数量、倍数、量级、单位和时间跨度。竖排确数与约数的区别见[翻译规范 §1.6](../../../../docs/translation-spec.md#1-标点与字形)。
- **明显删减（`del_large`）**。旧译明显长于本行日文时，必须连读中日双方 `N−1／N／N+1` 三行，区分并段、拆段和漏译。
- **底稿遗留**。局部改动正确但同句未动部分有确凿错误时，按 [复核纪律 §2 第 2 条](../SKILL.md#2-十条复核纪律) 标注并给出最小修正。仅属文风偏好的不改。
- **术语与专名**。对照[译名裁定总表](../../../../docs/translation-name-rulings.md)核查未纳入机检的裁定和 §6 角色说话习惯；条目带 `ruling_regress` 或 `controlled_term` 标记时，必须结合阅读器展开的 `风险提示:` 逐条核实是否为已裁定写法回退或引入否决写法。专名取形见[译名选取规范](../../../../docs/translation-name-selection-spec.md) §1、§4，口癖避险见[翻译规范 §5.14](../../../../docs/translation-spec.md#5-译名与专有写法)。

- **E 呼应候选**。核实候选是否真正构成呼应，逐端对照中日原句与语境。明确判定必须引用全部端点，偏离原文时指明改哪一侧。出处未定位只能记待人工或未覆盖。E 不填 `original_fix`。

## 2. 标准三步执行流（严禁手写脚本或盲搜）

### 2.1 分页读取取证包
普通切片按原序读完所有页；局部重审在 `read` 加 `--ids <本次指定的全部 ID>`，只查授权依赖单元。阅读器自动折叠无注音重复行并展示 `local/tiny` 最小差异：

```powershell
python tools/proofread_session.py read --report-root <report-root> --slice <slice-id> --page 1 --page-size 30
```

- 120 条切片仅需调用 4 次（`--page 1..4`）。
- **严禁**手写 `python -c` 裸调 `print`（在 Windows PowerShell 下易触发 GBK 乱码）或盲猜 `EPUB/` 目录结构。
- 如 `N±1` 窗口不足以判断，记录具体 `item_id` 与所需行号范围交还 Lead 用 `context` 补包，不得自行通读整章。

### 2.2 填写逐条决策草稿（支持紧凑 TSV 或预生成 JSON 骨架）
- **方式 A（推荐，最省 Token）**：直接写 `<report-root>/slices/decisions/<slice-id>.a<attempt>.tsv`（Tab 分隔，不写多余 JSON 括号与重复键名）：

  每行都要有五列，末尾空字段也须保留制表符。下例的 `⇥` 表示一个实际 Tab。

  ```text
  item_id⇥decision⇥reason⇥proposed_cn⇥original_fix
  C000001⇥保留新译⇥原文「率直に」对应「坦率地」，句意吻合⇥⇥
  C000002⇥确认误改⇥原文「見上げていた」指仰望天空，译文视线方向相反⇥她正仰望着天空。⇥
  ```

- **方式 B（JSON 骨架，整片交付）**：运行命令生成草稿骨架后填入：

  ```powershell
  python tools/proofread_session.py scaffold --report-root <report-root> --slice <slice-id> --attempt <1|2> --apply
  ```

  在生成的 `<report-root>/slices/decisions/<slice-id>.a<attempt>.json` 中填入每条的 `decision / reason / proposed_cn / original_fix`。

### 2.3 交付

局部重审仅交子集草稿，禁止查看首轮结果。普通整片交付先预览，再执行以下命令。

```powershell
python tools/proofread_session.py assemble --report-root <report-root> --slice <slice-id> --decisions <草稿路径.tsv或.json> --attempt <1|2> --apply
```

确认 `valid` 与 `readback_verified` 均为真。独立 `validate --json` 仅用于诊断，Lead 用 `coverage` 批量验收。

## 3. 字段与校验硬规则（一次通过不返工）

- **`decision` 仅限四值**：`保留新译`、`确认误改`、`待人工`、`未覆盖`，四者互斥且穷尽。
- **`reason` 严禁通用套话**：
  - 禁止“新译准确传达了原文含义”“润色自然”等空泛表述；每条必须点出具体日文词句与中文译词的对应。
  - 对于无争议的 `保留新译`，采用 **15–35 字极简锚点句**（如 `原文「…」对应「…」，语意一致`），避免长篇大论消耗输出 Token。
  - `待人工` 必须说明仍缺事实或依赖（如上下文不足）；`未覆盖` 必须说明未读或故障原因。
- **`proposed_cn` 填报规则**：
  - 仅 `确认误改` 填入最小中文替换行文本。
  - 其余三种判定必须留空（TSV）或填 `null`（JSON）。
- **`original_fix` 填写条件**：
  - 仅在**初始批次（无 `parent_id`）**、**`decision=保留新译`**、且**旧译有重大事实/逻辑/主体/漏译错误已被原校对新译纠正**时填写（常规润色不填）。
  - **`category` 仅限五选一**：
    - `否定与逻辑方向`：肯定否定倒错、反问误译为陈述、因果颠倒。
    - `数字与单位`：数量级错误、单位换算错误、倍数关系搞反。
    - `主体与动作时序`：施受事者颠倒、动作先后次序颠倒、完成态与未发生错乱。
    - `关键漏译与专名`：整句核心实词漏译、专有名词与固定术语译错。
    - `其他重大语义问题`：严重脱离原文主旨或事实陈述的硬伤。
  - **机械校验铁律**：`old_error` 必须用中文引号 `「…」` 直接括起冻结 `old` 中的原字面短句（≥2字），`new_fix` 必须用 `「…」` 直接括起冻结 `new` 中的原字面短句（≥2字），否则 `assemble / validate` 会报 `evidence` 错误！
  - **TSV 表达**：`original_fix` 列填 `category|old_error|new_fix|impact`（四段用半角 `|` 分隔）或 JSON 对象字符串。
- **日文引用默认省略**：
  - 默认省略 `jp_location` 与 `jp_quote`，由 `assemble` 自动从本条冻结证据附入；引用邻接行、补包行或必要短句时成对显式提供。E 明确判定需保留全部端点。
- **范围外发现（`discoveries`）**：
  - 发现时使用 JSON 草稿，仅记录偶然注意到的切片外严重排版或错漏，字段固定为 `location / issue / needed_context`，不影响本片覆盖与判定。
- **自检五项核对**：
  1. 条目数与 ID 是否恰好等于本次分配？无重复、无遗漏、无越界。
  2. 是否存在空泛理由？`保留新译` 理由均含有日文与中文对应短句。
  3. `确认误改` 是否均给出了非空最小中文替换 `proposed_cn`（属同句未动部分硬伤的须带 `【底稿遗留】`）？
  4. `original_fix` 引用的 `old_error` 与 `new_fix` 是否被 `「…」` 包裹且字面吻合？
  5. 每个 ID 是否都按本卡 §1 核过整句，包括未改部分？
- **任务结束回复**：
  - 子智能体回复仅需说明 `slice_id`、`attempt`、正式结果或局部草稿路径及阻断依赖（如有），无需将逐条结论或大段分析贴回聊天窗口。
