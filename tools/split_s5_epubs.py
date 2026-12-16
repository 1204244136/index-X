#!/usr/bin/env python3
"""外典書庫拆分工具：参考中文目录规范，将日文外典书库合订卷拆分为独立作品 EPUB 与解包目录。

对应关系与拆分范围：
- 外典書庫（１）：
    S5_01_01: 神裂火織編 (p-001 ~ p-009 + p-027 合订卷后记)
    S5_01_02: 『必要悪の教会』特別編入試験編 (p-010 ~ p-018)
    S5_01_03: ロード・トゥ・エンデュミオン (p-019 ~ p-026)
- 外典書庫（２）：
    S5_02_01: 学芸都市編 (p-001 ~ p-009 + p-021 合订卷后记)
    S5_02_02: 能力実演旅行編 (p-010 ~ p-018)
    S5_02_03: コールドゲーム (p-019 ~ p-020)
- 外典書庫（３）：
    S5_03_01: アニェーゼの魔術サイドお仕事体験編 (p-001 ~ p-009)
    S5_03_02: バイオハッカー編 (p-010 ~ p-019)
- 外典書庫（４）：
    S5_04_01: ステートバリウス編 (p-001 ~ p-009)
    S5_04_02: 御坂美琴と食蜂操祈をイチャイチャさせる完全にキレたやり方 (p-010 ~ p-024)

用法：
    python tools/split_s5_epubs.py "<BW 提取源目录>" --packed-out 打包输出目录 --unpacked-out 解包输出目录
    python tools/split_s5_epubs.py "<BW 提取源目录>" --packed-out 打包输出目录 --unpacked-out 解包输出目录 --apply

源目录必须显式传入（存放「とある魔術の禁書目録 外典書庫（N）.epub」的 BW 提取目录）。
输出必须显式指定暂存目录；默认只预览，--apply 才写入。整批作品先准备与
校验，任一源文件、页区间或契约不满足即停止，保留已有产物。
"""
from __future__ import annotations

import argparse
import posixpath
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


TOOLS = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS))

import bw_preprocess  # noqa: E402
from merge_bw_pages import add_class_pb  # noqa: E402
from xhtml_text import element_text_without_ruby  # noqa: E402
if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from edit_safety import require_edit_target  # noqa: E402
from file_transaction import staged_outputs  # noqa: E402
from epub_structure import (  # noqa: E402
    artifact_contract_issues, container_contract_issues, css_references,
    epub_zip_issues, resolve_reference,
)
from path_safety import (  # noqa: E402
    archive_member_destination,
    validate_archive_member_name,
)


@dataclass(frozen=True)
class Afterword:
    page: int
    opening: str
    # 每组有多少个非空段落。原版的双空行和中文版的分组位置不同。
    groups: tuple[int, ...]


SPLIT_SPECS = [
    # Volume 1
    {
        "vol": 1,
        "afterword": Afterword(27, "鎌池和馬です。", (1, 2, 2, 2, 2)),
        "splits": [
            ("S5_01_01", "とある魔術の禁書目録SS 神裂火織編", 1, 9),
            ("S5_01_02", "とある魔術の禁書目録SS 『必要悪の教会』特別編入試験編", 10, 18),
            ("S5_01_03", "とある魔術の禁書目録 ロード・トゥ・エンデュミオン", 19, 26),
        ]
    },
    # Volume 2
    {
        "vol": 2,
        "afterword": Afterword(21, "そんな訳でまさかの二冊目。外典書庫の二冊目ですよ！", (3, 1, 2, 2, 2)),
        "splits": [
            ("S5_02_01", "とある科学の超電磁砲SS 学芸都市編", 1, 9),
            ("S5_02_02", "とある科学の超電磁砲SS2 能力実演旅行編", 10, 18),
            ("S5_02_03", "とある科学の超電磁砲 コールドゲーム", 19, 20),
        ]
    },
    # Volume 3
    {
        "vol": 3,
        "splits": [
            ("S5_03_01", "とある魔術の禁書目録SS アニェーゼの魔術サイドお仕事体験編", 1, 9),
            ("S5_03_02", "とある魔術の禁書目録SS バイオハッカー編", 10, 19),
        ]
    },
    # Volume 4
    {
        "vol": 4,
        "splits": [
            ("S5_04_01", "とある科学の超電磁砲SS3 ステートバリウス編", 1, 9),
            ("S5_04_02", "とある魔術の禁書目録外伝 御坂美琴と食蜂操祈をイチャイチャさせる完全にキレたやり方", 10, 24),
        ]
    },
]


@dataclass
class SplitPlan:
    book_id: str
    title: str
    entries: dict[str, bytes]

    @property
    def basename(self) -> str:
        return f"【{self.book_id}】{self.title}"


def _zip_infos(entries: dict[str, bytes]) -> list[zipfile.ZipInfo]:
    infos = []
    for name in ["mimetype", *(n for n in sorted(entries) if n != "mimetype")]:
        info = zipfile.ZipInfo(name)
        info.compress_type = zipfile.ZIP_STORED if name == "mimetype" else zipfile.ZIP_DEFLATED
        infos.append(info)
    return infos


def _read_source(path: Path) -> tuple[dict[str, bytes], str]:
    with zipfile.ZipFile(path) as archive:
        infos = archive.infolist()
        for info in infos:
            validate_archive_member_name(info.filename)
        entries = {info.filename: archive.read(info.filename) for info in infos}
    issues = epub_zip_issues(infos, entries) + container_contract_issues(entries)
    if issues:
        raise ValueError(f"源 EPUB 容器不合法 {path.name}: {issues}")
    opfs = [name for name in entries if name.lower().endswith(".opf")]
    if len(opfs) != 1:
        raise ValueError(f"源 EPUB 必须有唯一 OPF {path.name}: {opfs}")
    return entries, opfs[0]


def _afterword_signature(data: bytes) -> list[tuple[str, str]]:
    """逐段保留底字及读音，允许 BW 预处理合并逐字 ruby。"""
    body = ET.fromstring(data).find("{*}body")
    if body is None:
        raise ValueError("后记缺 body")
    result = []
    for block in body.iter():
        if block.tag.rsplit("}", 1)[-1] not in {"p", "h1"}:
            continue
        base = element_text_without_ruby(block).strip()
        reading = "".join("".join(rt.itertext()) for rt in block.iterfind(".//{*}rt"))
        if base or reading:
            result.append((base, reading))
    return result


def _afterword_page(data: bytes, spec: Afterword) -> bytes:
    """把已确认的独立后记页提升为新章节，沿用正文规则合并并更新 OPF。"""
    lines = data.decode("utf-8-sig").splitlines()
    content = [line for line in lines[5:] if line.strip()]
    if (lines[3:5] != ["", ""] or content[:3] != ["<p>あとがき</p>", "<br/>", "<br/>"]
            or content[-3:] != ["</div>", "</body>", "</html>"]):
        raise ValueError("合订卷后记标题或页型不符")
    blocks = content[3:-3]
    paragraphs = [line for line in blocks if line != "<br/>"]
    signature = _afterword_signature(data)
    if (len(paragraphs) != sum(spec.groups) or len(signature) != len(paragraphs) + 1
            or any(not re.fullmatch(r"<p(?: [^>]*)?>.*</p>", line) for line in paragraphs)
            or signature[1][0] != spec.opening or signature[-1][0] != "鎌池和馬"
            or not paragraphs[-1].startswith('<p class="align-end">')):
        raise ValueError("合订卷后记段落、开头或署名不符")
    # 原版正文和致谢之间有双分隔，其后为两处分隔。只移动已有的分隔。
    preface = sum(spec.groups[:2])
    source_groups = [0]
    for line in blocks:
        if line == "<br/>":
            source_groups.append(0)
        else:
            source_groups[-1] += 1
    if source_groups != [preface, 0, *spec.groups[2:]]:
        raise ValueError("合订卷后记分隔位置变化，请核对原版")
    result = [*lines[:3], "<h1>あとがき</h1>", ""]
    for index, count in enumerate(spec.groups):
        if index:
            result.append("<br/>")
        result.extend(paragraphs[:count])
        del paragraphs[:count]
    return ("\n".join([*result, *content[-3:]]) + "\n").encode()


def _add_navigation(entries: dict[str, bytes], opf_name: str, book_id: str, title: str,
                    *, afterword: bool) -> None:
    """原版目录只列独立作品。拆分后从实际阅读顺序和章标题构建单书目录。"""
    opf = ET.fromstring(entries[opf_name])
    manifest, spine = opf.find("{*}manifest"), opf.find("{*}spine")
    if manifest is None or spine is None or not len(spine):
        raise ValueError(f"{book_id} 缺少阅读顺序")
    nav_path = posixpath.join(posixpath.dirname(opf_name), "nav.xhtml")
    if nav_path in entries or any("nav" in el.get("properties", "").split() for el in manifest):
        raise ValueError(f"{book_id} 已有导航，不能覆盖")
    paths = {el.get("id"): el.get("href") for el in manifest}
    if len(spine) != sum(p.endswith(".xhtml") for p in entries):
        raise ValueError(f"{book_id} 阅读顺序未覆盖全部章节")
    root = ET.fromstring(
        '<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"'
        ' xml:lang="ja"><head><title>目次</title></head><body><nav epub:type="toc"><ol/></nav></body></html>')
    listing = root.find(".//{*}ol")
    labels = []
    for index, ref in enumerate(spine, 1):
        href = paths.get(ref.get("idref"))
        if not href or posixpath.basename(href) != f"{book_id}-{index:02d}.xhtml":
            raise ValueError(f"{book_id} 第 {index} 个阅读单元缺失、重复或顺序有误")
        target = resolve_reference(opf_name, href)
        if target not in entries:
            raise ValueError(f"{book_id} 缺目录目标：{href}")
        doc = ET.fromstring(entries[target])
        heading = doc.find(".//{*}h1")
        if heading is None:
            if index != 1:
                raise ValueError(f"{book_id} 章节无标题：{href}")
            label = title
        else:
            for image in heading.iterfind(".//{*}img"):
                image.text = image.get("alt", "")
            label = element_text_without_ruby(heading).strip()
        if not label:
            raise ValueError(f"{book_id} 目录项为空：{href}")
        labels.append(label)
        ET.SubElement(ET.SubElement(listing, "li"), "a", href=href).text = label
    if [i for i, label in enumerate(labels, 1) if label == "あとがき"] != ([10] if afterword else []):
        raise ValueError(f"{book_id} 后记必须且仅能位于首篇第十单元")
    ET.register_namespace("", "http://www.w3.org/1999/xhtml")
    ET.register_namespace("epub", "http://www.idpf.org/2007/ops")
    ET.indent(root)
    entries[nav_path] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    ET.register_namespace("", "http://www.idpf.org/2007/opf")
    ET.SubElement(manifest, "item", {"id": "nav", "href": "nav.xhtml",
                                     "media-type": "application/xhtml+xml", "properties": "nav"})
    ET.indent(opf)
    entries[opf_name] = ET.tostring(opf, encoding="utf-8", xml_declaration=True)


def _prepare_split(
    entries: dict[str, bytes], opf_name: str, book_id: str, title: str,
    start_page: int, end_page: int, rules: list[dict],
    *, afterword: Afterword | None = None, preceding: bool = False,
) -> SplitPlan:
    target_pages = {f"p-{number:03d}.xhtml" for number in range(start_page, end_page + 1)}
    if afterword:
        target_pages.add(f"p-{afterword.page:03d}.xhtml")
    by_basename: dict[str, list[str]] = {}
    for name in entries:
        by_basename.setdefault(name.rsplit("/", 1)[-1], []).append(name)
    missing = sorted(target_pages - set(by_basename))
    duplicate = sorted(page for page in target_pages if len(by_basename.get(page, [])) > 1)
    if missing or duplicate:
        raise ValueError(f"{book_id} 页区间不完整；缺页={missing}，重复页={duplicate}")
    selected = {by_basename[page][0] for page in target_pages}
    extra = by_basename[f"p-{afterword.page:03d}.xhtml"][0] if afterword else None
    # 重建目录的作品只从实际引用收集样式和嵌套依赖，其他作品沿用原拆分合同。
    split_entries = {
        name: data for name, data in entries.items()
        if name == "mimetype" or name.startswith("META-INF/")
        or (name.lower().endswith(".css") and not (afterword or preceding))
        or name in selected
    }

    # Keep resources referenced by selected pages/CSS/SVG, including nested images/fonts.
    pending = list(split_entries)
    checked: set[str] = set()
    while pending:
        source = pending.pop()
        if source in checked or not source.lower().endswith((".xhtml", ".html", ".htm", ".svg", ".css")):
            continue
        checked.add(source)
        text = split_entries[source].decode("utf-8-sig", errors="strict")
        if source.lower().endswith(".css"):
            references = [ref.value for ref in css_references(split_entries[source])]
        else:
            document = ET.fromstring(text)
            references = [value for element in document.iter() for attr, value in element.attrib.items()
                          if attr.rsplit("}", 1)[-1].casefold() in {"src", "href", "poster"}]
        for reference in references:
            resolved = resolve_reference(source, reference)
            if resolved is None or resolved == source:
                continue
            # Other XHTML pages belong to another split; the artifact gate reports
            # such cross-work links instead of importing another work's text.
            if resolved in entries and not resolved.lower().endswith(bw_preprocess.XHTML_SUFFIXES):
                if resolved not in split_entries:
                    split_entries[resolved] = entries[resolved]
                    pending.append(resolved)

    opf = ET.fromstring(entries[opf_name])
    namespace = opf.tag.partition("}")[0].lstrip("{") if "}" in opf.tag else ""
    if namespace:
        ET.register_namespace("", namespace)
    ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
    def local(element: ET.Element) -> str:
        return element.tag.rsplit("}", 1)[-1]
    manifest = next((element for element in opf if local(element) == "manifest"), None)
    spine = next((element for element in opf if local(element) == "spine"), None)
    if manifest is None or spine is None:
        raise ValueError(f"{book_id} OPF 缺 manifest/spine")
    kept_ids: set[str] = set()
    for item in list(manifest):
        resolved = resolve_reference(opf_name, item.get("href", ""))
        if resolved in split_entries:
            kept_ids.add(item.get("id", ""))
        else:
            manifest.remove(item)
    for item in list(spine):
        if item.get("idref") not in kept_ids:
            spine.remove(item)
    if spine.get("toc") not in kept_ids:
        spine.attrib.pop("toc", None)
    for element in opf.iter():
        if local(element) == "title":
            element.text = title
            break
    for element in list(opf):
        if local(element) == "guide":
            for reference in list(element):
                if resolve_reference(opf_name, reference.get("href", "")) not in split_entries:
                    element.remove(reference)
    ET.indent(opf, space="  ")
    split_entries[opf_name] = ET.tostring(opf, encoding="utf-8", xml_declaration=True)

    for name in list(split_entries):
        if name.lower().endswith(bw_preprocess.XHTML_SUFFIXES):
            transformed, _ = bw_preprocess.transform_bytes(split_entries[name], rules)
            if afterword and name == extra:
                transformed = _afterword_page(transformed, afterword)
            problems = bw_preprocess.verify_text(transformed.decode("utf-8-sig"))
            if problems:
                raise ValueError(f"{book_id} 预处理模板不满足契约 {name}: {problems}")
            split_entries[name] = transformed
    renames = bw_preprocess.pairing_header_renames(split_entries, book_id, None)
    if renames:
        split_entries = bw_preprocess.apply_entry_renames(split_entries, renames)
    split_entries, infos, _notes = bw_preprocess.merge_epub_pages(
        split_entries, book_id, _zip_infos(split_entries),
    )
    if afterword or preceding:
        chapters = sorted(n for n in split_entries if n.endswith(".xhtml"))
        if not chapters:
            raise ValueError(f"{book_id} 缺少章节")
        last = chapters[-1]
        if preceding and any("あとがき" == element_text_without_ruby(el).strip()
                             for name in chapters for el in ET.fromstring(split_entries[name]).iter()
                             if el.tag.rsplit("}", 1)[-1] in {"p", "h1"}):
            raise ValueError(f"{book_id} 末篇仍含合订卷后记")
        if afterword:
            if (not last.endswith(f"/{book_id}-10.xhtml")
                    or _afterword_signature(entries[extra]) != _afterword_signature(split_entries[last])):
                raise ValueError(f"{book_id} 后记表头、底字或注音不符")
        else:
            # 原始最后一个故事段落和合订卷后记之间仍有分页边界。
            lines = split_entries[last].decode("utf-8-sig").splitlines()
            if not lines[-2].startswith("<p") or not lines[-2].endswith("</p>"):
                raise ValueError(f"{book_id} 末段页型变化")
            lines[-2] = add_class_pb(lines[-2])
            split_entries[last] = ("\n".join(lines) + "\n").encode()
        _add_navigation(split_entries, opf_name, book_id, title, afterword=bool(afterword))
        infos = _zip_infos(split_entries)
    bw_preprocess.inject_pb_css(split_entries)
    issues = container_contract_issues(split_entries) + artifact_contract_issues(split_entries, book_id)
    issues.extend(epub_zip_issues(infos, split_entries))
    for name, data in split_entries.items():
        if name.lower().endswith(bw_preprocess.XHTML_SUFFIXES):
            issues.extend((name, problem) for problem in bw_preprocess.verify_text(
                data.decode("utf-8-sig"), merged=True,
            ))
    if issues:
        raise ValueError(f"{book_id} 产物契约校验失败: {issues}")
    return SplitPlan(book_id, title, split_entries)


def prepare_split_plans(src_dir: Path, specs: list[dict] | None = None) -> list[SplitPlan]:
    if not src_dir.is_dir():
        raise ValueError(f"BW 提取源目录不存在：{src_dir}")
    specs = SPLIT_SPECS if specs is None else specs
    rules = bw_preprocess.load_rules(None)
    plans: list[SplitPlan] = []
    for spec in specs:
        vol = spec["vol"]
        name = f"とある魔術の禁書目録 外典書庫（{chr(0xFF10 + vol)}）.epub"
        path = src_dir / name
        if not path.is_file():
            raise ValueError(f"缺少拆分源：{path}")
        entries, opf_name = _read_source(path)
        afterword = spec.get("afterword")
        splits = spec["splits"]
        if afterword:
            # 首篇和末篇共用同一份拆分计划。必须整卷覆盖且后记只分配一次。
            expected = [f"p-{i:03d}.xhtml" for i in range(1, afterword.page + 1)]
            pages = [posixpath.basename(p) for p in entries if re.fullmatch(r"p-\d+\.xhtml", posixpath.basename(p))]
            package = ET.fromstring(entries[opf_name])
            hrefs = {el.get("id"): el.get("href", "") for el in package.findall(".//{*}manifest/{*}item")}
            order = [posixpath.basename(hrefs.get(el.get("idref"), ""))
                     for el in package.findall(".//{*}spine/{*}itemref")]
            assigned = [i for _, _, start, end in splits for i in range(start, end + 1)]
            if (sorted(pages) != expected or assigned != list(range(1, afterword.page))
                    or [p for p in order if p in expected] != expected):
                raise ValueError(f"外典 {vol} 的分页或后记归属不符")
        for i, (book_id, title, start, end) in enumerate(splits):
            plans.append(_prepare_split(
                entries, opf_name, book_id, title, start, end, rules,
                afterword=afterword if i == 0 else None,
                preceding=bool(afterword and i == len(splits) - 1),
            ))
    if not plans:
        raise ValueError("没有找到可拆分的作品")
    names = [plan.basename for plan in plans]
    if len(names) != len(set(names)):
        raise ValueError("拆分计划包含重复输出作品")
    return plans


def validate_outputs(src_dir: Path, packed: Path, unpacked: Path) -> None:
    for path in (packed, unpacked):
        require_edit_target(path, staging=True)
        if path == src_dir or path.is_relative_to(src_dir) or src_dir.is_relative_to(path):
            raise ValueError(f"输出目录不得与源目录重叠：{path}")
    if packed == unpacked or packed.is_relative_to(unpacked) or unpacked.is_relative_to(packed):
        raise ValueError("打包与解包输出目录不得重叠")


def apply_split_plans(plans: list[SplitPlan], packed: Path, unpacked: Path) -> None:
    """Install every packed and unpacked book in one staged batch."""
    for root in (packed, unpacked):
        require_edit_target(root, staging=True)
    outputs = [(packed / f"{plan.basename}.epub", unpacked / plan.basename) for plan in plans]
    with staged_outputs(target for pair in outputs for target in pair) as staged:
        for plan, (epub, directory) in zip(plans, outputs):
            with zipfile.ZipFile(staged[epub], "w") as archive:
                for info in _zip_infos(plan.entries):
                    archive.writestr(info, plan.entries[info.filename])
            book_dir = staged[directory]
            book_dir.mkdir()
            for name, data in plan.entries.items():
                destination = archive_member_destination(book_dir, name)
                if name.endswith("/"):
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(data)


def split_and_process_s5(
    src_dir: Path, packed_out_dir: Path, unpacked_out_dir: Path, *, apply: bool = False,
) -> int:
    src_dir, packed_out_dir, unpacked_out_dir = (
        path.resolve() for path in (src_dir, packed_out_dir, unpacked_out_dir)
    )
    try:
        validate_outputs(src_dir, packed_out_dir, unpacked_out_dir)
        plans = prepare_split_plans(src_dir)
        for plan in plans:
            print(f"[校验通过] {plan.book_id}: {len(plan.entries)} 个条目 -> {plan.basename}")
        if apply:
            apply_split_plans(plans, packed_out_dir, unpacked_out_dir)
        print(f"{'已写入' if apply else '预览'}：{len(plans)} 部作品" + ("" if apply else "（加 --apply 写入）"))
        return 0
    except Exception as exc:
        print(f"[阻断] S5 拆分未完成：{exc}", file=sys.stderr)
        return 1


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="外典书库拆分：整批预检后输出独立作品到显式暂存目录")
    parser.add_argument("src", type=Path, help="BW 提取源目录")
    parser.add_argument("--packed-out", required=True, type=Path, help="打包产物暂存目录（不得在项目缓存/OneDrive 中）")
    parser.add_argument("--unpacked-out", required=True, type=Path, help="解包产物暂存目录（不得在项目缓存/OneDrive 中）")
    parser.add_argument("--apply", action="store_true", help="写入；默认只预检与预览")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    configure_output()
    args = parse_args(argv)
    return split_and_process_s5(args.src, args.packed_out, args.unpacked_out, apply=args.apply)


if __name__ == "__main__":
    raise SystemExit(main())
