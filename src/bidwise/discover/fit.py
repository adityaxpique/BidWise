"""Explainable fit score: each component is 0..1 with a human-readable reason."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from bidwise.config import Settings
from bidwise.discover.bm25 import BM25
from bidwise.ingest.common import NUTS_COUNTIES, PROVINCES, county_in
from bidwise.matching import org_key, same_org
from bidwise.models import Award, CompanyProfile, Notice
from bidwise.profile.company import average_turnover


@dataclass
class Component:
    name: str
    score: float  # 0..1
    weight: float
    reason: str


@dataclass
class FitResult:
    notice: Notice
    components: list[Component]
    flags: list[str] = field(default_factory=list)

    @property
    def total(self) -> float:
        den = sum(c.weight for c in self.components)
        return (
            round(100 * sum(c.score * c.weight for c in self.components) / den, 1) if den else 0.0
        )

    def component(self, name: str) -> Component:
        return next(c for c in self.components if c.name == name)


# ---------------------------------------------------------------- components


def _significant(code: str) -> str:
    """CPV significance: '72200000' -> '722'; keep at least the 2-digit division."""
    digits = code[:8].rstrip("0")
    return digits if len(digits) >= 2 else code[:2]


def cpv_component(notice: Notice, profile: CompanyProfile) -> tuple[float, str]:
    if not notice.cpv_codes or not profile.cpv_interests:
        return 0.0, "no CPV codes to compare"
    best, best_reason = 0.0, "no shared CPV division"
    for theirs in notice.cpv_codes:
        for ours in profile.cpv_interests:
            sig = _significant(ours)
            if theirs.startswith(sig):
                return 1.0, f"{theirs} falls under your interest {ours}"
            shared = len(_common_prefix(theirs, sig))
            if shared >= 2:
                credit = min(0.75, 0.25 + 0.5 * (shared - 2) / max(1, len(sig) - 2))
                if credit > best:
                    best, best_reason = credit, f"{theirs} shares {shared}-digit prefix with {ours}"
    return best, best_reason


def _common_prefix(a: str, b: str) -> str:
    out = []
    for x, y in zip(a, b, strict=False):
        if x != y:
            break
        out.append(x)
    return "".join(out)


def value_component(
    notice: Notice, profile: CompanyProfile, settings: Settings
) -> tuple[float, str, list[str]]:
    value = notice.estimated_value
    if not value:
        return 0.5, "no estimated value published", []
    flags = []
    comfort = profile.max_contract_value_comfort
    turnover = average_turnover(profile)
    if turnover and value * settings.turnover_multiple > turnover * 3:
        flags.append(
            f"value €{value:,.0f} is large vs average turnover €{turnover:,.0f}; "
            "check the minimum turnover requirement"
        )
    if comfort and value > comfort:
        flags.append(f"above your comfort band (€{comfort:,.0f})")
        return round(comfort / value, 2), f"€{value:,.0f} exceeds comfort €{comfort:,.0f}", flags
    return 1.0, f"€{value:,.0f} within your comfort band", flags


def _in_regions(county: str, regions: set[str]) -> str | None:
    if county.lower() in regions:
        return f"{county} is one of your regions"
    for province, counties in PROVINCES.items():
        if province.lower() in regions and county in counties:
            return f"{county} is in {province}"
    return None


def region_component(notice: Notice, profile: CompanyProfile) -> tuple[float, str]:
    """County (from location or buyer name) first; TED NUTS regions get partial credit when
    one of their counties is yours."""
    if not profile.regions:
        return 0.5, "no regions in profile"
    regions = {r.lower() for r in profile.regions}
    irish = notice.source in ("etenders", "ted")
    loc = notice.location or ""
    county = county_in(loc) or county_in(notice.buyer)
    if loc.lower() in regions:
        return 1.0, f"{loc} is one of your regions"
    if county and (why := _in_regions(county, regions)):
        return 1.0, why
    nuts_counties = NUTS_COUNTIES.get(loc, [])
    hits = [c for c in nuts_counties if _in_regions(c, regions)]
    if hits:
        return 0.8, f"{loc} region includes {', '.join(hits)}"
    if not loc and not county:
        return (
            (0.7, "location not stated; Irish notice")
            if "ireland" in regions and irish
            else (0.5, "location not stated")
        )
    where = county or loc
    if "ireland" in regions and irish:
        return 0.6, f"{where}: outside your core regions but in Ireland"
    return 0.2, f"{where} is outside your regions"


def deadline_component(
    notice: Notice, settings: Settings, today: date
) -> tuple[float, str, list[str]]:
    if notice.deadline is None:
        return 0.5, "no deadline published", []
    days = (notice.deadline.date() - today).days
    if days < 0:
        return 0.0, f"closed {-days} days ago", ["closed"]
    if days >= settings.min_prep_days:
        return 1.0, f"{days} days left", []
    return (
        round(days / settings.min_prep_days, 2),
        f"only {days} days left (min prep {settings.min_prep_days})",
        [f"tight deadline: {days} days"],
    )


def buyer_component(
    notice: Notice, profile: CompanyProfile, awards_by_buyer: dict[str, list[Award]]
) -> tuple[float, str]:
    if not notice.buyer:
        return 0.0, "buyer unknown"
    buyer_key = org_key(notice.buyer)
    for c in profile.past_contracts:
        if same_org(c.client, notice.buyer):
            return 1.0, f"you delivered for {c.client} in {c.year}"
    history = awards_by_buyer.get(buyer_key, [])
    our_key = org_key(profile.name)
    if any(org_key(a.supplier_name) == our_key for a in history):  # exact: avoid false wins
        return 1.0, "you have won from this buyer before"
    divisions = {code[:2] for code in profile.cpv_interests}
    similar = [a for a in history if any(c[:2] in divisions for c in a.cpv_codes)]
    if similar:
        smes = sum(1 for a in similar if a.is_sme)
        return 0.5, f"buyer awarded {len(similar)} contracts in your CPV areas ({smes} to SMEs)"
    return 0.0, "no history with this buyer"


# ---------------------------------------------------------------- scoring


SMALL_CORPUS = 5
TERMS_FOR_FULL_MARKS = 6


def profile_query(profile: CompanyProfile) -> str:
    return " ".join(profile.keywords) + " " + profile.capabilities


def score_notices(
    notices: list[Notice],
    profile: CompanyProfile,
    settings: Settings,
    awards: list[Award] | None = None,
    today: date | None = None,
) -> list[FitResult]:
    today = today or date.today()
    w = settings.fit_weights
    awards_by_buyer: dict[str, list[Award]] = {}
    for a in awards or []:
        awards_by_buyer.setdefault(org_key(a.buyer), []).append(a)
    index = BM25([f"{n.title} {n.description or ''}" for n in notices])
    query = profile_query(profile)
    raw = index.scores(query)
    top = max(raw) if raw and max(raw) > 0 else 1.0

    results = []
    for i, notice in enumerate(notices):
        cpv_s, cpv_r = cpv_component(notice, profile)
        terms = index.matched_terms(query, i)
        if len(notices) >= SMALL_CORPUS:
            kw_s = round(min(1.0, raw[i] / top), 2)
        else:  # BM25 normalised over 1-4 notices is meaningless; use matched-term share
            kw_s = round(min(1.0, len(terms) / TERMS_FOR_FULL_MARKS), 2)
        kw_r = f"matched: {', '.join(terms[:6])}" if terms else "no keyword overlap"
        val_s, val_r, val_flags = value_component(notice, profile, settings)
        reg_s, reg_r = region_component(notice, profile)
        dl_s, dl_r, dl_flags = deadline_component(notice, settings, today)
        buy_s, buy_r = buyer_component(notice, profile, awards_by_buyer)
        results.append(
            FitResult(
                notice=notice,
                components=[
                    Component("cpv", cpv_s, w.cpv, cpv_r),
                    Component("keywords", kw_s, w.keywords, kw_r),
                    Component("value", val_s, w.value, val_r),
                    Component("region", reg_s, w.region, reg_r),
                    Component("deadline", dl_s, w.deadline, dl_r),
                    Component("buyer", buy_s, w.buyer, buy_r),
                ],
                flags=val_flags + dl_flags,
            )
        )
    return sorted(results, key=lambda r: -r.total)


def is_open(notice: Notice, today: date) -> bool:
    return notice.deadline is not None and notice.deadline.date() >= today
