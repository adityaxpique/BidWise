# Decisions

Each entry records a design decision, the alternatives, and the trade-offs accepted.

## D-001: Use only open-licensed data and public APIs
- Milestone: M0
- Context: Bidwise needs notices, awards and company data. Some portals (eTenders document
  downloads, paid aggregators) require logins or have restrictive terms.
- Options considered: scrape eTenders HTML behind login; buy a commercial tender feed; use only
  open data (eTenders CSV, CRO, TED, UK Find a Tender) plus a user-supplied drop folder.
- Decision: open data and public APIs only. Irish tender packs come from `data/manual/<id>/`,
  which the user fills after logging in themselves.
- Why (including trade-offs accepted): legal clarity (CC BY 4.0 / OGL) and reproducibility. We
  accept that real Irish tender documents are not fetched automatically.
- Revisit if: eTenders publishes an open documents API.

## D-002: Discover data schemas at runtime, document what we observed
- Milestone: M0 / M2
- Context: Open-data CSV column names drift between quarterly releases; eForms XML is deep and
  versioned.
- Options considered: hard-code the schema from documentation; discover columns at runtime and
  map them through a tolerant alias table.
- Decision: loaders resolve columns through alias lists (case/space-insensitive) and the observed
  schema is recorded with a retrieval date in `docs/data-sources.md`.
- Why: survives renamed columns without code changes; the docs show exactly what was seen. Cost:
  slightly more code than direct indexing.
- Revisit if: a source publishes a stable, versioned schema.

## D-003: TED eForms award/selection criteria are the extraction answer key
- Milestone: M0 / M3 / M10
- Context: There is no labelled corpus of tender requirements.
- Options considered: hand-label only; use TED eForms structured criteria (BT-539 type, BT-734
  name, BT-541 weight; selection criteria BT-747/BT-750) as an external answer key.
- Decision: parse eForms criteria into structured columns and compare document extraction against
  them where the documents are available.
- Why: a free, buyer-authored ground truth for award criteria and weights. Trade-off: it only
  covers award/selection criteria, not every pass/fail requirement in the pack.
- Revisit if: a hand-labelled gold set grows large enough to replace it.

## D-004: Synthetic tender packs with a known answer key drive tests and the offline demo
- Milestone: M0 / M5
- Context: We must not commit real tender PDFs, yet tests need documents with known requirements.
- Options considered: commit real packs (licence/size issues); use synthetic packs generated with
  reportlab/python-docx from templates with varied phrasing.
- Decision: `bidwise synth tender --seed N` generates PDF+DOCX packs and `answer_key.json`.
- Why: deterministic, redistributable, and lets us bury requirements deliberately. Trade-off: the
  synthetic language is narrower than real tenders, so synthetic recall overstates real recall;
  phrasing is varied per seed to limit overfitting and this is stated in the README.
- Revisit if: hand-labelled real-document gold is available.

## D-005: Every requirement must carry a verified quote anchor
- Milestone: M0 / M6
- Context: Bid teams need to trust that a requirement actually appears in the documents.
- Options considered: trust extractor output; verify that each quote is an exact substring of the
  parsed page text (after whitespace normalisation, mapped back to original offsets).
- Decision: no anchor, no requirement. Unverifiable quotes are dropped and counted.
- Why: eliminates hallucinated requirements from the LLM path and gives page-precise links.
  Trade-off: an LLM paraphrase that is *right* but not verbatim is lost (counted in metrics).
- Revisit if: drop counts are high on real documents; consider fuzzy anchoring with a review flag.

## D-006: A coverage sweep backs up extraction
- Milestone: M0 / M6
- Context: "Never miss a requirement" matters more than precision for pass/fail items.
- Options considered: trust the extractor; sweep every modal/obligation sentence and list the ones
  no anchored requirement overlaps.
- Decision: sweep runs after extraction; uncovered sentences are listed as `possible_missed` and a
  coverage % is reported.
- Why: cheap, extractor-agnostic safety net. Trade-off: the list includes noise the user must skim.
- Revisit if: the possible-missed list is routinely long and low-value.

## D-007: Rules-based extraction is the offline default and baseline; LLM is optional
- Milestone: M0 / M6 / M7
- Context: Everything must work without an API key; we also want to measure the LLM's value.
- Options considered: LLM only; rules only; rules default with an `--mode llm` switch.
- Decision: rules are the default and baseline; LLM mode uses the same anchoring/sweep/merge.
- Why: zero cost, deterministic tests, and a fair baseline for the rules vs LLM comparison.
- Revisit if: LLM recall is far higher and costs are acceptable.

## D-008: Threshold checks are deterministic
- Milestone: M0 / M8
- Context: Turnover, insurance, certifications and reference counts decide pass/fail.
- Options considered: LLM judgement; deterministic comparison of structured thresholds against
  profile fields.
- Decision: structured thresholds are compared in code; LLM/Fake judgement only for the rest, and
  they default to `needs_evidence`/`unknown`. Never `met` without a profile field to point at.
- Why: auditable, testable, and wrong answers here cost bids. Trade-off: unstructured requirements
  get conservative statuses.
- Revisit if: never for thresholds.

## D-009: Outlines never invent company facts
- Milestone: M0 / M8
- Context: Draft text that invents experience or certifications could disqualify a bid.
- Options considered: free LLM drafting; templated outlines that only cite profile fields, with
  `[EVIDENCE NEEDED: …]` placeholders.
- Decision: templated outlines; a test scans the outline for numbers and claims absent from the
  profile and tender.
- Why: safety over prose quality. Trade-off: outlines are skeletal.
- Revisit if: a contract test (Pledge-style) can verify LLM drafts.

## D-010: Tributary for record matching, with a same-interface fallback
- Milestone: M0 / M9
- Context: Award supplier names must be matched to the CRO register.
- Options considered: write matching inline; depend on Tributary (companion library); fallback to
  rapidfuzz if Tributary can't be installed.
- Decision: `uv add tributary @ git+https://github.com/<owner>/tributary` (worked). All calls go
  through `bidwise.matching`, which falls back to `bidwise.matching.fallback` with the same
  interface if the import fails.
- Why: reuse a tested engine; the adapter keeps the swap to one line.
- Revisit if: Tributary's public API changes incompatibly.

## D-011: Never commit tender documents or full datasets
- Milestone: M0
- Context: Tender packs may carry copyright/terms; full datasets are large.
- Decision: `data/` and `reports/` are gitignored; we commit scripts, notice IDs and small fixtures
  (with `fixtures/ATTRIBUTION.md`) only.
- Why: licence hygiene and repo size.
- Revisit if: never.

## D-012: No invented match labels
- Milestone: M0 / M9
- Context: There is no answer key for supplier → CRO matches.
- Options considered: synthesise labels; label them ourselves automatically; ship a labelling tool
  and a stratified sample, leave labelling to the owner.
- Decision: generate `labels/matches_todo.jsonl` (stratified sample of 200 pairs) and report
  "no labels yet" until labels exist; always report the unresolved rate.
- Why: honest metrics. Trade-off: no matching precision/recall at first.
- Revisit if: labels arrive.

## D-013: Resolve the eTenders CSV URL through CKAN at runtime
- Milestone: M2
- Context: The download URL in the brief (`.../c41c3a86/...`) had already changed to `.../edf2df28/...`.
- Options considered: hard-code the new URL; read the resource URL from the data.gov.ie CKAN API.
- Decision: `package_show` on data.gov.ie gives the current CSV URL; the last known URL is a fallback.
- Why: survives quarterly re-uploads. Cost: one extra (cached) request.
- Revisit if: data.gov.ie changes the dataset slug.

## D-014: Multi-supplier awards get no per-supplier value
- Milestone: M3
- Context: eTenders lists framework suppliers `|`-separated in one row (or one row per supplier),
  with `Sum of Awarded Value` being the framework total repeated on each.
- Options considered: repeat the total per supplier (inflates totals N-fold); divide equally
  (invents a split); store no value per supplier.
- Decision: split suppliers, keep the award rows, set `value=None` when a notice has more than one
  supplier. Same rule for TED tendering parties with several members.
- Why: totals and value distributions stay honest; frameworks still count for win counts and
  incumbency. Trade-off: framework spend is missing from value charts (stated in market report).
- Revisit if: per-supplier call-off values become available.

## D-015: No company size band from CRO open data
- Milestone: M2
- Context: The CRO "financial statements" CSVs contain filing metadata only (no turnover,
  balance sheet or employee numbers).
- Options considered: scrape the filed PDFs; infer size from company type; report size only where
  another source states it.
- Decision: store the years each company filed accounts (`accounts_filed`), use TED's
  `CompanySizeCode` and eTenders' SME counts where present, and show "n/a" otherwise.
- Why: open data only, no invented size bands.
- Revisit if: CRO publishes iXBRL figures as open data.

## D-016: FTS attachments are discovered generically; none observed in practice
- Milestone: M2 / M3
- Context: The brief expected some FTS OCDS records to link downloadable tender documents.
  700 releases (2023, 2025, 2026) contained zero document URLs; documents sit on buyer portals.
- Options considered: scrape buyer portals (often behind registration); keep generic discovery
  and rely on the manual drop folder plus synthetic packs.
- Decision: `attachment_urls()` scans tender/lot/award `documents[].url`; `fetch-docs` downloads
  only direct document links. The document pipeline is demonstrated on synthetic packs and the
  manual drop folder.
- Why: respects access controls. Trade-off: the TED answer-key evaluation on real documents
  depends on the owner dropping packs into `data/manual/`.
- Revisit if: FTS starts publishing document URLs (Procurement Act notices may).

## D-017: Synthetic packs use fictional buyers, a banner, and buyer-side distractors
- Milestone: M5
- Context: Synthetic documents must look realistic enough to test extraction, without imitating
  real organisations or being mistaken for real tenders.
- Options considered: reuse real buyer names; fictional buyers with a "synthetic" banner on
  every page.
- Decision: fictional buyers; every PDF page header and DOCX header says "SYNTHETIC TEST
  DOCUMENT". Each pack also contains sentences with modal verbs that bind the *buyer* ("The
  evaluation committee shall consist of...") which are deliberately absent from the answer key.
- Why: no impersonation risk; distractors keep the precision metric honest. Trade-off: buyer
  distractors are a narrow sample of real-world noise.
- Revisit if: hand-labelled real documents show other common false-positive patterns.

## D-018: Held-out phrasing pools keep the synthetic metric honest
- Milestone: M6
- Context: The same person wrote the synthetic generator and the rules. The first run scored
  recall 0.99 / precision 1.0: the rules had simply learned the templates.
- Options considered: report that number; add a pool of harder phrasings and never tune on it.
- Decision: each requirement template has three phrasing pools: `standard`, `hard_a` and
  `hard_b` (25% of picks are hard). After measuring pass/fail recall 0.88 with pool A, generic
  obligation cues were added to the rules ("prerequisite", "not permitted", "needs to",
  "is to be", "due by", "please confirm", amounts followed by "minimum"/"or more"). Pool B was
  written **before** that change and the rules were not tuned on it; words unique to pool B
  ("has to", "precondition", "may not", "close at") were deliberately left out of the rules.
  The answer key records the pool, and `evaluate synthetic` reports recall per pool.
- Why: shows how much the rules overfit and how they generalise. Result (20 packs): standard
  1.00, hard_a 0.94, **hard_b 0.00**; pass/fail recall 0.93 overall (meets the ≥ 0.9 bar only
  because 75% of phrasing is standard). The sweep can't catch hard_b either (no modal verb), which
  is the clearest argument for LLM mode on real documents.
- Revisit if: hand-labelled real documents become available; they replace this proxy.

## D-019: The coverage sweep excludes buyer-side obligations from the denominator
- Milestone: M6
- Context: Sentences like "The evaluation committee shall consist of..." contain modals but bind
  the buyer. Counting them would make coverage look worse for correctly skipping them.
- Decision: such sentences (buyer as grammatical subject of the modal) are listed separately as
  "buyer-side, skipped" and are not in the coverage denominator.
- Why: keeps coverage meaningful while staying transparent. Trade-off: a mis-classified tenderer
  requirement would hide in the buyer-side list, so the report still shows that list.
- Revisit if: the buyer-side heuristic misfires on real documents.

## D-020: LLM mode reuses anchoring, merge and sweep; FakeLLM is rules-backed
- Milestone: M7
- Context: The LLM path must be testable without a key, and its output must be held to the same
  "no anchor, no requirement" standard as rules.
- Options considered: separate LLM pipeline; LLM as just another extractor feeding the same
  anchor → merge → sweep steps.
- Decision: `extract_llm` returns `Candidate`s like the rules do. Structured outputs (JSON schema)
  with an exact-quote instruction; a second pass asks a cheaper model (`claude-haiku-5-5`) about
  each sentence the sweep flagged. The FakeLLM's default handlers wrap the rules so offline runs
  exercise every line of the LLM code path; a test injects a hallucinated quote and checks it is
  dropped.
- Why: one verification path for both modes; fair rules-vs-LLM comparison. Trade-off: the fake
  can't show the LLM's real recall advantage (e.g. on held-out phrasing), which needs `make demo-llm`.
- Revisit if: verbatim-quote drops are frequent with the real model (then try citations).

## D-021: Fixability of a failed pass/fail item depends on its category and the days left
- Milestone: M8
- Context: "Any unmet pass/fail → no_bid, or bid_with_conditions if fixable before the deadline."
- Options considered: treat every gap as fatal; let the user flag fixable ones; a category table.
- Decision: a small table of typical lead times: insurance 14 days, eligibility paperwork
  (e.g. tax clearance) 10, staffing 30, certification 150. Turnover, references and a missed
  deadline are never fixable. If every hard fail is fixable within the days left →
  `bid_with_conditions`; otherwise `no_bid`.
- Why: simple, explainable, conservative. Trade-off: the lead times are rules of thumb, shown in
  the rationale so the user can overrule them.
- Revisit if: users report different lead times (make them configurable in bidwise.yaml).

## D-022: Outline lines are typed so a test can prove no facts were invented
- Milestone: M8
- Context: The no-invented-facts guarantee needs a mechanical check.
- Decision: computed sizes appear only on `Allocation:` lines; tender text only on `> R0xx:` quote
  lines; everything else may contain only numbers found in the profile or tender text. The test
  strips `[EVIDENCE NEEDED: …]` placeholders and requirement IDs, then fails on any other number or
  on first-person claim phrases ("we have", "our team", ...). A second test proves the scanner
  catches an invented "47 similar projects".
- Why: turns the guarantee into a regression test. Trade-off: it can't judge paraphrased claims
  without numbers; the outline therefore never paraphrases company facts.
- Revisit if: LLM drafting is added (then run the same scanner as a contract test).

## D-023: Supplier matching uses Tributary's org_name comparator with weighted scoring
- Milestone: M9
- Context: One field (the organisation name) is all award data reliably offers; Fellegi-Sunter
  needs several fields to learn m/u probabilities.
- Options considered: Fellegi-Sunter on name only; weighted similarity on `org_name`; add address
  (eTenders has none).
- Decision: `method="weighted"`, upper 0.92 (match), lower 0.80 (possible); reference rows are
  pre-filtered to companies sharing a name token with some supplier; ties prefer an active
  ("Normal") company. TED winners' `CompanyID` is used directly when it is a CRO number. Names are
  cleaned of publication noise (`_17679`, "(Primary Account)") and split into members only when a
  consortium/JV signal is present.
- Why: explainable, fast on the full register. Trade-off: without labels the thresholds are
  untuned; precision and recall are unknown until the owner labels `labels/matches_todo.jsonl`.
  The fixture CRO sample was built to include likely matches, so fixture match rates overstate
  real ones.
- Revisit if: labels show many errors near the thresholds (then tune, or use method="lr").

## D-024: Demos are a CLI command; the Makefile only wraps it
- Milestone: M11
- Context: The brief asks for `make demo-offline/live/llm`, but `make` isn't installed on the
  Windows machine this was built on (nor on most Windows machines).
- Options considered: Makefile only; shell scripts; a `bidwise demo offline|live|llm` command.
- Decision: the steps live in `bidwise/demo.py` and run through the CLI in-process; the Makefile
  targets call `uv run bidwise demo …`. The offline demo pins "today" to 2026-11-30 so the fixture
  notices and synthetic deadlines stay open and the output is reproducible.
- Why: one cross-platform path a stranger can run in minutes; the e2e test runs the same steps with
  network access blocked. Trade-off: the pinned date must be bumped if fixtures are refreshed.
- Revisit if: fixtures are rebuilt from a newer download.
