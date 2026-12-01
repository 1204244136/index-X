# 无字底图投放区 (`typeset/inbox/`)

将需要从零自动生成分层 PSD 与成品 JPG 的无字/去字彩插放到本目录（或通过参数直接指定任意本地路径）：

- **命名建议**（推荐按成品标准名命名，便于自动匹配卷号与日文参考）：
  - 副封面：`S3_12-Deputy_cover.jpg`
  - 目录页：`S3_12-Contents.jpg`
  - 彩色插图：`S3_12-Illustrations1.jpg`、`S4_06-Illustrations2.jpg` 等

> 本目录下的图片与 PSD 文件已加入 `.gitignore`，不会提交到 Git；生成的分层 `.psd` 与成品 `.jpg` 输出到仓库根 `.cache/typeset/batch_out/<Series>/`，规划 JSON 保存在 `../plans/`。
