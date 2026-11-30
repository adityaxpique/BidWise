# Bidwise

**Irish public tender intelligence for SMEs.** Find the right tenders, never miss a requirement,
know who you're up against.

Irish SMEs lose public contracts for avoidable reasons. They miss a pass/fail requirement buried
on page 37, bid for work they could never qualify for, or don't know that the same incumbent has
won that buyer's last four contracts. Tender packs are long PDFs and Word files, and a small
firm's bid team is one or two people.

Bidwise does four jobs:

1. **Discover**: pull Irish (and EU/UK) tender notices from open data and rank them against your
   company profile with an explainable fit score.
2. **Dissect**: read a tender pack and pull out every requirement into a **compliance matrix**
   (pass/fail items, scored award criteria with weights, eligibility thresholds, submission
   rules), each linked to the exact page and quote.
3. **Decide**: compare the requirements with your profile and make a **bid / no-bid** call with
   reasons (hard fails first), plus the evidence gaps to close and a response outline.
4. **Know the market**: who wins what, from which buyers, at what values. Award winners are
   matched to the Companies Registration Office (CRO) register using
   [Tributary](https://github.com/adityaxpique/Tributary), the companion record-matching library.

> **Disclaimer.** Bidwise is decision support, not advice. It reads documents automatically and
> can miss or misread requirements. Verify everything against the official tender documents and
> the buyer's clarifications before you bid. Nothing here is legal or procurement advice.

---

## Quickstart (offline, about 5 minutes)

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/). No API key and no network after install.

```bash
git clone https://github.com/adityaxpique/BidWise.git
cd BidWise
uv sync
uv run bidwise demo offline        # or: make demo-offline
```

The demo loads the committed open-data fixtures, generates two synthetic tender packs and writes:

| File | What it shows |
|---|---|
| `reports/discover.html` | Open notices ranked for the example company, with a per-component fit breakdown |
| `reports/synth-003/report.html` | A **no bid** call: hard fails, gaps, award-criteria chart, every requirement with its quote in context |
| `reports/synth-020/report.html` | A **bid** call for a tender the example company qualifies for |
| `reports/synth-*/compliance_matrix.xlsx` | The compliance matrix (filters, frozen header, colour by status) |
| `reports/synth-*/outline.md` | Response outline sized by award-criterion weight, with `[EVIDENCE NEEDED: …]` placeholders |
| `reports/market.html` | Top buyers and winners (resolved to CRO companies), values, incumbency |
| `reports/evaluation/synthetic.json` | Extraction precision/recall against the synthetic answer keys |

The example company (`examples/company_profile.yaml`) is a fictional Irish IT services SME. Copy it
with `uv run bidwise init` and edit it for your own firm.

## Quickstart (live open data)

```bash
uv run bidwise demo live           # or: make demo-live
```

This downloads the current eTenders CSV (~36 MB), the CRO register (~48 MB zipped) and filing
metadata, 200 recent Irish TED notices and 100 UK Find a Tender releases, then writes
`reports/live/discover.html` and `reports/live/market.html`. All requests are throttled to at most
one per second per host, sent with a descriptive User-Agent, retried with backoff and cached under
`data/cache/`.

To analyse a real Irish tender, download its documents from eTenders yourself (it needs a login),
put them in `data/manual/<tender-id>/` and run:

```bash
uv run bidwise analyse data/manual/<tender-id> --profile company_profile.yaml
```

Optional LLM mode (Claude): `uv sync --extra llm`, set `ANTHROPIC_API_KEY`, then add `--mode llm`.

### Commands

```
bidwise init                                  # scaffold bidwise.yaml + company_profile.yaml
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
bidwise demo offline | live | llm
```

---

## Data sources

Schemas were discovered at runtime and are recorded, with the retrieval date, in
[docs/data-sources.md](docs/data-sources.md). Only small samples are committed (`fixtures/`, see
[fixtures/ATTRIBUTION.md](fixtures/ATTRIBUTION.md)); tender documents are never committed.

| Source | What | Licence | Used for |
|---|---|---|---|
| [eTenders open data](https://data.gov.ie/dataset/contract-notices-published-on-etenders) (Office of Government Procurement) | CSV of Irish notices, awards and suppliers, updated quarterly | CC BY 4.0 | Notices, award winners, buyer history |
| [CRO Open Data Portal](https://opendata.cro.ie/) | Company register and financial-statement filings | CC BY 4.0 | Matching winners to registered companies |
| [TED](https://ted.europa.eu/) (Tenders Electronic Daily) | EU notices in eForms XML, via the anonymous Search API | Open data, © European Union | Structured fields incl. award and selection criteria (the extraction answer key) |
| [UK Find a Tender](https://www.find-tender.service.gov.uk/) | OCDS release packages | Open Government Licence v3.0 | UK notices; attachment discovery |
| `data/manual/<tender-id>/` | Tender packs you download yourself | Yours | Real document analysis |

Things the data turned out to be (details in the docs):

- The eTenders CSV is cp1252-encoded, its download URL changes between releases (Bidwise reads it
  from the data.gov.ie API), and framework suppliers share one `|`-separated cell with the
  framework total repeated. Bidwise splits them and gives multi-supplier awards no per-supplier
  value rather than inflating totals.
- CRO "financial statements" files list filings only (no turnover or employee numbers), so company
  size comes from the award notices where stated and is otherwise shown as n/a.
- Recent Irish TED contract notices rarely carry structured award criteria; award notices do.
- Of 700 Find a Tender OCDS releases checked, none carried a downloadable document URL. The
  document pipeline is therefore demonstrated on synthetic packs and the manual drop folder.

---

## How extraction works

"Never miss a requirement" drives the design. A missed pass/fail item loses a bid outright, so
the pipeline is built to make misses visible rather than to look tidy.

```
PDF/DOCX ─▶ parse (pages, headings, paragraphs, table rows, char offsets)
         ─▶ extract (rules | LLM) ─▶ anchor & verify quotes ─▶ merge duplicates
         ─▶ coverage sweep ─▶ requirements + "possibly missed" list
```

1. **Parse.** PDFs (pypdf, with pdfplumber for tables) and DOCX (python-docx, with page breaks)
   become pages of text plus blocks. Every block keeps its character offsets in its page. Headings
   are detected from numbering (`3.2.1`), Word styles and ALL CAPS. Table rows keep their headers,
   so a scoring row reads `Award Criterion: Price; Weighting: 35%`. Running headers and footers are
   dropped.
2. **Extract.** *Rules mode* (the default) segments sentences and looks for obligation language
   (must, shall, required, mandatory, will be excluded, not less than, prerequisite, …), then
   classifies kind and category with keyword rules and parses thresholds: turnover amounts and
   years, insurance type and cover, ISO certifications, reference counts and windows, page limits,
   deadlines. Award-criteria tables are found by a weights column that sums to about 100%.
   *LLM mode* sends section-aware chunks to Claude (`claude-sonnet-5-5` by default) with a JSON
   schema, asking for an exact supporting quote and structured thresholds.
3. **Anchor.** Every quote must be found verbatim in the parsed page text (only whitespace and
   typographic quotes are normalised), and the match is mapped back to exact offsets. **No
   anchor, no requirement:** unverifiable quotes, including LLM paraphrases or hallucinations, are
   dropped and counted.
4. **Merge.** Near-identical requirements from different chunks or documents (same kind, similar
   text or the same structured threshold) are merged, keeping all their anchors.
5. **Coverage sweep.** Every sentence with obligation language that no anchored requirement
   overlaps is listed as *possibly missed*, and the report shows the coverage percentage.
   Sentences that bind the buyer ("The evaluation committee shall …") are listed separately and
   left out of the percentage. In LLM mode a second, cheaper pass (`claude-haiku-5-5`) checks each
   flagged sentence.

The sweep has a blind spot, and the evaluation below measures it: a requirement written without
any obligation word ("Firms lacking ISO 27001 certification will not progress") is invisible to
both the rules and the sweep. That's the case for LLM mode on real documents.

Everything runs without an API key. The LLM layer has a deterministic `FakeLLM` (backed by the
rules) and a SQLite response cache, so the LLM code path is tested offline and repeat runs cost
nothing.

## Bid / no-bid, and the no-invented-facts guarantee

**Gap analysis** checks each requirement against `company_profile.yaml`:

- Structured thresholds are compared in code: turnover ≥ X in each of the last N years,
  insurance cover by type ≥ Y, certification held, ≥ K referenceable contracts in the last M
  years, tax clearance.
- Everything else defaults to `needs_evidence` or `unknown`. A requirement is **never `met`
  without a profile field to point at**, and the matrix cites that field (e.g.
  `insurance.public_liability`).

**The call:**

- Any unmet pass/fail requirement means **no bid**, unless every such gap is fixable before the
  deadline (insurance about 14 days, paperwork 10, staffing 30, certification 150; turnover and
  references never), which gives **bid with conditions**.
- Otherwise **bid** if the fit score reaches the threshold (55 by default, set in `bidwise.yaml`).
- The report always lists gaps to close and the riskiest unknowns.

**The outline** (`outline.md`) has one section per award criterion, sized in proportion to its
weight within the page limit (price goes to the pricing schedule). It lists the requirement IDs
each section must address and suggests evidence copied from the profile: past contracts and
certifications. Anything missing appears as `[EVIDENCE NEEDED: …]`. A test generates outlines for
several packs and fails on any number or first-person claim that doesn't appear in the profile or
the tender; a second test proves the scanner catches an invented "47 similar projects".

## Market intelligence and supplier → CRO matching

`bidwise market` shows top buyers, top winners, award value distribution, incumbency (how
concentrated each buyer's awards are, and repeat winners), the SME share of awards and the
unresolved-supplier rate.

Winners are matched to the CRO register through `bidwise.matching`, an adapter over Tributary's
public API (`match_to_reference`, `MatchConfig`, `FieldRule`, `normalise.org_name`). If Tributary
can't be installed, a same-interface fallback (rapidfuzz) takes over; a test runs both. The
matcher:

- normalises legal forms (Ltd/Limited/DAC/CLG/Teoranta/PLC…), `t/a` trading names, fadas and `&`;
- splits consortium and joint-venture names into members only when there's a consortium/JV signal
  ("Smith & Jones Ltd" stays one company);
- uses the CRO number directly when a TED award notice gives it as the winner's company ID;
- scores names with Tributary's `org_name` comparator (match ≥ 0.92, possible ≥ 0.80) and prefers
  active companies on ties.

**An honest note on accuracy:** there is no answer key for these matches, and Bidwise doesn't
invent one. `bidwise market` writes a stratified sample of 200 candidate pairs to
`labels/matches_todo.jsonl`; `bidwise label matches` walks through them (supplier next to its top
three CRO candidates). Until those labels exist, `bidwise evaluate matching` reports
"no labels yet" plus the unresolved rate.

---

## Evaluation

Methodology, then the current numbers. Run them yourself with `bidwise evaluate …`.

1. **Synthetic packs.** `bidwise synth tender --seed N` generates a four-document Irish-style pack
   (Instructions to Tenderers, Specification, Award Criteria table, Declarations) as PDF and DOCX
   with a known answer key: buried pass/fail items, an award-criteria table, insurance and turnover
   thresholds, a page limit, and buyer-side sentences that should *not* be extracted. Buyers are
   fictional and every page says "SYNTHETIC TEST DOCUMENT". Phrasing comes from three pools:
   `standard`; `hard_a`, which was used while improving the rules; and `hard_b`, which was written
   beforehand and never tuned on. Pass/fail recall is reported on its own because it matters most.
2. **TED answer key.** For TED notices whose documents you have (`data/manual/<publication-number>/`),
   extracted award criteria are compared with the buyer's eForms criteria: criteria recall and
   weight-match accuracy.
3. **Hand-labelled gold.** `bidwise label requirements <folder>` records gold labels in
   `labels/gold/`; `bidwise evaluate gold` reports precision and recall. The folder ships empty.
4. **Coverage proxy.** The share of obligation sentences covered by an anchored requirement, with
   the uncovered ones listed.
5. **Matching.** Precision and recall once labels exist; unresolved rate always.
6. **Rules vs LLM.** `bidwise evaluate synthetic --llm` runs both on the same packs and reports
   recall, precision and cost (calls and tokens).

**Current results, rules mode, 20 synthetic packs (607 key requirements):**

| Metric | Rules |
|---|---|
| Recall | 0.957 |
| Precision | 1.000 |
| **Pass/fail recall** | **0.933** |
| Buried-item recall | 0.900 |
| Kind accuracy (matched items) | 1.000 |
| Threshold accuracy (matched items) | 1.000 |
| Recall on `standard` phrasing (n=552) | 1.000 |
| Recall on `hard_a` phrasing, seen during tuning (n=31) | 0.935 |
| **Recall on `hard_b` phrasing, held out (n=24)** | **0.000** |
| Coverage proxy | 1.000 |

How to read this: the rules are near perfect on phrasing they were written for and score **zero**
on unseen phrasing that avoids obligation words, and the sweep can't see those sentences either.
Precision of 1.0 means the buyer-side distractors are handled, not that real documents will be
this clean. Synthetic numbers are an upper bound; real-document numbers need the gold labels.

- **TED answer key:** 95 of 200 recent Irish TED notices (live run) carry structured award
  criteria, but no matching documents are available yet, so criteria recall is not measured.
  `bidwise evaluate ted` lists the candidate publication numbers to download.
- **Rules vs LLM:** no API key was available when these numbers were produced, so only the
  FakeLLM path was run (identical to rules by construction). Run `make demo-llm` with a key to
  fill in the comparison, especially on `hard_b`.
- **Matching:** no labels yet. On the live data, 17,438 distinct supplier names resolved as
  8,357 match / 2,308 possible / 6,773 no match against 829,421 CRO companies (unresolved rate
  38.8%). Unresolved names include foreign suppliers, sole traders and trading names, which
  aren't in the register. A stratified sample of 200 pairs from that run is in
  `labels/matches_todo.jsonl`, waiting for labels.

## Project layout

```
src/bidwise/
  cli.py  models.py  http.py  config.py  analyse.py  demo.py
  ingest/      etenders, cro, ted (eForms), fts (OCDS), store (SQLite)
  profile/     company_profile.yaml schema and helpers
  discover/    BM25, explainable fit
  dissect/     parse, chunk, rules, extract, llm_extract, anchor, sweep, merge, pipeline
  decide/      gap, bidno, outline
  market/      resolve (Tributary), intel
  matching/    adapter + fallback
  evaluate/    vs_synthetic, vs_ted, vs_gold, coverage, matching_eval, label
  synth/       synthetic tender packs
  llm/         protocol, Anthropic client, FakeLLM, SQLite cache
  report/      HTML (Jinja2 + inline SVG), XLSX
```

Design decisions and trade-offs are logged in [DECISIONS.md](DECISIONS.md); progress and known
gaps are in [PROGRESS.md](PROGRESS.md). `make test` and `make lint` (or `uv run pytest`,
`uv run ruff check src tests`) run the checks; all tests pass with no key and no network.

## Companion projects

- **[Tributary](https://github.com/adityaxpique/Tributary)**: the record-matching engine used for
  supplier → CRO resolution (normalisers, blocking, scoring, explanations).
- **Pledge** and **Ragnostic** are sibling projects. A Pledge-style contract test (the outline
  never invents facts, run against LLM drafting) is on the roadmap below.

## Roadmap

- Fill in the rules vs LLM comparison with a real API key, especially on held-out phrasing.
- Label the 200 match pairs and a few real tender packs; tune matching thresholds and rules on them.
- Deadline and clarification-window alerts (iCal export).
- "What changed" diffs between tender versions and clarifications.
- Buyer profiles: typical criteria and weights per buyer over time (from TED award notices).
- A Pledge-style contract test against LLM-drafted outlines.
- A minimal local web UI.

## Licence and attribution

Code: no licence has been chosen yet (all rights reserved until one is added). Data: contains Irish public sector data licensed under
CC BY 4.0 (eTenders via data.gov.ie, CRO Open Data Portal), public sector information licensed
under the Open Government Licence v3.0 (Find a Tender), and TED data © European Union.
