"""Section-aware chunks for LLM extraction: break at headings, cap size, mark pages."""

from __future__ import annotations

from dataclasses import dataclass

from bidwise.dissect.parse import ParsedDoc


@dataclass
class Chunk:
    doc: str
    index: int
    pages: list[int]
    section: str
    text: str


def chunk_document(doc: ParsedDoc, max_chars: int = 6000) -> list[Chunk]:
    """Group blocks into chunks of whole sections; a new top-level heading starts a new chunk
    once the current one is at least a third full. Page markers let quotes be located."""
    chunks: list[Chunk] = []
    lines: list[str] = []
    pages: list[int] = []
    section = ""
    size = 0
    current_page = 0

    def flush() -> None:
        nonlocal lines, pages, size, current_page
        if lines:
            chunks.append(
                Chunk(doc.name, len(chunks), sorted(set(pages)), section, "\n".join(lines))
            )
        lines, pages, size, current_page = [], [], 0, 0

    for b in doc.blocks:
        if b.kind == "furniture":
            continue
        text = b.text_with_headers if b.kind == "table_row" else " ".join(b.text.split())
        top_heading = b.kind == "heading" and b.level == 1
        if lines and (size + len(text) > max_chars or (top_heading and size > max_chars / 3)):
            flush()
        if not lines:
            section = b.section
        if b.page != current_page:
            lines.append(f"[page {b.page}]")
            current_page = b.page
        if b.kind == "table_row":
            lines.append(f"[table row] {b.text}  ({text})")
        else:
            lines.append(text)
        pages.append(b.page)
        size += len(text) + 1
    flush()
    return chunks
