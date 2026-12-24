"""Grade the shut-in test on simulated fields where the answer is known.

The four thresholds in src/wims/real/shutin.py were chosen on engineering grounds and looked at on the North Sea wells.
Here the same rule judges simulated wells: which annuli does it clear, which does it send for a test, and was it right?

    python scripts/validate_shutin.py --seeds 42 1 2 3 4 5 6 7 8     -> reports/public/shutin_validation.json
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import warnings
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
warnings.filterwarnings("ignore")

from wims.config import REPORTS_DIR, load_config  # noqa: E402
from wims.generate import generate  # noqa: E402
from wims.real.shutin import SUSPICIOUS, shut_in_tests  # noqa: E402

SETTLED_DAYS = 30  # a leak younger than this has had no time to build up; it is left out of the grading


def one_seed(seed: int, cfg) -> dict:
    tmp = Path(tempfile.mkdtemp(prefix=f"shutin{seed}_"))
    try:
        generate(cfg, tmp / "raw", tmp / "truth", seed=seed)
        cond = pd.read_csv(tmp / "raw" / "scada_well_daily_condition.csv", parse_dates=["condition_date"])
        read = pd.read_csv(tmp / "raw" / "scada_annulus_pressure.csv")
        ann = pd.read_csv(tmp / "raw" / "master_annulus.csv")[["annulus_id", "well_id"]]
        truth = pd.read_csv(tmp / "truth" / "annulus_truth.csv", parse_dates=["scp_onset_date", "remediation_date"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    read["date"] = pd.to_datetime(read.reading_date, errors="coerce")
    read["annulus_psi"] = pd.to_numeric(read.pressure_psi, errors="coerce")
    read = read[(read.annulus_psi >= 0) & (read.annulus_psi < 9000)].merge(ann, on="annulus_id")
    cond = cond.assign(
        date=cond.condition_date,
        temp_c=(cond.wellhead_temp_f - 32) * 5 / 9,
        tubing_psi=cond.thp_psi,
        hours_on=cond.is_flowing * 24,
    )
    daily = read.merge(cond[["well_id", "date", "temp_c", "tubing_psi", "hours_on"]], on=["well_id", "date"])
    found = []
    for annulus_id, g in daily.groupby("annulus_id"):
        t = shut_in_tests(g)
        if len(t):
            found.append(t.assign(annulus_id=annulus_id))
    t = pd.concat(found).merge(truth, on="annulus_id")
    settled = t.scp_onset_date + pd.Timedelta(days=SETTLED_DAYS)
    leaking = (t.true_scp == 1) & (t.start >= settled) & ~(t.remediation_date.notna() & (t.start >= t.remediation_date))
    t = t[leaking | (t.true_scp == 0)].assign(leaking=leaking)
    a = t.groupby("annulus_id").agg(leaking=("leaking", "max"), flagged=("verdict", lambda v: v.isin(SUSPICIOUS).any()))
    return {
        "seed": seed,
        "tests": int(len(t)),
        "annuli": int(len(a)),
        "leaking": int(a.leaking.sum()),
        "leaking_flagged": int((a.leaking & a.flagged).sum()),
        "healthy": int((~a.leaking).sum()),
        "healthy_cleared": int((~a.leaking & ~a.flagged).sum()),
    }


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seeds", type=int, nargs="+", default=[42, 1, 2, 3, 4, 5, 6, 7, 8])
    cfg = load_config()
    rows = []
    for seed in p.parse_args().seeds:
        rows.append(one_seed(seed, cfg))
        print(rows[-1], flush=True)
    d = pd.DataFrame(rows)
    total = d.drop(columns="seed").sum().astype(int).to_dict()
    out = {
        "fields": rows,
        "total": total,
        "leaks_found": total["leaking_flagged"] / total["leaking"],
        "healthy_cleared": total["healthy_cleared"] / total["healthy"],
    }
    target = REPORTS_DIR / "public" / "shutin_validation.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "fields"}))


if __name__ == "__main__":
    main()
