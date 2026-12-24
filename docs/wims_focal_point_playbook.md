# WIMS end-user focal point: playbook

How I would run the end-user side of a Well Integrity Management System (WIMS) implementation and its
day-to-day maintenance. Each section points to the part of this repository that shows the work in practice. The examples
come from the [simulated field](simulated_field.md), because it has every table that an operating company has. The plan in
time is on the site: [the first 90 days](https://which-well-first.vercel.app/first-90-days.html).

## 1. The role in one paragraph

The focal point sits between the well integrity (WI) engineers who own the rules, the field and operations
teams who produce the data, the vendor or IT team who own the software, and management who read the reports.
The job is to make sure the WIMS holds complete, correct and timely data, that its rules match the company
standard, that users can do their work in it, and that every change to data or rules is controlled and traceable.

## 2. Implementation

| Phase | What the focal point delivers | Evidence in this repository |
|---|---|---|
| Discovery | Inventory of data sources (SCADA historian, logbooks, test sheets, CMMS), owners, formats and volumes; list of reports the WI team needs | Source extracts in `data/raw`, owners in the DQ rule catalogue |
| Data model | Relational model reviewed with WI engineering: wells, strings, annuli, barrier elements, tests, bleeds, anomalies, work orders; keys, constraints and audit | `sql/` (SQL Server, SQLite, MS Access), `docs/erd.md`, `docs/data_dictionary.md` |
| Rule book | Thresholds and categories written as configuration, signed off by the WI engineer, not buried in code | `config/wims_rules.yaml` |
| Master data | Wells, casing programmes with ratings, annuli, barrier element register; MAWOP calculated and reviewed | `rules.calculate_mawop`, `wims.usp_CalculateMAWOP` |
| Migration | Legacy records standardised with explicit mapping rules; every row loaded or rejected with a reason; per-well reconciliation of counts and sums | `src/wims/migration.py`, `reports/migration/` |
| Testing (UAT) | Scripted user acceptance tests with expected results (section 3); defects logged and retested | `tests/`, `reports/sqlserver_parity.md` |
| Go-live and hypercare | Cut-over checklist, first-month daily DQ review, quick fixes to forms and reports | DQ scorecard, dashboard |

### Migration rules used for the legacy onshore logbook

* Well names standardised (`CHL 7`, `chl-007`, `CHL-07` become `CHL-007`); unknown wells rejected.
* Annulus labels standardised (`a`, `A-Ann`, `Annulus A` become `A`); annuli not configured for the well rejected.
* Dates read day-first (agreed with the field supervisors); unparseable dates rejected.
* Pressures accepted as numbers with an optional `psi` suffix; text such as `N/A` or `gauge broken` rejected.
* Suspected unit errors and duplicates are **loaded as received** and flagged by DQ04 and DQ05, so the owner corrects
  the source and the correction is visible. A migration should not silently fix data.
* Sign-off condition: received = loaded + rejected for every well, and the rejects file reviewed by the data owner.

## 3. User acceptance test script (extract)

| ID | Scenario | Steps | Expected result |
|---|---|---|---|
| UAT-01 | MAWOP for a new well | Enter a casing programme; run MAWOP calculation | MAWOP equals the hand calculation; governing limit named |
| UAT-02 | Thermal annulus | Enter a 24-h test: bled to 3 psi, 8 psi build-up, liquid returns | Diagnosis THERMAL; no anomaly raised |
| UAT-03 | SCP annulus | Enter a 24-h test: bled to 3 psi, 120 psi build-up, gas returns | Diagnosis SCP; SCP anomaly raised on the right envelope |
| UAT-04 | Failed SCSSV | Enter a test with leak 30 scf/min on a gas well | Result FAIL; HIGH anomaly; well turns orange |
| UAT-05 | Two envelopes | Open a primary and a secondary breach on one well | Well turns red with rule RED_DUAL_ENVELOPE |
| UAT-06 | Overdue test | Move the as-of date past a due date | Element overdue; well yellow unless a higher rule applies |
| UAT-07 | Correction trail | Change a test result from PASS to FAIL | Audit log shows old and new values, user and time |
| UAT-08 | Bad reading | Load a reading of -15 psi | DQ02 exception; reading excluded from the latest-pressure view |
| UAT-09 | Unit error | Enter 345 psi where neighbours read 50 psi | DQ04 exception for the field operations owner |
| UAT-10 | Report parity | Run the category procedure for a past month | Same category for every well as the approved report of that month |

UAT-01 to UAT-05 and UAT-10 are automated in `tests/test_rules.py`; UAT-07 and UAT-08 in `tests/test_schema.py`
and `tests/test_quality.py`.

## 4. Ongoing maintenance

**Data quality.** Seventeen rules run on every load (`src/wims/quality.py`). Each rule has a dimension, a severity,
an owner and a flag that says whether flagged rows are excluded from the analytics views. Rows are never deleted;
the owner corrects the source and the next load clears the exception. Suggested service levels: HIGH within
5 working days, MEDIUM within 20, LOW at the next monthly review.

**Change control.** Any change to the rule book, a test interval, an acceptance criterion or a category rule goes
through a change request: requester, reason, WI engineer approval, test evidence (re-run `pytest` and the SQL
Server parity check), effective date. Because the history is recomputed from the same rules, the release note
must state whether past months are restated.

**Access.** Field users enter readings, bleeds and tests; WI engineers approve diagnoses, close anomalies and own
the rule book; the focal point administers master data and reference tables; management has read-only reports.

**Monthly cycle.** Day 1: load and DQ run; day 2-3: owners clear HIGH exceptions; day 4: category snapshot and
priority list; day 5: integrity review meeting with the report (`reports/well_integrity_report_*.md`) and the
dashboard.

**KPIs the focal point reports.** DQ pass rate by dimension, open exceptions by owner and age, test compliance by
facility class, overdue elements, open anomalies by type and age, median time to restore a barrier, wells per
category and per risk band.

## 5. RACI

| Activity | WI engineer | Focal point | Field / operations | IT / vendor | Management |
|---|---|---|---|---|---|
| Rule book and categories | A | R | C | I | I |
| Master data and MAWOP | A | R | C | I | - |
| Daily readings and bleed log | I | C | R/A | - | - |
| Barrier tests and diagnoses | A | C | R | - | I |
| Data-quality review | C | R/A | R | C | I |
| Schema and software changes | C | R | I | A | I |
| Monthly report and priority list | A | R | C | - | I |

R = responsible, A = accountable, C = consulted, I = informed.
