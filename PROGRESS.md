# Progress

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

## Notes

- Tributary installed from `git+https://github.com/adityaxpique/tributary` (not using the fallback).
- The repo had no commits; the branch was renamed `master` -> `main` before the first commit.

## Blocked

(none)
