"""Write docs/simulated_field.md from the latest outputs of the simulated field, so every number in it is current.

    python scripts/render_simulated_field.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
REP = ROOT / "reports"
REPO = "barata90/which-well-first"


def main() -> None:
    k = json.loads((REP / "kpis.json").read_text())
    cc = k["category_counts"]
    mig = k["migration"]
    par = json.loads((REP / "sqlserver_parity.json").read_text()) if (REP / "sqlserver_parity.json").exists() else None
    scp = pd.read_csv(REP / "tables" / "validation_scp_methods.csv").set_index("method")
    aft = pd.read_csv(REP / "tables" / "weibull_aft_time_ratios.csv").set_index("covariate")
    comp = pd.read_csv(REP / "tables" / "compliance_by_facility_class.csv").set_index("facility_class")
    risk = pd.read_csv(REP / "tables" / "risk_priority_list.csv")
    dqv = pd.read_csv(REP / "tables" / "validation_dq_recall.csv")
    vdir = REP / "validation"
    seeds = None
    if (vdir / "scp_by_seed.csv").exists():
        vs = pd.read_csv(vdir / "scp_by_seed.csv")
        g = vs.groupby("method")[["TP", "FP", "FN"]].sum()
        g["precision"] = g["TP"] / (g["TP"] + g["FP"])
        g["recall"] = g["TP"] / (g["TP"] + g["FN"])
        va = pd.read_csv(vdir / "aft_by_seed.csv").groupby("covariate")["covered"].mean()
        vd = pd.read_csv(vdir / "dq_by_seed.csv")
        seeds = {"n": vs["seed"].nunique(), "scp": g, "aft_cov": va,
                 "dq_recall": vd["caught_by_any_rule"].sum() / vd["injected"].sum()}

    def tr(name):
        r = aft.loc[name]
        return f"{r['time_ratio']:.2f} (95% CI {r['ci_low']:.2f}-{r['ci_high']:.2f})"

    top = risk.head(5)
    top_rows = "\n".join(
        f"| {r.well_name} | {r.field_code} | {r.category.title()} | {r.likelihood} x {r.consequence} = {r.risk_score} | "
        f"{r.driver} | {r.recommended_action} |" for r in top.itertuples())
    m_test, m_model, m_either = (scp.loc[m] for m in ["24-h bleed-down/build-up test", "SCADA build-up model", "Either method"])
    worst_class = comp["on_time_pct"].idxmin()
    best_class = comp["on_time_pct"].idxmax()

    parity_line = (f"Deployed to **{par['server_version'].split(' (')[0]}**, loaded {sum(par['rows_loaded'].values()):,} rows "
                   f"and compared with the Python engine: MAWOP {par['mawop_mismatch']} mismatches over "
                   f"{par['mawop_annuli']} annuli, integrity category {par['status_mismatch']} mismatches over "
                   f"{par['status_rows_compared']:,} well-months, T-SQL data-quality rules {par['dq_mismatch']} "
                   f"mismatches; audit trigger and foreign keys verified ([report](reports/sqlserver_parity.md)).") if par else \
        "Run `scripts/sqlserver_integration.py` against SQL Server 2022 to produce the parity report."

    seed_block = ""
    if seeds:
        g = seeds["scp"]
        seed_block = (
            f"\n**{seeds['n']} more synthetic realisations** (thresholds unchanged, `scripts/validate_methods.py`): "
            f"data-quality rules caught {seeds['dq_recall']:.1%} of injected defects; SCP detection precision / recall "
            f"{g.loc['24-h bleed-down/build-up test', 'precision']:.0%} / {g.loc['24-h bleed-down/build-up test', 'recall']:.0%} "
            f"for the 24-h test, {g.loc['SCADA build-up model', 'precision']:.0%} / {g.loc['SCADA build-up model', 'recall']:.0%} "
            f"for the build-up model and {g.loc['Either method', 'precision']:.0%} / {g.loc['Either method', 'recall']:.0%} "
            f"for either; the reliability model's 95% intervals covered the simulated vendor B, H2S and offshore effects in "
            f"{seeds['aft_cov'].get('vendor_B', 0):.0%}, {seeds['aft_cov'].get('h2s', 0):.0%} and "
            f"{seeds['aft_cov'].get('offshore', 0):.0%} of runs ([summary](reports/validation/summary.md)).\n")

    text = f"""# The simulated field

I found no operator that publishes its valve tests, barriers and work orders. This field has all of them: {k['wells']} onshore and offshore
wells over two years, in a full Well Integrity Management System (WIMS) of 20 tables. The truth behind every reading is
known, so methods can be graded. The rule that tells heat from a leak on the
[real wells](https://which-well-first.vercel.app/pressure.html) was graded here.

**Open the dashboard: [which-well-first.vercel.app/simulator](https://which-well-first.vercel.app/simulator/)**

![Dashboard preview](reports/figures/dashboard_preview.png)

**Notebooks:** [fleet analytics](notebooks/01_well_integrity_analytics.ipynb)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/{REPO}/blob/main/notebooks/01_well_integrity_analytics.ipynb)
and [one-well investigation](notebooks/02_well_integrity_investigation.ipynb)
[![Open in Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/{REPO}/blob/main/notebooks/02_well_integrity_investigation.ipynb).
**Monthly report:** [reports/well_integrity_report_2025_12.md](reports/well_integrity_report_2025_12.md).

> All fields, wells, vendors and numbers on this page are fictional. The engineering rules follow the structure of public
> guidance (API RP 90-1, API RP 14B, ISO 16530-1) in simplified form and are not an operator standard.

## Results on the synthetic asset (as of {pd.Timestamp(k['as_of']):%d %b %Y})

* **Status:** of {k['wells']} wells ({k['offshore_wells']} offshore, {k['onshore_wells']} onshore, {k['annuli']} annuli),
  {cc['GREEN']} are green, {cc['YELLOW']} yellow, {cc['ORANGE']} orange and {cc['RED']} red;
  {k['wells_very_high_or_high_priority']} score very high or high on the risk matrix.
* **Sustained casing pressure:** {k['annuli_scp_confirmed_open']} open SCP anomalies. Against the simulation truth the
  24-h test reached precision / recall of {m_test['precision']:.0%} / {m_test['recall']:.0%}, the build-up model on routine
  readings {m_model['precision']:.0%} / {m_model['recall']:.0%}, and the two together {m_either['precision']:.0%} /
  {m_either['recall']:.0%}. The model also recovers each annulus's source pressure and time constant.
* **Barrier tests:** {k['tests_on_time_pct']:.1f}% of scheduled tests done by the due date: {best_class.lower()}
  {comp.loc[best_class, 'on_time_pct']:.1f}%, {worst_class.lower()} {comp.loc[worst_class, 'on_time_pct']:.1f}%.
  {k['elements_overdue_now']} elements overdue today.
* **Reliability (time ratios, below 1 = shorter life):** Vendor B against Vendor A {tr('vendor_B')}, about
  {1 - aft.loc['vendor_B', 'time_ratio']:.0%} shorter life; H2S service {tr('h2s')}; offshore against onshore
  {tr('offshore')} once vendor mix and sour service are accounted for.
* **Data quality:** {k['dq_overall_pass_pct']:.2f}% of checked records pass; {k['dq_records_flagged']:,} records in the
  exception register; {int(dqv['caught_by_any_rule'].sum()):,} of {int(dqv['injected'].sum()):,} injected defects caught.
  Legacy logbook: {mig['rows_received']:,} rows received, {mig['rows_loaded']:,} loaded, {mig['rows_rejected']} rejected
  with a reason; every well reconciles.

| Well | Field | Category | Risk (L x C) | Main driver | Next action |
|---|---|---|---|---|---|
{top_rows}

<p float="left">
  <img src="reports/figures/fig01_status_by_field.png" width="49%" />
  <img src="reports/figures/fig09_risk_matrix.png" width="40%" />
</p>
<p float="left">
  <img src="reports/figures/fig03_scp_vs_thermal.png" width="49%" />
  <img src="reports/figures/fig07_reliability_time_ratios.png" width="49%" />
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

**Compact data model** (full version in [docs/erd.md](docs/erd.md)):

```mermaid
erDiagram
  field ||--o{{ facility : has
  facility ||--o{{ well : hosts
  well ||--o{{ casing_string : "is built from"
  well ||--o{{ annulus : has
  casing_string ||--o{{ annulus : bounds
  well ||--o{{ barrier_element : has
  annulus ||--o{{ annulus_pressure_reading : records
  annulus ||--o{{ annulus_bleed_event : "is bled"
  barrier_element ||--o{{ integrity_test : "is tested"
  well ||--o{{ anomaly : raises
  anomaly ||--o{{ work_order : "is fixed by"
  well ||--o{{ well_integrity_status : "is rated"
  data_load_batch ||--o{{ annulus_pressure_reading : loads
  dq_rule ||--o{{ dq_exception : flags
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

Details and references: [docs/methods.md](docs/methods.md).

## Validation

**SQL Server.** {parity_line}
{seed_block}
**Tests.** `pytest` covers MAWOP against hand calculations, the 24-h test classification, rule precedence, Python vs
SQL parity for every month end, constraints and audit triggers, migration parsing and reconciliation, data-quality
recall and precision, and the build-up model on simulated series.

## Run it

```bash
git clone https://github.com/{REPO}.git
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
"""
    text = re.sub(r'(\]\(|src=")(?=(?:reports|notebooks|sql|src|config|tests|scripts)/)', r"\1../", text)  # links from docs/
    text = re.sub(r"\]\(docs/", "](", text)
    (ROOT / "docs" / "simulated_field.md").write_text(text, encoding="utf-8")
    print("docs/simulated_field.md written")


if __name__ == "__main__":
    sys.exit(main())
