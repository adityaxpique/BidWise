"""TED Search API client and eForms XML parser (key fields, lots, award + selection criteria)."""

from __future__ import annotations

import re
from datetime import date, datetime, time
from pathlib import Path

from lxml import etree

from bidwise.http import PoliteClient
from bidwise.ingest.common import NUTS_IE
from bidwise.models import Award, Criterion, Notice

SEARCH_URL = "https://api.ted.europa.eu/v3/notices/search"
XML_URL = "https://ted.europa.eu/en/notice/{pid}/xml"
NS = {
    "cbc": "urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2",
    "cac": "urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2",
    "efac": "http://data.europa.eu/p27/eforms-ubl-extension-aggregate-components/1",
    "efbc": "http://data.europa.eu/p27/eforms-ubl-extension-basic-components/1",
}
PERCENT_RE = re.compile(r"(\d{1,3}(?:[.,]\d+)?)\s*(?:%|per\s?cent|percent)", re.IGNORECASE)


# ---------------------------------------------------------------- search API


def search(
    client: PoliteClient,
    country: str = "IRL",
    since: date | None = None,
    limit: int = 100,
    notice_types: tuple[str, ...] = ("cn-standard", "can-standard"),
) -> list[str]:
    """Return publication numbers matching the filters, newest first, up to `limit`."""
    clauses = [f"buyer-country={country}"]
    if since:
        clauses.append(f"publication-date>={since:%Y%m%d}")
    if notice_types:
        clauses.append("(" + " OR ".join(f"notice-type={t}" for t in notice_types) + ")")
    query = " AND ".join(clauses) + " SORT BY publication-number DESC"
    ids: list[str] = []
    page = 1
    while len(ids) < limit:
        body = {
            "query": query,
            "fields": ["publication-number"],
            "limit": min(100, limit - len(ids)),
            "page": page,
        }
        notices = client.post_json(SEARCH_URL, body).get("notices", [])
        if not notices:
            break
        ids += [n["publication-number"] for n in notices]
        page += 1
    return ids[:limit]


def fetch_xml(client: PoliteClient, pid: str) -> bytes:
    return client.get(XML_URL.format(pid=pid))


# ---------------------------------------------------------------- XML helpers


def _text(node: etree._Element | None, path: str) -> str | None:
    if node is None:
        return None
    found = node.find(path, NS)
    if found is None or found.text is None:
        return None
    return found.text.strip() or None


def _texts(node: etree._Element, path: str) -> list[str]:
    return [e.text.strip() for e in node.findall(path, NS) if e.text and e.text.strip()]


def _en(node: etree._Element, path: str) -> str | None:
    """Prefer the English variant of a multilingual element."""
    els = node.findall(path, NS)
    for e in els:
        if e.get("languageID") == "ENG" and e.text:
            return e.text.strip()
    return els[0].text.strip() if els and els[0].text else None


def _date(v: str | None) -> date | None:
    return date.fromisoformat(v[:10]) if v else None


def _deadline(node: etree._Element) -> datetime | None:
    d = _date(_text(node, ".//cac:TenderSubmissionDeadlinePeriod/cbc:EndDate"))
    if not d:
        return None
    t = _text(node, ".//cac:TenderSubmissionDeadlinePeriod/cbc:EndTime")
    try:
        tm = time.fromisoformat(t[:8]) if t else time(23, 59)
    except ValueError:
        tm = time(23, 59)
    return datetime.combine(d, tm)


def weight_from_text(*texts: str | None) -> float | None:
    for t in texts:
        if t and (m := PERCENT_RE.search(t)):
            value = float(m.group(1).replace(",", "."))
            if 0 < value <= 100:
                return value
    return None


def _organisations(root: etree._Element) -> dict[str, dict[str, str | None]]:
    orgs = {}
    for org in root.findall(".//efac:Organizations/efac:Organization/efac:Company", NS):
        oid = _text(org, "cac:PartyIdentification/cbc:ID")
        if oid:
            orgs[oid] = {
                "name": _en(org, "cac:PartyName/cbc:Name"),
                "company_id": _text(org, "cac:PartyLegalEntity/cbc:CompanyID"),
                "size": _text(org, "efbc:CompanySizeCode"),
                "country": _text(org, "cac:PostalAddress/cac:Country/cbc:IdentificationCode"),
                "nuts": _text(org, "cac:PostalAddress/cbc:CountrySubentityCode"),
                "city": _text(org, "cac:PostalAddress/cbc:CityName"),
            }
    return orgs


# ---------------------------------------------------------------- criteria


def parse_award_criteria(lot: etree._Element, lot_id: str | None) -> list[Criterion]:
    out = []
    for term in lot.findall("cac:TenderingTerms/cac:AwardingTerms/cac:AwardingCriterion", NS):
        calc = _en(term, "cbc:CalculationExpression")
        for sub in term.findall("cac:SubordinateAwardingCriterion", NS):
            name = _en(sub, "cbc:Name")
            desc = _en(sub, "cbc:Description")
            weight = None
            for param in sub.findall(".//efac:AwardCriterionParameter", NS):
                code = param.find("efbc:ParameterCode", NS)
                if code is not None and code.get("listName") == "number-weight":
                    num = _text(param, "efbc:ParameterNumeric")
                    weight = float(num) if num else None
            if weight is None:
                weight = weight_from_text(name, desc)
            out.append(
                Criterion(
                    kind="award",
                    type=_text(sub, "cbc:AwardingCriterionTypeCode"),
                    name=name,
                    description=desc,
                    weight=weight,
                    lot=lot_id,
                )
            )
        if calc and not out:
            out.append(
                Criterion(kind="award", name=calc, weight=weight_from_text(calc), lot=lot_id)
            )
    return out


def parse_selection_criteria(lot: etree._Element, lot_id: str | None) -> list[Criterion]:
    out = []
    for sel in lot.findall(".//efac:SelectionCriteria", NS):
        out.append(
            Criterion(
                kind="selection",
                type=_text(sel, "cbc:TendererRequirementTypeCode"),
                name=_en(sel, "cbc:Name"),
                description=_en(sel, "cbc:Description"),
                lot=lot_id,
            )
        )
    return out


# ---------------------------------------------------------------- results (award notices)


def _is_sme(size: str | None) -> bool | None:
    """eForms economic-operator-size: micro | small | medium | sme | large."""
    if not size:
        return None
    return size in {"micro", "small", "medium", "sme"}


def parse_results(
    root: etree._Element, orgs: dict, notice_id: str, buyer: str | None, cpv: list[str]
) -> list[Award]:
    result = root.find(".//efac:NoticeResult", NS)
    if result is None:
        return []
    tenders: dict[str, dict] = {}
    for lt in result.findall("efac:LotTender", NS):
        tid = _text(lt, "cbc:ID")
        amount = lt.find("cac:LegalMonetaryTotal/cbc:PayableAmount", NS)
        tenders[tid] = {
            "lot": _text(lt, "efac:TenderLot/cbc:ID"),
            "party": _text(lt, "efac:TenderingParty/cbc:ID"),
            "value": float(amount.text) if amount is not None and amount.text else None,
            "currency": amount.get("currencyID") if amount is not None else None,
        }
    parties = {
        _text(tp, "cbc:ID"): _texts(tp, "efac:Tenderer/cbc:ID")
        for tp in result.findall("efac:TenderingParty", NS)
    }
    dates = {}
    for sc in result.findall("efac:SettledContract", NS):
        for tid in _texts(sc, "efac:LotTender/cbc:ID"):
            dates[tid] = _date(_text(sc, "cbc:AwardDate") or _text(sc, "cbc:IssueDate"))
    awards = []
    for lr in result.findall("efac:LotResult", NS):
        if _text(lr, "cbc:TenderResultCode") not in (None, "selec-w"):
            continue
        for tid in _texts(lr, "efac:LotTender/cbc:ID"):
            t = tenders.get(tid, {})
            members = parties.get(t.get("party"), [])
            for oid in members:
                org = orgs.get(oid, {})
                if not org.get("name"):
                    continue
                awards.append(
                    Award(
                        notice_id=notice_id,
                        lot=t.get("lot"),
                        supplier_name=org["name"],
                        supplier_id_raw=org.get("company_id"),
                        value=t.get("value") if len(members) == 1 else None,
                        currency=t.get("currency"),
                        award_date=dates.get(tid),
                        buyer=buyer,
                        cpv_codes=cpv,
                        is_sme=_is_sme(org.get("size")),
                    )
                )
    return awards


# ---------------------------------------------------------------- notice


def parse_notice(xml: bytes, pid: str | None = None) -> tuple[Notice, list[Award]]:
    root = etree.fromstring(xml)
    pid = pid or (_text(root, ".//efbc:NoticePublicationID") or "").lstrip("0") or "unknown"
    orgs = _organisations(root)
    buyer_id = _text(root, "cac:ContractingParty/cac:Party/cac:PartyIdentification/cbc:ID")
    buyer_org = orgs.get(buyer_id or "", {})
    project = root.find("cac:ProcurementProject", NS)
    cpv = _texts(project, ".//cbc:ItemClassificationCode") if project is not None else []
    lots = root.findall("cac:ProcurementProjectLot", NS)
    criteria, deadlines, docs, lot_ids = [], [], [], []
    for lot in lots:
        lot_id = _text(lot, "cbc:ID")
        lot_ids.append(lot_id or "")
        criteria += parse_award_criteria(lot, lot_id)
        criteria += parse_selection_criteria(lot, lot_id)
        if (d := _deadline(lot)) is not None:
            deadlines.append(d)
        docs += _texts(lot, ".//cac:CallForTendersDocumentReference//cbc:URI")
        cpv += [c for c in _texts(lot, ".//cbc:ItemClassificationCode") if c not in cpv]
    value_el = (
        project.find("cac:RequestedTenderTotal/cbc:EstimatedOverallContractAmount", NS)
        if project is not None
        else None
    )
    nuts = _text(
        root, ".//cac:RealizedLocation/cac:Address/cbc:CountrySubentityCode"
    ) or buyer_org.get("nuts")
    notice = Notice(
        notice_id=pid,
        source="ted",
        title=_en(project, "cbc:Name") if project is not None else "",
        buyer=buyer_org.get("name"),
        buyer_type=_text(root, ".//cbc:PartyTypeCode"),
        cpv_codes=list(dict.fromkeys(cpv)),
        procedure=_text(root, "cac:TenderingProcess/cbc:ProcedureCode"),
        estimated_value=float(value_el.text) if value_el is not None and value_el.text else None,
        currency=value_el.get("currencyID") if value_el is not None else None,
        published=_date(_text(root, ".//efbc:PublicationDate") or _text(root, "cbc:IssueDate")),
        deadline=min(deadlines) if deadlines else None,
        lots=[x for x in lot_ids if x],
        location=NUTS_IE.get(nuts or "", nuts),
        url=f"https://ted.europa.eu/en/notice/-/detail/{pid}",
        description=_en(project, "cbc:Description") if project is not None else None,
        criteria=criteria,
        documents=list(dict.fromkeys(docs)),
        raw={
            "notice_type": _text(root, "cbc:NoticeTypeCode"),
            "buyer_company_id": buyer_org.get("company_id"),
            "nuts": nuts,
        },
    )
    return notice, parse_results(root, orgs, pid, notice.buyer, notice.cpv_codes)


def load_dir(folder: Path) -> tuple[list[Notice], list[Award]]:
    notices, awards = [], []
    for path in sorted(folder.glob("*.xml")):
        n, a = parse_notice(path.read_bytes(), pid=path.stem)
        notices.append(n)
        awards += a
    return notices, awards
