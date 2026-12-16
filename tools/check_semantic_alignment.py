#!/usr/bin/env python3
"""中日 XHTML 语义逐行对齐检验与漂移诊断工具。

本工具提供两级对齐诊断能力：
  1. Level 1（极速初筛，纯 CPU，零外部依赖）：
     基于结构锚点、字符集重合率与长度宽容度，数秒内扫描全库或指定卷，
     过滤掉完全对齐的绿区文件，输出候选问题清单。
  2. Level 2（矢量化精检，使用独立 Python 环境，可选 GPU 加速）：
     基于 sentence-transformers (paraphrase-multilingual-MiniLM-L12-v2)，
     计算中日文本行真实跨语言余弦相似度；利用局部位移滑动窗口算法，
     精准区分「意译/假名引起的假阳性」与「段落合并/拆分导致的真实结构性错位（Drift Window）」。

用法：
    # 1. 极速全库初筛（数秒完成）
    python tools/check_semantic_alignment.py --l1-only

    # 2. 单个表头矢量化深度诊断
    python tools/check_semantic_alignment.py S5_01_02-06 --vector

    # 3. 指定作品卷或系列进行深度诊断（合理切分流程，避免超长周期）
    python tools/check_semantic_alignment.py --work "S5_01_02" --vector
    python tools/check_semantic_alignment.py --work "S1_*" --top 10 --vector

    # 4. 自动全景排查：先跑 L1 找出可疑单元，再对前 N 个最严重单元跑 L2
    python tools/check_semantic_alignment.py --auto-audit --top 20
"""

from __future__ import annotations

import argparse
import csv
import fnmatch
from importlib import metadata
import os
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(__file__).resolve().parent
CACHE_DEFAULT = ROOT_DIR / ".cache" / "epub-work"
VECTOR_REEXEC_MARKER = "INDEX_X_SEMANTIC_VECTOR_REEXEC"
EMBEDDING_MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

try:
    from alignment_rules import (
        MANUAL_ALIGNMENT_HEADERS,
        NON_PAIR_WORK_IDS,
        TEXTUAL_IMAGE_HEADERS,
        pairing_header_of,
        template_exempt,
    )
    from epub_ids import (book_id, is_list_packaging_header, is_packaging_header,
                          japanese_book_id, work_id as header_work_id)
except ImportError:
    sys.path.insert(0, str(TOOLS_DIR))
    from alignment_rules import (
        MANUAL_ALIGNMENT_HEADERS,
        NON_PAIR_WORK_IDS,
        TEXTUAL_IMAGE_HEADERS,
        pairing_header_of,
        template_exempt,
    )
    from epub_ids import (book_id, is_list_packaging_header, is_packaging_header,
                          japanese_book_id, work_id as header_work_id)

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from check_alignment import (
    afterword_offset, allowed_pair_differences, check_file, has_body, order_swap_offset,
    pair_problems,
)
from sync_core import japanese_reference

from line_similarity import (L1_MATCH_THRESHOLD, LineInfo as LineData,
                             compute_similarity as compute_heuristic_sim, parse_line)


class SemanticStructureError(ValueError):
    """The declared strict scope cannot form trustworthy paired inputs."""


@dataclass
class DriftWindow:
    start_line: int
    end_line: int
    offset: int  # +1 表示中文侧慢1行（日文第i行对应中文i+1），-1表示中文侧快1行
    avg_direct_sim: float
    avg_offset_sim: float
    description: str


@dataclass
class UnitSemanticResult:
    work_id: str
    header: str
    jp_path: Path
    cn_path: Path
    total_lines: int
    l1_drift_count: int
    l2_checked: bool = False
    semantic_match_count: int = 0
    real_drift_count: int = 0
    false_positives: int = 0
    drift_windows: list[DriftWindow] = field(default_factory=list)
    avg_similarity: float = 0.0
    health_score: float = 1.0
    execution_time_sec: float = 0.0
    structural_note: str = ""


def index_by_header(paths: list[Path]) -> tuple[dict[str, Path], list[Path]]:
    by_header: dict[str, Path] = {}
    unmatched: list[Path] = []
    for p in paths:
        h = pairing_header_of(p.name)
        if h:
            if h in by_header:
                raise ValueError(f"同侧重复表头 {h}: {by_header[h]} / {p}")
            by_header[h] = p
        else:
            unmatched.append(p)
    return by_header, unmatched


# ===========================================================================
# Level 2: SentenceTransformer 矢量化语义分析引擎
# ===========================================================================

_MODEL = None
_ROCM_ARCH_RE = re.compile(r"^gfx(\d+)([0-9a-f])([0-9a-f])$")


def rocm_target_chain(arch_name: str) -> set[str]:
    """Derive the TheRock packaging target family tags from a gcnArchName."""
    base = arch_name.split(":", 1)[0].strip().lower()
    if not base:
        return set()
    match = _ROCM_ARCH_RE.match(base)
    if not match:
        return {base}
    major, minor, step = match.groups()
    return {f"gfx{major}{minor}{step}", f"gfx{major}-{minor}", f"gfx{major}"}


def installed_rocm_device_tags() -> tuple[set[str], set[str]]:
    """Return installed (amd-torch-device-*, rocm-sdk-device-*) architecture tags."""
    torch_tags: set[str] = set()
    sdk_tags: set[str] = set()
    for dist in metadata.distributions():
        raw_name = (dist.metadata.get("Name") or "").strip().lower().replace("_", "-")
        if raw_name.startswith("amd-torch-device-"):
            tag = raw_name[len("amd-torch-device-"):]
            if tag.startswith("gfx"):
                torch_tags.add(tag)
        elif raw_name.startswith("rocm-sdk-device-"):
            tag = raw_name[len("rocm-sdk-device-"):]
            if tag.startswith("gfx"):
                sdk_tags.add(tag)
    return torch_tags, sdk_tags


def _is_rocm_arch_compatible(gcn_arch: str, torch_tags: set[str], sdk_tags: set[str]) -> bool:
    if not (torch_tags or sdk_tags) or not gcn_arch:
        return True
    chain = rocm_target_chain(gcn_arch)
    if torch_tags and chain.isdisjoint(torch_tags):
        return False
    if sdk_tags and chain.isdisjoint(sdk_tags):
        return False
    return True


def select_torch_cuda_device(torch_module) -> tuple[str | None, int | None, str | None, str | None]:
    """Select a supported CUDA/ROCm device, filtering out ROCm GPUs lacking device packages.

    Returns (device_spec, device_index, gpu_name, warning_or_error_reason).
    """
    if not torch_module.cuda.is_available():
        return None, None, None, "CUDA/ROCm GPU 不可用"

    is_rocm = bool(getattr(getattr(torch_module, "version", None), "hip", None))
    torch_tags, sdk_tags = installed_rocm_device_tags() if is_rocm else (set(), set())

    device_count_fn = getattr(torch_module.cuda, "device_count", None)
    get_props_fn = getattr(torch_module.cuda, "get_device_properties", None)
    count: int | None = None
    if callable(device_count_fn):
        raw_count = device_count_fn()
        if isinstance(raw_count, int):
            count = raw_count

    if count is None:
        current_fn = getattr(torch_module.cuda, "current_device", None)
        idx = int(current_fn()) if callable(current_fn) else 0
        name = torch_module.cuda.get_device_name(idx)
        if is_rocm and callable(get_props_fn):
            props = get_props_fn(idx)
            gcn_arch = getattr(props, "gcnArchName", "") or ""
            if not _is_rocm_arch_compatible(gcn_arch, torch_tags, sdk_tags):
                reason = (
                    f"GPU cuda:{idx} ({name}, {gcn_arch}) 缺少匹配的本地 ROCm 设备包"
                    f"（torch={sorted(torch_tags) or '无'}，sdk={sorted(sdk_tags) or '无'}）"
                )
                return None, None, None, reason
        return "cuda", idx, name, None

    if count <= 0:
        return None, None, None, "未检测到可用 CUDA/ROCm GPU 设备"

    candidates: list[tuple[tuple[int, int, int], int, str]] = []
    skipped: list[str] = []
    for i in range(count):
        name = torch_module.cuda.get_device_name(i)
        gcn_arch = ""
        sm = 0
        mem = 0
        if callable(get_props_fn):
            props = get_props_fn(i)
            gcn_arch = getattr(props, "gcnArchName", "") or ""
            sm = int(getattr(props, "multi_processor_count", 0) or 0)
            mem = int(getattr(props, "total_memory", 0) or 0)
        if is_rocm and not _is_rocm_arch_compatible(gcn_arch, torch_tags, sdk_tags):
            skipped.append(f"cuda:{i} ({name}, {gcn_arch})")
            continue
        candidates.append(((sm, mem, -i), i, name))

    if not candidates:
        reason = (
            f"检测到不兼容本地 ROCm 设备包的 GPU：{'; '.join(skipped)}；"
            f"已安装设备包 torch={sorted(torch_tags) or '无'}，sdk={sorted(sdk_tags) or '无'}"
        )
        return None, None, None, reason

    # Prefer compute units (SM count) over total memory so discrete GPUs outrank iGPUs with shared RAM.
    _, best_idx, best_name = max(candidates, key=lambda item: item[0])
    device_spec = "cuda" if (count == 1 and best_idx == 0) else f"cuda:{best_idx}"
    note = f"已跳过不兼容本地 ROCm 设备包的 GPU：{'; '.join(skipped)}" if skipped else None
    return device_spec, best_idx, best_name, note


def get_embedding_model():
    global _MODEL
    if _MODEL is not None:
        return _MODEL

    try:
        import torch
        from sentence_transformers import SentenceTransformer
    except ImportError:
        return None

    device_spec, _idx, gpu_name, reason = select_torch_cuda_device(torch)
    if device_spec is not None:
        device = device_spec
        hip_version = getattr(getattr(torch, "version", None), "hip", None)
        backend_info = f"ROCm {hip_version}" if hip_version else "CUDA"
        device_label = f"{device_spec} ({gpu_name}, {backend_info})" if gpu_name else f"{device_spec} ({backend_info})"
    else:
        device = "cpu"
        device_label = "cpu"
        if reason and torch.cuda.is_available():
            print(f"Warning: {reason}; falling back to CPU.", file=sys.stderr, flush=True)

    try:
        try:
            _MODEL = SentenceTransformer(
                EMBEDDING_MODEL_NAME,
                local_files_only=True,
                device=device,
                model_kwargs={"attn_implementation": "eager"},
            )
        except Exception:
            _MODEL = SentenceTransformer(
                EMBEDDING_MODEL_NAME,
                device=device,
                model_kwargs={"attn_implementation": "eager"},
            )
        print(f"[模型设备] {device_label}", flush=True)
        return _MODEL
    except Exception as e:
        print(f"Warning: Failed to load SentenceTransformer: {e}", file=sys.stderr, flush=True)
        return None


def run_vector_analysis(
    jp_lines: list[LineData],
    cn_lines: list[LineData],
    model,
    search_window: int = 5,
    min_match_sim: float = 0.50,
) -> tuple[float, int, int, int, list[DriftWindow], list[dict]]:
    """对单对文件进行正文段落序列级别的矢量化对齐分析。

    返回:
      (avg_similarity, match_count, real_drift_count, false_positive_count, drift_windows, line_details)
    """
    # 1. 提取有效正文段落序列（保留物理行号）
    jp_paras: list[tuple[int, LineData]] = []
    cn_paras: list[tuple[int, LineData]] = []

    for idx, line in enumerate(jp_lines):
        if not line.is_template and not line.is_img and not line.is_br and line.length > 0:
            jp_paras.append((idx, line))

    for idx, line in enumerate(cn_lines):
        if not line.is_template and not line.is_img and not line.is_br and line.length > 0:
            cn_paras.append((idx, line))

    total_lines = min(len(jp_lines), len(cn_lines))
    if not jp_paras and not cn_paras:
        return 1.0, total_lines, 0, 0, [], []
    if not jp_paras or not cn_paras:
        missing = "JP" if not jp_paras else "CN"
        raise SemanticStructureError(f"{missing} 缺少可核验正文段落，未执行 L2 检查")

    import numpy as np

    # 2. 批量向量编码
    jp_texts = [p[1].text for p in jp_paras]
    cn_texts = [p[1].text for p in cn_paras]

    all_embeddings = model.encode(
        jp_texts + cn_texts,
        batch_size=64,
        normalize_embeddings=True,
        show_progress_bar=False,
    )
    split_at = len(jp_texts)
    v_jp = all_embeddings[:split_at]
    v_cn = all_embeddings[split_at:]

    # 相似度矩阵 (len_jp, len_cn)
    sim_matrix = np.dot(v_jp, v_cn.T)

    # 建立物理行号 -> 段落索引的快速查找
    jp_line_to_para = {p[0]: i for i, p in enumerate(jp_paras)}
    cn_line_to_para = {p[0]: i for i, p in enumerate(cn_paras)}

    line_details = []
    direct_sims = []
    match_count = 0
    real_drift_count = 0
    false_positives = 0
    candidate_drifts = []

    for i in range(total_lines):
        jp = jp_lines[i]
        cn = cn_lines[i]

        # 结构锚点（模板、图片、纯空行）天然对齐
        if (jp.is_template and cn.is_template) or (jp.is_img and cn.is_img) or (jp.is_br and cn.is_br):
            sim = 1.0
            best_offset = 0
            best_sim = 1.0
            status = "ANCHOR_MATCH"
            match_count += 1
            direct_sims.append(sim)
            line_details.append({
                "line": i + 1, "direct_sim": 1.0, "best_offset": 0,
                "best_sim": 1.0, "status": status,
            })
            continue

        jp_p_idx = jp_line_to_para.get(i)
        cn_p_idx = cn_line_to_para.get(i)

        if jp_p_idx is None or cn_p_idx is None:
            # 单侧为空或非正文
            sim = 1.0 if jp.length == 0 and cn.length == 0 else 0.0
            best_offset = 0
            best_sim = sim
            status = "MATCH" if sim >= min_match_sim else "MISMATCH"
            if sim >= min_match_sim:
                match_count += 1
            else:
                real_drift_count += 1
            direct_sims.append(sim)
            line_details.append({
                "line": i + 1, "direct_sim": sim, "best_offset": 0,
                "best_sim": sim, "status": status,
            })
            continue

        # 两侧都是有效正文段落
        sim = float(sim_matrix[jp_p_idx, cn_p_idx])
        direct_sims.append(sim)

        # 在段落序列窗口 [cn_p_idx - search_window, cn_p_idx + search_window] 内搜索最优匹配
        best_p_offset = 0
        best_sim = sim
        for off in range(-search_window, search_window + 1):
            target_c_idx = cn_p_idx + off
            if 0 <= target_c_idx < len(cn_paras):
                val = float(sim_matrix[jp_p_idx, target_c_idx])
                if val > best_sim:
                    best_sim = val
                    best_p_offset = off

        if sim >= min_match_sim:
            status = "MATCH"
            match_count += 1
        else:
            # 物理行相同但相似度低于阈值
            if best_p_offset != 0 and best_sim >= 0.60 and best_sim >= (sim + 0.18):
                status = f"DRIFT_OFFSET_{best_p_offset:+d}"
                real_drift_count += 1
                # 记录段落错位对应的物理行号
                target_physical_line = cn_paras[cn_p_idx + best_p_offset][0] + 1
                candidate_drifts.append((i + 1, best_p_offset, sim, best_sim, target_physical_line))
            else:
                # 检查是否为正常意译/假名（消除假阳性）
                h_sim = compute_heuristic_sim(jp, cn)
                if sim >= 0.40 or h_sim >= 0.20:
                    status = "SEMANTIC_ACCEPT"
                    false_positives += 1
                    match_count += 1
                else:
                    status = "LOW_SIM"
                    real_drift_count += 1

        line_details.append({
            "line": i + 1,
            "direct_sim": round(sim, 4),
            "best_offset": best_p_offset,
            "best_sim": round(best_sim, 4),
            "status": status,
        })

    # 3. 聚合连续错位窗口 (Drift Windows)
    drift_windows = []
    if candidate_drifts:
        cur_start = candidate_drifts[0][0]
        cur_end = cur_start
        cur_off = candidate_drifts[0][1]
        cur_sims = [candidate_drifts[0][2]]
        cur_best_sims = [candidate_drifts[0][3]]

        for line_no, off, d_sim, b_sim, _ in candidate_drifts[1:]:
            if line_no <= cur_end + 3 and off == cur_off:
                cur_end = line_no
                cur_sims.append(d_sim)
                cur_best_sims.append(b_sim)
            else:
                if len(cur_sims) >= 2:
                    drift_windows.append(DriftWindow(
                        start_line=cur_start,
                        end_line=cur_end,
                        offset=cur_off,
                        avg_direct_sim=round(float(np.mean(cur_sims)), 4),
                        avg_offset_sim=round(float(np.mean(cur_best_sims)), 4),
                        description=f"L{cur_start}~L{cur_end} ({cur_end - cur_start + 1}行): 中文正文{'落后' if cur_off > 0 else '超前'} {abs(cur_off)} 个段落",
                    ))
                cur_start = line_no
                cur_end = line_no
                cur_off = off
                cur_sims = [d_sim]
                cur_best_sims = [b_sim]

        if len(cur_sims) >= 2:
            drift_windows.append(DriftWindow(
                start_line=cur_start,
                end_line=cur_end,
                offset=cur_off,
                avg_direct_sim=round(float(np.mean(cur_sims)), 4),
                avg_offset_sim=round(float(np.mean(cur_best_sims)), 4),
                description=f"L{cur_start}~L{cur_end} ({cur_end - cur_start + 1}行): 中文正文{'落后' if cur_off > 0 else '超前'} {abs(cur_off)} 个段落",
            ))

    avg_similarity = float(np.mean(direct_sims)) if direct_sims else 1.0
    return avg_similarity, match_count, real_drift_count, false_positives, drift_windows, line_details


# ===========================================================================
# 流程编排与批处理
# ===========================================================================

def collect_pairing_units(
    cache: Path, works: list[str] | None = None, include_exempt: bool = False,
    strict: bool = False, target_header: str | None = None,
    *, cn_root: Path | None = None, jp_root: Path | None = None,
    coverage_notes: list[str] | None = None,
) -> list[tuple[str, str, Path, Path]]:
    cn_root = cn_root if cn_root is not None else cache / "chinese-text"
    jp_root = jp_root if jp_root is not None else cache / "japanese-text"
    if not cn_root.is_dir() or not jp_root.is_dir():
        missing = [str(root) for root in (cn_root, jp_root) if not root.is_dir()]
        raise FileNotFoundError(f"配对输入目录不存在：{'、'.join(missing)}；"
                                "请用 --root/--jp-root 指定已有归档与日文参考")
    notes = coverage_notes if coverage_notes is not None else []

    def index_books(root: Path) -> dict[str, Path]:
        books: dict[str, Path] = {}
        for directory in sorted(root.iterdir()):
            if not directory.is_dir():
                continue
            work = book_id(directory.name)
            if work is None:
                continue
            if work in books:
                raise ValueError(f"同侧重复作品号 {work}: {books[work]} / {directory}")
            books[work] = directory
        return books

    cn_books = index_books(cn_root)
    jp_books = index_books(jp_root)
    works = [pattern.upper() for pattern in works] if works else None
    target_work = header_work_id(target_header.upper()) if target_header else None
    if target_header and target_work is None:
        return []
    def selected_work(work: str) -> bool:
        return (not works or any(fnmatch.fnmatch(work, pattern) for pattern in works)) and (
            target_work is None or work == target_work
        )
    cn_indexes: dict[str, dict[str, Path]] = {}
    excluded_works: set[str] = set()
    for work, directory in cn_books.items():
        if not selected_work(work) or work in NON_PAIR_WORK_IDS:
            continue
        paths = [path for path in directory.rglob("*.xhtml") if path.name.lower() != "nav.xhtml"]
        index, _ = index_by_header(paths)
        cn_indexes[work] = index
        if index and not any(not is_packaging_header(header)
                             and header not in MANUAL_ALIGNMENT_HEADERS
                             and (include_exempt or header not in TEXTUAL_IMAGE_HEADERS)
                             for header in index):
            excluded_works.add(work)
    for pattern in works or ():
        if not any(fnmatch.fnmatch(work, pattern) for work in cn_books):
            notes.append(f"未核对：作品筛选 {pattern} 在中文侧无匹配")
    selected_cn = [wid for wid in cn_books if selected_work(wid)]
    if not selected_cn:
        return []
    if strict and any(note.startswith("未核对：作品筛选") for note in notes):
        raise SemanticStructureError("；".join(notes))
    if strict:
        for work in sorted(set(cn_books) | set(jp_books)):
            if not selected_work(work):
                continue
            if work in NON_PAIR_WORK_IDS:
                print(f"[范围排除] {work}: 已确认非配对作品")
                continue
            if work in excluded_works:
                continue
            if work not in cn_books or work not in jp_books:
                raise SemanticStructureError(f"所选作品 {work} 缺少{'中文' if work not in cn_books else '日文'}对应作品")

    units = []
    for cn_id, cn_dir in sorted(cn_books.items()):
        if cn_id is None or cn_id in NON_PAIR_WORK_IDS:
            continue
        if not selected_work(cn_id):
            continue
        if cn_id in excluded_works:
            notes.append(f"范围排除：{cn_id} 只有包装页或已确认例外，没有适用的普通正文")
            continue
        cn_by = cn_indexes[cn_id]
        if not cn_by:
            if strict:
                raise SemanticStructureError(f"所选作品 {cn_id} 没有可识别的正文或包装内容")
            notes.append(f"未核对：{cn_id} 没有可识别的正文或包装内容")
            continue
        jp_dir = jp_books.get(japanese_book_id(cn_id))
        if jp_dir is None:
            notes.append(f"未核对：{cn_id} 缺日文对应作品")
            continue
        jp_all = [p for p in jp_dir.rglob("*.xhtml") if p.name.lower() != "nav.xhtml"]
        jp_by, _ = index_by_header(jp_all)
        missing = [h for h in sorted(set(cn_by) ^ set(jp_by))
                   if not is_packaging_header(h)
                   and (not target_header or h.upper() == target_header.upper())
                   and (include_exempt or h not in TEXTUAL_IMAGE_HEADERS)
                   and h not in MANUAL_ALIGNMENT_HEADERS]
        if missing:
            if strict:
                raise SemanticStructureError(f"所选作品 {cn_id} 正文表头缺少对应侧：{', '.join(missing)}")
            notes.extend(f"未核对：{cn_id}/{header} 正文表头缺少对应侧" for header in missing)
        for h in sorted(set(cn_by) & set(jp_by)):
            if target_header and h.upper() != target_header.upper():
                continue
            if h in MANUAL_ALIGNMENT_HEADERS:
                if strict:
                    print(f"[范围排除] {h}: 已确认人工对齐特例")
                continue
            if not include_exempt and h in TEXTUAL_IMAGE_HEADERS:
                if strict:
                    print(f"[范围排除] {h}: 已确认文本化图片，同行语义不可比")
                continue
            units.append((cn_id, h, jp_by[h], cn_by[h]))
    return units


def strict_pair_lines(
    work: str, header: str, japanese: list[str], chinese: list[str],
) -> tuple[list[str], list[str], list[str], str]:
    """Validate the shared structure contract, then apply confirmed pair rules."""
    problems = []
    for side, lines in (("JP", japanese), ("CN", chinese)):
        try:
            ET.fromstring("\n".join(lines))
        except ET.ParseError as exc:
            problems.append(f"{side}: XML 解析失败：{exc}")
        if not template_exempt(work):
            problems.extend(f"{side}: {problem}" for problem in check_file(
                lines, side == "CN" and is_list_packaging_header(header),
            ))
    problems.extend(pair_problems(header, japanese, chinese))
    if problems:
        return japanese, chinese, problems, ""
    rules = allowed_pair_differences(header, japanese, chinese) or ()
    note = ""
    if "afterword-moved" in rules:
        start = afterword_offset(japanese, chinese)
        assert start is not None
        japanese = japanese[:start - 1] + japanese[-1:]
        note = "已确认后记迁出；L2 同行范围只含两侧共同正文，迁出后记不参与"
    if "section-order" in rules:
        start = order_swap_offset(japanese, chinese)
        assert start is not None
        chinese = list(chinese)
        chinese[start - 1], chinese[start] = chinese[start], chinese[start - 1]
        note = f"已确认图片/小节互换；L2 比较前仅归位 CN L{start}/L{start + 1}"
    # Textual-image exceptions can be included for diagnostics, but their differing
    # physical lines cannot establish a complete strict semantic gate.
    if len(japanese) != len(chinese):
        problems.append(f"L2 同行范围行数不等：JP {len(japanese)} / CN {len(chinese)}")
    if has_body(japanese) != has_body(chinese):
        missing = "JP" if not has_body(japanese) else "CN"
        problems.append(f"{missing} 缺少可核验正文文字，不能建立完整 L2 配对")
    return japanese, chinese, problems, note


def run_pipeline(
    cache: Path,
    works: list[str] | None = None,
    target_header: str | None = None,
    run_vector: bool = False,
    l1_only: bool = False,
    top_n: int | None = None,
    output_dir: Path | None = None,
    include_exempt: bool = False,
    strict: bool = False,
    *, cn_root: Path | None = None, jp_root: Path | None = None,
    pairing_units: list[tuple[str, str, Path, Path]] | None = None,
    coverage_notes: list[str] | None = None,
) -> int:
    """Run a diagnostic or a complete L2 gate; operational failures return 2."""
    if strict and l1_only:
        print("错误: --strict 必须执行 L2，不能与 --l1-only 组合。", file=sys.stderr)
        return 2
    if strict and top_n is not None:
        print("错误: --strict 必须检完所选范围，不能使用 --top 截断。", file=sys.stderr)
        return 2
    if top_n is not None and top_n < 1:
        print("错误: --top 必须是正整数。", file=sys.stderr)
        return 2
    try:
        return _run_pipeline(
            cache, works, target_header, run_vector, l1_only, top_n,
            output_dir, include_exempt, strict, cn_root=cn_root, jp_root=jp_root,
            pairing_units=pairing_units, coverage_notes=coverage_notes,
        )
    except SemanticStructureError as exc:
        print(f"[结构阻断] {exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"错误: 语义对齐检查未完成：{exc}", file=sys.stderr)
        return 2


def _run_pipeline(
    cache: Path,
    works: list[str] | None,
    target_header: str | None,
    run_vector: bool,
    l1_only: bool,
    top_n: int | None,
    output_dir: Path | None,
    include_exempt: bool,
    strict: bool,
    *, cn_root: Path | None = None, jp_root: Path | None = None,
    pairing_units: list[tuple[str, str, Path, Path]] | None = None,
    coverage_notes: list[str] | None = None,
) -> int:
    start_time = time.time()
    if output_dir is None:
        output_dir = cache

    notes = list(coverage_notes or [])
    units = pairing_units if pairing_units is not None else collect_pairing_units(
        cache, works, include_exempt=include_exempt, strict=strict,
        target_header=target_header, cn_root=cn_root, jp_root=jp_root, coverage_notes=notes)
    if target_header:
        units = [u for u in units if u[1].upper() == target_header.upper()]

    if not units:
        print(f"未找到匹配的配对单元（works={works}, header={target_header}）", file=sys.stderr)
        return 2
    output_dir.mkdir(parents=True, exist_ok=True)
    for note in notes:
        print(f"[参考覆盖] {note}")

    print("=" * 95)
    mode = "L1极速初筛" if l1_only else ("L2完整门禁" if strict else ("L2深度矢量化" if run_vector else "L1+L2自适应"))
    print(f"中日语义逐行对齐检验引擎 | 配对单元: {len(units)} 个 | 模式: {mode}")
    print("=" * 95)

    results: list[UnitSemanticResult] = []
    parsed_units: dict[tuple[str, str], tuple[list[LineData], list[LineData]]] = {}
    structural_failures: list[str] = []

    # 阶段 1: Level 1 启发式初筛
    print("\n>>> [阶段 1/2] 执行 Level 1 结构与启发式初筛...")
    for idx, (work_id, h, jp_p, cn_p) in enumerate(units, 1):
        jp_raw = jp_p.read_text(encoding="utf-8-sig").splitlines()
        cn_raw = cn_p.read_text(encoding="utf-8-sig").splitlines()
        structural_note = ""
        if strict:
            jp_raw, cn_raw, problems, structural_note = strict_pair_lines(work_id, h, jp_raw, cn_raw)
            structural_failures.extend(f"{h}: {problem}" for problem in problems)
        jl = [parse_line(x) for x in jp_raw]
        cl = [parse_line(x) for x in cn_raw]
        parsed_units[(work_id, h)] = jl, cl

        tot = min(len(jl), len(cl))
        l1_drift = 0
        for i in range(tot):
            if compute_heuristic_sim(jl[i], cl[i]) < L1_MATCH_THRESHOLD:
                l1_drift += 1

        res = UnitSemanticResult(
            work_id=work_id,
            header=h,
            jp_path=jp_p,
            cn_path=cn_p,
            total_lines=tot,
            l1_drift_count=l1_drift,
            structural_note=structural_note,
        )
        results.append(res)
        if structural_note:
            print(f"  - {h}: {structural_note}")
        if idx % 100 == 0 or idx == len(units):
            print(f"  - 初筛进度: {idx}/{len(units)} ({idx/len(units)*100:.1f}%)")

    # 统计初筛结果
    drift_units = [r for r in results if r.l1_drift_count > 0]
    drift_units.sort(key=lambda x: x.l1_drift_count, reverse=True)

    print(f"\n初筛完成：共 {len(results)} 个单元，{len(results) - len(drift_units)} 个单元为 0 漂移绿区。")
    print(f"发现 {len(drift_units)} 个单元存在潜在漂移信号。")
    if structural_failures:
        for problem in structural_failures:
            print(f"[结构阻断] {problem}", file=sys.stderr)
        return 1

    if l1_only or not (strict or run_vector or top_n is not None):
        _write_summary_tsv(results, output_dir / "semantic-alignment-summary.tsv", notes)
        print(f"\n报告已写入: {output_dir / 'semantic-alignment-summary.tsv'}")
        return 0

    # 阶段 2: Level 2 矢量化深度检验
    vector_targets = results if strict else drift_units
    if top_n is not None:
        vector_targets = drift_units[:top_n]
    elif not strict and not run_vector:
        # 默认只对 L1 DRIFT >= 5 的疑似严重单元精检
        vector_targets = [r for r in drift_units if r.l1_drift_count >= 5]

    print(f"\n>>> [阶段 2/2] 载入 SentenceTransformer 对 {len(vector_targets)} 个{'所选' if strict else '候选'}单元执行语义矢量精检...")
    model = get_embedding_model()
    if model is None:
        print("错误: 无法载入 SentenceTransformer 矢量模型。请确认 PyTorch/SentenceTransformers 环境可用。", file=sys.stderr)
        return 2

    all_windows: list[dict] = []

    for idx, r in enumerate(vector_targets, 1):
        t0 = time.time()
        jl, cl = parsed_units[(r.work_id, r.header)]

        avg_sim, matches, real_drifts, fps, windows, details = run_vector_analysis(jl, cl, model)
        r.l2_checked = True
        r.avg_similarity = avg_sim
        r.semantic_match_count = matches
        r.real_drift_count = real_drifts
        r.false_positives = fps
        r.drift_windows = windows
        r.health_score = matches / max(r.total_lines, 1)
        r.execution_time_sec = time.time() - t0

        print(f"  [{idx}/{len(vector_targets)}] {r.work_id} {r.header} | 行数: {r.total_lines} | L1漂移: {r.l1_drift_count} -> 真错位: {real_drifts} (假阳性消除: {fps}) | 语义均分: {avg_sim:.3f} | 错位窗口: {len(windows)} 个 ({r.execution_time_sec:.2f}s)", flush=True)

        for w in windows:
            print(f"      * [错位区间] {w.description} (直连相似度: {w.avg_direct_sim:.2f} -> 偏移相似度: {w.avg_offset_sim:.2f})", flush=True)
            all_windows.append({
                "work": r.work_id,
                "header": r.header,
                "start": w.start_line,
                "end": w.end_line,
                "offset": w.offset,
                "direct_sim": w.avg_direct_sim,
                "offset_sim": w.avg_offset_sim,
                "desc": w.description,
            })

    # 输出两份成果
    _write_summary_tsv(results, output_dir / "semantic-alignment-summary.tsv", notes)
    _write_windows_tsv(all_windows, output_dir / "semantic-drift-windows.tsv")

    print("\n" + "=" * 95)
    print(f"检验完成！总耗时: {time.time() - start_time:.2f}s")
    print(f"全景健康度汇总: {output_dir / 'semantic-alignment-summary.tsv'}")
    print(f"真实结构错位窗口明细: {output_dir / 'semantic-drift-windows.tsv'}")
    print("=" * 95)

    if strict:
        if any(not result.l2_checked for result in results):
            print("\n[门禁阻断] 所选范围尚有单元未完成 L2 检查。", file=sys.stderr)
            return 2
        if all_windows:
            print(f"\n[门禁阻断] 检测到 {len(all_windows)} 处真实结构错位窗口未消除，语义对齐门禁失败！", file=sys.stderr)
            return 1
        print(f"\n[门禁通过] 所选范围 {len(results)} 个单元全部完成 L2，均为 0 错位窗口。")
    else:
        print(f"\n[诊断范围] L2 已检查 {len(vector_targets)}/{len(results)} 个所选单元；诊断不代表完整语义门禁。")
    return 0


def _write_summary_tsv(results: list[UnitSemanticResult], path: Path,
                       coverage_notes: list[str] | None = None):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow([
            "书号", "表头", "总行数", "L1漂移数", "L2精检", "语义均分",
            "健康评分", "真实错位行数", "假阳性消除数", "错位窗口数", "耗时(秒)", "结构范围说明"
        ])
        for r in results:
            w.writerow([
                r.work_id,
                r.header,
                r.total_lines,
                r.l1_drift_count,
                "是" if r.l2_checked else "否",
                f"{r.avg_similarity:.4f}" if r.l2_checked else "",
                f"{r.health_score*100:.1f}%" if r.l2_checked else "",
                r.real_drift_count if r.l2_checked else "",
                r.false_positives if r.l2_checked else "",
                len(r.drift_windows) if r.l2_checked else "",
                f"{r.execution_time_sec:.2f}" if r.l2_checked else "",
                r.structural_note,
            ])
        for note in coverage_notes or ():
            w.writerow(["", "", "", "", "", "", "", "", "", "", "", note])


def _write_windows_tsv(windows: list[dict], path: Path):
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        w.writerow(["书号", "表头", "起始行", "结束行", "偏移步长", "直连相似度", "偏移相似度", "问题描述"])
        for item in windows:
            w.writerow([
                item["work"], item["header"], item["start"], item["end"],
                item["offset"], item["direct_sim"], item["offset_sim"], item["desc"]
            ])


def vector_python_candidates(args: argparse.Namespace) -> list[Path]:
    """Prefer CLI configuration, then environment variables, then local venvs."""
    explicit_python = args.vector_python
    explicit_directory = args.betweenlines_dir
    if not (explicit_python or explicit_directory):
        explicit_python = os.environ.get("INDEX_X_VECTOR_PYTHON") or os.environ.get("BETWEENLINES_PYTHON")
        explicit_directory = os.environ.get("BETWEENLINES_DIR")
    if explicit_python:
        # Resolving a POSIX venv's python symlink would start the base interpreter.
        return [Path(explicit_python).expanduser().absolute()]
    directories = (
        [Path(explicit_directory).expanduser().resolve() / ".venv"]
        if explicit_directory else [ROOT_DIR / ".venv-vector", ROOT_DIR / ".venv"]
    )
    return [path for directory in directories for path in (
        directory / "Scripts" / "python.exe",
        directory / "bin" / "python",
    )]


def vector_environment_configured(args: argparse.Namespace) -> bool:
    return bool(
        args.vector_python or args.betweenlines_dir
        or os.environ.get("INDEX_X_VECTOR_PYTHON")
        or os.environ.get("BETWEENLINES_PYTHON") or os.environ.get("BETWEENLINES_DIR")
    )


def vector_dependencies_available() -> bool:
    try:
        import torch  # noqa: F401
        import sentence_transformers  # noqa: F401
    except Exception:
        return False
    return True


def _same_executable(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(str(a.resolve())) == os.path.normcase(str(b.resolve()))


def ensure_vector_environment(args: argparse.Namespace, argv: list[str]) -> int | None:
    """Return a delegated exit code or None when this process can continue."""
    needs_vector = (
        args.vector
        or args.auto_audit
        or args.strict
        or (not args.l1_only and args.top is not None)
    )
    if not needs_vector:
        return None
    explicit_selected = vector_environment_configured(args)
    candidates = vector_python_candidates(args)
    python = next((path for path in candidates if path.is_file()), None)
    if explicit_selected and python is None:
        print(f"错误: 显式矢量化 Python 不存在：{candidates[0]}", file=sys.stderr)
        return 2
    current_ready = vector_dependencies_available()
    current_selected = python is not None and _same_executable(python, Path(sys.executable))
    if current_ready and (not explicit_selected or current_selected or os.environ.get(VECTOR_REEXEC_MARKER)):
        return None
    if os.environ.get(VECTOR_REEXEC_MARKER):
        print("错误: 指定矢量化环境仍缺少 PyTorch/SentenceTransformers，检查未执行。", file=sys.stderr)
        return 2
    if python is None:
        print(
            "错误: 当前 Python 缺少矢量化依赖；请按 tools/README.md 配置本项目 .venv-vector，"
            "或使用 --vector-python / INDEX_X_VECTOR_PYTHON 指定可用环境。",
            file=sys.stderr,
        )
        return 2
    print(f"[环境适配] 切换至矢量化 Python：{python}")
    environment = os.environ.copy()
    environment[VECTOR_REEXEC_MARKER] = "1"
    try:
        return subprocess.run(
            [str(python), str(Path(__file__).resolve()), *argv],
            env=environment,
            check=False,
        ).returncode
    except OSError as exc:
        print(f"错误: 无法启动矢量化环境：{exc}", file=sys.stderr)
        return 2


def main(argv: list[str] | None = None) -> int:
    configure_output()
    arguments = list(sys.argv[1:] if argv is None else argv)
    parser = argparse.ArgumentParser(description="中日 XHTML 语义逐行对齐检验与漂移诊断")
    parser.add_argument("target", nargs="?", help="指定单个表头（如 S5_01_02-06）")
    parser.add_argument("--work", action="append", help="作品筛选（如 S5_01_02、S1_*，可重复传入）")
    parser.add_argument("--l1-only", action="store_true", help="仅执行 L1 极速初筛")
    parser.add_argument("--vector", action="store_true", help="强制启用 L2 矢量化精检")
    parser.add_argument("--auto-audit", action="store_true", help="自动排查：初筛后自动精检 Top 疑点单元")
    parser.add_argument("--top", type=int, default=None, help="仅对前 N 个最严重疑点单元执行 L2 精检")
    parser.add_argument("--strict", action="store_true", help="门禁模式：若发现任何结构错位窗口则返回非零退出码阻断")
    parser.add_argument("--include-exempt", action="store_true", help="包含文本化图片等已确认豁免的页面（默认跳过）")
    parser.add_argument("--cache", type=Path, help="兼容双侧缓存根；显式指定时读取 chinese-text/japanese-text")
    parser.add_argument("--root", type=Path, help="中文成品根目录（默认 EPUB/）")
    parser.add_argument("--jp-root", type=Path, help="日文参考根目录（默认本地缓存 japanese-text）")
    parser.add_argument("--out", type=Path, default=None, help="报告输出目录")
    runtime = parser.add_mutually_exclusive_group()
    runtime.add_argument("--vector-python", type=Path, help="矢量化 Python（或 INDEX_X_VECTOR_PYTHON；缺省使用当前环境或本项目虚拟环境）")
    runtime.add_argument("--betweenlines-dir", type=Path, help="显式借用 BetweenLines 的 .venv（兼容入口；或 BETWEENLINES_DIR）")
    args = parser.parse_args(arguments)
    if args.strict and args.l1_only:
        parser.error("--strict 必须执行 L2，不能与 --l1-only 组合")
    if args.strict and args.top is not None:
        parser.error("--strict 必须检完所选范围，不能使用 --top 截断")
    if args.top is not None and args.top < 1:
        parser.error("--top 必须是正整数")
    if args.l1_only and (args.vector or args.auto_audit or args.top is not None):
        parser.error("--l1-only 不能与 L2 参数 --vector/--auto-audit/--top 组合")
    if args.cache is not None and (args.root is not None or args.jp_root is not None):
        parser.error("--cache 与 --root/--jp-root 不能同时使用")
    cache = args.cache if args.cache is not None else CACHE_DEFAULT
    cn_root = args.root if args.root is not None else (cache / "chinese-text" if args.cache is not None else ROOT_DIR / "EPUB")
    jp_root = args.jp_root or japanese_reference(ROOT_DIR, args.cache)
    notes: list[str] = []
    try:
        units = collect_pairing_units(
            cache, args.work, include_exempt=args.include_exempt, strict=args.strict,
            target_header=args.target, cn_root=cn_root, jp_root=jp_root, coverage_notes=notes)
    except SemanticStructureError as exc:
        print(f"[结构阻断] {exc}", file=sys.stderr)
        return 1
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"错误: 语义对齐输入未准备好：{exc}", file=sys.stderr)
        return 2
    if not units:
        scope = args.target or ", ".join(args.work or ["全部作品"])
        print(f"未找到匹配的配对单元（{scope}），未执行语义检查。", file=sys.stderr)
        return 2
    try:
        code = ensure_vector_environment(args, arguments)
    except Exception as exc:
        print(f"错误: 无法准备矢量化环境：{exc}", file=sys.stderr)
        return 2
    if code is not None:
        return code

    return run_pipeline(
        cache=cache,
        works=args.work,
        target_header=args.target,
        run_vector=args.vector,
        l1_only=args.l1_only,
        top_n=args.top if args.top is not None else (20 if args.auto_audit and not args.strict else None),
        output_dir=args.out,
        include_exempt=args.include_exempt,
        strict=args.strict,
        cn_root=cn_root,
        jp_root=jp_root,
        pairing_units=units,
        coverage_notes=notes,
    )


if __name__ == "__main__":
    raise SystemExit(main())
