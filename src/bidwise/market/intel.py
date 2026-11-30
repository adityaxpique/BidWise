"""Market aggregates: buyers, winners (resolved to CRO), values, incumbency, SME share."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date

from bidwise.ingest.store import Store
from bidwise.market.resolve import Resolution
from bidwise.matching import org_key
from bidwise.models import Award

VALUE_BINS = [25_000, 100_000, 250_000, 500_000, 1_000_000, 5_000_000, 10**12]


@dataclass
class Winner:
    name: str
    wins: int
    value: float
    buyers: int
    company_num: str | None = None
    company_name: str | None = None
    incorporated: int | None = None
    status: str | None = None
    size: str = "n/a"
    decision: str = "no_match"


@dataclass
class BuyerIncumbency:
    buyer: str
    awards: int
    top_supplier: str
    top_share: float
    repeat_winners: list[tuple[str, int]] = field(default_factory=list)


@dataclass
class MarketIntel:
    filters: dict[str, str]
    awards: int
    total_value: float
    valued_awards: int
    top_buyers: list[tuple[str, int, float]]
    top_winners: list[Winner]
    values: list[float]
    incumbency: list[BuyerIncumbency]
    sme_share: float | None
    sme_known: int
    unresolved_rate: float | None
    suppliers: int
    resolution_counts: dict[str, int]


def filter_awards(
    awards: list[Award], cpv: str | None = None, buyer: str | None = None, since: int | None = None
) -> list[Award]:
    out = awards
    if cpv:
        sig = cpv.rstrip("0") or cpv[:2]
        sig = sig if len(sig) >= 2 else cpv[:2]
        out = [a for a in out if any(c.startswith(sig) for c in a.cpv_codes)]
    if buyer:
        key = org_key(buyer)
        out = [a for a in out if key and key in org_key(a.buyer)]
    if since:
        out = [a for a in out if a.award_date is None or a.award_date >= date(since, 1, 1)]
    return out


def _size(awards: list[Award]) -> str:
    flags = [a.is_sme for a in awards if a.is_sme is not None]
    if not flags:
        return "n/a"
    return "SME" if sum(flags) >= len(flags) / 2 else "large"


def build_intel(
    store: Store,
    resolutions: list[Resolution],
    cpv: str | None = None,
    buyer: str | None = None,
    since: int | None = None,
    top: int = 15,
) -> MarketIntel:
    awards = filter_awards(store.awards(), cpv, buyer, since)
    res_by_supplier: dict[str, list[Resolution]] = defaultdict(list)
    for r in resolutions:
        res_by_supplier[r.supplier_name].append(r)

    by_buyer: dict[str, list[Award]] = defaultdict(list)
    by_supplier: dict[str, list[Award]] = defaultdict(list)
    for a in awards:
        by_buyer[a.buyer or "Unknown buyer"].append(a)
        by_supplier[a.supplier_name].append(a)

    top_buyers = sorted(
        ((b, len(v), sum(a.value or 0 for a in v)) for b, v in by_buyer.items()),
        key=lambda t: (-t[1], -t[2]),
    )[:top]

    winners = []
    for name, wins in by_supplier.items():
        w = Winner(
            name,
            len(wins),
            sum(a.value or 0 for a in wins),
            len({a.buyer for a in wins}),
            size=_size(wins),
        )
        matched = [r for r in res_by_supplier.get(name, []) if r.company_num]
        if matched:
            r = matched[0]
            company = store.get_company(r.company_num)
            if company:
                w.company_num, w.company_name = company.company_num, company.name
                w.incorporated = company.incorporated.year if company.incorporated else None
                w.status = (company.status or "").strip() or None
            w.decision = r.decision
        elif res_by_supplier.get(name):
            w.decision = res_by_supplier[name][0].decision
        winners.append(w)
    winners.sort(key=lambda w: (-w.wins, -w.value))

    incumbency = []
    for b, v in by_buyer.items():
        if len(v) < 3:
            continue
        counts = Counter(org_key(a.supplier_name) or a.supplier_name for a in v)
        names = {org_key(a.supplier_name) or a.supplier_name: a.supplier_name for a in v}
        (top_key, top_n), *_ = counts.most_common(1)
        repeats = [(names[k], n) for k, n in counts.most_common() if n >= 2]
        incumbency.append(BuyerIncumbency(b, len(v), names[top_key], top_n / len(v), repeats))
    incumbency.sort(key=lambda i: (-i.top_share, -i.awards))

    sme_flags = [a.is_sme for a in awards if a.is_sme is not None]
    relevant = [r for s in by_supplier for r in res_by_supplier.get(s, [])]
    counts = Counter(r.decision for r in relevant)
    unresolved = (counts.get("no_match", 0) / len(relevant)) if relevant else None
    values = [a.value for a in awards if a.value]
    return MarketIntel(
        filters={k: str(v) for k, v in {"cpv": cpv, "buyer": buyer, "since": since}.items() if v},
        awards=len(awards),
        total_value=sum(values),
        valued_awards=len(values),
        top_buyers=top_buyers,
        top_winners=winners[:top],
        values=values,
        incumbency=incumbency[:top],
        sme_share=(sum(sme_flags) / len(sme_flags)) if sme_flags else None,
        sme_known=len(sme_flags),
        unresolved_rate=unresolved,
        suppliers=len(by_supplier),
        resolution_counts=dict(counts),
    )
