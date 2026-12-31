# 彩插排版与同步模块 (`typeset/`)

回指 [文档索引](../docs/README.md)。模块维护边界与三层视觉验收规约见 [彩插排版维护流程](../docs/agents/typeset-maintenance.md)；全系列字体、标点、注音与矢量框技术条文见 [彩图修嵌与排版规范](../docs/typeset-typography-spec.md)。

本模块为 `index-X` 提供两项长期能力：
1. **台词/译名同步修图**：当 `EPUB/` 正文修改命中彩图对应台词或译名时，定位源 PSD 中对应文本层并**原地只改字（可选自适应缩放矢量人物框）**，再导回 `EPUB/` 与更新映射表；
2. **新卷无字底图自动嵌字**：接收无字底图、台词/译文与日文原图参考，通过 OCR 取证与**画布尺寸自适应缩放**合成可编辑分层 PSD 与成品 JPG。

> **可选维护条件**：普通阅读、文本校对、EPUB 打包与 CI 检查均不依赖本模块运行；重新渲染彩插图片时默认优先使用本机 **PhotoCraft**（`photocraft-cli.exe mcp --headless`，分工与注意事项见 [typeset-maintenance.md](../docs/agents/typeset-maintenance.md)），仅在需要执行 `.jsx` 引擎、`--fit-frame`、纵中横、`mojiZume`、傍点或精细字距兜底时回退至 Photoshop ExtendScript 宿主。

---

## 目录结构

| 路径 | 职责 | Git 跟踪 |
| --- | --- | --- |
| `typeset/patch_text.jsx` & `typeset/scripts/patch_text.py` | **需求 1** 入口：免开 PS 定位图层、预检替换规则、原地改字渲染（可选 `--fit-frame` 自适应缩框） | 是 |
| `typeset/scripts/plan_probe.py`、`plan_runner.py`、`compose_from_plan.jsx` | **需求 2** 入口：日文 OCR 取证、`.plan.json` 自适应缩放与 Photoshop 自动合成 | 是 |
| `typeset/jsx/` | 共享 ExtendScript 内核（`rules_config` / `core_ps` / `typography_engine` / `bouten_engine`，全部 UTF-8 BOM） | 是 |
| `typeset/data/` | 单一排版规则源（`rules_config.json`）、全库轻量布局配方（`layouts/s1..s6.json`）、五芒星 SVG 资产（`assets/*.svg`） | 是 |
| `typeset/plans/` | 无字底图排版方案示范与实盘样例（`schema_example.plan.json`、`S3_16-*.plan.json`、`S4_07-*.plan.json`） | 是 |
| `typeset/scripts/deploy.py` | 状态查看、上下文拉取、`EPUB/` 预览部署（受 `tools/edit_safety.py` 保护）与映射门禁 | 是 |
| `typeset/scripts/workflow.py`、`config.py` & `lib/` | 统一 CLI 调度、路径配置解析（`config.py`）、规则编译（`rules.py`）、ES3 字面量（`es3_literal.py`）、流式 PSD 解析（`psd_binary.py`）、懒定位（`psd_locate.py`）、画布缩放（`plan_scale.py`）与开源 JPG 编码（`jpg_compress.py`） | 是 |
| `typeset/scripts/compress_jpg.py` | 原生直读 PSD 第 5 段复合图（或无损中间图）并经开源 `jpegli`/`mozjpeg`（按 `SSIMULACRA2` 阈值控质）直出最终 JPG、环境探测与体积对比 | 是 |
| `typeset/scripts/ocr_audit.py`、`align_jp_ref.py`、`make_compare_sheets.py` | 50% 日文叠图、三栏对比图（`1.原图 | 2.改之后 | 3.改之前`）、OCR 与竖排标点像素间隙审计 | 是 |
| `typeset/scripts/inspect_psd.py`、`build_pentagram_svgs.py`、`s3_pentagram.jsx` | PSD 图层检查、创约五芒星矢量 SVG 构建与置入脚本 | 是 |
| `typeset/scripts/check_vert_punct_matrix.py` & `fixtures/` | 竖排标点矩阵渲染夹具（`render_vert_punct_matrix.jsx`）与间隙验收脚本 | 是 |
| `typeset/scripts/tests/` & `typeset/requirements.txt` | 单元测试（`test_typeset_core.py`、`test_jpg_compress.py`、`test_ocr_audit.py`）与可选 CV/OCR 依赖清单 | 是 |
| `typeset/inbox/` | 无字底图临时投放目录（仅说明入 Git，图片与 PSD 全忽略） | 仅说明 |
| `.cache/typeset/` | 运行态输出：`batch_out/`、`compare_sheets/`、`audit/`、`bin/`、`staging_lossless/`（可选缩放中间图）、`active_plan.jsx`、`active_patch.jsx`、`local.json` | 否（`.gitignore`） |

`patch` 与 `prepare` 共用 `lib/es3_literal.py` 将参数写成 ExtendScript 字面量。文本中的 CRLF、LF、CR 均编译为 Photoshop 段落回车；Unicode 行分隔符（U+2028）和段落分隔符（U+2029）以转义形式保留原值。`lib/rules.py` 独立以 ASCII JSON 编译排版规则。

---

## 运行环境与配置

基础纯 Python 规则编译、BOM 检查、`plan_scale` 与单测仅使用标准库：
```powershell
python typeset/scripts/workflow.py build
python -m unittest discover -s typeset/scripts/tests -p "test_*.py" -v
```

图像配准、三栏对比图、OCR 审计与开源 JPEG 编码（`imagecodecs` 内置 `jpegli`/`mozjpeg`）使用独立虚拟环境 `.venv-typeset/`：
```powershell
py -3.12 -m venv .venv-typeset
./.venv-typeset/Scripts/python.exe -m pip install -r typeset/requirements.txt
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py check-env
```

外部工程源、二进制与模型路径优先级为：**环境变量 > `.cache/typeset/local.json` > 便携默认值**：
- `INDEX_X_PSD_ROOT`（或 `local.json["psd_root"]`）：外部源 PSD 根目录，默认 `~/OneDrive/某系列/X系列/工程文件`；
- `INDEX_X_TYPESET_ASSETS`（或 `local.json["assets_dir"]`）：外置非公开底图/模板目录，默认 `<PSD_ROOT>/_typeset_assets`；
- `INDEX_X_NDLOCR_SRC`（或 `local.json["ndlocr_lite_src"]`）：可选本地 NDLOCR-Lite `src` 目录，未配置时 `probe` 可传入 `--engine rapidocr`；
- `INDEX_X_SSIMULACRA2_BIN`（或 `local.json["ssimulacra2_bin"]`）：`ssimulacra2` 感知质量评估二进制路径，默认 `.cache/typeset/bin/ssimulacra2.exe`（可从 `libjxl` 官方 Release 提取；未安装时可显式传入 `--mode distance --distance 1.0` 或 `--legacy-ps-jpg`，脚本绝不静默降级）。

---

## 常用命令速查

### 1. 需求 1：台词/译名修改同步图片（不动位置）

```powershell
# 从主库正文 git diff 定位受影响的彩图与现行正文对照
python typeset/scripts/workflow.py sync-diff --diff HEAD

# 定位目标图片的可编辑文本图层（优先读源 PSD，无源 PSD 时自动回退 layouts/s*.json）
python typeset/scripts/workflow.py locate --img S1_01-Illustrations1.jpg

# 常规原地改字默认优先通过 PhotoCraft MCP headless 执行（动态查 layer id、type.edit 显式传 runs 与 rotateRoman、doc_save 设 maximizeCompatibility: true；详见 docs/agents/typeset-maintenance.md）。
# 需 --fit-frame / 纵中横 / mojiZume / 傍点 / 系列批量重写或 PhotoCraft 渲染不达标时，回退至下方 PS 流程：
# 预检替换规则并生成 .cache/typeset/active_patch.jsx（涉及框内人名增减字时可追加 --fit-frame；默认只保存分层 PSD 后由开源编码器直读复合图出 JPG，如需旧版 PS 直出可追加 --legacy-ps-jpg）
python typeset/scripts/workflow.py patch --img S1_01-Illustrations1.jpg --replace "旧句" "新句"
```
在 Photoshop 执行：
```javascript
$.evalFile(File("<INDEX_X_ROOT>/typeset/patch_text.jsx"));
return "DONE";
```
使用开源编码器直读 PSD 复合图一步直出最终 JPG（也可对外部源 PSD 直接运行 `encode --from-psd`；`verify`/`deploy` 会阻断尚未重新编码的陈旧成品）：
```powershell
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode S1_01-Illustrations1.jpg
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py verify S1_01-Illustrations1.jpg --overlay
```

### 2. 需求 2：无字底图自动嵌字

当前 `compose_from_plan.jsx` 仍以 Photoshop 为执行宿主（成稿后的常规原地改字默认转由 PhotoCraft 执行，分工见 [typeset-maintenance.md](../docs/agents/typeset-maintenance.md)）。验证入口分工：`workflow.py verify` 针对 `batch_out/` 成品执行 `ocr_audit` 与叠图检查，`plan_runner.py verify` 针对 `.plan.json` 额外输出局部 `crops_*.jpg`。

```powershell
# 1) 提取日文原图 OCR 行框并映射到底图坐标
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py probe --clean typeset/inbox/S3_17-Illustrations1.jpg --vol S3_17

# 2) 编写 plans/S3_17-Illustrations1.plan.json（含 ref_canvas 时会按底图尺寸自动缩放）并编译
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py prepare typeset/plans/S3_17-Illustrations1.plan.json
```
在 Photoshop 执行：
```javascript
$.evalFile(File("<INDEX_X_ROOT>/typeset/scripts/compose_from_plan.jsx"));
return "DONE";
```
编码最终 JPG 并验证输出与三栏对比：
```powershell
./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode S3_17-Illustrations1.jpg
./.venv-typeset/Scripts/python.exe typeset/scripts/plan_runner.py verify typeset/plans/S3_17-Illustrations1.plan.json
```

### 3. 回流 `EPUB/` 与同步映射表

```powershell
# 默认 Dry-Run 预览，确认后追加 --apply；如需同步回写外部源 PSD（直接覆写，依托 OneDrive 版本历史，不生成 *.bak.psd）追加 --sync-psd
python typeset/scripts/workflow.py deploy S1_01-Illustrations1.jpg --update-mapping
python typeset/scripts/workflow.py deploy S1_01-Illustrations1.jpg --update-mapping --apply
python typeset/scripts/workflow.py gate --diff HEAD
```
