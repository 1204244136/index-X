---
name: typeset-text-sync
description: 台词或译名修改后的彩插原地同步工作流（EPUB 正文差异 / 映射表变更 → PSD 文本层定位 → 原地改字渲染 → 对比核验 → 回流 EPUB 与门禁）。触发词：同步改图、台词改了改图片、译名同步彩插、彩图改字、patch illustration text。
---

# 台词/译名同步修图流程（`typeset-text-sync`）

文档职责与入口见 [文档索引](../../../docs/README.md)。本流程用于需求 1：**当主库正文台词或译名修订命中彩插时，只改文字、不动版式坐标，完成 Photoshop 重渲与入库闭环**；技术规范见 [typeset-typography-spec.md](../../../docs/typeset-typography-spec.md)，维护边界见 [typeset-maintenance.md](../../../docs/agents/typeset-maintenance.md)，运行环境与外部源配置见 [typeset/README.md](../../../typeset/README.md)。

---

## 第一步：定位受影响图片与文本层

1. 若刚刚修改了 `EPUB/` 正文，先识别命中插图与最新正文原句：
   ```powershell
   python typeset/scripts/workflow.py sync-diff --diff HEAD
   ```
2. 列出目标图片的可见文本图层（外部源 PSD 按 `INDEX_X_PSD_ROOT` > `.cache/typeset/local.json` > 默认 `~/OneDrive/某系列/X系列/工程文件` 解析，与 `AGENTS.md` 禁止直接编辑 `.epub` 的 OneDrive 发布副本属不同目录；若本机开启 OneDrive 按需文件，需确认目标 `.psd` 已同步到本地而非云端占位；无源 PSD 时自动降级读取 `typeset/data/layouts/s*.json`）：
   ```powershell
   python typeset/scripts/workflow.py locate --img <IMG_NAME>
   ```
3. 对照日版截选边界与 `docs/translation-name-rulings.md` 确定最终入图文本（日文原图有节选时只替换对应节选范围）。

---

## 第二步：预检与原地渲染（不动位置）

1. 运行预检并生成 `.cache/typeset/active_patch.jsx`（若修改了框内人名导致长度变化较大，可追加 `--fit-frame` 自动按对称留白缩放背后矢量框）：
   ```powershell
   python typeset/scripts/workflow.py patch --img <IMG_NAME> --replace "<旧文本>" "<新文本>"
   ```
   - 同一句出现在多个图层时，追加 `--layer "<图层名>"` 消除歧义。
2. 在 Photoshop 执行宿主脚本：
   ```javascript
   $.evalFile(File("<INDEX_X_ROOT>/typeset/patch_text.jsx"));
   return "DONE";
   ```
   分层 PSD 写入 `.cache/typeset/batch_out/<Series>/`（不改写源 PSD，无需在 Photoshop 额外导图）。
3. 使用开源编码器直读刚保存的分层 PSD 复合图一步直出最终 JPG（默认 `jpegli` 4:4:4 + `SSIMULACRA2` 控质；缺失依赖时明确报错，不静默降级）：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode <IMG_NAME>
   ```

---

## 第三步：对比核验与回流 `EPUB/`

1. 生成三栏对比图与 50% 日文叠图，并执行像素间隙/结构快检：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py verify <IMG_NAME> --overlay
   ```
2. 使用 `read_file` 亲眼查看 `.cache/typeset/compare_sheets/compare_<STEM>.jpg`（顺序：`1. 原图 | 2. 改之后 | 3. 改之前`），确认字色、字号、标点间距与框边距正常。
3. Dry-Run 预览并经用户确认后落盘至 `EPUB/`、更新映射表与（可选）源 PSD（加 `--sync-psd` 回写外部工程目录前确认目标 `.psd` 未被 OneDrive 同步锁占用；依托 OneDrive 线上版本历史留档，直接覆写原 `.psd`，**不生成 `*.bak.psd` 本地备份**），再运行统一门禁（`--no-gate` 跳过 `deploy` 内置重复校验，由 `workflow.py gate` 单次调用 `publish_preflight.py` 合并完成映射核对、`--diff` 扫描与 EPUB 预检）：
   ```powershell
   python typeset/scripts/workflow.py deploy <IMG_NAME> --update-mapping
   python typeset/scripts/workflow.py deploy <IMG_NAME> --update-mapping --apply --no-gate
   python typeset/scripts/workflow.py gate --diff HEAD
   ```
