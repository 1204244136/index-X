"""Frozen proofread inputs and bounded evidence packets (no semantic decisions)."""
from __future__ import annotations

import copy
import csv
import functools
import hashlib
import io
import json
import os
import re
import tempfile
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from epub_ids import book_id, header_of, work_id
from alignment_rules import TEXTUAL_IMAGE_HEADERS
from japanese_lookup import source_index, to_ruby_markup
from xhtml_text import physical_lines, strip_rt_and_tags, text_of as _xhtml_text_of

REPO_ROOT = Path(__file__).resolve().parents[1]


def to_text(fragment: str) -> str:
    """XHTML 片段 -> 纯文本，保持与 xhtml_text.text_of 同一口径。"""
    return _xhtml_text_of(fragment.encode("utf-8"))


def minimal_diff(old: str, new: str) -> tuple[str, str]:
    """剥掉公共前后缀，返回 (旧差异, 新差异)。"""
    i = 0
    while i < min(len(old), len(new)) and old[i] == new[i]:
        i += 1
    j = 0
    while j < min(len(old), len(new)) - i and old[len(old) - 1 - j] == new[len(new) - 1 - j]:
        j += 1
    return old[i:len(old) - j], new[i:len(new) - j]


REPORT_BASE = REPO_ROOT / ".cache" / "epub-work" / "proofread-review"
MANIFEST_COLUMNS = ("item_id", "commit", "work", "file", "line", "old", "new",
                    "source_grade", "effective_grade", "parent_id")
GRADES = frozenset({"spec", "tiny", "local", "rewrite"})
REVIEW_HINT_FLAGS = frozenset({"ruling_regress", "controlled_term", "speech_regress", "echo_change"})
READING_PAGE_SIZE = 30
SLICE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,159}\Z")


def _inside(path: Path, root: Path) -> bool:
    return path == root or root in path.parents


@functools.lru_cache(maxsize=32)
def _resolved_cached(raw: str) -> Path:
    return Path(raw).resolve()


def _one_drive(path: Path) -> bool:
    if any(p.casefold() == "onedrive" or p.casefold().startswith("onedrive - ")
           for p in path.parts):
        return True
    return any(value and _inside(path, _resolved_cached(value)) for value in
               (os.environ.get(name) for name in
                ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")))


def require_report_target(path: Path | str) -> Path:
    """Resolve an explicit report path; never permit book or distribution writes.

    The only repository-cache exception is a named proofread-review run. Report
    symlinks/junctions are rejected, including aliases to an otherwise safe path.
    Source/output overlap is additionally checked against explicit bases by prepare.
    """
    supplied = Path(path).absolute()
    resolved = supplied.resolve()
    for candidate in (supplied, resolved):
        cache = REPO_ROOT / ".cache"
        if _inside(candidate, cache) and not (
                _inside(candidate, REPORT_BASE) and candidate != REPORT_BASE):
            raise ValueError(f"报告禁止写入缓存书籍或缓存根目录：{path}")
        if _inside(candidate, REPO_ROOT / "EPUB") or _one_drive(candidate):
            raise ValueError(f"报告禁止写入 EPUB 或 OneDrive：{path}")
        if any(p.casefold() in {"epub", "japanese-text", "chinese-text"}
               for p in candidate.parts):
            raise ValueError(f"报告禁止写入书籍目录：{path}")
    for ancestor in (supplied, *supplied.parents):
        is_junction = getattr(ancestor, "is_junction", lambda: False)
        if ancestor.is_symlink() or is_junction():
            raise ValueError(f"报告路径不能经过符号链接或 junction：{ancestor}")
    if resolved in {REPO_ROOT, REPO_ROOT.parent, Path(resolved.anchor)}:
        raise ValueError(f"必须指定独立报告目录：{path}")
    for ancestor in (resolved, *resolved.parents):
        if (book_id(ancestor.name) or (ancestor / "META-INF" / "container.xml").is_file()
                or (ancestor / "item" / "xhtml").is_dir()):
            raise ValueError(f"报告目标位于书籍源目录：{path}")
    if ((resolved.is_dir() and any(resolved.glob("*.xhtml")))
            or (not resolved.is_dir() and any(resolved.parent.glob("*.xhtml")))):
        raise ValueError(f"报告目标是书籍源目录：{path}")
    if resolved.is_dir() and any(p.is_dir() and book_id(p.name) for p in resolved.iterdir()):
        raise ValueError(f"报告目标是书籍源目录：{path}")
    return resolved


def sha256_file(path: Path | str) -> str:
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _read_tsv(path: Path, required: tuple[str, ...]) -> list[dict]:
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            fields = reader.fieldnames or []
            if len(fields) != len(set(fields)) or not set(required) <= set(fields):
                raise ValueError(f"TSV 列名缺失或重复：{path}")
            rows = list(reader)
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"无法读取 TSV {path}：{exc}") from exc
    if any(None in row or any(value is None for value in row.values()) for row in rows):
        raise ValueError(f"TSV 数据列数不符：{path}")
    return rows


def _changes(root: Path) -> list[dict]:
    rows = _read_tsv(root / "changes.tsv",
                     ("commit", "work", "file", "line", "old", "new", "grade"))
    for index, row in enumerate(rows, 1):
        if row["grade"] not in GRADES:
            raise ValueError(f"changes.tsv 第 {index} 条 grade 无效：{row['grade']}")
    return rows


def _is_echo(root: Path) -> bool:
    if not (root / "candidates.json").is_file():
        return False
    if (root / "changes.tsv").exists():
        raise ValueError("呼应候选与校对改动必须使用独立报告目录")
    return True


def load_manifest(report_root: Path | str) -> list[dict]:
    """Reconcile immutable manifest fields with the run's original input."""
    root = require_report_target(report_root)
    if _is_echo(root):
        from proofread_echo import load_echo_manifest
        return load_echo_manifest(root)
    return _change_manifest(root, _changes(root))


def _change_manifest(root: Path, changes: list[dict]) -> list[dict]:
    manifest = _read_tsv(root / "manifest.tsv", MANIFEST_COLUMNS)
    if len(manifest) != len(changes):
        raise ValueError("manifest.tsv 与 changes.tsv 条目数不符；请建立新轮")
    for index, (item, change) in enumerate(zip(manifest, changes), 1):
        expected = {key: change[key] for key in MANIFEST_COLUMNS[1:7]}
        expected.update(item_id=f"C{index:06d}", source_grade=change["grade"])
        if any(item[key] != value for key, value in expected.items()):
            raise ValueError(f"manifest.tsv 与 changes.tsv 输入不符：C{index:06d}；请建立新轮")
        if item["effective_grade"] not in GRADES:
            raise ValueError(f"{item['item_id']} effective_grade 无效")
    return manifest


def _json_bytes(value: dict) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def write_new_artifacts(outputs: dict[Path, bytes], apply: bool = False) -> None:
    """Create a set of report artifacts exclusively, rolling back our own files.

    Preflight is identical during preview. A same-directory hard link publishes
    each fully written temporary file without replacing a concurrent writer.
    """
    for path in outputs:
        require_report_target(path)
        if path.exists():
            raise ValueError(f"产物已存在，禁止覆盖：{path}")
        if not isinstance(outputs[path], bytes):
            raise ValueError(f"产物必须预先序列化为 bytes：{path}")
    if not apply:
        return
    created: list[tuple[Path, os.stat_result]] = []
    temporary: Path | None = None
    try:
        for path, data in outputs.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="wb", dir=path.parent,
                    prefix=".proofread-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            os.link(temporary, path)
            created.append((path, path.stat()))
            temporary.unlink()
            temporary = None
    except BaseException:
        for path, original in reversed(created):
            if path.exists() and path.stat().st_ino == original.st_ino:
                path.unlink()
        raise
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def manifest_bytes(manifest: list[dict]) -> bytes:
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, MANIFEST_COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(manifest)
    return stream.getvalue().encode("utf-8")


def initialize_manifest(report_root: Path | str, *, apply: bool = False) -> dict:
    root = require_report_target(report_root)
    if _is_echo(root):
        raise ValueError("呼应候选须通过独立呼应入口初始化")
    path = root / "manifest.tsv"
    changes = _changes(root)
    if path.exists():
        manifest = _change_manifest(root, changes)
        reused = True
    else:
        manifest = []
        for index, row in enumerate(changes, 1):
            item = {key: row[key] for key in MANIFEST_COLUMNS[1:7]}
            item.update(item_id=f"C{index:06d}", source_grade=row["grade"],
                        effective_grade=row["grade"], parent_id="")
            manifest.append(item)
        write_new_artifacts({path: manifest_bytes(manifest)}, apply)
        reused = False
    return {"run_id": root.name, "manifest": str(path), "applied": bool(apply and not reused),
            "reused": reused, "stats": {"total": len(manifest),
            "grades": dict(Counter(item["effective_grade"] for item in manifest))}}


def _read_json(path: Path, *, digest: str | None = None) -> dict:
    try:
        data = path.read_bytes()
        if digest is not None and hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"冻结 {path.name} 已变化；请建立新轮")
        result = json.loads(data.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"无法读取 JSON {path}：{exc}") from exc
    if not isinstance(result, dict):
        raise ValueError(f"JSON 顶层必须是对象：{path}")
    return result


def _plan(root: Path, plan_path: Path | str | None, semantic_ids: list[str]) -> list[dict]:
    if plan_path is None:
        slices = [{"slice_id": path.stem, "item_ids": [line.strip() for line in
                   path.read_text(encoding="utf-8-sig").splitlines()
                   if line.strip() and not line.lstrip().startswith("#")]}
                  for path in sorted((root / "slices" / "ids").glob("*.txt"))]
    else:
        slices = _read_json(Path(plan_path)).get("slices")
    if not isinstance(slices, list):
        raise ValueError("计划须包含 slices 列表")
    seen_slices: set[str] = set()
    seen_ids: set[str] = set()
    for part in slices:
        if not isinstance(part, dict) or not isinstance(part.get("slice_id"), str):
            raise ValueError("切片缺少 slice_id")
        sid, ids = part["slice_id"], part.get("item_ids")
        if not SLICE_ID.fullmatch(sid) or sid.casefold() in seen_slices:
            raise ValueError(f"slice_id 无效或重复：{sid}")
        if not isinstance(ids, list) or not ids or not all(isinstance(x, str) for x in ids):
            raise ValueError(f"{sid} item_ids 必须是非空字符串列表")
        diff_lines = part.get("diff_lines")
        if diff_lines is not None and (
                not isinstance(diff_lines, int) or isinstance(diff_lines, bool) or diff_lines < 1):
            raise ValueError(f"{sid} diff_lines 必须是正整数实测值")
        duplicates = [item for item in ids if item in seen_ids]
        if len(ids) != len(set(ids)) or duplicates:
            raise ValueError(f"计划 ID 重复：{sid} {duplicates or ids}")
        seen_ids.update(ids)
        seen_slices.add(sid.casefold())
    expected = set(semantic_ids)
    if seen_ids != expected:
        raise ValueError(f"计划 ID 集合不符；漏项={sorted(expected - seen_ids)}；"
                         f"越界={sorted(seen_ids - expected)}")
    return slices


def _check_line_ruby(lines: list[str], path: Path) -> None:
    """Do not flatten multiline ruby and silently change the physical line basis."""
    for number, line in enumerate(lines, 1):
        for tag in ("ruby", "rt", "rp"):
            opens = len(re.findall(rf"<{tag}\b[^>]*>", line, re.I))
            closes = len(re.findall(rf"</{tag}\s*>", line, re.I))
            if opens != closes:
                raise ValueError(f"暂不支持跨物理行 {tag}：{path}:{number}；请提供保持行号的工作源")


def _match_new_span(cn: list[str], line: int, row: dict) -> int:
    """Verify frozen `new` against the CN source and return its physical line span.

    Accepts merged multi-line additions joined by ` ‖ ` and shifted pure-deletion
    hunks (`new == ""`) left when line reordering preserves overall alignment.
    """
    actual = to_text(cn[line - 1])
    if actual == row["new"]:
        return 1
    if " ‖ " in row["new"]:
        parts = row["new"].split(" ‖ ")
        end = line - 1 + len(parts)
        if end <= len(cn) and [to_text(cn[idx]) for idx in range(line - 1, end)] == parts:
            return len(parts)
    elif row["new"] == "" and row["old"] and actual != row["old"]:
        return 1
    raise ValueError(f"{row['item_id']} 新译与中文源实际行不符：{row['file']}:{line}；"
                     "请提供匹配输入版本的 --cn-base；跨行增删须另行对齐")


def _evidence(source: dict, header: str, lines: list[str], number: int) -> dict:
    raw = lines[number - 1]
    return {"source_id": f"jp:{header}", "file": Path(source["path"]).name,
            "seq": header, "line": number, "raw": raw,
            "plain": strip_rt_and_tags(raw), "markup": to_ruby_markup(raw)}


class EvidenceSources:
    """Read each requested source once and keep its exact physical line basis."""

    def __init__(self, jp_base: Path | str, cn_base: Path | str, headers: set[str]):
        self.indexes = {side: source_index(Path(base).resolve(), headers)
                        for side, base in (("jp", jp_base), ("cn", cn_base))}
        self.sources: dict[str, dict] = {}
        self._lines: dict[str, list[str]] = {}
        self._evidence: dict[tuple[str, int], dict] = {}

    def lines_for(self, side: str, header: str) -> list[str]:
        source_id = f"{side}:{header}"
        if source_id not in self._lines:
            path = self.indexes[side].get(header)
            if path is None:
                raise ValueError(f"缺少 {side.upper()} 配对文件：{header}")
            try:
                data = path.read_bytes()
                lines = physical_lines(data)
                _check_line_ruby(lines, path)
            except (OSError, UnicodeError) as exc:
                raise ValueError(f"无法读取源文件 {path}：{exc}") from exc
            self.sources[source_id] = {"path": str(path), "sha256": hashlib.sha256(data).hexdigest(),
                                       "line_count": len(lines)}
            self._lines[source_id] = lines
        return self._lines[source_id]

    def evidence(self, header: str, number: int) -> dict:
        key = (header, number)
        if key not in self._evidence:
            lines = self.lines_for("jp", header)
            if not 1 <= number <= len(lines):
                raise ValueError(f"日文行号越界：{header}:{number}")
            self._evidence[key] = _evidence(self.sources[f"jp:{header}"], header, lines, number)
        return self._evidence[key].copy()


@dataclass
class ReviewItems:
    """Validated source material shared by planning and freezing."""

    manifest: dict[str, dict]
    items: dict[str, dict]
    diff_lines: dict[str, int | None]
    sources: dict[str, dict]
    echo_coverage: dict | None = None


def _parse_risk_hints(raw: str, flags: list[str], item_id: str) -> list[dict]:
    """Keep review prompts separate from the evidence and context windows."""
    try:
        details = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{item_id} risk_hints 不是有效的 JSON") from exc
    allowed = REVIEW_HINT_FLAGS.intersection(flags)
    if not isinstance(details, list) or any(
            not isinstance(d, dict) or set(d) != {"flag", "desc"}
            or not isinstance(d["flag"], str) or d["flag"] not in allowed
            or not isinstance(d["desc"], str) or not d["desc"].strip() for d in details):
        raise ValueError(f"{item_id} risk_hints 格式无效或与 flags 不符")
    unique = dict.fromkeys((d["flag"], d["desc"]) for d in details)
    return [{"flag": flag, "desc": desc} for flag, desc in unique]


def _change_item(row: dict, change: dict, sources: EvidenceSources, context: int) -> dict:
    item_id = row["item_id"]
    header = header_of(row["file"])
    jp, cn = sources.lines_for("jp", header), sources.lines_for("cn", header)
    is_textual_image = header in TEXTUAL_IMAGE_HEADERS
    if len(jp) != len(cn) and not is_textual_image:
        jp_name = Path(sources.sources["jp:" + header]["path"]).name
        raise ValueError(f"配对行数不齐 {row['file']} / {jp_name}："
                         f"CN={len(cn)} JP={len(jp)} 差值(CN-JP)={len(cn) - len(jp):+d}")
    try:
        line = int(row["line"])
    except ValueError as exc:
        raise ValueError(f"{item_id} 行号无效：{row['line']}") from exc
    if line < 1 or line > len(cn):
        raise ValueError(f"{item_id} 行号越界：{line} / {len(cn)}")
    span = _match_new_span(cn, line, row)
    neighbors = []
    if is_textual_image:
        evidence = [sources.evidence(header, n) for n in range(1, len(jp) + 1)]
    else:
        evidence = [sources.evidence(header, n) for n in range(line, line + span)]
        if row["new"] == "" and row["old"] and to_text(cn[line - 1]) != "":
            evidence[0]["cn"] = strip_rt_and_tags(cn[line - 1])
        for n in range(max(1, line - context), min(len(jp), line + span - 1 + context) + 1):
            if not line <= n < line + span:
                neighbors.append(dict(sources.evidence(header, n), cn=strip_rt_and_tags(cn[n - 1])))
    item = {"item_id": item_id, "file": row["file"], "work": row["work"],
            "seq": header, "line": line, "grade": row["effective_grade"],
            "flags": [x for x in change.get("flags", "").split(",") if x],
            "old": row["old"], "new": row["new"], "evidence": evidence, "context": neighbors}
    if change.get("risk_hints"):
        item["risk_hints"] = _parse_risk_hints(change["risk_hints"], item["flags"], item_id)
    return item


def build_review_items(report_root: Path | str, *, jp_base: Path | str, cn_base: Path | str,
                       context: int = 1) -> ReviewItems:
    """Build expanded items once, independent of the eventual slice boundaries."""
    root = require_report_target(report_root)
    if type(context) is not int or context not in (0, 1):
        raise ValueError("context 只支持 0 或 1")
    for base in (Path(jp_base).resolve(), Path(cn_base).resolve()):
        if _inside(root, base) or _inside(base, root):
            raise ValueError(f"报告与只读源目录重叠：{root} / {base}")
    if _is_echo(root):
        from proofread_echo import build_echo_items
        return ReviewItems(*build_echo_items(root, jp_base=jp_base, cn_base=cn_base, context=context))
    changes = _changes(root)
    manifest = _change_manifest(root, changes)
    selected = [(row, change) for row, change in zip(manifest, changes) if row["effective_grade"] != "spec"]
    headers = set()
    diff_lines = {}
    for row, change in selected:
        iid = row["item_id"]
        header = header_of(row["file"])
        if not header or work_id(row["file"]) != row["work"].upper():
            raise ValueError(f"{iid} 文件表头与作品号不符：{row['file']} / {row['work']}")
        headers.add(header)
        value = change.get("diff_lines", "")
        if value and not re.fullmatch(r"[1-9][0-9]*", value):
            raise ValueError(f"{iid} diff_lines 必须是正整数实测值")
        diff_lines[iid] = int(value) if value else None
    sources = EvidenceSources(jp_base, cn_base, headers)
    items = {row["item_id"]: _change_item(row, change, sources, context) for row, change in selected}
    return ReviewItems({row["item_id"]: row for row in manifest}, items, diff_lines, sources.sources)


def reading_chars(run_id: str, slice_id: str, items: list[dict]) -> int:
    """Count the same plain-text pages the standard reading workflow presents."""
    return sum(len(render_packet({"run_id": run_id, "slice_id": slice_id, "total": len(items),
                                  "page": start // READING_PAGE_SIZE + 1,
                                  "items": items[start:start + READING_PAGE_SIZE]}))
               for start in range(0, len(items), READING_PAGE_SIZE))


def diff_budget(items: list[dict], diffs: dict[str, int | None]) -> tuple[int | None, int, int]:
    """Return exact count, lower bound and estimate without discarding measured rows."""
    counts = [diffs[item["item_id"]] for item in items]
    known = sum(value for value in counts if value is not None)
    unknown = counts.count(None)
    return (None if unknown else known, known + unknown, known + 2 * unknown)


_JP_FIELDS = ("source_id", "file", "seq", "line", "raw", "plain", "markup")


def _encode_packet(run_id: str, slice_id: str, items: list[dict]) -> bytes:
    """Intern Japanese lines within a slice. Each ID keeps its own ordered windows."""
    rows = []
    indexes = {}

    def reference(row: dict) -> int | dict:
        key = (row["source_id"], row["line"])
        if key not in indexes:
            indexes[key] = len(rows)
            rows.append({field: row[field] for field in _JP_FIELDS})
        extra = {k: v for k, v in row.items() if k not in _JP_FIELDS}
        return dict(extra, ref=indexes[key]) if extra else indexes[key]

    packed = [dict(item, evidence=[reference(row) for row in item["evidence"]],
                   context=[reference(row) for row in item["context"]]) for item in items]
    data = {"schema_version": 2, "run_id": run_id, "slice_id": slice_id,
            "rows": rows, "items": packed}
    return (json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def packet_chars(run_id: str, slice_id: str, items: list[dict]) -> int:
    """Measure the independent storage limit using exactly the frozen encoding."""
    return len(_encode_packet(run_id, slice_id, items).decode("utf-8"))


def _expand_packet(packet: dict, context: int) -> dict:
    """Resolve only the rows referenced by each ID, never expose the full row pool."""
    rows = packet.pop("rows", None)
    if not isinstance(rows, list) or any(
            not isinstance(row, dict) or set(row) != set(_JP_FIELDS)
            or not isinstance(row["seq"], str) or row["source_id"] != f"jp:{row['seq']}"
            or type(row["line"]) is not int or row["line"] < 1 for row in rows):
        raise ValueError("冻结 packet 证据表无效")

    def expand(ref: int | dict) -> dict:
        extra = {}
        if isinstance(ref, dict):
            extra = {key: value for key, value in ref.items() if key != "ref"}
            if any(key in _JP_FIELDS for key in extra):
                raise ValueError("冻结 packet 引用不得重写日文证据")
            ref = ref.get("ref")
        if type(ref) is not int or not 0 <= ref < len(rows):
            raise ValueError("冻结 packet 证据索引越界或无效")
        return {**rows[ref], **extra}

    for item in packet["items"]:
        for window in ("evidence", "context"):
            if not isinstance(item.get(window), list):
                raise ValueError(f"冻结 packet {window} 窗口无效")
            item[window] = [expand(ref) for ref in item[window]]
        anchors = [(row["seq"], row["line"]) for row in item["evidence"]]
        if item.get("grade") != "echo" and item.get("seq") not in TEXTUAL_IMAGE_HEADERS:
            line = item.get("line")
            if (type(line) is not int or not anchors
                    or anchors != [(item.get("seq"), line + i) for i in range(len(anchors))]):
                raise ValueError("冻结 packet 证据越出本条位置")
        allowed = {(seq, n + delta) for seq, n in anchors for delta in (-1, 1)} if context else set()
        if any((row["seq"], row["line"]) not in allowed for row in item["context"]):
            raise ValueError("冻结 packet 邻行越出本条窗口")
    return packet


def prepare_session(report_root: Path | str, *, jp_base: Path | str, cn_base: Path | str,
                    plan_path: Path | str | None = None, max_input_chars: int = 60000,
                    max_files: int = 3, context: int = 1, apply: bool = False,
                    max_packet_chars: int | None = None, write_plan: bool = False) -> dict:
    """Freeze an explicit plan after checking ownership, sources and per-slice budgets."""
    root = require_report_target(report_root)
    for name, value in (("max_input_chars", max_input_chars), ("max_files", max_files),
                        ("max_packet_chars", max_packet_chars)):
        if name == "max_packet_chars" and value is None:
            continue
        if type(value) is not int or value < 1:
            raise ValueError(f"{name} 必须是正整数")
    if (root / "session.json").exists():
        raise ValueError("session.json 已存在，禁止覆盖；输入变化请建立新轮")
    review = build_review_items(root, jp_base=jp_base, cn_base=cn_base, context=context)
    slices = _plan(root, plan_path, list(review.items))
    packets: dict[Path, bytes] = {}
    frozen_slices = []
    warnings = []
    for part in slices:
        sid, ids = part["slice_id"], part["item_ids"]
        items = [review.items[iid] for iid in ids]
        files = {row["seq"] for item in items for row in item["evidence"]}
        files.update(item["seq"] for item in items)
        diff_lines = part.get("diff_lines")
        actual, minimum, estimate = diff_budget(items, review.diff_lines)
        if actual is not None:
            if diff_lines is not None and actual != diff_lines:
                raise ValueError(f"{sid} 计划 diff_lines={diff_lines} 与实测合计 {actual} 不符")
            diff_lines = actual
        if len(ids) > 150 or len(files) > max_files or max(minimum, diff_lines or 0) > 400:
            raise ValueError(f"{sid} 超出切片硬边界：{len(ids)} 条/{len(files)} 文件/"
                             f"实测 {diff_lines if diff_lines is not None else '未知'}、至少 {minimum} diff 行")
        if diff_lines is not None and diff_lines < minimum:
            raise ValueError(f"{sid} 计划 diff_lines={diff_lines} 低于实测与未知行数下界 {minimum}")
        if diff_lines is None:
            warnings.append(f"{sid} 未提供完整 diff_lines 实测值，约 {estimate} 行仅为估计；"
                            "Lead 仍须核对原始 diff 不超过 400 行")
        input_chars = reading_chars(root.name, sid, items)
        if input_chars > max_input_chars:
            raise ValueError(f"{sid} 输入 {input_chars} 字符超过预算 {max_input_chars}；"
                             "请由 Lead 调整语义边界或说明依据后显式调整预算，不自动拆片")
        data = _encode_packet(root.name, sid, items)
        packet_chars = len(data.decode("utf-8"))
        if max_packet_chars is not None and packet_chars > max_packet_chars:
            raise ValueError(f"{sid} 取证包 {packet_chars} 字符超过预算 {max_packet_chars}")
        relative = f"slices/packets/{sid}.json"
        packets[root / relative] = data
        frozen_slices.append({"slice_id": sid, "item_ids": ids, "packet": relative,
                              "sha256": hashlib.sha256(data).hexdigest(), "input_chars": input_chars,
                              "packet_chars": packet_chars, "file_count": len(files),
                              "diff_lines": diff_lines, "diff_lines_min": minimum,
                              "diff_lines_estimate": estimate})
    echo = _is_echo(root)
    session = {"schema_version": 2, "run_id": root.name, "kind": "E" if echo else "C",
               "manifest_sha256": sha256_file(root / "manifest.tsv"),
               "source_files": review.sources, "slices": frozen_slices,
               "spec_ids": [iid for iid, row in review.manifest.items() if row["effective_grade"] == "spec"],
               "context": context, "max_input_chars": max_input_chars, "reading_page_size": READING_PAGE_SIZE,
               "max_packet_chars": max_packet_chars, "max_files": max_files, "warnings": warnings,
               "diff_budget_verified": all(part["diff_lines"] is not None for part in frozen_slices),
               "diff_lines_estimate": "保留实测行数，未知项每条按 2 行估计；不代替原始 diff 行数核查"}
    if echo:
        session["candidates_sha256"] = sha256_file(root / "candidates.json")
        session["echo_coverage"] = review.echo_coverage
    else:
        session["changes_sha256"] = sha256_file(root / "changes.tsv")
    if write_plan:
        from proofread_planning import plan_artifacts
        packets.update(plan_artifacts(root, session, slices, items_by_id=review.items))
    packets[root / "session.json"] = _json_bytes(session)
    packets[root / "session.sha256"] = (
        hashlib.sha256(packets[root / "session.json"]).hexdigest() + "\n").encode("ascii")
    write_new_artifacts(packets, apply)
    return dict(session, applied=apply, session_path=str(root / "session.json"))


def _require_verified_child(verified_root: Path, rel_parts: tuple[str, ...]) -> Path:
    """Validate a relative path inside an already-verified report directory without re-walking ancestors."""
    current = verified_root
    for part in rel_parts:
        if not part or part in (".", "..") or "/" in part or "\\" in part:
            raise ValueError(f"报告子路径无效：{part!r}")
        current = current / part
        is_junction = getattr(current, "is_junction", lambda: False)
        if current.is_symlink() or is_junction():
            raise ValueError(f"报告路径不能经过符号链接或 junction：{current}")
    resolved = current.resolve()
    if not _inside(resolved, verified_root):
        raise ValueError("packet 路径逃逸报告目录")
    return resolved


def _packet_path(root: Path, part: dict, *, packets_dir: Path | None = None) -> Path:
    sid = part.get("slice_id", "")
    if not isinstance(sid, str) or not SLICE_ID.fullmatch(sid):
        raise ValueError("冻结 session 的 slice_id 无效")
    if part.get("packet") != f"slices/packets/{sid}.json":
        raise ValueError(f"冻结 packet 路径无效：{sid}")
    if packets_dir is not None:
        return _require_verified_child(packets_dir, (f"{sid}.json",))
    path = require_report_target(root / part["packet"])
    if not _inside(path, root):
        raise ValueError("packet 路径逃逸报告目录")
    return path


@dataclass
class LoadedReview:
    """A verified snapshot for one command, never cached across invocations."""

    session: dict
    manifest: dict[str, dict]
    packets: dict[str, dict]

    def packet(self, slice_id: str) -> dict:
        if slice_id not in self.packets:
            raise ValueError(f"未知 slice_id：{slice_id}")
        return self.packets[slice_id]


def load_review(report_root: Path | str, *, verify_sources: bool = True) -> LoadedReview:
    root = require_report_target(report_root)
    try:
        digest = (root / "session.sha256").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError) as exc:
        raise ValueError("缺少有效 session.sha256 封存摘要；请建立新轮") from exc
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("冻结 session.json 已变化；请建立新轮")
    session = _read_json(root / "session.json", digest=digest)
    version = session.get("schema_version")
    if type(version) is not int or version not in (1, 2) or session.get("run_id") != root.name:
        raise ValueError("session 版本或 run_id 无效")
    kind = session.get("kind", "C" if version == 1 else None)
    if kind not in ("C", "E") or (kind == "E") != _is_echo(root) or (version == 1 and kind != "C"):
        raise ValueError("冻结会话输入类型已变化；请建立新轮")
    original = ("candidates.json", "candidates_sha256") if kind == "E" else ("changes.tsv", "changes_sha256")
    for filename, key in (("manifest.tsv", "manifest_sha256"), original):
        if not (root / filename).is_file() or sha256_file(root / filename) != session.get(key):
            raise ValueError(f"冻结 {filename} 已变化；请建立新轮")
    manifest = load_manifest(root)
    slices = session.get("slices")
    sources = session.get("source_files")
    if not isinstance(slices, list) or not isinstance(sources, dict):
        raise ValueError("session 的 slices/source_files 格式无效")
    seen = set()
    seen_ids: list[str] = []
    packets = {}
    packets_dir = _require_verified_child(root, ("slices", "packets")) if slices else None
    for part in slices:
        if not isinstance(part, dict):
            raise ValueError("冻结切片格式无效")
        path = _packet_path(root, part, packets_dir=packets_dir)
        if part["slice_id"].casefold() in seen:
            raise ValueError("冻结 slice_id 重复")
        seen.add(part["slice_id"].casefold())
        ids = part.get("item_ids")
        if not isinstance(ids, list) or not ids or not all(isinstance(item, str) for item in ids):
            raise ValueError(f"冻结切片 item_ids 无效：{part['slice_id']}")
        seen_ids.extend(ids)
        if not isinstance(part.get("sha256"), str):
            raise ValueError(f"冻结 packet 已变化：{path}；请建立新轮")
        packet = _read_json(path, digest=part["sha256"])
        if (packet.get("schema_version") != version or packet.get("run_id") != session["run_id"]
                or packet.get("slice_id") != part["slice_id"]
                or not isinstance(packet.get("items"), list)
                or not all(isinstance(item, dict) for item in packet["items"])
                or [item.get("item_id") for item in packet["items"]] != ids):
            raise ValueError(f"packet 标识或 ID 与冻结计划不符：{part['slice_id']}")
        packets[part["slice_id"]] = _expand_packet(packet, session.get("context")) if version == 2 else packet
    expected = {item["item_id"] for item in manifest if item["effective_grade"] != "spec"}
    spec = [item["item_id"] for item in manifest if item["effective_grade"] == "spec"]
    if len(seen_ids) != len(set(seen_ids)) or set(seen_ids) != expected or session.get("spec_ids") != spec:
        raise ValueError("冻结计划的语义/规范 ID 归属漏项、重复或越界")
    if verify_sources:
        for source_id, source in sources.items():
            if (not isinstance(source_id, str) or not source_id.startswith(("jp:", "cn:"))
                    or not isinstance(source, dict) or not isinstance(source.get("path"), str)
                    or not isinstance(source.get("line_count"), int)):
                raise ValueError(f"冻结 source 格式无效：{source_id}")
            path = Path(source["path"])
            if not path.is_file() or sha256_file(path) != source.get("sha256"):
                raise ValueError(f"冻结源文件已变化或缺失：{source_id} {path}；请建立新轮")
    return LoadedReview(session, {row["item_id"]: row for row in manifest}, packets)


def load_session(report_root: Path | str, *, verify_sources: bool = True) -> dict:
    return load_review(report_root, verify_sources=verify_sources).session


def load_packet(report_root: Path | str, slice_id: str, *, verify_sources: bool = True) -> dict:
    return load_review(report_root, verify_sources=verify_sources).packet(slice_id)


def source_context(report_root: Path | str, slice_id: str, item_id: str, *, radius: int = 2,
                   endpoint: int = 1) -> dict:
    """Read an item-specific larger window from the unchanged frozen source pair.

    The caller may save this as a new immutable supplement. It does not mutate
    the original packet or grant access to other items or arbitrary source lines.
    """
    if not isinstance(radius, int) or isinstance(radius, bool) or not 1 <= radius <= 10:
        raise ValueError("radius 必须是 1..10 的整数")
    review = load_review(report_root)
    packet = review.packet(slice_id)
    item = next((item for item in packet["items"] if item["item_id"] == item_id), None)
    if item is None:
        raise ValueError(f"请求 ID 不属于本片：{item_id}")
    session = review.session
    echo = item["grade"] == "echo"
    if type(endpoint) is not int or not 1 <= endpoint <= (len(item["evidence"]) if echo else 1):
        raise ValueError("endpoint 必须为本条有效端点序号（从 1 开始）")
    anchor = item["evidence"][endpoint - 1] if echo else item
    header, line = anchor["seq"], anchor["line"]
    cn_line = anchor.get("cn_line", line)
    source_files = session.get("source_files") or {}
    pair: dict[str, dict] = {}
    for key in (f"jp:{header}", f"cn:{header}"):
        if key not in source_files:
            raise ValueError(f"冻结会话缺少源文件记录：{key}")
        pair[key] = source_files[key]
    lines = {}
    for key, source in pair.items():
        data = Path(source["path"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != source["sha256"]:
            raise ValueError(f"冻结源文件读取时变化：{key}；请建立新轮")
        lines[key] = physical_lines(data)
        if len(lines[key]) != source["line_count"]:
            raise ValueError(f"冻结源行数不符：{key}")
    jp, cn = lines[f"jp:{header}"], lines[f"cn:{header}"]
    if not 1 <= line <= len(jp) or not 1 <= cn_line <= len(cn):
        raise ValueError(f"行号越界：{header}:{line}")
    neighbors = []
    for delta in range(-radius, radius + 1):
        number, cn_number = line + delta, cn_line + delta
        if not delta or not 1 <= number <= len(jp) or not 1 <= cn_number <= len(cn):
            continue
        row = _evidence(pair[f"jp:{header}"], header, jp, number)
        row["cn"] = strip_rt_and_tags(cn[cn_number - 1])
        if echo:
            row.update(cn_file=anchor["cn_file"], cn_line=cn_number)
        neighbors.append(row)
    result = {"schema_version": 1, "run_id": packet["run_id"], "slice_id": slice_id,
              "item_id": item_id, "radius": radius, "source_files": copy.deepcopy(pair),
              "evidence": [_evidence(pair[f"jp:{header}"], header, jp, line)],
              "context": neighbors}
    if echo:
        result["endpoint"] = endpoint
        result["evidence"][0].update(cn_file=anchor["cn_file"], cn_line=cn_line,
                                     cn=strip_rt_and_tags(cn[cn_line - 1]))
    return result


def read_packet(report_root: Path | str, slice_id: str, *, item_ids: list[str] | None = None,
                flag: str | None = None, page: int = 1, page_size: int = 10,
                context: int = 1) -> dict:
    if context not in (0, 1) or isinstance(context, bool):
        raise ValueError("context 只支持 0 或 1")
    if any(not isinstance(value, int) or isinstance(value, bool) or value < 1
           for value in (page, page_size)):
        raise ValueError("page/page_size 必须是正整数")
    packet = load_packet(report_root, slice_id)
    items = packet["items"]
    if item_ids is not None:
        if not isinstance(item_ids, list) or not all(isinstance(x, str) for x in item_ids):
            raise ValueError("item_ids 必须是字符串列表")
        outside = set(item_ids) - {item["item_id"] for item in items}
        if outside:
            raise ValueError(f"请求 ID 不属于本片：{sorted(outside)}")
        selected = set(item_ids)
        items = [item for item in items if item["item_id"] in selected]
    if flag is not None:
        items = [item for item in items if flag in item["flags"]]
    total = len(items)
    items = copy.deepcopy(items[(page - 1) * page_size:page * page_size])
    if context == 0:
        for item in items:
            item["context"] = []
    return {"run_id": packet["run_id"], "slice_id": slice_id, "items": items,
            "total": total, "page": page, "page_size": page_size,
            "pages": (total + page_size - 1) // page_size}


def scaffold_decisions(report_root: Path | str, slice_id: str, *,
                       output_path: Path | str | None = None,
                       attempt: int = 1, apply: bool = False) -> dict:
    """为指定切片生成按分配顺序排列的决策 JSON 草稿，判定和理由均留空。"""
    if type(attempt) is not int or attempt not in (1, 2):
        raise ValueError("attempt 必须为整数 1 或 2")
    root = require_report_target(report_root)
    packet = load_packet(root, slice_id)
    if output_path is None:
        target = root / "slices" / "decisions" / f"{slice_id}.a{attempt}.json"
    else:
        target = require_report_target(output_path)
        if not _inside(target, root):
            raise ValueError("草稿输出路径必须位于本轮报告目录")
    template = {
        "items": [
            {
                "item_id": item["item_id"],
                "decision": "",
                "reason": "",
                "proposed_cn": None,
                "original_fix": None,
            }
            for item in packet["items"]
        ],
        "discoveries": [],
    }
    write_new_artifacts({target: _json_bytes(template)}, apply=apply)
    return {"output": str(target), "applied": bool(apply), "items": len(template["items"])}


@functools.lru_cache(maxsize=2)
def _default_ruling_rules(rulings_path: str) -> tuple[list[tuple[str, str, str]], list[dict]]:
    from audit_risk import load_ruling_anchor_rules, load_ruling_terms
    return load_ruling_terms(rulings_path), load_ruling_anchor_rules(rulings_path)


def _legacy_risk_hints(item: dict) -> list[dict]:
    """Reconstruct the two rule-based prompts for packets predating frozen hints."""
    from audit_risk import audit_risk_details
    jp_plain = " ".join(ev.get("plain", "") for ev in item.get("evidence") or () if ev.get("plain"))
    ruling_terms, ruling_anchors = _default_ruling_rules(
        str(REPO_ROOT / "docs" / "translation-name-rulings.md")
    )
    return audit_risk_details(
        item.get("old", ""),
        item.get("new", ""),
        jp_plain,
        extra_terms=ruling_terms,
        ruling_anchors=ruling_anchors,
    )


def _render_risk_hints(item: dict) -> list[str]:
    if item.get("grade") == "echo" or not REVIEW_HINT_FLAGS.intersection(item.get("flags") or ()):
        return []
    details = item["risk_hints"] if "risk_hints" in item else _legacy_risk_hints(item)
    return list(dict.fromkeys(f"风险提示: [{d['flag']}] {d['desc']}" for d in details
                              if d["flag"] in REVIEW_HINT_FLAGS))


def render_packet(data: dict) -> str:
    """Render a read_packet result without inferring or filling any decisions."""
    lines = [f"run_id={data['run_id']} slice_id={data['slice_id']} "
             f"page={data.get('page', 1)} total={data.get('total', len(data['items']))}"]
    page_targets: dict[tuple[str, int], str] = {}
    page_neighbors: dict[tuple[str, int], str] = {}
    for item in data["items"]:
        iid = item["item_id"]
        line = item["line"]
        page_targets[(item["file"], line)] = iid
        if "seq" in item:
            page_targets[(item["seq"], line)] = iid
        h = header_of(item.get("file", ""))
        if h:
            page_targets[(h, line)] = iid
        for ev in item.get("evidence", []):
            if "file" in ev:
                page_targets[(ev["file"], ev["line"])] = iid

    for item in data["items"]:
        lines.extend(["", f"[{item['item_id']}] {item['file']}:{item['line']} "
                      f"grade={item['grade']} flags={','.join(item['flags'])}"])
        lines.extend(_render_risk_hints(item))
        if item["grade"] == "echo":
            lines.append(f"呼应候选依据: {item['basis']}")
            if item["unresolved"]:
                lines.append("出处未定位，须补查")
        else:
            lines.extend([f"旧译: {item['old']}", f"新译: {item['new']}"])
        if item.get("grade") in ("tiny", "local") and item.get("old") != item.get("new"):
            mo, mn = minimal_diff(item["old"], item["new"])
            lines.append(f"差异: [{mo}] -> [{mn}]")
        for evidence in item["evidence"]:
            lines.extend([f"日文 {evidence['file']}:{evidence['line']}",
                          f"底字: {evidence['plain']}"])
            if evidence.get("markup") != evidence.get("plain"):
                lines.append(f"注音: {evidence['markup']}")
            if "cn_file" in evidence:
                lines.append(f"中文 {evidence['cn_file']}:{evidence.get('cn_line', evidence['line'])} "
                             f"{evidence['cn']}")
            elif "cn" in evidence:
                lines.append(f"当前中文: {evidence['cn']}")
        for neighbor in item["context"]:
            n_file = neighbor.get("file", "")
            n_line = neighbor.get("line")
            other_id = (page_targets.get((n_file, n_line))
                        or page_targets.get((neighbor.get("seq", ""), n_line))
                        or page_targets.get((header_of(n_file), n_line)))
            if other_id:
                lines.append(f"邻接 {n_file}:{n_line} -> 见本页 [{other_id}]")
            elif (n_file, n_line) in page_neighbors:
                lines.append(f"邻接 {n_file}:{n_line} -> 见本页 [{page_neighbors[n_file, n_line]}] 的邻接")
            else:
                page_neighbors[n_file, n_line] = item["item_id"]
                lines.extend([f"邻接 {n_file}:{n_line}",
                              f"JP: {neighbor.get('markup') or neighbor['plain']}",
                              f"CN: {neighbor['cn']}"])
    return "\n".join(lines) + "\n"
