# 彩插排版维护流程

文档职责与入口见 [文档索引](../README.md)。涉及 `typeset/` 模块的脚本改造、规则编译、彩插改字同步或无字底图嵌字时读取本流程；核心排版参数见 [彩图修嵌与排版规范](../typeset-typography-spec.md)，命令参数见 [typeset 模块说明](../../typeset/README.md)。

---

## 1. 职责边界与数据隔离

1. **双模式职责**：
   - **台词/译名同步修图（需求 1）**：通过 `typeset/scripts/patch_text.py` + `typeset/patch_text.jsx` 对现有 PSD 执行原地文本层替换（默认不动坐标与样式，仅在人物框词长明显变化时按需启用 `--fit-frame` 自适应调整外包矢量框）。
   - **新卷无字底图嵌字（需求 2）**：通过 `typeset/scripts/plan_probe.py`、`plan_runner.py`、`compose_from_plan.jsx` 结合 `typeset/data/layouts/s*.json` 配方参考与 `lib/plan_scale.py` 画布自适应缩放，从无字底图生成可编辑分层 PSD 与成品 JPG。
2. **输出与外部源隔离**：
   - 所有渲染产物（`batch_out/`）、外置工具二进制（`bin/`）、对比图（`compare_sheets/`）、叠图与报告一律写入仓库根 `.cache/typeset/`（已被 `.gitignore` 忽略）。
   - **默认编辑宿主（PhotoCraft 优先、Photoshop 兜底）**：常规 PSD 文本编辑（含横排与竖排）默认优先使用本机 **PhotoCraft**（`photocraft-cli.exe mcp --headless` 或 GUI；当前已实测 `0.25.0`），保存后由开源编码流水线直出 JPG。仅在以下场景回退至 **Photoshop**：需要执行现有 ExtendScript 批量引擎（`patch_text.jsx` / `compose_from_plan.jsx`）、`--fit-frame` 自适应缩框、竖排双标点纵中横（`baselineDirection: "cross"`）、`mojiZume` 标点压缩、复合矢量傍点层、声明式布局算子，或遇到 PhotoCraft 渲染/字距不达标时。
   - **PhotoCraft 使用注意事项**：
     1. `type.edit` 替换文本时若省略 `runs`，会按旧字符偏移机械沿用字体（导致汉字误落到 `TsukuMinPro-L`，或英文、标点误落到正文 CJK 字体）；必须按逐字符类型显式传入完整 `runs`（如 `S4` 汉字 `FZFW-ZhuZiAOldMin-B--GB1-0`、标点 `TsukuMinPro-L`、拉丁词 `SourceHanSansCN-Medium`），并对竖排连续西文词保留 `rotateRoman: true`。
     2. 图层 `id` 为单次打开会话内动态分配，严禁硬编码旧 ID；须在 `doc_open` 后通过 `document.inspect` 按文本或层级实时定位。
     3. 竖排中全角括号与横转拉丁词（如 `『ITEM』`）之间的间隙相比 Photoshop 略松（细微字距差异）；临时稿与常规编辑可接受，正式终稿如需像素级对齐须微调 `tracking` 或回退 Photoshop。
     4. 保存 `.psd` 时显式传 `maximizeCompatibility: true` 写回复合像素与 ICC（已实测 `load_psd_composite` 可直接解码进入 `compress_jpg.py`）；首次启用新的竖排混排编辑后应重新打开 `.psd` 回读 `type.info`，确认 `orientation`、逐字 `runs` 与 `rotateRoman` 未丢失。
     5. 仍须严格隔离读写根（`--automation-read-root` 指向外部源 PSD 目录，`--automation-write-root` 指向 `.cache/typeset/` 或显式暂存目录），严禁直接覆盖只读源 PSD。
   - **原生直读 PSD → 开源直出 JPG 流水线**：默认流程由 PhotoCraft 或 Photoshop（按上条分工）仅保存分层 `.psd`（启用“最大兼容性”写回复合像素）至 `.cache/typeset/batch_out/`（仅含 `target_w`/`target_h` 缩放的方案另写无损 ZIP TIFF 至 `.cache/typeset/staging_lossless/`），再由 `typeset/scripts/compress_jpg.py`（依赖 `.venv-typeset/` 的 `imagecodecs` + `.cache/typeset/bin/ssimulacra2`）在内存中直接解码 PSD 第 5 段复合图与 ICC 并按 `typeset/data/rules_config.json["jpg_export"]` 一步直出最终 JPG，既免除宿主导出耗时，也避免有损二次重压；编码依赖缺失时明确报错退出，绝不静默降级，仅当显式传 `--legacy-ps-jpg` 时切回 Photoshop 直接导出 JPG。
   - 外部源 PSD（按 `INDEX_X_PSD_ROOT` > `.cache/typeset/local.json` > 默认 `~/OneDrive/某系列/X系列/工程文件` 解析，与 [AGENTS.md](../../AGENTS.md#数据流与编辑边界) 中禁止直接编辑 `.epub` 的 OneDrive 发布副本属不同目录）默认保持只读，使用前确认目标工程文件已在本地同步就绪；仅在用户明确执行 `deploy.py --sync-psd --apply` 时方可回写外部工程文件；由于外部工程目录依托 OneDrive 自身线上版本历史留档，覆写时**直接覆盖原 `.psd`，禁止在工程目录生成 `*.bak.psd` 等本地备份副本**，以免污染目录。
   - `.cache/typeset/` 与 `EPUB/` 写入受 `tools/edit_safety.py` 约束，禁止把非公开工程图、商业字库或本机绝对路径写入仓库受控文件。

---

## 2. 视觉验收与三栏对比标准

1. **三栏对比固定顺序**：`1. 原图（日版） | 2. 改之后（当前成品） | 3. 改之前（原 EPUB 图 / 无字底图）`，顺序不得颠倒。
2. **目视复核要素**：每次渲染后通过 `workflow.py verify` 或 `plan_runner.py verify` 生成对比图与 50% 日文叠图，亲眼核对：
   - 配色、字号、字体层级与特殊注音形式（字上/字右真注音 vs 行内括号小字）是否与日版及 `EPUB/` 一致；
   - 竖排低标点墨迹间隙、连续问叹号纵中横与续行全角缩进是否整齐无重叠；
   - 结果展示一律附带可点击的 `file:///` Markdown 链接（含本机绝对路径的链接不写入版本化文档或提交信息，见 [AGENTS.md 版本控制边界](../../AGENTS.md#版本控制边界)）。
3. **写死底框原则**：若发现背景底图已把人物框像素写死在画作层中，禁止直接涂改原画，仅在框内优化排版位置。

---

## 3. 脚本与规则修改门禁

1. **UTF-8 BOM 守护**：修改 `typeset/patch_text.jsx`、`typeset/jsx/**/*.jsx`、`typeset/scripts/**/*.jsx` 或 `typeset/plans/**/*.jsx` 后，必须执行 `python typeset/scripts/workflow.py build`，确认全部 `.jsx` 保留 UTF-8 BOM。
2. **规则单一来源**：修改 `typeset/data/rules_config.json` 后必须运行 `python typeset/scripts/workflow.py build` 重新编译 `typeset/jsx/rules_config.jsx`。
3. **回流入库门禁**：通过 `typeset/scripts/deploy.py` 更新 `EPUB/` 图片与 `docs/illustration-text-mapping.tsv`／`.md` 前须先跑 Dry-Run 预览；`--apply --no-gate` 落盘后运行 `python typeset/scripts/workflow.py gate --diff HEAD`（单次通过主库 `publish_preflight.py` 完成插图映射、`--diff` 与 EPUB 预检），且绝不自动执行 `git push`。
