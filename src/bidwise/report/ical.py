"""iCalendar (RFC 5545) export of tender and clarification deadlines, with reminders."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from typing import Any

REMINDERS = {"deadline": [7, 2], "clarification_deadline": [3, 1]}  # days before
LABELS = {"deadline": "Tender deadline", "clarification_deadline": "Clarification deadline"}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> str:
    """Lines longer than 75 octets are folded with CRLF + space."""
    out, current = [], ""
    for ch in line:
        if len((current + ch).encode("utf-8")) > 75:
            out.append(current)
            current = " " + ch
        else:
            current += ch
    out.append(current)
    return "\r\n".join(out)


def deadlines_ics(tender_id: str, title: str, requirements: list[dict[str, Any]]) -> str:
    """Build a calendar from analysed requirements (result.json shape) with deadline thresholds."""
    stamp = datetime(2026, 1, 1).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//Bidwise//Tender deadlines//EN",
        "CALSCALE:GREGORIAN",
    ]
    seen = set()
    for r in requirements:
        t = r.get("threshold") or {}
        kind = t.get("type")
        if kind not in LABELS or not t.get("datetime"):
            continue
        when = datetime.fromisoformat(t["datetime"])
        if (kind, when) in seen:
            continue
        seen.add((kind, when))
        uid = hashlib.sha1(f"{tender_id}|{kind}|{when.isoformat()}".encode()).hexdigest()[:16]
        anchor = (r.get("anchors") or [{}])[0]
        source = f"{anchor.get('doc', '?')} p.{anchor.get('page', '?')}"
        quote = (r.get("context") or {}).get("quote") or r.get("text", "")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@bidwise",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{when:%Y%m%dT%H%M%S}",
            f"DTEND:{(when + timedelta(minutes=30)):%Y%m%dT%H%M%S}",
            _fold(f"SUMMARY:{_escape(LABELS[kind] + ': ' + title)}"),
            _fold(
                f"DESCRIPTION:{_escape(quote + ' (' + source + '). Verify against the official documents.')}"
            ),
        ]
        for days in REMINDERS[kind]:
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"TRIGGER:-P{days}D",
                      _fold(f"DESCRIPTION:{_escape(LABELS[kind])} in {days} day(s)"), "END:VALARM"]  # fmt: skip
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
