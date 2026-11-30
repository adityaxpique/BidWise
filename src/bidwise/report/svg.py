"""Tiny inline-SVG chart helpers (no JS, no CDN). Colours come from CSS variables."""

from __future__ import annotations

from html import escape

PALETTE = ["#2f6f9f", "#d08a2e", "#4f9a6a", "#a5527a", "#6b6bb3", "#8a8a3a", "#3a8a8a", "#b35a4a"]


def hbar(
    items: list[tuple[str, float]],
    width: int = 640,
    bar_h: int = 22,
    unit: str = "",
    max_value: float | None = None,
    label_w: int = 230,
) -> str:
    """Horizontal bar chart: one labelled bar per item, value printed at the end."""
    if not items:
        return '<p class="muted">No data.</p>'
    top = max_value or max(v for _, v in items) or 1.0
    plot_w = width - label_w - 70
    h = len(items) * (bar_h + 6) + 6
    rows = []
    for i, (label, value) in enumerate(items):
        y = 6 + i * (bar_h + 6)
        w = max(1.0, plot_w * value / top)
        short = label if len(label) <= 34 else label[:33] + "…"
        rows.append(
            f'<text x="{label_w - 8}" y="{y + bar_h * 0.7}" text-anchor="end" class="lbl">'
            f"<title>{escape(label)}</title>{escape(short)}</text>"
            f'<rect x="{label_w}" y="{y}" width="{w:.1f}" height="{bar_h}" rx="3" class="bar"/>'
            f'<text x="{label_w + w + 6:.1f}" y="{y + bar_h * 0.7}" class="val">'
            f"{_fmt(value)}{escape(unit)}</text>"
        )
    return (
        f'<svg viewBox="0 0 {width} {h}" width="100%" role="img" class="chart">'
        + "".join(rows)
        + "</svg>"
    )


def stacked_bar(items: list[tuple[str, float]], width: int = 640, height: int = 34) -> str:
    """One 100% bar split into weighted segments (award-criteria weights), with a legend."""
    total = sum(v for _, v in items) or 1.0
    x, segs, legend = 0.0, [], []
    for i, (label, value) in enumerate(items):
        w = width * value / total
        colour = PALETTE[i % len(PALETTE)]
        segs.append(
            f'<rect x="{x:.1f}" y="0" width="{w:.1f}" height="{height}" fill="{colour}">'
            f"<title>{escape(label)}: {_fmt(value)}%</title></rect>"
        )
        if w > 36:
            segs.append(
                f'<text x="{x + w / 2:.1f}" y="{height * 0.65}" text-anchor="middle" '
                f'class="seg">{_fmt(value)}%</text>'
            )
        legend.append(
            f'<span class="key"><i style="background:{colour}"></i>{escape(label)} '
            f"({_fmt(value)}%)</span>"
        )
        x += w
    return (
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" class="chart">'
        + "".join(segs)
        + f'</svg><div class="legend">{"".join(legend)}</div>'
    )


def histogram(values: list[float], bins: list[float], width: int = 640, height: int = 180) -> str:
    """Counts per value band (bins are upper edges; values above the last go in the last bin)."""
    if not values:
        return '<p class="muted">No values.</p>'
    counts = [0] * len(bins)
    for v in values:
        idx = next((i for i, edge in enumerate(bins) if v <= edge), len(bins) - 1)
        counts[idx] += 1
    top = max(counts) or 1
    bw = (width - 20) / len(bins)
    parts = []
    lower = 0.0
    for i, (edge, c) in enumerate(zip(bins, counts, strict=True)):
        bh = (height - 40) * c / top
        x = 10 + i * bw
        label = f"≤{_money(edge)}" if i < len(bins) - 1 else f">{_money(lower)}"
        parts.append(
            f'<rect x="{x + 3:.1f}" y="{height - 24 - bh:.1f}" width="{bw - 6:.1f}" '
            f'height="{bh:.1f}" rx="2" class="bar"><title>{label}: {c}</title></rect>'
            f'<text x="{x + bw / 2:.1f}" y="{height - 26 - bh:.1f}" text-anchor="middle" '
            f'class="val">{c}</text>'
            f'<text x="{x + bw / 2:.1f}" y="{height - 8}" text-anchor="middle" class="lbl">'
            f"{label}</text>"
        )
        lower = edge
    return f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" class="chart">{"".join(parts)}</svg>'


def _fmt(v: float) -> str:
    if abs(v) >= 1_000_000:
        return f"{v / 1_000_000:.1f}m"
    if abs(v) >= 10_000:
        return f"{v / 1000:.0f}k"
    return f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}"


def _money(v: float) -> str:
    if v >= 1_000_000:
        return f"€{v / 1_000_000:g}m"
    if v >= 1000:
        return f"€{v / 1000:g}k"
    return f"€{v:g}"
