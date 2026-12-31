"""逐处核对已登记的角色口癖。只提供复核提示，不写书、不决定发布。"""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations, permutations
from pathlib import Path
import re

from epub_ids import header_of, is_packaging_header, work_id
from japanese_lookup import work_directories
from xhtml_structure import header_index
from xhtml_text import physical_lines, strip_rt_and_tags

ROLE, ANCHOR = "食蜂操祈", "力"


@dataclass(frozen=True)
class Habit:
    role: str
    source: re.Pattern[str]
    marker: str
    target: re.Pattern[str] | None = None


# 只认完整的逐拍拖音，避免把「他说——起来吧」跨停顿拼成发语词。
_FREMEA_FORM = re.compile(r"说起来|说(?:——)+起(?:——)+来")

HABITS = {
    ANCHOR: Habit(ROLE, re.compile("力"), "力"),
    "超": Habit("绢旗最爱", re.compile("超"), "超"),
    "結局": Habit("芙兰达·塞维伦", re.compile("結局|けっきょく|ケッキョク"), "说到底"),
    "大体": Habit("芙蕾梅亚·塞维伦", re.compile("大体|だー*いー*たー*いー*|ダー*イー*ター*イー*"),
                "说起来", _FREMEA_FORM),
    "上条さん": Habit("上条当麻", re.compile("上条さん|かみじょうさん"), "上条先生"),
    "上条当麻さん": Habit("上条当麻", re.compile("上条当麻さん"), "上条当麻先生"),
    "お姉さん": Habit("欧莉安娜·汤姆森", re.compile("お姉さん"), "大姐姐"),
    "自分": Habit("木原合计", re.compile("自分"), "在下"),
    "少女": Habit("爱丽丝·异典", re.compile("少女"), "少女"),
    "先生": Habit("爱丽丝·异典", re.compile("先生"), "老师"),
    "せんせい": Habit("爱丽丝·异典", re.compile("せん[、…]*せー*い"), "老师", re.compile("老[、…]*师")),
    "あらあら": Habit("上条诗菜", re.compile("あらあら"), "哎呀哎呀"),
    "アナタ": Habit("女贞木小路枫", re.compile("アナタ"), "你啊"),
    "ちゃん": Habit("莎洛妮亚·A.以黎维卡", re.compile("ちゃー*ん"), "酱"),
    "プライド": Habit("云川鞠亚", re.compile("プライド"), "自尊", re.compile("自尊(?!心)")),
    "〜然": Habit("奥雷欧斯·伊萨德", re.compile("然"), "然"),
}
_RAN = re.compile(r"([\u3400-\u9fff])[、。…―─]*$")
_SIMPLIFIED = str.maketrans("現厳間寛憮斷當", "现严间宽怃断当")
LEDGER = "character-speech-occurrences.tsv"
COLUMNS = ["日文锚点", "表头", "位置"]
Position = tuple[str, int]


def review_docs(repo: Path) -> Path:
    """预发布卷只在本树维护成品，位置与裁定取当前主线。"""
    if (repo / ".git").is_file():
        from prerelease import MASTER_REF, PRERELEASE_REF_PREFIX, _worktree_map
        branches = _worktree_map(repo)
        if any(ref.startswith(PRERELEASE_REF_PREFIX) and p.resolve() == repo.resolve()
               for ref, p in branches.items()):
            return branches.get(MASTER_REF, repo) / "docs"
    return repo / "docs"


def compact(text: str) -> str:
    return re.sub(r"\s+", "", text)


@dataclass(frozen=True)
class Occurrence:
    """只在核对本次日文时生成，不保存译文或历史判断。"""
    anchor: str
    ordinal: int
    jp: str
    start: int

    @property
    def marker(self) -> str:
        if self.anchor == "〜然":
            # 按所有「然」计序，但核对完整接续词，含「当。然」一类断读。
            match = _RAN.search(self.jp[:self.start])
            return match[1].translate(_SIMPLIFIED) + "然" if match else ""
        return HABITS[self.anchor].marker

    def label(self) -> str:
        snippet = self.jp[max(0, self.start - 5):self.start + 7]
        return f"{HABITS[self.anchor].role}「{snippet}」（日文第 {self.ordinal} 枚「{self.anchor}」）"


Groups = dict[Position, list[Occurrence]]


@dataclass
class Index:
    reviewed: dict[str, set[str]]
    locations: dict[str, dict[str, dict[Position, set[int]]]]


def read_ledger(docs: Path) -> Index:
    """#已核 行声明哪些卷可用位置代替泛查。无用例和未核卷必须能区分。"""
    reviewed = defaultdict(set)
    locations = {}
    with (docs / LEDGER).open(encoding="utf-8-sig", newline="") as stream:
        rows = csv.reader(stream, delimiter="\t", quoting=csv.QUOTE_NONE)
        if next(rows, None) != COLUMNS:
            raise ValueError(f"{LEDGER} 表头不符")
        for n, row in enumerate(rows, 2):
            where = f"{LEDGER} L{n}"
            if len(row) != 3 or not all(c.strip() for c in row):
                raise ValueError(f"{where} 需要三个非空字段")
            anchor, name, values = row
            if anchor == "#已核":
                keys = set(name.split())
                if keys - HABITS.keys() or len(keys) != len(name.split()):
                    raise ValueError(f"{where} 未知或重复的锚点")
                for work in values.split():
                    if work_id(f"【{work}】") != work or reviewed[work] & keys:
                        raise ValueError(f"{where} 无效或重复的核准范围 {work}")
                    reviewed[work].update(keys)
                continue
            seq, work = header_of(name), work_id(name)
            if anchor not in HABITS or not work or not seq or seq != name.upper() or is_packaging_header(seq):
                raise ValueError(f"{where} 锚点或表头不符")
            groups = locations.setdefault(work, {}).setdefault(anchor, {})
            for token in values.split():
                if not re.fullmatch(r"[1-9][0-9]*(?:#[1-9][0-9]*)?", token):
                    raise ValueError(f"{where} 无效位置 {token}")
                line, _, ordinal = token.partition("#")
                # 0 表示此行应恰有一枚，原文多出同形词时需重新指定序号。
                ordinals = groups.setdefault((seq, int(line)), set())
                index = int(ordinal or 0)
                if ordinals and (not index or 0 in ordinals or index in ordinals):
                    raise ValueError(f"{where} 重复或歧义位置 {token}")
                ordinals.add(index)
    if not locations or not reviewed:
        raise ValueError(f"{LEDGER} 缺位置或核准范围")
    return Index(dict(reviewed), locations)


def _resolve(jp_root: Path, work: str, keys: set[str], index: Index, notes: list[str]):
    dirs = work_directories(jp_root, work)
    if len(dirs) != 1:
        raise ValueError(f"{work} 日文目录缺失或不唯一")
    headers = header_index(dirs[0])
    if not headers:
        raise ValueError(f"{work} 无日文内容单元")
    pages = {}
    verified = {}
    for anchor in sorted(keys):
        groups = {}
        for (seq, n), ordinals in index.locations.get(work, {}).get(anchor, {}).items():
            if seq not in pages:
                path = headers.get(seq)
                pages[seq] = (physical_lines(path.read_bytes()) if path and
                              path.resolve().is_relative_to(dirs[0].resolve()) else [])
            page = pages[seq]
            text = compact(strip_rt_and_tags(page[n - 1])) if n <= len(page) else ""
            matches = list(HABITS[anchor].source.finditer(text))
            indices = sorted(ordinals) if 0 not in ordinals else [1]
            group = [Occurrence(anchor, i, text, matches[i - 1].start())
                     for i in indices if i <= len(matches)]
            if (0 in ordinals and len(matches) != 1) or len(group) != len(indices) or any(not o.marker for o in group):
                notes.append(f"{seq}:{n}「{anchor}」日文定位失效，本卷该锚点沿用原规则")
                break
            groups[seq, n] = group
        else:
            verified[anchor] = groups
    return verified


def verified_positions(docs: Path, jp_root: Path, works: set[str], notes: list[str],
                       *, audit: bool = False, index: Index | None = None) -> dict[str, dict[str, Groups]]:
    """复核仅用已核准组合。维护检查另验仅日文等尚未启用的位置。"""
    if not works and not audit:
        return {}
    try:
        if index is None:
            index = read_ledger(docs)
    except (OSError, ValueError, csv.Error) as exc:
        notes.append(f"位置清单不可用，沿用原规则：{exc}")
        return {}
    result = {}
    for work in sorted(works or (index.locations.keys() | index.reviewed.keys())):
        keys = index.reviewed.get(work, set())
        if audit:
            keys = keys | index.locations.get(work, {}).keys()
        if not keys:
            notes.append(f"{work} 未核准，沿用原规则")
            continue
        try:
            scopes = _resolve(jp_root, work, keys, index, notes)
        except (OSError, ValueError) as exc:
            notes.append(f"{exc}，沿用原规则")
            continue
        if scopes:
            result[work] = scopes
    return result


def without_registered_rule(rules: list[dict], verified: dict[str, Groups]) -> list[dict]:
    """只撤下本卷已核的角色、锚点组合，保留同字的其他角色或义项。"""
    return [rule for rule in rules if not (
        rule["anchor"] in verified and rule.get("roles") == [HABITS[rule["anchor"]].role])]


# 仅在已登记的日文行上找中文标记。按词界排除普通用法，避免误切「挑战＋力」等。
_COMMON = re.compile(
    r"力[量度气道士求争]|(?<![\u3400-\u9fff、])力|(?<!才)能力|(?<![事老现])实力|"
    r"(?<![完安])全力|(?<!游刃有)余力|(?<!挑)战力|(?<!野)蛮力|(?<!引)火力|助力|推动力|"
    r"(?<![身整])体力|(?<!科)学力|[电威魅协压武兵努魔势暴精视肢效耐]力|(?<![\u3400-\u9fff])[权重动肌]力")
_ORDINARY_PREFIX = re.compile(
    r"华野超美|[『「“]超[』」”]|超(?:能力|人(?![家脉])|群|越|过(?![奖分去])|不出|"
    r"出(?!去|来|门|现|了?什么事|不来)|级(?!转)|绝(?!对)|音速|声波|音波|高速|高压|高层|小型|常现象|计算机)"
    r"|超[、，…—]+(?=超)")
_SENTENCE_END = re.compile(r"[。！？!?]+")
_CLAUSE_END = re.compile(r"[。！？!?，,；;：:]+")


def _forms(group: list[Occurrence]):
    """同一行的不同接续词分别比对，不能拿「自然」抵消「必然」的丢失。"""
    forms = defaultdict(list)
    for o in group:
        forms[o.marker].append(o)
    return forms.values()


def _candidates(cn: str, group: list[Occurrence]) -> list[int]:
    first = group[0]
    anchor = first.anchor
    pattern = HABITS[anchor].target or re.compile(re.escape(first.marker))
    positions = {m.start() for m in pattern.finditer(cn)}
    ordinary = {ANCHOR: _COMMON, "超": _ORDINARY_PREFIX}.get(anchor)
    if ordinary:
        for m in ordinary.finditer(cn):
            positions.difference_update(range(m.start(), m.end()))
    if anchor == "超" and first.jp.count(anchor) > len(group):
        # 同行未收的普通前缀若在两种文字中直接对应，不拿来抵算别处的「超」。
        registered = {o.start for o in group}
        for m in re.finditer(r"超[\u3400-\u9fff]{2}", first.jp):
            if m.start() not in registered and first.jp.count(m[0]) == cn.count(m[0]) == 1:
                positions.discard(cn.index(m[0]))
    if anchor == "超" and len(group) == 1:
        jp = first.jp[first.start:]
        # 「大した…ない」评价效果。中文的尺寸词不能代替它。
        if re.match(r"超大した[^。！？!?]*(?:ない|ません|なかっ|なく)", jp):
            positions = {i for i in positions if not cn.startswith(("超大", "超小"), i)}
        place = {"ここ": "这里|这儿", "そこ": "那里|那儿", "どこ": "哪里|哪儿"}.get(jp[1:3])
        if place and (found := re.search(place, cn)):
            pos = found.start()
            positions = {i for i in positions if not _SENTENCE_END.search(cn, min(i, pos), max(i, pos))}
    return sorted(positions)


def _context(text: str, pos: int, left: int, right: int):
    # 相邻标记不能借用彼此的修饰成分，尤其是把末项提到句首的译法。
    begin = max(pos - left, text.rfind("超", 0, pos) + 1)
    part = text[begin:pos] + " " + text[pos + 1:pos + right].partition("超")[0]
    return set(re.findall(r"[\u3400-\u9fff]", part)), set(re.findall(r"(?=([\u3400-\u9fff]{2}))", part))


def locate(cn: str, group: list[Occurrence]) -> dict[Occurrence, int]:
    """按当前中日文估计对应。优先保序；同句多枚「超」允许借邻近汉字识别倒装。"""
    cn = compact(cn)
    return {o: i for part in _forms(group) for o, i in _locate_form(cn, part).items()}


def _locate_form(cn: str, group: list[Occurrence]) -> dict[Occurrence, int]:
    positions = _candidates(cn, group)
    if not positions:
        return {}
    jp = group[0].jp
    if len(group) == 1:
        o = group[0]
        return {o: min(positions, key=lambda i: abs(i / len(cn) - o.start / len(jp)))}
    # 连续感叹不按断句拆分。等量且无需判定倒装时按原顺序对应。
    anchor = group[0].anchor
    if anchor == "あらあら" or (anchor != "超" and len(group) == len(positions)):
        return dict(zip(group, positions))

    def sentence(text, i):
        return len(_SENTENCE_END.findall(text, 0, i))

    # 长行退回保序匹配，避免组合数随重复次数爆炸。
    if max(len(group), len(positions)) > 6:
        return dict(zip(group, positions))
    js = [sentence(jp, o.start) for o in group]
    cs = [sentence(cn, i) for i in positions]
    if len(group) == len(positions):
        contexts = [_context(cn, p, 7, 11) for p in positions]
        scores = {}
        for i, o in enumerate(group):
            chars, pairs = _context(jp, o.start, 22, 8)
            for k, p in enumerate(positions):
                other, adjacent = contexts[k]
                scores[i, k] = (len(chars & other) + 2 * len(pairs & adjacent) - 2 * abs(i - k)
                                - abs(o.start / len(jp) - p / len(cn)))
        choices = (ks for ks in permutations(range(len(group)))
                   if all(js[i] == js[k] and cs[i] == cs[k] for i, k in enumerate(ks)))
        best = max(choices, key=lambda ks: sum(scores[i, k] for i, k in enumerate(ks)))
        return {o: positions[k] for o, k in zip(group, best)}

    # 缺枚或夹杂普通词。断句相同时只在对应句里分配，否则按相对位置保序。
    aligned = sentence(jp, len(jp)) == sentence(cn, len(cn))
    count = sum((Counter(js) & Counter(cs)).values()) if aligned else min(len(group), len(positions))

    def distance(i, k):
        j, c = group[i].start, positions[k]
        common = set(jp[j + 1:j + 3]) & set(cn[c + 1:c + 3])
        return abs(j / len(jp) - c / len(cn)) - 0.3 * len(common)
    choices = (list(zip(ii, kk)) for ii in combinations(range(len(group)), count)
               for kk in combinations(range(len(positions)), count))
    valid = (pairs for pairs in choices if not aligned or all(js[i] == cs[k] for i, k in pairs))
    best = min(valid, key=lambda pairs: sum(distance(i, k) for i, k in pairs), default=[])
    return {group[i]: positions[k] for i, k in best}


def _retained_subject(x: str, y: str, other: str) -> bool:
    """在两版的对应位置寻找连续底字，排除两处都出现的相同片段。"""
    for match in SequenceMatcher(None, x, y, autojunk=False).get_matching_blocks():
        common = x[match.a:match.a + match.size]
        if any(t not in other for t in re.findall(r"\w{2,}", common)):
            return True
    return False


def _left_expression(old: str, new: str, i: int, j: int, marker: str) -> bool:
    """标记移到了另一处，原表达和新修饰对象仍可分别辨认。"""
    # 发语词前后的逗号常可增删。「好啦，说到底我……」与「好啦说到底，我……」
    # 不能按短分句比较。先定位再剥标记，以免把前后的两组标点拼在一起。
    boundaries = (_SENTENCE_END, _CLAUSE_END) if marker in ("超", "力") else (_SENTENCE_END,)
    for boundary in boundaries:
        a, b = boundary.split(old), boundary.split(new)
        if len(a) != len(b) or len(a) <= 1:
            continue
        src = sum(m.end() <= i for m in boundary.finditer(old))
        dst = sum(m.end() <= j for m in boundary.finditer(new))
        if src == dst:
            continue
        # 短话题和紧接的系词仍是同一判断，如「这些，都是……」。
        if boundary is _CLAUSE_END and (re.match(r"(?:也|都|全|就|才)?是", b[dst])
                                       or a[src].endswith("的话") or b[src].endswith("的话")):
            continue
        original, replacement = a[src].replace(marker, ""), b[dst].replace(marker, "")
        if (_retained_subject(original, b[src], replacement)
                and _retained_subject(replacement, a[dst], original)):
            return True
    return False


def _reinterpreted(o: Occurrence, old: str, new: str, i: int, j: int) -> bool:
    marker = o.marker
    if o.anchor == "超":
        jp = o.jp[o.start:]
        if new.startswith("超强的", j) and not old.startswith("超强的", i) and not jp.startswith("超強"):
            return True
        # 原来标在被动动作前，改成强调程度。正常的「表现得超得意」不受影响。
        if old.startswith("超被", i) and re.search(r"(?<![觉记值懂舍获认晓显])得$", new[:j]):
            return True
        if jp.startswith(("超『", "超「")) and re.match(r"超[\u3400-\u9fff]{1,4}地", new[j:]):
            name = re.search(r"[『「][^『「』」]+[』」]", old[i:])
            if name and old.count(name[0]) == new.count(name[0]) == 1 and name[0] in new[:j]:
                return True
    return _left_expression(old, new, i, j, marker)


def _lost_at_boundary(old: str, new: str) -> bool:
    """后文相同而替换止于「力」时，检查它是否被下一个词的首字误吸收。"""
    k = 0
    while k < min(len(old), len(new)) and old[-1 - k] == new[-1 - k]:
        k += 1
    if k < 2 or not re.match(r"[气量度道][\u3400-\u9fff]", old[-k:]):
        return False
    i = 0
    while i < min(len(old), len(new)) - k and old[i] == new[i]:
        i += 1
    word = old[i:-k]
    return bool(new[i:-k] and re.fullmatch(r"[\u3400-\u9fff]+力", word)
                and word.count("力") == 1 and not _COMMON.search(word[-2:]))


def regression_hints(old: str, new: str, group: list[Occurrence]) -> list[dict]:
    """比较本次改动。原缺、补回和仅移动语序的口癖不算回退。"""
    old, new = compact(old), compact(new)
    if not group:
        return []
    if group[0].anchor == "大体":
        # 仅在比较副本上折叠，供逐枚计数、增删及落点检查共用。外部定位保留原偏移。
        old, new = (_FREMEA_FORM.sub(group[0].marker, text) for text in (old, new))
        if old == new:
            return []
    elif _CLAUSE_END.sub("", old) == _CLAUSE_END.sub("", new):
        return []
    return [hint for part in _forms(group) for hint in _compare_form(old, new, part)]


def _compare_form(old: str, new: str, group: list[Occurrence]) -> list[dict]:
    marker = group[0].marker
    # 全名自称与对方的敬称成对。只在已登记的对举中保护另一端，不扩展到普通他称。
    if (group[0].anchor == "上条当麻さん" and "海原光貴さん" in group[0].jp
            and "海原光贵先生" in old and "海原光贵先生" not in new):
        return [{"flag": "speech_regress",
                 "desc": f"{group[0].label()} 对举中的「海原光贵先生」未保留，请联看「上条当麻先生」。"}]
    # 纯增删先按改动前的实际落点判断。同一行的额外程度词不能替补被删的口癖，
    # 也不能把删掉普通词中的「力」当作跨词误切。
    if len(old) < len(new) and any(new[:m.start()] + new[m.end():] == old for m in re.finditer(marker, new)):
        return []
    before = _locate_form(old, group)
    removed = {m.start() for m in re.finditer(marker, old) if old[:m.start()] + old[m.end():] == new}
    if removed:
        # 相邻的相同标记删去一枚可能产生完全相同的文本，只提示实际减少的数量。
        possible = [o for o, pos in before.items() if pos in removed]
        if len(possible) > 1:
            return [{"flag": "speech_regress",
                     "desc": f"相邻重复的「{marker}」减少 1 枚，具体序号无法区分，请联看" +
                             "、".join(o.label() for o in possible)}]
        lost = set(possible)
    else:
        after = _locate_form(new, group)
        lost = before.keys() - after.keys()
        old_count, new_count = old.count(marker), new.count(marker)
        if len(before) == len(after) and new_count <= old_count:
            lost.update(o for o in before.keys() & after.keys()
                        if _reinterpreted(o, old, new, before[o], after[o]))
        # 原来额外出现的同形词若仍在原处，不能用来补位。
        if old_count > max(len(group), new_count):
            unused = set(_candidates(old, group)) - set(before.values())
            for a, b, size in SequenceMatcher(None, old, new, autojunk=False).get_matching_blocks():
                reserved = {b + p - a for p in unused if a <= p and p + len(marker) < a + size}
                lost.update(o for o in before.keys() & after.keys() if after[o] in reserved)
        if len(group) == 1 and not before and not after and marker == ANCHOR and _lost_at_boundary(old, new):
            lost = {group[0]}
    return [{"flag": "speech_regress",
             "desc": f"{o.label()} 旧译的「{marker}」在新译中未能对应，请核对是否丢失或改变了语义落点。"}
            for o in group if o in lost]
