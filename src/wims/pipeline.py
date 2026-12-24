"""Command line.

Public records (real wells):

    python -m wims real             # public files -> data/public/wells.sqlite -> reports/public and the data of the site
    python -m wims real --refresh   # the same, with the files downloaded again
    python -m wims real --engines   # also writes the Access file and compares SQL Server (needs JDK 17+ and a server)

Simulated field (every answer known):

    python -m wims all          # generate -> build -> analyze -> figures -> dashboard -> report
    python -m wims generate     # synthetic source extracts in data/raw
    python -m wims build        # SQLite WIMS database in data/wims.sqlite
    python -m wims analyze      # tables in reports/tables, KPIs in reports/kpis.json
"""
from __future__ import annotations

import argparse
import json
import time
import warnings
from pathlib import Path

import numpy as np
import pandas as pd

from . import analytics as A
from .config import DB_PATH, RAW_DIR, REPORTS_DIR, TRUTH_DIR, Config, load_config
from .database import build_database, connect, set_as_of, status_inputs
from .generate import generate
from .quality import dimension_scores, evaluate_against_truth, run_quality


def analyze(cfg: Config | None = None, db_path: Path = DB_PATH, truth_dir: Path = TRUTH_DIR,
            out_dir: Path = REPORTS_DIR, write: bool = True) -> dict:
    """Run every analysis once and return the results (also written to reports/tables)."""
    cfg = cfg or load_config()
    warnings.filterwarnings("ignore", category=FutureWarning)
    con = connect(db_path)
    R: dict = {}
    set_as_of(con, cfg.as_of, cfg)

    # ---- fleet status ---------------------------------------------------------
    wells = A.well_attributes(con)
    status = A.q(con, "SELECT * FROM vw_well_integrity_dashboard")
    hist = A.status_history(con)
    R["wells"], R["status"], R["history"] = wells, status, hist
    R["status_by_field"] = pd.crosstab(status["field_code"], status["category"]).reindex(
        columns=["GREEN", "YELLOW", "ORANGE", "RED"], fill_value=0)
    R["status_by_rule"] = status["rule_code"].value_counts().rename_axis("rule_code").reset_index(name="wells")
    R["history_counts"] = hist.pivot_table(index="status_date", columns="category", values="well_id",
                                           aggfunc="count", fill_value=0).reindex(
        columns=["GREEN", "YELLOW", "ORANGE", "RED"], fill_value=0)
    R["transitions"] = A.transition_matrix(hist)

    # ---- data quality ----------------------------------------------------------
    scorecard = run_quality(con, cfg.as_of.strftime("%Y-%m-%d"))
    R["dq_scorecard"] = scorecard
    R["dq_dimensions"] = dimension_scores(scorecard)
    truth_dq = truth_dir / "dq_injections.csv"
    R["dq_validation"] = evaluate_against_truth(con, pd.read_csv(truth_dq)) if truth_dq.exists() else None
    mig = json.loads((out_dir / "migration" / "legacy_summary.json").read_text())
    R["migration"] = mig
    R["migration_reconciliation"] = pd.read_csv(out_dir / "migration" / "legacy_reconciliation.csv")

    # ---- annulus pressure and SCP ---------------------------------------------
    readings = A.valid_readings(con, cfg)
    R["readings"] = readings
    screen = A.scp_screen(con, cfg, readings)
    diag = A.diagnostic_summary(con)
    R["scp_screen"], R["diag"] = screen, diag
    bleeds = A.bleed_log(con)
    R["bleeds"] = bleeds
    dtests = bleeds[bleeds["is_diagnostic"] == 1]
    R["diag_results"] = dtests["diagnosis"].value_counts().to_dict()
    truth_ann = truth_dir / "annulus_truth.csv"
    if truth_ann.exists():
        at = pd.read_csv(truth_ann)
        R["annulus_truth"] = at
        R["scp_methods"], merged = A.compare_scp_methods(screen, diag, at)
        R["scp_merged"] = merged
        R["scp_lead_time"] = A.detection_lead_time(merged)
        est = merged[merged["true_scp"] & merged["trend_flag"]].merge(
            at[["annulus_id", "source_pressure_psi", "tau_days", "tubing_leak_factor"]], on="annulus_id")
        R["scp_parameter_recovery"] = est
    set_as_of(con, cfg.as_of, cfg)
    latest = A.q(con, "SELECT * FROM vw_annulus_latest")
    R["latest"] = latest

    # ---- barrier tests -----------------------------------------------------------
    tests = A.scheduled_tests(con, cfg)
    R["tests"] = tests
    R["compliance"] = A.compliance_kpis(tests, cfg)
    set_as_of(con, cfg.as_of, cfg)
    comp_now = A.q(con, "SELECT * FROM vw_test_compliance")
    R["compliance_now"] = comp_now
    R["leading_indicator"] = A.leading_indicator(tests, cfg)

    # ---- reliability -------------------------------------------------------------
    life = A.element_lifecycles(con, cfg, tests)
    R["life"] = life
    R["rates_by_type"] = A.failure_rates(life, ["element_type"])
    R["rates_by_type_location"] = A.failure_rates(life.assign(
        location=np.where(life["offshore"] == 1, "OFFSHORE", "ONSHORE")), ["element_type", "location"])
    R["rates_by_vendor"] = A.failure_rates(life, ["manufacturer"])
    R["rate_ratio_offshore"] = A.rate_ratio(life, life["offshore"] == 1, life["offshore"] == 0)
    R["km"] = A.kaplan_meier(life, "element_type")
    wf, aft = A.weibull_aft(life)
    R["aft_model"], R["aft"] = wf, aft
    truth_rel = truth_dir / "reliability_truth.csv"
    if truth_rel.exists():
        tr = pd.read_csv(truth_rel).set_index("vendor")["true_time_ratio"]
        R["aft_truth"] = {"vendor_B": tr["Vendor B"], "vendor_C": tr["Vendor C"], "h2s": tr["H2S service"],
                          "offshore": 1.0}
    pfail = A.critical_valve_pfail(con, cfg, wf, life)
    R["pfail"] = pfail

    # ---- anomalies and work orders ------------------------------------------------
    an = A.anomalies(con)
    R["anomalies"] = an
    R["mttr"] = A.time_to_repair(an, cfg)
    R["backlog"] = A.backlog_by_month(an, cfg)
    R["wo_costs"] = A.work_order_costs(con)

    # ---- risk-based priority list ------------------------------------------------
    set_as_of(con, cfg.as_of, cfg)
    si = status_inputs(con)
    ri = A.RiskInputs(wells=wells, status=status, latest=si["latest"],
                      open_anoms=A.q(con, "SELECT * FROM vw_open_anomaly"),
                      compliance=si["compliance"], screen=screen, diag=diag, pfail=pfail)
    risk = A.risk_ranking(ri, cfg)
    R["risk"] = risk

    # ---- KPIs --------------------------------------------------------------------
    cat = status["category"].value_counts()
    open_now = A.q(con, "SELECT anomaly_type, severity, COUNT(*) n FROM vw_open_anomaly GROUP BY 1, 2")
    scr_d = screen.merge(diag[["annulus_id", "diag_scp"]], on="annulus_id", how="left")
    undiag = scr_d[scr_d["current_flag"] & ~scr_d["diag_scp"].astype("boolean").fillna(False).astype(bool)]
    R["kpis"] = {
        "as_of": cfg.as_of.strftime("%Y-%m-%d"),
        "fields": int(wells["field_code"].nunique()),
        "wells": int(len(wells)),
        "offshore_wells": int((wells["location_type"] == "OFFSHORE").sum()),
        "onshore_wells": int((wells["location_type"] == "ONSHORE").sum()),
        "annuli": int(A.q(con, "SELECT COUNT(*) n FROM annulus")["n"][0]),
        "barrier_elements_in_service": int(len(comp_now)),
        "category_counts": {k: int(cat.get(k, 0)) for k in ["GREEN", "YELLOW", "ORANGE", "RED"]},
        "pct_green": round(100 * cat.get("GREEN", 0) / len(status), 1),
        "pressure_readings": int(A.q(con, "SELECT COUNT(*) n FROM annulus_pressure_reading")["n"][0]),
        "valid_readings_used": int(len(readings)),
        "diagnostic_tests": int(len(dtests)),
        "diagnostic_results": {k: int(v) for k, v in R["diag_results"].items()},
        "annuli_scp_confirmed_open": int(open_now.loc[open_now["anomaly_type"] == "SUSTAINED_CASING_PRESSURE", "n"].sum()),
        "annuli_trend_flag_not_diagnosed": int(len(undiag)),
        "tests_on_time_pct": round(R["compliance"]["overall_on_time_pct"], 1),
        "elements_overdue_now": int(comp_now["is_overdue"].sum()),
        "open_anomalies": {f"{r.anomaly_type}/{r.severity}": int(r.n) for r in open_now.itertuples()},
        "dq_rules": int(len(scorecard)),
        "dq_records_flagged": int(scorecard["records_failed"].sum()),
        "dq_overall_pass_pct": round(100 * (1 - scorecard["records_failed"].sum() / scorecard["records_checked"].sum()), 2),
        "migration": mig,
        "wells_very_high_or_high_priority": int(risk["priority"].isin(["VERY HIGH", "HIGH"]).sum()),
        "failures_detected_in_window": int(life["event"].sum()),
        "open_work_orders": int(A.q(con, "SELECT COUNT(*) n FROM work_order WHERE wo_status <> 'COMPLETED'")["n"][0]),
        "completed_cost_musd": round(float(A.q(con, "SELECT SUM(cost_usd) s FROM work_order")["s"][0]) / 1e6, 1),
    }
    con.close()

    if write:
        tdir = out_dir / "tables"
        tdir.mkdir(parents=True, exist_ok=True)
        cols_risk = ["well_name", "field_code", "facility_code", "well_type", "fluid_type", "category", "likelihood",
                     "consequence", "risk_score", "priority", "driver", "recommended_action", "max_pct_of_mawop",
                     "p_fail_12m_max"]
        frames = {
            "well_integrity_status.csv": status,
            "status_history_counts.csv": R["history_counts"].reset_index(),
            "status_transitions_pct.csv": R["transitions"].reset_index(),
            "dq_scorecard.csv": scorecard,
            "dq_dimension_scores.csv": R["dq_dimensions"],
            "scp_screen.csv": screen,
            "compliance_by_facility_class.csv": R["compliance"]["by_class"],
            "compliance_by_element_type.csv": R["compliance"]["by_type"],
            "failure_rates_by_type.csv": R["rates_by_type"],
            "failure_rates_by_type_location.csv": R["rates_by_type_location"],
            "failure_rates_by_vendor.csv": R["rates_by_vendor"],
            "weibull_aft_time_ratios.csv": aft.reset_index(),
            "critical_valve_pfail.csv": pfail,
            "time_to_repair.csv": R["mttr"],
            "anomaly_backlog_by_month.csv": R["backlog"],
            "work_order_costs.csv": R["wo_costs"],
            "risk_priority_list.csv": risk[cols_risk],
        }
        if R.get("dq_validation") is not None:
            frames["validation_dq_recall.csv"] = R["dq_validation"]
            frames["validation_scp_methods.csv"] = R["scp_methods"]
            frames["validation_scp_lead_time.csv"] = R["scp_lead_time"]
        for name, df in frames.items():
            df.to_csv(tdir / name, index=False)
        (out_dir / "kpis.json").write_text(json.dumps(R["kpis"], indent=2, default=str))
    return R


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="wims", description="Well integrity on public records and on a simulated field")
    ap.add_argument("step", choices=["real", "generate", "build", "analyze", "figures", "dashboard", "report", "all"])
    ap.add_argument("--seed", type=int, default=None, help="simulated field: override the random seed of the generator")
    ap.add_argument("--refresh", action="store_true", help="real: download the public files again")
    ap.add_argument("--engines", action="store_true", help="real: rebuild the Access file and compare SQL Server")
    args = ap.parse_args(argv)
    t0 = time.time()
    if args.step == "real":
        from .real.export import run
        k = run(refresh=args.refresh, engines=args.engines)
        print(f"{k['rows_received']:,} rows read, {k['wells_total']:,} wells, {k['limits']['annuli_with_limit']:,} limits, "
              f"{k['shutin']['tests']} shut-in tests, {k['register']['open_serious']:,} open serious cases, as of {k['as_of']}")
        print(f"total {time.time() - t0:.1f}s")
        return
    cfg = load_config()
    steps = ["generate", "build", "analyze", "figures", "dashboard", "report"] if args.step == "all" else [args.step]
    R = None
    for step in steps:
        t = time.time()
        print(f"[{step}]")
        if step == "generate":
            for k, v in generate(cfg, RAW_DIR, TRUTH_DIR, seed=args.seed).items():
                print(f"  {k:45s} {v:>9,d}")
        elif step == "build":
            build_database(DB_PATH, RAW_DIR, cfg)
        elif step == "analyze":
            R = analyze(cfg)
            print(json.dumps({k: v for k, v in R["kpis"].items() if k != "migration"}, indent=2, default=str))
        elif step == "figures":
            from .figures import make_figures
            R = R or analyze(cfg, write=False)
            for p in make_figures(R, cfg):
                print(f"  {p}")
        elif step == "dashboard":
            from .dashboard import build_dashboard
            R = R or analyze(cfg, write=False)
            print(f"  {build_dashboard(R, cfg)}")
        elif step == "report":
            from .report import write_report
            R = R or analyze(cfg, write=False)
            print(f"  {write_report(R, cfg)}")
        print(f"  done in {time.time() - t:.1f}s")
    print(f"total {time.time() - t0:.1f}s")


if __name__ == "__main__":  # pragma: no cover
    main()
