"""Convert the seven echo detector outputs to independent E review items."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from alignment_rules import (
    MANUAL_ALIGNMENT_HEADERS, NON_PAIR_WORK_IDS, PAIR_RULES, TEXTUAL_IMAGE_HEADERS,
)
from epub_ids import header_of, is_packaging_header, work_id
from proofread_packets import (
    MANIFEST_COLUMNS, EvidenceSources, _json_bytes, _read_tsv, manifest_bytes,
    require_report_target, sha256_file, write_new_artifacts,
)
from xhtml_structure import pair_structure_problems
from xhtml_text import strip_rt_and_tags, text_of_without_ruby


KINDS = ("frag", "pairs", "quotes", "short", "term", "pattern", "clause")


def candidate_rows(rows: list[dict], report: dict) -> list[dict]:
    """Retain one item per Markdown candidate, including all group members."""
    result = []

    def add(kind: str, basis: str, members) -> None:
        ends = [{key: row[key] for key in ("file", "line", "jp", "cn")} for row in members]
        result.append({"kind": kind, "basis": basis, "endpoints": ends})

    for fragment, members, classification in report["frag"]:
        add("frag", f"片段多译〔{classification}〕{fragment}", members)
    for left, right, ratio in report["pairs"]:
        add("pairs", f"同源复现 r={ratio:.3f}", [left, right])
    for entry in report["quotes"]:
        hits = entry["hits"]
        relations = "、".join(
            ("跨卷 " if hit.get("cross_book") else "") + hit["relation"] +
            f"〔{hit['cn_class']}〕" + hit.get("fragment", "") for hit in hits)
        add("quotes", f"{entry['kind']}「{entry['quote']}」 {relations or '机检未定位出处'}",
            [entry["src"], *(hit["row"] for hit in hits)])
    for entry in report.get("short", []):
        add("short", f"短平行句〔{entry['kind']}〕r={entry['ratio']:.3f}",
            [entry["left"], entry["right"]])
    for entry in report.get("term", []):
        variants = "／".join(v["cn"] for v in entry["variants"])
        add("term", f"术语多译 {entry['term']} → {variants}",
            [rows[index] for index in sorted(entry["lines"])])
    for entry in report.get("pattern", []):
        add("pattern", f"模式复述 {entry['span']}〔{entry['relation']}／{entry['evidence']}〕",
            [entry["left"], entry["right"]])
    for entry in report.get("clause", []):
        add("clause", f"子句跨缝 {entry['display']}", [entry["left"], entry["right"]])
    return result


def write_candidates(path: Path, data: dict, *, apply: bool) -> None:
    """Never replace an earlier run, including a C session in the same folder."""
    target = require_report_target(path)
    if target.suffix.lower() != ".json":
        raise ValueError("--candidates 需要 .json 文件路径")
    if any((target.parent / name).exists() for name in ("manifest.tsv", "changes.tsv", "session.json")):
        raise ValueError("呼应清单须使用新的独立报告目录")
    write_new_artifacts({target: _json_bytes(data)}, apply)


def _endpoints(candidate: dict) -> list[dict]:
    return candidate["endpoints"] + candidate.get("additional_endpoints", [])


def _header(endpoint: dict) -> str:
    filename = endpoint.get("file")
    if (not isinstance(filename, str) or Path(filename).name != filename
            or not filename.lower().endswith(".xhtml")):
        raise ValueError("呼应端点须给完整中文 XHTML 文件名")
    seq = header_of(filename)
    if (not seq or is_packaging_header(seq) or work_id(filename) in NON_PAIR_WORK_IDS
            or seq in MANUAL_ALIGNMENT_HEADERS or seq in TEXTUAL_IMAGE_HEADERS or seq in PAIR_RULES):
        raise ValueError(f"呼应端点无可靠同行配对：{filename}")
    if type(endpoint.get("line")) is not int or endpoint["line"] < 1:
        raise ValueError(f"呼应端点行号无效：{filename}")
    return seq


def _parse(data: bytes) -> tuple[dict, list[dict]]:
    doc = json.loads(data.decode("utf-8-sig"))
    if (not isinstance(doc, dict) or doc.get("schema_version") != 1
            or not isinstance(doc.get("candidates"), list)
            or not isinstance(doc.get("source_files"), dict)
            or not isinstance(doc.get("coverage"), dict)):
        raise ValueError("呼应输入须为 check_echo --candidates 生成的候选 JSON")
    coverage = doc["coverage"]
    if type(coverage.get("paired_rows")) is not int or coverage["paired_rows"] <= 0:
        raise ValueError("呼应检查零覆盖，无法开始验收")
    files = doc["source_files"]
    if not files:
        raise ValueError("呼应检索未提供来源版本")
    for key, source in files.items():
        side, _, seq = key.partition(":")
        if (side not in ("jp", "cn") or not seq or not isinstance(source, dict)
                or not isinstance(source.get("file"), str) or header_of(source["file"]) != seq
                or not isinstance(source.get("sha256"), str)
                or not re.fullmatch("[a-f0-9]{64}", source["sha256"])
                or type(source.get("line_count")) is not int or source["line_count"] < 0
                or f"cn:{seq}" not in files or f"jp:{seq}" not in files):
            raise ValueError(f"呼应检索来源版本无效：{key}")
    manifest = []
    for index, candidate in enumerate(doc["candidates"], 1):
        iid = f"E{index:06d}"
        if (not isinstance(candidate, dict) or candidate.get("kind") not in KINDS
                or not isinstance(candidate.get("basis"), str) or not candidate["basis"].strip()
                or not isinstance(candidate.get("endpoints"), list)
                or not isinstance(candidate.get("additional_endpoints", []), list)
                or len(candidate["endpoints"]) < (1 if candidate["kind"] == "quotes" else 2)):
            raise ValueError(f"{iid} 呼应候选类型、依据或端点不完整")
        seen = set()
        for n, end in enumerate(_endpoints(candidate)):
            if not isinstance(end, dict):
                raise ValueError(f"{iid} 呼应端点必须是对象")
            seq = _header(end)
            key = (seq, end["line"])
            if key in seen:
                raise ValueError(f"{iid} 呼应端点重复：{key}")
            seen.add(key)
            if n < len(candidate["endpoints"]):
                for side in ("jp", "cn"):
                    if not isinstance(end.get(side), str) or f"{side}:{seq}" not in files:
                        raise ValueError(f"{iid} 缺少 {side} 原句或来源版本：{seq}")
            elif set(end) != {"file", "line"}:
                raise ValueError(f"{iid} additional_endpoints 只填 file、line，原句从双语源提取")
        first = candidate["endpoints"][0]
        manifest.append(dict(item_id=iid, commit="", work=work_id(first["file"]),
                             file=first["file"], line=str(first["line"]), old="", new="",
                             source_grade="echo", effective_grade="echo", parent_id=""))
    return doc, manifest


def _load(root: Path) -> tuple[dict, list[dict]]:
    data = require_report_target(root / "candidates.json").read_bytes()
    digest = require_report_target(root / "candidates.sha256").read_text(encoding="ascii").strip()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError("候选输入已变化，请建立新轮")
    doc, manifest = _parse(data)
    if _read_tsv(root / "manifest.tsv", MANIFEST_COLUMNS) != manifest:
        raise ValueError("manifest.tsv 与呼应候选不符，请建立新轮")
    return doc, manifest


def load_echo_manifest(root: Path) -> list[dict]:
    return _load(root)[1]


def initialize_echo_manifest(report_root: Path | str, candidates_path: Path | str, *,
                             apply: bool = False) -> dict:
    """Freeze detector input and any explicitly supplied additional endpoints."""
    root = require_report_target(report_root)
    if (root / "changes.tsv").exists():
        raise ValueError("呼应候选与校对改动必须使用独立报告目录")
    target = require_report_target(root / "candidates.json")
    data = Path(candidates_path).read_bytes()
    if target.exists() and target.read_bytes() != data:
        raise ValueError("本轮已存在不同的呼应候选，请建立新轮")
    manifest_path = root / "manifest.tsv"
    reused = manifest_path.exists()
    if reused:
        doc, manifest = _load(root)
    else:
        doc, manifest = _parse(data)
        outputs = {manifest_path: manifest_bytes(manifest),
                   root / "candidates.sha256": (hashlib.sha256(data).hexdigest() + "\n").encode("ascii")}
        if not target.exists():
            outputs[target] = data
        write_new_artifacts(outputs, apply)
    unresolved = [row["item_id"] for row, entry in zip(manifest, doc["candidates"])
                  if len(_endpoints(entry)) == 1]
    return {"run_id": root.name, "manifest": str(manifest_path), "applied": apply and not reused,
            "reused": reused, "stats": {"total": len(manifest), "grades": {"echo": len(manifest)}},
            "coverage": doc["coverage"], "unresolved": unresolved}


def build_echo_items(root: Path, *, jp_base: Path | str, cn_base: Path | str,
                     context: int = 1) -> tuple[dict, dict, dict, dict, dict]:
    """Resolve every endpoint against its own aligned file pair before dispatch."""
    doc, manifest = _load(root)
    endpoints = {header_of(end["file"]) for entry in doc["candidates"] for end in _endpoints(entry)}
    headers = {key.partition(":")[2] for key in doc["source_files"]}
    sources = EvidenceSources(jp_base, cn_base, endpoints | headers)
    for seq in sorted(endpoints):
        jp, cn = sources.lines_for("jp", seq), sources.lines_for("cn", seq)
        problems = pair_structure_problems(jp, cn)
        if problems:
            raise ValueError(f"呼应配对不可靠 {seq}：{problems[0]}")
    # A changed file with no original hit can introduce a new candidate. Verify the
    # complete search scope, but only materialize text for actual evidence windows.
    for key, scanned in doc["source_files"].items():
        side, _, seq = key.partition(":")
        path = sources.indexes[side].get(seq)
        if path is None or path.name != scanned["file"]:
            raise ValueError(f"呼应检出后源文件缺失或改名：{key}；请建立新轮")
        if key not in sources.sources:
            sources.sources[key] = dict(path=str(path), sha256=sha256_file(path),
                                        line_count=scanned["line_count"])
        if scanned["sha256"] != sources.sources[key]["sha256"]:
            raise ValueError(f"呼应检出后源文件已变化：{key}；请建立新轮")

    def line_pair(seq: str, number: int) -> dict:
        cn = sources.lines_for("cn", seq)
        name = Path(sources.sources[f"cn:{seq}"]["path"]).name
        return dict(sources.evidence(seq, number), cn_file=name, cn=strip_rt_and_tags(cn[number - 1]))

    items, line_counts = {}, {}
    for row, entry in zip(manifest, doc["candidates"]):
        iid, ends = row["item_id"], _endpoints(entry)
        positions = {(header_of(end["file"]), end["line"]) for end in ends}
        evidence, neighbors = [], []
        for end in ends:
            seq, number = header_of(end["file"]), end["line"]
            pair = line_pair(seq, number)
            if pair["cn_file"] != end["file"]:
                raise ValueError(f"{iid} 呼应端点中文文件名不符：{end['file']}")
            if not pair["plain"].strip():
                raise ValueError(f"{iid} 呼应端点缺少日文正文：{seq}:{number}")
            for side in ("jp", "cn"):
                raw = sources.lines_for(side, seq)[number - 1]
                if side in end and text_of_without_ruby(raw.encode("utf-8")) != end[side]:
                    raise ValueError(f"{iid} 呼应端点 {side} 原句不符：{seq}:{number}")
            evidence.append(pair)
            count = sources.sources[f"jp:{seq}"]["line_count"]
            for neighbor in range(max(1, number - context), min(count, number + context) + 1):
                if (seq, neighbor) not in positions:
                    neighbors.append(line_pair(seq, neighbor))
                    positions.add((seq, neighbor))
        basis = entry["basis"] + ("（已人工补录端点）" if entry.get("additional_endpoints") else "")
        items[iid] = dict(item_id=iid, work=row["work"], file=row["file"], line=int(row["line"]),
                          seq=evidence[0]["seq"], grade="echo", old="", new="", flags=[entry["kind"]],
                          basis=basis, unresolved=len(ends) == 1,
                          evidence=evidence, context=neighbors)
        line_counts[iid] = len(ends)
    return ({row["item_id"]: row for row in manifest}, items, line_counts,
            sources.sources, doc["coverage"])
