"""Quote anchoring: find a quote in parsed page text, tolerant only of whitespace and
typographic punctuation, and map the match back to exact character offsets."""

from __future__ import annotations

from bidwise.models import Anchor

_TRANSLATE = str.maketrans(
    {
        "‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
        " ": " ", " ": " ", " ": " ", "­": "",
    }
)  # fmt: skip


def normalise(text: str) -> tuple[str, list[int]]:
    """Collapse whitespace runs to one space and fold typographic quotes/dashes.

    Returns the normalised string and, for every normalised character, the index of the
    original character it came from (so a match can be mapped back to original offsets).
    """
    out: list[str] = []
    index: list[int] = []
    in_space = False
    for i, ch in enumerate(text):
        ch = ch.translate(_TRANSLATE)
        if not ch:
            continue
        if ch.isspace():
            if not in_space and out:
                out.append(" ")
                index.append(i)
            in_space = True
            continue
        in_space = False
        out.append(ch)
        index.append(i)
    if out and out[-1] == " ":
        out.pop()
        index.pop()
    return "".join(out), index


def norm(text: str) -> str:
    return normalise(text)[0]


def find_in_text(quote: str, text: str, start_at: int = 0) -> tuple[int, int] | None:
    """Return (start, end) offsets of `quote` in `text`, or None."""
    q = norm(quote)
    if not q:
        return None
    t, index = normalise(text)
    pos = t.find(q, _norm_pos(index, start_at))
    if pos < 0:
        return None
    start = index[pos]
    end = index[pos + len(q) - 1] + 1
    return start, end


def _norm_pos(index: list[int], original: int) -> int:
    for i, orig in enumerate(index):
        if orig >= original:
            return i
    return len(index)


def anchor_quote(quote: str, doc: str, pages: list[tuple[int, str]]) -> Anchor | None:
    """Anchor a quote to the first page of `doc` that contains it."""
    for number, text in pages:
        hit = find_in_text(quote, text)
        if hit:
            start, end = hit
            return Anchor(doc=doc, page=number, start=start, end=end, quote=text[start:end])
    return None


def verify(anchor: Anchor, page_text: str) -> bool:
    """An anchor is valid when its span is exactly its quote in the page text."""
    return page_text[anchor.start : anchor.end] == anchor.quote and bool(anchor.quote.strip())
