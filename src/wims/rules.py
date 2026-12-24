"""Well integrity rule engine.

Pure functions (DataFrame in, DataFrame out) so that every rule can be unit
tested with a hand-made example. The SQL mirrors are:

* ``calculate_mawop``   -> ``wims.usp_CalculateMAWOP`` (SQL Server)
* ``categorize_wells``  -> ``sql/sqlite/integrity_status.sql`` and
                           ``wims.usp_RefreshWellIntegrityStatus``
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import Config

# ---------------------------------------------------------------------------
# 1. MAWOP
# ---------------------------------------------------------------------------
MAWOP_BASIS = {
    "lim_outer_burst": "50% MIYP outer string",
    "lim_next_outer_burst": "80% MIYP next outer string",
    "lim_inner_collapse": "75% collapse inner string",
}


def calculate_mawop(annulus: pd.DataFrame, casing: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Return MAWOP per annulus with the three candidate limits and the governing basis.

    MAWOP = min(p1 x MIYP(outer), p2 x MIYP(next outer), p3 x collapse(inner)),
    with p1, p2, p3 from the rule book. A missing next-outer string drops that term.
    """
    m = cfg.mawop
    cs = casing.set_index("casing_id")
    out = annulus[["annulus_id", "well_id", "inner_casing_id", "outer_casing_id"]].copy()
    outer = cs.loc[out["outer_casing_id"]]
    inner = cs.loc[out["inner_casing_id"]]
    out["lim_outer_burst"] = m["pct_outer_string_burst"] * outer["miyp_psi"].to_numpy()
    out["lim_inner_collapse"] = m["pct_inner_string_collapse"] * inner["collapse_psi"].to_numpy()

    nxt = casing[["well_id", "string_order", "miyp_psi"]].rename(columns={"miyp_psi": "next_miyp"})
    out["outer_order"] = outer["string_order"].to_numpy()
    out = out.merge(
        nxt.assign(string_order=nxt["string_order"] - 1),
        left_on=["well_id", "outer_order"],
        right_on=["well_id", "string_order"],
        how="left",
    ).drop(columns=["string_order"])
    out["lim_next_outer_burst"] = m["pct_next_outer_string_burst"] * out["next_miyp"]

    lims = out[list(MAWOP_BASIS)]
    out["mawop_psi"] = lims.min(axis=1, skipna=True).round(1)
    out["mawop_basis"] = lims.idxmin(axis=1, skipna=True).map(MAWOP_BASIS)
    return out[["annulus_id", "mawop_psi", "mawop_basis", *MAWOP_BASIS]]


# ---------------------------------------------------------------------------
# 2. Bleed-down / build-up diagnostic test
# ---------------------------------------------------------------------------
def diagnose_bleed_test(
    initial_psi: float,
    final_bleed_psi: float,
    buildup_24h_psi: float,
    returns_type: str,
    bleed_hours: float,
    cfg: Config,
) -> str:
    """Classify one diagnostic test as THERMAL, SCP or INCONCLUSIVE.

    1. Pressure could not be bled to ~0 psi within the allowed time -> SCP
       (a continuous source feeds the annulus). Stopped early -> INCONCLUSIVE.
    2. Bled to ~0 psi and rebuilt within 24 h by more than
       max(tolerance, min(abs limit, ratio x initial pressure)) -> SCP.
    3. No rebuild and liquid / no returns -> THERMAL.
    4. No rebuild but gas returns -> INCONCLUSIVE (repeat with a longer build-up).
    """
    d = cfg.diagnostic
    tol = d["zero_tolerance_psi"]
    if final_bleed_psi > tol:
        return "SCP" if bleed_hours >= d["max_bleed_hours"] else "INCONCLUSIVE"
    limit = max(tol, min(d["buildup_abs_psi"], d["buildup_ratio_of_initial"] * initial_psi))
    if buildup_24h_psi > limit:
        return "SCP"
    if returns_type in ("LIQUID", "NONE"):
        return "THERMAL"
    return "INCONCLUSIVE"


def diagnose_frame(tests: pd.DataFrame, cfg: Config) -> pd.Series:
    """Vectorised wrapper used when loading the bleed log."""
    return pd.Series(
        [
            diagnose_bleed_test(r.start_psi, r.end_psi, r.buildup_24h_psi, r.returns_type, r.bleed_hours, cfg)
            for r in tests.itertuples()
        ],
        index=tests.index,
        dtype="object",
    )


# ---------------------------------------------------------------------------
# 3. Well integrity categorization (traffic light)
# ---------------------------------------------------------------------------
BREACH_TYPES = ("BARRIER_ELEMENT_FAILURE", "SUSTAINED_CASING_PRESSURE")


def categorize_wells(
    wells: pd.DataFrame,
    latest: pd.DataFrame,
    anomalies_open: pd.DataFrame,
    compliance: pd.DataFrame,
    cfg: Config,
) -> pd.DataFrame:
    """Apply the ordered rule list of the rule book; first match wins.

    Parameters
    ----------
    wells          : well_id
    latest         : well_id, annulus_name, pressure_psi, mawop_psi (latest valid reading per annulus)
    anomalies_open : well_id, anomaly_type, envelope, severity, label (open at the as-of date)
    compliance     : well_id, element_type, is_overdue (active elements at the as-of date)
    """
    p = cfg.pressure
    approach = p["approach_ratio_of_mawop"]
    monitor = p["monitor_threshold_psi"]

    res = wells[["well_id"]].drop_duplicates().set_index("well_id")

    lt = latest.copy()
    lt["ratio"] = lt["pressure_psi"] / lt["mawop_psi"]
    worst = lt.sort_values("ratio", ascending=False).drop_duplicates("well_id").set_index("well_id")
    res = res.join(worst[["annulus_name", "pressure_psi", "mawop_psi", "ratio"]])
    res["max_psi"] = lt.groupby("well_id")["pressure_psi"].max()

    an = anomalies_open.copy()
    breach = an[an["anomaly_type"].isin(BREACH_TYPES) & an["severity"].isin(["MEDIUM", "HIGH"])]
    for env in ("PRIMARY", "SECONDARY"):
        sub = breach[breach["envelope"] == env]
        res[f"{env.lower()}_breach"] = sub.groupby("well_id")["label"].apply(lambda s: ", ".join(sorted(set(s))))
    low = an[an["severity"] == "LOW"]
    res["low_items"] = low.groupby("well_id")["label"].apply(lambda s: ", ".join(sorted(set(s))))

    od = compliance[compliance["is_overdue"] == 1]
    res["overdue_tests"] = od.groupby("well_id")["element_type"].apply(lambda s: ", ".join(sorted(s)))

    def _row(r: pd.Series) -> tuple[str, str, str]:
        has = lambda v: isinstance(v, str) and len(v) > 0  # noqa: E731
        if pd.notna(r.ratio) and r.ratio > 1.0:
            return ("RED", "RED_ABOVE_MAWOP",
                    f"{r.annulus_name}-annulus {r.pressure_psi:,.0f} psi > MAWOP {r.mawop_psi:,.0f} psi ({r.ratio:.0%})")
        if has(r.primary_breach) and has(r.secondary_breach):
            return ("RED", "RED_DUAL_ENVELOPE",
                    f"Primary: {r.primary_breach}; Secondary: {r.secondary_breach}")
        if has(r.primary_breach) or has(r.secondary_breach):
            env = "Primary" if has(r.primary_breach) else "Secondary"
            items = r.primary_breach if has(r.primary_breach) else r.secondary_breach
            return ("ORANGE", "ORANGE_SINGLE_ENVELOPE", f"{env} envelope: {items}")
        if pd.notna(r.ratio) and r.ratio > approach:
            return ("ORANGE", "ORANGE_APPROACHING_MAWOP",
                    f"{r.annulus_name}-annulus at {r.ratio:.0%} of MAWOP ({r.pressure_psi:,.0f} psi)")
        if has(r.overdue_tests):
            return ("YELLOW", "YELLOW_OVERDUE_TEST", f"Overdue test: {r.overdue_tests}")
        if pd.notna(r.max_psi) and r.max_psi > monitor:
            return ("YELLOW", "YELLOW_ANNULUS_ABOVE_100",
                    f"Max annulus pressure {r.max_psi:,.0f} psi > {monitor:.0f} psi monitoring threshold")
        if has(r.low_items):
            return ("YELLOW", "YELLOW_LOW_ANOMALY", f"Watch item: {r.low_items}")
        return ("GREEN", "GREEN", "No open breach; limits respected; tests up to date")

    out = res.apply(_row, axis=1, result_type="expand")
    out.columns = ["category", "rule_code", "rationale"]
    return out.reset_index()


CATEGORY_ORDER = ["GREEN", "YELLOW", "ORANGE", "RED"]
CATEGORY_COLORS = {"GREEN": "#2E7D32", "YELLOW": "#F9A825", "ORANGE": "#EF6C00", "RED": "#C62828"}


def poisson_rate_ci(events: np.ndarray | float, exposure: np.ndarray | float, alpha: float = 0.05):
    """Exact (Garwood) confidence interval for a Poisson rate events/exposure."""
    from scipy.stats import chi2

    k = np.asarray(events, dtype=float)
    e = np.asarray(exposure, dtype=float)
    lo = np.where(k > 0, chi2.ppf(alpha / 2, 2 * k) / 2, 0.0) / e
    hi = chi2.ppf(1 - alpha / 2, 2 * k + 2) / 2 / e
    return lo, hi
