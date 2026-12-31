#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""呼应一致性检查（只读）：定位作品内"应当一致"的呼应点候选，供逐条回原文判定。

## 为什么需要它

同一句日文在作品内出现两次以上（台词被后文引述、同一说法复现、同一口癖），
中文两侧必须一致；只改一侧、或两侧各译各的，就会"呼应断裂"——
读者看到的是前后不一致，严重时后文引述的内容与前文原句矛盾。
这类断裂**不违反任何既有门禁**：行数对齐、XML、加粗、术语裁定都查不出来。

## 七类候选

| 类 | 信号 | 含义 |
| --- | --- | --- |
| 片段多译 | 同一日文片段（引号内或整行）在作品内出现多次，中文译法不一致 | 同一句话被译成多种说法 |
| 同源复现 | 日文两行高度相似（n-gram 倒排 + 序列相似度） | 原句与其引述/复现形态 |
| 引述回指 | 日文引号内的引文、以 `、と。` 收尾的独立回引或近距反问，回前文找出处；引述整体改写但保留 ≥12 字逐字片段时按片段报 | 引述处与被引处须对应 |
| 短平行句 | 相邻两行日文只换一个名词、中文量词/结构不一致 | 同一模板的平行句被改断 |
| 术语多译 | 同一日文术语（片假名/汉字连写）在作品内多次出现，中文用了不同写法 | 同一术语被译成几种（术语嵌在各不相同的长句中，类 1 的片段索引收不到） |
| 模式复述 | 共享日文段落在**中间**（类 4 只比前后缀的盲区），或**短句谓述出现在长行**（类 2 的 20 字门槛与类 4 的 24 字上限造成的长度断档） | 同一句话被复述/接话两次，中文该处译法不一致 |
| 子句跨缝 | 剥除引号与 `。！？!?` 切句后跨行复用同一子句（含 ≤2 字纯假名助词微差：`ヤキが回った`／`ヤキでも回った`），而中文对应句几乎无重叠 | 长对话内嵌句、跨距离复现与跨助词微变被前几类漏掉 |

## 边界

只扫描、只报告，不判定、不写盘、不改书籍；判定与回改由人（或按流程复核）执行。
输出是**候选**而非结论：日文两侧本就不同内容的相近句式不构成呼应，需逐条排除。
命中数不设阈值——候选少不等于没有断裂，候选多也不等于都得改。

## 两类用法的关系（判定纪律）

`--book` 是**单本**扫描，输出候选；候选的**取形方向**不能只看本卷。同一句日文若在
卷内只有一个"局部多数"，而该说法在全库另有主流译法，按局部多数改就会改出全书孤例。
实测教训：S5_03_02 卷内 `そっと息を吐く` 以「吐气」居多（16:10），据此把一处「轻叹
一口气」改成「吐气」；但全库该说法其实是「叹气」占优（214 行中叹气 129、吐气 62），
改动方向与全书惯例相反，随后回退（commit cbee10ca）。

故判定涉及**高频叙述定型**（同一表达在全库出现数十次以上，如 `息を吐く`、`微笑む`、
`顔を上げる`）时，先用 `--convention` 取全库分布，再决定方向：

    python tools/check_echo.py --convention "そっと息を吐" --convention "呆れたように息を吐" \
        --convention-words "叹气,吐气,呼气"

多个 `--convention` 各成一组，按给出顺序取首个命中；`--convention-words` 是中文侧
词表，**词条按正则解释**（中文说法常被助词隔开，写 `叹[气了息]` 比写「叹气」可靠），
落在词表外的计入「未分类」。输出含匹配总数、各词占比与分卷分布（用于识别例外卷）。
只统计、不判定。

用法：
    python tools/check_echo.py --book S1_01 --book S1_02
    python tools/check_echo.py --book S1_01 --out .cache/epub-work/echo-check
    python tools/check_echo.py --book S1_01 --no-pattern-pairs     # 关掉类 6
    python tools/check_echo.py --book S1_01 --no-clause-pairs      # 关掉类 7
    python tools/check_echo.py --convention "そっと息を吐" --convention-words "叹气,吐气"
"""
from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import difflib
import hashlib
import os
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools"))
if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from xhtml_text import physical_lines, text_of_without_ruby  # noqa: E402
from alignment_rules import (  # noqa: E402
    MANUAL_ALIGNMENT_HEADERS,
    NON_PAIR_WORK_IDS,
    TEXTUAL_IMAGE_HEADERS,
)
from xhtml_structure import header_index, pair_structure_problems  # noqa: E402
from sync_core import japanese_reference  # noqa: E402

KANA = r"\u3040-\u30ff"
HAN = r"\u4e00-\u9fff"
WS_COMPACT_RE = re.compile(r"\s+")
HAN_RUN_RE = re.compile(rf"[{HAN}]{{2,}}")
NORM_JP = re.compile(rf"[^{KANA}{HAN}A-Za-z0-9]")
NORM_CN = re.compile(rf"[^{HAN}A-Za-z0-9]")
QUOTE_PAIR = re.compile(r"[「『]([^「」『』]{2,120})[」』]")
CN_QUOTE_PAIR = re.compile(r"[「『“\"]([^「」『』“”\"]{2,80})[」』”\"]")
# 元数据行：head 区的 title／meta／link 与 XML 声明。各文件这些行往往同号，
# 不过滤会在「同源复现」里制造大量假对（实测 S6_24.06.07 报出 256 对，68 对是书名）。
META_LINE = re.compile(r"<\?xml|<!DOCTYPE|<title\b|<meta\b|<link\b", re.I)
# 长音／重复假名串（惨叫、拟声）。这类行彼此互配会造成大量假「同源复现」
# （实测 S6_24.06.07 的 190 对里 79 对属此类）。
LONG_VOWEL = re.compile(r"([\u3040-\u30ff\u30fc])\1{5,}")
# 平假名：引文含它才说明带语法成分（助词/活用），纯片假名或纯汉字的引文是专名。
HIRAGANA = re.compile(r"[\u3040-\u309f]")
# 短平行句的数词+量词：日文侧判断两行是否共享同一个数量短语，中文侧比较量词
# 是否一致（`三名`／`三人的`）。只覆盖常见量词，宁窄勿宽。
NUM_JP = re.compile(r"[一二三四五六七八九十百千万億〇0-9]+[人個回発枚本冊匹頭羽台乗艘機]")
NUM_CN = re.compile(r"[一二三四五六七八九十百千万亿两0-9]+([名人个位只条张台发辆艘架枚本册件次回层栋间套双对])?")

# ---- 类 6「模式复述」用的判据常量（与类 4 的贴边路径互补，见 pattern_echo_pairs）----
# 最长公共子串的锚点长度：先按 5-gram 命中定位，再向右扩展成极大公共串。
PATTERN_GRAM = 5
HAN_TEXT = re.compile(r"[\u4e00-\u9fff]")
KATAKANA = re.compile(r"[\u30a1-\u30fa]")
# 格/系助词：去掉后仍剩下的平假名才算谓述成分。`キスの方が良い` 余 `い`（形容词语尾），
# `哀しくない` 余 `しくない`；而 `インデックスは`／`左方のテッラ` 去掉后没有平假名，
# 是专名串——名单、职员表类噪音主要靠这一条整批消失。
CASE_PARTICLES = frozenset("はがをにでとへものやか")
# 敬称后缀：`フレメアちゃん` 这类人名不能当谓述成分。
HONORIFICS = ("ちゃん", "さん", "さま", "くん", "どの", "君", "たち")
# 引述句：`と` + 引用动词（`と上条は思った` 这类，中间容许 6 字叙述框架）。
QUOTATIVE = re.compile(r"と[^。！？]{0,6}(?:言|思|叫|呟|訊|答|問|繰り返|続け|尋ね|告げ|漏ら|喚)")
# 引号对话行：真呼应的常见载体（类 6 要求至少一侧有它）。
DIALOGUE = re.compile(r"[「『]")
# ---- 类 7「子句跨缝」用的判据常量（见 clause_echo_pairs）----
# 中文侧按整句／引号边界切分，用来判断该句在两侧是否已成立对照，避免同句复用重复报出。
CLAUSE_SPLIT_CN = re.compile(r"[。！？!?「」『』“”]+")
# ---- 类 3「近距引述」用的判据常量（默认开启的高精度近距局部反问／接话引述）----
# 匹配句尾显式引述助词；`ですって／だって／だと／とは` 置前以免 `だって` 残留 `だ`。
ECHO_SUFFIX_RE = re.compile(
    r"^(?:……|…)?(.{3,24}?)([、，]?)(ですって|だって|だとォ?|とは|というのか|って)(?:[？?！!。…]*)$"
)
# `って` 前若为格助词／指示副词连缀（`にとって`／`どうやって`／`として`），不作引述剥离。
ECHO_PARTICLE_GUARD = re.compile(
    r"(?:にと|にとっ|にな|によ|とし|としっ|どうや|こうや|そうや|ああや)$"
)
# 无助词短反问句：整行对话为简短问句，复述前文局部词句。
BARE_ECHO_Q_RE = re.compile(r"^[「『][^「」『』]{2,24}[？?]+[」』]$")
NEAR_ECHO_PARTICLE_WINDOW = 12
NEAR_ECHO_BARE_WINDOW = 6

DEFAULT_OUT = Path(".cache/epub-work/echo-check")
# 书目录名形如 `【作品号】标题`（兼容历史半角 `[]`）。惯例统计要按目录反查作品号。
WORK_DIR_RE = re.compile(r"^【([^】]+)】|^\[([^\]]+)\]")


def norm_jp(text: str) -> str:
    return NORM_JP.sub("", text)


def norm_cn(text: str) -> str:
    return NORM_CN.sub("", text)


def grams(text: str, n: int) -> set[str]:
    if len(text) < n:
        return {text} if text else set()
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def find_book_dir(root: Path, work: str) -> Path | None:
    """按作品号定位目录，兼容全角【】与历史半角[]形态。"""
    if not root.is_dir():
        return None
    found = []
    for entry in sorted(root.iterdir()):
        match = WORK_DIR_RE.match(entry.name)
        if entry.is_dir() and match and (match.group(1) or match.group(2)).upper() == work.upper():
            found.append(entry)
    if len(found) > 1:
        raise ValueError(f"同侧重复作品号 {work}：{' / '.join(str(path) for path in found)}")
    return found[0] if found else None


def iter_works(cn_root: Path, jp_root: Path) -> list[str]:
    """枚举中日两侧都有书目录的作品号（取交集，避免无对照的作品刷告警）。"""
    def names(root: Path) -> set[str]:
        if not root.is_dir():
            return set()
        found: set[str] = set()
        for entry in sorted(root.iterdir()):
            if not entry.is_dir():
                continue
            match = WORK_DIR_RE.match(entry.name)
            if match:
                found.add((match.group(1) or match.group(2)).upper())
        return found

    return sorted(names(cn_root) & names(jp_root))


def load_pairs(work: str, cn_root: Path, jp_root: Path, *,
               source_files: dict[str, dict] | None = None) -> tuple[list[dict], list[str]]:
    """按共享表头与结构规则保守配对；返回 (可靠行记录, 跳过原因/告警)。"""
    work = work.upper()
    if work in NON_PAIR_WORK_IDS:
        return [], [f"{work}: 非同一形态，跳过按行配对"]
    notes: list[str] = []
    cn_dir_entry = find_book_dir(cn_root, work)
    jp_dir_entry = find_book_dir(jp_root, work)
    if cn_dir_entry is None:
        return [], [f"{work}: 中文成品目录未找到（{cn_root}）"]
    if jp_dir_entry is None:
        return [], [f"{work}: 日文参考目录未找到（{jp_root}）"]

    try:
        cn_by = header_index(cn_dir_entry)
        jp_by = header_index(jp_dir_entry)
    except ValueError as exc:
        return [], [f"{work}: {exc}；跳过该作品配对"]

    rows: list[dict] = []
    for seq in sorted(cn_by.keys() | jp_by.keys()):
        if seq in MANUAL_ALIGNMENT_HEADERS:
            notes.append(f"{work}: {seq} 人工对齐例外，跳过按行配对")
            continue
        if seq in TEXTUAL_IMAGE_HEADERS:
            notes.append(f"{work}: {seq} 文本化图片例外，跳过按行配对")
            continue
        if seq not in cn_by:
            notes.append(f"{work}: 缺中文对照 {seq}（日文 {jp_by[seq].name}）")
            continue
        if seq not in jp_by:
            notes.append(f"{work}: 缺日文对照 {seq}（中文 {cn_by[seq].name}）")
            continue
        cn_file, jp_file = cn_by[seq], jp_by[seq]
        cn_data, jp_data = cn_file.read_bytes(), jp_file.read_bytes()
        cn_lines, jp_lines = physical_lines(cn_data), physical_lines(jp_data)
        if len(cn_lines) != len(jp_lines):
            notes.append(f"{work}: {seq} 行数不等（cn={len(cn_lines)} jp={len(jp_lines)}），跳过配对")
            continue
        problems = pair_structure_problems(jp_lines, cn_lines, header=seq)
        if problems:
            notes.extend(f"{work}: {seq} {problem}，跳过配对" for problem in problems)
            continue
        if source_files is not None:
            # Hash the bytes used by detection, not a later read of a changing worktree.
            for side, path, data in (("cn", cn_file, cn_data), ("jp", jp_file, jp_data)):
                source_files[f"{side}:{seq}"] = dict(
                    file=path.name, sha256=hashlib.sha256(data).hexdigest(), line_count=len(cn_lines))
        for i, (cn_raw, jp_raw) in enumerate(zip(cn_lines, jp_lines)):
            # 排除元数据行：各文件的 <title>／<meta>／<link> 与 XML 声明会在同一行号
            # 反复出现，制造大量假「同源复现」（实测 S6_24.06.07 因此报出 256 对，
            # 其中 68 对是各文件同一行的书名）。
            if META_LINE.search(jp_raw) or META_LINE.search(cn_raw):
                continue
            cn = text_of_without_ruby(cn_raw.encode("utf-8"))
            jp = text_of_without_ruby(jp_raw.encode("utf-8"))
            if not cn and not jp:
                continue
            rows.append({"work": work, "seq": seq, "file": cn_file.name, "line": i + 1, "cn": cn, "jp": jp})
    return rows, notes


_REPORTED_END = "、と。"


def _reported_sentence(text: str) -> str:
    """只认独立长句末尾的「、と。」。已有闭引号的引语仍按引号内外分别取证。"""
    text = text.rstrip()
    if not text.endswith(_REPORTED_END):
        return ""
    body = text.removesuffix(_REPORTED_END).strip()
    if body.endswith(("」", "』")):
        return ""
    key = norm_jp(body)
    if (len(key) < 12 or not _has_predicate(key) or LONG_VOWEL.search(key)
            or _is_onomatopoeia(key) or re.fullmatch(r"(.{2,4})\1{2,}", key)):
        return ""
    return body


def _final_sentence(text: str) -> str:
    """仅取多句原话中带明确句界的末句，避免把前面的叙述也当成引文。"""
    body = text.strip().strip("「」『』").rstrip("。！？!?")
    parts = re.split(r"[。！？!?]+", body)
    return parts[-1].strip() if len(parts) > 1 else ""


def fragment_key(text: str, *, quoted: bool = False) -> str:
    """片段归一：只留假名/汉字/字母数字，且剥去行首行尾的引号与句读。

    同一句话的原句形态「…」与引述形态『…』必须归到同一键，
    只在整行仍有原标点时识别引述尾缀，不能把引号内截出的片段当作独立回引。
    """
    if not quoted:
        text = _reported_sentence(text) or text
    return norm_jp(text.strip().strip("「」『』。、！？…‥—─ー～・")).lower()


# 中文侧的虚词/助词：仅这些字不同时，差异通常不承载语义（如「陪我」↔「跟我」）
CN_FUNCTION_CHARS = set("的了吗呢吧啊哦喔呀嘛么着过是在有和与跟同对从向往就都也才又还更最很挺太真")
# 同义替代组：不同字但可互换的常见译法（差异只发生在组内时判「虚词」级）
CN_SYNONYM_GROUPS = (
    frozenset("陪跟随"),
    frozenset("说讲道"),
    frozenset("看瞧望"),
    frozenset("拿取持"),
    frozenset("做作当"),
    frozenset("立站"),
)
# 译体词：同一日文名词的不同中文语体写法（差异可能抬高或降低语气）
CN_STYLE_WORDS = ("女孩", "少女", "女生", "女孩子")


def classify_cn_differences(rows: list[dict]) -> str:
    """给「同一日文片段、中文不一致」的组标注差异性质，用于降噪与优先级。

    - 虚词：差异只涉及虚词/助词或同义替代组（如「陪我」↔「跟我」）
    - 语体：差异涉及译体词（如「女孩」↔「少女」），可能抬高语气，须核原文语气层
    - 实词：差异涉及实词，最需要回原文（可能是真异译）

    三者都是**提示**而非判定：差异性质决定回原文时该看什么，不决定要不要统一。
    """
    def real_chars(text: str) -> set[str]:
        return {c for c in norm_cn(text) if c not in CN_FUNCTION_CHARS}

    def style_set(text: str) -> frozenset[str]:
        return frozenset(w for w in CN_STYLE_WORDS if w in text)

    styles = [style_set(r["cn"]) for r in rows]
    if len(set(styles)) > 1:
        return "语体"
    real = [real_chars(r["cn"]) for r in rows]
    all_diff: set[str] = set()
    for i in range(1, len(real)):
        all_diff |= real[0] ^ real[i]
    if all_diff:
        # 差异字是否全部落在同一个同义替代组内（「陪」↔「跟」这类）
        for group in CN_SYNONYM_GROUPS:
            if all_diff <= group:
                return "虚词"
        return "实词"
    if len({norm_cn(r["cn"]) for r in rows}) > 1:
        return "虚词"
    return "并列"


def _fragments(jp: str):
    """片段多译和其他类别的去重共用同一组原文片段及比较键。"""
    for match in QUOTE_PAIR.finditer(jp):
        yield match[1], fragment_key(match[1], quoted=True)
    body = _reported_sentence(jp) or jp
    if 12 <= len(norm_jp(body)) <= 200:
        yield jp.strip("「」『』"), fragment_key(body, quoted=True)


def frag_groups(rows: list[dict], min_len: int) -> list[tuple[str, list[dict], str]]:
    """类 1：同一日文片段（引号内优先，兼取整行）在多行出现且中文不一致。"""
    index: dict[str, list[tuple[dict, str]]] = defaultdict(list)
    for row in rows:
        for frag, key in _fragments(row["jp"]):
            if len(key) >= min_len:
                index[key].append((row, frag))
    out: list[tuple[str, list[dict], str]] = []
    for key, items in index.items():
        if len(items) < 2:
            continue
        if len({norm_cn(row["cn"]) for row, _ in items}) < 2:
            continue
        seen: set[tuple[str, int]] = set()
        unique = []
        for row, _ in items:
            ident = (row["file"], row["line"])
            if ident in seen:
                continue
            seen.add(ident)
            unique.append(row)
        if len(unique) < 2 or len({norm_cn(row["cn"]) for row in unique}) < 2:
            continue
        out.append((items[0][1], unique, classify_cn_differences(unique)))
    # 实词/语体级差异优先（那才是必须回原文判断的），虚词级差异排后
    order = {"实词": 0, "语体": 1, "虚词": 2, "并列": 3}
    out.sort(key=lambda x: (order.get(x[2], 9), -len(norm_jp(x[0]))))
    return out


def sim_pairs(rows: list[dict], n: int, threshold: float) -> list[tuple[dict, dict, float]]:
    """类 2：日文相似行对（同源复现/引述形态）。

    含长音／重复假名串的行（惨叫、拟声）不参与：它们彼此互配会产出大量假对。
    """
    docs = [r for r in rows
            if len(norm_jp(r["jp"])) >= 20 and not LONG_VOWEL.search(r["jp"])]
    doc_norms = [norm_jp(r["jp"]) for r in docs]
    inverted: dict[str, tuple[set[int], set[int]]] = defaultdict(lambda: (set(), set()))
    for idx, key in enumerate(doc_norms):
        # 覆盖所有起点，避免单字插入/删除翻转奇偶性后丢失全部公共键。
        for k in range(len(key) - n + 1):
            inverted[key[k:k + n]][k % 2].add(idx)
    seen: set[tuple[int, int]] = set()
    out: list[tuple[dict, dict, float]] = []
    for even, odd in inverted.values():
        idxs = even | odd
        if len(idxs) > 40:
            # 全位置索引可能把旧稀疏桶推过高频上限，回退旧偶数桶以保留既有召回。
            idxs = even
        if not 2 <= len(idxs) <= 40:
            continue
        ordered = sorted(idxs)
        for a in range(len(ordered)):
            ia = ordered[a]
            na = doc_norms[ia]
            la = len(na)
            for b in range(a + 1, len(ordered)):
                ib = ordered[b]
                pair = (ia, ib)
                if pair in seen:
                    continue
                seen.add(pair)
                nb = doc_norms[ib]
                lb = len(nb)
                if (2.0 * (la if la < lb else lb)) / (la + lb) < threshold:
                    continue
                sm = difflib.SequenceMatcher(None, na, nb)
                if sm.quick_ratio() < threshold:
                    continue
                ratio = sm.ratio()
                if ratio >= threshold:
                    out.append((docs[ia], docs[ib], ratio))
    out.sort(key=lambda x: -x[2])
    return out


def _common_affix(a: str, b: str) -> tuple[int, int]:
    """最长公共前缀与后缀的长度（类 4 与类 6 共用的贴边判据）。"""
    prefix = 0
    for x, y in zip(a, b):
        if x != y:
            break
        prefix += 1
    suffix = 0
    for x, y in zip(reversed(a), reversed(b)):
        if x != y:
            break
        suffix += 1
    return prefix, suffix


def short_parallel_pairs(rows: list[dict], *, window: int = 1, min_len: int = 6,
                         max_len: int = 24, affix: int = 4,
                         ratio: float = 0.5) -> list[dict]:
    """类 4：短平行句（同一模板、只换名词的相邻行）。

    类 1 要求日文片段相同，类 2 只收 ≥20 字的行；两句只换一个名词、又短于
    20 字时两类都覆盖不到（实测 S2_04-01 L6/L7：`たった三人の『木原』と。`／
    `たった三人の『グレムリン』。`，归一后 9／11 字，本批只改一侧造成
    「三名」／「三人的」断裂）。本类按「同文件、行距 ≤ window、日文长度在
    [min_len, max_len]、最长公共前后缀 ≥ affix、相似度 ≥ ratio、中文不同」
    收候选，并按差异性质排序：

    - 量词：两句共享日文数词（如 `三人`），中文量词不一致（`三名`／`三人的`）；
    - 功能词：中文差异只落在虚词/助词；
    - 实词：其余（平行句的刻意改写也会落在这里，须人工排除）。

    **已知盲区**：本类只比最长公共**前后缀**，共享片段落在中间时（如 S1_09-04
    L391「あら。キスの方が良い？」↔ L394「キスの方が良いッ!!」，前后缀 0/0、
    中间共享 `キスの方が良い` 7 字）整类收不到。该形态与「短行↔长行」的长度
    断档一起由类 6 `pattern_echo_pairs` 补，本类判据保持不变以免既有候选数量回归。

    只报候选，不判定、不写盘；刻意平行而各自成立的写法不得据此强行统一。
    """
    def measures_for(cn: str, number: str) -> set[str]:
        """中文行里以该数字开头的数量短语的量词集合（无则空串）。"""
        found: set[str] = set()
        for match in NUM_CN.finditer(cn):
            if match.group(0).startswith(number):
                found.add(match.group(1) or "")
        return found

    def class_of(left: dict, right: dict) -> str:
        shared = set(NUM_JP.findall(left["jp"])) & set(NUM_JP.findall(right["jp"]))
        for token in shared:
            number = re.match(r"[一二三四五六七八九十百千万億〇0-9]+", token)
            if number is None:
                continue
            ma = measures_for(left["cn"], number.group(0))
            mb = measures_for(right["cn"], number.group(0))
            if ma and mb and ma != mb:
                return "量词"
        a, b = norm_cn(left["cn"]), norm_cn(right["cn"])
        diff = {c for c in set(a) ^ set(b) if c}
        if diff and diff <= CN_FUNCTION_CHARS:
            return "功能词"
        return "实词"

    by_file: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_file[row["file"]].append(row)
    out: list[dict] = []
    for items in by_file.values():
        ordered = sorted(items, key=lambda r: int(r["line"]))
        for i, left in enumerate(ordered):
            a = norm_jp(left["jp"])
            if not (min_len <= len(a) <= max_len) or LONG_VOWEL.search(left["jp"]):
                continue
            for right in ordered[i + 1:i + 1 + window]:
                if int(right["line"]) - int(left["line"]) > window:
                    break
                b = norm_jp(right["jp"])
                if not (min_len <= len(b) <= max_len) or LONG_VOWEL.search(right["jp"]):
                    continue
                if norm_cn(left["cn"]) == norm_cn(right["cn"]):
                    continue
                prefix, suffix = _common_affix(a, b)
                if max(prefix, suffix) < affix:
                    continue
                score = difflib.SequenceMatcher(None, a, b).ratio()
                if score < ratio:
                    continue
                out.append({
                    "left": left, "right": right, "ratio": score,
                    "prefix": prefix, "suffix": suffix, "kind": class_of(left, right),
                })
    order = {"量词": 0, "功能词": 1, "实词": 2}
    out.sort(key=lambda x: (order.get(x["kind"], 9), -x["ratio"]))
    return out


def _gram_positions(text: str) -> dict[str, list[int]]:
    """text 中每个 5-gram 的起始位置（类 6 求最长公共子串的锚点索引）。"""
    index: dict[str, list[int]] = {}
    for start in range(len(text) - PATTERN_GRAM + 1):
        index.setdefault(text[start:start + PATTERN_GRAM], []).append(start)
    return index


def _longest_common_span(a: str, b: str,
                         index_b: dict[str, list[int]] | None = None) -> tuple[int, int, int]:
    """最长公共子串 (长度, a 中起点, b 中起点)。

    类 4 的贴边判据只比前后缀，共享片段落在中间时恒为 0（S1_09-04 L391
    「あら。キスの方が良い？」↔ L394「キスの方が良いッ!!」，前后缀 0/0、
    中间共享 `キスの方が良い` 7 字）。本函数按 5-gram 命中定位锚点再向右扩展；
    短串退回动态规划，保证 <5 字时也能定界。
    """
    if min(len(a), len(b)) < PATTERN_GRAM:
        best = (0, 0, 0)
        previous = [0] * (len(b) + 1)
        for i, char_a in enumerate(a, 1):
            current = [0] * (len(b) + 1)
            for j, char_b in enumerate(b, 1):
                if char_a == char_b:
                    current[j] = previous[j - 1] + 1
                    if current[j] > best[0]:
                        best = (current[j], i - current[j], j - current[j])
            previous = current
        return best
    if index_b is None:
        index_b = _gram_positions(b)
    best = (0, 0, 0)
    for i in range(len(a) - PATTERN_GRAM + 1):
        starts = index_b.get(a[i:i + PATTERN_GRAM])
        if not starts:
            continue
        for j in starts:
            # 只从极大公共串的起点扩展，避免同一串被每个内部位置重复计算。
            if i and j and a[i - 1] == b[j - 1]:
                continue
            length = PATTERN_GRAM
            while (i + length < len(a) and j + length < len(b)
                   and a[i + length] == b[j + length]):
                length += 1
            if length > best[0]:
                best = (length, i, j)
    return best


def _boundary_parallel(a: str, b: str, i_a: int, i_b: int, length: int,
                       width: int = 4, min_context: int = 1) -> bool:
    """共享段两侧紧邻的日文本身不同 → 平行模板（职员表「監督・」「脚本・」形态）。

    这类行对是「同一模板换了内容词」，中文跟着不同是正确行为，按呼应报出来只是噪音。
    一侧为空（短行整体被包含、长行多出的叙述）不算——那正是要抓的形态。

    `min_context` 是两侧都要有够长上下文才比较的门槛。长度断档形态用 2：单字句末
    助词（L292「……哀しくない**の**？」↔ L293「哀しくない**もん**！」里的 `の`）
    不足以判定平行模板，把 1 字上下文当内容词比较会误杀真复述。
    """
    before_a, before_b = a[max(0, i_a - width):i_a], b[max(0, i_b - width):i_b]
    if (before_a and before_b
            and min(len(before_a), len(before_b)) >= min_context):
        n = min(len(before_a), len(before_b))
        if before_a[-n:] != before_b[-n:]:
            return True
    after_a = a[i_a + length:i_a + length + width]
    after_b = b[i_b + length:i_b + length + width]
    if (after_a and after_b
            and min(len(after_a), len(after_b)) >= min_context):
        n = min(len(after_a), len(after_b))
        if after_a[:n] != after_b[:n]:
            return True
    return False


def _is_onomatopoeia(text: str) -> bool:
    """叠词/拟声（`ばしゃばしゃばしゃ`）。

    `LONG_VOWEL` 只收同字连写 6 次以上，换字重复（ばしゃばしゃ）会漏掉。
    """
    if len(text) < 6:
        return False
    pairs = Counter(text[i:i + 2] for i in range(len(text) - 1))
    return pairs.most_common(1)[0][1] >= 0.45 * (len(text) - 1)


def _has_predicate(span: str) -> bool:
    """共享段是否带谓述成分：去掉格助词与敬称后仍有平假名。

    `キスの方が良い` 余 `い`（形容词语尾）、`哀しくない` 余 `しくない`；
    而 `学園都市を`、`左方のテッラ`、`フレメアちゃん` 去掉后没有平假名，是专名串。
    名单、职员表类噪音主要靠这一条整批消失。
    """
    rest = span
    for honorific in HONORIFICS:
        rest = rest.replace(honorific, "")
    rest = "".join(char for char in rest if char not in CASE_PARTICLES)
    return bool(HIRAGANA.search(rest))


def _span_has_content(span: str) -> bool:
    """共享段里要有实字（汉字或片假名）；纯假名语法胶水不构成呼应。"""
    return bool(HAN_TEXT.search(span) or KATAKANA.search(span))


def _mapped_cn(text: str, length_jp: int, start: int, span: int, pad: int = 1) -> str:
    """把日文共享段的相对位置映射回中文行，取该处片段（两侧各放宽 pad 字）。"""
    if not text or length_jp <= 0:
        return ""
    begin = max(0, int(round(start / length_jp * len(text))) - pad)
    end = min(len(text), int(round((start + span) / length_jp * len(text))) + pad)
    return text[begin:end] if end > begin else text[begin:begin + 1]


def _content_bigrams(text: str) -> set[str]:
    return {text[i:i + 2] for i in range(len(text) - 1)}


def _single_content_swap(cn_a: str, cn_b: str, i_a: int, i_b: int, span: int,
                         len_a: int, len_b: int) -> tuple[str, str, str]:
    """整行中文对齐后，只认落在共享日文段映射区间内的**恰好一处实词替换**。

    窗口式比较会把窗口截断位移当成用词差异，复述框架又会给每个窗口带来不同的
    插入段。改为整行对齐再看位置：插入/删除一律视为框架材料（复述前缀、长行多出
    的叙述），只有两侧都有字、长度差 ≤1、至多 4 字的一处 replace 才算「同一个
    句法位上换了词」。

    返回 (中文 A 该处, 中文 B 该处, 差异性质)；性质为空表示没有合格换词。
    """
    na, nb = norm_cn(cn_a), norm_cn(cn_b)
    if len(na) < 2 or len(nb) < 2:
        return "", "", ""
    a0 = i_a / len_a * len(na)
    a1 = (i_a + span) / len_a * len(na)
    b0 = i_b / len_b * len(nb)
    b1 = (i_b + span) / len_b * len(nb)
    found: list[tuple[str, str]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, na, nb).get_opcodes():
        if tag != "replace":
            continue
        if i2 < a0 - 1 or i1 > a1 + 1 or j2 < b0 - 1 or j1 > b1 + 1:
            continue
        x, y = na[i1:i2], nb[j1:j2]
        if not x or not y or abs(len(x) - len(y)) > 1 or max(len(x), len(y)) > 4:
            continue
        if not (HAN_TEXT.search(x) and HAN_TEXT.search(y)):
            continue
        found.append((x, y))
    if len(found) != 1:
        return "", "", ""
    x, y = found[0]
    chars = {char for char in x + y if char}
    return x, y, ("实词替换" if not chars <= CN_FUNCTION_CHARS else "虚词替换")


def _quote_fragment_keys(jp: str, min_len: int) -> set[str]:
    """类 1 会收的片段键（引号内或整行），用于避免类 6 与类 1 重复报同一对。"""
    return {key for _, key in _fragments(jp) if len(key) >= min_len}


def _covered_by_class1(jp_a: str, jp_b: str, min_len: int) -> bool:
    return bool(_quote_fragment_keys(jp_a, min_len) & _quote_fragment_keys(jp_b, min_len))


def _covered_by_class2(a: str, b: str, threshold: float) -> bool:
    """是否已被类 2 的 20 字门槛收走（保守估计：两侧都够长且相似度过线）。"""
    return (len(a) >= 20 and len(b) >= 20
            and difflib.SequenceMatcher(None, a, b).ratio() >= threshold)


def _covered_by_class4(a: str, b: str, gap: int, *, window: int, min_len: int,
                       max_len: int, affix: int, ratio: float) -> bool:
    """是否已被类 4 的贴边路径收走。"""
    if gap > window or not (min_len <= len(a) <= max_len and min_len <= len(b) <= max_len):
        return False
    prefix, suffix = _common_affix(a, b)
    return (max(prefix, suffix) >= affix
            and difflib.SequenceMatcher(None, a, b).ratio() >= ratio)


def pattern_echo_pairs(rows: list[dict], *, window: int = 6, min_span: int = 5,
                       min_share: float = 0.35, affix: int = 4, max_short: int = 24,
                       pair_threshold: float = 0.5, min_frag: int = 12,
                       short_window: int = 1, short_min: int = 6,
                       short_ratio: float = 0.5) -> list[dict]:
    """类 6：模式复述（类 2 长度断档与类 4 中缀两个结构性盲区的合并补充）。

    ## 补的是哪两个盲区

    - **类 4 中缀**：`short_parallel_pairs` 只比最长公共前后缀并要求 ≥4，共享片段
      落在中间时前后缀同为 0，整类漏掉。实例 S1_09-04 L391「あら。キスの方が良い？」
      ↔ L394「キスの方が良いッ!!」：归一 9/8 字、公共前后缀 0/0、中间共享
      `キスの方が良い` 7 字。
    - **类 2 长度断档**：`sim_pairs` 先按 `len(norm_jp(...)) >= 20` 过滤，短行整对
      不参与；类 4 的 `max_len` 默认 24 又把长行挡掉，于是「短句 + 长叙述」谁都不收。
      实例 S1_09-04 L292「……自分で言ってて哀しくないの？」（13 字）↔ L293
      「哀しくないもん！　と上条は…」（89 字）。

    两类同一形态（同一句话被复述/接话两次）合并在这一类里，按 `blind` 字段区分
    「类4 中间共享」与「类2 长度断档」，报告里分开列。

    ## 判据（两个盲区共用日文侧，中文侧分两档证据）

    日文侧：同文件、行距 ≤ `window`；至少一侧是短行（≤ `max_short`，两端都超长的
    行对交给类 2）；最长公共子串 ≥ `min_span` 且占较短行
    ≥ `min_share`；公共前后缀 < `affix`（贴边的属类 4 的 affix 路径，不重复报）；
    共享段两侧紧邻的日文若本身不同（职员表「監督・」「脚本・」形态）整对排除——长度
    断档形态要求两侧各有 ≥2 字上下文才做比较，单字句末助词（L292「哀しくない**の**？」
    ↔ L293「哀しくない**もん**！」里的 `の`）不足以判定平行模板；
    共享段要含实字且带**谓述成分**（去掉格助词/敬称后仍有平假名——纯专名串因此
    整批消失）；至少一侧是引号对话行或「と＋引述动词」的引述句。

    中文侧按证据分两档：

    - `单处实词替换`：两侧中文整行对齐，共享段映射区间内**恰好一处**实词替换
      （≤4 字、含汉字、长度差 ≤1）；虚词级（的了吗呢）不计。长行比短行多出的叙述
      只算框架，不参与比较。
    - `长行开头复述` / `引述回响`：仅用于长度断档形态。这类行对整行对齐会被长行
      多出的叙述主导，改看两侧中文在共享段处的对应片段：须有共同的 2 字实词片段，
      且长行以该谓述开头，或该谓述后紧跟「と＋引述动词」（接话/反驳）。

    已被类 1／类 2／类 4 覆盖的行对不再重复报。

    只报候选、不判定、不写盘。同义改写、语气差异、复述框架都可能落在候选里，
    构成呼应与否须逐条回日文原文核对。
    """
    by_file: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_file[row["file"]].append(row)
    out: list[dict] = []
    for items in by_file.values():
        ordered = sorted(items, key=lambda row: int(row["line"]))
        norms = [norm_jp(row["jp"]) for row in ordered]
        cn_norms = [norm_cn(row["cn"]) for row in ordered]
        indexes = [_gram_positions(text) for text in norms]
        for i, left in enumerate(ordered):
            a = norms[i]
            if len(a) < min_span or LONG_VOWEL.search(left["jp"]) or _is_onomatopoeia(a):
                continue
            cn_a_norm = cn_norms[i]
            for j in range(i + 1, min(i + 1 + window, len(ordered))):
                right = ordered[j]
                gap = int(right["line"]) - int(left["line"])
                if gap > window:
                    break
                b = norms[j]
                if len(b) < min_span or LONG_VOWEL.search(right["jp"]) or _is_onomatopoeia(b):
                    continue
                if min(len(a), len(b)) > max_short:
                    # 两端都超过短句上限：不属本类的两个盲区（长行对交给类 2）。
                    continue
                cn_b_norm = cn_norms[j]
                if cn_a_norm == cn_b_norm:
                    continue
                length, i_a, i_b = _longest_common_span(a, b, indexes[j])
                if length < min_span:
                    continue
                short_len = min(len(a), len(b))
                share = length / short_len
                if share < min_share:
                    continue
                prefix, suffix = _common_affix(a, b)
                if max(prefix, suffix) >= affix:
                    continue  # 贴边形态归类 4 的 affix 路径，本类不重复报
                if _boundary_parallel(a, b, i_a, i_b, length,
                                      min_context=1 if max(len(a), len(b)) <= max_short else 2):
                    continue
                span = a[i_a:i_a + length]
                if not _span_has_content(span) or not _has_predicate(span):
                    continue
                if not (DIALOGUE.search(left["jp"]) or DIALOGUE.search(right["jp"])
                        or QUOTATIVE.search(left["jp"]) or QUOTATIVE.search(right["jp"])):
                    continue
                if _covered_by_class2(a, b, pair_threshold):
                    continue
                if _covered_by_class4(a, b, gap, window=short_window, min_len=short_min,
                                      max_len=max_short, affix=affix, ratio=short_ratio):
                    continue
                if _covered_by_class1(left["jp"], right["jp"], min_frag):
                    continue
                cn_span_a = _mapped_cn(cn_a_norm, len(a), i_a, length)
                cn_span_b = _mapped_cn(cn_b_norm, len(b), i_b, length)
                diff_a = diff_b = ""
                evidence = ""
                x, y, swap_kind = _single_content_swap(
                    left["cn"], right["cn"], i_a, i_b, length, len(a), len(b))
                if swap_kind == "实词替换":
                    evidence, diff_a, diff_b = "单处实词替换", x, y
                elif max(len(a), len(b)) > max_short:
                    # 长度断档：长行多出的叙述主导整行对齐，改看共享段两侧的中文片段。
                    long_is_right = len(b) > len(a)
                    long_norm = b if long_is_right else a
                    long_start = i_b if long_is_right else i_a
                    at_head = long_start == 0
                    quoted = bool(QUOTATIVE.search(
                        long_norm[long_start + length:long_start + length + 14]))
                    if (at_head or quoted) and (
                            _content_bigrams(cn_span_a) & _content_bigrams(cn_span_b)):
                        evidence = "长行开头复述" if at_head else "引述回响"
                if not evidence:
                    continue
                out.append({
                    "left": left, "right": right,
                    "span": span, "span_len": length, "span_share": share,
                    "prefix": prefix, "suffix": suffix,
                    "relation": ("整行同形" if a == b
                                 else "包含" if length >= short_len else "中缀"),
                    "blind": ("类4 中间共享" if max(len(a), len(b)) <= max_short
                              else "类2 长度断档"),
                    "evidence": evidence,
                    "diff_a": diff_a, "diff_b": diff_b,
                    "cn_a_span": cn_span_a, "cn_b_span": cn_span_b,
                    "ratio": difflib.SequenceMatcher(None, a, b).ratio(),
                })
    blind_order = {"类4 中间共享": 0, "类2 长度断档": 1}
    evidence_order = {"单处实词替换": 0, "长行开头复述": 1, "引述回响": 2}
    out.sort(key=lambda item: (
        blind_order.get(item["blind"], 9), evidence_order.get(item["evidence"], 9),
        -item["span_len"], -item["span_share"],
        int(item["left"]["line"]), int(item["right"]["line"])))
    return out


def _split_jp_clauses(jp: str) -> list[tuple[str, bool, int]]:
    """把一行日文按引号与句末标点切为子句列表：[(归一串, 是否在引号内, 在整行归一串的起点)]。"""
    raw_parts: list[tuple[str, bool]] = []
    cur: list[str] = []
    in_quote = 0
    for ch in jp:
        if ch in "「『":
            if cur:
                raw_parts.append(("".join(cur), in_quote > 0))
                cur = []
            in_quote += 1
        elif ch in "」』":
            if cur:
                raw_parts.append(("".join(cur), True))
                cur = []
            in_quote = max(0, in_quote - 1)
        elif ch in "。！？!?":
            cur.append(ch)
            raw_parts.append(("".join(cur), in_quote > 0))
            cur = []
        else:
            cur.append(ch)
    if cur:
        raw_parts.append(("".join(cur), in_quote > 0))

    clauses: list[tuple[str, bool, int]] = []
    offset = 0
    for raw, quoted in raw_parts:
        seg = norm_jp(raw)
        if len(seg) >= 6 and not _is_onomatopoeia(seg):
            clauses.append((seg, quoted, offset))
        offset += len(seg)
    return clauses


def _gap_extend(tail_a: str, tail_b: str, *, max_gap: int,
                min_ext: int = 3) -> tuple[int, int, int]:
    """在共享片段单侧跳过至多 `max_gap` 个纯假名字符后继续做最长公共前缀扩展。

    要求跳过的缝隙字符完全不含汉字与片假名，只吸收助词交替或轻微活用差
    （如 `ヤキが回った` ↔ `ヤキでも回った` 的 `[が/でも]`），避免把不同名词
    （「右手」↔「左手」）误拼成同一呼应。返回 `(续接长度, A 缝宽, B 缝宽)`。
    """
    best = (0, 0, 0)
    best_gap = max_gap * 2 + 1
    for da in range(max_gap + 1):
        for db in range(max_gap + 1):
            if da == 0 and db == 0:
                continue
            gap = tail_a[:da] + tail_b[:db]
            if HAN_TEXT.search(gap) or KATAKANA.search(gap):
                continue
            ext = 0
            for ch_a, ch_b in zip(tail_a[da:], tail_b[db:]):
                if ch_a != ch_b:
                    break
                ext += 1
            if ext >= min_ext and (ext > best[0] or (ext == best[0] and da + db < best_gap)):
                best = (ext, da, db)
                best_gap = da + db
    return best


def _clause_display(sa: str, sb: str, ia: int, ib: int, length: int,
                    best_l: tuple[int, int, int],
                    best_r: tuple[int, int, int]) -> tuple[str, str, bool]:
    """合成供判定的去缝连续串 `combined` 与报告展示串 `display`（标记 `[gap_a/gap_b]`）。"""
    l_ext, lda, ldb = best_l
    r_ext, rda, rdb = best_r
    core_l = sa[ia - lda - l_ext:ia - lda] if l_ext else ""
    core_m = sa[ia:ia + length]
    core_r = sa[ia + length + rda:ia + length + rda + r_ext] if r_ext else ""
    combined = core_l + core_m + core_r

    parts: list[str] = []
    if l_ext:
        gap_a = sa[ia - lda:ia] or "∅"
        gap_b = sb[ib - ldb:ib] or "∅"
        parts.append(f"{core_l}[{gap_a}/{gap_b}]")
    parts.append(core_m)
    if r_ext:
        gap_a = sa[ia + length:ia + length + rda] or "∅"
        gap_b = sb[ib + length:ib + length + rdb] or "∅"
        parts.append(f"[{gap_a}/{gap_b}]{core_r}")
    return combined, "".join(parts), bool(l_ext or r_ext)


def _cn_clauses_consistent(row_a: dict, row_b: dict, cn_a_win: str, cn_b_win: str) -> bool:
    """判定两侧中文在该子句处是否已形成显著对应（对应则不再作为断裂候选报出）。"""
    def non_func(text: str) -> str:
        return "".join(ch for ch in text if ch not in CN_FUNCTION_CHARS)

    def pair_overlaps(text_a: str, text_b: str, *, use_bigrams: bool) -> bool:
        if len(text_a) >= 4 and len(text_b) >= 4:
            if _longest_common_span(text_a, text_b)[0] >= 4:
                return True
        real_a, real_b = non_func(text_a), non_func(text_b)
        if len(real_a) >= 3 and len(real_b) >= 3:
            if _longest_common_span(real_a, real_b)[0] >= 3:
                return True
            if use_bigrams and len(_content_bigrams(real_a) & _content_bigrams(real_b)) >= 3:
                return True
        return False

    if pair_overlaps(norm_cn(cn_a_win), norm_cn(cn_b_win), use_bigrams=False):
        return True
    sents_a = [norm_cn(s) for s in CLAUSE_SPLIT_CN.split(row_a["cn"])]
    sents_b = [norm_cn(s) for s in CLAUSE_SPLIT_CN.split(row_b["cn"])]
    sents_a = [s for s in sents_a if len(s) >= 3]
    sents_b = [s for s in sents_b if len(s) >= 3]
    return any(pair_overlaps(sa, sb, use_bigrams=True) for sa in sents_a for sb in sents_b)


def clause_echo_pairs(rows: list[dict], *, min_span: int = 10, min_share: float = 0.45,
                      max_gap: int = 2, max_bucket: int = 30, min_frag: int = 12,
                      pair_threshold: float = 0.5, short_window: int = 1,
                      short_min: int = 6, max_short: int = 24, short_affix: int = 4,
                      short_ratio: float = 0.5,
                      excluded_pairs: set[tuple[tuple[str, int], tuple[str, int]]] | None = None
                      ) -> list[dict]:
    """类 7：子句跨缝（长对话内嵌子句、跨距离复现与助词微差，补前六类盲区）。

    类 1／类 2 按整句引号或整行匹配，类 4／类 6 只扫临近短行；像多句长对话中嵌套的一句
    （如 S1_13-01 L413 `お前みたいな平和ボケしてヤキでも回ったにわか仕込みじゃ…` ↔
    L501 `多分、平和ボケしてヤキが回ったんだろ`）既跨了引号内部句界，又带 `[でも/が]` 助词
    切换且行距较远，前六类均收不到。

    判据：
    1. 将日文按 `「」『』。！？!?` 切成子句，建 5-gram 倒排（跳过频次超 `max_bucket` 的常见词段）；
    2. 对候选子句对求最长公共子串，并向左右各做至多 `max_gap`（默认 2）字**纯假名**缝隙桥接；
    3. 要求至少一侧位于对话引号内、总共享字数 ≥ `min_span`（默认 10）且占较短子句 ≥ `min_share`
       （默认 0.45）、含汉字且带谓述成分（实字总长 ≥ 2）；
    4. 排除已被类 1／类 2／类 4（及可选 `excluded_pairs`）覆盖的整行对，再对照中文映射窗与分句，
       已成立逐词对应的过滤掉，只报出译法不一致的候选供逐条回原文判定。
    """
    segs: list[tuple[int, str, bool, int, int]] = []
    full_norms = [norm_jp(row["jp"]) for row in rows]
    cn_norms = [norm_cn(row["cn"]) for row in rows]
    for r_idx, row in enumerate(rows):
        if LONG_VOWEL.search(row["jp"]):
            continue
        full_len = max(1, len(full_norms[r_idx]))
        for seg, in_quote, offset in _split_jp_clauses(row["jp"]):
            segs.append((r_idx, seg, in_quote, offset, full_len))

    inv: dict[str, list[int]] = defaultdict(list)
    seg_gram_cache: dict[int, dict[str, list[int]]] = {}
    for s_idx, (_, seg, _, _, _) in enumerate(segs):
        for pos in range(len(seg) - PATTERN_GRAM + 1):
            inv[seg[pos:pos + PATTERN_GRAM]].append(s_idx)

    cand_pairs: set[tuple[int, int]] = set()
    for bucket in inv.values():
        s_ids = sorted(set(bucket))
        if not 2 <= len(s_ids) <= max_bucket:
            continue
        for i, si in enumerate(s_ids):
            for sj in s_ids[i + 1:]:
                cand_pairs.add((si, sj))

    best_by_pair: dict[tuple[int, int], dict] = {}
    for si, sj in sorted(cand_pairs):
        ra, sa, qa, off_a, flen_a = segs[si]
        rb, sb, qb, off_b, flen_b = segs[sj]
        if ra == rb or not (qa or qb):
            continue
        row_a, row_b = rows[ra], rows[rb]
        if cn_norms[ra] == cn_norms[rb]:
            continue
        row_pair = tuple(sorted(((row_a["file"], int(row_a["line"])),
                                 (row_b["file"], int(row_b["line"])))))
        if excluded_pairs and row_pair in excluded_pairs:
            continue
        idx_b = seg_gram_cache.get(sj)
        if idx_b is None:
            idx_b = _gram_positions(sb)
            seg_gram_cache[sj] = idx_b
        length, ia, ib = _longest_common_span(sa, sb, idx_b)
        if length < PATTERN_GRAM:
            continue
        best_r = _gap_extend(sa[ia + length:], sb[ib + length:], max_gap=max_gap)
        best_l = _gap_extend(sa[:ia][::-1], sb[:ib][::-1], max_gap=max_gap)
        total = best_l[0] + length + best_r[0]
        if total < min_span:
            continue
        share = total / min(len(sa), len(sb))
        if share < min_share:
            continue
        combined, display, gapped = _clause_display(sa, sb, ia, ib, length, best_l, best_r)
        if not HAN_TEXT.search(combined) or not _has_predicate(combined):
            continue
        if len(HAN_TEXT.findall(combined)) + len(KATAKANA.findall(combined)) < 2:
            continue
        if _covered_by_class1(row_a["jp"], row_b["jp"], min_frag):
            continue
        if _covered_by_class2(full_norms[ra], full_norms[rb], pair_threshold):
            continue
        line_gap = (abs(int(row_a["line"]) - int(row_b["line"]))
                    if row_a["file"] == row_b["file"] else short_window + 1)
        if line_gap <= short_window and _covered_by_class4(
            full_norms[ra], full_norms[rb], line_gap,
            window=short_window, min_len=short_min, max_len=max_short,
            affix=short_affix, ratio=short_ratio,
        ):
            continue
        span_a_start = off_a + (ia - best_l[1] - best_l[0] if best_l[0] else ia)
        span_b_start = off_b + (ib - best_l[2] - best_l[0] if best_l[0] else ib)
        span_a_len = total + best_l[1] + best_r[1]
        span_b_len = total + best_l[2] + best_r[2]
        cn_w_a = _mapped_cn(cn_norms[ra], flen_a, span_a_start, span_a_len, pad=4)
        cn_w_b = _mapped_cn(cn_norms[rb], flen_b, span_b_start, span_b_len, pad=4)
        if _cn_clauses_consistent(row_a, row_b, cn_w_a, cn_w_b):
            continue
        key = (min(ra, rb), max(ra, rb))
        prev = best_by_pair.get(key)
        if prev is not None and (total, share) <= (prev["span_len"], prev["span_share"]):
            continue
        best_by_pair[key] = {
            "left": row_a, "right": row_b,
            "span": combined, "display": display,
            "span_len": total, "span_share": share,
            "gapped": gapped, "both_dialogue": bool(qa and qb),
            "cn_a_span": cn_w_a, "cn_b_span": cn_w_b,
        }

    out = list(best_by_pair.values())
    out.sort(key=lambda item: (
        -int(item["both_dialogue"]), -int(item["gapped"]),
        -item["span_len"], -item["span_share"],
        item["left"]["file"], int(item["left"]["line"]),
        item["right"]["file"], int(item["right"]["line"]),
    ))
    return out


def _compact(text: str) -> str:
    """去掉注音剥除留下的空白；位置比较按连续文本。"""
    return WS_COMPACT_RE.sub("", text)


def _han_grams(text: str, lo: int, hi: int) -> set[tuple[str, int]]:
    """取 [lo, hi) 内所有 2–6 字纯汉字片段及其起始位置。"""
    hi_limit = min(hi, len(text))
    if lo >= hi_limit:
        return set()
    start_bound = max(0, lo)
    end_bound = min(len(text), hi_limit + 5)
    out: set[tuple[str, int]] = set()
    for match in HAN_RUN_RE.finditer(text, start_bound, end_bound):
        run_start, run_end = match.span()
        for start in range(run_start, min(hi_limit, run_end - 1)):
            max_len = min(6, run_end - start)
            for length in range(2, max_len + 1):
                out.add((text[start:start + length], start))
    return out


def _term_context(text: str, gram: str, width: int = 10) -> str:
    """候选词在首个命中行里的上下文（候选词两侧各取 width 字）。"""
    idx = text.find(gram)
    if idx < 0:
        return gram
    return (text[max(0, idx - width):idx] + "【" + gram + "】"
            + text[idx + len(gram):idx + len(gram) + width])


# 术语多译：日文术语取「片假名连写 ≥4」或「汉字连写 ≥3」。两字汉字词（`自分`、
# `世界`）歧义大、与场景词共现多，不收。类 1 的片段索引要求同一日文片段重复
# 出现；术语嵌在各不相同的长句中时收不到（S1_03 的 `筋ジストロフィー` 被译成
# 「肌肉萎缩症」／「肌营养不良症」即此型）。
JP_TERM_RE = re.compile(r"[\u30a1-\u30fa\u30fc]{4,}|[\u4e00-\u9fff]{3,}")
CN_TERM_STOP = frozenset({
    "自己", "什么", "这样", "那样", "时候", "已经", "还是", "就是", "只是", "不过",
    "因为", "所以", "但是", "然后", "这个", "那个", "以及", "对于", "关于", "其中",
    "之后", "之前", "现在", "出来", "起来", "下来", "上去", "一样", "一定", "可能",
    "无法", "没有", "不是", "这种", "那种", "如此", "而且", "或者", "如果",
})
# 首尾虚词：`着一`／`她的` 这类片段不是词。
CN_TERM_EDGE = frozenset(
    "的了着过是在有和与跟对从向往就都也才又还更最很挺太真吗呢吧啊哦呀嘛么"
    "这那哪什怎因所但然而或如若虽即被把让给向从到于为以及并且却"
)
# 词内虚词：`衣与夏季用薄` 这类跨词片段不是术语。
CN_TERM_INNER = frozenset(
    "的了着过是在有和与跟对从向往就都也才又还更最很挺太真吗呢吧啊哦呀嘛么"
)


def term_groups(rows: list[dict], *, min_lines: int = 3, max_lines: int = 60,
                lift_min: float = 8.0, window: float = 0.35,
                union_min: float = 1.0, max_drift: float = 0.12) -> list[dict]:
    """类 5：术语多译（同一日文术语在作品内被译成多种中文写法）。

    类 1 要求「同一日文片段」重复出现（引号内或整行）；术语嵌在各不相同的长句里
    时永远不成片段。本类按日文侧术语（片假名连写 ≥4 字或汉字连写 ≥3 字）聚合同一
    术语的出现行，再看中文侧是否有两种几乎互斥、合起来覆盖全部出现行的写法：

    - 术语出现 `min_lines`–`max_lines` 行；
    - 中文候选词为 2–6 字纯汉字片段，每种写法至少出现 2 行（不另设占比下限，避免
      21–60 行术语里的 2 行少数异译被滤掉），起点落在术语按比例映射的位置附近
      （`window` 为行宽比例）；候选词相对全卷的提升倍数 ≥ `lift_min`，且与术语
      的平均位置偏差 ≤ `max_drift`；
    - 两种写法在同一行几乎不共现（重叠 < 10%），合起来覆盖术语出现行的
      `union_min`（默认全部），主要写法覆盖 ≥50%。

    只报候选、不判定、不写盘。本类对同句修饰语、相邻名词截断和「同一句里多个
    日文词共享一段中文」较敏感，候选量通常高于类 1，必须逐组回原文判定；同一对
    中文写法被多个日文词命中时只保留位置偏差最小的归属。
    """
    total = len(rows)
    if total == 0:
        return []
    comp_cn = [_compact(row["cn"]) for row in rows]
    comp_jp = [_compact(row["jp"]) for row in rows]
    # 全卷中文词的出现行数：用于计算提升倍数，压掉场景词/人名。
    global_counts: Counter[str] = Counter()
    for cn in comp_cn:
        seen: set[str] = set()
        for match in HAN_RUN_RE.finditer(cn):
            run_start, run_end = match.span()
            for start in range(run_start, run_end - 1):
                max_len = min(6, run_end - start)
                for length in range(2, max_len + 1):
                    seen.add(cn[start:start + length])
        global_counts.update(seen)

    term_lines: dict[str, list[int]] = defaultdict(list)
    for idx, jp in enumerate(comp_jp):
        for term in set(JP_TERM_RE.findall(jp)):
            if 3 <= len(term) <= 12:
                term_lines[term].append(idx)

    groups: list[dict] = []
    for term in sorted(term_lines):
        idxs = term_lines[term]
        n = len(idxs)
        if not (min_lines <= n <= max_lines):
            continue
        term_len = len(term)
        # 片段 -> {行号: (中文相对位置, 日文相对位置)}；同一行取离术语最近的一次。
        spots: dict[str, dict[int, tuple[float, float]]] = defaultdict(dict)
        for idx in idxs:
            jp = comp_jp[idx]
            cn = comp_cn[idx]
            if len(cn) < 2:
                continue
            pos = jp.find(term)
            while pos >= 0:
                p_jp = (pos + term_len / 2) / max(1, len(jp))
                center = int(p_jp * len(cn))
                width = max(6, int(window * len(cn)))
                lo, hi = max(0, center - width), min(len(cn), center + width)
                for gram, start in sorted(_han_grams(cn, lo, hi)):
                    if (gram in CN_TERM_STOP or gram[0] in CN_TERM_EDGE
                            or gram[-1] in CN_TERM_EDGE
                            or any(c in CN_TERM_INNER for c in gram)):
                        continue
                    p_cn = (start + len(gram) / 2) / max(1, len(cn))
                    current = spots[gram].get(idx)
                    if current is None or abs(p_cn - p_jp) < abs(current[0] - current[1]):
                        spots[gram][idx] = (p_cn, p_jp)
                pos = jp.find(term, pos + term_len)

        candidates: list[dict] = []
        for gram, by_line in sorted(spots.items()):
            lines = set(by_line)
            if len(lines) < 2:
                continue
            coverage = len(lines) / n
            lift = coverage / max(1e-9, global_counts[gram] / total)
            if lift < lift_min:
                continue
            drift = sum(abs(a - b) for a, b in by_line.values()) / len(by_line)
            if drift > max_drift:
                continue
            candidates.append({
                "cn": gram, "lines": lines, "cover": coverage,
                "lift": lift, "drift": drift,
            })
        candidates.sort(key=lambda cand: (cand["cn"], -cand["cover"],
                                          tuple(sorted(cand["lines"]))))
        # 短片段被更长的同类片段覆盖时优先保留长形（`肌肉` 之于 `肌肉萎缩症`）。
        kept = [
            cand for cand in candidates
            if not any(
                cand["cn"] in other["cn"]
                and len(cand["lines"] & other["lines"]) / max(1, len(cand["lines"])) >= 0.6
                for other in candidates
                if len(other["cn"]) > len(cand["cn"])
            )
        ]
        # 成对找「互补的两个译法」：同一个词不会在同一行同时用两种写法，真实异译
        # 必须几乎不相交、又合起来覆盖全部出现行。只挑覆盖最广的词会误伤全行都
        # 出现的场景词，故直接搜最佳配对。
        best: tuple[tuple[float, int, float, str, str], dict, dict] | None = None
        for i in range(len(kept)):
            for j in range(i + 1, len(kept)):
                left, right = kept[i], kept[j]
                smaller = min(len(left["lines"]), len(right["lines"]))
                if smaller == 0:
                    continue
                if len(left["lines"] & right["lines"]) / smaller >= 0.1:
                    continue
                union = left["lines"] | right["lines"]
                if len(union) / n < union_min - 1e-9:
                    continue
                if max(left["cover"], right["cover"]) < 0.5:
                    continue
                score = (min(left["lift"], right["lift"]), len(union),
                         -abs(left["cover"] - right["cover"]),
                         left["cn"], right["cn"])
                if best is None or score > best[0]:
                    best = (score, left, right)
        if best is None:
            continue
        picked = sorted([best[1], best[2]],
                        key=lambda item: (-len(item["lines"]), item["cn"]))
        groups.append({
            "term": term,
            "lines": idxs,
            "variants": [
                {
                    **item,
                    "rows": [rows[i] for i in sorted(item["lines"])],
                    "context": _term_context(
                        comp_cn[sorted(item["lines"])[0]], item["cn"]),
                }
                for item in picked
            ],
        })
    # 同一对中文写法可能被同一句里的多个日文词各自命中（如一句服装描写里的
    # ブラウス／サマーセーター／プリーツスカート）。按译法对去重，保留位置偏差
    # 最小的归属，避免同一处改写被报成三组。
    best_by_pair: dict[tuple[str, ...], tuple[float, str, dict]] = {}
    groups.sort(key=lambda group: (
        group["term"], tuple(sorted(v["cn"] for v in group["variants"])),
        max(v["drift"] for v in group["variants"])))
    for group in groups:
        key = tuple(sorted(v["cn"] for v in group["variants"]))
        drift = max(v["drift"] for v in group["variants"])
        rank = (drift, group["term"])
        if key not in best_by_pair or rank < best_by_pair[key][:2]:
            best_by_pair[key] = (drift, group["term"], group)
    groups = [group for _, _, group in best_by_pair.values()]
    # 若某组两个候选都只是另一组候选的子串（如 `原因不明` 窗口里截到的
    # 「缩症／养不良症」之于「肌肉萎缩症／肌营养不良症」），保留更完整的一组。
    groups.sort(key=lambda group: (
        -len(group["lines"]),
        -max(len(v["cn"]) for v in group["variants"]),
        group["term"], tuple(sorted(v["cn"] for v in group["variants"]))))
    pruned: list[dict] = []
    for group in groups:
        subsumed = any(
            all(any(v["cn"] in other_v["cn"] and v["cn"] != other_v["cn"]
                    for other_v in other["variants"])
                for v in group["variants"])
            for other in pruned
        )
        if not subsumed:
            pruned.append(group)
    out = pruned
    out.sort(key=lambda group: (
        -len(group["variants"]), -len(group["lines"]), group["term"],
        tuple(sorted(v["cn"] for v in group["variants"]))))
    return out


def quote_relation(quote: str, source_jp: str) -> str:
    """引文与其出处之间的日语侧关系（归一后比较，标点与叙述框架不计）。

    - exact：逐字相同（出处侧的叙述框架在归一化时被剥掉，不影响判定）
    - within：引文包含于出处正文（引述被压缩、或出处本身更长）
    - wraps：出处正文包含于引文（**引述升级**：引述比被引处更完整更逐字，
      此时被引处措辞必须就是引述的版本，否则引述指向一个并不存在的说法）
    - fuzzy：n-gram 高度重合但互不包含（措辞有出入的引述）
    """
    q, s = norm_jp(quote), norm_jp(source_jp)
    if not q or not s:
        return "fuzzy"
    if q == s:
        return "exact"
    if q in s:
        return "within"
    if s in q:
        return "wraps"
    return "fuzzy"


def inner_cn(text: str) -> str:
    """取中文行最内层引号包裹的引文（无引号则返回原行）。

    引述处的整行含叙述与说话人框架，不能与出处行整行比较——那会把
    「神裂说道」这类框架差异误判成引文差异。
    """
    for pattern in (r"『([^『』]{2,120})』", r"[「“\"]([^「」『』“”\"]{2,120})[」”\"]"):
        inner = re.findall(pattern, text)
        if inner:
            return max(inner, key=len)
    return text


def marker_quotes(jp: str, min_len: int) -> list[str]:
    """从含引述助词的行里提取被引述的片段（`ですって／だって／だと／とは／って／とか` 直接引述，或 `と`+引用动词）。

    日语引述不只用 `『…』`：「…って」「…とか」「…だって」本身即可引述，且改动引述
    措辞时更隐蔽。该形态全卷噪声较高，调用方须结合命中证据或近距约束过滤。
    """
    out: list[str] = []
    # 显式引述助词直接引述（长词置前避免 `だって` 切出残留 `だ`）
    for m in re.finditer(r"([^。！？\n]{3,60}?)(ですって|だって|だとォ?|とは|って|とか)", jp):
        raw_frag, particle = m.group(1), m.group(2)
        if particle == "って" and ECHO_PARTICLE_GUARD.search(norm_jp(raw_frag)):
            continue
        frag = raw_frag.strip("「」『』、。…—─ \u3000")
        if len(norm_jp(frag)) >= min_len:
            out.append(frag)
    # `と` + 引用动词（`と言った` 等），义项更确定
    for m in re.finditer(r"([^。！？\n]{4,60}?)と(言|告|思|繰り返|述|呼|聞)", jp):
        frag = m.group(1).strip("「」『』、。…—─ \u3000")
        if len(norm_jp(frag)) >= min_len:
            out.append(frag)
    return out


def cn_quotes_back(jp: str, cn: str) -> bool:
    """中文侧是否保留了「引述某处的说法」的标记。

    只要求「有引号」太宽（`「…」` 是台词常态，会淹没候选）；要求中文侧同时出现
    引号与**引述回指词**（说什么／刚刚说／说过／不记得／说什么来着…）才认。
    """
    if not CN_QUOTE_PAIR.search(cn):
        return False
    return any(w in cn for w in (
        "说什么", "说过", "不记得", "明明说", "什么来着", "什么话", "所谓",
        "刚刚说", "刚才说",
    ))


def _is_top_level_quote(jp_line: str) -> bool:
    """行首即为『…』的独立闪回/通信台词行（跨卷回指的高信噪比形态）。"""
    s = jp_line.strip()
    return s.startswith("『") and s.endswith("』")


def default_prior_works(work: str, all_works: list[str]) -> list[str]:
    """默认跨卷前序范围：S1/S2/S3 主线取全库早于当前作品的主线卷，其余系列取同系列前序卷。"""
    w = work.upper()
    m = re.match(r"^(S\d+)_", w)
    if not m:
        return []
    series = m.group(1)
    mainline = {"S1", "S2", "S3"}
    priors: list[str] = []
    for cand in sorted(all_works):
        cu = cand.upper()
        if cu >= w:
            continue
        cm = re.match(r"^(S\d+)_", cu)
        if not cm:
            continue
        cseries = cm.group(1)
        if (series in mainline and cseries in mainline) or cseries == series:
            priors.append(cand)
    return priors


def _index_quote_bodies(rows: list[dict]) -> tuple[list[dict], dict[str, set[int]]]:
    bodies = [r for r in rows if len(norm_jp(r["jp"])) >= 6]
    inverted: dict[str, set[int]] = defaultdict(set)
    for idx, row in enumerate(bodies):
        for k in grams(norm_jp(row["jp"]), 4):
            inverted[k].add(idx)
    return bodies, inverted


def _near_echo_cn_consistent(cn_src: str, cn_echo: str) -> bool:
    """近距局部引述在中文侧是否已有清晰对应，压掉「玩具？」↔「制造玩具」等一致项。

    不用仅 2 字非虚词交叉（否则「绝对不会……再次」与「再也不会了」会因共用「不会」被误滤），
    只接受：极短回应（2–3 字非虚词整段命中前文）、含 ≥2 实字的 3 字连续串，或 ≥3 字非虚词 LCS。
    """
    na, nb = norm_cn(cn_src), norm_cn(cn_echo)
    ra = "".join(c for c in na if c not in CN_FUNCTION_CHARS)
    rb = "".join(c for c in nb if c not in CN_FUNCTION_CHARS)
    if 2 <= len(rb) <= 3 and rb in ra:
        return True
    if len(na) >= 3 and len(nb) >= 3:
        for i in range(len(na) - 2):
            sub = na[i:i + 3]
            if sum(1 for c in sub if c not in CN_FUNCTION_CHARS) >= 2 and sub in nb:
                return True
    if len(ra) >= 3 and len(rb) >= 3:
        prev = [0] * (len(rb) + 1)
        for ca in ra:
            cur = [0] * (len(rb) + 1)
            for j, cb in enumerate(rb, 1):
                if ca == cb:
                    cur[j] = prev[j - 1] + 1
                    if cur[j] >= 3:
                        return True
            prev = cur
    return False


def _extract_near_echo_probes(row: dict) -> list[tuple[str, str, int, bool]]:
    """提取行内「近距局部引述」探针：[(原引文, 归一键, 向前行窗, 须严格真包含)]。"""
    probes: list[tuple[str, str, int, bool]] = []
    seen_keys: set[str] = set()
    for seg_raw in QUOTE_PAIR.findall(row["jp"]):
        for sub in re.split(r"[。！？!?]+", seg_raw):
            match = ECHO_SUFFIX_RE.match(sub.strip())
            if not match:
                continue
            prefix_raw, comma, particle = match.group(1), match.group(2), match.group(3)
            if particle == "って" and ECHO_PARTICLE_GUARD.search(norm_jp(prefix_raw)):
                continue
            quote = prefix_raw.strip("「」『』、。…—─ \u3000")
            key = norm_jp(quote)
            if (len(key) < 4 or key in seen_keys
                    or LONG_VOWEL.search(key) or _is_onomatopoeia(key)):
                continue
            has_content = bool(HAN_TEXT.search(key) or KATAKANA.search(key))
            if not has_content and not (comma and len(key) >= 4) and len(key) < 6:
                continue
            seen_keys.add(key)
            probes.append((quote, key, NEAR_ECHO_PARTICLE_WINDOW, False))
    if not probes and BARE_ECHO_Q_RE.match(row["jp"].strip()):
        quote = row["jp"].strip("「」『』、。！？?!…—─ \u3000")
        key = norm_jp(quote)
        if (4 <= len(key) <= 10
                and not LONG_VOWEL.search(row["jp"]) and not _is_onomatopoeia(key)
                and (HAN_TEXT.search(key) or KATAKANA.search(key)) and _has_predicate(key)):
            probes.append((quote, key, NEAR_ECHO_BARE_WINDOW, True))
    return probes


def quote_lookups(rows: list[dict], min_len: int, cover: float,
                  include_marker: bool = False, frag_min: int = 12,
                  prior_rows: list[dict] | None = None) -> list[dict]:
    """类 3：日文引语、带引述尾缀的回放及近距局部反问 -> 出处候选。

    每条候选带三项判定辅助：
    - `relation`：日语侧 exact／within／wraps／fuzzy（`wraps` 即「引述升级」，
      引述把简写补成了逐字句，被引处措辞必须与引述一致，否则引述指向一个
      并不存在的说法——最难自查的一类断裂）；
    - `cn_class`：中文侧引文与出处的差异性质（实词／语体／虚词／一致）；
    - `fragment`：fuzzy 配对里**逐字照抄**的那一段（≥ `frag_min` 字且含实字）。
      引述整体改写时覆盖率够不上 fuzzy 门槛，但这一段仍是必须对应的呼应点
      （回忆／转述常是「前半改口、后半照抄」）；空串表示不适用。
    """
    bodies, inverted = _index_quote_bodies(rows)
    prior_bodies, prior_inverted = _index_quote_bodies(prior_rows) if prior_rows else ([], {})
    out: list[dict] = []
    seen: set[tuple[str, str, int, str, str, int, str]] = set()
    seen_pairs: set[tuple[str, str, int, str, str, int]] = set()

    def _collect_matches(
        row: dict,
        quote: str,
        key: str,
        qgrams: list[str],
        cand_bodies: list[dict],
        cand_inverted: dict[str, set[int]],
        min_cover: float,
        cross_book: bool,
        reported: bool = False,
    ) -> list[dict]:
        score: dict[int, int] = defaultdict(int)
        for k in qgrams:
            for idx in cand_inverted.get(k, ()):
                score[idx] += 1
        found: list[dict] = []
        row_pos = (row.get("seq", ""), row["line"])
        has_hiragana = bool(HIRAGANA.search(key.replace("の", "")))
        for idx, shared in score.items():
            candidate = cand_bodies[idx]
            if candidate is row:
                continue
            if cross_book:
                if candidate.get("work", "") == row.get("work", ""):
                    continue
            elif (candidate.get("seq", ""), candidate["line"]) >= row_pos:
                # 出处必须在引述处之前：引述是「回指前文」，出处在后的配对多为误配
                # （实测 S5_03_02 的 6/7 误配、S5_04_01 的 27/31 否决多属此类）。
                continue
            share = shared / max(1, len(qgrams))
            if share < min_cover:
                continue
            # 出处行本身过短（如被省略号截断的术语 `（ニコラウスの……）`）不足以构成
            # 「被引述的说法」；实测 S3_03 的 11 条「升级」全属此类误判。
            if len(norm_jp(candidate["jp"])) < min_len:
                continue
            if reported:
                # 卷内整行由类 1 归组。引述尾缀只扩展到前文完整末句与前序卷原句。
                if norm_jp(candidate["jp"]) == key:
                    if not cross_book:
                        continue
                    relation, source_cn = "exact", candidate["cn"]
                elif norm_jp(_final_sentence(candidate["jp"])) == key:
                    relation, source_cn = "within", _final_sentence(candidate["cn"])
                    if not source_cn:
                        continue
                else:
                    continue
                quote_cn = row["cn"]
            else:
                relation = quote_relation(quote, candidate["jp"])
                quote_cn, source_cn = inner_cn(row["cn"]), inner_cn(candidate["cn"])
            fragment = ""
            # 仅 n-gram 相似而互不包含（fuzzy）的配对误配率高，要求更高覆盖率。
            # 但「引述整体改写、其中一段照抄原文」是回忆／转述的常态。
            if relation == "fuzzy" and share < 0.8:
                span_len, span_start, _ = _longest_common_span(key, norm_jp(candidate["jp"]))
                if span_len < frag_min:
                    continue
                fragment = key[span_start:span_start + span_len]
                if not _span_has_content(fragment) or _is_onomatopoeia(fragment):
                    continue
            ident = (
                row.get("work", ""), row["file"], row["line"],
                candidate.get("work", ""), candidate["file"], candidate["line"],
                key,
            )
            if ident in seen:
                continue
            seen.add(ident)
            seen_pairs.add((
                row.get("work", ""), row["file"], int(row["line"]),
                candidate.get("work", ""), candidate["file"], int(candidate["line"]),
            ))
            cn_class = classify_cn_differences([{"cn": quote_cn}, {"cn": source_cn}])
            # 跨卷仅报告中文存在差异的候选；卷内短引文 + 同形一致多为术语名复现。
            if (cross_book or reported) and cn_class == "并列":
                continue
            if not cross_book and relation == "exact" and len(key) < 12 and cn_class == "并列":
                continue
            # 引文不含平假名 = 纯专名或名词短语，不承载「引述某处说法」的呼应；
            # `の` 是名词短语的连体助词，去掉它后仍无平假名的也归入此类。
            if not has_hiragana:
                continue
            found.append({
                "cover": share,
                "row": candidate,
                "relation": relation,
                "cn_class": cn_class,
                "upgrade": False,
                "fragment": fragment,
                "cross_book": cross_book,
            })
        return found

    for row in bodies:
        pending: list[tuple[str, str]] = [
            (m.group(1), "引用符") for m in re.finditer(r"『([^『』]{6,80})』", row["jp"])
        ]
        if body := _reported_sentence(row["jp"]):
            pending.append((body, "引述尾缀"))
        if include_marker:
            pending += [(frag, "引述助词") for frag in marker_quotes(row["jp"], max(4, min_len - 4))]
        for quote, kind in pending:
            key = norm_jp(quote)
            if len(key) < min_len:
                continue
            qgrams = grams(key, 4)
            reported = kind == "引述尾缀"
            matches = _collect_matches(row, quote, key, qgrams, bodies, inverted, cover,
                                       cross_book=False, reported=reported)
            cross_quote = kind == "引用符" and _is_top_level_quote(row["jp"]) and len(key) >= max(min_len, 10)
            if prior_bodies and (reported or cross_quote):
                matches.extend(
                    _collect_matches(
                        row, quote, key, qgrams, prior_bodies, prior_inverted,
                        max(cover, 0.65), cross_book=True, reported=reported,
                    )
                )
            if not matches:
                # 引述助词类：日文侧找不到出处，但中文译文用引号保留了「这是引述」
                # 的标记——正是「改写式引述」的高风险点（被引处措辞与引述不同）。
                # 历史案例：S1_01 L290「还说什么『伤不了一根汗毛』」对 L288
                # 「连一道伤痕都留不下」，日文两侧措辞本就不同。
                if include_marker and kind == "引述助词" and cn_quotes_back(row["jp"], row["cn"]):
                    out.append({"src": row, "quote": quote, "kind": kind, "hits": []})
                continue
            # 引述助词类噪声高：至少要有逐字命中，或中文侧保留了引号形态
            if include_marker and kind == "引述助词" and not (
                any(m["relation"] == "exact" for m in matches)
                or cn_quotes_back(row["jp"], row["cn"])
            ):
                continue
            rel_order = {"exact": 0, "wraps": 1, "within": 2, "fuzzy": 3}
            matches.sort(key=lambda m: (rel_order.get(m["relation"], 3), -m["cover"]))
            for m in matches:
                m["upgrade"] = m["relation"] == "wraps"
            out.append({"src": row, "quote": quote, "kind": kind, "hits": matches[:2]})

    # 近距局部反问／接话引述：遍历全部行（含 4–5 字短行），在同文件邻近前文中检索逐字包含出处
    by_file: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_file[row["file"]].append(row)
    for items in by_file.values():
        ordered = sorted(items, key=lambda item: int(item["line"]))
        norms = [norm_jp(item["jp"]) for item in ordered]
        for idx, row in enumerate(ordered):
            row_line = int(row["line"])
            row_pos = (row.get("seq", ""), row_line)
            for quote, key, max_win, require_strict_super in _extract_near_echo_probes(row):
                for prev_idx in range(idx - 1, -1, -1):
                    cand = ordered[prev_idx]
                    cand_line = int(cand["line"])
                    if row_line - cand_line > max_win:
                        break
                    if (cand.get("seq", ""), cand_line) >= row_pos:
                        continue
                    cand_norm = norms[prev_idx]
                    if key not in cand_norm:
                        continue
                    if require_strict_super and cand_norm == key:
                        continue
                    pair_key = (
                        row.get("work", ""), row["file"], row_line,
                        cand.get("work", ""), cand["file"], cand_line,
                    )
                    ident = (*pair_key, key)
                    if pair_key in seen_pairs or ident in seen:
                        continue
                    if _near_echo_cn_consistent(cand["cn"], row["cn"]):
                        continue
                    seen.add(ident)
                    seen_pairs.add(pair_key)
                    cn_class = classify_cn_differences([
                        {"cn": inner_cn(row["cn"])},
                        {"cn": inner_cn(cand["cn"])},
                    ])
                    out.append({
                        "src": row,
                        "quote": quote,
                        "kind": "近距引述",
                        "hits": [{
                            "cover": 1.0,
                            "row": cand,
                            "relation": quote_relation(quote, cand["jp"]),
                            "cn_class": cn_class,
                            "upgrade": False,
                            "fragment": "",
                            "cross_book": False,
                        }],
                    })
                    break
    # 「引述升级」置顶；无出处的改写式引述（待人工定位）次之；其余按日语关系强度
    def rank(c: dict) -> tuple[int, int]:
        if not c["hits"]:
            return (1, 9)
        if any(m["upgrade"] for m in c["hits"]):
            return (0, 0)
        rel = min({"exact": 0, "wraps": 1, "within": 2, "fuzzy": 3}.get(m["relation"], 3)
                  for m in c["hits"])
        return (2, rel)

    out.sort(key=rank)
    return out


def echo_keys(row: dict) -> set[str]:
    """供改动复核和跨卷反查共用的日文整行、引文键。长台词允许全假名。"""
    jp = row["jp"]
    keys = {fragment_key(jp)}
    keys.update(fragment_key(m[1], quoted=True) for m in QUOTE_PAIR.finditer(jp) if m.span() != (0, len(jp)))
    return {k for k in keys
            if len(k) >= 4 and _has_predicate(k)
            and (len(k) >= 10 or (len(k) >= 8 and _span_has_content(k))
                 or len(HAN_TEXT.findall(k)) + len(KATAKANA.findall(k)) >= 2)
            and not LONG_VOWEL.search(k)}


def _echo_cn(row: dict, key: str, cn: str) -> str:
    """仅比较对应引语，避免将引号外的说话人或叙述改动算作回改。"""
    if key == fragment_key(row["jp"]):
        return norm_cn(cn)
    quotes = QUOTE_PAIR.findall(row["jp"])
    translations = CN_QUOTE_PAIR.findall(cn)
    if len(quotes) == len(translations):
        for jp_part, cn_part in zip(quotes, translations):
            if key == fragment_key(jp_part, quoted=True):
                return norm_cn(cn_part)
    return norm_cn(inner_cn(cn)) if len(quotes) == 1 else ""


def _echo_change_text(old: str, new: str) -> str:
    """长台词只展示改动附近的片段。"""
    prefix, _ = _common_affix(old, new)
    start = max(0, prefix - 8) if max(len(old), len(new)) > 32 else 0

    def clip(text: str) -> str:
        return ("…" if start else "") + text[start:start + 32] + ("…" if len(text) > start + 32 else "")

    return f"「{clip(old)}」→「{clip(new)}」"


def changed_echoes(
    rows: list[dict], before: dict[tuple[str, int], str],
) -> dict[tuple[str, int], list[str]]:
    """按可靠改动行反查旧译的一致关系。只返回涉事改动行，不判定哪种译法正确。

    rows 可含经日文键筛选的外卷行。精确复现双向匹配，局部引述按卷独立查找。
    """
    if not before:
        return {}
    current = {(r["seq"], r["line"]): r for r in rows}
    changed = {pos: echo_keys(current[pos]) for pos, old in before.items()
               if pos in current and norm_cn(old) != norm_cn(current[pos]["cn"])}
    if not changed:
        return {}
    wanted = {k for keys in changed.values() for k in keys if not _is_onomatopoeia(k)}
    index = defaultdict(list)
    books = defaultdict(list)
    for pos, row in current.items():
        books[pos[0].split("-", 1)[0]].append(row)
        keys = changed[pos] if pos in changed else echo_keys(row)
        for key in keys & wanted:
            index[key].append(pos)
    result = defaultdict(list)
    reported = set()

    def note(pos, peers, reason, old, new, count):
        # 每个改动行只展开少量对照位置，避免高频复现组生成所有两两组合。
        refs = [p for p in peers if p != pos][:3]
        if all((pos, p) in reported for p in refs):
            return
        reported.update((pos, p) for p in refs)
        locations = "、".join(f"{seq}:{line}" for seq, line in refs)
        if count > len(refs):
            locations += f"等 {count} 处"
        result[pos].append(f"{reason}，关联 {locations}，{_echo_change_text(old, new)}")

    for key in sorted(index):
        members = index[key]
        if len(members) < 2 or (len(key) < 8 and len(members) > 6):
            continue
        # 原有异译互不作证。只比较此前确实共用某个译法的各处。
        groups = defaultdict(dict)
        for pos in members:
            row = current[pos]
            old = _echo_cn(row, key, before.get(pos, row["cn"]))
            if len(old) >= 3 and sum(c not in CN_FUNCTION_CHARS for c in old) >= 2:
                groups[old][pos] = _echo_cn(row, key, row["cn"]) if pos in before else old
        for old, group in groups.items():
            if len(group) < 2:
                continue
            # 分歧时优先展示不同译法，避免列出的几处恰好都已改成同一版。
            variants, volumes = {}, {}
            for pos, new in group.items():
                variants.setdefault(new, pos)
                volumes.setdefault(pos[0].split("-", 1)[0], pos)
            examples = list(dict.fromkeys([*variants.values(), *volumes.values(), *group]))[:4]
            for pos, new in group.items():
                if pos in changed and new != old:
                    reason = "同句原先同译，本次出现分歧" if len(variants) > 1 else "同句旧译在多处一起改写"
                    note(pos, examples, reason, old, new, len(group) - 1)

    # 引文可能只摘取原句的一部分。每卷只建一次引述索引，反查任一端的改动。
    for work in sorted({seq.split("-", 1)[0] for seq, _ in changed}):
        for quote in quote_lookups(books[work], min_len=8, cover=0.5):
            src = quote["src"]
            left = (src["seq"], src["line"])
            for hit in quote["hits"]:
                other = hit["row"]
                right = (other["seq"], other["line"])
                if left not in changed and right not in changed:
                    continue
                # 尾缀引述只比较回放和原话的最后一句，前句可能另有书名或内层引号。
                def wording(pos: tuple[str, int], cn: str) -> str:
                    if quote["kind"] == "引述尾缀":
                        return norm_cn(_final_sentence(cn) if pos == right else cn)
                    return norm_cn(inner_cn(cn))

                a, b = (wording(p, before.get(p, current[p]["cn"])) for p in (left, right))
                size, start, _ = _longest_common_span(a, b)
                if size < 5 or size * 2 < min(len(a), len(b)):
                    continue
                anchor = a[start:start + size]
                for pos, peer, old in ((left, right, a), (right, left, b)):
                    if pos in changed:
                        new = wording(pos, current[pos]["cn"])
                        if anchor not in new:
                            note(pos, [peer], "引述原有共同措辞消失", old, new, 1)
    return dict(result)


def registered_echoes(rulings: Path, notes: list[str]) -> list[tuple[dict, str]]:
    """按裁定表的人工登记反查短问答等非同句关系。不推断行号偏移。"""
    if not rulings.is_file():
        notes.append("未加载裁定表，登记呼应未核验")
        return []
    groups = []
    active = False
    for number, line in enumerate(rulings.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.startswith("#"):
            active = line.startswith("### 7.1 ")
        if not active or not line.startswith("|"):
            continue
        cells = [s.strip() for s in line.strip("|").split("|")]
        if cells[0] == "关联位置与日文定位词" or cells[0].startswith("---"):
            continue
        ends = {}
        for token in cells[0].split("、"):
            m = re.fullmatch(r"`([^: ]+):([1-9]\d*) ([^`]+)`", token.strip())
            if m:
                ends[(m[1], int(m[2]))] = WS_COMPACT_RE.sub("", m[3])
        if len(ends) < 2 or len(ends) != len(cells[0].split("、")) or len(cells) != 2 or not cells[1]:
            notes.append(f"裁定表 L{number} 呼应登记无法解析，未核验")
            continue
        groups.append((ends, f"裁定表 §7.1 L{number}　{cells[1]}"))
    return groups


def review_baseline(rows: list[dict], rulings: Path, jp_root: Path | None = None) -> str:
    """按本卷实际用例提示校对前需要留意的裁定和同译复现，不计入 E 候选。"""
    from audit_risk import load_ruling_anchor_rules, matching_rulings
    from speech_occurrences import compact, locate, verified_positions, without_registered_rule

    rules = load_ruling_anchor_rules(str(rulings))
    lines = ["## 校对前对照", "", "以下为旧译用例，角色、义项及呼应关系须结合原文确认。", ""]
    if not rules:
        lines.append("裁定表未加载，裁定用例未核验。")
    works = {r["work"] for r in rows}
    notes = []
    positions = verified_positions(rulings.parent, jp_root, works, notes) if jp_root else {}
    scoped_rules = {w: without_registered_rule(rules, scopes) for w, scopes in positions.items()}
    if notes or positions:
        lines.extend(["", "### 逐词口癖位置", ""])
        lines.extend(f"- 未核验　{note}" for note in notes)
        by_pos = {(r["seq"], r["line"]): r for r in rows}
        unpaired = Counter()
        checked = gaps = 0
        for scopes in positions.values():
            entries = (item for groups in scopes.values() for item in groups.items())
            for (seq, n), group in sorted(entries, key=lambda item: item[0]):
                row = by_pos.get((seq, n))
                if not row or compact(row["jp"]) != group[0].jp:
                    unpaired[seq, group[0].anchor] += len(group)
                    continue
                checked += len(group)
                matched = locate(row["cn"], group)
                for o in group:
                    if o not in matched:
                        gaps += 1
                        lines.append(f"- {seq}:{n}　{o.label()}　现译未识别到对应口癖，请复核。")
        for (seq, anchor), count in sorted(unpaired.items()):
            lines.append(f"- {seq}「{anchor}」共 {count} 枚未配对，当前译文未核验。")
        lines.extend([f"已配对 {checked} 枚，疑似缺口 {gaps} 枚，未核验 {sum(unpaired.values())} 枚。", ""])
    for ends, description in registered_echoes(rulings, lines):
        if any(seq.split("-", 1)[0] in works for seq, _ in ends):
            lines.append("- " + "、".join(f"{s}:{n}" for s, n in ends) + "　" + description)
    anchors, groups = defaultdict(list), defaultdict(list)
    for row in rows:
        pos = f"{row['seq']}:{row['line']}"
        cn = WS_COMPACT_RE.sub("", row["cn"])
        jp = WS_COMPACT_RE.sub("", row["jp"])
        active = scoped_rules.get(row["work"], rules)
        for rule, _, before, _ in matching_rulings(jp, cn, cn, active):
            if before:
                name = "、".join(rule["sources"])
                anchors[(name, rule["display_anchor"], "／".join(rule["accepted"]))].append(pos)
        for key in sorted(echo_keys(row)):
            wording = _echo_cn(row, key, row["cn"])
            if len(wording) >= 3 and not _is_onomatopoeia(key):
                groups[key, wording].append(pos)
    lines.extend(["### 与裁定同形的用例", "", "角色名来自裁定表，不代表该角色出场或说话。", ""])
    for (name, anchor, form), positions in anchors.items():
        lines.append(f"- {name}　{anchor} → {form}（{len(positions)} 处，例见 {'、'.join(positions[:3])}）")
    lines.extend(["", "### 本卷同句同译", ""])
    for (key, wording), positions in groups.items():
        if len(positions) > 1 and (len(key) >= 8 or len(positions) <= 6):
            lines.append(f"- {wording[:80]}（{'、'.join(positions)}）")
    return "\n".join(lines) + "\n"


def render(work: str, rows: list[dict], report: dict) -> tuple[str, str]:
    """返回 (候选明细 markdown, 统计摘要行)。"""
    lines = [f"# {work} 呼应候选清单（只读检测产物，判定须逐条回原文）", ""]
    lines.append(f"- 配对标：中文 `EPUB/【{work}】…/OEBPS/Text/` ↔ 日文 `.cache/…/japanese-text/【{work}】…/item/xhtml/`")
    lines.append(f"- 正文行数：{len(rows)}")
    lines.append("")

    frags = report["frag"]
    klass_count = {"实词": 0, "语体": 0, "虚词": 0, "并列": 0}
    for _, _, klass in frags:
        klass_count[klass] = klass_count.get(klass, 0) + 1
    lines.append(f"## 类 1 同一日文片段、中文不一致（{len(frags)} 组）")
    lines.append("")
    lines.append("同一句日文在作品内出现多次而中文译法不同：必须回原文确认是否应统一。")
    lines.append("")
    lines.append("**差异性质**（决定回原文时该看什么；本类按此优先级排序）：")
    lines.append("")
    lines.append(f"- **实词 {klass_count['实词']} 组**：差异涉及实词，优先核（可能是真异译）")
    lines.append(f"- **语体 {klass_count['语体']} 组**：差异是「女孩／少女」这类译体词——"
                 "**先核日语侧语气层**（`やっかなー` 式随口说法被译成郑重表态即是误改），"
                 "同义而语气相称的两种写法可以并存，不必强求字形一致")
    lines.append(f"- **虚词 {klass_count['虚词']} 组**：差异只在虚词/助词（如「陪我」↔「跟我」），"
                 "多数可并存；只在确认日语侧确需逐字一致时才统一")
    lines.append("")
    for i, (frag, items, klass) in enumerate(frags, 1):
        lines.append(f"### 1.{i}　〔{klass}〕 `{frag[:90]}`")
        for row in items:
            lines.append(f"- {row['file']}:{row['line']}　{row['cn'][:200]}")
        lines.append("")

    lines.append(f"## 类 2 日文相似行对（{len(report['pairs'])} 对）")
    lines.append("")
    lines.append("两侧日文高度相似：多为原句及其引述/复现形态，中文关键措辞应对应。")
    lines.append("")
    for i, (left, right, ratio) in enumerate(report["pairs"], 1):
        lines.append(f"### 2.{i} r={ratio:.2f}　{left['file']}:{left['line']} ↔ {right['file']}:{right['line']}")
        lines.append(f"- 日文A：{left['jp'][:180]}")
        lines.append(f"- 日文B：{right['jp'][:180]}")
        lines.append(f"- 中文A：{left['cn'][:180]}")
        lines.append(f"- 中文B：{right['cn'][:180]}")
        lines.append("")

    quotes = report["quotes"]
    n_upgrade = sum(1 for c in quotes if any(m["upgrade"] for m in c["hits"]))
    n_exact = sum(1 for c in quotes if any(m["relation"] == "exact" for m in c["hits"]))
    n_quote = sum(1 for c in quotes if c.get("kind", "引用符") == "引用符")
    n_near = sum(1 for c in quotes if c.get("kind") == "近距引述")
    n_marker = sum(1 for c in quotes if c.get("kind") == "引述助词")
    n_reported = sum(1 for c in quotes if c.get("kind") == "引述尾缀")
    n_frag = sum(1 for c in quotes if any(m.get("fragment") for m in c["hits"]))
    lines.append(
        f"## 类 3 引述回指出处候选（{len(quotes)} 条：引用符 {n_quote}／"
        f"近距引述 {n_near}／引述助词 {n_marker}／引述尾缀 {n_reported}；其中引述升级 {n_upgrade} 条、"
        f"逐字同形 {n_exact} 条、片段复现 {n_frag} 条）"
    )
    lines.append("")
    lines.append("核对被引处措辞是否与引文对应。「引述尾缀」只核对「、と。」前复现的原句或末句。"
                 "「近距引述」类默认开启，扫描邻近前文中的局部"
                 "反问／接话引述（`だって／だと／とは／ですって／って` 收尾或短问句，仅保留"
                 "中文尚未形成对应者）；「引述助词」类是全卷 `って／とか／だって／と+引用动词` "
                 "形态的回指（不一定带引号），需显式开启 `--include-marker-quotes`。")
    lines.append("")
    lines.append("**先看 `关系` 与 `中文差异` 两栏**：")
    lines.append("")
    lines.append("- `exact`（日语逐字同形）：被引处措辞应与引述一致——不一致即断裂，优先核；")
    lines.append("- `⤴升级`（`wraps`）：引述把简写补成了逐字句，被引处必须就是引述的那个版本，"
                 "否则引述指向一个并不存在的说法（**最难自查的一类**，本轮 S1_01 第一章的"
                 "「伤不了一根汗毛」即此型）；")
    lines.append("- `within`／`fuzzy`：引述对被引处做了压缩或改写，措辞可不逐字一致，但要核语义与语气；")
    lines.append("- `⇄片段复现`：引述整体改写、整体覆盖率不足，但其中一段与出处**逐字相同**——"
                 "这一段两侧中文必须对应（回忆／转述最常见的断裂形态：前半改口、后半照抄）；")
    lines.append("")
    for i, item in enumerate(quotes, 1):
        src = item["src"]
        kind = item.get("kind", "引用符")
        lines.append(f"### 3.{i}　〔{kind}〕 {src['file']}:{src['line']} 引述「{item['quote'][:70]}」")
        lines.append(f"- 引述处中文：{src['cn'][:200]}")
        if not item["hits"]:
            lines.append("- **出处未定位**：日文侧措辞与全文其他处不同（改写式引述），"
                         "中文却保留了引号形态——请人工核对被引处是否就是这句话、措辞是否一致")
        for m in item["hits"]:
            hit = m["row"]
            mark = "　**⤴升级**" if m["upgrade"] else ""
            cross = " `[跨卷]`" if m.get("cross_book") else ""
            hit_loc = f"{hit['work']}/{hit['file']}:{hit['line']}" if m.get("cross_book") and hit.get("work") else f"{hit['file']}:{hit['line']}"
            lines.append(
                f"- 疑似出处 `{m['relation']}`{cross}{mark} / 中文差异 `{m['cn_class']}` / cov={m['cover']:.2f}"
                f"　{hit_loc}：{hit['cn'][:200]}"
            )
            if m.get("fragment"):
                lines.append(
                    f"- ⇄片段复现 {len(m['fragment'])} 字：「{m['fragment']}」——"
                    "引述整体改写，但这段与被引处逐字相同：两侧中文必须对应，只改一侧即断裂"
                )
        lines.append("")

    shorts = report.get("short", [])
    short_count = {"量词": 0, "功能词": 0, "实词": 0}
    for item in shorts:
        short_count[item["kind"]] = short_count.get(item["kind"], 0) + 1
    lines.append(f"## 类 4 短平行句（{len(shorts)} 对）")
    lines.append("")
    lines.append("相邻两行日文只换一个名词、共用同一模板：中文的平行结构应对应。"
                 "本类是类 1／类 2 的长度盲区补充（两句都短于 20 字、日文又不相同，"
                 "前两类收不到）；刻意平行而各自成立的写法须人工排除。")
    lines.append("")
    lines.append("**差异性质**（本类按此优先级排序）：")
    lines.append("")
    lines.append(f"- **量词 {short_count['量词']} 对**：两句共享日文数词，中文量词不一致"
                 "（如「三名」／「三人的」）——最高优先，通常是只改一侧造成的断裂")
    lines.append(f"- **功能词 {short_count['功能词']} 对**：中文差异只在虚词/助词")
    lines.append(f"- **实词 {short_count['实词']} 对**：其余；含刻意对照句，须逐条核语气与语境")
    lines.append("")
    for i, item in enumerate(shorts, 1):
        left, right = item["left"], item["right"]
        lines.append(
            f"### 4.{i}　〔{item['kind']}〕 r={item['ratio']:.2f} "
            f"前后缀={item['prefix']}/{item['suffix']}　"
            f"{left['file']}:{left['line']} ↔ {right['file']}:{right['line']}"
        )
        lines.append(f"- 日文A：{left['jp'][:180]}")
        lines.append(f"- 日文B：{right['jp'][:180]}")
        lines.append(f"- 中文A：{left['cn'][:180]}")
        lines.append(f"- 中文B：{right['cn'][:180]}")
        lines.append("")

    terms = report.get("term", [])
    lines.append(f"## 类 5 术语多译（{len(terms)} 组）")
    lines.append("")
    lines.append("同一日文术语在作品内出现多次，中文却用了不同写法。本类补类 1 的片段盲区："
                 "术语嵌在各不相同的长句中，不构成重复片段。候选里的同句修饰语、相邻名词"
                 "截断也会进入，须逐组回原文判定。")
    lines.append("")
    for i, group in enumerate(terms, 1):
        lines.append(f"### 5.{i} `{group['term']}`（{len(group['lines'])} 行）")
        for variant in group["variants"]:
            refs = "、".join(
                f"{row['file']}:{row['line']}" for row in variant["rows"][:8])
            more = "…" if len(variant["rows"]) > 8 else ""
            lines.append(
                f"- **{variant['cn']}** {len(variant['rows'])} 行"
                f"（cover {variant['cover']:.2f}／lift {variant['lift']:.0f}／"
                f"位置偏差 {variant['drift']:.2f}）：{refs}{more}"
            )
            lines.append(f"  - 例：…{variant['context']}…")
        lines.append("")

    patterns = report.get("pattern", [])
    pattern_count = {"类4 中间共享": 0, "类2 长度断档": 0}
    for item in patterns:
        pattern_count[item["blind"]] = pattern_count.get(item["blind"], 0) + 1
    lines.append(
        f"## 类 6 模式复述（{len(patterns)} 对：类4 中间共享 {pattern_count['类4 中间共享']} 对／"
        f"类2 长度断档 {pattern_count['类2 长度断档']} 对）")
    lines.append("")
    lines.append("同一句话被复述/接话两次，中文该处应对应。本类补两个结构性盲区：")
    lines.append("")
    lines.append(f"- **类4 中间共享 {pattern_count['类4 中间共享']} 对**：两行都是短句（≤24 字），"
                 "共享片段落在中间、公共前后缀都不足——类 4 只比最长公共前后缀，整类收不到"
                 "（S1_09-04 L391「あら。キスの方が良い？」↔ L394「キスの方が良いッ!!」即此型）。")
    lines.append(f"- **类2 长度断档 {pattern_count['类2 长度断档']} 对**：短行（≤24 字）的核心谓述"
                 "出现在长行（>24 字）中——类 2 的 20 字门槛挡住短句、类 4 的 24 字上限挡住"
                 "长行，两侧都不收（S1_09-04 L292↔L293 即此型）。")
    lines.append("")
    lines.append("**证据**（本类按此排序）：`单处实词替换`（两侧中文整行对齐后只差一处实词，"
                 "最需要回原文）→ `长行开头复述`（长行以短句谓述开头）→ `引述回响`"
                 "（该谓述后紧跟「と＋引述动词」）。刻意复述与语气差异仍须人工排除。")
    lines.append("")
    for i, item in enumerate(patterns, 1):
        left, right = item["left"], item["right"]
        lines.append(
            f"### 6.{i}　〔{item['blind']}·{item['relation']}〕 r={item['ratio']:.2f}　"
            f"共享 `{item['span']}`（{item['span_len']} 字，占短行 {item['span_share']:.2f}）"
            f"／证据 {item['evidence']}　"
            f"{left['file']}:{left['line']} ↔ {right['file']}:{right['line']}"
        )
        lines.append(f"- 日文A：{left['jp'][:180]}")
        lines.append(f"- 日文B：{right['jp'][:180]}")
        lines.append(f"- 中文A：{left['cn'][:180]}")
        lines.append(f"- 中文B：{right['cn'][:180]}")
        if item["evidence"] == "单处实词替换":
            lines.append(f"- 该处换词：`{item['diff_a']}` → `{item['diff_b']}`")
        else:
            lines.append(f"- 该处中文：`{item['cn_a_span']}` ↔ `{item['cn_b_span']}`")
        lines.append("")

    clauses = report.get("clause", [])
    n_both = sum(1 for item in clauses if item["both_dialogue"])
    n_gap = sum(1 for item in clauses if item["gapped"])
    lines.append(f"## 类 7 子句跨缝（{len(clauses)} 对：双引号 {n_both} 对／跨助词 {n_gap} 对）")
    lines.append("")
    lines.append("按引号与 `。！？!?` 切句后跨行复用同一子句（含 ≤2 字纯假名助词微差，如 `[でも/が]`），"
                 "且两侧中文映射窗及分句尚未形成明显对应：补长对话内嵌句、跨距离复现与助词微变的盲区。")
    lines.append("")
    lines.append("按「双侧均在引号内 → 含助词微差 → 共享字数」排序；刻意复用或正常变调仍须回原文排除。")
    lines.append("")
    for i, item in enumerate(clauses, 1):
        left, right = item["left"], item["right"]
        tags = ["双引号" if item["both_dialogue"] else "单侧引号"]
        if item["gapped"]:
            tags.append("跨助词")
        lines.append(
            f"### 7.{i}　〔{'·'.join(tags)}〕 共享 `{item['display']}`"
            f"（{item['span_len']} 字，占短子句 {item['span_share']:.2f}）　"
            f"{left['file']}:{left['line']} ↔ {right['file']}:{right['line']}"
        )
        lines.append(f"- 日文A：{left['jp'][:180]}")
        lines.append(f"- 日文B：{right['jp'][:180]}")
        lines.append(f"- 中文A：{left['cn'][:180]}")
        lines.append(f"- 中文B：{right['cn'][:180]}")
        lines.append(f"- 映射窗：`{item['cn_a_span']}` ↔ `{item['cn_b_span']}`")
        lines.append("")

    summary = (
        f"{work}\t片段多译 {len(frags)} 组"
        f"（实词 {klass_count['实词']}／语体 {klass_count['语体']}／虚词 {klass_count['虚词']}）"
        f"\t同源复现 {len(report['pairs'])} 对"
        f"\t短平行句 {len(shorts)} 对"
        f"（量词 {short_count['量词']}／功能词 {short_count['功能词']}／实词 {short_count['实词']}）"
        f"\t术语多译 {len(terms)} 组"
        f"\t引述回指 {len(quotes)} 条"
        f"（升级 {n_upgrade}／同形 {n_exact}／片段 {n_frag}）"
        f"\t模式复述 {len(patterns)} 对"
        f"（类4 中间共享 {pattern_count['类4 中间共享']}／"
        f"类2 长度断档 {pattern_count['类2 长度断档']}）"
        f"\t子句跨缝 {len(clauses)} 对"
        f"（双引号 {n_both}／跨助词 {n_gap}）"
    )
    return "\n".join(lines) + "\n", summary


def _load_pairs_worker(task: tuple[str, Path, Path]) -> tuple[str, list[dict], list[str]]:
    work, cn_root, jp_root = task
    rows, work_notes = load_pairs(work, cn_root, jp_root)
    return work, rows, work_notes


def convention_stats(patterns: list[str], words: list[str], cn_root: Path, jp_root: Path,
                     books: list[str] | None = None) -> dict:
    """统计若干日文模式在全库的匹配行，以及中文侧落在给定词表上的分布。

    多个模式按给出顺序取首个命中（互斥分组）；不在任何模式内的行不参与统计。
    这是给「取形方向」提供全局依据的只读查询，不做任何判定。
    """
    group_res = [(p, re.compile(p)) for p in patterns]
    # 词条按正则解释，避免中文助词隔开导致字面漏判。
    word_res = [(w, re.compile(w)) for w in words]
    groups = [
        {"pattern": p, "hits": 0, "words": defaultdict(int), "other": 0,
         "other_samples": [], "by_work": defaultdict(lambda: defaultdict(int)), "rows": []}
        for p, _ in group_res
    ]
    works = list(dict.fromkeys(w.upper() for w in (books if books else iter_works(cn_root, jp_root))))
    notes: list[str] = []
    skipped_works: list[str] = []
    partial_works: list[str] = []
    matched_works: list[str] = []
    paired_works = paired_rows = 0
    if not works:
        if not cn_root.is_dir():
            notes.append(f"中文根目录不存在：{cn_root}")
        if not jp_root.is_dir():
            notes.append(f"日文根目录不存在：{jp_root}")
        if not notes:
            notes.append("中日作品目录无交集，未取到可靠配对行")
    tasks = [(work, cn_root, jp_root) for work in works]
    if len(tasks) >= 8:
        workers = min(8, os.cpu_count() or 1, len(tasks))
        with ProcessPoolExecutor(max_workers=workers) as pool:
            loaded = list(pool.map(_load_pairs_worker, tasks))
    else:
        loaded = [_load_pairs_worker(task) for task in tasks]
    for work, rows, work_notes in loaded:
        notes.extend(work_notes)
        if not rows:
            skipped_works.append(work)
            if not work_notes:
                notes.append(f"{work}: 未取到可靠配对行")
            continue
        paired_works += 1
        paired_rows += len(rows)
        if work_notes:
            partial_works.append(work)
        matched = False
        for row in rows:
            # 注音剥除会在 `<ruby>` 边界留下空白；按连续文本匹配，正则里不必带 \s。
            probe = WS_COMPACT_RE.sub("", row["jp"])
            idx = next((i for i, (_, rx) in enumerate(group_res) if rx.search(probe)), None)
            if idx is None:
                continue
            matched = True
            group = groups[idx]
            group["hits"] += 1
            group["by_work"][work]["合计"] += 1
            hit = next((name for name, rx in word_res if rx.search(row["cn"])), None)
            if hit is None:
                group["other"] += 1
                group["by_work"][work]["（未分类）"] += 1
                if len(group["other_samples"]) < 5:
                    group["other_samples"].append(
                        f"{work}:{row['file']}:{row['line']}　{row['cn'][:40]}")
            else:
                group["words"][hit] += 1
                group["by_work"][work][hit] += 1
            group["rows"].append(
                f"- {work}:{row['file']}:{row['line']}　{hit or '（未分类）'}\n"
                f"    - JP {row['jp'][:80]}\n"
                f"    - CN {row['cn'][:80]}"
            )
        if matched:
            matched_works.append(work)
    return {
        "works": paired_works, "requested_works": len(works), "paired_rows": paired_rows,
        "matched_works": matched_works, "partial_works": partial_works, "skipped_works": skipped_works,
        "notes": notes, "words": words, "groups": groups,
    }


def render_convention(stats: dict, min_book: int = 5) -> tuple[str, str]:
    """渲染惯例统计：返回 (明细 Markdown, 终端摘要)。"""
    words = stats["words"]
    order = "/".join(words) + "/未分类"
    head = [f"# 全库惯例统计（作品 {stats['works']} 本）", "",
            f"词表：{'、'.join(words)}；下表的数字序为 {order}。", ""]
    summary = [f"=== 全库惯例统计（作品 {stats['works']} 本）===", f"词表：{'、'.join(words)}", ""]
    coverage = (
        f"覆盖：请求 {stats['requested_works']} 本；可靠配对 {stats['works']} 本；"
        f"模式命中 {len(stats['matched_works'])} 本；可靠配对行 {stats['paired_rows']}"
    )
    coverage_lines = [coverage]
    for label, key in (("部分覆盖", "partial_works"), ("零覆盖", "skipped_works")):
        if stats[key]:
            coverage_lines.append(f"{label}：{'、'.join(stats[key])}")
    if stats["notes"]:
        coverage_lines += ["", "配对告警与跳过原因："]
        coverage_lines += [f"- {note}" for note in stats["notes"]]
    head += coverage_lines + [""]
    summary += coverage_lines + [""]
    for group in stats["groups"]:
        total = group["hits"]
        head += [f"## {group['pattern']}　匹配 {total} 行", ""]
        summary += [f"[{group['pattern']}]  匹配 {total} 行"]
        if total == 0:
            head += ["（无匹配）", ""]
            summary += ["    （无匹配）", ""]
            continue
        for word in words:
            count = group["words"][word]
            head.append(f"- {word}：{count}（{count / total:.1%}）")
            summary.append(f"    {word}　{count:6d}　{count / total:6.1%}")
        head.append(f"- 未分类：{group['other']}（{group['other'] / total:.1%}）")
        summary.append(f"    未分类　{group['other']:6d}　{group['other'] / total:6.1%}")
        if group["other_samples"]:
            summary.append("      未分类样例（据此补词表）：")
            summary += [f"        {s}" for s in group["other_samples"]]
        head.append("")
        notable = []
        for work in sorted(group["by_work"]):
            counts = group["by_work"][work]
            if counts["合计"] < min_book:
                continue
            detail = "/".join([str(counts.get(w, 0)) for w in words] + [str(counts["（未分类）"])])
            notable.append(f"{work}（{counts['合计']} 行）：{detail}")
        if notable:
            head += [f"分卷分布（仅列 ≥{min_book} 行者；数字序为 {order}）", ""]
            head += [f"- {item}" for item in notable]
            head.append("")
            summary += [f"    分卷（≥{min_book} 行）："]
            summary += [f"      {item}" for item in notable]
            summary.append("")
        head += ["### 明细", ""]
        head += group["rows"]
        head.append("")
    return "\n".join(head), "\n".join(summary).rstrip()


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="呼应一致性检查（只读，输出候选供回原文判定）")
    parser.add_argument("--book", action="append", default=[], help="作品号，如 S1_01；可重复")
    parser.add_argument("--review-baseline", action="store_true",
                        help="在每卷候选报告附校对前对照，列与裁定同形的用例及同译复现")
    parser.add_argument("--root", type=Path, default=REPO_ROOT / "EPUB", help="中文成品根目录（默认 EPUB/）")
    parser.add_argument("--jp-root", type=Path, default=japanese_reference(REPO_ROOT),
                        help="日文参考根目录")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="输出目录")
    parser.add_argument("--candidates", type=Path, metavar="JSON",
                        help="另存 R4 结构化候选，指定独立复核轮或外部报告目录下的新 JSON 文件")
    parser.add_argument("--min-frag", type=int, default=12, help="片段多译的最短日文字数")
    parser.add_argument("--min-quote", type=int, default=8, help="引述回指的最短引文字数")
    parser.add_argument("--pair-threshold", type=float, default=0.5, help="同源复现的相似度阈值")
    parser.add_argument("--short-window", type=int, default=1,
                        help="短平行句的行距窗口（默认 1，即只看相邻行）")
    parser.add_argument("--short-min", type=int, default=6, help="短平行句的最短日文字数（默认 6）")
    parser.add_argument("--short-max", type=int, default=24, help="短平行句的最长日文字数（默认 24）")
    parser.add_argument("--short-affix", type=int, default=4,
                        help="短平行句的最长公共前后缀下限（默认 4）")
    parser.add_argument("--short-ratio", type=float, default=0.5,
                        help="短平行句的序列相似度阈值（默认 0.5）")
    parser.add_argument("--pattern-window", type=int, default=6,
                        help="模式复述（类 6）的行距窗口（默认 6：要覆盖「短句 + 紧随其后的"
                             "长叙述」，比短平行句的 1 宽）")
    parser.add_argument("--pattern-min-span", type=int, default=5,
                        help="模式复述（类 6）的共享日文段最短字数（默认 5，且须含平假名谓述"
                             "成分；纯专名串整批消失）")
    parser.add_argument("--pattern-min-share", type=float, default=0.35,
                        help="模式复述（类 6）的共享段占较短行长度的最小比例（默认 0.35，"
                             "压掉长行偶然撞词）")
    parser.add_argument("--pattern-affix", type=int, default=4,
                        help="模式复述（类 6）的贴边排除阈值（默认 4：最长公共前后缀达到"
                             "该值的属短平行句的 affix 形态，本类不重复报）")
    parser.add_argument("--no-pattern-pairs", action="store_true",
                        help="关闭类 6「模式复述」（默认开启）。其两个形态默认并入候选："
                             "共享段落在中间（类 4 只比前后缀的盲区）与短行谓述出现在长行"
                             "（类 2 的 20 字门槛造成的长度断档）")
    parser.add_argument("--clause-min-span", type=int, default=10,
                        help="子句跨缝（类 7）的最短共享日文字数（默认 10，含跨助词拼接两端）")
    parser.add_argument("--clause-min-share", type=float, default=0.45,
                        help="子句跨缝（类 7）的共享字数占较短子句长度的最小比例（默认 0.45）")
    parser.add_argument("--clause-max-gap", type=int, default=2,
                        help="子句跨缝（类 7）单侧桥接允许的纯假名助词/活用差字数上限（默认 2）")
    parser.add_argument("--no-clause-pairs", action="store_true",
                        help="关闭类 7「子句跨缝」（默认开启：切句并桥接 ≤2 字助词差，补前六类盲区）")
    parser.add_argument("--term-min-lines", type=int, default=3,
                        help="术语多译：日文术语最少出现行数（默认 3）")
    parser.add_argument("--term-max-lines", type=int, default=60,
                        help="术语多译：日文术语最多出现行数（默认 60，高频词不参与）")
    parser.add_argument("--term-lift", type=float, default=8.0,
                        help="术语多译：中文候选词相对全卷的出现提升倍数下限（默认 8）")
    parser.add_argument("--term-window", type=float, default=0.35,
                        help="术语多译：中文候选词在术语位置附近的搜索半窗（行宽比例，默认 0.35）")
    parser.add_argument("--term-union", type=float, default=1.0,
                        help="术语多译：两种译法合起来覆盖术语出现行的比例（默认 1.0，即全部）")
    parser.add_argument("--term-drift", type=float, default=0.12,
                        help="术语多译：候选词与日文术语的最大平均位置偏差（默认 0.12）")
    parser.add_argument("--cover", type=float, default=0.5, help="引文在出处中的最低覆盖率")
    parser.add_argument("--quote-frag-min", type=int, default=12,
                        help="引述整体改写时，仍报出的逐字片段最短字数（默认 12；"
                             "片段须含汉字或片假名，纯假名语法串不计）")
    parser.add_argument("--include-marker-quotes", action="store_true",
                        help="额外扫描 `って／とか` 引述助词形态的回指（实验性：候选量大、"
                             "需人工筛，默认关闭）")
    parser.add_argument("--cross-book", action="store_true",
                        help="类 3 额外在同系列/主线前序卷中检索整行『…』和「、と。」回引的出处（只报中文存在差异的候选）")
    parser.add_argument("--cross-books", default="",
                        help="指定类 3 跨卷出处检索的前序作品号，逗号分隔（如 S2_18,S2_20；隐含开启 --cross-book）")
    parser.add_argument("--convention", action="append", default=[], metavar="REGEX",
                        help="惯例统计：给出日文正则（按连续文本写，行内空白会被忽略），"
                             "统计全库匹配行与中文侧词表分布；可重复，按给出顺序取首个命中。"
                             "此模式不需要 --book")
    parser.add_argument("--convention-words", default="",
                        help="惯例统计的中文词表，逗号分隔；词条按正则解释，如 "
                             "'叹[气了息]|叹息,吐[气了]|呼出'（中文说法常被助词隔开）")
    parser.add_argument("--convention-books", default="",
                        help="限定惯例统计的作品号，逗号分隔；缺省为全库")
    parser.add_argument("--convention-min-book", type=int, default=5,
                        help="分卷分布只列达到该行数的作品（默认 5）")
    args = parser.parse_args(argv)
    try:
        return run_reports(args, parser)
    except (OSError, UnicodeError, ValueError, re.error) as exc:
        print(f"[错误] 呼应检查未完成：{exc}", file=sys.stderr)
        return 2


def run_reports(args: argparse.Namespace, parser: argparse.ArgumentParser) -> int:
    """Write candidate reports with their actual reference coverage."""
    if args.review_baseline and args.convention:
        raise ValueError("--review-baseline 适用于 --book，不可与 --convention 合用")
    source_files = None
    if args.candidates is not None:
        from proofread_echo import candidate_rows, write_candidates

        if args.convention:
            raise ValueError("--candidates 仅适用于 --book 呼应检查")
        if any(args.candidates.resolve().is_relative_to(base.resolve()) for base in (args.root, args.jp_root)):
            raise ValueError("候选报告不能写入中日文输入根目录")
        source_files = {}
        candidates = []
        write_candidates(args.candidates, {}, apply=False)
    missing_roots = [f"{side}目录不存在：{root}" for side, root in (
        ("中文成品", args.root), ("日文参考", args.jp_root)) if not root.is_dir()]
    if missing_roots:
        print("[错误] " + "；".join(missing_roots) +
              "；请用 --root/--jp-root 指定已有归档与日文参考。", file=sys.stderr)
        return 2

    if args.convention:
        words = [w.strip() for w in args.convention_words.split(",") if w.strip()]
        books = [b.strip() for b in args.convention_books.split(",") if b.strip()]
        if not words:
            print("提示：未给 --convention-words，中文侧用词分布将全部计入「未分类」", file=sys.stderr)
        stats = convention_stats(args.convention, words, args.root, args.jp_root, books or None)
        text, summary = render_convention(stats, args.convention_min_book)
        args.out.mkdir(parents=True, exist_ok=True)
        target = args.out / "convention.md"
        target.write_text(text, encoding="utf-8")
        print(summary)
        print(f"\n明细 -> {target}")
        if not stats["paired_rows"]:
            print("[未完成] 未取到可靠配对行；零覆盖不能作为惯例统计结论。", file=sys.stderr)
            return 2
        return 0
    if not args.book:
        parser.error("需要 --book（呼应检查）或 --convention（惯例统计）")

    args.out.mkdir(parents=True, exist_ok=True)
    summaries = []
    all_notes: list[str] = []
    works = list(dict.fromkeys(work.upper() for work in args.book))
    skipped_works: list[str] = []
    partial_works: list[str] = []
    paired_rows = 0
    rows_cache: dict[str, tuple[list[dict], list[str]]] = {}
    explicit_priors = [b.strip().upper() for b in args.cross_books.split(",") if b.strip()]
    use_cross = bool(args.cross_book or explicit_priors)
    all_available_works = iter_works(args.root, args.jp_root) if (args.cross_book and not explicit_priors) else []

    def get_work_pairs(target_work: str) -> tuple[list[dict], list[str]]:
        w = target_work.upper()
        if w not in rows_cache:
            rows_cache[w] = load_pairs(w, args.root, args.jp_root, source_files=source_files)
        return rows_cache[w]

    for work in works:
        rows, notes = get_work_pairs(work)
        all_notes.extend(notes)
        if not rows:
            print(f"{work}: 未取到配对行，跳过", file=sys.stderr)
            skipped_works.append(work)
            continue
        paired_rows += len(rows)
        if notes:
            partial_works.append(work)
        prior_rows: list[dict] = []
        if use_cross:
            prior_work_ids = [
                pw for pw in (explicit_priors or default_prior_works(work, all_available_works))
                if pw != work
            ]
            for pw in prior_work_ids:
                prows, _ = get_work_pairs(pw)
                prior_rows.extend(prows)
        report = {
            "frag": frag_groups(rows, args.min_frag),
            "pairs": sim_pairs(rows, 8, args.pair_threshold),
            "short": short_parallel_pairs(
                rows, window=args.short_window, min_len=args.short_min,
                max_len=args.short_max, affix=args.short_affix, ratio=args.short_ratio,
            ),
            "term": term_groups(
                rows, min_lines=args.term_min_lines, max_lines=args.term_max_lines,
                lift_min=args.term_lift, window=args.term_window,
                union_min=args.term_union, max_drift=args.term_drift,
            ),
            "quotes": quote_lookups(rows, args.min_quote, args.cover, args.include_marker_quotes,
                                    args.quote_frag_min, prior_rows=prior_rows or None),
        }
        if not args.no_pattern_pairs:
            report["pattern"] = pattern_echo_pairs(
                rows, window=args.pattern_window, min_span=args.pattern_min_span,
                min_share=args.pattern_min_share, affix=args.pattern_affix,
                max_short=args.short_max, pair_threshold=args.pair_threshold,
                min_frag=args.min_frag, short_window=args.short_window,
                short_min=args.short_min, short_ratio=args.short_ratio,
            )
        if not args.no_clause_pairs:
            excluded = {
                tuple(sorted(((left["file"], int(left["line"])),
                              (right["file"], int(right["line"])))))
                for left, right, _ in report["pairs"]
            }
            excluded.update(
                tuple(sorted(((item["left"]["file"], int(item["left"]["line"])),
                              (item["right"]["file"], int(item["right"]["line"])))))
                for item in (*report["short"], *report.get("pattern", []))
            )
            report["clause"] = clause_echo_pairs(
                rows, min_span=args.clause_min_span, min_share=args.clause_min_share,
                max_gap=args.clause_max_gap, min_frag=args.min_frag,
                pair_threshold=args.pair_threshold, short_window=args.short_window,
                short_min=args.short_min, max_short=args.short_max,
                short_affix=args.short_affix, short_ratio=args.short_ratio,
                excluded_pairs=excluded,
            )
        text, summary = render(work, rows, report)
        if args.review_baseline:
            from speech_occurrences import review_docs
            text += "\n" + review_baseline(rows, review_docs(REPO_ROOT) / "translation-name-rulings.md",
                                           args.jp_root)
        if source_files is not None:
            candidates.extend(candidate_rows(rows, report))
        target = args.out / f"{work}-呼应候选.md"
        coverage_note = f"\n可靠配对行：{len(rows)}；{'部分覆盖' if notes else '所选配对范围已读取'}。\n"
        if notes:
            coverage_note += "\n配对告警与跳过原因：\n" + "\n".join(f"- {note}" for note in notes) + "\n"
        target.write_text(text + coverage_note, encoding="utf-8")
        summaries.append(summary)
        print(summary.replace("\t", "  ") + f"  -> {target}")

    if all_notes:
        print("\n告警：", file=sys.stderr)
        for note in all_notes:
            print("  " + note, file=sys.stderr)
    coverage = f"覆盖：请求 {len(works)} 本；可靠配对 {len(summaries)} 本；可靠配对行 {paired_rows}"
    details = [coverage]
    if partial_works:
        details.append("部分覆盖：" + "、".join(partial_works))
    if skipped_works:
        details.append("零覆盖：" + "、".join(skipped_works))
    if all_notes:
        details.extend(["", "配对告警与跳过原因：", *[f"- {note}" for note in all_notes]])
    print("\n".join(details))
    (args.out / "summary.md").write_text(
        "# 呼应候选统计\n\n" + "\n".join(details) + "\n\n" +
        "\n".join(f"- {s.replace(chr(9), '　')}" for s in summaries) + "\n", encoding="utf-8")
    if source_files is not None:
        coverage_info = {
            "requested_works": works, "paired_rows": paired_rows,
            "partial_works": partial_works, "skipped_works": skipped_works,
            "notes": all_notes,
            "prior_works": {work: {"paired_rows": len(rows), "notes": notes}
                            for work, (rows, notes) in rows_cache.items() if work not in works},
        }
        write_candidates(args.candidates, {
            "schema_version": 1, "coverage": coverage_info,
            "source_files": source_files, "candidates": candidates,
        }, apply=True)
        print(f"呼应复核候选 {len(candidates)} 条 -> {args.candidates}")
    if not paired_rows:
        print("[未完成] 未取到可靠配对行；未生成可用于判断的呼应候选。", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
