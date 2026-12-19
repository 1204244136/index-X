#!/bin/sh
# 切换分支、拉取或提交后，从译名裁定总表 §6 单向生成本地 .cache/character-speech-habits.csv。
# 失败仅告警、不阻塞 Git 操作；切到尚无 --export 接口的历史提交时静默跳过。
ROOT=$(git rev-parse --show-toplevel 2>/dev/null) || exit 0
SCRIPT="$ROOT/tools/check_speech_habits.py"
RULINGS="$ROOT/docs/translation-name-rulings.md"
OUT="$ROOT/.cache/character-speech-habits.csv"

[ -f "$SCRIPT" ] && [ -f "$RULINGS" ] || exit 0
grep -q -- '--export' "$SCRIPT" 2>/dev/null || exit 0

# Windows 上 Microsoft Store 占位符也会通过 command -v，须实际执行探针跳过。
run_export() {
    "$@" "$SCRIPT" --rulings "$RULINGS" --export --out "$OUT" --quiet \
        || printf '%s\n' "[警告] 自动生成 $OUT 失败，请手动运行 python tools/check_speech_habits.py --export" >&2
}

if command -v python3 >/dev/null 2>&1 && python3 -c "import sys" >/dev/null 2>&1; then
    run_export python3
elif command -v python >/dev/null 2>&1 && python -c "import sys" >/dev/null 2>&1; then
    run_export python
elif command -v py >/dev/null 2>&1 && py -3 -c "import sys" >/dev/null 2>&1; then
    run_export py -3
else
    printf '%s\n' "[警告] 未找到可用 Python，跳过自动生成 $OUT" >&2
fi
exit 0
