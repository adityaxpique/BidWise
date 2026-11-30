# Data sources: observed schemas

Retrieved **2026-11-30** during M2 data discovery. Loaders resolve columns through alias lists
(see `src/bidwise/ingest/*.py`), so small renames don't break ingestion. The fixtures in `fixtures/`
were built from these downloads with `scripts/make_fixtures.py`.

## eTenders open data (Office of Government Procurement), CC BY 4.0

- Landing page: https://data.gov.ie/dataset/contract-notices-published-on-etenders
- Discovered through the CKAN API `https://data.gov.ie/api/3/action/package_show?id=contract-notices-published-on-etenders`.
  The download URL **changed** from the brief's (`.../c41c3a86/...`) to
  `https://assets.gov.ie/static/documents/edf2df28/Public_Procurement_Opendata_Dataset.csv`,
  so `bidwise ingest etenders` resolves the URL through CKAN at runtime.
- 35.8 MB, 89,734 rows x 31 columns, **cp1252 encoded** (the `€` in headers and fadas in names).
- Rows from three feeds (`Source`): `OpenData-Publications` (74,670), `OpenData-Contracts`
  (13,364), `OpenData-DPSTenders` (1,700). Publication years 2019–2026.

| Column | Fill | Notes |
|---|---|---|
| Tender ID | 0.96 | Not unique: Contracts rows repeat the ID once per supplier. Missing for ~4% (we hash source+title+date). |
| Parent Agreement ID | 0.05 | Framework parent |
| Contracting Authority | 1.00 | Buyer |
| Name of Client Contracting Authority | 0.11 | `|`-separated client bodies |
| Agreement Owner | 0.05 | |
| Tender/Contract Name | 1.00 | Title |
| Notice Published Date / Contract Created Date | 0.98 | `dd/mm/yyyy` |
| Directive | 0.37 | Classic / Utilities / ... |
| Competition Type | 1.00 | Bespoke / Mini-competition ... |
| Main Cpv Code, Main Cpv Code Description | 0.42 | 8-digit CPV |
| Additional CPV Codes on CFT | 0.89 | `;`-separated |
| Spend Category, Contract Type | 0.85 | Contract Type: Works / Services / Supplies |
| Threshold Level | 0.98 | OJEU / below |
| Procedure | 0.96 | |
| Tender Submission Deadline | 0.83 | `dd/mm/yyyy`, date only |
| Evaluation Type | 0.30 | MEAT / lowest price |
| Sum of Notice Estimated Value (€) | 0.37 | |
| Sum of Contract Duration (Months) | 0.52 | |
| Cancelled Date | 0.05 | |
| Award Published | 0.53 | `dd/mm/yyyy` |
| Sum of Awarded Value (€) | 0.36 | Total for the tender; **repeated** on every supplier of a framework |
| Sum of No of Bids Received, ... SMEs Bids Received | 0.76 | |
| Awarded Suppliers | 0.52 | Leading space; multiple suppliers `|`-separated (frameworks); `Colas JV`; `t/a` |
| Sum of No of Awarded SMEs | 0.53 | |
| TED Notice Link, TED CAN Link | 0.33 / 0.19 | Link to TED, contains the publication number |
| Platform | 1.00 | EUS Platform / ED Platform |

## CRO Open Data Portal, CC BY 4.0

- CKAN at https://opendata.cro.ie/ — packages `companies` and `financial-statements`.
- `companies.csv.zip` (47.7 MB zipped, 194.6 MB CSV, UTF-8). Columns:
  `company_num, company_name, company_status_code, company_status, company_type_code, company_type,
  company_reg_date, last_ar_date, company_address_1..4, comp_dissolved_date, nard,
  last_accounts_date, company_status_date, nace_v2_code, eircode, company_name_eff_date,
  company_type_eff_date, princ_object_code`.
  Statuses include Normal, Dissolved, Strike Off Listed, Liquidation, ...
- Financial statements (2022/2023/2024 CSVs, also in the CKAN datastore): **filing metadata
  only** — `file_name, company_num, company_name, submission_num, submission_rec_date,
  submission_eff_date, submissions_accounts_to_date`. There are **no turnover, balance sheet or
  employee figures**, so a size band can't be derived from CRO open data. We record the latest
  accounts date per company instead (see DECISIONS D-015).

## TED (Tenders Electronic Daily), open data

- Search API: `POST https://api.ted.europa.eu/v3/notices/search` with JSON
  `{"query": "buyer-country=IRL AND publication-date>=20250101 AND notice-type=cn-standard", "fields": [...], "limit": N, "page": P}`.
  Responses list `publication-number` plus `links.xml.MUL`.
- XML: `https://ted.europa.eu/en/notice/{publication-number}/xml` — eForms UBL
  (`ContractNotice` / `ContractAwardNotice`, SDK 1.13 seen).
- Fields we parse (XPath, namespaces cbc/cac/efac/efbc):
  - title `cac:ProcurementProject/cbc:Name`, description `.../cbc:Description`
  - buyer `cac:ContractingParty` → org id → `efac:Organization/.../cac:PartyName/cbc:Name`
  - CPV `cac:MainCommodityClassification/cbc:ItemClassificationCode` (+ Additional)
  - value `cbc:EstimatedOverallContractAmount/@currencyID`
  - deadline `cac:TenderSubmissionDeadlinePeriod/cbc:EndDate` + `cbc:EndTime`
  - **award criteria** (`cac:AwardingTerms/cac:AwardingCriterion/cac:SubordinateAwardingCriterion`):
    type `cbc:AwardingCriterionTypeCode` (quality/price/cost), name `cbc:Name`, description
    `cbc:Description`, weight `efac:AwardCriterionParameter[efbc:ParameterCode/@listName='number-weight']/efbc:ParameterNumeric`.
    **Observed:** Irish buyers often put the weight only in text (`"Price at 40%"`), so we fall back
    to a `%` regex on name/description/`cbc:CalculationExpression`.
  - **selection criteria** `efac:SelectionCriteria`: `cbc:TendererRequirementTypeCode`
    (`slc-abil-staff-qual`, `sui-act`, `ef-stand`, ...) + `cbc:Description`
  - results (CAN) `efac:NoticeResult`: `efac:LotTender` amounts, `efac:TenderingParty` →
    `efac:Tenderer` org → winner name, `efbc:CompanySizeCode`, `cac:PartyLegalEntity/cbc:CompanyID`
    (for Irish winners this is often the CRO number, e.g. Sisk `241278`).
  - documents: `cac:CallForTendersDocumentReference/cac:Attachment/cac:ExternalReference/cbc:URI`
    — for Irish notices this points at the eTenders portal (login), so we record but don't fetch.
- Observation: of 30 recent Irish CNs checked, **none** carried structured award criteria (they
  say "in the procurement documents"); criteria appear mostly in CANs. This limits the TED answer
  key for Irish documents (see PROGRESS).

## UK Find a Tender (OCDS), Open Government Licence v3.0

- `GET https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages?limit=100&stages=tender`
  with cursor pagination in `links.next`; `updatedFrom` / `updatedTo` filters.
- Release keys: `ocid, id, date, tag, description, initiationType, tender, parties, buyer, links,
  language`. Tender keys include `title, description, status, classification, value, lots,
  items, documents, selectionCriteria, tenderPeriod, submissionTerms, procurementMethod`.
- `tender.documents` entries observed carry `documentType` (`economicSelectionCriteria`,
  `technicalSelectionCriteria`) and **no `url`**. Scanning 700 releases (Nov 2026, Mar 2023,
  Jun 2025) found **zero downloadable attachments**; documents live on buyer portals
  (`submissionMethodDetails`, `communication.atypicalToolUrl`). `bidwise fetch-docs` therefore
  downloads only when a release lists a direct document URL.
