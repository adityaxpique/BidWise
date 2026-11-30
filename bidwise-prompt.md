# Build brief: **Bidwise** — Irish public tender intelligence for SMEs

> Find the right tenders, never miss a requirement, know who you're up against. CLI: `bidwise`.

You are building this project from scratch, **unattended, overnight**. Nobody will answer questions. Read this whole file first, then work through the milestones in order. Where this brief is silent, make a reasonable choice, log it in `DECISIONS.md` (format in §12) and keep going.

---

## 1. What we're building and why

Irish SMEs lose public contracts for avoidable reasons: they miss a pass/fail requirement buried on page 37, bid for work they could never qualify for, or don't know that the same incumbent has won that buyer's last four contracts. Tender packs are long PDFs and Word files; bid teams at small firms are one or two people.

**Bidwise does four jobs:**
1. **Discover**: pull open Irish (and EU/UK) tender notices and rank them against a company profile, with an explainable fit score.
2. **Dissect**: read a tender pack and extract every requirement into a **compliance matrix**: pass/fail items, scored award criteria with weights, eligibility thresholds and submission rules, each linked to the exact page and quote.
3. **Decide**: compare the requirements to the company profile and give a **bid/no-bid** call with reasons (hard fails first), plus the evidence gaps to close.
4. **Know the market**: who wins what, from which buyers, at what values. Award winners are matched to the Companies Registration Office (CRO) register using **Tributary**, the companion record-matching library.

Design principles:
- **Never miss a requirement.** Extraction is followed by a coverage sweep that flags every "must/shall/required" sentence not covered by an extracted requirement.
- **Every claim is anchored.** Each requirement carries a document, page and exact quote that's verified as a substring of the parsed text. No anchor, no requirement.
- **Never invent company facts.** Drafts use `[EVIDENCE NEEDED: …]` placeholders rather than making up experience, certifications or numbers.
- **Open data, respectfully.** Use only open-licensed data and public APIs; throttle requests; never commit downloaded tender documents (commit scripts and notice IDs instead).
- **Decision support, not advice.** Put a clear disclaimer in the README and in reports: the bidder must verify everything against the official documents.

---

## 2. Data sources (verified to exist; inspect actual formats at runtime and adapt)

| Source | What | Licence / access | Use |
|---|---|---|---|
| **eTenders open data** (Office of Government Procurement) | CSV of Irish public procurement notices, awards, procedures and supplier details. Landing page `https://data.gov.ie/dataset/contract-notices-published-on-etenders`; download URL listed there (at time of writing `https://assets.gov.ie/static/documents/c41c3a86/Public_Procurement_Opendata_Dataset.csv`). Updated quarterly. | CC BY 4.0 | Market intelligence, award winners, buyer history |
| **CRO Open Data Portal** | Company register (`companies.csv.zip`) and financial statements CSVs by year, via `https://opendata.cro.ie/` (CKAN; API `https://opendata.cro.ie/api/3/action/datastore_search`). Updated daily. | CC BY 4.0 | Company profiles, matching award winners to registered companies, size bands |
| **TED (Tenders Electronic Daily)** | EU notices incl. Irish above-threshold tenders in eForms XML. Anonymous Search API (docs `https://docs.ted.europa.eu/api/latest/search.html`), and direct links `https://ted.europa.eu/en/notice/{publication-number}/xml`. | Open data | Structured notice fields (CPV, value, deadlines, lots, **award and selection criteria**), used as the **answer key** for extraction evaluation |
| **UK Find a Tender (OCDS API)** | OCDS JSON release and record packages, e.g. `GET https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages`. Some records link to downloadable tender documents (attachments). | Open Government Licence | Openly downloadable **tender documents** for the document-analysis pipeline |
| **Manual drop folder** `data/manual/<tender-id>/` | Irish tender packs the user downloads themselves after logging in to eTenders | User-supplied | Real Irish document demo |

Rules:
- **Discover schemas at runtime.** Fetch, inspect columns and fields, then write the loaders. Record the observed schema in `docs/data-sources.md` with the retrieval date.
- Throttle all HTTP to **≤ 1 request/second per host**, send a descriptive `User-Agent`, retry with backoff, and cache every response under `data/cache/` (gitignored).
- **Commit small test fixtures only**: e.g. 200 eTenders rows, 500 CRO rows (CC BY 4.0 allows redistribution with attribution; add `fixtures/ATTRIBUTION.md`), 5 TED XML notices, 3 OCDS records. **Never commit tender PDFs or DOCX.** For document tests, generate synthetic tender documents yourself (§5.4).
- If the network is unavailable overnight, build everything against fixtures and synthetic documents, and note it in `PROGRESS.md`.

---

## 3. Tech stack (fixed — don't relitigate)

- Python 3.12, **uv**, `ruff`, `pytest`
- **Typer** CLI, **Rich**, **Pydantic v2**, `pyyaml`, **httpx**, **pandas**, **lxml** (eForms XML)
- Documents: **pypdf** (with **pdfplumber** for tables when needed), **python-docx**. For synthetic test documents, **reportlab** (PDF) and python-docx (DOCX).
- Search: our own **BM25** over notices and document chunks (no vector database)
- Outputs: **openpyxl** for the compliance matrix XLSX; **Jinja2** single-file HTML reports with inline SVG charts (no JS libraries, no CDN)
- **Tributary** as a dependency for record matching (§5.7):
  - First try `uv add "tributary @ git+https://github.com/<OWNER>/tributary"`. Read `<OWNER>` from `git remote get-url origin` of this repo, and assume the Tributary repo sits under the same owner.
  - Then try a local path `../tributary`.
  - If both fail, implement `bidwise/matching/fallback.py` exposing the **same interface** (`match_to_reference`, `MatchConfig`, `FieldRule`, `MatchResult`, `normalise.org_name`) with a simple org-name normaliser + rapidfuzz scoring, and log it in PROGRESS as "using fallback matcher". Keep all calls behind `bidwise/matching/__init__.py` so swapping later is one line.
- Optional extra `[llm]`: `anthropic` (default `claude-sonnet-5-5` for requirement extraction; `claude-haiku-5-5` for classification and fit rationales; configurable)
- Same LLM pattern: protocol + Anthropic client + deterministic **FakeLLM** + SQLite cache. **Everything must work without an API key.**

---

## 4. Architecture

```
            ┌───────────── INGEST ─────────────┐
 eTenders CSV ─┐                                │
 TED API/XML ──┼──▶ Notice store (SQLite) ◀─────┤
 FTS OCDS ─────┘        │                       │
 CRO register + financials ──▶ Company store (SQLite)
                        │                       │
   company_profile.yaml ┼──────────────┐        │
                        ▼              ▼        ▼
                  1. DISCOVER     4. MARKET INTEL (awards × CRO via Tributary)
                  fit score            winners, buyers, values, incumbents
                        │
            tender pack (PDF/DOCX)
                        ▼
                  2. DISSECT: parse → sections/pages → extract requirements (LLM | rules)
                        │         → anchor & verify quotes → coverage sweep → dedupe/merge
                        ▼
                  3. DECIDE: requirements × company profile → met / gap / unknown
                        │         → bid/no-bid with reasons → response outline (no invented facts)
                        ▼
                  REPORTS: bid-pack report.html, compliance_matrix.xlsx, outline.md, market.html
                        ▲
                  EVALUATE: vs TED eForms criteria (answer key), vs hand-labelled gold, coverage proxy
```

### Package layout

```
bidwise/
  pyproject.toml  README.md  DECISIONS.md  PROGRESS.md  Makefile
  docs/data-sources.md
  src/bidwise/
    cli.py
    models.py
    http.py                 # throttled, cached httpx client
    ingest/
      etenders.py           # CSV loader → Notice/Award rows (schema discovered at runtime)
      cro.py                # companies + financial statements loader
      ted.py                # Search API client + eForms XML parser (key fields, lots, criteria)
      fts.py                # Find a Tender OCDS client + attachment discovery + downloader
      store.py              # SQLite schema and upserts
    profile/company.py      # company_profile.yaml schema + loader + CRO enrichment
    discover/
      bm25.py
      fit.py                # explainable fit scoring
    dissect/
      parse.py              # PDF/DOCX → pages, headings, paragraphs, tables, with offsets
      chunk.py              # section-aware chunks
      extract.py            # LLM / rule-based requirement extraction
      anchor.py             # quote → (doc, page, char span) verification
      sweep.py              # coverage sweep for missed modal sentences
      merge.py              # dedupe and merge across chunks and documents
    decide/
      gap.py                # requirement × profile → status + evidence pointer
      bidno.py              # bid/no-bid logic
      outline.py            # response outline with weight-proportional allocation
    market/
      resolve.py            # award winners → CRO via Tributary
      intel.py              # aggregates: buyers, winners, CPV, values, incumbency, SME share
    matching/__init__.py    # Tributary import or fallback (same interface)
    evaluate/
      vs_ted.py             # extraction recall vs eForms award/selection criteria
      vs_gold.py            # precision/recall vs hand-labelled requirements
      coverage.py           # modal-sentence coverage proxy
      matching_eval.py      # winner→CRO precision/recall vs hand labels
      label.py              # Rich TUIs for labelling requirements and match pairs
    synth/tender_docs.py    # synthetic tender packs with known requirements (answer key)
    llm/                    # base, anthropic_client, fake, cache
    report/                 # html.py, svg.py, xlsx.py, templates/
  fixtures/                 # small open-data samples + ATTRIBUTION.md
  examples/company_profile.yaml   # a fictional Irish IT services SME
  tests/
```

---

## 5. Stages in detail

### 5.1 Models (`models.py`)
- **Notice**: `notice_id`, `source` (`etenders|ted|fts`), `title`, `buyer`, `buyer_type`, `cpv_codes`, `procedure`, `estimated_value`, `currency`, `published`, `deadline`, `lots`, `location`, `url`, `raw` (dict)
- **Award**: `notice_id`, `lot`, `supplier_name`, `supplier_id_raw` (if present), `value`, `award_date`, `buyer`
- **Company**: `company_num`, `name`, `status`, `type`, `incorporated`, `address`, `financials` (by year, if available)
- **CompanyProfile** (the bidder, from YAML): `name`, `cro_number`, `cpv_interests`, `keywords`, `regions`, `turnover_by_year`, `employees`, `certifications` (e.g. ISO 9001/27001), `insurance` (type → cover amount), `past_contracts` (client, value, year, description, reference available), `capabilities` (free text), `max_contract_value_comfort`
- **Requirement**: `req_id`, `text` (normalised statement), `kind` (`pass_fail | award_criterion | information | submission_rule | deadline`), `category` (`eligibility | financial_standing | insurance | certification | experience_references | technical | staffing | pricing | submission_format | timeline | other`), `weight` (award criteria only), `threshold` (structured, e.g. `{type: "min_turnover", amount: 500000, currency: "EUR", years: 3}`), `anchors` (doc, page, char start/end, verified quote), `confidence`, `extracted_by` (`llm|rules|human`)
- **GapItem**: `req_id`, `status` (`met | gap | unknown | needs_evidence`), `evidence` (profile field path or note), `reason`
- **BidDecision**: `call` (`bid | no_bid | bid_with_conditions`), `hard_fails`, `gaps_to_close`, `fit_score`, `rationale`

### 5.2 Ingest
- `bidwise ingest etenders`, `bidwise ingest cro`, `bidwise ingest ted --country IRL --since 2025-01-01 --limit 500`, `bidwise ingest fts --since … --limit …`
- All of them upsert into `data/bidwise.sqlite`. All of them are idempotent.
- TED eForms parser: extract the key fields, including **award criteria (name, type, weight)** and **selection criteria** where present, into structured columns. These become the extraction answer key.
- FTS: record attachment URLs from OCDS `documents`; `bidwise fetch-docs <notice_id>` downloads them into `data/docs/<notice_id>/` (gitignored).

### 5.3 Discover — explainable fit score
`bidwise discover --profile examples/company_profile.yaml --open-only --top 20`. Score components (weights in config), each shown in the output:
- CPV match (exact code, then shared prefix levels, partial credit)
- keyword/BM25 relevance of title and description vs profile capabilities and keywords
- value fit (estimated value vs turnover and comfort band; *flag* rather than exclude)
- region match
- deadline feasibility (days remaining vs a configurable minimum prep time)
- buyer familiarity (past awards to this company or similar suppliers, via market intel)

Output: a Rich table plus `discover.html` with the per-component breakdown for each notice.

### 5.4 Dissect — requirement extraction (the core)

**Parse**: PDF and DOCX into pages → blocks (heading, paragraph, list item, table row), keeping character offsets per page so quotes can be anchored. Detect heading hierarchy (numbering patterns like `3.2.1`, font cues if available, ALL CAPS). Turn tables into row text with headers attached (award-criteria and scoring tables are common).

**Extract** (per section-aware chunk):
- LLM mode: structured output of `Requirement` candidates, each with an exact supporting quote. Instruct it to capture thresholds as structured data (turnover, insurance amounts, years of experience, number of references, certifications, page limits, file formats, deadlines, clarification windows).
- Rules mode (offline default and baseline): sentence segmentation plus patterns for modal verbs (`must`, `shall`, `is required`, `mandatory`, `will be excluded`, `pass/fail`, `minimum`, `not less than`), money amounts, `ISO \d+`, `years`, `references`, award-criteria tables (a weights column summing to ~100%), and deadline phrases. Classify kind and category with keyword rules.

**Anchor**: verify every quote is an exact substring (after whitespace normalisation, mapped back to original offsets) of the page text. Unverifiable quotes: drop the requirement and count it.

**Coverage sweep**: find every sentence containing a modal or obligation pattern that isn't overlapped by any anchored requirement. List them as `possible_missed` for review. In LLM mode, optionally run a second extraction pass on just those sentences. Report the **coverage %** (proxy metric).

**Merge**: deduplicate near-identical requirements across chunks and documents (normalised-text similarity plus the same threshold), keeping all anchors.

**Synthetic tender packs** (`bidwise synth tender --seed 3`): generate realistic multi-section Irish-style tender documents (Instructions to Tenderers, Specification, Award Criteria table, Declarations) as PDF and DOCX, with a known answer key of requirements (including buried pass/fail items, an award-criteria table, insurance and turnover thresholds, and a page limit). These drive the tests and offline demo. Vary the phrasing so the rules don't trivially overfit.

### 5.5 Decide
- **Gap analysis**: for each requirement, check it against the profile. For structured thresholds, compare deterministically (turnover ≥ X for N years, insurance cover ≥ Y, cert present, ≥ K references in the past M years). For everything else, use LLM or Fake judgement and default to `needs_evidence` or `unknown`. **Never `met` without a profile field to point at.**
- **Bid/no-bid**:
  - any unmet `pass_fail` → `no_bid` (or `bid_with_conditions` if it's fixable before the deadline, e.g. getting insurance, flagged by category)
  - otherwise bid if fit score ≥ threshold
  - always list gaps to close and the riskiest unknowns
- **Response outline** (`outline.md`): one section per award criterion, with page or word allocation proportional to its weight (respecting any page limit), the requirement IDs each section must address, and evidence suggestions drawn from the profile (past contracts, certifications). Missing evidence is shown as `[EVIDENCE NEEDED: …]`. No invented facts, ever. Add a test that scans outlines for numbers or claims absent from the profile.
- **Compliance matrix** (`compliance_matrix.xlsx`): columns `Req ID | Requirement | Kind | Category | Weight | Threshold | Source (doc p.X) | Quote | Status | Evidence | Owner | Notes`. Conditional formatting by status; frozen header; filters on.

### 5.6 Reports
- `bidwise analyse <tender-folder> --profile …` → `reports/<tender-id>/report.html` with:
  - decision box (call, hard fails, top gaps)
  - fit breakdown
  - award-criteria chart (inline SVG)
  - requirements table grouped by kind and category, with anchors that expand to show the quote in context
  - possible-missed list from the sweep
  - links to `compliance_matrix.xlsx` and `outline.md`
  - disclaimer
- `bidwise market --cpv 72000000 --since 2022` → `market.html`: top buyers, top winners (resolved to CRO companies with incorporation year and size band where available), award value distribution, repeat-winner/incumbency signals per buyer, unresolved-supplier rate.

### 5.7 Market intel and Tributary matching
- Normalise award supplier names and match them to the CRO register with `tributary.match_to_reference` (comparator `org_name`, blocking on name tokens and phonetic keys). Handle `Ltd/Limited/DAC/CLG/Teoranta`, `t/a`, fadas, `&`, and consortium or joint-venture names (split on ` and `/`&`/`/` only when a "consortium/JV" signal is present; otherwise treat as one name).
- Keep `possible` matches in a review queue: `bidwise label matches` shows the supplier name next to the top 3 CRO candidates with scores.
- **No answer key exists here. Do not invent labels.** Build the labelling tool, generate a stratified sample of 200 candidate pairs into `labels/matches_todo.jsonl`, and leave labelling to the owner (note it in the morning summary). `matching_eval.py` reports precision and recall once labels exist, and "no labels yet" otherwise.

---

## 6. Evaluation (put it in the README and the reports)

1. **Synthetic packs**: requirement precision and recall vs the generated answer key, by kind and category; **pass/fail recall reported separately** (the number that matters most).
2. **TED answer key**: for TED notices with documents available (via FTS attachments or manual drop), compare extracted award criteria (names and weights) to the eForms structured criteria. Report criteria recall and weight-match accuracy.
3. **Hand-labelled gold**: `bidwise label requirements <tender-folder>` lets the owner label real documents later. Ship the tool and an empty gold folder.
4. **Coverage proxy**: % of modal sentences covered, with a list of uncovered ones.
5. **Matching**: winner→CRO precision and recall once labels exist; unresolved rate always.
6. **Rules vs LLM** comparison on the synthetic set (and TED set if available) when an API key exists: recall, precision, cost (calls/tokens).

---

## 7. CLI surface

```
bidwise init                                  # scaffold config + example company profile
bidwise ingest etenders | cro | ted [--country IRL --since D --limit N] | fts [--since D --limit N]
bidwise fetch-docs <notice_id>
bidwise discover --profile P [--open-only --top 20]
bidwise synth tender --seed N -o data/synthetic/<id>/
bidwise analyse <tender-folder> --profile P [--mode rules|llm]
bidwise market [--cpv CODE --buyer NAME --since YEAR]
bidwise label requirements <tender-folder>
bidwise label matches
bidwise evaluate synthetic | ted | gold | matching
bidwise report <tender-id> [--open]
```

Makefile:
- `make test`, `make lint`
- `make demo-offline`: synthetic tender packs + fixtures → discover, analyse and market reports, no key, no network
- `make demo-live`: ingests real open data with small limits, then discover and market on real data
- `make demo-llm`: LLM extraction on synthetic packs plus up to 3 real documents, capped calls

---

## 8. Offline mode and tests

All tests pass with **no API key and no network** (fixtures and synthetic docs only).
- eTenders/CRO/TED/OCDS loaders on fixtures (TED eForms criteria parsing included)
- PDF and DOCX parsing keeps page offsets; anchors verify; unverifiable quotes are dropped
- Rules extraction on synthetic packs: pass/fail recall ≥ 0.9 (if not reachable, investigate, log, and adjust only with a DECISIONS entry)
- Coverage sweep finds a deliberately buried requirement that the extractor is forced to miss
- Merge deduplicates across chunks
- Threshold comparisons (turnover over N years, insurance, references, certifications)
- Bid/no-bid logic on hand-built cases
- **Outline contains no facts absent from the profile** (number and claim scan)
- XLSX matrix opens and has the expected columns and formatting
- Matching adapter works with both Tributary and the fallback (same interface)
- HTTP client throttling and caching (mocked)
- End-to-end offline demo produces all reports

---

## 9. Milestones (in order; commit and push after each)

| # | Milestone | Done when |
|---|---|---|
| M0 | Scaffold: uv, ruff, pytest, Typer, Makefile, README stub, DECISIONS.md, PROGRESS.md, .gitignore (`data/`, `reports/`, `.env`) | `uv run bidwise --help` works |
| M1 | Models, throttled cached HTTP client, LLM layer (Fake + Anthropic + cache), SQLite store | unit tests pass |
| M2 | Data discovery: fetch real samples (if network), document schemas in `docs/data-sources.md`, commit small fixtures + attribution | fixtures load |
| M3 | Ingest: eTenders, CRO, TED (incl. eForms criteria), FTS (incl. attachments) | loaders tested on fixtures |
| M4 | Company profile + discover with explainable fit | discover report on fixtures |
| M5 | Synthetic tender packs with answer key | packs + answer keys generated deterministically |
| M6 | Parse + chunk + rules extraction + anchoring + sweep + merge | synthetic pass/fail recall ≥ 0.9 |
| M7 | LLM extraction mode (Fake offline; Anthropic when keyed) | modes switchable; tests pass offline |
| M8 | Decide: gap analysis, bid/no-bid, outline (no invented facts), XLSX matrix | decision tests pass |
| M9 | Matching adapter (Tributary or fallback) + market intel + labelling tools | market report on fixtures |
| M10 | Evaluation suite (synthetic, TED, gold, coverage, matching) | `bidwise evaluate synthetic` reports numbers |
| M11 | HTML reports + README polish (§11) + `make demo-offline` and `make demo-live` | a stranger can run the offline demo in 5 minutes |

**Stretch (only after M0–M11 are green):** deadline and clarification-window alerts (iCal export); a "what changed" diff between tender versions or clarifications; a Pledge-style contract test that the outline never invents facts, run against the LLM mode; buyer profiles (typical criteria weights per buyer over time); a minimal local web UI.

If you're stuck on something for ~30 minutes, write it under "Blocked" in `PROGRESS.md`, take the simplest workaround and move on.

---

## 10. Performance and politeness guardrails

- HTTP ≤ 1 request/second per host; cache everything; `make demo-live` uses small limits (e.g. TED 200 notices, FTS 100 records).
- Large CSVs (the CRO register) load in chunks into SQLite with indexes on normalised names.
- Never scrape pages behind logins or bypass access controls. eTenders documents come only from the user's manual drop folder.

---

## 11. README must include

1. Pitch: the SME bid problem and the four jobs
2. **Disclaimer**: decision support only; verify against the official documents; not legal or procurement advice
3. Data sources table (§2) with licences and attribution
4. 5-minute offline quickstart, then the live-data quickstart
5. How extraction works: anchoring, the coverage sweep, rules vs LLM, and why "never miss a requirement" drives the design
6. Bid/no-bid logic and the no-invented-facts guarantee
7. Market intel and how supplier → CRO matching works (via Tributary), with the honest note that accuracy depends on labelled pairs
8. Evaluation results and methodology (§6)
9. Companion projects: **Tributary** (record matching engine used here). Optionally mention Pledge/Ragnostic if relevant
10. Roadmap

---

## 12. `DECISIONS.md` format (the owner uses this for interview prep)

```
## D-006: Every requirement must carry a verified quote anchor
- Milestone:
- Context:
- Options considered:
- Decision:
- Why (including trade-offs accepted):
- Revisit if:
```

Seed it with: open-data-only sources; runtime schema discovery; TED eForms criteria as the answer key; synthetic tender packs; verified anchors; coverage sweep; rules baseline + LLM mode; deterministic threshold checks; no invented facts in outlines; Tributary dependency with a same-interface fallback; no committed tender documents; no invented match labels.

---

## 13. Guardrails for working overnight

- **Never block on a question.** Decide, log it, continue.
- Develop and test **offline**. Network only in ingest/fetch commands and `make demo-live`; Claude only in `make demo-llm` (capped).
- Never commit secrets, `.env`, `data/`, downloaded documents or full datasets (fixtures only).
- **Git:** a remote named `origin` is already configured. After each milestone: `ruff`, `pytest`, update `PROGRESS.md` and `DECISIONS.md`, commit, then `git push origin main`. If a push fails, keep committing locally, note it in `PROGRESS.md`, and carry on. Never force-push or rewrite history.
- **Commit messages contain no AI attribution:** no `Co-Authored-By` trailer, no "Generated with Claude Code" line. Use plain conventional messages (`feat: eForms award criteria parser`). Don't change the git `user.name` / `user.email` config.
- Boring, readable, type-hinted code; functions small enough to explain in an interview.
- At the end, write a **"Morning summary"** at the top of `PROGRESS.md`: what works, what doesn't, which data sources were reachable, how to run both demos, the extraction metrics, **the labelling tasks waiting for the owner** (match pairs, gold requirements), and the top 3 next steps.
