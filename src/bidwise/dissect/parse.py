"""PDF/DOCX → pages and blocks (heading, paragraph, table_row) with page character offsets.

Page text is the single source of truth for anchoring: every block's (start, end) points into
its page's text, and every requirement quote must be found there.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from bidwise.dissect.anchor import find_in_text

HEADING_NUM_RE = re.compile(
    r"^\s*(?:section\s+)?(\d{1,2}(?:\.\d{1,2}){0,3})\.?\s+([A-Z][^\n]{1,90})$", re.IGNORECASE
)
PAGE_NUM_RE = re.compile(r"^\s*(?:page\s+)?\d{1,4}(?:\s*(?:of|/)\s*\d{1,4})?\s*$", re.IGNORECASE)
SUPPORTED = (".pdf", ".docx")


@dataclass
class Block:
    doc: str
    page: int
    kind: str  # heading | paragraph | table_row | furniture
    start: int
    end: int
    text: str
    level: int = 0
    section: str = ""
    table_id: int | None = None
    cells: list[str] = field(default_factory=list)
    headers: list[str] = field(default_factory=list)

    @property
    def text_with_headers(self) -> str:
        if self.kind != "table_row" or not self.headers:
            return self.text
        return "; ".join(f"{h}: {c}" for h, c in zip(self.headers, self.cells, strict=False) if c)


@dataclass
class Page:
    number: int
    text: str
    estimated: bool = False  # DOCX without explicit page breaks: page numbers are approximate


@dataclass
class ParsedDoc:
    name: str
    path: Path
    pages: list[Page]
    blocks: list[Block]

    def page(self, number: int) -> Page:
        return self.pages[number - 1]

    def page_texts(self) -> list[tuple[int, str]]:
        return [(p.number, p.text) for p in self.pages]


# ---------------------------------------------------------------- headings


def heading_level(line: str) -> int:
    """0 if not a heading; else 1 + number of dots in '3.2.1 Title', or 1 for ALL CAPS."""
    s = line.strip()
    if not s or len(s) > 100 or s.endswith((".", ",", ";", ":")) and not HEADING_NUM_RE.match(s):
        return 0
    m = HEADING_NUM_RE.match(s)
    if m and not s.rstrip().endswith(".") and len(s.split()) <= 12:
        return m.group(1).count(".") + 1
    letters = [c for c in s if c.isalpha()]
    if len(letters) >= 4 and all(c.isupper() for c in letters) and len(s.split()) <= 10:
        return 1
    return 0


# ---------------------------------------------------------------- PDF


def _furniture_lines(pages_lines: list[list[str]]) -> set[str]:
    """Lines repeated on most pages (running headers/footers)."""
    if len(pages_lines) < 2:
        return set()
    counts = Counter(line.strip() for lines in pages_lines for line in set(lines) if line.strip())
    return {line for line, c in counts.items() if c >= max(2, 0.6 * len(pages_lines))}


def _line_blocks(doc: str, number: int, text: str, furniture: set[str]) -> list[Block]:
    """Group a page's lines into heading / paragraph / furniture blocks with offsets."""
    blocks: list[Block] = []
    pos = 0
    para_start: int | None = None
    para_end = 0

    def flush() -> None:
        nonlocal para_start
        if para_start is not None:
            blocks.append(
                Block(doc, number, "paragraph", para_start, para_end, text[para_start:para_end])
            )
            para_start = None

    for line in text.split("\n"):
        start, end = pos, pos + len(line)
        pos = end + 1
        stripped = line.strip()
        if not stripped:
            flush()
            continue
        if stripped in furniture or PAGE_NUM_RE.match(stripped):
            flush()
            blocks.append(Block(doc, number, "furniture", start, end, line))
            continue
        level = heading_level(stripped)
        if level:
            flush()
            blocks.append(Block(doc, number, "heading", start, end, line, level=level))
            continue
        if para_start is None:
            para_start = start
        para_end = end
    flush()
    return blocks


def _pdf_tables(path: Path) -> dict[int, list[list[list[str]]]]:
    """pdfplumber tables per page (1-based). Optional: returns {} if it fails."""
    try:
        import pdfplumber
    except ImportError:  # pragma: no cover
        return {}
    out: dict[int, list[list[list[str]]]] = {}
    try:
        with pdfplumber.open(str(path)) as pdf:
            for i, page in enumerate(pdf.pages, 1):
                tables = [
                    [[(c or "").strip() for c in row] for row in t if any(row)]
                    for t in page.extract_tables()
                ]
                if tables:
                    out[i] = [t for t in tables if len(t) >= 2]
    except Exception:  # noqa: BLE001 - malformed PDFs shouldn't stop text parsing
        return {}
    return out


def _attach_table_rows(
    doc: str, page: Page, tables: list[list[list[str]]], blocks: list[Block], next_id: int
) -> int:
    for table in tables:
        headers = table[0]
        table_id = next_id
        next_id += 1
        cursor = 0
        for row in table[1:]:
            row_text = " ".join(c for c in row if c)
            hit = find_in_text(row_text, page.text, cursor)
            if not hit:
                continue
            start, end = hit
            cursor = end
            blocks.append(
                Block(doc, page.number, "table_row", start, end, page.text[start:end],
                      table_id=table_id, cells=row, headers=headers)
            )  # fmt: skip
    return next_id


def parse_pdf(path: Path) -> ParsedDoc:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    texts = [(p.extract_text() or "").replace("\r\n", "\n") for p in reader.pages]
    furniture = _furniture_lines([t.split("\n") for t in texts])
    pages = [Page(i, t) for i, t in enumerate(texts, 1)]
    blocks: list[Block] = []
    for page in pages:
        blocks += _line_blocks(path.name, page.number, page.text, furniture)
    next_id = 0
    for number, tables in _pdf_tables(path).items():
        next_id = _attach_table_rows(path.name, pages[number - 1], tables, blocks, next_id)
    _drop_rows_inside_paragraphs(blocks)
    return ParsedDoc(path.name, path, pages, _with_sections(blocks))


def _drop_rows_inside_paragraphs(blocks: list[Block]) -> None:
    """A table row also appears inside a line-grouped paragraph; carve rows out of it."""
    rows = [b for b in blocks if b.kind == "table_row"]
    for row in rows:
        for b in list(blocks):
            if (
                b.kind == "paragraph"
                and b.page == row.page
                and b.start <= row.start
                and row.end <= b.end
            ):
                blocks.remove(b)
                page_text = b.text
                before = (b.start, row.start)
                after = (row.end, b.end)
                for s, e in (before, after):
                    seg = page_text[s - b.start : e - b.start]
                    if seg.strip():
                        lead = len(seg) - len(seg.lstrip())
                        trail = len(seg) - len(seg.rstrip())
                        blocks.append(
                            Block(b.doc, b.page, "paragraph", s + lead, e - trail, seg.strip())
                        )
    blocks.sort(key=lambda b: (b.page, b.start, b.kind != "heading"))


# ---------------------------------------------------------------- DOCX


def _iter_docx_body(document):  # yields ("p", Paragraph) | ("t", Table) in document order
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            yield "p", Paragraph(child, document)
        elif tag == "tbl":
            yield "t", Table(child, document)


def _has_page_break(paragraph) -> bool:
    xml = paragraph._p.xml
    return 'w:type="page"' in xml or "lastRenderedPageBreak" in xml


def parse_docx(path: Path, chars_per_page: int = 3500) -> ParsedDoc:
    from docx import Document

    document = Document(str(path))
    items: list[
        tuple[str, str, int, list[str] | None, int | None]
    ] = []  # kind, text, level, cells, table_id
    breaks: list[int] = []  # item index where a new page starts
    table_id = 0
    for kind, obj in _iter_docx_body(document):
        if kind == "p":
            if _has_page_break(obj) and items:
                breaks.append(len(items))
            text = obj.text.strip()
            if not text:
                continue
            style = (obj.style.name or "").lower() if obj.style is not None else ""
            level = 0
            if style.startswith("heading"):
                level = int(re.sub(r"\D", "", style) or 1)
            elif style == "title":
                level = 1
            else:
                level = heading_level(text)
            items.append(("heading" if level else "paragraph", text, level, None, None))
        else:
            rows = [[c.text.strip() for c in row.cells] for row in obj.rows]
            rows = [r for r in rows if any(r)]
            if not rows:
                continue
            header = rows[0]
            items.append(("table_header", " | ".join(header), 0, header, table_id))
            for row in rows[1:]:
                items.append(("table_row", " | ".join(row), 0, row, table_id))
            table_id += 1

    estimated = not breaks
    if estimated:  # paginate by size so page references stay roughly meaningful
        size = 0
        for i, (_, text, *_rest) in enumerate(items):
            size += len(text) + 1
            if size > chars_per_page and i:
                breaks.append(i)
                size = len(text) + 1

    pages: list[Page] = []
    blocks: list[Block] = []
    page_items: list[list[int]] = []
    bounds = [0, *sorted(set(breaks)), len(items)]
    for a, b in zip(bounds, bounds[1:], strict=False):
        if b > a:
            page_items.append(list(range(a, b)))
    headers_by_table: dict[int, list[str]] = {}
    for number, idxs in enumerate(page_items, 1):
        parts, pos = [], 0
        for i in idxs:
            kind, text, level, cells, tid = items[i]
            start, end = pos, pos + len(text)
            parts.append(text)
            pos = end + 1
            if kind == "table_header":
                headers_by_table[tid] = cells or []
                blocks.append(
                    Block(path.name, number, "heading", start, end, text, level=9, table_id=tid)
                )
            elif kind == "table_row":
                blocks.append(
                    Block(path.name, number, "table_row", start, end, text, table_id=tid,
                          cells=cells or [], headers=headers_by_table.get(tid, []))
                )  # fmt: skip
            else:
                blocks.append(Block(path.name, number, kind, start, end, text, level=level))
        pages.append(Page(number, "\n".join(parts), estimated=estimated))
    return ParsedDoc(path.name, path, pages, _with_sections(blocks))


# ---------------------------------------------------------------- common


def _with_sections(blocks: list[Block]) -> list[Block]:
    """Give every block the heading path it sits under ('3 Qualification > 3.1 Financial')."""
    stack: list[tuple[int, str]] = []
    for b in blocks:
        if b.kind == "heading" and b.level < 9:
            while stack and stack[-1][0] >= b.level:
                stack.pop()
            stack.append((b.level, b.text.strip()))
        b.section = " > ".join(t for _, t in stack)
    return blocks


def parse_document(path: Path) -> ParsedDoc:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return parse_pdf(path)
    if suffix == ".docx":
        return parse_docx(path)
    raise ValueError(f"unsupported document type: {path.name}")


def parse_folder(folder: Path) -> list[ParsedDoc]:
    return [parse_document(p) for p in sorted(folder.iterdir()) if p.suffix.lower() in SUPPORTED]
