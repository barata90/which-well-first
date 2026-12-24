"""What the Alberta register says once its own defects are set aside."""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd
from lifelines import KaplanMeierFitter
from lifelines.statistics import multivariate_logrank_test

YEAR = 365.25
# From 2000 to 2002 more than half of the serious cases were typed in on the day they were closed: no repair time to be had.
FIRST_YEAR = 2003
PERIODS = ((2003, 2007), (2008, 2012), (2013, 2017), (2018, 2022), (2023, 2026))  # year reported
REPAIRS = ["CEMENT SQUEEZE", "CEMENTED LINER", "CASING REPLACED", "PACKER", "BRIDGE PLUG", "CASING PATCH"]
DEPTH_CLASSES = ((0, 10), (10, 300), (300, 1000), (1000, 9999))  # metres below the rig floor
IN_THE_PIPE = ("CASING FAILURE", "WELLHEAD SEAL")  # vent-flow cases that were closed as a leak in the well itself
WATER, ROCK = 9.8, 22.6  # kPa per metre of depth: a column of water, and the weight of the rock above
PER_METRE = (0, 1, 2, 5, WATER, ROCK, np.inf)


def load_cases(con: sqlite3.Connection) -> pd.DataFrame:
    """Every case except typing errors. ``dates_usable`` is false where the data questions found the dates wanting."""
    sql = """SELECT c.*, w.well_ref, w.status AS well_status, w.drilled_on FROM integrity_case c JOIN well w ON w.well_id = c.well_id"""
    c = pd.read_sql_query(sql, con)
    for k in ("detected_on", "reported_on", "closed_on", "drilled_on"):
        c[k] = pd.to_datetime(c[k])
    bad = pd.read_sql_query("SELECT source_id, source_row FROM dq_finding WHERE rule_id IN ('P03', 'P04', 'P09')", con)
    key = pd.MultiIndex.from_frame(bad[["source_id", "source_row"]])
    c["dates_usable"] = ~pd.MultiIndex.from_frame(c[["source_id", "source_row"]]).isin(key)
    return c[c.resolution_code != "ENTRY ERROR"].reset_index(drop=True)


def _as_of(con: sqlite3.Connection) -> pd.Timestamp:
    return pd.Timestamp(con.execute("SELECT as_of_date FROM report_param").fetchone()[0])


def _km(days: pd.Series, closed: pd.Series) -> KaplanMeierFitter:
    return KaplanMeierFitter().fit(days, closed)


def _at(km: KaplanMeierFitter, day: float) -> tuple[float, float, float]:
    """Survival and its 95% interval at a day."""
    ci = km.confidence_interval_survival_function_
    i = max(0, ci.index.searchsorted(day, side="right") - 1)
    return float(km.predict(day)), float(ci.iloc[i, 0]), float(ci.iloc[i, 1])


def time_to_close(c: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """Serious vent-flow and gas-migration cases: how long until they were closed, by year reported (Kaplan-Meier)."""
    s = c[(c.severity == "SERIOUS") & c.dates_usable].copy()
    s["days"] = (s.closed_on.fillna(as_of) - s.reported_on).dt.days
    rows = []
    for a, b in PERIODS:
        g = s[s.reported_on.dt.year.between(a, b)]
        km = _km(g.days, g.closed_on.notna())
        lo, hi = _median_ci(km)
        p90, p90lo, p90hi = _at(km, 90)
        rows.append(
            {
                "reported": f"{a}-{b}",
                "cases": len(g),
                "median_days": float(km.median_survival_time_),
                "median_lo": lo,
                "median_hi": hi,
                "open_after_90d": p90,
                "open_90d_lo": p90lo,
                "open_90d_hi": p90hi,
                "open_after_1y": _at(km, YEAR)[0],
            }
        )
    return pd.DataFrame(rows)


def _median_ci(km: KaplanMeierFitter) -> tuple[float | None, float | None]:
    """95% interval of the median. None where the curve has not come down that far yet."""
    ci = km.confidence_interval_survival_function_
    low, high = ci.iloc[:, 0], ci.iloc[:, 1]
    first = low.index[low <= 0.5]
    last = high.index[high <= 0.5]
    return (float(first[0]) if len(first) else None, float(last[0]) if len(last) else None)


def open_stock(c: pd.DataFrame, as_of: pd.Timestamp, first: int = FIRST_YEAR) -> pd.DataFrame:
    """Serious cases waiting at each year end. A case closed without a date is left out, because nobody knows when it left."""
    s = c[(c.severity == "SERIOUS") & (c.closed_on.notna() | (c.resolution_code == "NONE"))]
    ends = [pd.Timestamp(y, 12, 31) for y in range(first, as_of.year)] + [as_of]
    waiting = [int(((s.reported_on <= e) & (s.closed_on.isna() | (s.closed_on > e))).sum()) for e in ends]
    return pd.DataFrame({"date": [e.date().isoformat() for e in ends], "open": waiting})


def same_day(c: pd.DataFrame) -> dict:
    """Serious cases reported and closed on one day, before and after the habit changed."""
    s = c[(c.severity == "SERIOUS") & c.dates_usable]
    in_one_day, year = s.closed_on == s.reported_on, s.reported_on.dt.year
    before, after = in_one_day[year.between(2000, FIRST_YEAR - 1)], in_one_day[year >= FIRST_YEAR]
    return {"first_year": FIRST_YEAR, "share_before": float(before.mean()), "share_since": float(after.mean())}


def _repairs(c: pd.DataFrame, as_of: pd.Timestamp) -> pd.DataFrame:
    """Casing repairs with the days until the same well reports another casing failure, or until today."""
    f = c[c.case_type == "CASING FAILURE"].sort_values(["well_id", "detected_on"])
    found = {w: g.detected_on.to_numpy() for w, g in f.groupby("well_id")}
    r = f[f.resolution_code.isin(REPAIRS) & f.dates_usable & f.closed_on.notna()].copy()

    def next_failure(row) -> pd.Timestamp:
        later = found[row.well_id][found[row.well_id] > np.datetime64(row.closed_on)]
        return pd.Timestamp(later[0]) if len(later) else pd.NaT

    r["again"] = pd.to_datetime([next_failure(x) for x in r.itertuples()])
    r["days"], r["event"] = (r.again.fillna(as_of) - r.closed_on).dt.days, r.again.notna()
    return r


def _again_within_5y(g: pd.DataFrame) -> dict:
    s, lo, hi = _at(_km(g.days, g.event), 5 * YEAR)
    return {"repairs": len(g), "failed_again": int(g.event.sum()), "within_5y": 1 - s, "lo": 1 - hi, "hi": 1 - lo}


def repair_durability(c: pd.DataFrame, as_of: pd.Timestamp) -> tuple[pd.DataFrame, float]:
    """After a casing repair, how often does the same well report another casing failure within five years?"""
    r = _repairs(c, as_of)
    rows = [{"repair": code, **_again_within_5y(r[r.resolution_code == code])} for code in REPAIRS]
    p = float(multivariate_logrank_test(r.days, r.resolution_code, r.event).p_value)
    return pd.DataFrame(rows).sort_values("within_5y").reset_index(drop=True), p


def patch_or_cement(c: pd.DataFrame, as_of: pd.Timestamp) -> dict[str, list[dict]]:
    """The two commonest repairs of a hole, side by side: by depth, and by the period in which the repair was made."""
    r = _repairs(c, as_of)
    pair = {"patch": r[r.resolution_code == "CASING PATCH"], "cement": r[r.resolution_code == "CEMENT SQUEEZE"]}
    by_depth = [
        {"from_m": a, "to_m": b} | {k: _again_within_5y(g[(g.depth_m > a) & (g.depth_m <= b)]) for k, g in pair.items()}
        for a, b in DEPTH_CLASSES
    ]
    by_period = [
        {"repaired": f"{a}-{b}"} | {k: _again_within_5y(g[g.closed_on.dt.year.between(a, b)]) for k, g in pair.items()}
        for a, b in ((2000, 2006), (2007, 2012), (2013, 2018), (2019, 2026))
    ]
    return {"by_depth": by_depth, "by_period": by_period}


def _wilson(hits: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% interval of a share. Behaves near zero and in small groups, where the textbook formula does not."""
    share, spread = hits / n, z * z / n
    middle, half = share + spread / 2, z * np.sqrt(share * (1 - share) / n + spread / (4 * n))
    return float((middle - half) / (1 + spread)), float((middle + half) / (1 + spread))


def rock_or_pipe(c: pd.DataFrame) -> dict:
    """Does a leak sit in the rock or in the pipe? The pressure per metre of depth gives a hint.

    Rock can hold back about as much pressure as it weighs, 22.6 kPa for each metre. A vent that shows more is not fed by
    the rock at its source depth. Two outcomes are counted for closed cases: closed as a casing failure or a wellhead
    seal leak, and, from the other register, a casing failure in the same well within two years.
    """
    v = c[(c.case_type != "CASING FAILURE") & c.closed_on.notna() & (c.shut_in_kpa > 0) & (c.depth_m > 0)].copy()
    v["per_m"], v["in_pipe"] = v.shut_in_kpa / v.depth_m, v.resolution_code.isin(IN_THE_PIPE)
    failures = c[c.case_type == "CASING FAILURE"].groupby("well_id").detected_on.apply(list).to_dict()
    near = [any(abs((x - r).days) <= 730 for x in failures.get(w, ())) for w, r in zip(v.well_id, v.reported_on, strict=True)]
    v["also_in_casing_register"] = near

    def count(g: pd.DataFrame) -> dict:
        lo, hi = _wilson(int(g.in_pipe.sum()), len(g))
        both = {"pipe": int(g.in_pipe.sum()), "share": float(g.in_pipe.mean()), "lo": lo, "hi": hi}
        return {"cases": len(g), **both, "other_register": float(g.also_in_casing_register.mean())}

    classes = [
        {"from": a, "to": None if np.isinf(b) else b, **count(v[(v.per_m > a) & (v.per_m <= b)])}
        for a, b in zip(PER_METRE, PER_METRE[1:], strict=False)
    ]
    below, above = count(v[v.per_m <= WATER]), count(v[v.per_m > ROCK])
    return {"water": WATER, "rock": ROCK, "cases": len(v), "classes": classes, "below_water": below, "above_rock": above}


def failure_depth(c: pd.DataFrame) -> dict:
    d = c[(c.case_type == "CASING FAILURE") & (c.depth_m > 0)].depth_m
    edges = [0, 10, 100, 200, 300, 400, 500, 600, 700, 800, 900, 1000, 99999]
    counts = pd.cut(d, edges).value_counts(sort=False).tolist()  # a failure at exactly 10 m belongs to the top 10 m
    found = c.detected_on.dt.year.loc[d.index]
    by_period = [
        {"found": f"{a}-{b}", "failures": int(found.between(a, b).sum()), "share_10m": float((d[found.between(a, b)] <= 10).mean())}
        for a, b in ((1996, 2005), (2006, 2010), (2011, 2015), (2016, 2020), (2021, 2026))
    ]
    return {
        "by_period": by_period,
        "with_depth": int(len(d)),
        "within_10m": int((d <= 10).sum()),
        "share_10m": float((d <= 10).mean()),
        "edges": edges,
        "counts": counts,
    }


def largest_batch(serious: pd.DataFrame) -> dict:
    """The day on which most of the open cases were reported. One call may settle all of them."""
    day = serious.reported_on.value_counts().index[0]
    batch = serious[serious.reported_on == day]
    fresh = batch.fluid.isin(["NON-SALINE", "USABLE WATER"])
    return {"date": day.date().isoformat(), "cases": len(batch), "fresh_water": int(fresh.sum())}


def _records(df: pd.DataFrame) -> list[dict]:
    return df.astype(object).where(df.notna(), None).to_dict("records")


def summary(con: sqlite3.Connection) -> dict:
    c, as_of = load_cases(con), _as_of(con)
    o = c[(c.resolution_code == "NONE") & c.closed_on.isna()]
    serious = o[o.severity == "SERIOUS"]
    age = (as_of - serious.reported_on).dt.days
    casing = c[c.case_type == "CASING FAILURE"]
    vent = c[c.case_type != "CASING FAILURE"]
    durability, p = repair_durability(c, as_of)
    shared = set(casing.well_id) & set(vent.well_id)
    return {
        "as_of": as_of.date().isoformat(),
        "cases": int(len(c)),
        "vent_cases": int(len(vent)),
        "casing_cases": int(len(casing)),
        "wells": int(c.well_id.nunique()),
        "wells_in_both": len(shared),
        "open_cases": int(len(o)),
        "open_serious": int(len(serious)),
        "open_serious_past_deadline": int((age > 90).sum()),
        "open_serious_median_years": float(age.median() / YEAR),
        "open_serious_over_5y": int((age > 5 * YEAR).sum()),
        "open_serious_over_10y": int((age > 10 * YEAR).sum()),
        "open_serious_on_abandoned": int((serious.well_status == "Abandoned").sum()),
        "open_serious_without_depth": int((~(serious.depth_m > 0)).sum()),
        "open_casing": int((o.case_type == "CASING FAILURE").sum()),
        "largest_batch": largest_batch(serious),
        "same_day": same_day(c),
        "time_to_close": _records(time_to_close(c, as_of)),
        "open_stock": _records(open_stock(c, as_of)),
        "repair_durability": _records(durability),
        "repair_logrank_p": p,
        "patch_or_cement": patch_or_cement(c, as_of),
        "rock_or_pipe": rock_or_pipe(c),
        "failure_depth": failure_depth(c),
    }
