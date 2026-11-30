# Progress

## Morning summary (2026-11-30)

**Status: M0–M11 done, plus two stretch items (iCal deadline export, tender-version diff).
94 tests pass in ~15 s with no API key and no network; ruff is clean. Every milestone was
committed and pushed to `origin/main`.**

### What works
- **Ingest** from all four sources, idempotent upserts into SQLite: eTenders CSV (URL found via the
  data.gov.ie API, cp1252, `|`-separated framework suppliers), the CRO register (829,421 companies,
  loaded in chunks) plus filing metadata, TED Search API + eForms XML (award/selection criteria,
  award results with winner CRO numbers), UK Find a Tender OCDS (attachment discovery).
- **Discover**: six-component explainable fit (CPV, BM25 keywords, value, region, deadline, buyer
  familiarity), Rich table + `discover.html`. On live data the top hit for the example IT SME is an
  IT software development tender.
- **Dissect**: PDF/DOCX parsing with page offsets, headings and table rows; rules extraction with
  structured thresholds; verbatim quote anchoring (unverifiable quotes dropped and counted); merge;
  coverage sweep with a separate buyer-side list; LLM mode (structured outputs + second pass) behind
  the same anchoring.
- **Decide**: deterministic threshold checks, bid / no-bid / bid-with-conditions, an outline sized
  by weight with `[EVIDENCE NEEDED: …]` (and a fact-scanner test), XLSX compliance matrix, iCal
  deadlines, HTML bid-pack report.
- **Market**: supplier → CRO matching through Tributary (installed from GitHub; fallback tested),
  `market.html`, labelling TUIs, evaluation commands.

### What doesn't (or isn't verified)
- **LLM mode with a real model is untested**: no `ANTHROPIC_API_KEY` was available. The code path
  runs end to end with the FakeLLM, and the SDK (anthropic 2.14) accepts the `output_config`
  structured-output parameter, but the real model's quote fidelity and recall are unmeasured.
- **Rules recall on unseen phrasing is 0.0** (held-out pool `hard_b`, D-018). Rules only catch
  sentences with obligation words, and so does the sweep.
- **No real tender documents were analysed**: FTS exposed no downloadable attachments
  (700 releases checked) and eTenders documents need a login. Real-document quality is unmeasured
  until the owner drops packs into `data/manual/`.
- Matching precision/recall are unknown until the labels below exist. Company size bands are
  mostly "n/a" because CRO open data has no size figures (D-015).
- No licence file: the owner should choose one.

### Data sources reachable overnight
All four: data.gov.ie / assets.gov.ie (eTenders), opendata.cro.ie, api.ted.europa.eu +
ted.europa.eu, find-tender.service.gov.uk. Schemas and surprises are in `docs/data-sources.md`.

### How to run the demos
```bash
uv sync
uv run bidwise demo offline   # ~5 s: fixtures + synthetic packs -> reports/ (make demo-offline)
uv run bidwise demo live      # ~150 MB of downloads, loads ~830k companies (make demo-live)
                              # took 5.5 min here with eTenders/CRO files already downloaded
uv sync --extra llm && ANTHROPIC_API_KEY=... uv run bidwise demo llm   # (make demo-llm)
```
`make` isn't installed on this machine, so the demos are a CLI command and the Makefile wraps it
(D-024).

### Extraction metrics (rules, 20 synthetic packs, 607 key requirements)
| Metric | Value |
|---|---|
| Recall / precision | 0.957 / 1.000 |
| **Pass/fail recall** | **0.933** (target ≥ 0.9) |
| Buried-item recall | 0.900 |
| Kind accuracy / threshold accuracy (matched) | 1.000 / 1.000 |
| Recall by phrasing: standard / hard_a (seen) / **hard_b (held out)** | 1.000 / 0.935 / **0.000** |
| Coverage proxy | 1.000 |

Live market run (CPV 72, since 2022): 5,127 awards, 1,941 suppliers. All 17,438 supplier names:
8,357 match / 2,308 possible / 6,773 no match (38.8% unresolved).

### Labelling tasks waiting for the owner
1. **Match pairs**: `uv run bidwise label matches` walks the 200 stratified pairs in
   `labels/matches_todo.jsonl` (built from the live run: 40 each of id / high / possible /
   near-miss / low). Then `uv run bidwise evaluate matching --db data/live.sqlite`.
2. **Gold requirements**: download 2–3 real Irish tender packs from eTenders into
   `data/manual/<tender-id>/`, then `uv run bidwise label requirements data/manual/<tender-id>`
   and `uv run bidwise evaluate gold`. `labels/gold/` is empty.
3. **TED answer key**: 95 live TED notices have structured award criteria. Download the documents
   for a few (`uv run bidwise evaluate ted --db data/live.sqlite` lists publication numbers) into
   `data/manual/<publication-number>/`, then re-run `evaluate ted`.

### Top 3 next steps
1. Run `bidwise evaluate synthetic --packs 20 --llm` with a key to get the real rules-vs-LLM
   comparison, especially on held-out phrasing, and check how often LLM quotes fail anchoring.
2. Do the three labelling tasks above, then tune matching thresholds and extraction rules on the
   real labels (not on synthetic data).
3. Make the LLM second pass smarter: the sweep can't see obligation-free sentences, so add an
   LLM sweep over all sentences in sections such as "Selection Criteria" and "Qualification",
   gated by cost.

## Milestones

- [x] M0 Scaffold: uv, ruff, pytest, Typer, Makefile, README stub, DECISIONS, PROGRESS, .gitignore
- [x] M1 Models, throttled cached HTTP client, LLM layer (Fake + Anthropic + SQLite cache), SQLite store
- [x] M2 Data discovery: real samples fetched from all four sources, schemas in docs/data-sources.md, fixtures + ATTRIBUTION
- [x] M3 Ingest: eTenders (CKAN URL discovery, cp1252, multi-supplier split), CRO (chunked), TED (search + eForms criteria + results), FTS (OCDS + attachment discovery)
- [x] M4 Company profile (YAML + CRO enrichment) and discover with six-component explainable fit; Rich table + reports/discover.html
- [x] M5 Synthetic tender packs (4 docs, PDF+DOCX mix, varied phrasing, buried items, distractors, award table) with answer_key.json; byte-deterministic per seed
- [x] M6 Parse (PDF+DOCX, offsets, headings, tables) + rules extraction + anchoring + sweep + merge. Synthetic (20 packs): pass/fail recall 0.93, precision 1.00; held-out phrasing recall 0.00 (see D-018)
- [x] M7 LLM extraction mode: section-aware chunks, structured-output schema, second pass on sweep misses; FakeLLM (rules-backed) offline, Anthropic (claude-sonnet-5-5 / claude-haiku-5-5) when keyed. No API key was available overnight, so the live Anthropic path is untested beyond SDK signature checks.
- [x] M8 Decide: deterministic gap analysis (turnover over N years, insurance by type, certifications, references in window, tax), bid/no-bid with fixability windows, weight-proportional outline with [EVIDENCE NEEDED] and a fact-scanner test, XLSX matrix, `bidwise analyse` + `bidwise report`
- [x] M9 Matching adapter (Tributary from GitHub; same-interface fallback tested), supplier→CRO resolution (consortium split, CRO-number shortcut, noise cleanup), market intel + market.html, labelling TUIs, 200-pair stratified queue in labels/matches_todo.jsonl
- [x] M10 Evaluation suite: `bidwise evaluate synthetic` (by kind, category, phrasing pool; rules vs LLM with cost), `ted` (eForms criteria recall + weight accuracy; needs documents in data/manual/<publication-number>/), `gold`, `matching` (no labels yet), coverage proxy
- [x] M11 Reports (discover, bid pack, market; inline SVG, no JS/CDN), README, `bidwise demo offline|live|llm` (cross-platform; Makefile wraps it), end-to-end offline test with network blocked
- [x] Stretch: iCal export of tender/clarification deadlines with reminders (`deadlines.ics` in every bid pack)
- [x] Stretch: `bidwise diff <old> <new>`, the requirements added/removed/changed between tender versions

## Notes

- Tributary installed from `git+https://github.com/adityaxpique/tributary` (not using the fallback).
- The repo had no commits; the branch was renamed `master` -> `main` before the first commit.
- Network was available; live data was used for data discovery and `demo live`. Tests use
  fixtures and synthetic documents only.

## Blocked

(none; workarounds for missing document sources and the missing API key are described above)
