---
name: typeset-from-clean
description: 无字底图自动嵌字工作流（无字底图 + EPUB/交稿文本 + 日文参考 → OCR 定位与画布缩放 → 分层可编辑 PSD + 成品 JPG → 核验入库）。触发词：无字图嵌字、新插图嵌字、无字底图生成嵌字、从无字图做彩插、typeset from clean。
---

# 无字底图自动嵌字流程（`typeset-from-clean`）

文档职责与入口见 [文档索引](../../../docs/README.md)。先阅读 [typeset-typography-spec.md](../../../docs/typeset-typography-spec.md) 与 [typeset-maintenance.md](../../../docs/agents/typeset-maintenance.md) 锁定当前系列的字体、特效与注音规范，运行环境与外部源目录解析见 [typeset/README.md](../../../typeset/README.md)。

---

## 1. 收集正文上下文与日文参考

1. 确定作品号 `<VOL>`（如 `S3_16`、`S4_07`）、成品图名 `<IMG>` 与无字底图路径 `<CLEAN>`（如 `typeset/inbox/<IMG>`）。
2. 拉取本仓库正文 `<ruby>`、目录标题、译名裁定及同系列参考信息：
   ```powershell
   python typeset/scripts/workflow.py context --vol <VOL> --img <IMG> --clean "<CLEAN>"
   ```
   - 外部源／Donor PSD 与外置模板（`_typeset_assets`）的路径解析优先级与隔离边界见 [`typeset/README.md`](../../../typeset/README.md#运行环境与配置) 与 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)。
   - 若对应卷尚未入 `EPUB/`，先向用户取得交稿文本或结合 `.cache/epub-work/japanese-text/` 日文结构确认译文，严禁私自编造译文。
   - 可查阅同系列已定稿排版配方 `typeset/data/layouts/<series>.json` 或 `typeset/plans/*.plan.json` 复用字体、字号与特效风格。

---

## 2. 日文配准、OCR 取证与方案编写

1. 提取日文行框并映射至无字底图坐标（未配置 `INDEX_X_NDLOCR_SRC` 时可改传 `--engine rapidocr`）：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py probe --clean "<CLEAN>" --vol <VOL>
   ```
   证据输出至 `.cache/typeset/audit/plan_probe/<底图文件名>/`（传 `--engine rapidocr` 时位于其下 `rapidocr/` 子目录，含 `boxes.json`、`annotated.png`、`overlay.jpg`）。
2. 查看 `annotated.png` 与 `overlay.jpg`，确认各文字块坐标、方向、特殊注音（常规人名注音省略，特殊语义注音保留全角括号并配置 `auto_gloss`）及人物矢量框（底图自带空框则居中对齐，空白底图用 `vector_frames` 生成）。
3. 参照 [schema_example.plan.json](../../../typeset/plans/schema_example.plan.json) 将排版方案写入 `typeset/plans/<STEM>.plan.json`，务必填写 `ref_canvas: [宽, 高]`；若后续底图分辨率与 `ref_canvas` 不同，`prepare` 会自动调用 `scale_plan_to_canvas` 等比适配全部坐标、字号与特效尺寸。

---

## 3. 编译方案与合成渲染

1. 校验、自适应缩放并编译至 `.cache/typeset/active_plan.jsx`：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py prepare typeset/plans/<STEM>.plan.json
   ```
2. 在宿主执行共用合成引擎（当前 `compose_from_plan.jsx` 仍以 Photoshop 为执行宿主；成稿后的常规原地改字默认转由 PhotoCraft 执行，见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)）：
   ```javascript
   $.evalFile(File("<INDEX_X_ROOT>/typeset/scripts/compose_from_plan.jsx"));
   return "DONE";
   ```
   分层 PSD 写入 `.cache/typeset/batch_out/<Series>/`（含 `target_w`/`target_h` 缩放的方案另写无损 ZIP TIFF 至 `.cache/typeset/staging_lossless/<Series>/`）。
3. 使用开源编码器从分层 PSD（或缩放无损图）直出最终 JPG（机制见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)）：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode <IMG>
   ```

---

## 4. 多模态自检与入库

1. 生成三栏对比图、50% 日文叠图与文字块特写条：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/plan_runner.py verify typeset/plans/<STEM>.plan.json
   ```
2. 使用 `read_file` 亲眼核查 `.cache/typeset/audit/ov_<STEM>.jpg`、`.cache/typeset/audit/crops_<STEM>.jpg` 与 `.cache/typeset/compare_sheets/compare_<STEM>.jpg`，有瑕疵则微调 `.plan.json` 重复第 3–4 步。
3. 经用户确认后，按需部署至 `EPUB/` 或指定新卷素材目录并运行门禁（部署到 `EPUB/` 时加 `--no-gate` 避免紧接的 `workflow.py gate` 重复校验；仅传 `--out-dir` 时不需 `--no-gate`）：
   ```powershell
   python typeset/scripts/workflow.py deploy <IMG> --update-mapping --apply --no-gate
   # 若尚未建卷，改传 --out-dir "<新卷素材目录>" --apply 交接 volume-import
   python typeset/scripts/workflow.py gate --diff HEAD
   ```
