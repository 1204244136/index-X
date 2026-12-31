"""Check local documentation links, tool cluster contracts and single-source rules."""
from __future__ import annotations

import argparse
import ast
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output

REPO_ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^\]\n]+\]\((<[^>]+>|[^)\n]+)\)")
TOOL_FILE = re.compile(r"`([A-Za-z0-9_.-]+\.(?:py|ps1|json))`")
TOOL_NAME = re.compile(r"([A-Za-z0-9_.-]+\.(?:py|ps1|json))")
TEST_FILE = re.compile(r"\b(test_[A-Za-z0-9_]+\.py)\b")
CLUSTER_ID = re.compile(r"\b(C\d+)\b")
BACKTICK_SPAN = re.compile(r"`([^`]+)`")
# 活跃文档开头允许回指文档索引的最大行范围（现有文档均在 10 行以内）
BACK_POINTER_HEAD_LINES = 20

# ── 工具簇合同：tools/README.md 的结构必须自洽，缺结构即报错而不是静默跳过 ──
CLUSTER_SECTION = re.compile(r"^(C\d+)\s+(\S.*)$")
MEMBER_COLUMNS = ("工具", "入口命令", "读写范围", "门禁与失败边界", "测试")
PLAN_MARK = re.compile(r"【(P\d+|无)】")
PLAN_ROW = re.compile(r"^P\d+$")
INDEX_COUNT = re.compile(r"^\d+$")
CLI_COMMAND = re.compile(r"`(?:python |\./tools/)")
INDEX_SECTION = "簇索引"
ROUTER_SECTION = "路由"
PLAN_SECTION = "阻塞与恢复"


_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING_ANCHOR_RE = re.compile(r"^#{1,6}\s+(.+?)\s*#*\s*$")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_SLUG_STRIP_RE = re.compile(r"[^\w\s-]")
_HTML_ID_RE = re.compile(r'\bid\s*=\s*[\'"]([^\'"]+)[\'"]')
_HEADING_HASH_RE = re.compile(r"^#{2,3}\s")


def prose(text: str) -> str:
    # Preserve line numbers while excluding examples inside fenced code blocks.
    fenced = False
    lines = []
    for line in text.splitlines():
        if _FENCE_RE.match(line):
            fenced = not fenced
            lines.append("")
        else:
            lines.append("" if fenced else line)
    return "\n".join(lines)


def anchors(text: str, *, _prose_text: str | None = None) -> set[str]:
    result: set[str] = set()
    counts: dict[str, int] = {}
    body = _prose_text if _prose_text is not None else prose(text)
    for line in body.splitlines():
        match = _HEADING_ANCHOR_RE.match(line)
        if not match:
            continue
        heading = _HTML_TAG_RE.sub("", match.group(1)).lower()
        slug = _SLUG_STRIP_RE.sub("", heading).replace(" ", "-")
        number = counts.get(slug, 0)
        counts[slug] = number + 1
        result.add(f"{slug}-{number}" if number else slug)
    result.update(_HTML_ID_RE.findall(text))
    return result


def _active_markdown_files(root: Path) -> list[Path]:
    """Return active repository Markdown docs (excluding frozen archives)."""
    files = [root / "README.md", root / "AGENTS.md", root / "tools/README.md"]
    docs_dir = root / "docs"
    if docs_dir.is_dir():
        files += [
            p for p in sorted(docs_dir.rglob("*.md"))
            if "archive" not in p.relative_to(docs_dir).parts
        ]
    agents_dir = root / ".agents"
    if agents_dir.is_dir():
        files += sorted(agents_dir.rglob("*.md"))
    typeset_dir = root / "typeset"
    if typeset_dir.is_dir():
        files += sorted(typeset_dir.rglob("*.md"))
    return files


def _has_main_guard(source_path: Path) -> bool:
    """Detect a real `if __name__ == "__main__":` guard via AST."""
    if not source_path.is_file():
        return False
    raw = source_path.read_text(encoding="utf-8-sig", errors="replace")
    try:
        tree = ast.parse(raw)
    except SyntaxError:
        return "__main__" in raw
    for node in tree.body:
        if not isinstance(node, ast.If):
            continue
        test = node.test
        if isinstance(test, ast.Compare) and len(test.comparators) == 1:
            left, right = test.left, test.comparators[0]
            if (
                isinstance(left, ast.Name)
                and left.id == "__name__"
                and isinstance(right, ast.Constant)
                and right.value == "__main__"
            ):
                return True
            if (
                isinstance(right, ast.Name)
                and right.id == "__name__"
                and isinstance(left, ast.Constant)
                and left.value == "__main__"
            ):
                return True
    return False


def audit(root: Path) -> list[str]:
    issues = []
    text_cache: dict[Path, str] = {}
    prose_cache: dict[Path, str] = {}
    anchor_cache: dict[Path, set[str]] = {}

    def read_cached(path: Path) -> str:
        val = text_cache.get(path)
        if val is None:
            val = path.read_text(encoding="utf-8-sig")
            text_cache[path] = val
        return val

    def prose_cached(path: Path) -> str:
        val = prose_cache.get(path)
        if val is None:
            val = prose(read_cached(path))
            prose_cache[path] = val
        return val

    def anchors_cached(path: Path) -> set[str]:
        val = anchor_cache.get(path)
        if val is None:
            val = anchors(read_cached(path), _prose_text=prose_cached(path))
            anchor_cache[path] = val
        return val

    files = _active_markdown_files(root)
    for path in files:
        if not path.is_file():
            issues.append(f"缺少文档：{path.relative_to(root)}")
            continue
        raw_bytes = path.read_bytes()
        rel_posix = path.relative_to(root).as_posix()
        if raw_bytes.startswith(b"\xef\xbb\xbf"):
            issues.append(f"{rel_posix}: 活跃 Markdown 不得包含 UTF-8 BOM")
        if b"\r\n" in raw_bytes:
            issues.append(f"{rel_posix}: 活跃 Markdown 必须使用 LF 行尾（发现 CRLF）")
        text = prose_cached(path)
        for match in LINK.finditer(text):
            value = match.group(1).strip().strip("<>")
            parsed = urlsplit(value)
            if parsed.scheme or value.startswith("//"):
                continue
            target = path.parent / unquote(parsed.path) if parsed.path else path
            line = text[:match.start()].count("\n") + 1
            location = f"{rel_posix}:{line}"
            if not target.exists():
                issues.append(f"{location}: 本地链接不存在：{value}")
            elif parsed.fragment and target.suffix.lower() == ".md":
                if unquote(parsed.fragment) not in anchors_cached(target):
                    issues.append(f"{location}: 标题锚点不存在：{value}")
    index = root / "tools/README.md"
    if index.is_file():
        text = read_cached(index)
        tool_files = [
            path for path in sorted((root / "tools").iterdir())
            if path.is_file() and path.suffix in {".py", ".ps1", ".json"}
        ]
        for path in tool_files:
            if f"`{path.name}`" not in text:
                issues.append(f"tools/README.md: 缺少工具/配置职责：{path.name}")
        if tool_files:
            issues.extend(tool_cluster_issues(root, prose_cached(index)))
    doc_index = root / "docs" / "README.md"
    if doc_index.is_file():
        index_resolved = doc_index.resolve()
        index_text = read_cached(doc_index)
        # 非归档 docs/**/*.md 必须登记进文档索引；archive/ 按目录登记，不逐项要求
        for path in sorted((root / "docs").rglob("*.md")):
            rel_doc = path.relative_to(root / "docs")
            if rel_doc.name != "README.md" and "archive" not in rel_doc.parts and rel_doc.as_posix() not in index_text:
                issues.append(f"docs/README.md: 缺少文档登记：{rel_doc.as_posix()}")
        # 活跃文档（含 docs/agents/ 与 typeset/）开头必须保留回指索引的入口；冻结归档不在此列
        for path in files:
            if not path.is_file() or path.resolve() == index_resolved:
                continue
            head = "\n".join(prose_cached(path).splitlines()[:BACK_POINTER_HEAD_LINES])
            linked = False
            for match in LINK.finditer(head):
                value = match.group(1).strip().strip("<>")
                parsed = urlsplit(value)
                if parsed.scheme or value.startswith("//") or not parsed.path:
                    continue
                if (path.parent / unquote(parsed.path)).resolve() == index_resolved:
                    linked = True
                    break
            if not linked:
                issues.append(f"{path.relative_to(root).as_posix()}: 开头缺少回指文档索引的入口")
    issues += single_source_issues(root, _read_cached=read_cached, _prose_cached=prose_cached)
    return issues


def markdown_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def markdown_tables(lines: list[str]) -> list[tuple[int, list[str], list[list[str]]]]:
    """Return (start index, headers, data rows) for every top-level Markdown table."""
    tables: list[tuple[int, list[str], list[list[str]]]] = []
    index = 0
    while index < len(lines):
        if not lines[index].lstrip().startswith("|"):
            index += 1
            continue
        start = index
        block: list[str] = []
        while index < len(lines) and lines[index].lstrip().startswith("|"):
            block.append(lines[index])
            index += 1
        if len(block) >= 2:
            tables.append((start, markdown_cells(block[0]), [markdown_cells(row) for row in block[2:]]))
    return tables


def level2_sections(text: str) -> list[tuple[str, int, int]]:
    """(heading, start, end) for `## ` sections; end is exclusive and line-indexed."""
    lines = text.splitlines()
    heads = [index for index, line in enumerate(lines) if line.startswith("## ")]
    sections: list[tuple[str, int, int]] = []
    for position, start in enumerate(heads):
        end = heads[position + 1] if position + 1 < len(heads) else len(lines)
        sections.append((lines[start][3:].strip(), start, end))
    return sections


def tool_cluster_issues(root: Path, text: str) -> list[str]:
    """Enforce the cluster contract: one cluster per tool, indexed and self-consistent."""
    issues: list[str] = []
    lines = text.splitlines()
    members_by_cluster: dict[str, list[str]] = {}
    referenced_plans: set[str] = set()
    referenced_tests: set[str] = set()
    tests_dir = root / "tools" / "tests"

    for heading, start, end in level2_sections(text):
        match = CLUSTER_SECTION.match(heading)
        if not match:
            continue
        cluster = match.group(1)
        members: list[str] | None = None
        for table_start, headers, rows in markdown_tables(lines[start:end]):
            if tuple(headers[: len(MEMBER_COLUMNS)]) != MEMBER_COLUMNS:
                continue
            members = []
            for offset, row in enumerate(rows):
                line_no = start + table_start + 3 + offset
                if len(row) < len(MEMBER_COLUMNS):
                    issues.append(f"tools/README.md:{line_no}: 成员表列数不足（{cluster} 要求 {'｜'.join(MEMBER_COLUMNS)}）")
                    continue
                found = TOOL_FILE.findall(row[0])
                if len(found) != 1:
                    issues.append(f"tools/README.md:{line_no}: 成员表每行必须恰好登记一个工具（{cluster}）：{row[0] or '（空）'}")
                    continue
                members.append(found[0])
                if cluster == "C0":
                    if "无 CLI" not in row[1]:
                        issues.append(f"tools/README.md:{line_no}: C0 的入口命令列必须写「无 CLI」（{found[0]}）")
                elif "无 CLI" not in row[1] and not CLI_COMMAND.search(row[1]):
                    issues.append(f"tools/README.md:{line_no}: 入口命令必须是反引号命令，或显式写「无 CLI」（{found[0]}）")
                marks = PLAN_MARK.findall(row[3])
                if not marks:
                    issues.append(f"tools/README.md:{line_no}: 门禁与失败边界必须写【P<n>】或【无】（{found[0]}）")
                referenced_plans.update(mark for mark in marks if mark != "无")
                for test_name in TEST_FILE.findall(row[4]):
                    referenced_tests.add(test_name)
                    if tests_dir.is_dir() and not (tests_dir / test_name).is_file():
                        issues.append(f"tools/README.md:{line_no}: 成员表引用的测试文件不存在：tools/tests/{test_name}")
            break
        if members is None:
            issues.append(f"tools/README.md: {cluster} 节缺少成员表（列：{'｜'.join(MEMBER_COLUMNS)}）")
            continue
        members_by_cluster[cluster] = members

    if not members_by_cluster:
        issues.append("tools/README.md: 缺少簇节与成员表（形如 `## C1 同步与发布`）")
        return issues

    if tests_dir.is_dir():
        for test_path in sorted(tests_dir.glob("test_*.py")):
            if test_path.name not in referenced_tests and f"`{test_path.name}`" not in text:
                issues.append(f"tools/README.md: 测试文件未在工具合同登记：tools/tests/{test_path.name}")

    counts: dict[str, int] = {}
    for members in members_by_cluster.values():
        for tool in members:
            counts[tool] = counts.get(tool, 0) + 1
    for path in sorted((root / "tools").iterdir()):
        if not path.is_file() or path.suffix not in {".py", ".ps1", ".json"}:
            continue
        count = counts.get(path.name, 0)
        if count == 0:
            issues.append(f"tools/README.md: 工具未被任何簇成员表登记：{path.name}")
        elif count > 1:
            issues.append(f"tools/README.md: 工具在多个簇成员表重复登记：{path.name}（{count} 处）")

    for cluster, members in members_by_cluster.items():
        for tool in members:
            if not tool.endswith(".py"):
                continue
            source = root / "tools" / tool
            has_main = _has_main_guard(source)
            if cluster == "C0" and has_main:
                issues.append(f"tools/README.md: 有 __main__ 的工具不得登记在 C0：{tool}")
            elif cluster != "C0" and not has_main:
                issues.append(f"tools/README.md: 无 __main__ 的模块必须登记在 C0：{tool}")

    issues.extend(cluster_index_issues(lines, text, members_by_cluster))
    issues.extend(router_issues(lines, text, members_by_cluster))
    issues.extend(plan_issues(lines, text, referenced_plans))
    return issues


def cluster_index_issues(
    lines: list[str], text: str, members_by_cluster: dict[str, list[str]]
) -> list[str]:
    issues: list[str] = []
    rows_found = None
    for heading, start, end in level2_sections(text):
        if heading != INDEX_SECTION:
            continue
        for table_start, headers, rows in markdown_tables(lines[start:end]):
            if headers and headers[0] == "簇":
                rows_found = (start + table_start, rows)
                break
    if rows_found is None:
        return [f"tools/README.md: 缺少「## {INDEX_SECTION}」表（首列必须是 `C1 同步与发布` 形式的簇号）"]
    base, rows = rows_found
    declared: dict[str, int] = {}
    for offset, row in enumerate(rows):
        line_no = base + 3 + offset
        match = CLUSTER_SECTION.match(row[0]) if row else None
        if not match:
            issues.append(f"tools/README.md:{line_no}: 簇索引首列必须形如 `C1 同步与发布`")
            continue
        cluster = match.group(1)
        numbers = [cell for cell in row[1:] if INDEX_COUNT.match(cell)]
        if len(numbers) != 1:
            issues.append(f"tools/README.md:{line_no}: 簇索引必须恰好给出一列入（{cluster} 入口数）")
            continue
        declared[cluster] = int(numbers[0])
    for cluster, members in members_by_cluster.items():
        if cluster not in declared:
            issues.append(f"tools/README.md: 簇索引缺少 {cluster}")
        elif declared[cluster] != len(members):
            issues.append(
                f"tools/README.md: {cluster} 入口数与成员表不一致（索引 {declared[cluster]}／成员表 {len(members)}）")
    for cluster in declared:
        if cluster not in members_by_cluster:
            issues.append(f"tools/README.md: 簇索引登记了没有成员表的 {cluster}")
    return issues


def router_issues(lines: list[str], text: str, members_by_cluster: dict[str, list[str]]) -> list[str]:
    issues: list[str] = []
    owner = {tool: cluster for cluster, members in members_by_cluster.items() for tool in members}
    found = False
    for heading, start, end in level2_sections(text):
        if heading != ROUTER_SECTION:
            continue
        found = True
        for table_start, _, rows in markdown_tables(lines[start:end]):
            for offset, row in enumerate(rows):
                line_no = start + table_start + 3 + offset
                declared_clusters = set(CLUSTER_ID.findall(row[1])) if len(row) >= 2 else set()
                row_tools: set[str] = set()
                for cell in row:
                    for span in BACKTICK_SPAN.findall(cell):
                        row_tools.update(TOOL_NAME.findall(span))
                for tool in sorted(row_tools):
                    actual = owner.get(tool)
                    if actual is None:
                        issues.append(f"tools/README.md: 路由表引用的工具不在任何簇成员表：{tool}")
                    elif declared_clusters and actual not in declared_clusters:
                        issues.append(
                            f"tools/README.md:{line_no}: 路由表簇列与实际归属不一致："
                            f"{tool} 属 {actual}，路由列写 {row[1]}"
                        )
    if not found:
        return [f"tools/README.md: 缺少「## {ROUTER_SECTION}」表"]
    return issues


def plan_issues(lines: list[str], text: str, referenced: set[str]) -> list[str]:
    issues: list[str] = []
    defined: set[str] = set()
    found = False
    for heading, start, end in level2_sections(text):
        if heading != PLAN_SECTION:
            continue
        found = True
        for _, _, rows in markdown_tables(lines[start:end]):
            for row in rows:
                if row and PLAN_ROW.match(row[0]):
                    defined.add(row[0])
    if not found:
        return [f"tools/README.md: 缺少「## {PLAN_SECTION}」预案表"]
    if not defined:
        issues.append(f"tools/README.md: 「## {PLAN_SECTION}」表首列必须写 P1、P2… 形式的预案号")
    for plan in sorted(referenced - defined):
        issues.append(f"tools/README.md: 成员表引用的 {plan} 未在「{PLAN_SECTION}」定义")
    for plan in sorted(defined - referenced):
        issues.append(f"tools/README.md: 「{PLAN_SECTION}」定义的预案 {plan} 未被任何簇成员表引用")
    return issues


# ── 单一来源检查：裁定表锚点唯一、规范不嵌取值、规范不复制词表、§ 引用可解析、裁定表不记日期 ──
RULINGS_DOC = "docs/translation-name-rulings.md"
SPEC_DOCS = ("docs/translation-spec.md", "docs/translation-name-selection-spec.md")
RULING_SECTION_PREFIXES = ("## 5.", "## 6.", "## 7.", "## 8.", "## 9.", "### 9.1", "## 10.")
BACKTICK_RE = re.compile(r"`([^`]+)`")
RUBY_ANCHOR_RE = re.compile(r"<ruby\b[^>]*>.*?</ruby\s*>", re.S | re.I)
MAPPING_MARK_RE = re.compile(r"→|＝|译作|译为")
WHITELIST_MARK = "single-source-ok"
RULINGS_DATE_PATTERNS = (
    re.compile(r"(?<!\d)20\d{2}\s*[-/.年]\s*\d{1,2}\s*[-/.月]\s*\d{1,2}\s*日?(?!\d)"),
    re.compile(r"(?<!\d)20\d{2}\s*年\s*\d{1,2}\s*月"),
)
RULINGS_HISTORY_COLUMNS = ("备注", "理由", "被否决或并存的候选")
RULINGS_DATE_WHITELIST = "rulings-date-ok"
TABLE_ROW_RE = re.compile(r"^\s*\|")
SECTION_HEAD_RE = re.compile(r"^#{2,3}\s+([0-9]+(?:\.[0-9]+)?)(?:\.|\s|$)")
TOP_LEVEL_ITEM_RE = re.compile(r"^(\d+)\.\s+")
SECTION_REF_RE = re.compile(r"§\s*([0-9]+(?:\.[0-9]+)?)")
EXPLICIT_RULING_REF_RE = re.compile(
    r"(?:(?:译名)?裁定(?:总)?表(?:》|\)|\]\([^)]+\))?|translation-name-rulings\.md\)?)"
    r"\s*§\s*([0-9]+(?:\.[0-9]+)?)"
)
CN_SECTION_NUM_RE = re.compile(r"§\s*[一二三四五六七八九十]+|(?<![一二三四五六七八九十\d])[一二三四五六七八九十]+\.\d+")
SECTION_NUM_WHITELIST = "section-num-ok"
REF_SCAN_DOCS = SPEC_DOCS + (RULINGS_DOC,)


def norm_anchor(value: str) -> str:
    """锚点归一化：剥 `<ruby>` 取基文、剥标签与装饰符、去空白。"""
    text = re.sub(r"<ruby\b[^>]*>(.*?)<rt\b[^>]*>.*?</rt>\s*</ruby>", r"\1", value or "", flags=re.S)
    text = re.sub(r"<[^>]+>", "", text).replace("`", "").replace("**", "")
    return re.sub(r"[【】「」『』\s]", "", text)


def ruling_table_rows(root: Path, *, _read_cached=None) -> list[tuple[int, list[str], list[str]]]:
    """裁定表主表数据行：(行号, 表头, 单元格)。锚点唯一与日期检查共用同一解析。"""
    path = root / RULINGS_DOC
    if not path.is_file():
        return []
    text = _read_cached(path) if _read_cached is not None else path.read_text(encoding="utf-8-sig")
    rows: list[tuple[int, list[str], list[str]]] = []
    in_main = False
    header: list[str] | None = None
    for number, line in enumerate(text.splitlines(), 1):
        if _HEADING_HASH_RE.match(line):
            in_main = any(line.startswith(prefix) for prefix in RULING_SECTION_PREFIXES)
            header = None
            continue
        if not TABLE_ROW_RE.match(line):
            header = None
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            continue
        if not in_main or set("".join(cells)) <= set("-: ") or len(cells) != len(header):
            continue
        rows.append((number, header, cells))
    return rows


def ruling_rows(root: Path, *, _table_rows=None) -> list[tuple[str, str, int]]:
    """裁定表主表条目：(锚点, 义项标识, 行号)。义项标识 = 锚点列中反引号与 `<ruby>` 之外的部分。

    锚点列按「列内只写锚点」整理后，该列不再残留义项文字；此时义项标识取**「备注」列**
    （原「理由」列），同一锚点的多行（如 `スフィア` 的装备／组织两个义项）靠它区分。
    """
    rows: list[tuple[str, str, int]] = []
    for number, header, cells in (_table_rows if _table_rows is not None else ruling_table_rows(root)):
        index = 1 if "角色" in header[0] else 0
        if index >= len(cells):
            continue
        raw = cells[index]
        found = BACKTICK_RE.findall(raw)
        # 含注音的锚点写成裸 <ruby>…</ruby>（不加反引号，见裁定表 §11.9 格式约定），同样计入锚点
        found += [match.group(0) for match in RUBY_ANCHOR_RE.finditer(raw)]
        found = list(dict.fromkeys(found))
        if not found:
            continue
        label = RUBY_ANCHOR_RE.sub("", BACKTICK_RE.sub("", raw)).strip("（）()／/、· ").strip()
        if not label:
            note_index = next((n for n, name in enumerate(header) if name in ("备注", "理由")), None)
            if note_index is not None and note_index < len(cells):
                label = cells[note_index]
        seen_in_row: set[str] = set()
        for anchor in found:
            normalized = norm_anchor(anchor)
            if normalized in seen_in_row:
                continue
            seen_in_row.add(normalized)
            rows.append((anchor, label, number))
    return rows


def doc_sections(path: Path, *, _prose_cached=None) -> set[str]:
    """提取 Markdown 文档二/三级标题编号及各节顶层有序列表条号（`N.M`）。"""
    if not path.is_file():
        return set()
    sections: set[str] = set()
    cur_sec: str | None = None
    text = _prose_cached(path) if _prose_cached is not None else prose(path.read_text(encoding="utf-8-sig"))
    for line in text.splitlines():
        head = SECTION_HEAD_RE.match(line)
        if head:
            sec_id = head.group(1)
            sections.add(sec_id)
            cur_sec = sec_id.split(".", 1)[0] if line.startswith("## ") else None
            continue
        if _HEADING_HASH_RE.match(line):
            cur_sec = None
            continue
        if cur_sec is not None:
            item = TOP_LEVEL_ITEM_RE.match(line)
            if item:
                sections.add(f"{cur_sec}.{item.group(1)}")
    return sections


def _line_has_any(line: str, tokens: tuple[str, ...]) -> bool:
    return any(token in line for token in tokens)


def _extract_p9_event_suffixes(cts_path: Path) -> tuple[str, ...]:
    """Extract P9_EVENT_SUFFIXES via AST without importing the whole checker module."""
    if not cts_path.is_file():
        return ()
    try:
        tree = ast.parse(cts_path.read_text(encoding="utf-8-sig"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id == "P9_EVENT_SUFFIXES" for t in node.targets
            ):
                val = ast.literal_eval(node.value)
                if isinstance(val, (tuple, list)):
                    return tuple(str(item) for item in val)
    except Exception:
        pass
    try:
        import importlib.util

        spec = importlib.util.spec_from_file_location("_cts", cts_path)
        if spec and spec.loader:
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return tuple(getattr(module, "P9_EVENT_SUFFIXES", ()))
    except Exception:
        return ()
    return ()


def single_source_issues(root: Path, *, _read_cached=None, _prose_cached=None) -> list[str]:
    """单一来源检查：同一规则只在一处写正文，其余处只留指针。"""
    def read_text(p: Path) -> str:
        return _read_cached(p) if _read_cached is not None else p.read_text(encoding="utf-8-sig")

    def prose_text(p: Path) -> str:
        return _prose_cached(p) if _prose_cached is not None else prose(read_text(p))

    issues: list[str] = []
    table_rows = ruling_table_rows(root, _read_cached=read_text)
    rows = ruling_rows(root, _table_rows=table_rows)
    if not rows:
        return issues

    # ① 裁定表锚点唯一：同一锚点 + 相同义项标识不得重复登记
    seen: dict[tuple[str, str], int] = {}
    for anchor, label, number in rows:
        key = (norm_anchor(anchor), label)
        if key in seen:
            show = label if len(label) <= 30 else label[:30] + "…"
            issues.append(
                f"{RULINGS_DOC}:{number}: 裁定条目重复（锚点 `{anchor}` 义项「{show}」已见第 {seen[key]} 行）")
        else:
            seen[key] = number

    # ② 规范正文不得嵌入裁定取值：出现裁定表锚点且同行带映射标记即视为复述
    anchor_list = sorted({a for a, _, _ in rows if len(a) >= 2}, key=len, reverse=True)
    anchor_union_re = re.compile("|".join(re.escape(a) for a in anchor_list)) if anchor_list else None
    for rel in SPEC_DOCS:
        path = root / rel
        if not path.is_file() or anchor_union_re is None:
            continue
        for number, line in enumerate(read_text(path).splitlines(), 1):
            if WHITELIST_MARK in line or "translation-name-rulings" in line:
                continue
            if not MAPPING_MARK_RE.search(line):
                continue
            if anchor_union_re.search(line):
                hit = [a for a in anchor_list if a in line]
                issues.append(
                    f"{rel}:{number}: 规范正文出现裁定取值（{'、'.join(hit[:3])}），应改为指向裁定表的指针")

    # ③ 规范不得复制检查工具的词表（命中过半数即视为复制）
    suffixes = _extract_p9_event_suffixes(root / "tools/check_translation_spec.py")
    if suffixes:
        for rel in SPEC_DOCS:
            path = root / rel
            if not path.is_file():
                continue
            text = read_text(path)
            hits = [item for item in suffixes if item in text]
            if len(hits) * 2 >= len(suffixes):
                issues.append(
                    f"{rel}: 疑似复制检查词表（命中 {len(hits)}/{len(suffixes)} 个 P9_EVENT_SUFFIXES 元素）")

    # ④ § 引用可解析：区分本文件小节与跨文件引用，不再让规范文档靠编号巧合落进裁定表集合
    rulings_sections = doc_sections(root / RULINGS_DOC, _prose_cached=prose_text)
    spec_sections = doc_sections(root / "docs/translation-spec.md", _prose_cached=prose_text)
    selection_sections = doc_sections(root / "docs/translation-name-selection-spec.md", _prose_cached=prose_text)
    by_rel_sections = {
        RULINGS_DOC: rulings_sections,
        "docs/translation-spec.md": spec_sections,
        "docs/translation-name-selection-spec.md": selection_sections,
    }
    flagged_refs: set[tuple[str, int, str]] = set()
    for rel in REF_SCAN_DOCS:
        path = root / rel
        if not path.is_file():
            continue
        own_sections = by_rel_sections.get(rel, set())
        for number, line in enumerate(read_text(path).splitlines(), 1):
            refs = SECTION_REF_RE.findall(line)
            if not refs:
                continue
            mentions_rulings = _line_has_any(line, ("裁定表", "裁定总表", "translation-name-rulings"))
            mentions_spec = _line_has_any(line, ("翻译规范", "translation-spec"))
            mentions_selection = _line_has_any(line, ("译名选取规范", "translation-name-selection-spec"))
            if rel in SPEC_DOCS:
                if mentions_rulings:
                    target_sections, label = rulings_sections, "引用的裁定表小节"
                elif mentions_selection:
                    target_sections, label = selection_sections, "引用的译名选取规范小节"
                elif mentions_spec:
                    target_sections, label = spec_sections, "引用的翻译规范小节"
                else:
                    target_sections, label = own_sections, "引用的本文件小节"
            else:
                mentions_self = mentions_rulings or "本表" in line
                pool: set[str] = set()
                if mentions_spec:
                    pool |= spec_sections
                if mentions_selection:
                    pool |= selection_sections
                if mentions_self or not pool:
                    pool |= rulings_sections
                    label = "引用的裁定表小节" if mentions_self or not (mentions_spec or mentions_selection) else "引用的小节"
                else:
                    label = "引用的规范小节"
                target_sections = pool
            for ref in refs:
                if ref not in target_sections:
                    flagged_refs.add((rel, number, ref))
                    issues.append(f"{rel}:{number}: {label} §{ref} 不存在")

    active_docs = _active_markdown_files(root)
    for path in active_docs:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        for number, line in enumerate(prose_text(path).splitlines(), 1):
            for match in EXPLICIT_RULING_REF_RE.finditer(line):
                ref = match.group(1)
                if ref not in rulings_sections and (rel, number, ref) not in flagged_refs:
                    flagged_refs.add((rel, number, ref))
                    issues.append(f"{rel}:{number}: 引用的裁定表小节 §{ref} 不存在")

    # ⑤ 裁定表不记过往：备注与候选列只写判据与理由，不写日期（时间归提交信息）
    for number, header, cells in table_rows:
        for column, cell in zip(header, cells):
            if column not in RULINGS_HISTORY_COLUMNS or RULINGS_DATE_WHITELIST in cell:
                continue
            hit = next((match.group(0) for pattern in RULINGS_DATE_PATTERNS
                        for match in pattern.finditer(cell)), None)
            if hit:
                issues.append(
                    f"{RULINGS_DOC}:{number}: 裁定表不记日期（「{column}」列出现「{hit}」），"
                    f"时间、次数与回滚经过归提交信息")

    # ⑥ 统一阿拉伯数字节号：活跃文档正文禁止中文数字节号与中阿混用节号
    for path in active_docs:
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        for number, line in enumerate(prose_text(path).splitlines(), 1):
            if SECTION_NUM_WHITELIST in line:
                continue
            match = CN_SECTION_NUM_RE.search(line)
            if match:
                issues.append(
                    f"{rel}:{number}: 禁止中文数字或中阿混用节号「{match.group(0)}」，"
                    f"请统一改用阿拉伯数字节号（如 §6、§11.8、5.14）")
    return issues


def main(argv: list[str] | None = None) -> int:
    configure_output()
    parser = argparse.ArgumentParser(description="只读检查文档链接、索引登记、回指、工具簇归属、单一来源与裁定表日期")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    issues = audit(args.root)
    print(f"项目文档检查：问题 {len(issues)} 条")
    for issue in issues:
        print(f"  {issue}")
    return 1 if issues else 0


if __name__ == "__main__":
    raise SystemExit(main())
