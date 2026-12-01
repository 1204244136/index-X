"""Collect registered Japanese OCR evidence before writing a typesetting plan."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from align_jp_ref import estimate_alignment, find_best_jp_for_clean, is_reliable_alignment, render_overlay  # noqa: E402
from config import AUDIT_DIR  # noqa: E402


def _render_boxes(
    clean: Path, boxes: list[dict], alignment: dict, reliable: bool, annotation: Path
) -> None:
    with Image.open(clean) as source:
        canvas = source.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    try:
        font = ImageFont.truetype("consola.ttf", max(16, min(canvas.size) // 55))
    except OSError:
        font = ImageFont.load_default()
    for region in boxes:
        x0, y0, x1, y1 = region["clean_box"]
        if x1 <= 0 or y1 <= 0 or x0 >= canvas.width or y0 >= canvas.height:
            continue
        color = "#f8d84c" if region["kind"] == "ruby" else "#4af0ff"
        if not reliable:
            color = "#ff9f55"
        draw.rectangle((x0, y0, x1, y1), outline="#15171e", width=5)
        draw.rectangle((x0, y0, x1, y1), outline=color, width=2)
        label = str(region["id"])
        _, top, right, bottom = draw.textbbox((0, 0), label, font=font, stroke_width=2)
        label_pos = (x0 - right - 6, max(0, y0 - top))
        if label_pos[0] < 0:
            label_pos = (max(0, x0), max(0, y0 - bottom - 6))
        draw.text(
            label_pos,
            label,
            font=font,
            fill=color,
            stroke_width=2,
            stroke_fill="#15171e",
        )
    if not reliable:
        draw.text(
            (8, 8),
            f"Review alignment (NCC {alignment['score']:.3f})",
            font=font,
            fill="#ff9f55",
            stroke_width=2,
            stroke_fill="#15171e",
        )
    canvas.save(annotation)


def probe_clean_image(clean: Path, jp: Path | None, vol: str | None, engine: str) -> dict:
    from ocr_audit import get_ndlocr, rapidocr_lines, transform_box

    clean = clean.resolve(strict=True)
    jp = jp or (find_best_jp_for_clean(clean, vol) if vol else None)
    if jp is None:
        raise ValueError("未找到可用的日文参考图，请传 --jp 或检查 --vol。")
    jp = jp.resolve(strict=True)
    if clean.samefile(jp):
        raise ValueError("无字底图与日文参考图指向同一文件。")

    alignment = estimate_alignment(jp, clean)
    reliable = is_reliable_alignment(alignment)
    if engine == "ndlocr":
        ndl = get_ndlocr()
        if ndl is None:
            raise RuntimeError(
                "未配置 NDLOCR-Lite 模型，请设置环境变量 INDEX_X_NDLOCR_SRC 或 .cache/typeset/local.json[\"ndlocr_lite_src\"]，或改传 --engine rapidocr。"
            )
        result = ndl.detect_and_read(jp)
        lines = result["lines"]
        ruby_boxes = result["rubi_boxes"]
        confidence_kind = "detection"
    else:
        lines = rapidocr_lines(jp)
        ruby_boxes = []
        confidence_kind = "recognition"

    boxes = []
    for line in sorted(lines, key=lambda item: (item["box"][1], item["box"][0])):
        boxes.append(
            {
                "id": len(boxes) + 1,
                "kind": "text",
                "jp_box": line["box"],
                "clean_box": transform_box(line["box"], alignment),
                "text": line["text"],
                "confidence": line["conf"],
                "orientation": line["orientation"],
            }
        )
    for jp_box in sorted(ruby_boxes, key=lambda box: (box[1], box[0])):
        boxes.append(
            {
                "id": len(boxes) + 1,
                "kind": "ruby",
                "jp_box": jp_box,
                "clean_box": transform_box(jp_box, alignment),
                "text": None,
                "confidence": None,
                "orientation": None,
            }
        )

    out_dir = AUDIT_DIR / "plan_probe" / clean.stem
    if engine != "ndlocr":
        out_dir /= engine
    assets = (clean, jp)
    out_paths = (out_dir / "boxes.json", out_dir / "annotated.png", out_dir / "overlay.jpg")
    for path in out_paths:
        if path.exists() and any(path.samefile(asset) for asset in assets):
            raise ValueError(f"输出路径会覆盖输入素材：{path}")
    report, annotation, overlay = out_paths
    out_dir.mkdir(parents=True, exist_ok=True)
    _render_boxes(clean, boxes, alignment, reliable, annotation)
    render_overlay(jp, clean, overlay, scale=alignment["scale"], tx=alignment["tx"], ty=alignment["ty"])
    evidence = {
        "engine": engine,
        "confidence_kind": confidence_kind,
        "alignment": alignment,
        "alignment_reliable": reliable,
        "annotated": str(annotation),
        "overlay": str(overlay),
        "boxes": boxes,
    }
    report.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"report": report, **evidence}
