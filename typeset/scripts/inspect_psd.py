import re
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import MAPPING_DOC as DOC, PSD_ROOT


def parse_psd_layers(path: Path):
    data = path.read_bytes()
    if data[:4] != b"8BPS":
        return {"error": f"Not a PSD file: magic={data[:4]!r}"}
    version, = struct.unpack(">H", data[4:6])
    channels, height, width, depth, color_mode = struct.unpack(">HIIHH", data[12:26])
    pos = 26
    cm_len, = struct.unpack(">I", data[pos : pos + 4])
    pos += 4 + cm_len
    ir_len, = struct.unpack(">I", data[pos : pos + 4])
    pos += 4 + ir_len
    lmi_len, = struct.unpack(">I", data[pos : pos + 4])
    lmi_end = pos + 4 + lmi_len
    pos += 4
    if version == 1:
        li_len, = struct.unpack(">I", data[pos : pos + 4])
        pos += 4
    else:
        li_len, = struct.unpack(">Q", data[pos : pos + 8])
        pos += 8
    li_end = pos + li_len
    layer_count, = struct.unpack(">h", data[pos : pos + 2])
    pos += 2
    n_layers = abs(layer_count)
    layers = []
    for _ in range(n_layers):
        top, left, bottom, right, ch_count = struct.unpack(">iiiiH", data[pos : pos + 18])
        pos += 18
        for _c in range(ch_count):
            if version == 1:
                _cid, _clen = struct.unpack(">hI", data[pos : pos + 6])
                pos += 6
            else:
                _cid, _clen = struct.unpack(">hQ", data[pos : pos + 10])
                pos += 10
        blend_sig = data[pos : pos + 4]
        blend_key = data[pos + 4 : pos + 8]
        opacity, clipping, flags, _filler = struct.unpack(">BBBB", data[pos + 8 : pos + 12])
        pos += 12
        extra_len, = struct.unpack(">I", data[pos : pos + 4])
        extra_start = pos + 4
        extra_end = extra_start + extra_len
        p = extra_start
        mask_len, = struct.unpack(">I", data[p : p + 4])
        p += 4 + mask_len
        br_len, = struct.unpack(">I", data[p : p + 4])
        p += 4 + br_len
        name_len = data[p]
        pascal_name = data[p + 1 : p + 1 + name_len].decode("gbk", errors="replace")
        p += 1 + name_len
        while (p - extra_start) % 4 != 0:
            p += 1

        unicode_name = None
        tysh_fonts = []
        tysh_texts = []
        add_keys = []
        lsct_type = None
        while p + 12 <= extra_end:
            sig = data[p : p + 4]
            if sig not in (b"8BIM", b"8B64"):
                break
            key = data[p + 4 : p + 8].decode("ascii", errors="replace")
            add_keys.append(key)
            if version == 2 and key in ("LMsk", "Lr16", "Lr32", "Layr", "Mt16", "Mt32", "Mtrn", "Alph", "FMsk", "lnk2", "FEid", "FXid", "PxSD"):
                dlen, = struct.unpack(">Q", data[p + 8 : p + 16])
                dstart = p + 16
            else:
                dlen, = struct.unpack(">I", data[p + 8 : p + 12])
                dstart = p + 12
            payload = data[dstart : dstart + dlen]
            if key == "luni" and len(payload) >= 4:
                uc_len, = struct.unpack(">I", payload[:4])
                unicode_name = payload[4 : 4 + uc_len * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
            elif key in ("lsct", "lsdk") and len(payload) >= 4:
                lsct_type, = struct.unpack(">I", payload[:4])
            elif key in ("TySh", "tySh"):
                # Search UTF-16BE Text descriptor (/Txt ) and EngineData fonts (/Name (...))
                # Descriptor contains 'Txt ' + 'TEXT' + uint32 char_len + utf16-be chars
                idx_txt = payload.find(b"Txt TEXT")
                if idx_txt != -1:
                    clen, = struct.unpack(">I", payload[idx_txt + 8 : idx_txt + 12])
                    raw_t = payload[idx_txt + 12 : idx_txt + 12 + clen * 2].decode("utf-16-be", errors="replace").rstrip("\x00")
                    tysh_texts.append(raw_t.replace("\r", "\\n"))
                # EngineData has /Name (FontPostScriptName) in UTF-16BE or ASCII inside parentheses
                for m in re.finditer(rb"/Name\s*\((.*?)\)", payload, re.S):
                    val = m.group(1)
                    if val.startswith(b"\xfe\xff"):
                        tysh_fonts.append(val[2:].decode("utf-16-be", errors="replace"))
                    else:
                        tysh_fonts.append(val.decode("latin1", errors="replace"))
                # Also look for EngineData UTF-16BE strings under /Text ( ... )
                if not tysh_texts:
                    for m in re.finditer(rb"/Text\s*\(\xfe\xff(.*?)\)", payload, re.S):
                        tysh_texts.append(m.group(1).decode("utf-16-be", errors="replace").replace("\r", "\\n"))
            p = dstart + dlen
            if dlen % 2 == 1:
                # 8BIM additional info padded to even or 4-byte depending on block; inspect alignment
                pass
            # In PSD spec additional layer info is padded to multiple of 4 (or 2 for some keys); check next sig
            for pad in (0, 1, 2, 3):
                if p + pad + 4 <= extra_end and data[p + pad : p + pad + 4] in (b"8BIM", b"8B64"):
                    p += pad
                    break

        visible = not bool(flags & 2)
        layers.append({
            "name": unicode_name if unicode_name is not None else pascal_name,
            "visible": visible,
            "bounds": (left, top, right, bottom),
            "is_text": "TySh" in add_keys or "tySh" in add_keys,
            "lsct": lsct_type,
            "fonts": list(dict.fromkeys(tysh_fonts)),
            "texts": tysh_texts,
            "keys": add_keys,
        })
        pos = extra_end

    return {
        "version": version,
        "size": (width, height),
        "depth": depth,
        "color_mode": color_mode,
        "layer_count_raw": layer_count,
        "layers": layers,
    }


def main():
    txt = DOC.read_text(encoding="utf-8")
    if "## 5. 需要重新嵌字的图片清单" in txt:
        s5 = txt.split("## 5. 需要重新嵌字的图片清单", 1)[1].split("## 6.", 1)[0]
    else:
        s5 = txt.split("## 五、需要重新嵌字的图片清单", 1)[1].split("## 六、", 1)[0]
    s5_items = []
    for line in s5.splitlines():
        if line.startswith("| ") and not line.startswith("| 卷号") and not line.startswith("| ---"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            s5_items.append((cols[0], cols[1], cols[2], cols[3]))

    # Index all files inside PSD_ROOT
    all_files = {}
    all_exts = {}
    for p in PSD_ROOT.rglob("*"):
        if p.is_file():
            all_files.setdefault(p.stem.lower(), []).append(p)
            all_exts[p.suffix.lower()] = all_exts.get(p.suffix.lower(), 0) + 1

    print("PSD_ROOT file extensions:", all_exts)
    matched_psd = 0
    matched_other = 0
    missing = []
    prio_stats = {"高": [0, 0], "中": [0, 0], "低": [0, 0]}  # [has_psd, total]
    sample_targets = []
    for vol, img, prio, cat in s5_items:
        prio_stats[prio][1] += 1
        stem = Path(img).stem.lower()
        cands = all_files.get(stem, [])
        psds = [c for c in cands if c.suffix.lower() in (".psd", ".psb")]
        if psds:
            matched_psd += 1
            prio_stats[prio][0] += 1
            if img in (
                "S1_01-Illustrations1.jpg", "S1_02-Illustrations4.jpg", "S1_18-Illustrations2.jpg",
                "S1_18-Illustrations3.jpg", "S2_15-Deputy_cover.jpg", "S2_16-Deputy_cover.jpg",
                "S3_02-Illustrations2.jpg", "S4_05-Illustrations1.jpg", "S5_01_03-Contents.jpg",
                "S6_24.06.07-Illustrations1.jpg",
            ):
                sample_targets.append((vol, img, psds[0]))
        elif cands:
            matched_other += 1
            missing.append((vol, img, prio, [c.name for c in cands]))
        else:
            missing.append((vol, img, prio, []))

    print(f"Section 5 total={len(s5_items)}: matched_psd={matched_psd}, matched_other={matched_other}, missing={len(missing)}")
    print("By priority (has_psd / total):", prio_stats)
    if missing:
        print("Missing / non-PSD items (up to 30):")
        for m in missing[:30]:
            print(" ", m)

    # Also check how many of the 161 PSDs have text layers vs raster only
    text_layer_imgs = 0
    no_text_layer_imgs = []
    fonts_used = {}
    for vol, img, prio, cat in s5_items:
        stem = Path(img).stem.lower()
        psds = [c for c in all_files.get(stem, []) if c.suffix.lower() in (".psd", ".psb")]
        if not psds:
            continue
        res = parse_psd_layers(psds[0])
        if "error" in res:
            no_text_layer_imgs.append((vol, img, prio, res["error"]))
            continue
        tlayers = [L for L in res["layers"] if L["is_text"]]
        if tlayers:
            text_layer_imgs += 1
            for tl in tlayers:
                for f in tl["fonts"]:
                    fonts_used[f] = fonts_used.get(f, 0) + 1
        else:
            no_text_layer_imgs.append((vol, img, prio, f"0 text layers ({len(res['layers'])} total layers)"))

    print(f"\nAcross {matched_psd} matched PSDs: with_TySh_text_layers={text_layer_imgs}, without_text_layers={len(no_text_layer_imgs)}")
    print("Top fonts across PSDs:")
    for f, cnt in sorted(fonts_used.items(), key=lambda kv: -kv[1])[:30]:
        print(f"  {f}: {cnt}")
    if no_text_layer_imgs:
        print("PSDs without TySh text layers (first 25):")
        for item in no_text_layer_imgs[:25]:
            print(" ", item)

    print("\n--- Detailed inspection of key sample PSDs ---")
    for vol, img, p in sample_targets:
        res = parse_psd_layers(p)
        print(f"\n[{vol}] {p.name} ({res.get('size')} mode={res.get('color_mode')}, layers={len(res.get('layers', []))})")
        for i, L in enumerate(res.get("layers", [])):
            if L["lsct"] in (1, 2, 3):
                kind = "GROUP_END" if L["lsct"] == 3 else "GROUP"
            elif L["is_text"]:
                kind = "TEXT"
            else:
                kind = "PIXEL/OTHER"
            extra = f" fonts={L['fonts']} texts={L['texts']}" if L["is_text"] else ""
            print(f"  {i:02d} {'[V]' if L['visible'] else '[H]'} {kind:10s} name={L['name']!r}{extra}")


if __name__ == "__main__":
    main()
