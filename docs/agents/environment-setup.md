# 克隆与运行环境配置

文档职责与入口见 [文档索引](../README.md)。本文件说明轻量化克隆、Python 运行环境、GPU 验证与无日文参考起步方式；各工具 CLI 参数与 `check_environment.py` 退出码见 [工具合同](../../tools/README.md)，面向使用者的资料定位与受阻说明见 [智能体资料访问与受阻说明](reference-access.md)。

普通中文查询与打包无需外部内容，原文工作源及缓存是生成物，按任务准备后再调用对应入口。

## 1. 轻量化克隆

若不需要完整提交历史或仅需运行文本侧工具，可选择浅克隆或免图片稀疏检出（打包 EPUB 或图片校验仍需完整检出 `EPUB/**/Images/*`）：

```bash
# 仅获取最新快照（含完整图片，可正常打包与体检）
git clone --depth 1 https://github.com/1204244136/index-X.git

# 仅查正文／跑文本工具（跳过图片资源）
git clone --filter=blob:none --no-checkout https://github.com/1204244136/index-X.git
cd index-X
git sparse-checkout set --no-cone '/*' '!/EPUB/**/Images/*'
git checkout
```

## 2. 创建与核验独立环境

以 CI 使用的 Python 3.12 为验证基线。基础检查、打包和 `unittest` 使用标准库；图片与表格功能按需安装根目录的 `requirements.txt`，L2 依赖在 `requirements-vector.txt` 单独维护（彩插排版模块环境见 [`typeset/README.md`](../../typeset/README.md)）。依赖清单约束直接依赖的兼容范围，不是跨平台锁文件；GPU 构建与模型缓存另外准备。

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

L2 语义对齐使用单独环境 `.venv-vector`。以下为可移植的 CPU 安装例；GPU 按 [PyTorch 官方安装入口](https://pytorch.org/get-started/locally/) 或下方 AMD 说明选择硬件适用的构建，替换第一条安装命令，再安装同一份 L2 清单：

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

外部软件按任务准备：Git 用于复核差异；PowerShell 用于拉取与同步；calibre 的 `ebook-convert` 用于 EPUB → DOCX，`calibre-debug` 用于补充合法性检查，未在 PATH 中的安装仍可由相应工具的显式参数定位。ImageHash 可选增强图片感知哈希，可在维护环境运行 `python -m pip install ImageHash`；缺失时保留 Pillow 指标。BetweenLines 不是本仓库基础运行前提，只有使用其 AI 校对流程时才另行部署并配置实际采用的档案、预设和接口。

## 3. 无日文参考起步与工作源挂载

中文成品检查默认读取 `EPUB/`；各工具在无日文参考时的精确行为与退出码见 [工具合同](../../tools/README.md) 对应簇成员表，取证与受阻口径见 [智能体资料访问与受阻说明](reference-access.md)。

无参考环境的起步命令：

```powershell
python tools/check_epub_health.py --strict
python tools/check_translation_spec.py
python tools/check_note_order.py
python tools/publish_preflight.py --source EPUB
python tools/package_cache_epubs.py --source EPUB --output output/epubs
```

原文核对先按 [智能体资料访问与受阻说明](reference-access.md) 选择直接取证或生成工作源；需要同行工具时，完整 BW 原始提取包按 [日文源导入流程](../../.agents/skills/bw-source-import/SKILL.md) 处理并核对。现成工作源是可选的便捷入口：已解包且符合表头与固定行模板的目录可通过各工具的 `--jp-root`、`--jp-dir` 或 `--jp-base` 直接作为只读参考；已持有工作源 `.epub` 时，可用下列命令预览并建立参考缓存，无需使用维护者的 OneDrive 目录：

```powershell
./tools/pull.ps1 -Side japanese -JapaneseSourceDirectory "<日文工作源epub目录>" -WhatIf
./tools/pull.ps1 -Side japanese -JapaneseSourceDirectory "<同一日文工作源epub目录>"
python tools/check_alignment.py --jp-root .cache/epub-work/japanese-text --require-jp --strict
```

未经整理的 BW 分页源不能直接当作同行参考。参考目录存在不代表对应作品、正文文件或物理行已覆盖；结果分别说明已检查、未核验和已登记例外。普通克隆的本地内容修改与提交分支见 [EPUB 内容维护流程](content-maintenance.md)；CI 同样只承担其实际可执行的单侧检查，日文核验明确跳过，不能据 CI 绿色宣布双语验收。
