# EPUB 维护工具

文档职责与入口见 [文档索引](../docs/README.md)。本文件是 `tools/` 的**命令合同**：每个工具的入口、参数、读写范围、门禁与失败边界、测试与所属簇。规范与边界（写成什么样、什么不许做）以 [AGENTS.md](../AGENTS.md) 与版式规范四份文档（[EPUB 命名规范](../docs/epub-naming-spec.md)、[EPUB 结构规范](../docs/epub-structure-spec.md)、[EPUB 排版规范](../docs/epub-css-layout-spec.md)、[EPUB 成品构成规范](../docs/epub-artifact-spec.md)）为准，本文件只留指针、不复述条文；成品语言规范以 [翻译规范](../docs/translation-spec.md) 为准；共用流程以文档索引登记的 `docs/agents/` 正文为准，专门任务走 `.agents/skills/`。历史验收与修改统计只在提交信息中保存；修改脚本说明时执行 [脚本说明软门禁](../AGENTS.md#脚本说明软门禁)。

## 三层职责

| 层 | 写什么 | 什么时候看 |
| --- | --- | --- |
| [AGENTS.md](../AGENTS.md) | **规范与边界**：系列编号、版式规范指针、数据流与编辑边界、提交边界 | 任何维护动作前；本文件不复述 |
| 版式规范四份 | **版式条文**：[命名规范](../docs/epub-naming-spec.md)（表头与文件名）、[结构规范](../docs/epub-structure-spec.md)（行模板与结构）、[排版规范](../docs/epub-css-layout-spec.md)（移动端 CSS）、[成品构成规范](../docs/epub-artifact-spec.md)（部件与必备性、元数据对齐） | 动 XHTML／文件名／图片／CSS／容器文件前 |
| 本文件 | **命令合同**：入口、参数、读写范围、门禁与失败边界、测试、簇归属 | 运行任何 `tools/` 命令前 |
| `docs/agents/`、`.agents/skills/` | **流程与判断分支**：共用资料访问、内容／工具维护，以及专门任务的材料核对与执行步骤 | 原文或材料受阻、内容／工具修改、新书或日文源导入、校对复核、术语统一时 |

同一规则只在一处写正文：常驻边界在 AGENTS，版式条文在四份规范，命令在本文件，共用流程在 `docs/agents/`，专门任务流程在 skill。本文的四个固定说法：**阻断** = 该工具或门禁直接非零退出；**只读** = 不修改输入书籍，允许写显式报告或系统临时产物；**预览** = 默认只报告、显式开关才写盘（写工具用 `--apply`，发布用 `--dry-run`，PowerShell 入口用 `-WhatIf`）；**成员表** = 各簇内「工具｜入口命令｜读写范围｜门禁与失败边界｜测试」五列表。

## 公共输出约定

- **编码**：Python 工具入口统一调用 `cli_output.configure_output()`，stdout／stderr 均为 UTF-8，包括重定向与 `--help`。导入工具模块不调整宿主流。`pull.ps1` 在执行期间匹配 Python 的 UTF-8 输出，结束或异常时恢复宿主编码；可复制到仓库外运行的术语模板就地初始化双流编码。
- **输出流**：正常进度、业务发现、汇总与导出路径使用 stdout；输入／环境错误、无法执行的诊断及警告使用 stderr。业务检查发现的问题仍属于报告内容，不以 stderr 是否为空代替退出码判断。
- **机器格式**：JSON／TSV／CSV 写到 stdout 时保持该格式完整，统计摘要与附加提示走 stderr；空 JSON 列表输出 `[]`，空 TSV 保留列头。显式导出到文件后，stdout 可以报告导出路径。各工具保留业务字段与报告参数，按所属簇合同读取。
- **数量与覆盖**：汇总及机器报告取完整检查结果。仅用于限制样例的 `--top`／`--limit` 不改变总数或退出码；用于局部执行的同名参数须在工具合同中明确。零命中与未完整检查分别说明，不把拒绝处理的文件计作已通过。
- **模式与失败**：预览明确未生成成品，写入成功后才报告已生成。退出码 0 表示完成该工具声明的工作；运行失败或门禁阻断非零，具体 1／2 语义见各入口。显式报告无法写出时非零退出；截断提示只引用实际生成的报告，否则给出导出参数。

公共输出与 GBK 管道环境下的全入口帮助由 `test_cli_output.py` 验证；业务输出的完整性由各工具专用测试验证。

## 克隆后的运行环境

本节供智能体选择工具、配置输入并判断实际执行覆盖。面向使用者的资料定位、恢复和受阻说明按 [智能体资料访问流程](../docs/agents/reference-access.md) 执行；使用者／维护者的上游资料清单也由该文维护。普通中文查询与打包无需外部内容，原文工作源及缓存是生成物，按任务准备后再调用对应入口。

若不需要完整提交历史或仅需运行文本侧工具，可按需求选择浅克隆或免图片稀疏检出（打包 EPUB 或图片校验仍需完整检出 `EPUB/**/Images/*`）：

```bash
# 仅获取最新快照（含完整图片，可正常打包与体检）
git clone --depth 1 https://github.com/1204244136/index-X.git

# 仅查正文／跑文本工具（跳过图片资源）
git clone --filter=blob:none --no-checkout https://github.com/1204244136/index-X.git
cd index-X
git sparse-checkout set --no-cone '/*' '!/EPUB/**/Images/*'
git checkout
```

软件按入口准备：表格读取使用 openpyxl、图片工具使用 Pillow，相应转换与补充校验使用 calibre；L2 语义检查需要 PyTorch、SentenceTransformers 及对应模型。BetweenLines 本身不是本仓库基础运行前提，只有使用其 AI 校对流程时才另行部署并配置实际采用的档案、预设和接口。外部分发与现有工作状态的初始化／保全按 C1 合同执行。

### 创建与核验独立环境

以 CI 使用的 Python 3.12 为验证基线。基础检查、打包和 `unittest` 使用标准库；图片与表格功能按需安装根目录的 `requirements.txt`，L2 依赖在 `requirements-vector.txt` 单独维护。依赖清单约束直接依赖的兼容范围，不是跨平台锁文件；GPU 构建与模型缓存另外准备。

Windows PowerShell 从仓库根目录执行：

```powershell
py -3.12 -m venv .venv
./.venv/Scripts/Activate.ps1
python tools/check_environment.py --profile core
# 需要图片、Excel 工具时安装；基础检查可跳过此步
python -m pip install -r requirements.txt
python tools/check_environment.py --profile maintenance
python tools/tests/run_tests.py
# 启用版本化本地 Git 钩子（切分支、拉取、提交后自动刷新 .cache/character-speech-habits.csv）：
git config core.hooksPath .githooks
# 需要按标准库单进程发现器逐一运行全部测试时：
python -m unittest discover -s tools/tests -p "test_*.py"
```

Linux／macOS 用 `python3.12 -m venv .venv` 创建，再用 `source .venv/bin/activate` 激活；后续 `python` 命令相同。未激活时可用 `.venv/Scripts/python.exe`（POSIX 为 `.venv/bin/python`）显式运行。同步入口的 PowerShell 子进程按 PATH 查找 `python`，因此运行同步前应激活环境，或把该环境的 `Scripts`／`bin` 临时前置到本进程 PATH。

L2 使用单独环境。以下为可移植的 CPU 安装例；GPU 按 [PyTorch 官方安装入口](https://pytorch.org/get-started/locally/) 或下方 AMD 说明选择硬件适用的构建，替换第一条安装命令，再安装同一份 L2 清单：

```powershell
py -3.12 -m venv .venv-vector
./.venv-vector/Scripts/python.exe -m pip install "torch>=2.2,<3" --index-url https://download.pytorch.org/whl/cpu
./.venv-vector/Scripts/python.exe -m pip install -r requirements-vector.txt
./.venv-vector/Scripts/python.exe tools/check_environment.py --profile vector
# 显式准备模型；模型从 Hugging Face 下载到其正常缓存，供后续离线核验
./.venv-vector/Scripts/python.exe -c "import sys; sys.path.insert(0, 'tools'); from check_semantic_alignment import get_embedding_model; raise SystemExit(0 if get_embedding_model() is not None else 2)"
./.venv-vector/Scripts/python.exe tools/check_environment.py --profile vector --model
```

也可在输入材料齐备后直接运行一次显式 L2 检查，由检查器加载模型。POSIX 将上述解释器路径替换为 `.venv-vector/bin/python`。模型准备可能联网；环境核验本身只读取本地缓存，不下载模型。模型 ID 由 `check_semantic_alignment.py` 的 `EMBEDDING_MODEL_NAME` 维护。只完成包导入核验时不能宣布模型或 GPU 已验收。

AMD GPU 按 [TheRock 发布文档](https://github.com/ROCm/TheRock/blob/main/RELEASES.md#installing-multi-arch-pytorch-python-packages) 从 [AMD release 多架构索引](https://repo.amd.com/rocm/whl-multi-arch/) 选择与本机 Python、系统和 GPU 架构匹配的 torch、ROCm 与设备包，安装到 `.venv-vector`，再安装通用 L2 清单。具体硬件版本组合保存在本地，不作为项目通用依赖。安装后强制验证 GPU：

```powershell
./.venv-vector/Scripts/python.exe tools/check_environment.py --profile vector --model --device cuda --json
```

`cuda` 是 PyTorch 对 ROCm GPU 也使用的设备入口；报告以 `backend=rocm`、HIP 版本和显卡名识别 AMD。文本模型使用 eager attention，所需 ROCm DLL 由安装包初始化；本项目环境可直接启动，无需借用外部仓库。遇到系统同时存在核显与独显（多 GPU）且本地仅安装了特定目标架构的 `amd-torch-device-*` / `rocm-sdk-device-*` 包时，`check_environment.py` 与 `check_semantic_alignment.py` 会按 `gcnArchName` 自动过滤缺少本地设备包的显卡并按计算单元（SM）数量优先选择受支持的 GPU，避免错误分发到无本地内核包的核显引发访问冲突；`--device cuda` 下全部可见 GPU 均不匹配时直接报错且不回退 CPU，`--device auto` 与 L2 检查在无兼容 GPU 时回退 CPU。该流程不安装文本编码用不到的 torchvision／torchaudio。

`check_environment.py` 检查当前解释器，不安装包、不切换环境、不读取书籍。`--profile core` 只报告 Python 与外部命令可见性；`maintenance` 实际导入 Pillow／openpyxl；`vector` 实际导入 NumPy／PyTorch／SentenceTransformers，并报告依赖版本。`--model` 仅与 `vector` 合用，额外加载本地模型并编码样例；不带该参数时明确列为未核验。`--device cpu` 是模型核验默认值；`--device cuda` 强制 GPU，验证模型及编码结果均驻留 GPU，并同步检查异步执行错误；`--device auto` 在 GPU 可用时选择 GPU，否则使用 CPU。显式 `--device` 须与 `--model --profile vector` 合用。`--json` 将完整报告写到 stdout，失败诊断写 stderr；成功为 0，所选依赖、设备或模型不可用为 2，强制 GPU 检查不回退 CPU。报告保留请求／实际设备、后端、HIP／CUDA 版本与显卡名。外部命令的 PATH 可见性与 ImageHash 可选增强只作信息，不影响退出码。

外部软件按任务准备：Git 用于复核差异；PowerShell 用于拉取与同步；calibre 的 `ebook-convert` 用于 EPUB → DOCX，`calibre-debug` 用于补充合法性检查，未在 PATH 中的安装仍可由相应工具的显式参数定位。ImageHash 可选增强图片感知哈希，可在维护环境运行 `python -m pip install ImageHash`；缺失时保留 Pillow 指标。BetweenLines 的服务、档案与预设只在实际使用其校对工作流时配置。

### 各工具的可用范围

中文成品检查默认读取 `EPUB/`；文本分析工具 `search_text.py` 按作品优先读取有效中文缓存，未缓存的作品读取归档，同一作品只使用一份副本。显式指定输入路径时使用该路径，路径缺失直接报告，不悄悄换源。报告写入 `.cache/epub-work/` 不表示输入必须来自缓存。

| 能力 | 工具 | 无日文参考时 |
| --- | --- | --- |
| 中文成品与文字规范 | `check_epub_health.py`、`check_translation_spec.py`、`check_note_order.py`、`text_norm.py`、`normalize_single.py` | 可独立运行；检查器空选书报前置错误，无译注页说明不适用；写工具按各自显式范围预览 |
| 打包与篇幅统计 | `package_cache_epubs.py`、`epub_char_count.py`、`epub_composition_metrics.py` | 可对归档或显式输入独立运行 |
| 发布前检查 | `publish_preflight.py` | 缺省只做中文单侧；CLI 显式提供日文参考时要求所选适用范围完整覆盖 |
| 模板与对齐 | `check_alignment.py` | 继续单侧模板检查并列出未配对范围；要求双语覆盖时加 `--require-jp` |
| 全文检索 | `search_text.py` | 可搜中文；双侧检索缺日文时说明部分范围，单搜日文缺源为前置错误 |
| 差异与语义对齐 | `diff_paired_lines.py`、`check_semantic_alignment.py` | 需要参考；零配对报前置错误，部分覆盖在报告列明并由 strict 阻断 |
| 图片对照 | `compare_epub_images.py` | 需要参考；可使用归档与独立日文根，零配对或某侧无图片说明未完成 |
| 术语锚点与译名落地 | `check_term_anchors.py`、`check_translation_table.py` | 需要参考；strict 不接受显式所选范围未核验，译名表默认全库交集与两侧独有作品分别报告 |
| 对照完整性与注音覆盖 | `check_paired_text.py` | 需要参考；截断判据命中即阻断，注音覆盖比值只进报告、不阻断 |
| 呼应与惯例候选 | `check_echo.py` | 需要可靠配对；零配对报前置错误，有配对而零候选／零模式命中属于正常结果 |
| 原文定位与插图映射 | `japanese_lookup.py`、`check_illustration_mapping.py` | 原文定位缺日文源明确失败；插图映射默认校验中文 `EPUB/` 与可用日文参考（无日文参考时自动跳过日文侧并单列提示），`--require-jp`／显式 `--jp-root` 缺失时失败 |
| 校对改动分级 | `proofread_review.py` | 可降级分级，始终列出原文覆盖；`--no-jp` 明确仅分级、未核验日文 |
| 复核取证包 | `proofread_session.py prepare` | 缺参考阻断，不能形成可验收的语义取证包 |
| 配对规范化与结构修复 | `normalize_paired.py`、`fix_legacy_pagebreak_br.py`、`restore_cn_scene_breaks.py`、`sync_pb_tags.py`、`wrap_cn_image_lines.py` | 配对修复与删除图片容器结构行前需要参考；已登记结构例外另列，单侧模板用 `normalize_single.py`，仅包裸图用 `--wrap-only` |
| 导入与外部分发 | C2 材料导入、C1 拉取／同步／上传 | 各自需要显式材料或已配置的外部源；不作为普通克隆的运行前提 |

无参考环境的起步命令：

```powershell
python tools/check_epub_health.py --strict
python tools/check_translation_spec.py
python tools/check_note_order.py
python tools/publish_preflight.py --source EPUB
python tools/package_cache_epubs.py --source EPUB --output output/epubs
```

原文核对先按 [资料访问流程](../docs/agents/reference-access.md) 选择直接取证或生成工作源；需要同行工具时，完整 BW 原始提取包按 [日文源导入流程](../.agents/skills/bw-source-import/SKILL.md) 处理并核对。现成工作源是可选的便捷入口：已解包且符合表头与固定行模板的目录可通过各工具的 `--jp-root`、`--jp-dir` 或 `--jp-base` 直接作为只读参考；已持有工作源 `.epub` 时，可用下列命令预览并建立参考缓存，无需使用维护者的 OneDrive 目录：

```powershell
./tools/pull.ps1 -Side japanese -JapaneseSourceDirectory "<日文工作源epub目录>" -WhatIf
./tools/pull.ps1 -Side japanese -JapaneseSourceDirectory "<同一日文工作源epub目录>"
python tools/check_alignment.py --jp-root .cache/epub-work/japanese-text --require-jp --strict
```

未经整理的 BW 分页源不能直接当作同行参考。参考目录存在不代表对应作品、正文文件或物理行已覆盖；结果分别说明已检查、未核验和已登记例外。使用时结合退出码与覆盖范围：零命中只说明已检查部分未发现问题。

普通克隆的本地内容修改与提交分支见 [AGENTS.md 维护流程](../AGENTS.md#维护流程)；缺原文时仅完成单侧检查，语义复核仍需补源。CI 同样只承担其实际可执行的单侧检查；日文核验明确跳过，不能据 CI 绿色宣布双语验收。

## 路由

正常任务从这张表进；出问题时从下一节的 [阻塞与恢复](#阻塞与恢复) 进。

| 你要做什么 | 簇 | 入口 |
| --- | --- | --- |
| 把本地改动发布到 OneDrive 与缓存 | C1 | `python tools/publish_auto.py --only-books "<side/书目录,...>" --dry-run`（side 用 `chinese-text`／`japanese-text`，可简写 `chinese`／`japanese`），确认后以相同范围执行 |
| 拉 OneDrive 新源进本地参考副本 `.cache/` | C1 | `./tools/pull.ps1 -OnlyBooks "<side/书目录,...>"`（预览 `-WhatIf`） |
| 打发布包／出 release 产物 | C1 | `python tools/package_cache_epubs.py --source EPUB --output output/epubs` |
| 新书交稿做成成品 | C2 | `python tools/import_materials.py …`（材料门禁先行，缺项即停） |
| 日文 BW 源做成工作源 | C2 | `python tools/bw_preprocess.py …`，合并见 `merge_bw_pages.py`；流程见 [bw-source-import skill](../.agents/skills/bw-source-import/SKILL.md) |
| 中日结构／行数对不上 | C4 查 → C3 修 | 查：`python tools/check_alignment.py`，漂移定位加 `python tools/diff_paired_lines.py`；修：`fix_legacy_pagebreak_br.py`／`restore_cn_scene_breaks.py`／`sync_pb_tags.py`（页边界）→ `normalize_paired.py` → `wrap_cn_image_lines.py`／`reorder_notes.py`；预案 P4 |
| 只想按变动自动跑统一门禁、不写盘 | C1 | `python tools/publish_preflight.py --from-git`（自动输出 `G0`–`G3` 分档与引导清单） |
| 只想检查、不写盘（专项） | C4 | `python tools/check_alignment.py --strict`、`python tools/check_epub_health.py --strict` |
| 查前后呼应有没有被改动改断 | C4 查 → C5 判 | `python tools/check_echo.py --book S1_01`，候选逐条回原文核对（见 [校对复核 skill](../.agents/skills/proofread-review/SKILL.md) 的呼应检查） |
| 核对译名有没有落地 | C4 | `python tools/check_translation_table.py --table 译名表.xlsx --strict` |
| 查术语有没有被改回裁定表登记的旧形 | C4 | `python tools/check_term_anchors.py --strict`（中日配对；命中即阻断） |
| 查彩页上的字在正文哪一行／映射表行号有没有漂 | C4 | `python tools/check_illustration_mapping.py` |
| 查裁定表 §6 说话习惯结构是否合法／导出本地 CSV | C4 | `python tools/check_speech_habits.py`（加 `--export` 单向生成 `.cache/character-speech-habits.csv`；有问题非零） |
| 复核一批校对改动 | C5 | `python tools/proofread_review.py --worktree` |
| 准备复核取证包、分页阅读或验收子报告 | C5 | `python tools/proofread_session.py --help` |
| 做字符级规范化 | C5 | `python tools/text_norm.py --root EPUB --pattern "*S1_01*" --apply`（默认预览） |
| 查某个词／某句话在哪 | C6 | `python tools/search_text.py "…" --side both` |
| 估算篇幅／换算页数 | C6 | 要「占比」列：`python tools/epub_char_count.py <epub 或目录>`；要「印刷页区间」推算：`python tools/epub_composition_metrics.py <目录或epub>`，先[核对印刷目录页码](../docs/agents/reference-access.md#印刷页定位与页数估算) |

## 阻塞与恢复

工具停下来时的处置预案。每条的「判定」列只写命令，「禁止」列只写不许做的事；规范依据在 [AGENTS.md](../AGENTS.md) 与版式规范四份文档，本条不另立规则。

| # | 触发信号 | 判定 | 允许动作 | 禁止动作 | 簇 |
| --- | --- | --- | --- | --- | --- |
| P1 | `publish_auto.py` 退出 1：OneDrive 外部更新与本地未发布修改同时存在 | `python tools/publish_auto.py --dry-run` | 逐书逐文件比对三方，把合并结果写入 `EPUB/` 后重新发布 | 不得用 `--from`／`--overwrite-cache` 选边；曾直接改 OneDrive 时，未保全并比较双方改动前不得拉取 | C1 |
| P2 | 发布停止并给重建提示：某处理侧在清单中全无基线记录 | 侧名取值只有 `chinese-text`／`japanese-text`（`python tools/manifest.py --help`），重建写入 `python tools/manifest.py --update-books <侧>/<书目录>`，例如 `japanese-text/【S5_01】外典书库(1)` | 仅在已确认「缓存即已发布状态」后重建基线 | 不得用清单更新掩盖未发布变化；`--force` 也不跳过成品结构门禁 | C1 |
| P3 | `publish_preflight.py` 非零（预检失败不推进该书发布与基线） | `python tools/publish_preflight.py --source EPUB`（可加 `--jp-root`、`--only-books`） | 按报错类别转到 C3／C4 修，修完重跑预检 | 不得绕过预检发布；不得临时覆盖缓存来做检查 | C1→C3/C4 |
| P4 | `check_alignment.py --strict` 或 `check_epub_health.py --strict` 非零 | 对齐用 `--root EPUB --jp-root .cache/epub-work/japanese-text --strict`；漂移定位用 `python tools/diff_paired_lines.py` | 按 C3 的对应工具处理：`fix_legacy_pagebreak_br.py`／`restore_cn_scene_breaks.py`／`sync_pb_tags.py`（页边界）、`wrap_cn_image_lines.py`（图片行）、`normalize_single.py`／`normalize_paired.py`（模板）、`migrate_heading_breaks.py`（标题）、`shift_content_sequences.py`／`fix_empty_placeholders.py`（序号与空页）、`reorder_notes.py`（Note） | 不得临时放宽门禁；不得为凑行数增删结构标签；语义未确认先人工确认 | C4 查→C3 修 |
| P5 | 日文根缺失、目录存在但缺书／正文；CI 无日文侧 | 按 [克隆后的运行环境](#克隆后的运行环境) 核对输入与覆盖 | 自行提供工作源或从显式外部目录拉取；无源时使用单侧能力 | 不得据未配对书或零命中宣布「双侧通过」 | C1→C4 |
| P6 | 上传成功但状态写入失败（`OSError`：外部副本已更新、清单未推进） | 比对 OneDrive 实际内容与 `manifest.json`／`pull-state.tsv` | 按 P1 的冲突流程处理（外部副本当作待合并的一方），必要时重跑发布 | 不得假定「上传失败」直接重传覆盖；不得直接编辑 OneDrive 里的 `.epub` | C1 |
| P7 | CI `normalize-epub-text.yml` 产生了提交（自动规范化／译注自愈／裸图包裹）——非阻塞，属必做后续 | `git log`／`git pull`，比对 CI 提交与本地未发布改动 | 工作站拉取该提交后按 CI 实际作品范围运行 `python tools/publish_auto.py --only-books "<side/书目录,...>"` 回流 | 不得把 CI 提交当作「三副本已同步」；CI 不连 OneDrive | C1 |

## 簇索引

每个工具**只属于一个簇**：有 `__main__` 的 `.py` 进 C1–C6，无 `__main__` 的 `.py` 进 C0；`pull.ps1` 与配置 JSON 按消费它们的入口簇归属（`pull.ps1` → C1，BW 规则配置 → C2）。「入口数」是该簇成员表的行数；C0 是横向参考层，排在最后。各簇直达：[C1](#c1-同步与发布)、[C2](#c2-导入与交稿往返)、[C3](#c3-成品结构与配对修复)、[C4](#c4-门禁与体检)、[C5](#c5-内容质量)、[C6](#c6-检索与统计)、[C0](#c0-共享内核)。

| 簇 | 定位（管什么／不管什么） | 入口数 | 主要门禁 |
| --- | --- | --- | --- |
| C1 同步与发布 | 三副本数据流、基线清单、打包、发布前检查与单卷预发布守门；不管内容对错 | 9 | 预检、基线完整性、冲突方向 |
| C2 导入与交稿往返 | 源 ↔ 成品的构建（交稿 → 成品、成品 → 交稿、BW 分页源 → 章节）；不管成品的后续结构与规范 | 13 | 材料七项、逐章物理行数 |
| C3 成品结构与配对修复 | 写盘型结构修复；不负责判定通过与否（判定在 C4） | 10 | 逐边界数量、行数与块对应 |
| C4 门禁与体检 | 只读阻断与诊断；不修内容 | 16 | strict 非零即阻断 |
| C5 内容质量 | 字符级与语义级的内容改动；不决定译名取舍（走 skill） | 5 | 字符级规范化 0 命中 |
| C6 检索与统计 | 只读检索与字数／页数换算；不作语义裁定 | 4 | 无（只读诊断） |
| C0 共享内核 | 无 CLI 的共享规则与原子写入能力；不另建工作流入口 | 24 | 由调用方承担 |

## C1 同步与发布

管三副本之间的数据流与发布门禁；不管内容对错。冲突、基线缺失与上传异常的处置见 [阻塞与恢复](#阻塞与恢复) 的 P1、P2、P6。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `publish_auto.py` | `python tools/publish_auto.py [--dry-run] [--from-git]` | `--dry-run` 只预览；执行时进程内调度 B／C 或子进程调用 A 写缓存、归档与 OneDrive | 完整计划、冲突与范围保护；失败非零，预览不发布【P1】 | `test_publish_auto.py` |
| `pull.ps1` | `./tools/pull.ps1 [-WhatIf] [-Side …] [-OnlyBooks …] [-SyncToEpub]` | 仅处理筛选书；写缓存，`-SyncToEpub` 时写归档 | 写前整批检测选中书的未发布缓存／归档变化，冲突非零且不解包；增量更新基线【P1】 | `test_pull.py`、`test_sync_lock.py`；共享能力：`test_sync_and_rename.py`／`test_path_safety.py` |
| `publish.py` | `python tools/publish.py [--dry-run] [--sync-only]` | 流程 B：缓存 → 归档中文＋打包上传 | 共享发布前检查、基线缺失与冲突阻断【P2】 | `test_sync_and_rename.py`、`test_publish_preflight.py` |
| `publish_epub.py` | `python tools/publish_epub.py [--dry-run]` | 流程 C：归档中文 → 打包上传＋缓存增量镜像；日文只读 | 共享发布前检查、容器／XML／资源【P3】 | `test_sync_and_rename.py`、`test_publish_auto.py` |
| `package_cache_epubs.py` | `python tools/package_cache_epubs.py --source … --output …` | 只读输入；写显式构建目录 | 容器、XML、资源引用；`mimetype` 首项不压缩，已压缩位图资源直存【无】 | `test_package_cache_epubs.py` |
| `manifest.py` | `python tools/manifest.py --update-books chinese-text/某书目录` | 写 `manifest.json` 基线；与同步入口共用缓存锁 | 只按已确认状态更新，不得掩盖未发布变化【P2】 | `test_publish_auto.py`、`test_sync_and_rename.py`、`test_sync_lock.py` |
| `sync_lock.py` | `python tools/sync_lock.py --cache <缓存根> -- <命令及参数...>` | 缓存级互斥；包装子命令，受控继承同一锁 | 锁忙时退出 1；退出后自动释放；不判断内容取舍【无】 | `test_sync_lock.py` |
| `publish_preflight.py` | `python tools/publish_preflight.py --from-git` / `--source EPUB [--jp-root …]` | 只读；自动识别 Git 分档（`G0`–`G3`）或校验显式范围，写显式报告 | 任一硬错误非零，不推进该书发布与基线；**含 `text_norm` 0 命中、`check_translation_spec.audit_book` 的 error 级**（P1–P27）与 `check_epub_health` 的 `note-structure`【P3】 | `test_publish_preflight.py` |
| `prerelease.py` | `python tools/prerelease.py status` | `status`/`guard`/`check`/`pull-scope` 只读守门；`rebase` 显式变基预发布 worktree（不建分支、不改书目、不推送、不上传） | 预发布分支只能含本卷 `EPUB/`；归档、站点书目与作品对照表失配即阻断；变基遇脏工作区、越界碰撞或冲突即报诊断并回滚【P3】 | `test_prerelease.py` |

### 单卷预发布

`python tools/prerelease.py <子命令>` 的 `status`/`guard`/`check`/`pull-scope` 为只读守门，`rebase` 为显式一键变基入口；建分支、独立 worktree 与 `merge --ff-only` 转正仍使用原生 Git，步骤与分工见[预发布维护](../docs/agents/prerelease.md)。

| 子命令 | 行为 |
| --- | --- |
| `status` | 核对 `master`、`EPUB/`、`site/catalog-data.js` 预发布标记、本地分支与关联 worktree，报告领先／落后数与越界改动（不限制领先提交数，仅落后 `master` 时提示待变基）；存在越界或归属错误时非零退出。 |
| `guard` | 校验正式 `EPUB/`、`site/catalog-data.js` 与 `docs/work-correspondence.md` 中的已成品／预发布集合及书名一致且无重叠，供本地与 CI 调用。 |
| `check <作品号> [--require-jp]` | 核对无越界改动后，以 `git archive` 提取不可变提交中的本卷成品到临时目录，按当前主线规则运行 `publish_preflight.py` 与跨书 UUID 唯一性核验。 |
| `rebase [作品号 ...] [--dry-run]` | 将干净且无越界的预发布独立 worktree 变基到最新 `master`（保留全部独立提交）；存在脏工作区、未完成 Git 操作／锁、越界改动或与 `master` 双向修改碰撞、合并提交及运行期冲突时输出明确诊断并阻断（冲突时自动 `git rebase --abort` 回滚，不留半变基状态），单支失败不影响报告其余分支，有阻断即非零退出。 |
| `pull-scope --epub <EPUB> --cache <CACHE>` | 供 `pull.ps1` 在加锁前调用，输出正式拉取必须跳过的预发布中文作品号。 |

预发布工作树的中文镜像由 `publish_auto.py` 首次本地同步时初始化。预检、配对、呼应、译名、原文检索等入口通过 `sync_core.japanese_reference()` 自动优先本工作树日文参考，缺失时只读复用主工作树日文源（显式指定参考目录时沿用指定位置）。主线 `check_illustration_mapping.py` 全表检查单列已登记但正文尚未入库的预发布映射，点名 `--book` 或缺失正式目录仍按错误阻断。正式 Release、Pages 与自动规范化 workflow 仅在 `master` 执行，Release 额外运行 `guard`。

### 统一入口

```powershell
python tools/publish_auto.py --only-books "chinese-text/【S1_01】某魔法的禁书目录 01" --dry-run
python tools/publish_auto.py --only-books "chinese-text/【S1_01】某魔法的禁书目录 01"
```

读取三处副本与 `manifest.json`／`pull-state.tsv` 的差异，输出逐书方向计划；在所选范围内同步变化文件，打包读取选中书的全部当前内容。省略范围参数会处理全部候选书；共享工作区按 [AGENTS.md](../AGENTS.md)「共享工作区协调」选定本任务范围。同一本地书的缓存修改已包含在归档时选择 C，否则报告冲突；OneDrive 外部更新与本地未发布修改冲突时停止。**两类伪分叉例外**（均在 EPUB 文本后缀忽略 CRLF/LF、图片与 `mimetype` 按原始字节比对下判定）：（1）该书归档（`EPUB/`）无本地改动，且 OneDrive 的 `.epub` 与缓存同一本书内容等价（解压已完成、清单基线与 `pull-state` 未推进，典型是 `-SyncToEpub` 下游门禁失败）时报「已完成的拉取」并交由流程 A 补齐；（2）本机缓存无未发布修改且滞后于外部，而 `EPUB/` 与 OneDrive `.epub` 内容等价（另一环境已完成双端同步）时报「外部已双端同步」，仅走流程 A 刷新本机缓存与基线，不重打包、不重传；任一侧存在实质差异或缓存自身也有未发布修改时仍判真分叉阻断。冲突合并的操作边界在 AGENTS，`--from` 不代表可以丢弃另一边有效内容。

参数：`--cache`／`--epub`、`--from auto|cache|epub|onedrive`、`--side`、`--pattern`、`--only-books`、`--from-git`（从工作区相对 `HEAD` 的 `EPUB/` 改动识别书目，与 `--only-books` 互斥）、`--dry-run`、`--no-upload`、`--force`（配合显式方向）、`--overwrite-cache`、`--chinese-onedrive`／`--japanese-onedrive`。退出码 1 表示被阻塞或失败；dry-run 只预览，不执行发布门禁与同步。真实执行期间 B／C 步骤改为进程内调用以复用预扫描结果；`--from-git` 仅限独占工作区或全部改动均属本任务时使用。

`prepare_plan(args)` 只读观察本地副本与基线，不输出、不写盘、不调用子命令，返回不可变 `PublicationPlan`：`ready` 包含完整命令，`blocked`／`noop` 的命令为空；预览模式和诊断同时固定。`run_plan(plan)` 只呈现和消费该计划，不重新扫描、选择方向或拼参数。预览零执行，A 预览命令保留 `-WhatIf`；真实执行按 A／B／C 顺序，首个子命令非零后停止。业务阻塞返回 1，空操作与成功返回 0；扫描、解析与进程启动异常不新增吞没处理。

普通和 `--force` 共用命令装配与执行：B 传递所选 `--side` 及两侧 OneDrive 目标，C 只传中文目标，不传它不支持的 side／日文参数；目标目录在计划中解析为绝对路径。`--only-books` 为逗号分隔的精确 `side/书目录` 键，side 取缓存侧目录名 `chinese-text`／`japanese-text`（也接受 `--side` 的简写 `chinese`／`japanese`，统一归一化成目录名后再匹配与下发），A 传给 `pull.ps1 -OnlyBooks`，B/C 传给对应发布器；与 side、pattern 求交。**范围解析失败一律阻断而不是退化成空范围**：项缺少 `side/书目录` 结构、side 前缀无法识别、或归一化后的书键在缓存与 `EPUB/` 中都不存在时，工具输出具体项与正确写法并以 1 退出；只有在解析成功的范围内「没有改动」才按空操作返回 0，并输出 `--only-books 命中 N 本` 供核对。发布预检仍由实际执行的下游入口承担；单独调用 `prepare_plan` 不锁定磁盘，真实 CLI 在持有缓存锁期间重新准备并执行计划。

### 同步互斥

真实写入入口（统一发布、底层 B/C、拉取及清单 CLI）通过同一缓存根的 `.sync.lock` 协调登记，每个 Python／PowerShell 参与者分别持有自己的系统锁，覆盖扫描、差异判断、镜像／上传和清单／拉取状态更新。其它事务占用时非零退出，全部参与者结束后可重试；父进程中途退出时，存活子进程仍保持保护。明确启动的下游进程继承同一事务标识并持有自己的成员锁，避免 A/B/C 内部调用互相阻塞。异常或进程退出由操作系统释放对应锁，失活成员由下次登记清理，保留的锁文件无需手动删除。`--dry-run`／`-WhatIf` 不创建锁文件，也不执行写入；预览结果不是后续写入的状态保证。锁不隔离同书未完成编辑，任务交接仍按 AGENTS 执行。

### 底层 A／B／C

| 方向 | 命令 | 实际输入／输出 |
| --- | --- | --- |
| A：外部源变化 | `./tools/pull.ps1 -SyncToEpub -OnlyBooks "<side/书目录,...>"` | OneDrive → 缓存；中文变化增量回归档；不打包上传 |
| B：已确认缓存来源 | `python tools/publish.py --only-books "<side/书目录,...>"` | 缓存 → 归档中文＋分别打包上传两侧；同步清单与状态 |
| C：归档内容变化 | `python tools/publish_epub.py --only-books "<chinese-text/书目录,...>"` | 归档中文 → 打包上传＋缓存增量镜像；日文参考只读 |

B 不是 agent 的常规编辑入口，只用于同步器／导入流程已生成并确认的缓存来源；成品修改走 C。三个方向都有 `--dry-run`／`-WhatIf`。B/C 用共享发布前检查读取本次候选：模板与对齐、单侧项目规约、合法容器、全部 XML 及书内资源引用。C 验证归档中文与缓存日文，不临时覆盖缓存来做检查。预检失败不推进该书发布与清单基线。发布先在临时副本完成打包和单书镜像；上传或状态更新失败时回滚本书本地镜像，清单只为完整成功的书更新。

两者支持 `--cache`、`--epub`、`--pattern`、`--only-books`、`--no-upload`、`--force` 和外部目标路径；B 有 `--side`、`--sync-only`，C 有 `--overwrite-cache`。删除随增量镜像传播；`--no-upload` 只省外部上传，不应被描述为完成分发。`--sync-only` 不打包上传，不创建新的已上传事实。B/C 在处理完选书后按成功书目一次合并新旧文件哈希，再保存清单。

**预发布分支同步边界**：`prerelease/<作品号>` 必须使用独立 Git worktree。`publish_auto.py`、`publish_epub.py` 只允许本卷中文归档走流程 C，自动追加 `--no-upload`，写入该 worktree 自己的 `.cache/epub-work/`，不查询或推进 OneDrive；`publish.py` 和 `pull.ps1` 在预发布工作树中拒绝反向拉取、流程 B 或跨卷选书。主线同步通过 `prerelease.py pull-scope` 排除在 `site/catalog-data.js` 标为预发布或尚未入库的中文卷，避免把预发布内容误判为删除或覆盖；游离 HEAD、未知分支和生产目标路径默认阻断。判定逻辑集中于 `sync_core.py`，测试见 `test_prerelease.py`、`test_sync_and_rename.py`、`test_publish_auto.py`。

C 的 `--overwrite-cache` 以归档为准，全量重建本次受影响的缓存书，清除其独有增删改；普通 C 仍按变化文件增量镜像。冲突书未显式覆盖时计入失败，其他正常书可完成，但整批返回 1；只为成功书推进清单。B 按书识别“目录已不存在且检测结果全部为删除”的整本删除，与普通修改同批处理；现存书仍执行完整预检。整书删除只在中文侧清理归档；先验证外部目标，再将归档、外部包与 pull-state 纳入同一回滚事务，删除或状态更新失败时恢复这些目标。

`--force` 不表示跳过成品结构门禁；限定书籍时只重做所选书，保留其它书的已发布清单记录。清单中某处理侧全无基线记录时，发布停止并给出重建提示（其中 `publish.py --sync-only --only-books` 仅同步选定书时允许尚未建立整侧基线，避免首次单侧引入选书被误拦）；仅确认缓存即已发布状态后用 `python tools/manifest.py --update-books chinese-text/某书目录` 重建，不用清单更新掩盖未发布变化。

### 共享发布前检查

```powershell
python tools/publish_preflight.py --from-git
python tools/publish_preflight.py --source EPUB
python tools/publish_preflight.py --source EPUB --jp-root .cache/epub-work/japanese-text
python tools/publish_preflight.py --source EPUB --only-books chinese-text/某书目录
python tools/publish_preflight.py --source EPUB --calibre
```

`--source` 为中文候选根；`--jp-root` 是可选只读日文参考，省略时仅检查中文。`--from-git` 为日常单入口：自动调用 `change_tier.py` 判定工作区相对 `--diff` 基线（默认 `HEAD`）的风险档位（`G0`–`G3`）并输出附加核对指引，默认自动挂载存在且非 `--cn-only` 的 `.cache/epub-work/japanese-text/`（缺省降级为单侧，加 `--require-jp` 强制要求参考存在），无 `EPUB/` 改动（`G0`）及涉文档／裁定表／说话习惯表／映射表改动时自动联动 `check_project_docs.py`／`check_speech_habits.py`／`check_illustration_mapping.py`，有 `EPUB/` 改动时并列完成插图 `--diff` 联动提醒；独立传入 `--diff [REF]` 也可在常规预检后追加插图 diff 扫描。预检内部同时内嵌 `text_norm.audit_xhtml_text` 字符规范化 0 命中阻断（过滤已由 `check_epub_health` 报告的 `bold-punct`）。CLI 显式指定日文根时要求所选适用范围的参考完整，缺目录为 2，缺书／正文或无法可靠配对为 1。输出实际覆盖与未核验原因，不把空目录记作双语通过。当检查目标为实库 `EPUB/`、缓存 `chinese-text/` 或显式传入 `--illustration-doc` 时，预检按所选书籍范围同步执行插图文字映射阻断检查（校验中文行位／原句／重嵌清单及可用日文参考，失配即阻断并打印 `【插图文本联动提醒】`）。`--only-books` 以逗号分隔的 `side/书目录` 限定书籍（接受 `chinese-text`／`japanese-text` 及 `chinese`／`japanese` 简写；缺 `side/` 前缀、未知前缀或空值返回 2），逐项核对请求范围：请求侧按精确书键命中，再按命中作品号联动对侧参考，不存在项或同作品号错书名既不会触发同侧误验证也不会被其它已找到的书掩盖；内部 `allow_removed=True` 保留同步器的删除路径。`--jobs` 控制单本检查的并发进程数（`0` 为自动并发，`1` 为单进程）。`--calibre` 显式启用全 source 的补充校验，不与 `--only-books` 合用；任一硬错误非零。内部 `validate_publication(cn_root, jp_root=None, book_keys=None, *, allow_removed=False, require_reference=False, jobs=None, illustration_doc=None)` 返回 bool；同步器默认允许合法的单侧作品，但须报告仅单侧／部分／完整覆盖，调用方可用 `require_reference=True` 要求参考完整。

`--from-git` 对增删行数相同的改动块逐行比较去标签、去注音后的中文。若「我们／咱们」合计减少，且其他以「们」结尾的称呼增加（按「们」前一字计数），`change_tier.py` 将改动至少升至 G2，在附加核对中列出文件和行号。G3 也保留提示。此项只提醒回查说话人和同伴，不直接判错或阻断发布。

跨书 UUID 唯一性将所选中文候选与整个中文根比较；所选书与范围外书重复也阻断，范围外书相互重复不阻断无关选书。

### 拉取

```powershell
./tools/pull.ps1
./tools/pull.ps1 -WhatIf
./tools/pull.ps1 -Side japanese -OnlyBooks "japanese-text/【S4_04】とある暗部の少女共棲(4)"
./tools/pull.ps1 -OnlyBooks "<side/书目录,...>" -Force [-OverwriteCache]
```

默认外部源由用户 OneDrive 目录推导；可显式传入 `-ChineseSourceDirectory`、`-JapaneseSourceDirectory`、`-CacheDirectory`、`-EpubDirectory`。`-Side`、`-Pattern` 与 `-OnlyBooks` 求交筛书；按修改时间与大小增量解包，首次建立拉取状态。解包前检查全部待拉取书的缓存差异；`-SyncToEpub` 还检查对应归档差异。本地相对基线的变化若未包含在外部包中，整批停止，不替换缓存、不推进清单或拉取状态；已完成解包而状态未推进或外部已双端同步的等价内容可继续（其中 `.xhtml`／`.html`／`.xml`／`.opf`／`.ncx`／`.css`／`.svg` 等 EPUB 文本后缀在碰撞核对时忽略 CRLF/LF 差异，`mimetype` 与二进制资源仍按逐字节比对）。`-Force` 只强制重解包，不跳过未发布保护；`-OverwriteCache`（与 `publish_auto.py --from onedrive --overwrite-cache` 联动传入）仅跳过缓存侧碰撞检查，仍继续保护 `EPUB/` 未发布改动。解包覆盖旧缓存目录时先备份原目录，替换失败则自动回滚恢复。只更新本次成功书的清单，不把未变化书的新缓存修改当新基线，也不清理范围外书目录。源码读取与包内路径解析由 path safety 共用规则控制。

`-SyncToEpub` 转交发布器时保留 `-Pattern` 中的 `*`、`?` 和 `[]`，不按调用目录的文件展开；筛书结果不受调用目录影响。

### 哈希清单与初始重建

```powershell
python tools/manifest.py --help
./tools/pull.ps1
python tools/publish.py --force --no-upload
```

`manifest.py` 支持缓存扫描与按书／侧更新；`manifest.json` 内嵌可选 `stat_cache`（记录 `(mtime_ns, size, sha256)` 并带 2 秒 racy-git 安全窗口），供只读扫描与增量发布跳过未变化图片的重复哈希计算，`load_manifest` 对外接口不变。`--update-books` 先校验整批书键，再对去重后的选书计算哈希，使用与 B/C 发布相同的按书合并规则。选中的书已移除时清除它的旧记录，范围外书籍沿用原基线。空选择非零且不写入，首次无清单时也只为指定书建立基线。省略该参数才全量扫描。全量初始重建按以上流程进行，不直接把外部 `.epub` 解包到归档。

### 打包工具（CI 和手动使用）

```powershell
python tools/package_cache_epubs.py --source EPUB --output output/epubs --dry-run
python tools/package_cache_epubs.py --source EPUB --output output/epubs --pattern "*S3_11*"
```

`--source` 直接指定书目录集合；省略时使用 `--cache` 与 `--side` 选择缓存。`--pattern` 按书目录名筛选，`--output` 指定构建目录，`--jobs` 控制多书打包并发进程数（`0` 为自动并发，`1` 为单进程）。打包验证容器、XML 和书内资源（上游 `validate_publication` 刚通过时 `publish.py`／`publish_epub.py` 通过内部 `skip_validate=True` 跳过重复 XML 解析），ZIP 的 `mimetype` 必须首项且未压缩；已压缩位图格式（`.jpg`／`.jpeg`／`.png`／`.gif`／`.webp`／`.avif`）以 `ZIP_STORED` 直存，其余文本／XML／CSS 等条目使用 `ZIP_DEFLATED`；产物保留书目录名。输入不修改，输出不进入书籍内部或版本化档案。

发布工作流 `.github/workflows/build-epub-release.yml` 每日北京时间 23:00（UTC 15:00，`0 15 * * *`）在默认分支定时运行，也支持 `workflow_dispatch` 手动运行（可选传 `release_date` 与 `force_release`）；提交推送不触发发布。tag 与发布名称按最近一次计划发布日（UTC 15:00／北京时间 23:00 所在日期 `YYYY.MM.DD`）推算，不受定时任务延迟跨日影响；当前提交已带日期 tag 时默认跳过重复发布，同日新提交补充发布或强制重跑时逐项替换资产并更新 tag。GitHub 定时任务可能排队延迟，实际发布完成时间取决于调度与构建耗时。

发布 CI 先运行并发工具测试（`run_tests.py`）与文档合同检查（`check_project_docs.py`），再执行共享发布预检（`publish_preflight.py --source EPUB`，覆盖单侧体检与容器／XML／资源）后打包；没有日文源的 CI 明确只做单侧检查。calibre 是本地补充合法性校验，不是云端必需运行时。自动规范化 CI 的提交与工作站回流边界见 AGENTS（预案 P7）。

发布资产按同一份系列表生成合集和单行本下载说明。全量合集包含 S0，番外合集包含 S5、S6。合集内保留完整书名，独立下载使用作品号短名。短名重复或被既有文件占用时，工作流在生成合集和改名前停止。

## C2 导入与交稿往返

管「源 → 成品」的构建：交稿 docx ＋素材 → EPUB 成品，以及 BW 分页源 → 章节文件、S5 合订卷拆分、成品 ↔ 交稿往返。不管成品的后续结构修复（C3）与规范检查（C4）。流程见两个 skill：日文源侧 [bw-source-import skill](../.agents/skills/bw-source-import/SKILL.md)（源 → 日文工作源），交稿侧 [volume-import skill](../.agents/skills/volume-import/SKILL.md)（交稿 → 成品）；本簇只写命令合同。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `bw_preprocess.py` | `python tools/bw_preprocess.py 原始.epub --book-id S4_05 --check` | 预览默认；写显式产物／暂存；目录目标在 `EPUB/` 可直接 `--apply` | 分页或合并后契约、映射完整性、资源与 XML【无】 | `test_bw_preprocess.py`、`test_import_output_boundaries.py`、`test_bw_pagebreaks.py` |
| `merge_bw_pages.py` | `python tools/merge_bw_pages.py 分页目录 --book S4_05 --dry-run` | 预览默认；`--apply` 必须显式 `--out` | 表头、作品号、序号冲突阻断；边界疑点报告人工【无】 | `test_xhtml_and_merge.py`、`test_image_title_merge.py`、`test_import_output_boundaries.py`、`test_bw_pagebreaks.py` |
| `split_s5_epubs.py` | `python tools/split_s5_epubs.py 源目录 --packed-out … --unpacked-out …` | 预览默认；两个输出路径必填，视作显式暂存 | 全部源、页区间与产物先预检；失败不输出【无】 | `test_split_s5_epubs.py`、`test_bw_preprocess.py` |
| `import_materials.py` | `python tools/import_materials.py --docx … --images … --info … --intro … --work … --book-dir … --jp-root … --template …` | 只读；终端报告 | 七类材料逐项核对，缺项非零并给索取清单【无】 | `test_import_tools.py`、`test_import_review_regressions.py` |
| `import_docx_outline.py` | `python tools/import_docx_outline.py 交稿.docx --check` | 只读；写显式 `--out`／`--summary` | 交稿形状与全部输出目标预检，按段提示翻译规范疑点，写入失败整批回滚【无】 | `test_import_tools.py`、`test_import_review_regressions.py` |
| `import_align_plan.py` | `python tools/import_align_plan.py 交稿.docx --work S4_04 --book-dir … --out …` | 只读；写显式清单／计划骨架／缺口报告 | 自动骨架章节一一对应；全部输出目标预检，写入失败整批回滚【无】 | `test_import_tools.py`、`test_import_review_regressions.py` |
| `import_build_text.py` | `python tools/import_build_text.py 计划.json --out "EPUB/…" --apply` | 写 `<书目录>/OEBPS/Text/*.xhtml` | 逐章物理行数必须等于日文，任何一章不齐整批不写【无】 | `test_import_tools.py`（含不写盘反例） |
| `import_images.py` | `python tools/import_images.py suggest --src 素材目录 --jp-dir … --work S4_04` | `suggest` 读取两侧图片，按需写建议报告；`apply` 子命令加 `--apply` 后写 `<书目录>/OEBPS/Images/*` | 归档名必须带作品号前缀、源文件可解码；低置信指纹需人工确认。正文插图可为 0（数量是否与计划一致由 `import_build_text.py` 渲染时逐行断言）【无】 | `test_import_tools.py` |
| `import_build_wrappers.py` | `python tools/import_build_wrappers.py 计划.json --template … --info … --intro … --out … --apply` | 写包装页、`nav.xhtml`／`toc.ncx`／`content.opf`／`mimetype`／`container.xml`／`style.css` | 正文／封面缺失即阻断；彩页为可选项；manifest 与 spine 互指、id 唯一【无】 | `test_import_tools.py` |
| `docx2epub.py` | `python tools/docx2epub.py 交稿.docx --out … --apply --staging` | 预览默认，明确未生成 EPUB；`--quiet` 只保留错误与汇总；写显式成品构建输出 | 源不覆盖，资源／容器验证【无】 | `test_docx_and_notes.py`、`test_import_output_boundaries.py` |
| `epub2docx.py` | `python tools/epub2docx.py 源.epub --out … --apply --staging` | 预览默认；写显式交稿输出 | 源不覆盖，需 calibre【无】 | 输出边界：`test_import_output_boundaries.py`；转换依赖外部 calibre |
| `bw_extract_preprocess.json` | 无 CLI（配置，供 `bw_preprocess.py` 读取） | 只读配置 | 未知页不得默认继承上一内容单元【无】 | `test_bw_preprocess.py` |
| `bw_page_header_overrides.json` | 无 CLI（配置，供 `bw_preprocess.py` 读取） | 只读配置 | 映射必须覆盖实际分页，缺页／额外页／非法序号阻断【无】 | `test_bw_preprocess.py` |

### 交稿 → 成品（六步）

流程与材料清单见 [volume-import skill](../.agents/skills/volume-import/SKILL.md)；本节只写命令合同。六步 = 六个工具／阶段（下面的代码块因 `--check` 与 `suggest`／`apply` 拆成多行），各自只写自己的作用域，任一门禁不过都不写盘：

```powershell
python tools/import_materials.py --docx 交稿.docx --images 素材目录 --info 制作信息.txt `
    --intro 简介.txt --work S4_04 --book-dir "【S4_04】某暗部的少女共栖 4" `
    --jp-root .cache/epub-work/japanese-text --template "EPUB/【S4_03】某暗部的少女共栖 3"
python tools/import_docx_outline.py 交稿.docx --check
python tools/import_docx_outline.py 交稿.docx --out .cache/epub-work/import/outline.tsv
python tools/import_align_plan.py 交稿.docx --work S4_04 --book-dir "【S4_04】某暗部的少女共栖 4" `
    --out .cache/epub-work/import/plan.json --report .cache/epub-work/import/gaps.txt
python tools/import_build_text.py .cache/epub-work/import/plan.json --out "EPUB/【S4_04】…" --apply
python tools/import_images.py suggest --src 素材目录 --jp-dir .cache/…/item/image --work S4_04
python tools/import_images.py apply .cache/epub-work/import/plan.json --out "EPUB/【S4_04】…" --apply
python tools/import_build_wrappers.py .cache/epub-work/import/plan.json --template "EPUB/【S4_03】…" `
    --info 制作信息.txt --intro 简介.txt --out "EPUB/【S4_04】…" --apply
```

- `import_materials.py` 是**材料门禁**：交稿、图片素材、制作信息、简介、作品号与书目录名、日文工作源、模板书七项逐项核对。作品号与计划校验共用完整作品号口径，支持 S5 独立作品与 `S6_YY.MM.DD` 日期短篇。缺项非零退出并输出缺失项；智能体按资料访问与导入流程定位、恢复或说明，齐备前不生成成品，不得自拟封面、简介或制作信息。三副本待发布状态需人工用 `publish_auto.py --dry-run` 确认。
- `import_docx_outline.py` 只读诊断，写显式 `--out` 清单与 `--summary` 汇总。无 Heading 1、段内换行（`w:br`）、注音／译注记号未闭合等结构问题阻断导入。全角空格、段内制表符和独占成段的译注等只作提示。
- 交稿检查复用 `check_translation_spec.audit_line`，按标题、正文、后记和译注的适用范围提示疑点。段号为清单的 `idx`，译注按段内出现顺序从 1 编号。每段正文和每条译注分别列出各类提示的首例。提示见终端、`--summary` 及 JSON 的 `warnings`，TSV 列不变。`--check` 同样显示提示。提示中的级别沿用成品规则，不改变交稿检查退出码。工具不改稿，也不能替代对照日文、核查译名裁定和检查渲染后的成品。
- `import_align_plan.py` 按**日文物理行**逐行比对（日文一行＝一个行单元，中文侧允许 1:2），输出 `1:1`／`1:2`／`1:0`／`0:1` 关系与建议改动，并生成计划骨架。改动类型只有 `split`／`merge_prev`／`insert_br_after`／`drop`／`note_to_prev` 五种，`para` 用清单里的段落序号。章标题识别覆盖 `引子／序章／第N章／行间（可带副标题，`行　间` 的排版空格先折叠）／深度N（外典书库的专用后缀，写作 `DepthN`）／终章／后记／尾声`；识别不出的条目骨架留空 `fname`，由人工在计划里补。计划是任务工作产物，放 `.cache/epub-work/import/`，不提交。
- 自动计划骨架先比较交稿章数与日文内容文件数，存在未匹配章节时阻断，不写出截断的计划；显式 `--plan` 保留人工确认的章节映射，逐项核对其引用。交稿清单、汇总、计划与缺口报告的全部输出目标在首次写入前统一校验：避开输入交稿／计划、素材、日文参考和成品目录，输出之间也不能重叠；路径别名按实际目标检查。接入点：`volume-import` 第 1、2 步。
- `import_build_text.py` 渲染正文（固定行模板、`<ruby>`、Note 页与脚注引用）。**写盘前逐章断言物理行数与日文一致，任何一章不齐整批不写**；只清段落首尾的 ASCII 空格与不换行空格，段内全角空格（对齐／分字）原样保留。译注正文在正文渲染时已由 `esc_ruby` 转成可安全嵌入的行内 XML（含 `<ruby>`／`<b>`），写 Note 页时**原样写入**，不得二次转义（否则译注里的注音会退化成 `&lt;ruby&gt;` 字面文本）。
- 计划的章节 `fname` 必须是单个 `.xhtml` 文件名，按不区分大小写判重；绝对路径、目录分隔符及越界输出阻断。正文工具在任何写入前逐项核对实际目标。显式 `--report` 在预览时可写报告，但须避开计划、交稿、素材、日文参考和成品目录；执行模式的报告与正文写入一并回滚。
- `import_images.py`：`suggest` 每次运行只需为每幅日文原图计算一次 dHash，各份素材取距离最小的候选，同距取文件排序在前者。`apply` 复制并校验作品号前缀、可解码性与指纹，低置信项必须人工看图。`apply` 子命令与 `import_build_wrappers.py` 的显式 `--report` 在预览时也写计划报告，标明未产出；执行成功的报告标明已写入。两入口在任何写入前检查报告目标，拒绝覆盖计划／制作材料，或落入素材、模板、日文参考及成品目录，路径别名同样检查；报告原子写入，执行模式的报告与本批成品写入一并回滚。
- `import_build_wrappers.py` 从模板书取样式表、container 与 calibre 元数据块，生成包装页（Cover／Information／Introduction，计划里有 `role=illustration` 彩页时再加 Illustrations）与 `nav.xhtml`／`toc.ncx`／`content.opf`／`mimetype`。`--info`／`--intro` 是页面 L4 起的内容行（第 1 行 h1、第 2 行空行占位），由用户素材决定；简介页文件名默认 `<作品号>-Introduction.xhtml`，计划里写 `intro_fname` 可让它占某个内容序（S5 外典书库用 `-01`，与日文侧整页作品扉页同序）；manifest 的 item id 用 `id-t{n}`，避免与 metadata 的 `id-1`／`id-2` 冲突（calibre 会报 `DuplicateId`）；`--calibre-id` 默认省略——由智能体生成成品时不写入 `<dc:identifier>calibre:…</dc:identifier>`（不照抄模板书库号），仅在用户显式指定时传入。
- 六步之后走 `publish_preflight.py --source EPUB --jp-root .cache/epub-work/japanese-text --only-books …`（单入口覆盖字符规范化 0 命中、对齐、健康、译注、翻译规范 error 级、术语锚点与截断），再补跑 `check_epub_validity.py` 和 `check_translation_spec.py --root EPUB --pattern "*S4_04*"`（替换为本卷作品号）。按[新书导入流程](../.agents/skills/volume-import/SKILL.md)审阅完整报告，修正已核实的问题并复检后走 C1 发布。

`import_align_plan.py` 在一次调用中解析交稿并分章一次，自动生成的计划骨架与缺口报告使用相同的章节和段落序号。

### BW 提取预处理

```powershell
python tools/bw_preprocess.py 原始.epub --book-id S4_05 --check
python tools/bw_preprocess.py 原始.epub --book-id S4_05 --header-map 映射.json --out 暂存输出 --apply --staging
python tools/bw_preprocess.py 显式分页目录 --dry-run
python tools/bw_preprocess.py 显式章节目录 --merged --check
```

默认预览，`--apply` 才写入；`.epub` 写入必须显式 `--out --staging`，保留源文件并产出预处理包。目录目标在 `EPUB/` 可直接 `--apply`；临时目录就地处理需 `--apply --staging`。`--rules` 指定规则表。`--unpacked` 额外生成解包目录，`--unpacked-dir` 指定其父目录。同一本的包和目录全部准备好后才替换目标，安装失败则一起回滚。完整参数由 `--help` 提供。

批量写入先核对全部待产出的包名与目录，重名、目录相互包含或覆盖输入材料时，首本写入前即终止。默认跳过的画集不占用输出名。

分页契约要求 L3 的 `main` 容器，供合并器定位正文。处理原始 EPUB 时，显式指定或自动识别作品号后会在包内合并分页并更新资源和目录引用，`--unpacked` 展开的是合并后的工作源，不要再合并一次。`--merged` 只适用于目录，按合并后契约验证。`--check` 在内存模拟转换、重命名和资源更新，正常产出使用同一门禁。

`--book-id` 只用于已确认作品号和内容顺序的包。显式逐页映射保存在 `bw_page_header_overrides.json` 或 `--header-map` 指定文件中，正整数为内容序、null 为包装页；缺页、额外页或非法序号均阻断。图片前缀与全部引用同步更新。无标题尾声／附录边界必须按 [EPUB 命名规范](../docs/epub-naming-spec.md) 与 [EPUB 结构规范](../docs/epub-structure-spec.md) 的附录边界确认，不能以 h1 或页码猜测。

整本纯图册没有文本输入时跳过，不输出产物；`--force-image-only` 是显式强制开关。`S6_24.12.10` 画集本身不归档，其中 SS 的独立转录 EPUB 已恢复常规配对，不能把画集例外套给 SS。

**S1_25 按篇配对**。用 `python tools/bw_preprocess.py 原始.epub --book-id S1_25 --out 暂存输出 --unpacked --apply --staging` 生成工作源。按原版目录核实五个分页组，输出与中文同名的 `S1_25-Stiyl_Magnus.xhtml`、`S1_25-Mark_Space.xhtml`、`S1_25-Kamijou_Touma.xhtml`、`S1_25-Uiharu_Kazari.xhtml` 和 `S1_25-Afterwords.xhtml`。全书扉页和书末附录保留原名。史提尔篇按六段正文起页恢复小节，上条篇按两侧文字合并两组断段，后记按分节与署名整理留白。仅在确认没有有效引用时移除校样样式与出版社标志。已合并的五篇按实际文件校验，不再套用分页替换规则。`--merged --check` 会拒绝缺篇和残留的数字合卷。用 `check_alignment.py --book S1_25 --require-jp --strict` 核对五篇，以中文文件名及行号直接查询日文原句。

### 分页合并

```powershell
python tools/merge_bw_pages.py 分页目录 --book S4_05 --dry-run
python tools/merge_bw_pages.py 分页目录 --book S4_05 --out 显式章节输出 --apply --staging
```

默认预览，`--apply` 必须显式 `--out`；目标在 `EPUB/` 无需暂存开关，临时输出加 `--staging`。输入须经过 BW 预处理，输出章节已套固定模板。带表头输入保留已确认内容序；作品号混用、非法零序号、冲突或重复序号阻断。没有表头的历史页仅生成临时顺序，最终语义命名须人工确认并更新资源引用。

按 [EPUB 结构规范](../docs/epub-structure-spec.md) 的换页衔接与图片行规则处理 pb、篇首图片与标题；目录标题仅精确匹配单元首页时补入，缺失则保留槽位并报告。文本跨页是否同一段断续、图片归属、标题边界和残留噪声输出待确认项，不自动改译文。

图片分页标记由共享 `add_class_pb` 写在既有外层块：p 包装图标在 p，整行 SVG 标在 SVG；保留原有 class、图片引用、尺寸与 viewBox，不额外包 p、不增删行。章尾整页图片也属于图片边界。BW 合并入口复用 `inject_pb_css` 注入分页样式及 `svg.pb` 块级显示保护，已有 `.pb` 规则不能成为漏掉 SVG 保护的理由。该合同落实 [EPUB 结构规范](../docs/epub-structure-spec.md) 的换页衔接与 [EPUB 排版规范](../docs/epub-css-layout-spec.md) 的图片排版，本文不另立规则。

### S5 合订卷拆分

```powershell
python tools/split_s5_epubs.py 显式源目录 --packed-out 显式打包暂存 --unpacked-out 显式解包暂存
python tools/split_s5_epubs.py 显式源目录 --packed-out 显式打包暂存 --unpacked-out 显式解包暂存 --apply
```

默认预览；两个输出路径均必填，视作显式暂存，不能位于仓库缓存或 OneDrive。`SPLIT_SPECS` 是已确认源卷与页区间的唯一实现数据，新增卷／源重排先核对页区间再改规格。全部指定源、规格、页区间、资源与产物契约在输出前完成验证；源缺失、页缺失或任一契约失败非零退出且不输出成功产物。复用 BW 预处理／合并／资源重命名与容器验证，不另维护第二套导入规则。

前两卷的合订卷后记在原版为独立分页（第一卷 `p-027.xhtml` 归神裂火织篇、第二卷 `p-021.xhtml` 归学艺都市篇），均按[外典表头](../docs/epub-naming-spec.md#1-xhtml-表头)生成第十单元，核对页序、标题、分段分隔、底字与读音并保留末篇正文分页边界；四个相关日文包按实际引用收集样式并生成单书 `nav.xhtml`，产物已合并，可直接用 `bw_preprocess.py --merged --check` 核验。Cold Game 仍仅作单侧模板检查，日文 `S5_02_03-01` 残留独占后记标题即阻断。

### EPUB → DOCX

```powershell
python tools/epub2docx.py 源.epub --out 显式交稿输出 --dry-run
python tools/epub2docx.py 源.epub --out 显式交稿输出 --apply --staging
```

默认预览；`--apply` 必须显式 `--out`，临时输出需 `--staging`。读包或单本解包目录，在临时副本把 ruby 还原为 `|基文[注音]`，调用 calibre `ebook-convert`。`--ebook-convert` 指定转换器，`--extra` 可重复传参数，`--keep-src-epub` 保留转换中间包，`--pattern` 筛选目录，`--quiet` 仅错误与汇总。源不修改。

### DOCX → EPUB

```powershell
python tools/docx2epub.py 交稿.docx --out 显式构建输出 --dry-run
python tools/docx2epub.py 交稿.docx --out 显式构建输出 --unpacked 显式解包输出 --apply --staging
```

默认预览；`--apply` 必须显式 `--out`，或 `--no-pack` 时显式 `--unpacked`；临时输出需 `--staging`。读交稿并生成 X 版 EPUB，恢复 ruby、Note 与模板。作品身份不足时显式 `--series`／`--volume`，可传 `--title`／`--author`／`--language`、`--css`、`--images-from`、`--cover`、重复 `--illustrations-before`／`--illustrations-after`。`--no-pack` 只生成解包产物，`--pattern` 筛选、`--quiet` 控制显示。有包输出复用 `package_book`，`--no-pack` 也执行资源／容器校验。推荐先转换到暂存并验证后再进入归档；交稿规范不在成品规范里反向要求。

批量转换先按作品号和最终书名核对目标，重名或目录相互包含时，首本写入前即终止。输出目标须避开本批交稿及显式输入材料。同时请求 EPUB 与解包目录时，每本交稿只生成一份书目录，打包读取这份目录。两种产物一起就绪后再替换目标，安装失败则恢复该书的旧产物。

两种交稿译注记号 `【译注：…】`／`（译注：…）` 混用时也按正文从左到右分配初始 ID，Note 列表遵循首次引用顺序。译注内已转义的文字与 ruby／强调标签直接作为行内 XML 写入 Note；同一规则用于分步正文导入。

## C3 成品结构与配对修复

写盘型结构修复：模板、标题、序号、页边界、图片行、Note。判定通过与否属于 C4，本簇不负责宣布「已对齐」。标题／页边界的语义未确认时，工具输出待人工项并保留内容；译文选词不由结构工具自动处理。

归档规范化和修复入口默认只预览，显式 `--apply` 才写。`--staging` 只允许仓库目录树之外的显式暂存目录；共享路径保护拒绝写入仓库根及仓内任意子目录（含 `.cache`）与 OneDrive 内容。单侧修改指定 `EPUB/`；配对修改使用 `--root EPUB --jp-root .cache/epub-work/japanese-text`，日文目录仅读。双侧暂存处理使用 `--cache <暂存根> --staging`，暂存根包含 `chinese-text/` 和 `japanese-text/`。`--dry-run` 保留为预览兼容参数，与 `--apply` 互斥；它不代替写入授权或路径验证。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `normalize_single.py` | `python tools/normalize_single.py --dir EPUB/某书/OEBPS/Text [--apply]` | 预览默认；写 `EPUB/`；`--staging` 写显式暂存 | 共用模板规则；未知暂存路径按路径识别，不保证双侧对齐【无】 | CLI：`test_edit_safety.py`；模板规则：`test_xhtml_and_merge.py` |
| `normalize_paired.py` | `python tools/normalize_paired.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01 [--apply]` | 预览默认；归档模式只写中文，日文只读；双侧暂存模式才可改两侧 | 配对写入验证行数，不靠重排凑齐【无】 | CLI：`test_normalize_paired_scope.py`、`test_edit_safety.py`；模板规则：`test_xhtml_and_merge.py` |
| `migrate_heading_breaks.py` | `python tools/migrate_heading_breaks.py --cache EPUB --book "*S1_01*" [--apply]` | 预览默认；写同一书 XHTML 与被引用 CSS | 全书预检未知结构、路径越界、样式缺失与按层文字不变，任一失败不开始写入【无】 | `test_heading_breaks.py` |
| `shift_content_sequences.py` | `python tools/shift_content_sequences.py EPUB/某书 --work-id S4_05 --offset 1 [--apply]` | 预览默认；改序号、文件名与 XHTML／OPF／NCX／nav／CSS／SVG 引用 | 重命名碰撞、不合法序号；歧义旧裸页引用保持不动并报告【无】 | `test_shift_content_sequences.py`、`test_sync_and_rename.py` |
| `fix_empty_placeholders.py` | `python tools/fix_empty_placeholders.py --cache 显式书籍根 [--apply]` | 预览默认；删除编号空页、前移后续序号与引用 | 空页资格（无文本、无图/SVG）与前后邻居条件；OPF／NCX／nav 条目连带删除【无】 | `test_sync_and_rename.py`、`test_edit_safety.py`（动态） |
| `fix_legacy_pagebreak_br.py` | `python tools/fix_legacy_pagebreak_br.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01 [--apply]` | 预览默认；只写中文，日文只读 | 逐边界比较两侧 `<br/>` 连段数量；数量一致不得删，超差拒删交人工【P4】 | `test_fix_legacy_pagebreak_br.py`、`test_edit_safety.py`、`test_xhtml_structure.py` |
| `restore_cn_scene_breaks.py` | `python tools/restore_cn_scene_breaks.py --root EPUB --jp-root … --book S6_22.06.10 [--apply]` | 预览默认；只写中文 | 只补有源证据且总差额一致的场景分隔；条件不足拒绝【P4】 | `test_restore_cn_scene_breaks.py`、`test_edit_safety.py` |
| `sync_pb_tags.py` | `python tools/sync_pb_tags.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01 [--apply]` | 预览默认；只写中文 | 段落一一对应时补 class，不增删行；不一一对应即拒绝【P4】 | `test_xhtml_structure.py`、`test_edit_safety.py` |
| `wrap_cn_image_lines.py` | `python tools/wrap_cn_image_lines.py --root EPUB --book S1_01 [--wrap-only] [--apply]` | 预览默认；写中文归档／显式暂存中文 | 图片专用容器、配平与行数不变量；`--wrap-only` 仅包装裸 img、不删结构行【无】 | `test_wrap_cn_image_lines.py`、`test_edit_safety.py`（动态） |
| `reorder_notes.py` | `python tools/reorder_notes.py --root EPUB --pattern "*S1_01*" [--apply] [--no-backup]` | 预览默认；只重排 Note 条目，保留 ID 与正文引用；备份默认 `.cache/reorder-backup/` | 完整引用预检（条目、ID、正文引用），不通过不写；**容器非 `<ul>…</ul>` 时显式拒绝并报告**（规范要求 `<ul>`，`<ol>` 不抛异常）【无】 | CLI：`test_edit_safety.py`；共享规则：`test_docx_and_notes.py` |

局部任务的范围入口：single 选显式文件／`--dir`／文件 pattern；paired 选重复 `--book`／`--file` 或单书根；heading 选重复 `--book` glob；shift 与 empty 指定单书根；legacy／restore／pb／wrap 用 `--book`；notes 用书名 `--pattern`。省略筛选时可能处理整个根目录，`--apply` 仅切换写入模式，不缩小范围。

### 固定模板规范化

```powershell
python tools/normalize_single.py --dir EPUB/某书/OEBPS/Text
python tools/normalize_single.py --dir EPUB/某书/OEBPS/Text --apply
python tools/normalize_paired.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01
python tools/normalize_paired.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01 --apply
python tools/normalize_paired.py --root EPUB --jp-root .cache/epub-work/japanese-text --file "EPUB/某书/OEBPS/Text/S1_01-01_Prologue.xhtml"
python tools/normalize_paired.py --cache 暂存根 --staging --apply
```

single 只处理命令行指定文件或 `--dir`／`--pattern`，可用 `--side cn|jp` 明确重建侧；归档默认中文，未知暂存路径按路径识别，不保证双侧对齐。paired 的 `--root`／`--jp-root` 接受库根或单书目录；`--book <完整作品号>` 与 `--file <中文 XHTML 路径>` 均可重复，文件路径相对当前目录，二者求交后才索引和预检。未知作品、无效／越界文件及空交集非零退出；选中表头有重复仍阻断，无关作品或表头不参与检查。不加筛选参数处理所给根目录全部内容。所选普通正文缺日文作品或文件时整批预检失败，写入前停止；仅单侧模板处理用 single。已裁定结构特例仍列明跳过，中文单有的包装页按单侧模板处理。归档模式仅读日文，双侧暂存模式只修改选中的中日文件。两者调用 `xhtml_template.py`，不承担历史多层标题语义迁移。行模板规则与豁免事实分别在 [EPUB 结构规范](../docs/epub-structure-spec.md) 和 `alignment_rules.py`。

### 多层标题迁移

```powershell
python tools/migrate_heading_breaks.py --cache EPUB --book "*S1_01*"
python tools/migrate_heading_breaks.py --cache EPUB --book "*S1_01*" --apply
```

`--book GLOB` 可重复，`--verbose` 逐书列计划。按整书计划同时改变 XHTML／被引用 CSS，预检未知结构、路径越界、样式缺失和分层文字变化，任一失败不开始写入；写入失败回滚该书已写文件。它负责迁移合同，标题正文规范在 [EPUB 结构规范](../docs/epub-structure-spec.md)。

### 内容序平移与空页清理

```powershell
python tools/shift_content_sequences.py EPUB/某书 --work-id S4_05 --offset 1
python tools/shift_content_sequences.py EPUB/某书 --work-id S4_05 --offset 1 --apply
python tools/fix_empty_placeholders.py --cache 显式书籍根
```

shift 用单次映射改文件与 XHTML/OPF/NCX/nav/CSS/SVG/XML 引用，防止相邻序号级联覆盖；歧义旧裸页引用保持不动并报告。空页工具只删除经判定无文本、无图/SVG 的编号页并前移后续序号，同样以单次映射改写引用并在落盘前校验 XML 良构性，将文件删改、容器目录条目摘除与引用重写纳入同一 `rollback_paths` 事务；默认预览、`--apply` 写入。日文修改在显式暂存模式完成，不修改参考缓存。

shift 将引用改写、源文件、两阶段临时文件和目标文件纳入同一回滚范围；任一写入或重命名失败时恢复执行前内容与文件名。

### 配对页边界修复

```powershell
python tools/fix_legacy_pagebreak_br.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01
python tools/restore_cn_scene_breaks.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S6_22.06.10
python tools/sync_pb_tags.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01
```

这些入口默认预览，确认后加 `--apply`；只写中文，日文仅读。配对收集先核对整个选定范围，缺参考作品／正文、未知选书或空书目录时非零退出，不把它们当成「无需修改」；已登记非配对作品与结构特例保持豁免。legacy 删除逐边界确认的多余旧换页行；restore 只补有源证据且总差额一致的场景分隔；pb 在一一对应段落添加缺失 class，不增删行。行数、块类型或差额条件不足时拒绝；真实一段对多段关系先人工确认语义，不由这些工具拆合。

### 中文图片行包装

```powershell
python tools/wrap_cn_image_lines.py --root EPUB --book S1_01 --wrap-only
python tools/wrap_cn_image_lines.py --root EPUB --jp-root .cache/epub-work/japanese-text --book S1_01 --apply
```

`--wrap-only` 仅包装裸 img，现有 div 保留，不删结构行；完整模式只接受配平的图片专用 div 区段，容器只允许可迁移的 class，遇 id、style、命名空间或其它属性时整批拒绝，保全跳转与排版语义。普通正文删除结构行前必须找到同表头日文文件，并验证改写后的行数与行类型。缺对应文件、空参考、重复表头或配对不符时整批拒绝；不因日文目录存在就允许删除。包含正文的 div 不处理，中文单有的包装页不要求正文配对。所有候选先预检再写入，写失败回滚本批次；未知选书或无 XHTML 输入非零。输出修改计划与拒绝原因，默认预览。

### Note 顺序重排

```powershell
python tools/reorder_notes.py --root EPUB --pattern "*S1_01*"
python tools/reorder_notes.py --root EPUB --pattern "*S1_01*" --apply --no-backup
```

写入前先检查条目可解析、ID 无重复且条目与正文引用完整对应，再按正文首次引用顺序计划 Note 列表的物理排列；只移动已有 `<li>`，不重写条目内容、`id`、`href` 或正文。缺号或数字顺序不同不触发修改；稳定标识与新增 ID 分配规则见 [EPUB 结构规范](../docs/epub-structure-spec.md) 四。报告保留兼容字段：`mapping` 中每个旧 ID 映射到自身，`ref_rewrites` 恒为 0，`files_touched` 只列实际改动的 Note 文件。默认预览，备份默认 `.cache/reorder-backup/`，它是工作产物而非正文编辑目标；可用 `--backup` 指定，`--no-backup` 用于已由 Git 保存的归档或 CI。`--pattern` 限定书籍。参数中的 `--cache` 是读源兼容入口，不能用于写缓存。顺序判定本身在 C4 的 `check_note_order.py`。

## C4 门禁与体检

只读阻断与诊断：判定通过与否，不改内容。修的理由与工具在 C3，内容级改动在 C5。门禁必须有能触发失败的最小反例（见 C0 的验证要求）。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `check_alignment.py` | `python tools/check_alignment.py --root EPUB --jp-root .cache/epub-work/japanese-text --strict` | 只读；写 `--output` 报告 | 模板、原子块、完整表头、行数与 h1/h2/图片/br/pb 位置；strict 非零【P4】 | `test_alignment.py` |
| `diff_paired_lines.py` | `python tools/diff_paired_lines.py --work S3_01 --tsv 显式报告.tsv` | 只读；写 TSV／HTML 诊断 | 行号对齐；不等长时序列诊断，不修正文【无】 | `test_diff_paired_lines.py` |
| `check_semantic_alignment.py` | `python tools/check_semantic_alignment.py --work S3_01 --strict` | 只读；写语义诊断报告；L2 模型运行时只读 | strict 全范围 L2；环境失败及未通过结果非零【P4】 | `test_check_semantic_alignment.py`、`test_diff_paired_lines.py` |
| `check_note_order.py` | `python tools/check_note_order.py --root EPUB` | 只读；写 TSV／JSON／Markdown | 未定义／重复／未引用与阅读顺序问题【无】 | `test_check_note_order.py`；共享规则：`test_docx_and_notes.py` |
| `check_epub_health.py` | `python tools/check_epub_health.py --root EPUB --strict` | 只读；写显式 TSV／JSON | 单侧项目规约；strict 遇 error 非零【P4】 | `test_check_epub_health.py`（每项含负例） |
| `check_translation_spec.py` | `python tools/check_translation_spec.py --root EPUB --output 显式报告目录` | 只读；写 TSV／JSON／Markdown | P1–P27 规则报告；**error 级由 `publish_preflight.py` 接入发布阻断**【P3】，warning／info 不自动当缺陷 | `test_translation_spec.py` |
| `check_translation_table.py` | `python tools/check_translation_table.py --table 显式译名表.xlsx --strict` | 只读外部 xlsx＋日文缓存＋中文归档＋译名裁定总表；写本地核对报告 | 折叠 → 同形例外 → 裁定表（含注音判定）→ 译名表；strict 存在待判未落地项非零【无】 | `test_check_translation_table.py` |
| `check_term_anchors.py` | `python tools/check_term_anchors.py --strict`／`--book S5_01_02` | 只读中文归档＋日文缓存＋译名裁定总表；写 `--out` TSV | 日文裁定锚点出现、中文却用裁定表登记的误形时命中；塔罗牌名等语境例外；strict 命中非零【P3】 | `test_check_term_anchors.py` |
| `check_paired_text.py` | `python tools/check_paired_text.py --book S5_01_02 --strict` | 只读中文归档＋日文缓存；写 `--out` TSV | 对话行「中文只剩短语、日文是完整长句」判整句截断，strict 命中非零【P3】；注音覆盖比值只进报告、不阻断 | `test_paired_text.py` |
| `compare_epub_images.py` | `python tools/compare_epub_images.py --root EPUB --jp-root 日文参考目录 --pattern "*S3_*" --output 显式报告目录` | 只读；写图片核对报告 | 字节／像素相同与感知候选分开；缺参考或零图片覆盖非零，候选需视觉确认【P5】 | `test_compare_epub_images.py` |
| `check_epub_validity.py` | `python tools/check_epub_validity.py EPUB --structural --strict` | 只读；写显式报告；系统临时解包 | calibre 补充检查；strict 过滤后仍有问题为 1，环境／输入前提错误为 2【无】 | `test_calibre_validity.py` |
| `check_project_docs.py` | `python tools/check_project_docs.py` | 只读；终端报告 | 本地链接／锚点、索引登记与回指、工具簇归属、单一来源与裁定表日期（备注／候选列不写日期）；缺项非零【无】 | `test_check_project_docs.py` |
| `check_environment.py` | `python tools/check_environment.py --profile core` | 只读环境；终端／JSON 报告 | 所选依赖导入或显式本地模型验证失败为 2；不检查书籍【无】 | `test_check_environment.py` |
| `check_echo.py` | `python tools/check_echo.py --book S1_01 --book S1_02`／`--convention "<日文正则>" --convention-words "<中文正则表>"` | 只读；写 `--out` 候选清单或惯例报告 | 只定位呼应候选（片段多译／同源复现／引述回指／短平行句／术语多译／模式复述／子句跨缝）与全库用词分布，不判定、不阻断【无】 | `test_check_echo.py` |
| `check_illustration_mapping.py` | `python tools/check_illustration_mapping.py [--doc …] [--tsv …] [--cn-root …] [--jp-root …] [--diff [REF]] [--book …] [--json]` | 只读 `docs/illustration-text-mapping.md`／`.tsv`、中文 `EPUB/` 与日文缓存（可选执行 Git 差异影响扫描）；写 `--json` 显式报告 | 双向核对物理行号、正文原句、图片存在性与重嵌清单自洽；拦截 `.md` 与 `.tsv` 双写；不一致或触发联动即非零并输出 `【插图文本联动提醒】`；`--diff` 报告改动命中的插图行／目录彩图标题／插图资源；显式缓存／输入缺失或 Git 失败为 2（已接入 CI 与发布检查）【P3】 | `test_check_illustration_mapping.py`、`test_publish_preflight.py` |
| `check_speech_habits.py` | `python tools/check_speech_habits.py [--export] [--out …] [--quiet]` | 只读 `docs/translation-name-rulings.md` §6；`--export` 原子写出本地 `.cache/character-speech-habits.csv` | 7 列表头与列序、非空表、`角色`/`日文锚点`/`裁定` 非空、`(角色, 日文锚点)` 唯一、`判定` 与 `机检` 取值合法；有问题非零，输入缺失或结构异常为 2（已接入 CI 与发布检查）【无】 | `test_check_speech_habits.py` |

- **依赖**：`compare_epub_images.py` 与 `image_signature.py` 需要可选的 Pillow，安装见 [独立环境配置](#创建与核验独立环境)；ImageHash 只补充感知哈希。CI 保留标准库运行方式，缺 Pillow 的用例跳过；维护环境安装依赖后实际运行这些用例。

### 呼应检查

```powershell
python tools/check_echo.py --book S1_01 --book S1_02
python tools/check_echo.py --book S1_01 --out .cache/epub-work/echo-check
python tools/check_echo.py --book S1_01 --out <E-root> --candidates <E-root>/candidates.json
python tools/check_echo.py --book S1_01 --include-marker-quotes   # 实验分支，候选量大
python tools/check_echo.py --book S1_01 --no-pattern-pairs         # 关掉类 6「模式复述」
python tools/check_echo.py --book S1_01 --no-clause-pairs          # 关掉类 7「子句跨缝」
python tools/check_echo.py --book S2_19 --cross-book               # 跨前序卷检索整行『…』引文出处
python tools/check_echo.py --book S2_19 --cross-books S2_18        # 限定跨卷检索的前序作品号
```

定位作品内「应当一致」的呼应点候选：**同一日文片段在作品内出现多次而中文译法不一致**（并按 `实词／语体／虚词` 标注差异性质、据此排序）、**日文相似行对**（原句及其引述／复现形态）、**日语侧引文回全文找出的疑似出处**（`『…』` 引用符、邻近前文中的 `だって／だと／とは／ですって／って` 等近距局部反问引述，以及默认关闭的全卷 `って／とか` 引述助词）、**短平行句**（相邻两行日文只换一个名词、中文量词／结构不一致；按 `量词／功能词／实词` 排序）、**术语多译**（同一日文术语在作品内多次出现而中文用了不同写法；按日文术语聚合，补类 1 的片段盲区）、**模式复述**（共享日文段落在中间／短句谓述出现在长行；按 `类4 中间共享／类2 长度断档` 与证据档位列）、**子句跨缝**（按引号与 `。！？!?` 切句后跨行复用同一子句，支持 ≤2 字纯假名助词微差，补前六类盲区）。默认读 `EPUB/` 与 `.cache/epub-work/japanese-text/`，按内容序配平行号；输出 `--out` 目录下每作品一份 `*-呼应候选.md` 与 `summary.md`。

配对使用 `xhtml_structure.py` 的共享表头索引，排除包装页；`alignment_rules.py` 已登记的非同一形态作品、人工对齐、文本化图片与特殊配对单元不做通用逐行比较，逐项说明跳过原因。普通单元缺对照、行数不等或行类型错位时跳过该单元；同侧重复表头时跳过整部作品，均不猜测偏移或把不可靠记录送入候选／惯例统计。

候选模式和惯例模式均要求至少有可靠配对行；根目录缺失、请求作品无可用配对或全部配对被拒绝时返回 2。部分覆盖仍可生成诊断报告，并在终端、作品报告及汇总保留未核验原因；有可靠配对而没有候选或模式命中时返回 0。

相似行召回使用覆盖全部起点的 n-gram 倒排索引，单字插入／删除造成的位移不会因奇偶起点不同而丢失全部公共键；相似度阈值和高频片段降噪仍单独生效。全位置桶超过 40 行时回退原有偶数起点桶，该桶仍超过 40 行则忽略，避免扩充索引反而滤掉原先由稀疏桶召回的句对。

引述候选带三级证据：`relation` = `exact`（日语逐字同形）／`wraps`（**引述升级**：引述比被引处更完整更逐字，被引处必须就是引述的版本）／`within`／`fuzzy`；`cn_class` = 中文两侧差异性质；`fragment` = 引述整体改写（fuzzy 且覆盖率不足）时仍被逐字照抄的那一段（≥ `--quote-frag-min`，默认 12 字且含实字），报告里记作 `⇄片段复现`——回忆／转述常是「前半改口、后半照抄」，这一段两侧中文必须对应。默认同时在同文件邻近前文（助词反问 12 行／无助词短反问 6 行）内检索 `だって／だと／とは／ですって／って` 收尾或 4–10 字短问句的「近距引述」，仅保留中文尚未形成对应者，以免漏检无 `『…』` 的局部反问（如 `S1_13-08` L440↔L443 `もう二度と`、`S2_03-02` L178↔L179 `スーツケース`）。`--include-marker-quotes` 额外扫全卷 `って／とか／だって／と+引用动词` 形态的改写式引述（日文措辞与全文不同、中文仍保留引号与回指词），**候选量约为默认的 3 倍且需人工筛**，只在通校收尾专查时开。传入 `--cross-book` 时，类 3 额外对整行独立的 `『…』` 引文在同系列或 `S1`/`S2`/`S3` 主线前序卷中检索跨卷出处（`--cross-books <作品号,...>` 可限定前序作品并隐含开启该模式），输出标注 `[跨卷]` 与出处作品号，仅保留中文存在差异的候选。

短平行句（类 4）补的是类 1／类 2 的长度盲区：按「同文件、行距 ≤ `--short-window`（默认 1）、日文长度 6–24 字、最长公共前后缀 ≥4、序列相似度 ≥0.5、中文不同」收候选，并按差异性质排序：`量词`（共享日文数词、中文量词不一致）最高优先，`功能词` 次之，`实词` 最后。阈值可用 `--short-window／--short-min／--short-max／--short-affix／--short-ratio` 调整。

模式复述（类 6）补两类结构盲区：共享片段落在中间（前后缀均不足 4 字）以及「短句 + 长叙述」长度断档。按「同文件、行距 ≤ `--pattern-window`（默认 6）、最长公共子串 ≥ `--pattern-min-span`（默认 5）且占较短行 ≥ `--pattern-min-share`（默认 0.35）、公共前后缀 < `--pattern-affix`（默认 4）」定位共享段，要求含实字与谓述成分、至少一侧是引号对话或「と＋引述动词」，并按 `单处实词替换`／`长行开头复述`／`引述回响` 分档报告（排除已被类 1／2／4 覆盖的对）。默认开启，`--no-pattern-pairs` 关闭。

子句跨缝（类 7）补多句长对话内嵌子句跨距离复现且带助词微差的盲区：按引号与 `。！？!?` 切出子句 → 5-gram 倒排（跳过频次 > 30 的常见词段）→ 最长公共子串向左右各桥接至多 `--clause-max-gap`（默认 2）个纯假名字符，要求至少一侧在引号内、总共享字数 ≥ `--clause-min-span`（默认 10）且占较短子句 ≥ `--clause-min-share`（默认 0.45）、含汉字与谓述成分且实字总长 ≥ 2；跳过已被类 1／2／4／6 覆盖的对及中文已逐词对应的行对，按双侧引号、含助词微差与共享字数排序（`[gap_a/gap_b]` 标出跨助词位置）。默认开启，`--no-clause-pairs` 关闭。

术语多译（类 5）按「片假名连写 ≥4 字或汉字连写 ≥3 字」聚合同一术语的出现行，在中文侧术语位置附近找 2–6 字候选词；要求每种写法至少出现 2 行、提升倍数 ≥ `--term-lift`（默认 8）、与术语的平均位置偏差 ≤ `--term-drift`（默认 0.12）、几乎不共现且合起来覆盖全部出现行（`--term-union` 默认 1.0）。默认只收出现 3–60 行的术语（`--term-min-lines`／`--term-max-lines`）。本类对同句修饰语与相邻名词截断较敏感，须逐组回原文判定。

**降噪规则**：元数据行（`<title>`／`<meta>`／`<link>`／XML 声明）不参与；含长音／重复假名串的行不进类 2 与类 4；类 3 要求**出处在引述处之前**，`fuzzy` 要求覆盖率 ≥ 0.8，不足时改看最长公共片段（≥ `--quote-frag-min` 默认 12 字且含实字、2-gram 重复率 <0.45，满足即按 `⇄片段复现` 报出）；纯专名／名词短语引文（不含平假名）不列为候选；类 4 排除中文相同、超窗口与超长行。

只读、不判定、不设阈值：输出是**候选**，构成呼应与否、哪一侧该改，必须逐条回日文原文核对（流程与判定纪律见 [校对复核 skill](../.agents/skills/proofread-review/SKILL.md)）。差异性质只是提示——`实词` 不必然是异译，`虚词` 也不必然能并存；中文两侧字形不同不等于必须统一，判断依据是日语侧的语气层。

`--candidates` 在常规 Markdown 之外写入新的结构化候选，适用于呼应检索，不能与 `--convention` 合用。每个候选保留类型、检出依据和全部中日端点。检索覆盖、前序卷与跳过原因单列，参与检索的可靠配对文件保留版本，包括未命中候选的文件。目标须为独立复核目录或仓库外新 JSON，拒绝覆盖，后续见[校对复核会话](#校对复核会话)。

### 全库惯例统计

`check_echo.py --convention` 统计所选作品中的译法分布。跨工作树汇总按[全库检查范围](../docs/agents/prerelease.md#全库检查范围)选书，取形依据见[翻译规范 §4.8](../docs/translation-spec.md#4-语义与信息)。

```powershell
python tools/check_echo.py --convention "呆れたように息を吐" --convention "そっと息を吐" --convention-words "叹[气了息]|叹息|无奈,吐[出了气]|呼[出了]|呼气"
python tools/check_echo.py --convention "そっと息を吐" --convention-books "S5_03_02,S3_04" --convention-min-book 5
```

多个 `--convention` 各成一组、按给出顺序取首个命中（互斥分组）；日文正则按**连续文本**写即可，注音剥除留下的空格会自动忽略。`--convention-words` 是中文侧词表，**词条按正则解释**（避免助词隔开导致字面漏判）。`--convention-books` 限定作品，`--convention-min-book` 控制分卷分布只列达到该行数的作品。

输出含匹配总数、各词占比、**分卷分布**（用于识别例外卷——同一说法在各卷的倾向可能相反）与未分类样例（据此补词表）。终端与 `convention.md` 同时列出请求作品数、有可靠配对的作品数、模式命中作品数、可靠配对行数，以及部分覆盖、零覆盖的作品号和全部配对告警／跳过原因；重复作品号只统计一次。缺少根目录或没有中日目录交集也明确报告；有可靠配对但模式未命中的作品不算零覆盖。未分类只统计可靠配对中未命中词表的行，跳过的配对不计入它；未分类占比高说明词表覆盖不全，不代表该行没有译法，`0` 命中的词条同理。只统计、不判定，取形方向仍须回原文并结合裁定。

### 对齐检查

```powershell
python tools/check_alignment.py --strict
python tools/check_alignment.py --root EPUB --jp-root .cache/epub-work/japanese-text --strict
python tools/check_alignment.py --book S1_01 --jp-root .cache/epub-work/japanese-text --require-jp --strict
```

检查双侧模板及完整表头配对、行数和 h1/h2、图片、独占 br、pb 的物理位置。已确认配对规则只调整有依据的共同范围／顺序，其余结构差异照常阻断；位置规范唯一在 [EPUB 结构规范](../docs/epub-structure-spec.md)。支持 `--cache` 旧双侧根、`--root` 中文与 `--jp-root` 日文独立根、重复 `--book` 与 `--output` 报告；L6 标准正文必须为 p，中文列表包装页可为 li；中文作品级包装页原有多段语义 div 的开标记与完整首段 p 同行也可保留。裸 div 或裸文字不作标准正文豁免。普通模式完整报告后返回成功，strict 有问题非零。缺侧目录按空集合处理，不应据未配对书宣布双侧通过。例外从 `alignment_rules.py` 读取，报告应保留实际检查与未配对范围。

默认中文输入为 `EPUB/`，可选日文输入为参考缓存；显式 `--cache` 才从旧双侧缓存取中文。终端分别统计配对单元、未配对正文与已登记例外。单侧检查可独立完成；`--require-jp` 要求所选适用正文完整配对，覆盖不足返回 2，结构问题仍由 `--strict` 返回 1。显式路径不存在、空输入、未知作品与报告写入失败返回 2。

### 逐行漂移诊断

```powershell
python tools/diff_paired_lines.py --work S3_01 --tsv 显式报告.tsv
python tools/diff_paired_lines.py 日文.xhtml 中文.xhtml --html 显式诊断.html
```

同长度直接按物理行对齐，不等长才回退序列诊断；结果为结构／语义启发式候选，不作文字写入。默认中文归档与日文缓存，可用 `--root`／`--jp-root` 指定独立根；显式 `--cache` 保留旧双侧缓存模式，与独立根参数互斥。支持重复 `--work`、`--batch`、`--only-diff`、`--all`、`--no-progress`。零可检查配对返回 2；部分缺书／表头或重复表头写入终端与 TSV，`--strict` 时非零，普通诊断可保留部分报告。空文件不能当纯图片页通过，单表头定位歧义直接失败。HTML／TSV 只写报告。

### 语义逐行对齐

```powershell
python tools/check_semantic_alignment.py --l1-only
python tools/check_semantic_alignment.py --auto-audit --top 20
python tools/check_semantic_alignment.py --work S3_01 --strict
python tools/check_semantic_alignment.py --strict --vector-python 显式Python路径
```

L1 是 CPU 初筛，L2 使用多语言矢量模型分析窗口。非 strict 的 `--auto-audit` 默认只诊断前 20 项，`--top` 限制诊断数量；该输出不能称全范围门禁。

strict 的结构前检包含共同正文范围内的双侧正文存在性，单侧正文缺失返回 1，并在载入模型前停止。L2 仅在双侧均无正文的适用结构范围内豁免编码；单侧为空不能记作满分或完成。

strict 先执行结构前检，再对所选作品／表头范围执行 L2 完整检查，禁止与 `--l1-only` 或 `--top` 合用。已确认 `PAIR_RULES` 只解释对应结构差异；外典末章与独立后记分别全文核对，末尾多出或缺少的内容不得截去。模型、运行时或输入不完整时非零退出，不降级成“无问题”。输入与选书验证先于模型环境准备，零配对为 2；非 strict 报告也保留部分覆盖说明。`--include-exempt` 可用于人工诊断已登记豁免。默认中文归档与日文缓存，`--root`／`--jp-root` 指定独立根；显式 `--cache` 是旧双侧输入，与独立根互斥，`--out` 指定报告目录。

L2 环境按以下顺序选择：命令行 `--vector-python` 或兼容入口 `--betweenlines-dir`（二者互斥）优先于环境变量；无命令行配置时依次取 `INDEX_X_VECTOR_PYTHON`、兼容变量 `BETWEENLINES_PYTHON`、`BETWEENLINES_DIR`。Python 配置指向解释器，BetweenLines 目录配置只取其 `.venv`。显式配置无效直接失败，不改用其它环境。

无显式配置时，当前解释器具备依赖就直接运行；否则依次寻找本仓库 `.venv-vector`、`.venv` 的 Windows／POSIX Python，不再自动探测相邻仓库。找到环境后重启同一检查器并传回退出码，候选环境缺包时明确失败。安装及只读核验见 [创建与核验独立环境](#创建与核验独立环境)。记录实际 Python、依赖版本、模型与设备；模型结果仍需结合原文判断。

### Note 顺序检查

```powershell
python tools/check_note_order.py --root EPUB
```

只读检查 Note 条目的物理顺序是否等于正文首次引用顺序，并报告重复 ID、悬空引用与未引用条目；允许缺号与数字顺序不同，不检查数值连续性或数值排序。`notes_core.py` 优先按 `content.opf` 的 `<spine>` 阅读顺序扫描正文，缺 OPF 或未列入 spine 时回退表头内容序。支持单书多 Note 文件分别校验，并按 `href` 目标文件隔离引用（单 Note 书 JSON 键保持 `书目录名`，多 Note 书记为 `书目录名::Note文件名`）。ID 格式与属性由 `check_epub_health.py` 的 `note-structure` 检查。在输出目录生成 `note-order-check.tsv`／JSON／Markdown。TSV 每本 Note 一行，列为 `book`、`note_file`、`defined_order`、`appearance_order`、`first_appearance`、`issues`，复杂值用 JSON 单元格保全。输入根目录无效或报告写入失败时 stderr 诊断并返回 2；检查发现的问题仍按既有 strict 语义阻断。重排写入在 C3 的 `reorder_notes.py`，两者共享 `notes_core.py` 的阅读顺序。

默认中文输入为 `EPUB/`，`--root` 与兼容参数 `--cache` 互斥。没有选中书籍返回 2；选中书籍存在而无 Note 页返回 0，并说明「译注顺序检查不适用」，不声称核验了译注页。

### 单侧成品体检

```powershell
python tools/check_epub_health.py --root EPUB --strict
python tools/check_epub_health.py --only css-layout --tsv 显式报告.tsv
```

汇总既有项目规则，检查 XML、ruby（含 `</rt>` 尾随文本、基文括号配对及 `</ruby>` 后多余标点前空格）、残留 HTML 注释（`html-comment`，error 级接入发布预检）、正文原子块、标题、加粗（仅检表示傍点的 `<b>`，不动真加粗 `<strong>`）、悬空引用、图片资源、CSS 分页保护、**译注页结构**与**成品构成**；资源检查覆盖全部 CSS url／@import、SVG 和导航引用。主 `style.css` 检查完整布局声明，辅助 CSS 只阻断 html／body 非零左右边距，不能要求每份字体 CSS 重复主样式，不另立规则。`--pattern` 筛书、`--only` 选项、`--top` 控制样例、`--jobs` 控制多书并发进程数（`0` 为自动并发，`1` 为单进程）、`--json`／`--tsv` 显式报告。strict 有 error 非零；每项必须有负向测试。

默认中文输入为 `EPUB/`。输入根无效、筛选无匹配书籍、读取或报告写入失败返回 2；真实检查得到的 error 级发现仍按 strict 返回 1。

成品构成项（规范见 [EPUB 成品构成规范](../docs/epub-artifact-spec.md)）：`dir-name`（书目录名的 `【作品号】` 前缀）、`metadata-title`（`dc:title` 逐字节等于书目录名）、`packaging-required`（`content.opf`／`nav.xhtml`／`toc.ncx` 与封面、制作信息页存在，且两张包装页已被 manifest 声明、已在 spine 中）、`nav-structure`（`nav.xhtml` 的 `<html>` 只含 `head`／`body`、`<head>` 只含元数据类元素且 `<title>` 非空）、`ncx-doctitle`（`docTitle` 等于 `dc:title`）、`toc-entry`（首条目为制作信息、封面不入目录）、`ncx-uid`（`toc.ncx` 的 `dtb:uid` 等于包文档 `unique-identifier`）、`identifier-unique`（跨书 `unique-identifier` 唯一）为 **error 级，接入发布预检**。`identifier-unique` 需跨书汇总：`check_epub_health` 在 `main()` 层计算，`publish_preflight` 在库级复核同一实现；豁免按「作品 + 检查项」登记在 `alignment_rules.HEALTH_EXEMPT_WORK_IDS`（当前仅 `S0_00` 的 `toc-entry` 一项）。

`title-style` 检查中文默认标题样式、分层角色／字号与引用 CSS、序终章间距（标题须写作「序　章／终　章」，非标题叙述／包装文本不得混入该排版空格，散字排版除外）、彩页及特典集合标题；`title-catalog` 检查 nav/NCX 的纯文本标签与 h1/h2/h3 投影及两套目录的目标／标签／顺序一致性。未知结构／样式与目录差异为 error，并通过共享 `audit_book` 进入本地发布和 CI 预检；不自动修复、不推断层数，非标题目标只由资源／锚点检查验证跳转。规范正文见 [结构规范](../docs/epub-structure-spec.md) 三和 [成品构成规范](../docs/epub-artifact-spec.md) 四。

`note-structure` 只对 `*-Note.xhtml` 判定，覆盖外壳（XML 声明引号、`<head>` 与 `<link>` 间距、空 `<title>`）、L4 固定 h1、L5 容器必须是 `<ul>`、`<li>` 属性顺序与完整性（含 `noteN` ID 格式）、同文件重复条目正文检测、缩进、行内标签白名单，规范见 [EPUB 结构规范](../docs/epub-structure-spec.md)「译注页（Note）结构规约」。ID 唯一性、引用完整性及条目物理顺序由 `check_note_order.py` 检查；数字连续性和数值排序均不要求。`S0_00-Note.xhtml` 第 7 行的说明型条目是登记在案的唯一豁免。

### 图片对应核对

```powershell
python tools/compare_epub_images.py --pattern "*S3_*" --output 显式报告目录
```

读两侧图片和 XHTML 引用，区分字节相同、解码像素相同、稳定命名对应与感知候选。双页范围可对应连续单页；旧命名依表头／槽位条件，不把页码猜为内容序。感知相似可能有修嵌或替换，必须视觉确认。`--cache` 指定参考根。

默认中文输入为 `EPUB/`、日文输入为参考缓存，`--root`／`--jp-root` 可指定独立根；显式 `--cache` 保留旧双侧缓存模式，与独立根互斥。缺根、无匹配书籍或零配对返回 2；已有对应作品但任一侧没有图片时写出未完成报告并返回 2。存在有效配对时可保留部分结果，终端与 `unpaired_books` 列出未配对作品，`incomplete_books` 列出无图片的作品；不把它们计作已完成图片核验。报告写失败为 2。旧 `scan(cache, pattern)` 调用保留，库调用可用可选关键字 `cn_root`／`jp_root`。

### 插图映射表核对

```powershell
python tools/check_illustration_mapping.py
python tools/check_illustration_mapping.py --cn-only
python tools/check_illustration_mapping.py --diff HEAD
```

核对 [插图文字映射表](../docs/illustration-text-mapping.md) 配套的 13 列映射数据 [`illustration-text-mapping.tsv`](../docs/illustration-text-mapping.tsv) 与第五节待重新嵌字清单：逐行回查**中文 `EPUB/`**（默认必查）与**日文工作源缓存**（存在时必查，缺失时自动跳过日文侧并输出提示；显式传入 `--jp-root`、`--jp-only` 或 `--require-jp` 且缺失仍返回 2），验证实体文件、物理行号（含 `a–b` 行区间）、正文原句与映射图片存在性，并核对映射待重嵌状态与第五节基线清单的自洽性（实际重嵌执行与完成进度不设于本仓库）。`--tsv` 可显式指定映射 TSV；缺省自动配对 `--doc` 同目录 `.tsv`，若 `.md` 与 `.tsv` 同时保留 13 列表头则报错防双写，未拆分历史单文件 `.md` 夹具仍兼容。

行号不符时计为 `line_drift`（按原句同文件就近优先、再跨文件重定位给 `suggest_file`／`suggest`），正文原句已被改写则计为 `content_changed` 并伴随非零退出；涉及中文侧问题时同时输出 `【插图文本联动提醒】` 与受影响的中文插图文件名。`--book S1_01` 可按作品筛选；`--limit` 仅截断终端展示条数（0 不限，负数返回 2）；`--diff [REF]`（默认 `HEAD`）扫描 `EPUB/` 改动是否命中已映射插图正文行、含目录彩图（`*-Contents*` 及第五节目录类插图）卷的 `<h1>`/`<h2>` 标题行或插图页／图片资源，仅在命中时输出联动提醒（加 `--fail-on-diff` 时有命中即返回 1）。

接入点：`publish_preflight.py`（检查实库 `EPUB/`／`chinese-text/` 或显式 `--illustration-doc` 时按选书阻断）、`proofread_review.py`（`enrich_rows` 为命中插图行打 `illustration_text` 标记并在 `summarize` 输出联动提醒）、`unify_terms_template.py`（预览与写盘命中插图行输出联动提醒）、CI `check-epub-health`（`health` 作业及 release／规范化 workflow 的发布预检）、`translation-term-unification` §S6、`proofread-review` R7／R8、`volume-import` 与 `docs/agents/content-maintenance.md`。

### 翻译规范检查

```powershell
python tools/check_translation_spec.py --cache EPUB --output 显式报告目录
```

P1–P27 与规范条款的完整对应表唯一维护于 [翻译规范](../docs/translation-spec.md) 七。检查器只发现可机械形状，warning／info 与例外须人工判断，不自动改正文。`--pattern` 限定书名，`--top` 只控制样例显示；输出 TSV／JSON／Markdown。

默认检查 `EPUB/`；`--root` 与兼容参数 `--cache` 可指定中文输入，二者互斥。根目录不存在、XHTML 文件不可读或解码失败、选书没有 XHTML 输入或报告写入失败返回 2；正常产生规范报告仍返回 0，error 级是否阻断由发布预检统一判断。

`audit_book(text_dir)` 是 `main()` 与 `publish_preflight.py` 共用的入口，返回 `(file, line, category, severity, message, example)`；发布预检只取 `severity == "error"`。**注意两处计数粒度不同**：`main()` 的 `emit` 按「行×类别」去重，`audit_book` 不去重、按命中逐条返回——引用计数时须注明粒度。

**P17–P25 只对 `*-Note.xhtml` 判定**（口径见 [翻译规范](../docs/translation-spec.md) 3.2）。其中只有 **`P17`（中文语境半角括号）与 `P20`（括号不配对）是 error 级**并接入发布阻断——这两条在 Note 页回测为零误报。其余七项为 warning／info：`P23`（译注语体缺陷与机械套壳病句）与 `P24`（纯冗余谓语词收敛）因涉及语境判断与逐批维护，仍留在报告级而不接入发布阻断。**`P26`（日期写法与数字域）**对故事体（正文、`Afterwords`、无内容序短篇与特典）四位汉字年份混用「零」、阿拉伯年份／年代／世纪／月日／单月以及全域数字＋空格＋时间单位按 error 级接入发布阻断，故事体单写阿拉伯纯日期以 warning 级报告。

词表与判据常量的唯一来源都在本文件：`P9_EVENT_SUFFIXES`（赛事项目名例外）、`P16_TRADITIONAL`（繁体字表，由 OpenCC `TSCharacters` 生成）、`NOTE_LANG_LABELS`（译注语言标签，取规范译名而非库内多数派）、`NOTE_PREDICATE_CONVERGENCE`（译注纯冗余谓语词收敛）、`NOTE_PREDICATE_GUARD`（词表里的复合词陷阱豁免）、`NOTE_STYLE_BAD_PATTERNS`／`NOTE_REDUNDANT_DEICTIC_LEAD`／`NOTE_ANTIPATTERN_RULES`（P23 语体缺陷、界说冗余指示语与套壳反模式）、`NOTE_EXPLANATORY_ENTRY`（说明型条目豁免）、`NOTE_INVIS_BAD`／`NOTE_INVIS_KEEP`（不可见字符）。只改集合不复制到文档；改变规则语义才更新规范与合同，并运行 `test_translation_spec.py`。

**P23 采用负向坏味与套壳反模式检测**：聚焦拦截第一人称随笔腔、对读者呼语、口语化表述、词条界说前冗余指示语（如 `这里的「拟人化」为…`）以及「指／原文为＋整句」和 `X（X）` 等套壳病句，不再以词典起句白名单拦截文化常识、设定勘误、双关说明等自然陈述句；语体检查先剥除 `「」`／`『』` 直引内容以防误报。

**`NOTE_PREDICATE_CONVERGENCE` 只收敛纯冗余写法**：`原文中`（方位状语，接完整陈述句）、`原文注释`（原书自带注）、`均为`、`原为`、`俗称` 及 `即`／`意为`／`原指` 按语法与语体分工保留，不列入收敛；`见于` 与 `是指` 分别保留 `NOTE_PREDICATE_GUARD` 的 `常`（常见于）与 `而`（而是指）前字守卫。

### 译名表落地核对与术语审计

```powershell
python tools/check_translation_table.py --table 显式译名表.xlsx --strict
python tools/check_translation_table.py --table 显式译名表.xlsx --audit-rulings
```

读取外部表、日文参考、归档中文与《译名裁定总表》；表路径按翻译规范“外部依赖与核验”动态取得。列名支持 `--sheet`、`--ori-col`、`--trans-col`、`--type-col`、`--debuts-col`、`--ruby-ori-col`／`--ruby-trans-col`。`--epub`、`--jp-dir`、`--out`、重复 `--book` 指定范围。判定顺序为**同形例外 → 裁定表 → 译名表**：先按规范折叠查询和源，再查裁定表（解析规则、`人读` 与 `匹配基文`／`严格全文`／`匹配注文` 匹配轴见裁定表 §11.8–9），未命中才按译名表 `Base_Trans` 判定；裁定条目带注音且日文侧存在该带注音锚点时，中文侧须出现裁定复合串 `基文（注文）`。

注音复合串提取移除 `<rt>`／`<rp>` 后取基文，`<rp>` 的回退括号不组成术语。本书与 `TRANSLATION_HOST` 宿主书使用同一套基文及注音要求；日文原书触发注音核验时，宿主书也须出现正确的复合串，只有基文或错误注音均不算落地。

`--rulings` 指定《译名裁定总表》（默认仓库内路径）；`--no-rulings` 是诊断绕过，不可据此要求回改已登记裁定。`--include-suspect` 展示短串候选、`--limit` 是局部调试，不能称全表验收。`alignment_rules.TRANSLATION_HOST` 和 `SETTLED_ANCHORS` 是已确认跨书归属／同形词事实源。`SETTLED_ANCHORS` 每条含 `note`／`scope`／`status`：**抑制只在该锚点被判定过的那本书内生效**；`status=settled`（已判定同形不同义）始终抑制，`status=待裁定`（两案都成立、尚未定）在裁定表登记该锚点后失效、改按裁定判定。

显式 `--book` 逐本报告请求范围，缺任一侧或正文为空时标为未核验，strict 返回 2；全部无可用配对也返回 2。正文只从实际 body 内容提取，head、style、script、注释和标题不并入正文核验。默认全库模式只核两侧交集，并列出中文／日文独有作品，保留合法单侧收录。终端、Markdown 和 JSON 的 `summary.coverage` 保留请求、核验、缺侧与辅助来源。`TRANSLATION_HOST` 指向的中文宿主即使未选中也作为辅助源加载，单列 `auxiliary_books`，不计核验目标。

所选范围内同侧重复作品号属于输入错误，即使其中一本没有正文也阻断；诊断列出冲突目录并返回 2，不以覆盖后的单本内容代替完整核验。

正文与 h1/h2/h3 分开收集：标题命中不为正文补足译名落地，也不计入 `--strict`；另写同一报告目录下的 `translation-title-check.tsv`，主 JSON 的 `title_records` 和 Markdown 的标题人工核对节同时展示。标题中的状态仅供人工结合原文判断，不直接产生替换要求。落地未命中只产生待判项，不等于误译；回原文判断普通词／专名、单复数与语境，执行 [术语统一 skill](../.agents/skills/translation-term-unification/SKILL.md)。strict 存在待判未落地项非零。`--audit-rulings` 只核裁定表与译名表：锚点全角英数字母、裁定列解析不出写法（散文格式漏标 `人读`）、`judge-unknown`（`判定` 列含除 `人读` 与匹配轴外的未识别值）、锚点 `<rt>` 与 `Ruby_Ori` 不一致（一格多锚点时**逐块**核对，逐字分解的碎片按基文长度跳过）、译名表同锚点多译法未在裁定表登记、同一锚点多行机判行匹配轴混用（`人读` 行不参与匹配轴合并）、声明了匹配轴但锚点不是单段 ruby，出问题非零；改裁定表后重跑。

### 术语锚点门禁

```powershell
python tools/check_term_anchors.py --strict
python tools/check_term_anchors.py --book S5_01_02 --book S5_01_01 --strict
```

`check_translation_table.py` 用译名表的原始写法当锚：表里的 `【魔術】` 带括号，正文裸写 `魔術` 匹配不到。本工具补这一步：中日逐行配对，**日文出现裁定锚点、中文没有裁定写法却含裁定表登记的误形**时命中。规则只从《译名裁定总表》读——锚点取 §5／§6 表中「机检」列填「是」的行（应作取「裁定」列，误形取「被否决或并存的候选」列；新增锚点只需在裁定表标记该行，或用 `--anchor` 临时指定）。纳入条件及与「判定」列匹配轴的区分见裁定表 §11.8。

书名、省略与改写也可能缺少裁定写法，因此只报「误形命中且无裁定写法」。逐行文本提取用 `text_of_without_ruby_compact`：`text_of` 把每个标签换成空格，按字注音的 `<ruby>魔</ruby><ruby>術</ruby>` 会读成「魔 術」，`魔術`／`魔術師` 这类锚点将永远匹配不到。匹配时对日文与锚点按全角 ASCII → 半角折叠（复用 `fold_ascii`），使裁定表半角不妥协写法（如 `TPO`）可直接命中日文源中的全角英数。同一锚点有多行登记时，机检只取「机检」列为「是」的行：牌名例外行（`魔術師`→魔术师）只作语境豁免说明，不并进无条件写法，否则该锚点的误形会被当成合规写法。**塔罗牌名是语境例外**：`ANCHOR_CONTEXT_EXCEPTIONS` 对 `魔術師` 命中 `タロット`／`大アルカナ`／`カード` 的日文行跳过（中文通行牌名「魔术师」）。已登记非配对作品、人工／结构特例、仅包装页及双侧纯图范围单列为不适用，不计文字核对数。缺书、缺正文表头、空白或仅元数据文件、行数或行类型错位、重复表头及未知选书属于未完成；普通报告可保留部分结果，`--strict` 返回 2。完整覆盖时误形命中返回 1，无命中返回 0；根目录或锚点缺失、报告写入失败为 2。报告默认 `.cache/epub-work/term-anchor-check.tsv`。库函数 `audit_coverage()` 返回命中和覆盖状态，旧 `audit_roots()` 四元组保留兼容。

接入点：`publish_preflight.py`（带日文参考的发布预检按书阻断）、`proofread-review` R7、`translation-term-unification` S6。CI 只有中文侧，工作流里仅在日文缓存存在时执行，否则明确跳过。

### calibre 补充合法性检查

```powershell
python tools/check_epub_validity.py EPUB --structural --strict
python tools/check_epub_validity.py 成品目录 --recursive --report 显式报告.txt
python tools/check_epub_validity.py --list-categories
```

使用 calibre Check Book，读取包或解包书籍，检查容器／OPF、导航链接／锚点、字体图片、编码、ID 与 CSS。源不改，临时解包使用系统目录；每个 worker 用系统临时 `CALIBRE_CONFIG_DIRECTORY` 隔离配置，不读个人插件、不写用户配置。`--structural` 排除 CSS 顺序／重复／空块与 HTML 大小建议，类别映射按 calibre 类型而非本地化消息；unknown 类别照报。

支持 `--pattern`、`--jobs`、`--calibre-threads`、`--timeout`、`--min-severity`、重复 `--exclude-category`、`--report`／`--json`／`--tsv`、`--quiet`、`--calibre-debug`。0 是完成；strict 过滤后仍有问题为 1；环境／输入前提错误为 2。此为可选补充，未安装时说明未运行，不能替代共享发布前检查。

### 文档合同检查

```powershell
python tools/check_project_docs.py
```

只读核验：本地链接与标题锚点；非归档 `docs/**/*.md` 在 [文档索引](../docs/README.md) 的登记；活跃文档开头回指索引的入口（前 20 行内的相对链接；`docs/agents/` 子目录与冻结归档不逐项要求）；`tools/*.py`、`*.ps1`、`*.json` 的说明覆盖；**工具簇归属**。缺项非零，供 CI 和后续文档整改复跑。接入点：CI `check-epub-health` 工作流的 `tool-tests` 作业、`build-epub-release` 发布工作流，以及 `translation-term-unification` §S6（改裁定表／说话习惯表后必跑）。

**工具簇归属**（本文件必须满足的结构合同）：①每个 `tools/` 顶层文件在**恰好一个**簇成员表里出现且只出现一次，成员表的列固定为「工具｜入口命令｜读写范围｜门禁与失败边界｜测试」；②`## 簇索引` 必须覆盖全部簇，且每簇登记的入口数与成员表行数一致；③C1–C6 的行必须给出反引号入口命令，C0 的行必须写「无 CLI」；④「门禁与失败边界」列必须以 `【P<n>】` 指向 [阻塞与恢复](#阻塞与恢复) 的预案或写 `【无】`；⑤`## 路由` 中出现的工具名必须存在于某个成员表；⑥找不到 `## 簇索引` 或任何簇节时报错，不静默跳过。**单一来源检查**（同一规则只在一处写正文，其余处只留指针）：①裁定表主表内「同一锚点 + 相同义项标识」不得重复登记——同行多个反引号锚点与 `<ruby>` 锚点均展开纳入（同行仅括号／引号异写的正字法变体按归一化去重不自撞）；分层与同词异译以不同义项标识并列属合法；锚点列只写锚点时，义项标识回落到「备注」列（原「理由」列）；②翻译规范与译名选取规范正文不得出现裁定表锚点的取值，同行带 `→`／`＝`／「译作」等映射标记即视为复述，指针行（含裁定表链接）与带 `<!-- single-source-ok -->` 白名单标记的行除外；③规范不得复制 `check_translation_spec.py` 的词表（命中 `P9_EVENT_SUFFIXES` 过半即报）；④`translation-spec.md`、`translation-name-selection-spec.md`、`translation-name-rulings.md` 内 `§X` 引用按同行指明的目标文档校验（未指明跨文件目标时按**本文件自身**小节校验），全部活跃文档中显式指明「裁定表／`translation-name-rulings.md` `§X`」的引用均须指向真实存在的小节。它检查可机械覆盖的合同，不替代对文档语义之间是否重复或冲突的判断。

### 说话习惯表一致性检查

```powershell
python tools/check_speech_habits.py
python tools/check_speech_habits.py --export
```

默认只读核对《译名裁定总表》§6「角色口癖与自称」的表格结构（7 列：`角色`、`日文锚点`、`裁定`、`被否决或并存的候选`、`备注`、`判定`、`机检`），**仅校验表格结构、不检查正文落地**：表头与列序、至少一行有效数据、列数正确、`角色`／`日文锚点`／`裁定` 非空、`(角色, 日文锚点)` 清理 Markdown 装饰符后唯一、`判定` 仅含合法词（`人读`／`匹配基文`／`严格全文`／`匹配注文` 或留空）以及 `机检` 仅留空或填 `是`。加 `--export` 时在校验通过后原子写出 7 列本地 CSV（默认 `.cache/character-speech-habits.csv`，UTF-8 无 BOM、LF，不入库；内容未变不重复写盘，有校验问题不覆写）；版本化 `.githooks/`（启用方式见上文「克隆后的运行环境」）以及 `publish_preflight.py`、`pull.ps1` 会自动静默刷新该文件。接入点：CI `check-epub-health` 工作流的 `tool-tests` 作业、`build-epub-release` 发布工作流（均只读检查，不写盘）、`translation-term-unification` §S6 与 `docs/agents/content-maintenance.md` 第 3 步。

## C5 内容质量

内容级改动与它的技术性审计：字符规范化、批量改动的分级复核、原文定位与风险提示。译文选词与译名取舍不在这里决定，走 [术语统一 skill](../.agents/skills/translation-term-unification/SKILL.md) 与 [校对复核 skill](../.agents/skills/proofread-review/SKILL.md)。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `text_norm.py` | `python tools/text_norm.py --root EPUB --pattern "*S1_01*" [--apply] [--report 显式报告.md]` | 预览默认；字符级改写成品行内文字，不增删物理行 | 确定性规则、XML 与行数不变；规则实现唯一在本文件【无】 | `test_text_norm.py`、`test_edit_safety.py` |
| `proofread_review.py` | `python tools/proofread_review.py --worktree` | 只读 Git 改动与日文参考；写分级 TSV／聚类 | 精确行级配对；分级和风险提示不等于裁定【无】 | `test_proofread_review.py` |
| `proofread_session.py` | `python tools/proofread_session.py --help` | 只读清单、中日源与判定；默认预览，`--apply` 只写独立复核报告目录 | ID 对账、冻结来源、引句及报告结构；机械通过不等于语义验收【无】 | `test_proofread_session.py`、`test_proofread_packets.py`、`test_proofread_results.py`、`test_proofread_echo.py`、`test_proofread_planning.py` |
| `japanese_lookup.py` | `python tools/japanese_lookup.py S3_03 04 55 --mode markup` | 只读日文缓存 | 只定位原文，不作语义判定【无】 | `test_japanese_lookup.py` |
| `audit_risk.py` | `python tools/audit_risk.py --old "旧句" --new "新句" --jp "日文"` | 只读；终端／JSON | 仅启发式风险提示，不是裁定【无】 | `test_audit_risk.py` |

### 字符级规范化

```powershell
python tools/text_norm.py --root EPUB
python tools/text_norm.py --root EPUB --pattern "*S1_01*" --apply --report 显式报告.md
```

只执行规范可确定的字符替换，XML、行数、标签、文件名与引用保持有效。加粗标点拆出遇到未闭合内层行内标签（如 `<ruby>`、`<span>`）时不切段，避免生成交叉 XML；每次改写前经 `ET.fromstring` 校验良构性，整批通过 `rollback_paths` 原子写盘并在异常时回滚。规则实现唯一在 `text_norm.py`，另导出 `audit_xhtml_text` 供 `publish_preflight.py` 做内存只读审计；不另写批量替换器。`--pattern` 限定书籍，`--summary` 供 CI 提交信息正文的「字符级规范化」一行（提交主语取实际 diff，见 `.github/workflows/normalize-epub-text.yml`），`--top` 控制报告样例。遇到不支持的结构而拒绝处理文件时，终端／Markdown／summary 都明确检查不完整，警告走 stderr 并返回 1；完整检查且零命中仍返回 0。选词需原文的事项走术语或复核 skill。任何改写行内文字的改动写盘后必须通过本工具或 `publish_preflight.py` 确认 0 命中。

规则必须**幂等**：同一份文本反复运行结果必须稳定。跨多个标记的连段要整段重排，不能只换相邻一对——`！[？?]` → `？！` 对 `！！！？？？` 既不收敛、产出的交错形态也不满足「问号始终在感叹号左边」，问叹顺序按整段「？在前、！在后」重排（`test_text_norm.py` 有幂等性反例）。

译注页相关规则两条，依据 [翻译规范](../docs/translation-spec.md) 3.2：

- `nbsp-to-ideographic-space`：`U+00A0` → `U+3000`。日文原版以**全角空格**做散字排版（`S3_06-02.xhtml:58` 用 17 个 `U+3000`），中文侧误用 `U+00A0`——后者在 CJK 字体中宽度随字体浮动，多列分页下散开程度会因设备而异。全库 161 处已逐条核对（159 处散字排版或署名分隔，2 处在 `<h2>` 标题内、由存量修复删除）。
- `tortoise-bracket-aside`：`〔〕` → `（）`。全库仅 `S1_05-Note.xhtml:21` 两处共 4 个字符。**刻意不纳入 `【】`／`〈〉`／`［］`**——`【】` 另有标题式标记的合法用途（`S0_00-Information.xhtml:5` 的「【汉化组招新】」即属此类，改写会破坏语义），`〈〉` 是国标单书名号；这三类由 `P18` 报告、人工判断，不得自动改写。
- `xref-prev-text` / `xref-next-text`：`前文` → `上文`、`后文` → `下文`，依据 `docs/translation-spec.md` 3.2「互参」；`前后文` 是复合词、不指涉，用负向后视 `(?<!前)` 豁免。替换值唯一确定、零歧义。

### 提交级校对复核

```powershell
python tools/proofread_review.py --worktree
python tools/proofread_review.py 提交号 --path EPUB --out 显式报告目录
python tools/japanese_lookup.py S3_03 04 55
python tools/audit_risk.py --old "旧句" --new "新句" --jp "日文"
```

`proofread_review.py` 编排 Git 行级配对、`japanese_lookup.py` 原文提取、`audit_risk.py` 风险提示；不修改正文。支持 `--repo`、`--jp-base`、`--no-jp`、`--no-audit`；汇总始终列出日文覆盖数（含 0）、未核验数，`--no-jp` 明确仅分级。缺参考可保留分级报告，不能据此宣布语义复核完成。原文 lookup 的 `--raw` 保留标签，`--jp-base` 指定参考；CLI 缺日文根、作品或文件返回 2，并提示指定参考，行号越界为 1。risk 的 `--json` 输出结构。

`--worktree` 比较 HEAD 与当前工作文件的净差异，覆盖已暂存、未暂存及已暂存新增文件；同一行跨暂存区继续修改时只报告旧版本到当前版本的一条变化。规范级只自动收标点／引号／全半角体例，以及整条纯文本为独立语气词的确定替换；删除“儿”与句内语气词替换均保留在语义复核范围。

产物为 `changes.tsv`、`semantic.tsv`、`spec.tsv`、`groups.txt`。TSV 使用标准 tab 分隔和 CSV 字段引用，保留字段里的双引号、制表符及换行，读取用 `csv.DictReader`。等长替换逐行配对，不等长连续块合为一条。末列 `diff_lines` 记录本片段实际增删行数，含无法可靠归属的过滤行时留空。用最小差异分级：spec 为确定规范形状，tiny 为 ≤2 字且全属虚词，local 为 ≤12 字局部变化，rewrite 为更大变化或整段增删；spec 仅在整段最小差异都能由规范解释时放行。数字／字母不当标点剥除。

`line` 使用 Git 行级配对的新侧行号，纯删除回旧侧行号；不可用 word-diff 物理行推算。`jp` 是当前参考的同行，不证明历史提交对应关系；行数变动时人工检索上下文。lookup 按完整稳定表头解析普通系列、S5 与 S6 日期文件名，稳定名称文件保留原拼写。risk 标记包括否定、数字、疑问、字形、加粗标点、嵌套引号、受控术语、裁定锚点回退（`ruling_regress`，覆盖《译名裁定总表》§5／§6 全表：旧译裁定写法消失或新译引入长度 ≥2 的否决写法；匹配时同样按全角 ASCII → 半角折叠日文与锚点；`audit_risk.py` CLI 同步加载）、明显增删与插图映射命中（`illustration_text`，由 `enrich_rows` 对照 [插图文字映射表](../docs/illustration-text-mapping.md) 为规范级与语义级改动同步标注，命中时 `summarize` 另印 `[插图文本联动提醒]`）；加粗标点使用原始新行标签核验，纯文本分级与 TSV 列保持既有口径，`audit_risk_flags` 返回保序去重列表。当 `spec` 级命中高危风险标记（`ruling_regress`／`controlled_term`／`bold_punct`／`quote_nest`／`illustration_text`／`kanji`／`negation`／`number`／`question`）时，`summarize` 另印 `[R2 警示]`。它们只提示复核优先级与插图正文同步排查（未命中时静默）。人工处置和抽样范围以 [校对复核 skill](../.agents/skills/proofread-review/SKILL.md) 为准。

明显增删按纯文本新旧长度差的绝对值 ≥5 标记。摘要统计原始语义级，风险标签横跨全部分级，主报告按有效语义级重算。标签类规则在同次风险扫描中读取原始新行。日文定向检索和冻结取证共用作品与表头定位，检索允许显示多个候选，冻结索引遇重复表头或路径越界阻断。

### 校对复核会话

`proofread_session.py` 分别处理 C 校对片段和 E 呼应候选，每轮独立目录、独立分母。工作边界和格式见[复核契约](../.agents/skills/proofread-review/references/review-contract.md)。下例中 `<root>` 取本轮 C 或 E 报告目录。会话写命令先省略 `--apply` 预览，实际执行须显式加回。

```powershell
# C 和 E 分别初始化
python tools/proofread_review.py --worktree --out <C-root>
python tools/proofread_session.py init --report-root <C-root> --apply
python tools/check_echo.py --book S1_01 --out <E-root> --candidates <E-root>/candidates.json
python tools/proofread_session.py init --report-root <E-root> --echo <E-root>/candidates.json --apply

# 在各自根目录内执行，先核定分级，plan 后由 Lead 确认场景与依赖
python tools/proofread_session.py plan --report-root <root> --apply
python tools/proofread_session.py prepare --report-root <root> --plan <root>/plan.json --write-plan --apply
python tools/proofread_session.py read --report-root <root> --slice <slice-id> --page 1
python tools/proofread_session.py context --report-root <root> --slice <slice-id> --item-id <id> --radius 2 --revision 1 --apply
python tools/proofread_session.py scaffold --report-root <root> --slice <slice-id> --apply
python tools/proofread_session.py assemble --report-root <root> --slice <slice-id> --decisions <草稿路径> --apply
python tools/proofread_session.py validate --report-root <root> --result <正式结果路径> --json
python tools/proofread_session.py coverage --report-root <root> --selection <root>/selection.json
python tools/proofread_session.py coverage --report-root <root> --selection <root>/selection.json --output <root>/coverage.json --summary --apply
```

- **初始化**。C 按 `changes.tsv` 顺序分配 ID，已有清单只核对，保留重分类及 `parent_id`。E 使用 `--echo` 导入候选，来源及人工补入的端点随 `candidates.json` 封存。有效候选可以为零，零配对则拒绝建轮。检索缺口不会因候选已审完而自动消失。
- **提议与冻结**。`plan` 将分文件工作量、连续区间、风险、高频差异和建议分片写入 `plan.json`（每片含 `risk_count` 与 `flags` 统计；加 `--risk-pool` 时按作品先将含风险标记条目抽离为 `risk-<作品>-s*` 风险池切片，其余为 `<作品>-s*`）。E 按首端归属，另列全部端点分布。建议按同作品连续分组，不自行判断语义边界或派发。`prepare` 接受定稿 `--plan` 或已有 `slices/ids/*.txt`。前者可加 `--write-plan` 同批生成 `slices/plan.md`（含「风险」列）和 ID 清单。两个命令均支持 `--jp-base` 和 `--cn-base`，默认日文缓存和中文归档。核对配对、实际行与有效 ID 唯一归属，禁止跨轮覆盖。授权、基准与语义取舍由 Lead 记录。
- **预算**。每片 ≤150 条，默认 ≤3 文件（`--max-files`），C ≤400 行 diff，E ≤400 个端点位置。C 有全量计数时自动求和并核对显式值，缺项保留已知和与下界，未知项每条估计两行，缺实测值时由 Lead 补核。`--max-input-chars` 默认 60000，按每页 30 条、含邻接的标准文本页总字符数计算；`--max-packet-chars` 单独限制存储字符，默认不限。两者均为字符数，不能推算模型 Token。超限须调整后再冻结。
- **产物**：`session.json` 保存清单／原始输入／源文件及每片取证包的 SHA-256，以 `session.sha256` 封存；v2 的 `slices/packets/<slice-id>.json` 按来源和物理行共享日文证据，各 ID 保留有序窗口，兼容读取 v1。包内保存原始行、连续底字、注音记号和默认 N−1/N/N+1 中日上下文。新产物拒绝覆盖；日文缓存、归档和 OneDrive 全程只读。报告放现有 `.cache/epub-work/proofread-review/<run-id>/` 或显式仓库外目录；禁止写书籍目录、其它缓存目录或 OneDrive。跨物理行的 ruby／rt／rp 及无法与中文源匹配的差异条目阻断，需提供行号稳定且匹配的工作源；在总行数保持对齐的前提下，hunk 合并多行新增（` ‖ `）与行序调整导致的纯删除条目分别按连续多行证据和当前行中文对照封包，旧译仍留在目标行时照常判为源版本不符阻断。
- **读取与补包**。`read` 支持 `--ids`、`--flag`、`--page`、`--page-size`（默认 30）、`--context 0|1`、`--json`。标准文本折叠同页已显示邻行和重复注音，显示局部最小差异或 E 的全部端点；对含 `ruling_regress`／`controlled_term` 标记的非 E 条目，另按规则展开 `风险提示: [flag] desc` 行。分页不改变归属与预算。`context` 仅对本 ID 生成同文件半径 1–10 行的独立补包，E 可指定 `--endpoint`（从 1 起）。每次命令独立核对冻结摘要和来源，命令内复用已验证的清单、来源与取证包。
- **装配与重审**。`scaffold` 生成判定与理由留空的 JSON 骨架。`assemble` 接受显式五字段 TSV 或 JSON，可成对附加引用；缺列、越界、空判定、空理由均失败。省略引用时按本条附上冻结证据。E 明确判定须引用所有端点，出处未定位只允许 H/U。写后逐字节回读，返回 `valid` 与 `readback_verified`。同次纯格式修订用 `--revision N`，不得改变任何事实或判定。整片重审用 `--attempt 2`，局部重审另加 `--retry-from <同片 a1 正式结果> --ids <有序子集> --retry-reason <理由>`，只提交对应草稿，工具继承其余记录并验证完整结果。
- **验收与报告**。`validate --json` 供单片诊断，区分 `structure / evidence / input`。`coverage` 批量验证选定文件、引句、修订链及局部继承，按计划顺序汇总 `T/S/M/K/R/H/U`，局部结果必须由 Lead 独立指定首轮文件名与 ID。无效或缺失片整片 U，H/U 阻断完成。`--apply` 必须指定轮内新 `--output`，可加 `--summary` 同批产生 `review-summary.md` 草稿。不完整时仅允许具名中间快照，保留最终路径。`validate / coverage` 成功返回 0，有阻断返回 1。`ready_for_lead_acceptance` 只反映机械条件，人工验收、专项覆盖与执行状态须另行记录。

## C6 检索与统计

只读的检索、表格查看与字数／页数换算，用于任务准备与篇幅判断；不作语义裁定，也不写书。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `search_text.py` | `python tools/search_text.py "レールガン" --side jp` | 只读缓存与归档 | 无语义裁定；注音三轨检索【无】 | `test_search_text.py` |
| `read_xlsx.py` | `python tools/read_xlsx.py 文件.xlsx --list-sheets` | 只读外部表格；`--out` 显式导出 | 无语义裁定；依赖可选 `openpyxl`【无】 | `test_read_xlsx.py` |
| `epub_char_count.py` | `python tools/epub_char_count.py <epub 或目录> --pages-per 400` | 只读 | 字数口径与包装页过滤；输出占比列【无】 | `test_epub_char_count.py` |
| `epub_composition_metrics.py` | `python tools/epub_composition_metrics.py <目录或epub>` | 只读；CSV 默认写 `.cache/epub-work/composition-metrics/` | 印刷页是推算值，锚点之外靠密度外推【无】 | `test_epub_composition_metrics.py` |

### 全库文本与术语检索（注音保全 + 中日联动，只读）

```powershell
python tools/search_text.py <query> [-s both|cn|jp] [-w <WORK_ID>] [-m <MAX>]
python tools/search_text.py "レールガン" --side jp
python tools/search_text.py "超电磁炮" --side cn -w "S1_*" -C 1
python tools/search_text.py "カリキュラム" --format markdown
```

在 EPUB 工作缓存（`.cache/epub-work/`）及归档中只读检索全文与术语，支持注音假名搜索、汉字长词跨标签搜索、BW 源假名妥协折叠与中日双向对齐联动。跨工作树检索时，按[全库检查范围](../docs/agents/prerelease.md#全库检查范围)选书，用 `-w` 限定作品。

`--cn-root`／`--jp-root` 指定独立参考根，显式中文路径失效不回退其它源。`both` 缺日文时继续搜中文，并通过 stderr 说明未核验日文；`jp` 缺源返回 2。无可搜索文件、作品筛选未命中或无效显式输入返回 2，有实际检索范围而零命中仍为 0。JSON／TSV 保持机器格式，前置错误和范围提示走 stderr。

- **注音完整保全（绝不丢失读音信息）**：自动将 HTML 中冗长的 `<ruby>基文<rt>注音</rt></ruby>` 解析并转化为精炼的 `基文(注音)` 纯文本展示（如 `超電磁砲(レールガン)`），彻底清除 `<p>`/`<div>`/`<span>` 排版标签，同时汉字基文与特殊读音假名一个不漏。
- **三轨匹配引擎**：
  - **基文轨（base）**：消除假名与 `<rt>` 标签打断汉字的问题，搜纯汉字「超電磁砲」「超能力者」「上条当麻」匹配，展示时依然完整保留注音；
  - **注音轨（ruby）**：专门匹配 `<rt>` 内的假名/英文，搜「レールガン」「イマジンブレイカー」「カリキユラム」直接命中读音；
  - **综合轨（formatted）**：直接匹配格式化后的整句或整词。
- **假名与英数折叠归一化**：
  - 自动打通小字假名（`ゃゅょっ` 等）与大字假名（`ヤユヨツ` 等），兼容 BookWalker 源注音大小字混用，输入《译名表》不妥协小字写法亦可命中源文；
  - 自动归一化全角英数与半角 ASCII（如 `５` ↔ `5`，`＝` ↔ `=`）。
- **中日双向自动联动（Bilingual Pair Linkage）**：
  - 搜中文行时，自动关联展示日文对应文件的同一行原文及其注音（`= [JP] Lxx: ...`）；
  - 搜日文行时，自动关联展示中文对应文件的成品译文（`= [CN] Lxx: ...`）；
  - 用于术语定位与对齐核验；若无需联动可传 `--no-pair`。
- **作用域过滤与上下文**：`-w` / `--work` 按作品号通配过滤（如 `"S1_*"`, `"S3_01"`）；`-s` / `--side` 指定检索侧（`both` / `cn` / `jp`）；`-C N`（或 `--context N`）显示前后 N 行上下文；`-m N` 限制最大匹配数（默认 50）；`-f` 输出为 `text`（高亮终端）、`markdown`、`json` 或 `tsv`。

### Excel 解析与预览（只读）

```powershell
python tools/read_xlsx.py <file.xlsx> [--list-sheets] [--sheet <NAME/IDX>] [--cols <COLS>]
python tools/read_xlsx.py <file.xlsx> [-q <KEYWORD>] [--head <N>] [--format <markdown|tsv|csv|json>]
```

用于快速查看、过滤、提取并转换 `.xlsx` 格式文件（如术语表、人名对照表、校对任务表）为模型友好或易读的格式，避免在对话交互中重复临时编写一次性解析脚本。只读，不修改原始文件。

- **依赖**：需要 `openpyxl`（`python -m pip install openpyxl`）。该库是**可选依赖**：未安装时本工具只有在实际调用相关函数时才报错并提示安装命令，不影响 `tools/` 其余工具的导入与运行；对应的 `tools/tests/test_read_xlsx.py` 在未安装该库的环境中整组跳过，维护环境安装依赖后实际运行这些用例。
- **工作表查看与选择**：`--list-sheets`（`-l`）列出所有 Sheet 及其行/列规模；`-s` / `--sheet` 按名称或 0-based 序号指定 Sheet（默认读取首个 Sheet）。
- **格式转换**：`--format markdown`（默认，精美 Markdown 表格，自动转义内部竖线与换行符）、`tsv`、`csv`、`json`（支持 `--json-mode records` 字典列表或 `rows` 二维数组）。
- **上下文截取与分页**：`--head N`（`-n N`）取前 N 行；`--tail N` 取后 N 行；`--offset N --limit M` 分页切片，防止大表格撑爆大模型上下文。
- **列提取**：`--cols`（或 `-c`）仅提取指定列，支持逗号分隔的列名（如 `"Base_Ori,Base_Trans,Type"`）、列字母（如 `"A,B,D"`）或 1-based 数字（如 `"1,2,4"`）。
- **行关键词搜索**：`-q` / `--search` 直接在选定列中全文匹配关键词，仅输出包含该关键词的行（默认不区分大小写，`--match-case` 区分大小写）。
- **文件导出与摘要**：`-o` / `--out` 导出结果到文件；`--info` 将当前工作表、总匹配行数、展示行数与列数摘要打印到 stderr，不混入 stdout 的 JSON／TSV／CSV。显式导出成功时 stdout 报告导出路径。

### 字数统计与页数换算（只读）

```powershell
python tools/epub_char_count.py <epub 或目录> [--pages-per 400] [--all] [--json] [--label-map map.json]
```

探测 EPUB 各**正文成分**的字数并换算为页数。参数可为单个 `.epub` 文件或目录（目录会递归收集全部 `.epub`）。只读，不修改 EPUB。

- **正文成分**：按 spine 顺序取含文字的 XHTML 页；跳过固定版式包装页（pre-paginated / svg，如封面、扉页、卷首插画）与导航文档，也跳过文件名或标题命中包装页关键词（`cover` / `colophon` / `奥付` / `toc` / `目次` / `contents` / `fmatter` / `bmatter` / `bookwalker` / `titlepage` / `caution` / `注意` / `nav` / `版权` / `広告` / `banner` 等）的页面。连包装页一起统计用 `--all`。
- **字数口径**：去 HTML 标签、去注音假名（`<rt>/<rp>`，保留 `<rb>` 底字内容，注音不重复计数）、解实体、去全部空白。「全字符」= 剩余全部字符（含标点、数字、字母）；「占比」= 汉字与假名占全字符的比例（0.xx 两位小数）。
- **子成分（精确到小节）**：成分内若含 `<h2>`，按 `<h2>` 切分为子成分（标签取自小节标题，全角数字转半角，如 `１` → `1`），h1 前的开场文字并入第一节；无 `<h2>` 的成分按整体统计。子成分行不含 h1 标题文字，因此「子成分字数之和 + h1 标题字数 = 成分总字数」，且章级页数 = 子成分页数之和。
- **页数换算**：每个成分/子成分页数 `= max(1, ceil(全字符 / --pages-per))`，`--pages-per` 默认 `400` 且必须为正数（`epub_composition_metrics.py` 同样校验，CSV 落盘采用原子写入）。章级（含子成分）页数 = 子成分页数之和。合计行给出「连续排版约 X 页」与「成分整体口径（每成分至少 1 页）」两种参考。文本输出为对齐表格（数字右对齐，子成分以缩进行展示）。
- **成分命名**：优先取文件 `<h1>` 标题，无标题时用文件名（如 `S4_03-01-p-001`）。可用 `--label-map map.json` 提供成分名映射，键为文件名（去掉 `.xhtml`）或 zip 内路径，如 `{"S4_03-01-p-001": "引子"}`。
- **成分名规范化**（默认开启，`--raw-labels` 关闭）：章节标题截断为「序章/第N章/终章」（去掉副标题，支持简繁体「终章」及常见汉字与阿拉伯数字形态）；常用日文词替换为中文（`行間`→`行间`、`終`→`终`、`あとがき`→`后记`）并去掉标签内空白；位置规则：第一个「序章」之前的成分 → 「引子」，第一个「后记」之后的成分 → 「尾声」。
- `--min-chars` 忽略全字符数低于阈值的页面（默认 `1`）；`--json` 输出机器可读结构；`--csv` 输出扁平 CSV（UTF-8 带 BOM，Excel 可直接打开；列 = 成分/子成分/全字符/占比/换算页数 + 合计行，多本书时自动追加「书籍」列）。
- 输入既可以是 `.epub` 文件，也可以是**已解包的书目录**（按 `META-INF/container.xml` 定位 OPF，缺失时回退 `item/standard.opf`）；目录输入按单本处理，不会被当成「递归找 .epub」。

### 成分与页数分析（含书内实测印刷页，只读）

```powershell
python tools/epub_composition_metrics.py <目录或epub> [--csv OUT.csv] [--pages-per 400] [--all] [--json] [--chars-only]
```

在 `epub_char_count` 的同一套字数口径上追加**印刷页**维度：BookWalker 分页源的正文插图文件名带印刷页码（`S3_13-i-045.jpg` → 第 45 页、`S3_13-i-314-315.jpg` → 第 314-315 页跨页图），且图片在章节 XHTML 中保留原始先后位置，因此「正文累计字符数 → 印刷页」可以标定：

- **密度** = 相邻锚点「字符差 / 页差」的中位数（相邻页差是实测硬事实，不受单张插图占页影响）；
- **锚点之间**按字符比例在实测页差内插值，锚点之外用密度外推；
- 每个成分/子成分按字符累计位置取起止页区间；同一成分内子成分区间按顺序压实，严格递增不重叠。

同章内全部正文插图锚点都按各自之前的可见字符数定位，是否有 `<h2>` 不影响锚点保留；子成分只登记自身范围的锚点。只有一个可用页码位置、无法估计密度时保留已知页码范围，密度标为不可用，不将已知插图重置到第 1 页。

输出列：`成分 / 子成分 / 全字符 / 页数（换算）/ 印刷页区间 / 印刷页数`（合计行给出全书正文印刷页推算区间）。成分名规范化（序章/第N章/终章、行间、后记、引子/尾声位置规则）与 `epub_char_count` 完全一致；正文按 `<h2>` 展开子成分，`--chars-only` 只按成分输出。与 `epub_char_count` 的取舍：要「占比」列用前者，要「印刷页推算」用后者——两者的 CLI 面与输出列不互相包含。

**估算边界**：工具只从正文插图提取印刷页码，不自动读取目录页码。首张插图之前和末张插图之后的页码靠密度外推，取整和消除区间重叠也可能使后续章节的起始页偏移。交付页数表前，按[印刷页定位与页数估算](../docs/agents/reference-access.md#印刷页定位与页数估算)人工核对目录与推算结果。

默认只读，不修改输入；CSV 默认写到 `.cache/epub-work/composition-metrics/<书目录名>.csv`，不落进书籍目录，避免被 `package_cache_epubs.py` 打进 EPUB。CSV 完成提示走 stderr，`--json` 的 stdout 保持纯 JSON；`--no-csv` 只打印、不生成 CSV。

## C0 共享内核

无 CLI 的共享规则与原子写入能力。**同一规则只维护一份实现**，模块不另建工作流入口、不承担入口编排或语义裁定。修改共享模块或其调用方后，先运行成员表中的定向测试，再用仓库并发入口跑一遍全套（对 `test_pull`/`test_publish_auto`/`test_sync_lock`/`test_proofread_session` 等高耗时模块按方法级分片并发）：

```powershell
python tools/tests/run_tests.py
```

需要单进程复现时，可改用 `python -m unittest discover -s tools/tests -p "test_*.py" -v`。

同一批次的文件写入使用 `file_transaction.py` 的临时文件／临时目录和失败回滚：`normalize_single.py` 的目录模式、`normalize_paired.py`、`reorder_notes.py`、发布入口的单书镜像与 `sync_file_changes()` 在捕获到写入异常时恢复本批次原始字节。发布流程的每本书以书目录为事务边界；多本书之间不组成一个跨目录事务，成功书籍可以提交、失败书籍保留变更等待重试。进程被强制终止或文件系统本身拒绝回滚时，工具只能保留恢复副本并报告，不能宣称断电级事务。

体检与门禁必须有能触发失败的最小反例。新报告／构建目录同步 `.gitignore`，不写进书内或提交临时产物。`bw_extract_preprocess.json` 维护可重复预处理规则；`bw_page_header_overrides.json` 维护已审计的逐页内容映射——两者是 C2 的配置数据，映射必须覆盖实际分页，不能把未知页默认为上一章节。

| 工具 | 入口命令 | 读写范围 | 门禁与失败边界 | 测试 |
| --- | --- | --- | --- | --- |
| `bw_sp.py` | 无 CLI，由 BW 预处理与分页合并共用 | 内存校验 S1_25 分篇、段落和资源引用 | 原版分页、目录、页型、断段或后记边界不符即阻断【无】 | `test_bw_sp_preprocess.py`、`test_bw_sp_merge.py`、`test_sp_pairing.py` |
| `alignment_rules.py` | 无 CLI（共享模块） | 由调用方决定；只提供规则数据 | 【无】 | `test_alignment.py`、`test_check_epub_health.py`、`test_check_translation_table.py`、`test_epub_ids.py` |
| `change_tier.py` | 无 CLI（共享模块） | 只读 Git 状态与 diff；输出风险分档（`G0`–`G3`）与引导清单 | 【无】 | `test_change_tier.py` |
| `cli_output.py` | 无 CLI（共享模块） | 仅由 CLI 入口初始化 stdout／stderr 的 UTF-8 编码；兼容内存捕获流 | 【无】 | `test_cli_output.py` |
| `docx_source.py` | 无 CLI（共享模块） | 交稿 docx 段落流与行内记号的单一解析 | 【无】 | `test_docx_and_notes.py`、`test_import_tools.py`（间接） |
| `edit_safety.py` | 无 CLI（共享模块，含 argparse 辅助） | 写目标与显式暂存范围的限制 | 【无】 | `test_edit_safety.py` |
| `epub_ids.py` | 无 CLI（共享模块） | 作品号、表头、内容序与文件角色解析；`is_packaging_header`（是否包装页，7 类）与 `is_list_packaging_header`（能否在 L5 写列表，4 类）**刻意分开** | 【无】 | `test_epub_ids.py` |
| `epub_structure.py` | 无 CLI（共享模块） | 容器／OPF manifest-spine 事实／XML／资源引用采集、解析与检查 | 【无】 | `test_epub_structure.py`；调用方：`test_check_epub_health.py`、`test_package_cache_epubs.py`、`test_bw_preprocess.py` |
| `file_transaction.py` | 无 CLI（共享模块） | 文件原子写入、既有目标快照回滚、完整产物批量暂存后替换 | 【无】 | `test_bw_preprocess.py`、`test_split_s5_epubs.py`、`test_import_output_boundaries.py` |
| `line_similarity.py` | 无 CLI（共享模块） | 提取单行 XHTML 特征、计算两行启发式相似度，提供 L1 匹配阈值 | 【无】 | `test_diff_paired_lines.py`、`test_check_semantic_alignment.py` |
| `image_signature.py` | 无 CLI（共享模块） | 图片 dHash 指纹与尺寸（Pillow 可选） | 【无】 | 无专用测试；由调用方验证 |
| `import_plan.py` | 无 CLI（共享模块） | 导入计划的结构校验与逐条改动装配 | 【无】 | `test_import_tools.py` |
| `notes_core.py` | 无 CLI（共享模块） | Note 解析和阅读顺序 | 【无】 | `test_docx_and_notes.py` |
| `path_safety.py` | 无 CLI（共享模块） | ZIP 路径安全、解包残留识别与显式报告目标冲突检查 | 【无】 | `test_path_safety.py` |
| `proofread_packets.py` | 无 CLI（共享模块） | 复核清单、冻结来源与逐片读取，写入仅由显式 apply 入口触发 | 【无】 | `test_proofread_packets.py` |
| `proofread_planning.py` | 无 CLI（共享模块） | 按有效清单生成工作量及分片建议，从定稿与验收结果派生人读计划和报告草稿 | 【无】 | `test_proofread_planning.py` |
| `proofread_echo.py` | 无 CLI（共享模块） | 连接呼应候选、E 清单与配对证据，拒绝零配对及源漂移 | 【无】 | `test_proofread_echo.py` |
| `proofread_results.py` | 无 CLI（共享模块） | 显式判定装配、日文引句核验和有效报告对账 | 【无】 | `test_proofread_results.py` |
| `sync_core.py` | 无 CLI（共享模块） | 差异、镜像、上传状态、拉取状态、预发布书目读取、分支同步范围与只读日文参考路径 | 【无】 | `test_publish_auto.py`、`test_sync_and_rename.py`、`test_prerelease.py` |
| `xhtml_slots.py` | 无 CLI（共享模块） | 固定行模板 L1–L6 的槽位行号与名称常量；译注页固定 h1 常量 `NOTE_H1` | 【无】 | 由调用方测试覆盖：`test_alignment.py`、`test_bw_preprocess.py`、`test_heading_breaks.py` |
| `xhtml_structure.py` | 无 CLI（共享模块） | 物理行类型、保守配对与页边界修复前提 | 【无】 | `test_xhtml_structure.py` |
| `xhtml_template.py` | 无 CLI（共享模块） | 固定模板纯重建 | 【无】 | `test_xhtml_and_merge.py` |
| `xhtml_text.py` | 无 CLI（共享模块） | XHTML → 纯文本的唯一口径（保留注音／去注音／可见文本三种） | 【无】 | `test_xhtml_text.py`；另有调用方测试 |
| `title_rules.py` | 无 CLI（共享模块） | 中文标题样式／层级／目录投影与非标题序终章间距的只读合同，及正文／标题文本分流 | 未覆盖结构、标题投影差异与非标题误用排版空格由调用方阻断【无】 | `test_title_rules.py`、`test_publish_preflight.py` |

### 负责与不负责

| 模块 | 负责 | 不负责 |
| --- | --- | --- |
| `epub_ids.py` | 作品号、表头、内容序、文件角色与明确历史别名；`PACKAGING_SUFFIXES`（7 类，判定「是不是包装页」）与 `LIST_PACKAGING_SUFFIXES`（4 类，判定「能否在 L5 写列表」） | 猜测配对或按章名反推序号；**不得用 7 类集合放行 L5 列表槽位**——纯图片页无列表用例，`check_alignment`／`check_epub_health`／`normalize_paired`／`check_semantic_alignment`／`xhtml_template` 五处必须共用 `is_list_packaging_header` |
| `docx_source.py` | 交稿 docx 段落流与行内记号（注音、译注、可信标签）的单一实现 | 章节装配、模板渲染、写盘与他人裁定 |
| `import_plan.py` | 导入计划的结构校验与逐条改动装配 | 裁定改动对错、写盘、发布方向 |
| `image_signature.py` | 图片 dHash 指纹与尺寸（Pillow 可选） | 判定图片语义角色、写盘 |
| `bw_sp.py` | SP 排版、目录锚点、具名篇目和已确认断段的核验与转换 | 推测其他版本的分篇、修改原始 BW 包或缓存 |
| `alignment_rules.py` | 有依据的配对、模板与语义归属例外 | 为消除错误扩大豁免 |
| `change_tier.py` | 基于 Git 状态与 unified diff 输出只升不降的改动风险分档（`G0`–`G3`）及附加核对指引 | 修改文件、替代人工 `G1` 软升级自检或决定译法取舍 |
| `line_similarity.py` | `diff_paired_lines.py` 与 `check_semantic_alignment.py` 共用的单行特征和 L1 评分 | 行序对齐与漂移报告归 `diff_paired_lines.py`，L2 模型与严格检查归 `check_semantic_alignment.py` |
| `xhtml_template.py` | 固定模板纯重建 | 文件选择与历史标题语义迁移 |
| `xhtml_slots.py` | 固定行模板 L1–L6 的槽位行号与名称常量（唯一来源）；译注页固定 h1 常量 `NOTE_H1`（唯一来源，`docx2epub.py` 与 `import_build_text.py` 共用） | 槽位判定策略：配对／分页／合并三类契约的宽严不同，留在各入口实现；译注页结构判据留在 `check_epub_health.find_note_structure_problems` |
| `xhtml_structure.py` | 物理行类型、保守配对与页边界修复前提 | 语义拆合或猜测未确认偏移 |
| `notes_core.py` | Note 解析和阅读顺序（优先 OPF spine，回退表头序） | 同步、发布方向 |
| `sync_core.py` | 差异、镜像、上传状态、拉取状态、分支同步范围与只读日文参考路径 | 冲突取舍和方向选择 |
| `edit_safety.py` | 写目标与显式暂存范围的限制 | 决定修改语义是否正确 |
| `path_safety.py` | ZIP 路径安全、解包残留识别及报告与受保护输入／输出路径的冲突检查 | 内容／语言规范 |
| `epub_structure.py` | 共用的容器、OPF spine、XML 与资源引用检查；`opf_relations` 返回有序 manifest/spine 事实，`xml_references`／`css_references` 返回有序原始引用，`resolve_reference` 解析书内路径 | 工具编排与成品模板选择；事实采集入口不负责文件选择、XML 解析与异常处理、重复 ID／缺项／媒体类型判定、锚点采集及体检的存在性／越界／fragment 策略 |
| `xhtml_text.py` | XHTML → 纯文本的三种口径（保留注音／去注音／可见文本）；`<rt>`、`<rp>` 剥除规则的唯一实现 | 扫描与报告；该用哪种口径由调用方决定 |
| `file_transaction.py` | 异常安全的文件系统写入（临时文件／目录 + 回滚） | 发布策略与冲突取舍 |
| `title_rules.py` | 中文标题样式／层级／目录投影与非标题序终章间距的只读合同；正文与标题文本分流 | 译法裁定、分层推断、自动修复及逐标题预期清单 |

`tools/README.md` 自身的说明覆盖、簇归属与单一来源合同由 C4 的 `check_project_docs.py` 检查；改本文件的结构后先跑它。

资源引用采集不检查目标存在性，也不提前解析 URL。`xml_references(root, attribute_case=...)` 接收已解析的 XML，调用方必须明确选择 `lower`（体检）或 `casefold`（入库合同）；保留元素与属性顺序、重复引用及 `full-path` 的根相对标记。`css_references(data)` 在原始字节上去注释后先返回全部 `url()`、再返回引号形式的 `@import`，保留重复项并严格 UTF-8 解码。`ResourceReference` 只含原始 `value` 与 `root_relative`；采集不吞掉解码异常。体检先收齐引用再判定，入库／打包逐文件判定；两侧保留各自的后缀范围、XML 错误处理与诊断顺序。

`opf_relations(root, scope=..., tag_case=...)` 接收已解析 XML，返回 `OpfRelations.items`／`itemrefs`：每条 manifest 声明保留 `id`、`href`、`media_type`，每条 spine 声明保留 `idref`；缺值以空字符串表示，保留文档顺序与全部重复项，不预先折叠 ID。`scope="direct"` 只取首个直接 manifest/spine 的直接条目，`"descendants"` 取全树条目；`tag_case="exact"|"casefold"` 在去元素命名空间后控制标签匹配。非法选项抛 `ValueError`，不转成 EPUB 诊断。

容器合同使用 direct/exact，保留最后一条重复 ID 的媒体类型；入库合同使用 descendants/casefold，所有重复声明的资源目标都参与图片声明检查。体检的 `opf_spine_hrefs` 使用 XML 读取与 descendants/exact，按精确属性名读取，支持单引号、命名空间前缀、实体解码与属性间空白，忽略注释／CDATA；最后一个非空 ID/href 生效，空 idref 忽略，未知 idref 返回空 href。非法 OPF 返回空 spine，容器／入库入口继续按原合同报告 XML 错误；体检继续检查必备包装页。其他包装页存在性、manifest 声明判定与诊断口径保留在原调用方。
