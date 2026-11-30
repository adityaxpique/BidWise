"""Helpers shared by loaders: tolerant column lookup, parsing, Irish places."""

from __future__ import annotations

import hashlib
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

IRISH_COUNTIES = [
    "Carlow", "Cavan", "Clare", "Cork", "Donegal", "Dublin", "Galway", "Kerry", "Kildare",
    "Kilkenny", "Laois", "Leitrim", "Limerick", "Longford", "Louth", "Mayo", "Meath", "Monaghan",
    "Offaly", "Roscommon", "Sligo", "Tipperary", "Waterford", "Westmeath", "Wexford", "Wicklow",
]  # fmt: skip

PROVINCES = {
    "Leinster": ["Carlow", "Dublin", "Kildare", "Kilkenny", "Laois", "Longford", "Louth", "Meath",
                 "Offaly", "Westmeath", "Wexford", "Wicklow"],
    "Munster": ["Clare", "Cork", "Kerry", "Limerick", "Tipperary", "Waterford"],
    "Connacht": ["Galway", "Leitrim", "Mayo", "Roscommon", "Sligo"],
    "Ulster": ["Cavan", "Donegal", "Monaghan"],
}  # fmt: skip

# NUTS 3 regions of Ireland (2016 classification used by eForms).
NUTS_IE = {
    "IE041": "Border", "IE042": "West", "IE051": "Mid-West", "IE052": "South-East",
    "IE053": "South-West", "IE061": "Dublin", "IE062": "Mid-East", "IE063": "Midland",
}  # fmt: skip


NUTS_COUNTIES = {
    "Border": ["Cavan", "Donegal", "Leitrim", "Louth", "Monaghan", "Sligo"],
    "West": ["Galway", "Mayo", "Roscommon"],
    "Mid-West": ["Clare", "Limerick", "Tipperary"],
    "South-East": ["Carlow", "Kilkenny", "Waterford", "Wexford"],
    "South-West": ["Cork", "Kerry"],
    "Dublin": ["Dublin"],
    "Mid-East": ["Kildare", "Meath", "Wicklow"],
    "Midland": ["Laois", "Longford", "Offaly", "Westmeath"],
}


def _key(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", name.lower())


def resolve_columns(columns: list[str], aliases: dict[str, list[str]]) -> dict[str, str | None]:
    """Map our field names to actual columns, matching case/space/punctuation-insensitively.

    An alias may be a prefix (ending in '*') so 'Sum of Awarded Value (€)' still matches when
    the euro sign is mangled by encoding.
    """
    by_key = {_key(c): c for c in columns}
    out: dict[str, str | None] = {}
    for field, names in aliases.items():
        out[field] = None
        for name in names:
            if name.endswith("*"):
                pref = _key(name[:-1])
                hit = next((c for k, c in by_key.items() if k.startswith(pref)), None)
            else:
                hit = by_key.get(_key(name))
            if hit:
                out[field] = hit
                break
    return out


def read_csv_any(path: Path, **kwargs: Any) -> pd.DataFrame:
    """Read a CSV as strings, trying UTF-8 first and falling back to cp1252."""
    for enc in ("utf-8", "cp1252"):
        try:
            return pd.read_csv(path, dtype=str, encoding=enc, **kwargs)
        except UnicodeDecodeError:
            continue
    return pd.read_csv(path, dtype=str, encoding="latin-1", **kwargs)


def clean(v: Any) -> str | None:
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    s = str(v).strip()
    return s or None


def to_float(v: Any) -> float | None:
    s = clean(v)
    if s is None:
        return None
    try:
        return float(s.replace(",", "").replace("€", "").replace("£", ""))
    except ValueError:
        return None


def to_date(v: Any) -> date | None:
    s = clean(v)
    if not s:
        return None
    for fmt in ("%d/%m/%Y", "%Y-%m-%d", "%d/%m/%Y %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:16] if " " in s else s[:10], fmt).date()
        except ValueError:
            continue
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def county_in(text: str | None) -> str | None:
    """Find an Irish county named in free text (e.g. 'Galway County Council' -> 'Galway')."""
    if not text:
        return None
    for county in IRISH_COUNTIES:
        if re.search(rf"\b{county}\b", text, flags=re.IGNORECASE):
            return county
    return None


def stable_id(*parts: Any) -> str:
    return "h" + hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


def split_cpv(*cells: Any) -> list[str]:
    out: list[str] = []
    for cell in cells:
        for code in re.findall(r"\d{8}", clean(cell) or ""):
            if code not in out:
                out.append(code)
    return out
