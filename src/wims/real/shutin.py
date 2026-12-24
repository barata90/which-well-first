"""Free leak tests hidden in production data.

Heat expands the fluid in an annulus and raises its pressure. When a well is shut in it cools, so every shut-in is a
test nobody had to order:

* the pressure leaves with the heat            -> it was heat
* the pressure stays, or builds back while cold -> something is feeding it; book a bleed-down / build-up test
* the pressure jumps up in one day             -> somebody topped the annulus up; not evidence either way

``shut_in_tests`` needs one row per day: date, annulus_psi, tubing_psi, temp_c, hours_on.
"""

from __future__ import annotations

import pandas as pd

BASE_DAYS, MIN_BASE_DAYS = 10, 3  # days before the shut-in that define "normal"
FLOWING_HOURS, OFF_HOURS = 20, 1  # a flowing day / a day without production
MIN_BASE_PSI = 50.0  # below this there is nothing to explain
MIN_COOLING_C = 15.0  # the well has to cool for the test to mean anything
LOST_HEAT, LOST_HOLDS = 0.50, 0.25  # share of the pressure lost: at least 50% = heat, below 25% = it stayed
REBUILD_SHARE, REBUILD_PSI = 0.25, 30.0  # what counts as pressure coming back
ONE_DAY_JUMP = 0.60  # most of the rise in a single day = added by people, not by the well

HEAT, STAYED, REBUILT, UNCLEAR = "HEAT", "STAYED", "REBUILT", "UNCLEAR"
SUSPICIOUS = (STAYED, REBUILT)


def _judge(base: float, during: pd.Series) -> dict:
    low_at = int(during.to_numpy().argmin())
    low, after = float(during.iloc[low_at]), during.iloc[low_at:]
    rise = float(after.max()) - low
    out = {
        "annulus_low_psi": low,
        "annulus_end_psi": float(during.iloc[-1]),
        "lost_share": 1 - low / base,
        "topped_up": 0,
    }
    if rise >= max(REBUILD_SHARE * base, REBUILD_PSI):
        if float(after.diff().max()) >= ONE_DAY_JUMP * rise:
            out["topped_up"] = 1
        else:
            return out | {"verdict": REBUILT}
    lost = out["lost_share"]
    return out | {"verdict": HEAT if lost >= LOST_HEAT else STAYED if lost < LOST_HOLDS else UNCLEAR}


def shut_in_tests(daily: pd.DataFrame) -> pd.DataFrame:
    d = daily.sort_values("date").drop_duplicates("date").set_index("date")
    off = d.hours_on < OFF_HOURS
    run = (off != off.shift()).cumsum()
    rows = []
    for _, days in d[off].groupby(run[off]):
        start = days.index[0]
        window = d.loc[start - pd.Timedelta(days=BASE_DAYS) : start - pd.Timedelta(days=1)]
        before = window[(window.hours_on >= FLOWING_HOURS) & window.annulus_psi.notna()]
        during = days[days.annulus_psi.notna()]
        if len(before) < MIN_BASE_DAYS or during.empty:
            continue
        base, warm = float(before.annulus_psi.median()), float(before.temp_c.median())
        cooling = warm - float(during.temp_c.min())
        if base < MIN_BASE_PSI or not cooling >= MIN_COOLING_C:
            continue
        tubing = float(before.tubing_psi.median())
        rows.append(
            {
                "start": start,
                "days": len(days),
                "annulus_before_psi": base,
                "temp_before_c": warm,
                "temp_low_c": warm - cooling,
                "tubing_before_psi": tubing,
                "tubing_high_psi": float(during.tubing_psi.max()),
                **_judge(base, during.annulus_psi),
            }
        )
    return pd.DataFrame(rows)


def well_verdict(tests: pd.DataFrame) -> str:
    """One word per annulus: suspicious if any shut-in was, otherwise heat if at least one was clear."""
    if tests.empty:
        return "NO TEST"
    if tests.verdict.isin(SUSPICIOUS).any():
        return "TEST IT"
    return HEAT if (tests.verdict == HEAT).any() else UNCLEAR
