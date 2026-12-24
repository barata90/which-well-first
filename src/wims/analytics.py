"""Well integrity analytics on the WIMS database.

Sections
1. Data access helpers (validated readings joined to well conditions)
2. SCP screening from SCADA / manual series (build-up model) and comparison
   with the 24-hour bleed-down / build-up test
3. Barrier test compliance and leading indicator
4. Barrier element reliability (failure rates, Kaplan-Meier, Weibull AFT with
   interval censoring and left truncation)
5. Anomaly management (time to repair, backlog, cost)
6. Integrity status history and transitions
7. Risk-based priority list
"""
from __future__ import annotations

import math
import sqlite3
import warnings
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy import stats

from .config import Config
from .database import month_ends, set_as_of
from .rules import poisson_rate_ci

FACILITY_CLASS_SQL = """CASE WHEN fac.facility_type = 'WELLPAD' THEN 'Onshore wellpad'
                             WHEN fac.is_manned = 1 THEN 'Manned platform'
                             ELSE 'Unmanned platform' END"""


def q(con: sqlite3.Connection, sql: str, params: tuple = ()) -> pd.DataFrame:
    return pd.read_sql_query(sql, con, params=params)


# ---------------------------------------------------------------------------
# 1. Data access
# ---------------------------------------------------------------------------
def well_attributes(con: sqlite3.Connection) -> pd.DataFrame:
    return q(con, f"""
        SELECT w.well_id, w.well_name, w.well_type, w.fluid_type, w.h2s_flag, w.well_status,
               f.field_code, f.location_type, fac.facility_code, fac.is_manned, fac.facility_type,
               {FACILITY_CLASS_SQL} AS facility_class
        FROM well w JOIN field f ON f.field_id = w.field_id
        JOIN facility fac ON fac.facility_id = w.facility_id""")


def valid_readings(con: sqlite3.Connection, cfg: Config, as_of=None) -> pd.DataFrame:
    """Readings that passed the excluding DQ rules, one per annulus and day, with well conditions."""
    set_as_of(con, as_of or cfg.as_of, cfg)
    df = q(con, """
        SELECT v.reading_id, v.annulus_id, a.well_id, a.annulus_name, a.mawop_psi,
               v.reading_date, v.pressure_psi, v.source,
               c.wellhead_temp_f, c.thp_psi, c.is_flowing
        FROM vw_valid_reading v
        JOIN annulus a ON a.annulus_id = v.annulus_id
        LEFT JOIN well_daily_condition c ON c.well_id = a.well_id AND c.condition_date = v.reading_date""")
    df = df.sort_values(["annulus_id", "reading_date", "reading_id"]).drop_duplicates(["annulus_id", "reading_date"])
    df["reading_date"] = pd.to_datetime(df["reading_date"])
    return df.reset_index(drop=True)


def bleed_log(con: sqlite3.Connection) -> pd.DataFrame:
    b = q(con, "SELECT * FROM annulus_bleed_event")
    b["bleed_date"] = pd.to_datetime(b["bleed_date"])
    return b


# ---------------------------------------------------------------------------
# 2. SCP screening: dP = c + phi * P(t-1) + k * dT + delta * dTHP
#    Exponential build-up towards a source Ps with time constant tau gives
#    c = Ps * (1 - e^(-step/tau)), phi = -(1 - e^(-step/tau)), so
#    Ps = -c / phi and tau = -step / ln(1 + phi).
# ---------------------------------------------------------------------------
SCREEN = {"min_ps_psi": 150.0, "max_tau_days": 365.0, "t_phi": -4.0, "t_c": 4.0, "min_delta_thp": 0.3, "t_delta": 4.0}


def _ols(X: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    resid = y - X @ beta
    dof = max(1, len(y) - X.shape[1])
    cov = (resid @ resid / dof) * np.linalg.pinv(X.T @ X)
    se = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    return beta, se, resid


def buildup_pairs(series: pd.DataFrame, bleeds: pd.DataFrame) -> pd.DataFrame:
    """Consecutive reading pairs of one annulus.

    A bleed logged on the day of the earlier reading (bleeds follow the reading)
    turns the pair into a post-bleed rebuild: the start pressure becomes the
    logged end-of-bleed pressure. That rebuild is the strongest SCP signature.
    Pairs with any other bleed in between are not usable.
    """
    s = series.sort_values("reading_date")
    p = s["pressure_psi"].to_numpy()
    pairs = pd.DataFrame({
        "date": s["reading_date"].to_numpy()[1:],
        "prev_date": s["reading_date"].to_numpy()[:-1],
        "p0": p[:-1],
        "p1": p[1:],
        "dT": np.diff(s["wellhead_temp_f"].to_numpy()),
        "dTHP": np.diff(s["thp_psi"].to_numpy()),
    })
    pairs["step"] = (pairs["date"] - pairs["prev_date"]).dt.days
    pairs["post_bleed"] = False
    pairs["bleed_between"] = False
    if len(bleeds):
        b = bleeds.sort_values("bleed_date")
        bd = b["bleed_date"].to_numpy()
        lo = np.searchsorted(bd, pairs["prev_date"].to_numpy(), side="left")
        hi = np.searchsorted(bd, pairs["date"].to_numpy(), side="left")
        n_between = hi - lo
        first = np.clip(lo, 0, len(bd) - 1)
        on_prev = (n_between == 1) & (bd[first] == pairs["prev_date"].to_numpy())
        pairs.loc[on_prev, "p0"] = b["end_psi"].to_numpy()[first[on_prev]]
        pairs["post_bleed"] = on_prev
        pairs["bleed_between"] = (n_between > 0) & ~on_prev
    pairs["dp"] = pairs["p1"] - pairs["p0"]
    # instrument for P0: the logged end-of-bleed pressure (post-bleed pairs) or the
    # start state of the previous contiguous pair (independent of the gauge noise in P0)
    prev_ok = (pairs["prev_date"].to_numpy()[1:] == pairs["date"].to_numpy()[:-1]) & \
              (pairs["step"].to_numpy()[1:] == pairs["step"].to_numpy()[:-1]) & \
              ~pairs["bleed_between"].to_numpy()[:-1]
    z = np.full(len(pairs), np.nan)
    z[1:] = np.where(prev_ok, pairs["p0"].to_numpy()[:-1], np.nan)
    z = np.where(pairs["post_bleed"], pairs["p0"], z)
    pairs["z"] = z
    return pairs


def _iv(X: np.ndarray, Z: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Just-identified instrumental-variable estimate with classical standard errors."""
    zx = Z.T @ X
    if np.linalg.cond(zx) > 1e12:
        return None
    zx_inv = np.linalg.inv(zx)
    beta = zx_inv @ (Z.T @ y)
    resid = y - X @ beta
    dof = max(1, len(y) - X.shape[1])
    cov = (resid @ resid / dof) * zx_inv @ (Z.T @ Z) @ zx_inv.T
    se = np.sqrt(np.clip(np.diag(cov), 1e-12, None))
    return beta, se, resid


def fit_buildup(pairs: pd.DataFrame, step: int, min_pairs: int) -> dict | None:
    """Fit dP = c + phi*P0 + k*dT + delta*dTHP on usable pairs.

    P0 carries gauge noise, so plain least squares drifts towards phi = -1
    for any flat, noisy series (errors in variables). The previous pressure
    state is therefore instrumented by the state one step earlier (or by the
    logged end-of-bleed pressure for post-bleed pairs). A flat series gives a
    weak instrument and no significant phi, so only real build-up dynamics
    (post-bleed rebuilds, onset ramps) produce a signature.
    """
    use = pairs[(pairs["step"] == step) & ~pairs["bleed_between"]].dropna(subset=["p0", "z", "dp", "dT", "dTHP"])
    if len(use) < min_pairs or use["p0"].std() < 1e-6:
        return None
    X = np.column_stack([np.ones(len(use)), use["p0"], use["dT"], use["dTHP"]])
    Z = np.column_stack([np.ones(len(use)), use["z"], use["dT"], use["dTHP"]])
    y = use["dp"].to_numpy()
    est = _iv(X, Z, y)
    if est is None:
        return None
    beta, se, resid = est
    mad = np.median(np.abs(resid - np.median(resid))) * 1.4826 + 1e-6
    keep = np.abs(resid - np.median(resid)) < 5 * mad  # drop unlogged bleeds / glitches
    if keep.sum() >= min_pairs and keep.sum() < len(y):
        est = _iv(X[keep], Z[keep], y[keep])
        if est is None:
            return None
        beta, se, resid = est
    c, phi, k, delta = beta
    tvals = beta / se
    ps = -c / phi if phi < 0 else np.nan
    tau = -step / math.log(1 + phi) if -1 < phi < 0 else np.nan
    return {"n_pairs": int(keep.sum()), "n_post_bleed": int(use["post_bleed"].sum()),
            "median_psi": float(np.median(use["p0"])), "c": c, "phi": phi, "k_thermal": k, "delta_thp": delta,
            "t_c": tvals[0], "t_phi": tvals[1], "t_k": tvals[2], "t_delta": tvals[3],
            "ps_hat": ps, "tau_hat": tau}


def _flag(fit: dict | None, annulus_name: str) -> str | None:
    """Return the SCP signature found in a fit, or None.

    REBUILD       : significant build-up towards a source of at least 150 psi
    COMMUNICATION : A-annulus pressure follows tubing head pressure (tubing leak)
    """
    if fit is None:
        return None
    if (fit["ps_hat"] >= SCREEN["min_ps_psi"] and fit["tau_hat"] <= SCREEN["max_tau_days"]
            and fit["t_phi"] <= SCREEN["t_phi"] and fit["t_c"] >= SCREEN["t_c"]):
        return "REBUILD"
    if (annulus_name == "A" and fit["delta_thp"] >= SCREEN["min_delta_thp"] and fit["t_delta"] >= SCREEN["t_delta"]
            and fit["median_psi"] >= SCREEN["min_ps_psi"]):
        return "COMMUNICATION"
    return None


def scp_screen(con: sqlite3.Connection, cfg: Config, readings: pd.DataFrame | None = None,
               rolling: bool = True) -> pd.DataFrame:
    """Per-annulus build-up model on the full window plus the first month-end flag (trailing window)."""
    rd = readings if readings is not None else valid_readings(con, cfg)
    bl = bleed_log(con)
    ends = month_ends(cfg)
    rows = []
    for aid, s in rd.groupby("annulus_id", sort=True):
        manual = (s["source"] == "MANUAL").mean() > 0.5
        step, min_pairs, window = (7, 12, 182) if manual else (1, 45, 90)
        name = s["annulus_name"].iloc[0]
        pairs = buildup_pairs(s, bl[bl["annulus_id"] == aid])
        row = {"annulus_id": aid, "well_id": int(s["well_id"].iloc[0]), "annulus_name": name,
               "mawop_psi": float(s["mawop_psi"].iloc[0]), "series": "MANUAL" if manual else "SCADA",
               "max_valid_psi": float(s["pressure_psi"].max()), "latest_psi": float(s["pressure_psi"].iloc[-1])}
        flags = {}
        last_fit = None
        if rolling:
            for m in ends:  # trailing window ending at each month end
                w = pairs[(pairs["date"] <= m) & (pairs["date"] > m - pd.Timedelta(days=window))]
                fit = fit_buildup(w, step, min_pairs)
                flags[m] = _flag(fit, name)
                if m == ends[-1]:
                    last_fit = fit
        flagged = [m for m, f in flags.items() if f]
        row["first_flag_month_end"] = flagged[0] if flagged else None
        row["months_flagged"] = len(flagged)
        row["signature"] = flags[flagged[0]] if flagged else None
        row["trend_flag"] = bool(flagged)                       # SCP seen in any window
        row["current_flag"] = bool(flags.get(ends[-1])) if flags else False
        # Ps and tau from the latest window that showed a signature (else the full period)
        ref = flagged[-1] if flagged else None
        fit = (fit_buildup(pairs[(pairs["date"] <= ref) & (pairs["date"] > ref - pd.Timedelta(days=window))],
                           step, min_pairs) if ref is not None else fit_buildup(pairs, step, min_pairs))
        row.update(fit or {})
        row["current_fit_ps_hat"] = (last_fit or {}).get("ps_hat", np.nan)
        rows.append(row)
    out = pd.DataFrame(rows)
    out["projected_pct_of_mawop"] = out["ps_hat"] / out["mawop_psi"]
    return out


def diagnostic_summary(con: sqlite3.Connection) -> pd.DataFrame:
    """Per annulus: number of 24-h tests, any SCP result, first SCP date, any inconclusive."""
    d = q(con, """SELECT annulus_id, bleed_date, diagnosis FROM annulus_bleed_event WHERE is_diagnostic = 1""")
    if d.empty:
        return pd.DataFrame(columns=["annulus_id", "n_diag", "diag_scp", "first_scp_diag", "diag_inconclusive"])
    g = d.groupby("annulus_id")
    out = pd.DataFrame({
        "n_diag": g.size(),
        "diag_scp": g["diagnosis"].apply(lambda s: (s == "SCP").any()),
        "diag_inconclusive_only": g["diagnosis"].apply(lambda s: (s == "INCONCLUSIVE").any() and not (s == "SCP").any()),
        "first_scp_diag": d[d["diagnosis"] == "SCP"].groupby("annulus_id")["bleed_date"].min(),
    }).reset_index()
    out["first_scp_diag"] = pd.to_datetime(out["first_scp_diag"])
    return out


def _metrics(pred: pd.Series, truth: pd.Series) -> dict:
    tp = int((pred & truth).sum())
    fp = int((pred & ~truth).sum())
    fn = int((~pred & truth).sum())
    tn = int((~pred & ~truth).sum())
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else float("nan")
    return {"TP": tp, "FP": fp, "FN": fn, "TN": tn, "precision": prec, "recall": rec, "F1": f1}


def compare_scp_methods(screen: pd.DataFrame, diag: pd.DataFrame, truth: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Annulus-level comparison against the synthetic ground truth (validation only)."""
    m = screen.merge(diag, on="annulus_id", how="left").merge(
        truth[["annulus_id", "true_scp", "scp_onset_date"]], on="annulus_id", how="left")
    m["diag_scp"] = m["diag_scp"].astype("boolean").fillna(False).astype(bool)
    m["true_scp"] = m["true_scp"].astype(bool)
    methods = {
        "24-h bleed-down/build-up test": m["diag_scp"],
        "SCADA build-up model": m["trend_flag"].astype(bool),
        "Either method": m["diag_scp"] | m["trend_flag"].astype(bool),
    }
    table = pd.DataFrame([{"method": k, **_metrics(v, m["true_scp"])} for k, v in methods.items()])
    return table, m


def detection_lead_time(merged: pd.DataFrame) -> pd.DataFrame:
    """For SCP that started inside the window: days from onset to first flag by each method."""
    x = merged[merged["true_scp"] & merged["scp_onset_date"].notna()].copy()
    x["scp_onset_date"] = pd.to_datetime(x["scp_onset_date"])
    x = x[x["scp_onset_date"] > x["scp_onset_date"].min()]  # exclude SCP present before the window
    x["days_to_trend_flag"] = (pd.to_datetime(x["first_flag_month_end"]) - x["scp_onset_date"]).dt.days
    x["days_to_test_flag"] = (x["first_scp_diag"] - x["scp_onset_date"]).dt.days
    return x[["annulus_id", "annulus_name", "scp_onset_date", "first_flag_month_end", "first_scp_diag",
              "days_to_trend_flag", "days_to_test_flag", "tau_hat", "ps_hat"]]


# ---------------------------------------------------------------------------
# 3. Barrier tests: compliance and leading indicator
# ---------------------------------------------------------------------------
def scheduled_tests(con: sqlite3.Connection, cfg: Config) -> pd.DataFrame:
    t = q(con, f"""
        SELECT t.*, be.element_type, be.envelope, be.manufacturer, w.well_name, f.location_type,
               {FACILITY_CLASS_SQL} AS facility_class
        FROM integrity_test t
        JOIN barrier_element be ON be.element_id = t.element_id
        JOIN well w ON w.well_id = be.well_id
        JOIN field f ON f.field_id = w.field_id
        JOIN facility fac ON fac.facility_id = w.facility_id
        WHERE NOT EXISTS (SELECT 1 FROM dq_exception e
                          WHERE e.table_name = 'integrity_test' AND e.record_id = t.test_id
                            AND e.rule_id IN ('DQ11','DQ12'))""")
    for c in ("test_date", "due_date"):
        t[c] = pd.to_datetime(t[c])
    return t


def compliance_kpis(tests: pd.DataFrame, cfg: Config) -> dict[str, pd.DataFrame | dict]:
    grace = cfg.barrier_tests["on_time_grace_days"]
    s = tests[(tests["is_scheduled"] == 1) & (tests["test_date"] >= cfg.start) & (tests["test_date"] <= cfg.as_of)].copy()
    s["days_late"] = (s["test_date"] - s["due_date"]).dt.days.clip(lower=0)
    s["on_time"] = s["days_late"] <= grace
    by_class = s.groupby("facility_class").agg(tests=("test_id", "size"), on_time=("on_time", "sum"),
                                               median_days_late_if_late=("days_late", lambda x: x[x > 0].median()))
    by_class["on_time_pct"] = 100 * by_class["on_time"] / by_class["tests"]
    by_type = s.groupby("element_type").agg(tests=("test_id", "size"), on_time=("on_time", "sum"))
    by_type["on_time_pct"] = 100 * by_type["on_time"] / by_type["tests"]
    ct = pd.crosstab(s["facility_class"], s["on_time"])
    chi2, p, dof, _ = stats.chi2_contingency(ct)
    return {"tests": s, "by_class": by_class.reset_index(), "by_type": by_type.reset_index(),
            "chi2": {"chi2": chi2, "dof": dof, "p_value": p}, "overall_on_time_pct": 100 * s["on_time"].mean()}


def leading_indicator(tests: pd.DataFrame, cfg: Config) -> dict:
    """Does a PASS with leak > x% of acceptance predict a FAIL at the next test?"""
    ratio = cfg.barrier_tests["leading_indicator_ratio"]
    acc = np.where(tests["leak_unit"] == "SCF_MIN", 15.0, 400.0)
    t = tests.assign(leak_ratio=tests["leak_rate"] / acc).sort_values(["element_id", "test_date"])
    t["next_result"] = t.groupby("element_id")["result"].shift(-1)
    pairs = t[(t["result"] == "PASS") & t["next_result"].notna()]
    watch = pairs["leak_ratio"] > ratio
    fail = pairs["next_result"] == "FAIL"
    table = pd.crosstab(watch.rename("watch_item"), fail.rename("next_test_fail"))
    a, b = int((watch & fail).sum()), int((watch & ~fail).sum())
    c, d = int((~watch & fail).sum()), int((~watch & ~fail).sum())
    rr = (a / (a + b)) / (c / (c + d)) if (a + b) and c else float("nan")
    _, p = stats.fisher_exact([[a, b], [c, d]])
    se = math.sqrt(1 / a - 1 / (a + b) + 1 / c - 1 / (c + d)) if a and c else float("nan")
    return {"table": table, "p_fail_given_watch": a / (a + b) if a + b else float("nan"),
            "p_fail_given_normal": c / (c + d), "relative_risk": rr,
            "rr_ci": (rr * math.exp(-1.96 * se), rr * math.exp(1.96 * se)) if se == se else (float("nan"),) * 2,
            "fisher_p": p, "share_of_failures_preceded_by_watch": a / (a + c) if a + c else float("nan")}


# ---------------------------------------------------------------------------
# 4. Reliability
# ---------------------------------------------------------------------------
def element_lifecycles(con: sqlite3.Connection, cfg: Config, tests: pd.DataFrame | None = None) -> pd.DataFrame:
    """One row per element at risk in the window, in years since installation.

    entry  = age when the element enters observation (left truncation)
    lower  = age at the last PASS (before the failure, or the last PASS at all if no failure)
    upper  = age at the failing test (inf if no failure was found)

    A barrier element is only known to work at its last passing test. Censoring at
    the reporting date instead would treat hidden failures as survival and make
    sites with longer test intervals look more reliable than they are.
    """
    tests = tests if tests is not None else scheduled_tests(con, cfg)
    e = q(con, """
        SELECT be.element_id, be.element_type, be.manufacturer, be.install_date, be.removed_date,
               w.h2s_flag, CASE WHEN f.location_type = 'OFFSHORE' THEN 1 ELSE 0 END AS offshore, f.field_code
        FROM barrier_element be JOIN well w ON w.well_id = be.well_id JOIN field f ON f.field_id = w.field_id""")
    e["install_date"] = pd.to_datetime(e["install_date"])
    e["removed_date"] = pd.to_datetime(e["removed_date"])
    start, end = cfg.start, cfg.as_of
    e = e[e["install_date"] <= end]
    yrs = lambda d: (d - e["install_date"]).dt.days / 365.25  # noqa: E731
    e["entry"] = yrs(e["install_date"].clip(lower=start))
    t = tests[tests["test_date"] <= end]
    first_fail = t[t["result"] == "FAIL"].groupby("element_id")["test_date"].min()
    e["fail_date"] = e["element_id"].map(first_fail)
    passes = t[t["result"] == "PASS"][["element_id", "test_date"]]
    lp = passes.merge(e[["element_id", "fail_date"]], on="element_id")
    lp = lp[lp["fail_date"].isna() | (lp["test_date"] < lp["fail_date"])]
    e["last_pass"] = e["element_id"].map(lp.groupby("element_id")["test_date"].max())
    e["event"] = e["fail_date"].notna().astype(int)
    e["upper"] = np.where(e["event"] == 1, yrs(e["fail_date"]), np.inf)
    e["lower"] = yrs(e["last_pass"].fillna(e["install_date"]))
    e["lower"] = np.maximum(np.maximum(e["lower"], e["entry"]), 1e-3)
    e["upper"] = np.where(e["event"] == 1, np.maximum(e["upper"], e["lower"] + 1e-3), e["upper"])
    e["duration"] = np.where(e["event"] == 1, e["upper"], e["lower"])  # detection-time approximation (KM)
    observed_until = e["fail_date"].where(e["event"] == 1, e["last_pass"])
    e["exposure_years"] = ((observed_until - e["install_date"].clip(lower=start)).dt.days / 365.25).clip(lower=0)
    e["exposure_years"] = e["exposure_years"].fillna(0.0)
    e = e[(e["duration"] > e["entry"]) | (e["event"] == 1)]  # observed at risk inside the window
    return e.reset_index(drop=True)


def failure_rates(life: pd.DataFrame, by: list[str]) -> pd.DataFrame:
    g = life.groupby(by).agg(elements=("element_id", "size"), failures=("event", "sum"),
                             exposure_years=("exposure_years", "sum")).reset_index()
    g["rate_per_100_element_years"] = 100 * g["failures"] / g["exposure_years"]
    lo, hi = poisson_rate_ci(g["failures"].to_numpy(), g["exposure_years"].to_numpy())
    g["ci_low"], g["ci_high"] = 100 * lo, 100 * hi
    return g


def rate_ratio(life: pd.DataFrame, mask_a: pd.Series, mask_b: pd.Series) -> dict:
    """Crude rate ratio a/b with an exact conditional (binomial) confidence interval."""
    ka, ea = life.loc[mask_a, "event"].sum(), life.loc[mask_a, "exposure_years"].sum()
    kb, eb = life.loc[mask_b, "event"].sum(), life.loc[mask_b, "exposure_years"].sum()
    rr = (ka / ea) / (kb / eb)
    n = ka + kb
    lo_p = stats.beta.ppf(0.025, ka, kb + 1) if ka > 0 else 0.0
    hi_p = stats.beta.ppf(0.975, ka + 1, kb)
    to_rr = lambda p: (p / (1 - p)) * (eb / ea)  # noqa: E731
    p_val = stats.binomtest(int(ka), int(n), ea / (ea + eb)).pvalue
    return {"rate_ratio": rr, "ci_low": to_rr(lo_p), "ci_high": to_rr(hi_p), "p_value": p_val,
            "events_a": int(ka), "events_b": int(kb), "exposure_a": ea, "exposure_b": eb}


def kaplan_meier(life: pd.DataFrame, group: str = "element_type") -> dict:
    from lifelines import KaplanMeierFitter

    out = {}
    for g, d in life.groupby(group):
        kmf = KaplanMeierFitter(label=str(g))
        kmf.fit(d["duration"], event_observed=d["event"], entry=d["entry"])
        out[g] = kmf
    return out


def _design(life: pd.DataFrame) -> pd.DataFrame:
    X = pd.DataFrame({
        "lower": life["lower"], "upper": life["upper"], "entry": life["entry"],
        "vendor_B": (life["manufacturer"] == "Vendor B").astype(float),
        "vendor_C": (life["manufacturer"] == "Vendor C").astype(float),
        "h2s": life["h2s_flag"].astype(float),
        "offshore": life["offshore"].astype(float),
    })
    for et in ("SCSSV", "LMV", "UMV", "PWV"):  # reference: AAV
        X[f"type_{et}"] = (life["element_type"] == et).astype(float)
    return X


def weibull_aft(life: pd.DataFrame):
    """Weibull accelerated failure time model, interval censored, left truncated.

    exp(coef) of a lambda_ covariate is a time ratio: < 1 means shorter life.
    """
    from lifelines import WeibullAFTFitter

    X = _design(life)
    wf = WeibullAFTFitter()
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        wf.fit_interval_censoring(X, lower_bound_col="lower", upper_bound_col="upper", entry_col="entry")
    s = wf.summary.loc["lambda_"].drop(index="Intercept")
    table = pd.DataFrame({
        "time_ratio": np.exp(s["coef"]),
        "ci_low": np.exp(s["coef lower 95%"]),
        "ci_high": np.exp(s["coef upper 95%"]),
        "p_value": s["p"],
    })
    return wf, table


def prob_fail_next_year(wf, life_rows: pd.DataFrame, age_years: np.ndarray) -> np.ndarray:
    """P(failure within 12 months | survived to the current age) from the fitted AFT model."""
    X = _design(life_rows)
    p = wf.params_
    lam = np.exp(p[("lambda_", "Intercept")] + sum(p[("lambda_", c)] * X[c] for c in p["lambda_"].index
                                                    if c != "Intercept"))
    rho = np.exp(p[("rho_", "Intercept")])
    S = lambda t: np.exp(-((t / lam) ** rho))  # noqa: E731
    a = np.asarray(age_years, dtype=float)
    return (1 - S(a + 1.0) / S(a)).to_numpy()


def critical_valve_pfail(con: sqlite3.Connection, cfg: Config, wf, life: pd.DataFrame) -> pd.DataFrame:
    """P(failure within 12 months) for SCSSV and LMV in service and not already failed at the as-of date."""
    set_as_of(con, cfg.as_of, cfg)
    act = q(con, """SELECT c.element_id, c.well_id, c.element_type FROM vw_test_compliance c
                    WHERE c.element_type IN ('SCSSV','LMV') AND c.awaiting_repair = 0""")
    rows = life[life["element_id"].isin(act["element_id"])].copy()
    age = (cfg.as_of - rows["install_date"]).dt.days / 365.25
    rows["p_fail_12m"] = prob_fail_next_year(wf, rows, age.to_numpy())
    rows["age_years"] = age
    return rows.merge(act[["element_id", "well_id"]], on="element_id")[
        ["element_id", "well_id", "element_type", "manufacturer", "age_years", "p_fail_12m"]]


# ---------------------------------------------------------------------------
# 5. Anomaly management
# ---------------------------------------------------------------------------
def anomalies(con: sqlite3.Connection) -> pd.DataFrame:
    a = q(con, """
        SELECT an.*, w.well_name, f.location_type, be.element_type, ann.annulus_name
        FROM anomaly an JOIN well w ON w.well_id = an.well_id JOIN field f ON f.field_id = w.field_id
        LEFT JOIN barrier_element be ON be.element_id = an.element_id
        LEFT JOIN annulus ann ON ann.annulus_id = an.annulus_id""")
    for c in ("detected_date", "closed_date"):
        a[c] = pd.to_datetime(a[c])
    return a


def time_to_repair(an: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    """Kaplan-Meier median days from detection to closure; open items are censored."""
    from lifelines import KaplanMeierFitter
    from lifelines.utils import median_survival_times

    f = an[(an["anomaly_type"] == "BARRIER_ELEMENT_FAILURE") & (an["detected_date"] >= cfg.start)].copy()
    f["closed"] = f["closed_date"].notna() & (f["closed_date"] <= cfg.as_of)
    f["days"] = (f["closed_date"].where(f["closed"], cfg.as_of) - f["detected_date"]).dt.days.clip(lower=0.5)
    rows = []
    for (loc, et), d in f.groupby(["location_type", "element_type"]):
        kmf = KaplanMeierFitter().fit(d["days"], d["closed"])
        ci = median_survival_times(kmf.confidence_interval_)
        rows.append({"location_type": loc, "element_type": et, "failures": len(d), "still_open": int((~d["closed"]).sum()),
                     "median_days": kmf.median_survival_time_, "ci_low": float(ci.iloc[0, 0]),
                     "ci_high": float(ci.iloc[0, 1])})
    return pd.DataFrame(rows)


def backlog_by_month(an: pd.DataFrame, cfg: Config) -> pd.DataFrame:
    rows = []
    for m in month_ends(cfg):
        open_ = an[(an["detected_date"] <= m) & (an["closed_date"].isna() | (an["closed_date"] > m))]
        row = {"month_end": m}
        row.update(open_.groupby("anomaly_type").size().to_dict())
        rows.append(row)
    return pd.DataFrame(rows).fillna(0)


def work_order_costs(con: sqlite3.Connection) -> pd.DataFrame:
    return q(con, """
        SELECT wo.wo_type, f.location_type, COUNT(*) AS work_orders,
               SUM(CASE WHEN wo.wo_status = 'COMPLETED' THEN 1 ELSE 0 END) AS completed,
               ROUND(SUM(COALESCE(wo.cost_usd, 0)) / 1e6, 2) AS cost_musd
        FROM work_order wo JOIN anomaly an ON an.anomaly_id = wo.anomaly_id
        JOIN well w ON w.well_id = an.well_id JOIN field f ON f.field_id = w.field_id
        GROUP BY wo.wo_type, f.location_type ORDER BY cost_musd DESC""")


# ---------------------------------------------------------------------------
# 6. Integrity status history
# ---------------------------------------------------------------------------
def status_history(con: sqlite3.Connection) -> pd.DataFrame:
    s = q(con, """SELECT s.*, f.field_code, f.location_type FROM well_integrity_status s
                  JOIN well w ON w.well_id = s.well_id JOIN field f ON f.field_id = w.field_id""")
    s["status_date"] = pd.to_datetime(s["status_date"])
    return s


def transition_matrix(hist: pd.DataFrame) -> pd.DataFrame:
    order = ["GREEN", "YELLOW", "ORANGE", "RED"]
    h = hist.sort_values(["well_id", "status_date"])
    h["next"] = h.groupby("well_id")["category"].shift(-1)
    t = pd.crosstab(h["category"], h["next"], normalize="index").reindex(index=order, columns=order).fillna(0)
    return (100 * t).round(1)


# ---------------------------------------------------------------------------
# 7. Risk-based priority list
# ---------------------------------------------------------------------------
@dataclass
class RiskInputs:
    wells: pd.DataFrame
    status: pd.DataFrame
    latest: pd.DataFrame
    open_anoms: pd.DataFrame
    compliance: pd.DataFrame
    screen: pd.DataFrame
    diag: pd.DataFrame
    pfail: pd.DataFrame


def risk_ranking(ri: RiskInputs, cfg: Config) -> pd.DataFrame:
    r = cfg.risk
    pc = cfg.pressure
    w = ri.wells.merge(ri.status[["well_id", "category", "rule_code", "rationale"]], on="well_id", how="left")
    gas = (w["fluid_type"] == "GAS") | (w["well_type"] == "GAS_INJECTOR")
    w["consequence"] = (1 + (w["location_type"] == "OFFSHORE").astype(int) + w["is_manned"].astype(int)
                        + gas.astype(int) + w["h2s_flag"].astype(int)).clip(upper=5)

    lt = ri.latest.assign(ratio=ri.latest["pressure_psi"] / ri.latest["mawop_psi"])
    max_ratio = lt.groupby("well_id")["ratio"].max()
    max_psi = lt.groupby("well_id")["pressure_psi"].max()
    br = ri.open_anoms[ri.open_anoms["severity"].isin(["MEDIUM", "HIGH"]) &
                       ri.open_anoms["anomaly_type"].isin(["BARRIER_ELEMENT_FAILURE", "SUSTAINED_CASING_PRESSURE"])]
    n_env = br.groupby("well_id")["envelope"].nunique()
    scp_open = ri.open_anoms[ri.open_anoms["anomaly_type"] == "SUSTAINED_CASING_PRESSURE"].groupby("well_id").size()
    low_open = ri.open_anoms[ri.open_anoms["severity"] == "LOW"].groupby("well_id").size()
    overdue = ri.compliance.groupby("well_id")["is_overdue"].sum()
    scr = ri.screen.merge(ri.diag[["annulus_id", "diag_scp"]], on="annulus_id", how="left")
    scr["diag_scp"] = scr["diag_scp"].astype("boolean").fillna(False).astype(bool)
    # only signatures present in the latest window count: a remediated annulus must not keep its old projection
    now = scr[scr["current_flag"].astype(bool)]
    proj = now[now["current_fit_ps_hat"] / now["mawop_psi"] > 1.0].groupby("well_id")["annulus_name"].apply(
        lambda s: ", ".join(sorted(s)))
    undiag = now[~now["diag_scp"]].groupby("well_id")["annulus_name"].apply(lambda s: ", ".join(sorted(s)))
    pf = ri.pfail.groupby("well_id")["p_fail_12m"].max()
    pf_el = ri.pfail.sort_values("p_fail_12m").groupby("well_id")["element_type"].last()

    def level(row) -> tuple[int, str, str]:
        wid = row.well_id
        ratio = max_ratio.get(wid, np.nan)
        if ratio > 1 or n_env.get(wid, 0) >= 2:
            if ratio > 1:
                return 5, f"Annulus at {ratio:.0%} of MAWOP", "Bleed down now, confirm source, consider shut-in; raise MOC"
            return 5, "Breach in both barrier envelopes", "Secure the well (shut-in), restore one envelope before restart"
        if n_env.get(wid, 0) == 1:
            why = str(row.rationale).replace(" envelope:", " envelope breached:")
            if "SCP" in why and "failure" not in why:
                return 4, why, "Review the SCP management plan; schedule remediation or approve continued operation (MOC)"
            return 4, why, "Expedite the repair work order; set a risk-assessed deadline"
        if wid in proj.index:
            return 4, f"SCP model projects {proj[wid]}-annulus above MAWOP", \
                "Run a diagnostic test and plan remediation before pressure reaches MAWOP"
        if ratio > pc["approach_ratio_of_mawop"]:
            return 3, f"Annulus at {ratio:.0%} of MAWOP", "Increase monitoring; prepare bleed and diagnostic plan"
        if scp_open.get(wid, 0) or wid in undiag.index:
            why = "Confirmed SCP within limits" if scp_open.get(wid, 0) else f"Trend model indicates SCP on {undiag[wid]}-annulus"
            return 3, why, "Run or repeat the bleed-down/build-up test; review the SCP management plan"
        if pf.get(wid, 0) >= r["critical_failure_probability"]:
            return 3, f"{pf_el[wid]} P(failure in 12 months) = {pf[wid]:.0%}", \
                "Bring the next test forward; stage a replacement valve"
        if overdue.get(wid, 0) or max_psi.get(wid, 0) > pc["monitor_threshold_psi"] or low_open.get(wid, 0):
            what = ("overdue test" if overdue.get(wid, 0) else
                    "annulus above 100 psi" if max_psi.get(wid, 0) > pc["monitor_threshold_psi"] else "leak-rate watch item")
            return 2, what.capitalize(), "Close the item at the next planned visit"
        return 1, "No driver", "Routine monitoring"

    lv = w.apply(level, axis=1, result_type="expand")
    w["likelihood"], w["driver"], w["recommended_action"] = lv[0], lv[1], lv[2]
    w["risk_score"] = w["likelihood"] * w["consequence"]
    bands = r["priority_bands"]
    w["priority"] = np.select(
        [w["risk_score"] >= bands["VERY_HIGH"], w["risk_score"] >= bands["HIGH"], w["risk_score"] >= bands["MEDIUM"]],
        ["VERY HIGH", "HIGH", "MEDIUM"], default="LOW")
    w["max_pct_of_mawop"] = w["well_id"].map(max_ratio)
    w["p_fail_12m_max"] = w["well_id"].map(pf)
    return w.sort_values(["risk_score", "likelihood", "max_pct_of_mawop"], ascending=False).reset_index(drop=True)
