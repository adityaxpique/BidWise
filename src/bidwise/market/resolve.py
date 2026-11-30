"""Award supplier names → CRO companies, through the matching adapter (Tributary)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import pandas as pd

from bidwise.ingest.store import Store
from bidwise.matching import FieldRule, MatchConfig, match_to_reference, org_key

CONSORTIUM_RE = re.compile(
    r"\b(consortium|joint venture|jv|in partnership with|partnership of)\b", re.I
)
SPLIT_RE = re.compile(r"\s+(?:and|&)\s+|\s*/\s*|\s*,\s*(?=[A-Z])|\s+in partnership with\s+", re.I)
STRIP_RE = re.compile(r"\b(consortium|joint venture|jv)\b|[()]", re.I)

UPPER, LOWER = 0.92, 0.80
NOISE_RE = re.compile(
    r"_\d+$|\((?:[^)]*\b(?:account|formerly|primary|ref|lot|supplier)\b[^)]*)\)|\[[^\]]*\]", re.I
)


def clean_supplier(name: str) -> str:
    """Drop publication noise: '_17679' id suffixes, '(Primary Account)', '[ARISE]'."""
    return re.sub(r"\s+", " ", NOISE_RE.sub(" ", name)).strip(" -") or name


SCHEMA = """
CREATE TABLE IF NOT EXISTS supplier_matches (
    supplier_name TEXT NOT NULL,
    member_name TEXT NOT NULL,
    company_num TEXT,
    score REAL,
    decision TEXT,
    method TEXT,
    candidates TEXT,
    PRIMARY KEY (supplier_name, member_name)
);
"""


@dataclass
class Resolution:
    supplier_name: str
    member_name: str
    company_num: str | None
    score: float
    decision: str  # match | possible | no_match
    method: str  # id | name
    candidates: list[dict] = field(default_factory=list)  # [{company_num, name, score, status}]


def split_members(name: str) -> list[str]:
    """Split consortium/JV names into members only when a consortium signal is present.

    'Smith & Jones Ltd' stays one name; 'Acme Ltd and Beta Ltd Consortium' becomes two;
    'Colas JV' becomes ['Colas'].
    """
    name = clean_supplier(name)
    if not CONSORTIUM_RE.search(name):
        return [name.strip()]
    cleaned = STRIP_RE.sub(" ", name)
    parts = [p.strip(" -") for p in SPLIT_RE.split(cleaned) if p and p.strip(" -")]
    parts = [re.sub(r"^(?:of|the)\s+", "", re.sub(r"\s+", " ", p), flags=re.I) for p in parts]
    parts = [p for p in parts if len(org_key(p)) >= 2]
    return parts or [name.strip()]


def _reference_frame(store: Store, queries: list[str]) -> pd.DataFrame:
    """Companies sharing at least one normalised name token with any query (keeps blocking cheap)."""
    tokens = {t for q in queries for t in org_key(q).split() if len(t) > 1}
    rows = store.db.execute(
        "SELECT company_num, name, name_norm, status, incorporated FROM companies"
    ).fetchall()
    df = pd.DataFrame(
        [dict(r) for r in rows],
        columns=["company_num", "name", "name_norm", "status", "incorporated"],
    )
    if df.empty:
        return df
    first = df["name_norm"].fillna("").str.split().str[0].fillna("")
    keep = first.isin(tokens) | df["name_norm"].fillna("").map(
        lambda n: bool(set(n.split()) & tokens) if len(n.split()) <= 2 else False
    )
    return df[keep].reset_index(drop=True)


def _by_id(store: Store, raw: str | None) -> str | None:
    """TED award notices often carry the CRO number as the winner's CompanyID."""
    if raw and re.fullmatch(r"\d{3,6}", raw.strip()):
        num = str(int(raw.strip()))
        if store.get_company(num):
            return num
    return None


def resolve_suppliers(store: Store, upper: float = UPPER, lower: float = LOWER) -> list[Resolution]:
    awards = store.awards()
    ids = {a.supplier_name: a.supplier_id_raw for a in awards if a.supplier_id_raw}
    suppliers = sorted({a.supplier_name for a in awards})
    members = [(s, m) for s in suppliers for m in split_members(s)]
    out: list[Resolution] = []
    pending = []
    for supplier, member in members:
        num = _by_id(store, ids.get(supplier))
        if num:
            company = store.get_company(num)
            cand = {"company_num": num, "name": company.name if company else "", "score": 1.0,
                    "status": ((company.status if company else "") or "").strip()}  # fmt: skip
            out.append(Resolution(supplier, member, num, 1.0, "match", "id", [cand]))
        else:
            pending.append((supplier, member))
    if not pending:
        return out
    ref = _reference_frame(store, [m for _, m in pending])
    if ref.empty:
        return out + [Resolution(s, m, None, 0.0, "no_match", "name") for s, m in pending]
    query = pd.DataFrame({"qid": range(len(pending)), "name": [m for _, m in pending]})
    config = MatchConfig(
        fields=[FieldRule(query="name", reference="name", comparator="org_name")],
        method="weighted", upper=upper, lower=lower, top_k=3,
    )  # fmt: skip
    results = match_to_reference(query, ref, config, query_id="qid", reference_id="company_num")
    info = ref.set_index("company_num")[["name", "status"]].to_dict("index")
    for res in results:
        supplier, member = pending[int(res.query_id)]
        cands = [
            {"company_num": str(c.reference_id), "name": info[c.reference_id]["name"],
             "score": c.score, "status": (info[c.reference_id]["status"] or "").strip()}
            for c in res.candidates
        ]  # fmt: skip
        best = _prefer_active(cands)
        decision = (
            "match"
            if best and best["score"] >= upper
            else "possible"
            if best and best["score"] >= lower
            else "no_match"
        )
        out.append(
            Resolution(
                supplier, member, best["company_num"] if best and decision != "no_match" else None,
                best["score"] if best else 0.0, decision, "name", cands,
            )
        )  # fmt: skip
    return out


def _prefer_active(cands: list[dict]) -> dict | None:
    """Among equally scored candidates, prefer a company whose status is Normal."""
    if not cands:
        return None
    top = max(c["score"] for c in cands)
    tied = [c for c in cands if abs(c["score"] - top) < 1e-6]
    return next((c for c in tied if c["status"].lower() == "normal"), tied[0])


def save(store: Store, resolutions: list[Resolution]) -> None:
    store.db.executescript(SCHEMA)
    store.db.execute("DELETE FROM supplier_matches")
    store.db.executemany(
        "INSERT OR REPLACE INTO supplier_matches VALUES (?,?,?,?,?,?,?)",
        [(r.supplier_name, r.member_name, r.company_num, r.score, r.decision, r.method, json.dumps(r.candidates))
         for r in resolutions],
    )  # fmt: skip
    store.db.commit()


def load(store: Store) -> list[Resolution]:
    store.db.executescript(SCHEMA)
    rows = store.db.execute("SELECT * FROM supplier_matches").fetchall()
    return [
        Resolution(r["supplier_name"], r["member_name"], r["company_num"], r["score"], r["decision"],
                   r["method"], json.loads(r["candidates"] or "[]"))
        for r in rows
    ]  # fmt: skip
