"""UK Find a Tender OCDS client: releases → Notice/Award, attachment discovery, downloader."""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from bidwise.http import PoliteClient
from bidwise.models import Award, Criterion, Notice

API = "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages"
DOC_EXTENSIONS = (".pdf", ".docx", ".doc", ".xlsx", ".zip", ".odt", ".rtf")


def fetch_releases(
    client: PoliteClient, since: date | None = None, limit: int = 100, stages: str = "tender"
) -> list[dict[str, Any]]:
    params: dict[str, Any] = {"limit": min(100, limit), "stages": stages}
    if since:
        params["updatedFrom"] = f"{since:%Y-%m-%d}T00:00:00"
    releases: list[dict[str, Any]] = []
    url: str | None = API
    while url and len(releases) < limit:
        package = client.get_json(url, params=params if url == API else None)
        releases += package.get("releases", [])
        url = (package.get("links") or {}).get("next")
    return releases[:limit]


def _dt(v: str | None) -> datetime | None:
    if not v:
        return None
    try:
        return datetime.fromisoformat(v.replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def is_document_url(url: str | None) -> bool:
    if not url or not url.startswith("http"):
        return False
    path = urlparse(url).path.lower()
    return path.endswith(DOC_EXTENSIONS) or "download" in path or "attachment" in path


def attachment_urls(release: dict[str, Any]) -> list[str]:
    """Collect document URLs from tender, lot and award `documents` arrays."""
    sections = [release.get("tender", {})]
    sections += release.get("tender", {}).get("lots", [])
    sections += release.get("awards", [])
    urls = []
    for section in sections:
        for doc in section.get("documents", []) or []:
            url = doc.get("url")
            if url and url not in urls:
                urls.append(url)
    return urls


def _party_names(release: dict[str, Any], role: str) -> list[dict[str, Any]]:
    return [p for p in release.get("parties", []) if role in (p.get("roles") or [])]


def parse_release(release: dict[str, Any]) -> tuple[Notice, list[Award]]:
    tender = release.get("tender", {})
    buyer = (release.get("buyer") or {}).get("name")
    cpv = []
    if (cls := tender.get("classification")) and cls.get("id"):
        cpv.append(str(cls["id"]))
    for item in tender.get("items", []) or []:
        for c in [item.get("classification")] + (item.get("additionalClassifications") or []):
            if (
                c
                and c.get("id")
                and str(c["id"]) not in cpv
                and re.fullmatch(r"\d{8}", str(c["id"]))
            ):
                cpv.append(str(c["id"]))
    criteria = [
        Criterion(kind="selection", type=c.get("type"), description=c.get("description"))
        for c in (tender.get("selectionCriteria") or {}).get("criteria", [])
    ]
    for lot in tender.get("lots", []) or []:
        for c in (lot.get("awardCriteria") or {}).get("criteria", []) or []:
            weight = None
            for n in c.get("numbers", []) or []:
                weight = n.get("number")
            criteria.append(
                Criterion(
                    kind="award",
                    type=c.get("type"),
                    name=c.get("name"),
                    description=c.get("description"),
                    weight=weight,
                    lot=lot.get("id"),
                )
            )
    value = tender.get("value") or {}
    address = next(
        (p.get("address", {}) for p in _party_names(release, "buyer") if p.get("address")), {}
    )
    notice = Notice(
        notice_id=release.get("ocid") or release.get("id"),
        source="fts",
        title=tender.get("title") or "",
        buyer=buyer,
        cpv_codes=cpv,
        procedure=tender.get("procurementMethodDetails") or tender.get("procurementMethod"),
        estimated_value=value.get("amount"),
        currency=value.get("currency"),
        published=(_dt(release.get("date")) or datetime.min).date()
        if release.get("date")
        else None,
        deadline=_dt((tender.get("tenderPeriod") or {}).get("endDate")),
        lots=[str(lot.get("id")) for lot in tender.get("lots", []) or []],
        location=address.get("region") or address.get("locality"),
        url=next((lk.get("href") for lk in release.get("links", []) if lk.get("href")), None),
        description=tender.get("description"),
        criteria=criteria,
        documents=attachment_urls(release),
        raw={"tag": release.get("tag"), "release_id": release.get("id")},
    )
    awards = []
    for award in release.get("awards", []) or []:
        for supplier in award.get("suppliers", []) or []:
            awards.append(
                Award(
                    notice_id=notice.notice_id,
                    lot=",".join(award.get("relatedLots", []) or []) or None,
                    supplier_name=supplier.get("name", ""),
                    supplier_id_raw=supplier.get("id"),
                    value=(award.get("value") or {}).get("amount"),
                    currency=(award.get("value") or {}).get("currency"),
                    award_date=(_dt(award.get("date")) or datetime.min).date()
                    if award.get("date")
                    else None,
                    buyer=buyer,
                    cpv_codes=cpv,
                )
            )
    return notice, [a for a in awards if a.supplier_name]


def parse_package(package: dict[str, Any]) -> tuple[list[Notice], list[Award]]:
    notices, awards = [], []
    for release in package.get("releases", []):
        n, a = parse_release(release)
        notices.append(n)
        awards += a
    return notices, awards


def _safe_name(url: str, i: int) -> str:
    name = Path(urlparse(url).path).name or f"document_{i}"
    return re.sub(r"[^A-Za-z0-9._-]", "_", name)[:120]


def download_documents(
    client: PoliteClient, notice: Notice, dest_root: Path = Path("data/docs")
) -> list[Path]:
    """Download a notice's attachment URLs into data/docs/<notice_id>/ (gitignored)."""
    dest = dest_root / re.sub(r"[^A-Za-z0-9._-]", "_", notice.notice_id)
    paths = []
    for i, url in enumerate(notice.documents):
        if not is_document_url(url):
            continue
        paths.append(client.download(url, dest / _safe_name(url, i)))
    return paths
