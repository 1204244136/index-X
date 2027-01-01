---
name: typeset-text-sync
description: 台词或译名修改后的彩插原地同步工作流（EPUB 正文差异 / 映射表变更 → PSD 文本层定位 → 原地改字渲染 → 对比核验 → 回流 EPUB 与门禁）。触发词：同步改图、台词改了改图片、译名同步彩插、彩图改字、patch illustration text。
---

# 台词/译名同步修图流程（`typeset-text-sync`）

文档职责与入口见 [文档索引](../../../docs/README.md)。本流程用于需求 1：**当主库正文台词或译名修订命中彩插时，只改文字、不动版式坐标，默认优先由 PhotoCraft 执行原地改字与重渲闭环（需高级排版算子或渲染不达标时回退 Photoshop）**；技术规范见 [typeset-typography-spec.md](../../../docs/typeset-typography-spec.md)，维护边界与 PhotoCraft 注意事项见 [typeset-maintenance.md](../../../docs/agents/typeset-maintenance.md)，运行环境与外部源配置见 [typeset/README.md](../../../typeset/README.md)。

---

## 1. 定位受影响图片与文本层

1. 若刚刚修改了 `EPUB/` 正文，先识别命中插图与最新正文原句：
   ```powershell
   python typeset/scripts/workflow.py sync-diff --diff HEAD
   ```
2. 列出目标图片的可见文本图层（外部源 PSD 路径优先级与本地同步前置见 [`typeset/README.md`](../../../typeset/README.md#运行环境与配置)；无源 PSD 时自动降级读取 `typeset/data/layouts/s*.json`）：
   ```powershell
   python typeset/scripts/workflow.py locate --img <IMG_NAME>
   ```
3. 运行 `python typeset/scripts/workflow.py hosts --img <IMG_NAME>`，按持久层号核对要改的文字层。映射表末列只汇总对应引句。未入表的姓名、目录、Phase、黑白图同样逐层查。若本机源与成图版本不符，先找回已确认的工程，不能把静态布局或旧源当成现稿。
4. 对照日版截选边界与 [译名裁定总表](../../../docs/translation-name-rulings.md) 确定最终入图文本（日文原图有节选时只替换对应节选范围）。即使源层标作「已核无需」，也要核新文字是否新增纵中横、标点压缩、框体联动或复合矢量。

---

## 2. 预检与原地渲染（不动位置）

1. **普通改字用 PhotoCraft（`photocraft-cli.exe mcp --headless`）**
   - 打开只读源 PSD 执行原地改字，保存 `.psd` 至 `.cache/typeset/batch_out/<Series>/`；完整读写根隔离、逐字 `runs`、`rotateRoman`、`maximizeCompatibility` 与回读 `type.info` 等注意事项见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)。
   - 混排先试排并保存重开，对照图层结构、字体、逐字属性、行距、方向、边界、注音和实图。禁止以字距、基线或叠字模拟原生排版，禁止擅自增删拆层、栅格化或换字体。
2. **需要原生排版时直接用 Photoshop（`patch_text.jsx`）**
   - 目标层有 `BaselineDirection=3`、非零 `Tsume`、联动框或复合矢量，或试排不能保留版式时，从未改过的原工程副本开始。不得为了批量执行而跳过普通层的宿主判断。
   - 兜底触发条件见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)；执行以下命令生成补丁并在 Photoshop 运行宿主脚本：
   ```powershell
   python typeset/scripts/workflow.py patch --img <IMG_NAME> --replace "<旧文本>" "<新文本>"
   ```
   - 同一句出现在多个图层时，追加 `--layer "<图层名>"` 消除歧义。
   - 在 Photoshop 执行宿主脚本：
   ```javascript
   $.evalFile(File("<INDEX_X_ROOT>/typeset/patch_text.jsx"));
   return "DONE";
   ```
   分层 PSD 写入 `.cache/typeset/batch_out/<Series>/`（不改写源 PSD，无需在宿主额外导图）。
3. 使用开源编码器从分层 PSD 直出最终 JPG（机制与依赖要求见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)）：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py encode <IMG_NAME>
   ```

---

## 3. 对比核验与回流 `EPUB/`

1. 生成三栏对比图与 50% 日文叠图，并执行像素间隙/结构快检：
   ```powershell
   ./.venv-typeset/Scripts/python.exe typeset/scripts/workflow.py verify <IMG_NAME> --overlay
   ```
2. 使用 `read_file` 亲眼查看 `.cache/typeset/compare_sheets/compare_<STEM>.jpg`（顺序：`1. 原图 | 2. 改之后 | 3. 改之前`），确认字色、字号、标点间距与框边距正常。
3. Dry-Run 预览并经用户确认后落盘至 `EPUB/`、更新映射表与（可选）源 PSD（`--sync-psd` 覆写规则见 [彩插排版维护流程 §1](../../../docs/agents/typeset-maintenance.md#1-职责边界与数据隔离)），再运行统一门禁（`--no-gate` 跳过 `deploy` 内置重复校验，由 `workflow.py gate` 单次调用 `publish_preflight.py`）：
   ```powershell
   python typeset/scripts/workflow.py deploy <IMG_NAME> --update-mapping
   python typeset/scripts/workflow.py deploy <IMG_NAME> --update-mapping --apply --no-gate
   python typeset/scripts/workflow.py hosts --scan --img <IMG_NAME> --products .cache/typeset/batch_out --apply
   python typeset/scripts/workflow.py gate --diff HEAD
   ```
