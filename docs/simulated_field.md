# The simulated field

I found no operator that publishes its valve tests, barriers and work orders. This field has all of them: 160 onshore and offshore
wells over two years, in a full Well Integrity Management System (WIMS) of 20 tables. The truth behind every reading is
known, so methods can be graded. The rule that tells heat from a leak on the
[real wells](https://which-well-first.vercel.app/pressure.html) was graded here.

**Open the dashboard: [which-well-first.vercel.app/simulator](https://which-well-first.vercel.app/simulator/)**

![Dashboard preview](../reports/figures/dashboard_preview.png)

**Notebooks:** [fleet analytics](../notebooks/01_well_integrity_analytics.ipynb)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/barata90/which-well-first/blob/main/notebooks/01_well_integrity_analytics.ipynb)
and [one-well investigation](../notebooks/02_well_integrity_investigation.ipynb)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/barata90/which-well-first/blob/main/notebooks/02_well_integrity_investigation.ipynb).
**Monthly report:** [reports/well_integrity_report_2025_12.md](../reports/well_integrity_report_2025_12.md).

> All fields, wells, vendors and numbers on this page are fictional. The engineering rules follow the structure of public
> guidance (API RP 90-1, API RP 14B, ISO 16530-1) in simplified form and are not an operator standard.

## Results on the synthetic asset (as of 31 Dec 2025)

* **Status:** of 160 wells (100 offshore, 60 onshore, 420 annuli),
  88 are green, 47 yellow, 24 orange and 1 red;
  16 score very high or high on the risk matrix.
* **Sustained casing pressure:** 21 open SCP anomalies. Against the simulation truth the
  24-h test reached precision / recall of 91% / 83%, the build-up model on routine
  readings 100% / 89%, and the two together 92% /
  94%. The model also recovers each annulus's source pressure and time constant.
* **Barrier tests:** 85.6% of scheduled tests done by the due date: manned platform
  94.9%, unmanned platform 79.7%.
  43 elements overdue today.
* **Reliability (time ratios, below 1 = shorter life):** Vendor B against Vendor A 0.51 (95% CI 0.35-0.75), about
  49% shorter life; H2S service 0.65 (95% CI 0.46-0.91); offshore against onshore
  1.06 (95% CI 0.73-1.54) once vendor mix and sour service are accounted for.
* **Data quality:** 99.92% of checked records pass; 1,285 records in the
  exception register; 1,176 of 1,176 injected defects caught.
  Legacy logbook: 5,892 rows received, 5,854 loaded, 38 rejected
  with a reason; every well reconciles.

| Well | Field | Category | Risk (L x C) | Main driver | Next action |
|---|---|---|---|---|---|
| ALP-002 | ALPHA | Orange | 4 x 4 = 16 | Primary envelope breached: A-annulus SCP | Review the SCP management plan; schedule remediation or approve continued operation (MOC) |
| ALP-037 | ALPHA | Orange | 4 x 4 = 16 | Primary envelope breached: A-annulus SCP | Review the SCP management plan; schedule remediation or approve continued operation (MOC) |
| ALP-048 | ALPHA | Orange | 4 x 4 = 16 | Primary envelope breached: A-annulus SCP | Review the SCP management plan; schedule remediation or approve continued operation (MOC) |
| ALP-030 | ALPHA | Orange | 4 x 4 = 16 | Primary envelope breached: A-annulus SCP | Review the SCP management plan; schedule remediation or approve continued operation (MOC) |
| BRV-047 | BRAVO | Red | 5 x 3 = 15 | Breach in both barrier envelopes | Secure the well (shut-in), restore one envelope before restart |

<p float="left">
  <img src="../reports/figures/fig01_status_by_field.png" width="49%" />
  <img src="../reports/figures/fig09_risk_matrix.png" width="40%" />
</p>
<p float="left">
  <img src="../reports/figures/fig03_scp_vs_thermal.png" width="49%" />
  <img src="../reports/figures/fig07_reliability_time_ratios.png" width="49%" />
</p>

## How it works

```mermaid
flowchart LR
  subgraph Sources
    S1[SCADA historian<br/>annulus pressure, THP, temperature]
    S2[Legacy onshore logbook<br/>spreadsheet]
    S3[WIMS entry forms<br/>tests, bleeds, anomalies]
    S4[CMMS<br/>work orders]
  end
  S2 --> MIG[Migration<br/>standardise, reject with reason,<br/>reconcile per well]
  S1 --> DB[(WIMS database<br/>SQL Server / SQLite / Access)]
  MIG --> DB
  S3 --> DB
  S4 --> DB
  RB[Rule book<br/>config/wims_rules.yaml] --> RE
  DB --> DQ[17 data-quality rules<br/>exception register]
  DQ --> RE[Rule engine<br/>MAWOP, 24-h test diagnosis,<br/>integrity category]
  RE --> AN[Analytics<br/>SCP screen, compliance,<br/>reliability, risk]
  AN --> OUT[Dashboard, monthly report,<br/>priority list, notebooks]
```

**Integrity categories** (first matching rule wins; same logic in Python, SQLite and T-SQL):

| Category | Rule |
|---|---|
| Red | Latest valid annulus pressure above MAWOP, or a MEDIUM/HIGH breach in both the primary and secondary envelopes |
| Orange | A MEDIUM/HIGH breach in one envelope (failed barrier element or confirmed SCP), or pressure above 80% of MAWOP |
| Yellow | An overdue barrier test, pressure above the 100 psi monitoring threshold, or an open watch item |
| Green | None of the above |

**Compact data model** (full version in [docs/erd.md](erd.md)):

```mermaid
erDiagram
  field ||--o{ facility : has
  facility ||--o{ well : hosts
  well ||--o{ casing_string : "is built from"
  well ||--o{ annulus : has
  casing_string ||--o{ annulus : bounds
  well ||--o{ barrier_element : has
  annulus ||--o{ annulus_pressure_reading : records
  annulus ||--o{ annulus_bleed_event : "is bled"
  barrier_element ||--o{ integrity_test : "is tested"
  well ||--o{ anomaly : raises
  anomaly ||--o{ work_order : "is fixed by"
  well ||--o{ well_integrity_status : "is rated"
  data_load_batch ||--o{ annulus_pressure_reading : loads
  dq_rule ||--o{ dq_exception : flags
```

## Methods worth a closer look

* **SCP from routine readings.** Between readings, `dP = c + phi * P_prev + k * dT + delta * dTHP`; exponential
  build-up gives `Ps = -c / phi` and `tau = -step / ln(1 + phi)`. Gauge noise in `P_prev` biases plain least squares
  towards `phi = -1` on any flat series, so every stable annulus would look like a fast SCP; the model instruments
  `P_prev` with the earlier state or the logged end-of-bleed pressure. A unit test keeps both behaviours visible.
* **Censoring at the last passing test.** A barrier element is only known to work at its last test. Censoring at the
  report date treats hidden failures as survival and made onshore valves (365-day interval) look better than offshore
  ones (180-day) during development; fixing the censoring removed the artefact.
* **Data quality with engineering context.** The unit-error rule checks the bleed log before calling a peak a typo;
  the unlogged-bleed rule ignores drops explained by cooling or by a drop in tubing head pressure.

Details and references: [docs/methods.md](methods.md).

## Validation

**SQL Server.** Deployed to **Microsoft SQL Server 2022**, loaded 351,356 rows and compared with the Python engine: MAWOP 0 mismatches over 420 annuli, integrity category 0 mismatches over 3,840 well-months, T-SQL data-quality rules 0 mismatches; audit trigger and foreign keys verified ([report](../reports/sqlserver_parity.md)).

**8 more synthetic realisations** (thresholds unchanged, `scripts/validate_methods.py`): data-quality rules caught 99.6% of injected defects; SCP detection precision / recall 94% / 82% for the 24-h test, 99% / 90% for the build-up model and 94% / 96% for either; the reliability model's 95% intervals covered the simulated vendor B, H2S and offshore effects in 100%, 100% and 100% of runs ([summary](../reports/validation/summary.md)).

**Tests.** `pytest` covers MAWOP against hand calculations, the 24-h test classification, rule precedence, Python vs
SQL parity for every month end, constraints and audit triggers, migration parsing and reconciliation, data-quality
recall and precision, and the build-up model on simulated series.

## Run it

```bash
git clone https://github.com/barata90/which-well-first.git
cd which-well-first
pip install -e ".[dev]"
python -m wims all          # generate -> build -> analyze -> figures -> dashboard -> report (about 40 s)
pytest                      # tests
python scripts/build_notebooks.py   # re-execute both notebooks
```

SQL Server 2022 (for example the official container):

```bash
docker run -d -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD='<strong password>' -p 1433:1433 mcr.microsoft.com/mssql/server:2022-latest
export WIMS_MSSQL_PASSWORD='<strong password>'
pip install -e ".[sqlserver]"
python scripts/sqlserver_integration.py
```

MS Access: create an empty `.accdb`, import `sql/msaccess/build_access_db.vba` and run `BuildWimsTables`.

## Limitations

* Synthetic data with simplified physics: one source per SCP annulus, first-order influx, no gas lift, no annulus
  fluid properties. Field data will be noisier, and the thresholds would need tuning against diagnosed history.
* Engineering limits are simplified and configurable; an operator would replace them with its own standard.
* MS Access scripts are not executed in CI (they need Windows and Access).
