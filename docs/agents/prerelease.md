# 预发布维护

回到[文档索引](../README.md)。守门命令见[预发布工具](../../tools/README.md#单卷预发布)；修改成品仍执行[内容维护流程](content-maintenance.md)。

## 职责分工

- `master` 是正式成品与全部共享资料的唯一基线：正式卷、`tools/`、`docs/`、`.agents/`、`.github/`、`site/`，以及尚未转正卷的译名裁定、说话习惯、插图映射与待收录占位均在这里维护。
- `prerelease/<完整作品号>` 只增加该卷自己的 `EPUB/【作品号】.../` 成品目录，不得携带共享资料、工具或其他卷的改动；预发布分支不公开推送，也不上传 OneDrive。
- 预发布卷必须在独立 Git worktree 中维护，使用该 worktree 自己的 `.cache/epub-work/` 与清单；日文参考由工具自动只读复用主检出的 `.cache/epub-work/japanese-text/`。主工作树不得切到预发布分支后沿用正式缓存。

## 全库检查范围

凡未限定单卷的文本查询、定位、排查与统计（包括在 `master` 发起的关键词检索、引句定位、术语／惯例核查与全库检查），均须先用 `git worktree list --porcelain` 列出仓库的全部 Git 工作树，按增量边界逐树核对；用户明确限定具体卷目或工作树时，按指定范围执行。

- `master` 检查全部正式卷。
- 每个 `prerelease/<完整作品号>` 工作树**只查该分支多出的那一卷**（即其 `EPUB/【<完整作品号>】.../`），跳过该工作树里与 `master` 重复的正式卷副本，避免冗余扫描。
- 其他工作树只查相对 `master` 新增或变更的卷与文件，不重复扫描未改动内容。

汇总时按完整作品号去重，说明各工作树的实际覆盖范围及未核验项。

## 标准 Git 操作流程

1. **建卷登记**：先在 `master` 的 [作品对照表](../work-correspondence.md) 登记占位与 `📝 预发布` 状态，并在 [`site/catalog-data.js`](../../site/catalog-data.js) 对应条目设置 `"status": "pending"` 与 `"preview": true`（书名与 X 版目录一致）；提交后用原生 Git 建分支与独立工作树：
   ```powershell
   git branch prerelease/<作品号> master
   git worktree add <独立路径> prerelease/<作品号>
   ```
2. **制作与本卷同步**：在独立 worktree 按[新书导入](../../.agents/skills/volume-import/SKILL.md)或校对流程制作，写后运行 `python tools/publish_preflight.py --from-git`、`python tools/publish_auto.py --only-books "chinese-text/<书目录>"`（仅更新本 worktree 本地缓存并自动阻断上传）并提交本卷。
3. **跟进主线与复核**：主线更新后在主工作树运行 `python tools/prerelease.py rebase`（或在独立 worktree 手工执行 `git rebase master`；保留各次修订的独立提交，任何情况下均不要求压成单笔），再运行 `python tools/prerelease.py check <作品号> --require-jp` 按最新规则与跨书 UUID 复核成品。
4. **正式转正**：在独立 worktree 确认已完成最新 `rebase`（落后 `master` 为 0，不限制领先提交数）且 `prerelease.py check <作品号> --require-jp` 通过后，切回主工作树：
   - 执行 `git merge --ff-only prerelease/<作品号>`（只导入本卷目录）；
   - 将 [`site/catalog-data.js`](../../site/catalog-data.js) 对应条目的 `status` 改为 `"done"`、移除 `"preview"` 并补全 `source`／`note`，同步更新 [作品对照表](../work-correspondence.md) 状态为 `✅ 已成品`；
   - 运行 `python tools/prerelease.py guard`、`python tools/publish_preflight.py --from-git --require-jp` 与 `python tools/check_epub_validity.py "EPUB/<书目录>" --structural --strict`，确认后提交主线；
   - 按书执行 `python tools/publish_auto.py --only-books "chinese-text/<书目录>" --dry-run` 核对后正式同步 OneDrive，收尾按需清理本地恢复分支与 worktree。
