"""Repeat the whole pipeline on several synthetic realisations (seeds).

The thresholds of the DQ rules and of the SCP screen were set while building
the project on seed 42. Re-running on other seeds shows how they generalise:
recall / precision of the data-quality rules, precision / recall of the two
SCP detection methods, and whether the 95% intervals of the reliability model
cover the values used in the simulation.

    python scripts/validate_methods.py --seeds 1 2 3 4 5 6 7 8
Writes reports/validation/*.csv and reports/validation/summary.md.
"""
from __future__ import annotations

import argparse
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
warnings.filterwarnings("ignore")

from wims import analytics as A  # noqa: E402
from wims.config import REPORTS_DIR, load_config  # noqa: E402
from wims.database import build_database, compute_status, connect, month_ends, sql_status  # noqa: E402
from wims.generate import generate  # noqa: E402
from wims.quality import evaluate_against_truth  # noqa: E402


def one_seed(seed: int, cfg) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix=f"wims_seed{seed}_"))
    try:
        generate(cfg, tmp / "raw", tmp / "truth", seed=seed)
        build_database(tmp / "wims.sqlite", tmp / "raw", cfg, reports_dir=tmp / "rep", verbose=False)
        con = connect(tmp / "wims.sqlite")
        dq = evaluate_against_truth(con, pd.read_csv(tmp / "truth" / "dq_injections.csv")).assign(seed=seed)
        rd = A.valid_readings(con, cfg)
        scr = A.scp_screen(con, cfg, rd)
        scp, _ = A.compare_scp_methods(scr, A.diagnostic_summary(con), pd.read_csv(tmp / "truth" / "annulus_truth.csv"))
        scp = scp.assign(seed=seed)
        tests = A.scheduled_tests(con, cfg)
        life = A.element_lifecycles(con, cfg, tests)
        _, aft = A.weibull_aft(life)
        truth = {"vendor_B": 0.55, "vendor_C": 1.15, "h2s": 0.70, "offshore": 1.0}
        aft = aft.loc[list(truth)].reset_index().assign(
            true_value=lambda d: d["covariate"].map(truth),
            covered=lambda d: (d["ci_low"] <= d["true_value"]) & (d["true_value"] <= d["ci_high"]), seed=seed)
        mism = 0
        for d in month_ends(cfg)[::3]:
            a, b = compute_status(con, d, cfg), sql_status(con, d, cfg)
            m = a.merge(b, on="well_id", suffixes=("_py", "_sql"))
            mism += int((m["rule_code_py"] != m["rule_code_sql"]).sum())
        con.close()
        return {"dq": dq, "scp": scp, "aft": aft, "parity": pd.DataFrame([{"seed": seed, "status_mismatch": mism}])}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3, 4, 5, 6, 7, 8])
    args = ap.parse_args()
    cfg = load_config()
    out = REPORTS_DIR / "validation"
    out.mkdir(parents=True, exist_ok=True)
    parts: dict[str, list] = {"dq": [], "scp": [], "aft": [], "parity": []}
    for s in args.seeds:
        t = time.time()
        res = one_seed(s, cfg)
        for k in parts:
            parts[k].append(res[k])
        print(f"seed {s}: {time.time() - t:.0f}s", flush=True)
    frames = {k: pd.concat(v, ignore_index=True) for k, v in parts.items()}
    for k, df in frames.items():
        df.to_csv(out / f"{k}_by_seed.csv", index=False)

    dq = frames["dq"].groupby("rule_id").agg(injected=("injected", "sum"), caught=("caught_by_any_rule", "sum"),
                                             flagged=("flagged", "sum"), flagged_known=("flagged_known_defect", "sum"))
    dq["recall_%"] = (100 * dq["caught"] / dq["injected"]).round(1)
    dq["precision_%"] = (100 * dq["flagged_known"] / dq["flagged"]).round(1)
    scp = frames["scp"].groupby("method").agg(TP=("TP", "sum"), FP=("FP", "sum"), FN=("FN", "sum"),
                                              recall_min=("recall", "min"), recall_max=("recall", "max"))
    scp["precision_%"] = (100 * scp["TP"] / (scp["TP"] + scp["FP"])).round(1)
    scp["recall_%"] = (100 * scp["TP"] / (scp["TP"] + scp["FN"])).round(1)
    aft = frames["aft"].groupby("covariate").agg(true_value=("true_value", "first"), mean_estimate=("time_ratio", "mean"),
                                                 ci_coverage=("covered", "mean"))
    aft["ci_coverage"] = (100 * aft["ci_coverage"]).round(0)
    n = len(args.seeds)
    md = [
        "# Method validation on independent synthetic realisations",
        "",
        f"Seeds: {', '.join(map(str, args.seeds))} ({n} runs of the full pipeline). Thresholds were set on seed 42 "
        "and not changed for these runs.",
        "",
        "## Data-quality rules (pooled)",
        "",
        dq.reset_index().to_markdown(index=False) if hasattr(dq, "to_markdown") else dq.to_string(),
        "",
        "## SCP detection (annulus level, pooled)",
        "",
        scp.reset_index().round(3).to_markdown(index=False) if hasattr(scp, "to_markdown") else scp.to_string(),
        "",
        "## Reliability model: does the 95% interval cover the simulated value?",
        "",
        aft.reset_index().round(3).to_markdown(index=False) if hasattr(aft, "to_markdown") else aft.to_string(),
        "",
        f"## Python vs SQL categorization parity: {int(frames['parity']['status_mismatch'].sum())} mismatches",
        "",
    ]
    (out / "summary.md").write_text("\n".join(md))
    print("\n".join(md))


if __name__ == "__main__":
    main()
