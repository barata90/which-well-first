"""Synthetic well integrity data generator.

The generator simulates two years of operations for three fictional fields
(two offshore, one onshore) and writes the files that a WIMS receives from
its source systems:

* master data (wells, casing, annuli, barrier elements)       -> WIMS master
* daily well conditions and offshore annulus pressures          -> SCADA historian
* onshore annulus readings 2024 (messy spreadsheet)             -> legacy logbook
* onshore annulus readings 2025                                 -> WIMS entry form
* bleed log, barrier tests, anomalies                           -> WIMS entry
* work orders                                                   -> maintenance CMMS

The physics is deliberately simple but has the right structure:

* thermal annulus pressure  = k x (wellhead temperature - reference temperature);
  a bleed resets the reference temperature;
* sustained casing pressure (SCP) = gas influx from a source at pressure Ps with
  time constant tau, dP/dt = (Ps - P) / tau. For the A-annulus the source is the
  tubing (tubing-to-annulus communication), so Ps follows the tubing head pressure;
* barrier element lifetimes are Weibull with vendor and H2S effects (accelerated
  failure time), detected at the next periodic test or earlier if evident.

Ground truth (true SCP status, failure dates, injected data errors) is written to
``data/ground_truth`` so the analytics can be validated against known answers.
None of the data describes a real field, well, vendor or company.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .config import RAW_DIR, TRUTH_DIR, Config, load_config
from .rules import calculate_mawop, diagnose_bleed_test

# ---------------------------------------------------------------------------
# Static design of the fictional asset
# ---------------------------------------------------------------------------
FIELDS = pd.DataFrame(
    [
        (1, "ALPHA", "Alpha Gas Field (fictional)", "OFFSHORE"),
        (2, "BRAVO", "Bravo Oil Field (fictional)", "OFFSHORE"),
        (3, "CHARLIE", "Charlie Oil Field (fictional)", "ONSHORE"),
    ],
    columns=["field_id", "field_code", "field_name", "location_type"],
)

FACILITIES = pd.DataFrame(
    [
        (1, 1, "ALP-PA", "PLATFORM", 1, 0),
        (2, 1, "ALP-PB", "PLATFORM", 0, 2),
        (3, 1, "ALP-PC", "PLATFORM", 0, 4),
        (4, 2, "BRV-PA", "PLATFORM", 1, 1),
        (5, 2, "BRV-PB", "PLATFORM", 0, 3),
        (6, 3, "CHL-WP1", "WELLPAD", 0, 0),
        (7, 3, "CHL-WP2", "WELLPAD", 0, 1),
        (8, 3, "CHL-WP3", "WELLPAD", 0, 2),
        (9, 3, "CHL-WP4", "WELLPAD", 0, 3),
    ],
    columns=["facility_id", "field_id", "facility_code", "facility_type", "is_manned", "visit_weekday"],
)

# field_id -> (well_type, fluid_type, count, casing programme)
WELL_MIX = {
    1: [("PRODUCER", "GAS", 44, "GAS"), ("GAS_INJECTOR", "GAS", 4, "GAS")],
    2: [("PRODUCER", "OIL", 38, "OIL"), ("WATER_INJECTOR", "WATER", 14, "OIL")],
    3: [("PRODUCER", "OIL", 44, "OIL"), ("WATER_INJECTOR", "WATER", 12, "OIL"), ("GAS_INJECTOR", "GAS", 4, "GAS")],
}
WELL_PREFIX = {1: "ALP", 2: "BRV", 3: "CHL"}
H2S_PROB = {1: 0.40, 2: 0.10, 3: 0.25}
COMPLETION_RANGE = {1: ("2008-01-01", "2021-12-31"), 2: ("1998-01-01", "2020-12-31"), 3: ("1994-01-01", "2022-12-31")}

# API 5CT ratings (psi) for the nominal strings. Conductor (24 in x 0.5 in X-52)
# burst from Barlow with a 0.875 wall tolerance, collapse from the API elastic formula.
CASING_PROGRAMS = {
    #       order  type            OD      ppf    grade   depth   MIYP   collapse
    "OIL": [(1, "TUBING",       4.500,  12.6, "L-80",  9500, 8430, 7500),
            (2, "PRODUCTION",   7.000,  29.0, "L-80", 10000, 8160, 7020),
            (3, "INTERMEDIATE", 9.625,  47.0, "L-80",  7000, 6870, 4750),
            (4, "SURFACE",     13.375,  68.0, "K-55",  2500, 3450, 1950),
            (5, "CONDUCTOR",   20.000,  94.0, "K-55",   300, 2110,  520)],
    "GAS": [(1, "TUBING",       5.500,  17.0, "L-80", 11000, 7740, 6290),
            (2, "PRODUCTION",   9.625,  47.0, "L-80", 11500, 6870, 4750),
            (3, "INTERMEDIATE",13.375,  72.0, "L-80",  8000, 5380, 2670),
            (4, "SURFACE",     18.625,  87.5, "K-55",  3000, 2250,  630),
            (5, "CONDUCTOR",   24.000, 125.5, "X-52",   400, 1896,  440)],
}

VENDORS = ["Vendor A", "Vendor B", "Vendor C"]
VENDOR_MIX = {1: [0.30, 0.55, 0.15], 2: [0.55, 0.20, 0.25], 3: [0.55, 0.15, 0.30]}

# True reliability model (accelerated failure time). Analytics must recover it.
WEIBULL = {"SCSSV": (12.0, 1.3), "LMV": (30.0, 1.2), "UMV": (22.0, 1.2), "PWV": (16.0, 1.3), "AAV": (20.0, 1.1)}
VENDOR_TIME_RATIO = {"Vendor A": 1.00, "Vendor B": 0.55, "Vendor C": 1.15}
H2S_TIME_RATIO = 0.70

# Late-test behaviour by facility class: P(late), max days late, P(missed cycle)
TEST_DELAY = {"MANNED_PLATFORM": (0.05, 30, 0.01), "UNMANNED_PLATFORM": (0.20, 60, 0.03), "WELLPAD": (0.12, 45, 0.02)}
# Repair duration medians (days) by element type and location
REPAIR_MEDIAN = {
    ("SCSSV", "OFFSHORE"): 60, ("SCSSV", "ONSHORE"): 30,
    ("LMV", "OFFSHORE"): 25, ("LMV", "ONSHORE"): 12,
    ("UMV", "OFFSHORE"): 25, ("UMV", "ONSHORE"): 12,
    ("PWV", "OFFSHORE"): 25, ("PWV", "ONSHORE"): 12,
    ("AAV", "OFFSHORE"): 20, ("AAV", "ONSHORE"): 10,
}
REPAIR_COST = {  # (low, high) USD
    ("SCSSV", "OFFSHORE"): (250e3, 900e3), ("SCSSV", "ONSHORE"): (80e3, 250e3),
    ("TREE", "OFFSHORE"): (20e3, 80e3), ("TREE", "ONSHORE"): (10e3, 40e3),
    ("AAV", "OFFSHORE"): (8e3, 30e3), ("AAV", "ONSHORE"): (5e3, 20e3),
    ("SCP", "OFFSHORE"): (1.5e6, 4.0e6), ("SCP", "ONSHORE"): (0.4e6, 1.2e6),
}
WO_TYPE = {"SCSSV": "SSSV_REPAIR_SLICKLINE", "LMV": "TREE_VALVE_SERVICE", "UMV": "TREE_VALVE_SERVICE",
           "PWV": "TREE_VALVE_SERVICE", "AAV": "ANNULUS_VALVE_REPLACEMENT"}


def facility_class(is_manned: int, facility_type: str) -> str:
    if facility_type == "WELLPAD":
        return "WELLPAD"
    return "MANNED_PLATFORM" if is_manned else "UNMANNED_PLATFORM"


@dataclass
class Ledger:
    """Collects generated records before they are written to CSV."""

    tests: list = field(default_factory=list)
    anomalies: list = field(default_factory=list)
    work_orders: list = field(default_factory=list)
    elements: list = field(default_factory=list)
    element_truth: list = field(default_factory=list)
    bleeds: list = field(default_factory=list)
    readings: list = field(default_factory=list)
    annulus_truth: list = field(default_factory=list)
    dq_truth: list = field(default_factory=list)
    next_element_id: int = 1
    next_anomaly_key: int = 1

    def anomaly(self, **kw) -> int:
        key = self.next_anomaly_key
        self.next_anomaly_key += 1
        self.anomalies.append({"anomaly_key": key, **kw})
        return key


# ---------------------------------------------------------------------------
# Master data
# ---------------------------------------------------------------------------
def _wells(rng: np.random.Generator) -> pd.DataFrame:
    rows, wid = [], 1
    for field_id, mix in WELL_MIX.items():
        facs = FACILITIES[FACILITIES.field_id == field_id]
        lo, hi = (pd.Timestamp(x) for x in COMPLETION_RANGE[field_id])
        n_field = sum(m[2] for m in mix)
        seq = rng.permutation(np.arange(1, n_field + 1))
        k = 0
        for well_type, fluid, count, program in mix:
            for _ in range(count):
                fac = facs.sample(1, random_state=int(rng.integers(1_000_000_000))).iloc[0]
                comp = lo + pd.Timedelta(days=int(rng.integers(0, (hi - lo).days)))
                u = rng.random()
                status = "SUSPENDED" if u < 0.03 else ("SHUT_IN" if u < 0.09 else "ACTIVE")
                rows.append(
                    {
                        "well_id": wid,
                        "well_name": f"{WELL_PREFIX[field_id]}-{seq[k]:03d}",
                        "field_id": field_id,
                        "facility_id": int(fac.facility_id),
                        "well_type": well_type,
                        "fluid_type": fluid,
                        "h2s_flag": int(rng.random() < H2S_PROB[field_id]),
                        "completion_date": comp.date().isoformat(),
                        "well_status": status,
                        "casing_program": program,
                    }
                )
                wid += 1
                k += 1
    return pd.DataFrame(rows)


def _casing_and_annuli(wells: pd.DataFrame, rng: np.random.Generator) -> tuple[pd.DataFrame, pd.DataFrame]:
    cas_rows, ann_rows, cid, aid = [], [], 1, 1
    for w in wells.itertuples():
        ids = {}
        for order, stype, od, ppf, grade, depth, miyp, col in CASING_PROGRAMS[w.casing_program]:
            jitter = 1.0 + rng.normal(0, 0.04) if stype != "CONDUCTOR" else 1.0
            cas_rows.append(
                {"casing_id": cid, "well_id": w.well_id, "string_order": order, "string_type": stype,
                 "od_in": od, "weight_ppf": ppf, "grade": grade, "setting_depth_ft": round(depth * jitter, -1),
                 "miyp_psi": float(miyp), "collapse_psi": float(col)}
            )
            ids[order] = cid
            cid += 1
        offshore = FIELDS.set_index("field_id").loc[w.field_id, "location_type"] == "OFFSHORE"
        names = ["A", "B", "C"] if offshore else ["A", "B"]
        for i, name in enumerate(names, start=1):
            ann_rows.append({"annulus_id": aid, "well_id": w.well_id, "annulus_name": name,
                             "inner_casing_id": ids[i], "outer_casing_id": ids[i + 1]})
            aid += 1
    return pd.DataFrame(cas_rows), pd.DataFrame(ann_rows)


# ---------------------------------------------------------------------------
# Daily well conditions (temperature, tubing head pressure, flowing flag)
# ---------------------------------------------------------------------------
def _conditions(wells: pd.DataFrame, days: pd.DatetimeIndex, rng: np.random.Generator) -> dict[int, dict]:
    n = len(days)
    doy = days.dayofyear.to_numpy()
    ambient = 88 + 14 * np.sin(2 * np.pi * (doy - 110) / 365.25)
    years = np.arange(n) / 365.25
    out = {}
    for w in wells.itertuples():
        flowing = np.ones(n, dtype=bool)
        if w.well_status == "SUSPENDED":
            flowing[:] = False
        elif w.well_status == "SHUT_IN":
            flowing[int(rng.integers(60, n - 60)):] = False
        for _ in range(rng.poisson(3.0)):  # unplanned / planned shut-ins
            s = int(rng.integers(0, n))
            dur = int(min(60, max(1, rng.lognormal(math.log(6), 0.8))))
            flowing[s:s + dur] = False

        if w.well_type == "PRODUCER" and w.fluid_type == "OIL":
            t_flow, thp_flow, thp_si = rng.uniform(150, 195), rng.uniform(350, 900), rng.uniform(1200, 1800)
        elif w.well_type == "PRODUCER":
            t_flow, thp_flow, thp_si = rng.uniform(130, 175), rng.uniform(1800, 3000), rng.uniform(3100, 3900)
        elif w.well_type == "WATER_INJECTOR":
            t_flow, thp_flow, thp_si = None, rng.uniform(1500, 2400), rng.uniform(700, 1000)
        else:  # gas injector
            t_flow, thp_flow, thp_si = rng.uniform(110, 140), rng.uniform(2600, 3400), rng.uniform(2200, 2600)

        temp = np.empty(n)
        thp = np.empty(n)
        temp_prev = (t_flow if (t_flow and flowing[0]) else ambient[0])
        thp_prev = thp_flow if flowing[0] else thp_si
        decline = 0.04 if w.well_type == "PRODUCER" else 0.0
        for d in range(n):
            if flowing[d]:
                tgt_t = (t_flow + 0.3 * (ambient[d] - 88)) if t_flow else ambient[d] + 3
                tgt_p = thp_flow * (1 - decline * years[d])
                a_t, a_p = 1 - math.exp(-1 / 1.0), 1 - math.exp(-1 / 1.0)
            else:
                tgt_t, tgt_p = ambient[d], thp_si
                a_t, a_p = 1 - math.exp(-1 / 2.5), 1 - math.exp(-1 / 1.5)
            temp_prev = temp_prev + (tgt_t - temp_prev) * a_t
            thp_prev = thp_prev + (tgt_p - thp_prev) * a_p
            temp[d] = temp_prev + rng.normal(0, 1.0)
            thp[d] = max(0.0, thp_prev * (1 + rng.normal(0, 0.015)))
        out[w.well_id] = {"flowing": flowing, "temp": temp, "thp": thp}
    return out


# ---------------------------------------------------------------------------
# Barrier element life cycle: failures, periodic tests, anomalies, repairs
# ---------------------------------------------------------------------------
def _weibull_conditional(eta: float, beta: float, age: float, rng: np.random.Generator) -> float:
    """Failure age (years) given survival to ``age`` (left truncation)."""
    return eta * ((age / eta) ** beta - math.log(rng.random())) ** (1.0 / beta)


def _simulate_elements(wells, annuli, req, cfg: Config, ledger: Ledger, rng: np.random.Generator) -> None:
    start, end = cfg.start, cfg.end
    fac = FACILITIES.set_index("facility_id")
    loc_of = FIELDS.set_index("field_id")["location_type"]
    req = req.set_index(["element_type", "location_type"])
    etypes = cfg.element_types().set_index("element_type")
    lr = cfg.barrier_tests["leading_indicator_ratio"]

    for w in wells.itertuples():
        loc = loc_of[w.field_id]
        f = fac.loc[w.facility_id]
        fclass = facility_class(f.is_manned, f.facility_type)
        gas = w.fluid_type == "GAS" or w.well_type == "GAS_INJECTOR"
        unit = "SCF_MIN" if gas else "CC_MIN"
        types = ["LMV", "UMV", "PWV"]
        if loc == "OFFSHORE" or w.h2s_flag or w.well_type == "GAS_INJECTOR":
            types = ["SCSSV", *types]
        slots = [(t, None) for t in types] + [("AAV", a.annulus_id) for a in annuli[annuli.well_id == w.well_id].itertuples()]
        comp = pd.Timestamp(w.completion_date)
        vend_p = VENDOR_MIX[w.field_id]

        for etype, ann_id in slots:
            eta0, beta = WEIBULL[etype]
            interval = int(req.loc[(etype, loc), "interval_days"])
            accept = float(req.loc[(etype, loc), "accept_gas_scfmin" if gas else "accept_liquid_ccmin"])
            p_late, max_late, p_miss = TEST_DELAY[fclass]
            envelope = etypes.loc[etype, "default_envelope"]
            severity = etypes.loc[etype, "failure_severity"]

            # first element in the slot: installed at completion or replaced later
            if rng.random() < 0.55:
                install = comp
            else:
                span = max(30, (pd.Timestamp("2023-09-30") - comp).days)
                install = comp + pd.Timedelta(days=int(rng.integers(0, span)))
            vendor = VENDORS[rng.choice(3, p=vend_p)]
            replaces = None
            last_test = max(install, start - pd.Timedelta(days=int(rng.integers(1, interval))))
            first_in_slot = True

            while True:  # one iteration per physical element in the slot
                eid = ledger.next_element_id
                ledger.next_element_id += 1
                eta = eta0 * VENDOR_TIME_RATIO[vendor] * (H2S_TIME_RATIO if w.h2s_flag else 1.0)
                age0 = max(0.0, (max(install, start) - install).days / 365.25)
                t_fail = _weibull_conditional(eta, beta, age0, rng)
                fail_date = install + pd.Timedelta(days=t_fail * 365.25)
                evident = rng.random() < 0.25
                elem = {"element_id": eid, "well_id": w.well_id, "element_type": etype, "envelope": envelope,
                        "annulus_id": ann_id, "manufacturer": vendor, "install_date": install.date().isoformat(),
                        "removed_date": None, "replaces_element_id": replaces}
                ledger.elements.append(elem)
                truth = {"element_id": eid, "well_id": w.well_id, "element_type": etype, "vendor": vendor,
                         "h2s_flag": w.h2s_flag, "location_type": loc, "install_date": install.date().isoformat(),
                         "true_failure_date": fail_date.date().isoformat(), "true_eta_years": eta, "beta": beta}
                ledger.element_truth.append(truth)

                if first_in_slot:  # baseline test before the study window anchors the schedule
                    ledger.tests.append({"element_id": eid, "test_date": last_test, "due_date": last_test,
                                         "is_scheduled": 1, "leak_rate": round(accept * rng.beta(1.5, 12), 2),
                                         "leak_unit": unit, "result": "PASS"})
                    first_in_slot = False

                watch_key = None
                detected = None
                due = last_test + pd.Timedelta(days=interval)
                while detected is None:
                    if rng.random() < p_miss:
                        delay = interval + int(rng.integers(-10, max_late))
                    elif rng.random() < p_late:
                        delay = int(rng.integers(1, max_late))
                    else:
                        delay = -int(rng.integers(0, 15))
                    actual = due + pd.Timedelta(days=delay)
                    if fail_date <= actual:
                        # evident failures (seen in operation) are reported before the next test
                        det = fail_date + pd.Timedelta(days=int(rng.integers(0, 10))) if evident else None
                        if det is not None and det < actual:
                            if det <= end:
                                ledger.tests.append({"element_id": eid, "test_date": det, "due_date": det,
                                                     "is_scheduled": 0,
                                                     "leak_rate": round(accept * rng.uniform(1.3, 10), 2),
                                                     "leak_unit": unit, "result": "FAIL"})
                                detected = det
                            break
                        if actual > end:
                            break  # hidden failure, still undetected at the end of the window
                        ledger.tests.append({"element_id": eid, "test_date": actual, "due_date": due, "is_scheduled": 1,
                                             "leak_rate": round(accept * rng.uniform(1.2, 8), 2),
                                             "leak_unit": unit, "result": "FAIL"})
                        detected = actual
                        break
                    if actual > end:
                        break
                    near = (fail_date - actual).days < interval  # degradation shows up before failure
                    frac = rng.uniform(lr, 0.95) if (near and rng.random() < 0.35) else min(0.98, rng.beta(1.6, 9.5))
                    ledger.tests.append({"element_id": eid, "test_date": actual, "due_date": due, "is_scheduled": 1,
                                         "leak_rate": round(accept * frac, 2), "leak_unit": unit, "result": "PASS"})
                    if frac > lr and watch_key is None:
                        watch_key = ledger.anomaly(well_id=w.well_id, element_id=eid, annulus_id=None,
                                                   anomaly_type="LEAK_RATE_TREND", envelope=envelope, severity="LOW",
                                                   detected_date=actual, closed_date=None)
                    elif frac <= lr and watch_key is not None:
                        ledger.anomalies[watch_key - 1]["closed_date"] = actual
                        watch_key = None
                    last_test = actual
                    due = actual + pd.Timedelta(days=interval)

                if detected is None:
                    break  # survives to the end of the window
                if watch_key is not None:
                    ledger.anomalies[watch_key - 1]["closed_date"] = detected

                # failure: anomaly + work order + (maybe) replacement
                med = REPAIR_MEDIAN[(etype, loc)] * (1.3 if fclass == "UNMANNED_PLATFORM" else 1.0)
                raised = min(end, detected + pd.Timedelta(days=int(rng.integers(0, 4))))
                done = raised + pd.Timedelta(days=max(2, int(rng.lognormal(math.log(med), 0.6))))
                key = ledger.anomaly(well_id=w.well_id, element_id=eid, annulus_id=None,
                                     anomaly_type="BARRIER_ELEMENT_FAILURE", envelope=envelope, severity=severity,
                                     detected_date=detected, closed_date=done if done <= end else None)
                cost_key = (etype if etype in ("SCSSV", "AAV") else "TREE", loc)
                lo, hi = REPAIR_COST[cost_key]
                if done <= end:
                    status, completed, cost = "COMPLETED", done, round(rng.uniform(lo, hi), -2)
                elif raised + (done - raised) * 0.3 <= end:
                    status, completed, cost = "IN_PROGRESS", None, None
                else:
                    status, completed, cost = "PLANNED", None, None
                ledger.work_orders.append({"anomaly_key": key, "wo_type": WO_TYPE[etype], "raised_date": raised,
                                           "completed_date": completed, "cost_usd": cost, "wo_status": status})
                truth["detected_date"] = detected.date().isoformat()
                if done > end:
                    break
                # replacement element; vendor B is often replaced by another vendor
                elem["removed_date"] = done.date().isoformat()
                if vendor == "Vendor B" and rng.random() < 0.5:
                    vendor = VENDORS[rng.choice([0, 2])]
                elif rng.random() < 0.3:
                    vendor = VENDORS[rng.choice(3, p=vend_p)]
                replaces, install = eid, done
                ledger.tests.append({"element_id": ledger.next_element_id, "test_date": done, "due_date": done,
                                     "is_scheduled": 0, "leak_rate": round(accept * rng.beta(1.2, 20), 2),
                                     "leak_unit": unit, "result": "PASS"})
                last_test = done


# ---------------------------------------------------------------------------
# Annulus pressure: thermal + SCP, operator bleeds, diagnostic tests
# ---------------------------------------------------------------------------
def _next_weekday(day_idx: int, days: pd.DatetimeIndex, weekday: int, min_gap: int = 1) -> int:
    d = day_idx + min_gap
    while d < len(days) and days[d].weekday() != weekday:
        d += 1
    return d


def _simulate_annuli(wells, annuli, cond, cfg: Config, ledger: Ledger, rng: np.random.Generator) -> None:
    days = pd.date_range(cfg.start, cfg.end, freq="D")
    n = len(days)
    fac = FACILITIES.set_index("facility_id")
    loc_of = FIELDS.set_index("field_id")["location_type"]
    wl = wells.set_index("well_id")
    pcfg = cfg.pressure
    go_live = cfg.go_live_onshore

    # telemetry outages per offshore well (no rows at all)
    outage = {}
    for w in wells.itertuples():
        mask = np.zeros(n, dtype=bool)
        if loc_of[w.field_id] == "OFFSHORE":
            for _ in range(rng.poisson(0.8 * 2)):
                s = int(rng.integers(0, n))
                mask[s:s + int(rng.integers(2, 16))] = True
        outage[w.well_id] = mask
    # two offshore wells lose telemetry for the last 35 days (timeliness rule DQ08)
    off_ids = wells.loc[wells.field_id.map(loc_of) == "OFFSHORE", "well_id"].to_numpy()
    for wid in rng.choice(off_ids, 2, replace=False):
        outage[int(wid)][n - 35:] = True
        ledger.dq_truth.append({"rule_id": "DQ08", "table_name": "annulus_pressure_reading",
                                "key": f"well_id={int(wid)}", "detail": "telemetry lost for last 35 days"})

    # weekly visit misses for onshore (well-week level)
    for a in annuli.itertuples():
        w = wl.loc[a.well_id]
        loc = loc_of[w.field_id]
        f = fac.loc[w.facility_id]
        fclass = facility_class(f.is_manned, f.facility_type)
        c = cond[a.well_id]
        gas = w.fluid_type == "GAS" or w.well_type == "GAS_INJECTOR"
        mawop = a.mawop_psi
        trigger = pcfg["bleed_trigger_ratio_of_mawop"] * mawop
        approach = pcfg["approach_ratio_of_mawop"] * mawop

        # thermal coefficient (psi per degF)
        k = {"A": rng.uniform(2, 5) if gas else rng.uniform(3, 8), "B": rng.uniform(1, 3), "C": rng.uniform(0.3, 1.0)}[a.annulus_name]
        if w.well_type == "WATER_INJECTOR":
            k *= 0.5

        # SCP ground truth
        if a.annulus_name == "A":
            p_scp = 0.18 if (w.fluid_type == "GAS" and w.well_type == "PRODUCER") else (0.08 if w.well_type != "PRODUCER" else 0.06)
        elif a.annulus_name == "B":
            p_scp = 0.10 if loc == "OFFSHORE" else 0.06
        else:
            p_scp = 0.08
        has_scp = rng.random() < p_scp
        onset = 0 if rng.random() < 0.6 else int(rng.integers(30, n - 60))
        if a.annulus_name == "A":
            leak_factor = rng.uniform(0.85, 1.0)
            ps_const = None
            tau = math.exp(rng.uniform(math.log(0.3), math.log(30)))
        else:
            # shallow-gas / cement-channel source pressure; in gas wells it can exceed MAWOP
            if a.annulus_name == "B":
                ps_const = rng.uniform(250, 2100 if gas else 1500)
            else:
                ps_const = rng.uniform(150, 1250 if gas else 900)
            leak_factor = None
            tau = math.exp(rng.uniform(math.log(0.5), math.log(120)))
        if not has_scp:
            onset = n + 1
        remed_prob = (0.5 if gas else 0.3) if a.annulus_name == "A" else 0.15
        will_remediate = rng.random() < remed_prob
        remediation_day = n + 1

        # state
        t_ref = c["temp"][0] - rng.uniform(0, 15)
        p_gas = 0.0
        last_diag = -10_000
        last_bleed = -10_000
        pending_bleed = None
        pending_diag = None
        retest_diag = False
        scp_anomaly_open = False
        above_key = None
        diagnosed_day = None
        n_readings = 0
        n_above = 0
        scp_key, scp_wo = None, None

        for d in range(n):
            temp, thp = c["temp"][d], c["thp"][d]
            p_th = max(0.0, k * (temp - t_ref))
            scp_active = onset <= d < remediation_day
            if scp_active:
                ps = thp * leak_factor if a.annulus_name == "A" else ps_const
                p_gas = max(0.0, p_gas + (ps - (p_th + p_gas)) * (1 - math.exp(-1.0 / tau)))
            p_true = p_th + p_gas

            # ---- reading ------------------------------------------------
            if loc == "OFFSHORE":
                has_reading = not outage[a.well_id][d]
                source = "SCADA"
                obs = None
                if has_reading:
                    obs = p_true * (1 + rng.normal(0, 0.01)) + rng.normal(0, 3)
                    obs = max(0.0, obs) if p_true < 15 else obs
                    obs = round(obs, 1)
            else:
                has_reading = days[d].weekday() == f.visit_weekday and rng.random() > 0.08
                source = "MANUAL"
                obs = round(max(0.0, p_true + rng.normal(0, 8)) / 5) * 5 if has_reading else None
            if has_reading:
                n_readings += 1
                ledger.readings.append((a.annulus_id, days[d], obs, source,
                                        "LEGACY" if (loc == "ONSHORE" and days[d] < go_live) else source))

            # ---- operator decisions on what was observed ------------------
            if obs is not None:
                if obs > mawop and above_key is None:
                    above_key = ledger.anomaly(well_id=a.well_id, element_id=None, annulus_id=a.annulus_id,
                                               anomaly_type="ANNULUS_ABOVE_MAWOP", envelope=None, severity="HIGH",
                                               detected_date=days[d], closed_date=None)
                    n_above += 1
                    # escalation: repeated exceedance on a known SCP annulus forces a workover
                    if n_above == 4 and scp_key is not None and remediation_day > n:
                        done = d + int(rng.integers(45, 120))
                        wo = ledger.work_orders[scp_wo]
                        if done < n:
                            remediation_day = done
                            ledger.anomalies[scp_key - 1]["closed_date"] = days[done]
                            lo, hi = REPAIR_COST[("SCP", loc)]
                            wo.update(wo_status="COMPLETED", completed_date=days[done], cost_usd=round(rng.uniform(lo, hi), -3))
                        else:
                            wo.update(wo_status="IN_PROGRESS", completed_date=None, cost_usd=None)
                limit = approach if scp_anomaly_open else trigger
                if obs > limit and pending_bleed is None and d - last_bleed >= 7:
                    if loc == "ONSHORE":
                        pending_bleed = d
                    elif fclass == "MANNED_PLATFORM":
                        pending_bleed = d + int(rng.integers(0, 2))
                    else:
                        pending_bleed = _next_weekday(d, days, f.visit_weekday) + (7 if rng.random() < 0.1 else 0)
                need_diag = obs > pcfg["monitor_threshold_psi"] and (d - last_diag > 365 or retest_diag)
                if need_diag and pending_diag is None and not scp_anomaly_open:
                    if loc == "ONSHORE":
                        pending_diag = _next_weekday(d, days, f.visit_weekday, 14)
                    elif fclass == "MANNED_PLATFORM":
                        pending_diag = d + int(rng.integers(3, 15))
                    else:
                        pending_diag = _next_weekday(d, days, f.visit_weekday, 7)
                    if retest_diag:  # inconclusive result: repeat after one quarter
                        pending_diag += int(rng.integers(90, 150))

            # ---- execute bleed / diagnostic test --------------------------
            do_diag = pending_diag is not None and (pending_diag == d or (pending_bleed == d and 0 <= pending_diag - d <= 14))
            do_bleed = do_diag or pending_bleed == d
            if do_bleed:
                start_psi = max(0.0, p_true)
                fast = scp_active and tau < 1.0
                if do_diag and fast:
                    hours = 24.0
                else:
                    hours = round(rng.uniform(0.5, 6.0) if do_diag else rng.uniform(0.3, 4.0), 1)
                if fast:
                    ps_now = thp * leak_factor if a.annulus_name == "A" else ps_const
                    end_psi = round(ps_now * min(0.6, 0.25 / tau), 1)
                else:
                    end_psi = round(rng.uniform(0, 6), 1)
                end_psi = min(end_psi, start_psi)
                if scp_active:
                    returns = "GAS_AND_LIQUID" if a.annulus_name == "A" else "GAS"
                else:
                    returns = "LIQUID" if rng.random() < 0.7 else "NONE"
                t_ref = temp
                p_gas = end_psi
                rec = {"annulus_id": a.annulus_id, "bleed_date": days[d], "start_psi": round(start_psi, 1),
                       "end_psi": end_psi, "bleed_hours": hours, "returns_type": returns,
                       "is_diagnostic": int(do_diag), "buildup_24h_psi": None, "diagnosis": None}
                if do_diag:
                    if scp_active:
                        ps_now = thp * leak_factor if a.annulus_name == "A" else ps_const
                        build = (ps_now - end_psi) * (1 - math.exp(-1.0 / tau))
                    else:
                        nxt = c["temp"][min(d + 1, n - 1)]
                        build = 0.5 * k * (nxt - temp)
                    build = round(max(0.0, build + rng.normal(0, 4)), 1)
                    diag = diagnose_bleed_test(start_psi, end_psi, build, returns, hours, cfg)
                    rec["buildup_24h_psi"], rec["diagnosis"] = build, diag
                    last_diag = d
                    retest_diag = diag == "INCONCLUSIVE"
                    if diag == "SCP" and not scp_anomaly_open:
                        scp_anomaly_open = True
                        diagnosed_day = d
                        sev = "HIGH" if a.annulus_name == "A" else "MEDIUM"
                        env = "PRIMARY" if a.annulus_name == "A" else "SECONDARY"
                        rdays = max(20, int(rng.lognormal(math.log(120), 0.5)))
                        done = d + rdays if will_remediate else None
                        closed = days[done] if (done is not None and done < n) else None
                        key = ledger.anomaly(well_id=a.well_id, element_id=None, annulus_id=a.annulus_id,
                                             anomaly_type="SUSTAINED_CASING_PRESSURE", envelope=env, severity=sev,
                                             detected_date=days[d], closed_date=closed)
                        lo, hi = REPAIR_COST[("SCP", loc)]
                        if closed is not None:
                            remediation_day = done
                            wo = ("COMPLETED", closed, round(rng.uniform(lo, hi), -3))
                        elif will_remediate:
                            wo = ("IN_PROGRESS", None, None)
                        else:
                            wo = ("PLANNED", None, None)
                        ledger.work_orders.append({"anomaly_key": key, "wo_type": "SCP_REMEDIATION_WORKOVER",
                                                   "raised_date": days[min(d + 2, n - 1)], "completed_date": wo[1],
                                                   "cost_usd": wo[2], "wo_status": wo[0]})
                        scp_key, scp_wo = key, len(ledger.work_orders) - 1
                if rng.random() < 0.06 and not do_diag and start_psi - end_psi > 150:
                    ledger.dq_truth.append({"rule_id": "DQ09", "table_name": "annulus_bleed_event",
                                            "key": f"annulus_id={a.annulus_id};date={days[d].date()}",
                                            "detail": "bleed performed but not logged"})
                else:
                    ledger.bleeds.append(rec)
                if above_key is not None:
                    ledger.anomalies[above_key - 1]["closed_date"] = days[d]
                    ledger.work_orders.append({"anomaly_key": above_key, "wo_type": "ANNULUS_BLEED_DOWN",
                                               "raised_date": ledger.anomalies[above_key - 1]["detected_date"],
                                               "completed_date": days[d], "cost_usd": round(rng.uniform(2e3, 6e3), -2),
                                               "wo_status": "COMPLETED"})
                    above_key = None
                last_bleed = d
                pending_bleed = None
                if do_diag:
                    pending_diag = None
            if pending_diag is not None and pending_diag >= n:
                pending_diag = None
            if pending_bleed is not None and pending_bleed >= n:
                pending_bleed = None
            if remediation_day == d:  # remediation removes the source; residual gas stays until bled
                scp_anomaly_open = False

        ledger.annulus_truth.append({
            "annulus_id": a.annulus_id, "well_id": a.well_id, "annulus_name": a.annulus_name,
            "true_scp": int(has_scp), "scp_onset_date": days[onset].date().isoformat() if has_scp and onset < n else None,
            "source_pressure_psi": ps_const if has_scp and ps_const else None,
            "tubing_leak_factor": leak_factor if has_scp and leak_factor else None,
            "tau_days": tau if has_scp else None, "thermal_k_psi_per_f": k,
            "remediation_date": days[remediation_day].date().isoformat() if remediation_day < n else None,
            "first_scp_diagnosis_date": days[diagnosed_day].date().isoformat() if diagnosed_day is not None else None,
            "mawop_psi": mawop, "n_readings": n_readings,
        })


# ---------------------------------------------------------------------------
# Data-quality defects that a real WIMS receives (all logged as ground truth)
# ---------------------------------------------------------------------------
def _inject_reading_defects(readings: pd.DataFrame, ledger: Ledger, rng: np.random.Generator) -> pd.DataFrame:
    r = readings.reset_index(drop=True).copy()
    # stuck transmitters first: identical non-zero value repeated for 15-40 readings
    stuck_idx = []
    off_ann = r.loc[r.source == "SCADA", "annulus_id"].unique()
    for aid in rng.choice(off_ann, 4, replace=False):
        idx = r.index[r.annulus_id == aid]
        s = int(rng.integers(30, len(idx) - 60))
        seg = idx[s:s + int(rng.integers(15, 41))]
        val = r.at[seg[0], "pressure_psi"]
        r.loc[seg, "pressure_psi"] = val if val > 5 else 55.0
        stuck_idx.extend(seg)
        ledger.dq_truth.append({"rule_id": "DQ07", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={aid};start={r.at[seg[0], 'reading_date'].date()};"
                                       f"end={r.at[seg[-1], 'reading_date'].date()}",
                                "detail": f"stuck transmitter, {len(seg)} readings"})
    scada = np.setdiff1d(r.index[(r.source == "SCADA") & r.pressure_psi.notna()], stuck_idx)
    # negative values (sensor offset)
    neg = rng.choice(scada, int(len(scada) * 0.0005), replace=False)
    r.loc[neg, "pressure_psi"] = -np.round(rng.uniform(5, 25, len(neg)), 1)
    # transmitter spikes (x8 to x12)
    pool = np.setdiff1d(scada, neg)
    pool = pool[r.loc[pool, "pressure_psi"].to_numpy() > 40]
    spk = rng.choice(pool, int(len(scada) * 0.0002), replace=False)
    r.loc[spk, "pressure_psi"] = np.round(r.loc[spk, "pressure_psi"] * rng.uniform(8, 12, len(spk)), 1)
    # bad-quality values stored as NULL
    pool = np.setdiff1d(scada, np.concatenate([neg, spk]))
    nul = rng.choice(pool, int(len(scada) * 0.004), replace=False)
    r.loc[nul, "pressure_psi"] = np.nan
    for idx, rid in ((neg, "DQ02"), (spk, "DQ03"), (nul, "DQ01")):
        for i in idx:
            ledger.dq_truth.append({"rule_id": rid, "table_name": "annulus_pressure_reading",
                                    "key": f"annulus_id={r.at[i, 'annulus_id']};date={r.at[i, 'reading_date'].date()}",
                                    "detail": {"DQ02": "negative value", "DQ03": "spike", "DQ01": "null value"}[rid]})
    # manual entries 2025 (WIMS form): kPa typed in a psi field, duplicates, year typos
    man = r.index[(r.channel == "MANUAL") & (r.pressure_psi > 40)]
    kpa = rng.choice(man, max(3, int(len(man) * 0.005)), replace=False)
    r.loc[kpa, "pressure_psi"] = np.round(r.loc[kpa, "pressure_psi"] * 6.895, 0)
    for i in kpa:
        ledger.dq_truth.append({"rule_id": "DQ04", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={r.at[i, 'annulus_id']};date={r.at[i, 'reading_date'].date()}",
                                "detail": "kPa entered as psi (WIMS form)"})
    man_all = r.index[r.channel == "MANUAL"]
    dup = rng.choice(man_all, max(3, int(len(man_all) * 0.005)), replace=False)
    dups = r.loc[dup].copy()
    for i in dup:
        ledger.dq_truth.append({"rule_id": "DQ05", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={r.at[i, 'annulus_id']};date={r.at[i, 'reading_date'].date()}",
                                "detail": "duplicate entry (WIMS form)"})
    typo = rng.choice(np.setdiff1d(man_all, dup), 3, replace=False)
    for i in typo:
        bad = r.at[i, "reading_date"].replace(year=2052)
        ledger.dq_truth.append({"rule_id": "DQ06", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={r.at[i, 'annulus_id']};date={bad.date()}",
                                "detail": "year typed as 2052"})
        r.at[i, "reading_date"] = bad
    return pd.concat([r, dups], ignore_index=True)


def _legacy_logbook(legacy: pd.DataFrame, annuli: pd.DataFrame, wells: pd.DataFrame,
                    ledger: Ledger, rng: np.random.Generator) -> pd.DataFrame:
    """Turn clean 2024 onshore readings into the spreadsheet field operators really kept."""
    a = legacy.merge(annuli[["annulus_id", "well_id", "annulus_name"]], on="annulus_id").merge(
        wells[["well_id", "well_name"]], on="well_id")
    rows = []
    for r in a.itertuples():
        num = int(r.well_name.split("-")[1])
        u = rng.random()
        well_txt = (r.well_name if u < 0.55 else f"CHL {num}" if u < 0.70 else
                    f"chl-{num:03d} " if u < 0.85 else f"CHL-{num:02d}")
        v = rng.random()
        ann_txt = r.annulus_name if v < 0.5 else (f"{r.annulus_name}-Ann" if v < 0.75 else
                                                   f"Annulus {r.annulus_name}" if v < 0.9 else r.annulus_name.lower())
        dte = r.reading_date
        s = rng.random()
        date_txt = (dte.strftime("%Y-%m-%d") if s < 0.4 else dte.strftime("%d/%m/%Y") if s < 0.8
                    else dte.strftime("%d-%b-%Y"))
        val = r.pressure_psi
        t = rng.random()
        kpa = False
        if t < 0.01 and val > 40:
            val, kpa = round(val * 6.895), True
        if t > 0.995:
            val_txt = rng.choice(["N/A", "", "gauge broken"])
        elif rng.random() < 0.3:
            val_txt = f"{val:.0f} psi"
        else:
            val_txt = f"{val:.0f}"
        rows.append({"Well": well_txt, "Annulus": ann_txt, "Date": date_txt, "Pressure (psi)": val_txt,
                     "Reading By": rng.choice(["Op-1", "Op-2", "Op-3", "Op-4"]),
                     "Remarks": "" if rng.random() < 0.9 else rng.choice(["bled after reading", "valve stiff", "rain"]),
                     "_annulus_id": r.annulus_id, "_date": dte.date().isoformat(), "_kpa": kpa})
    df = pd.DataFrame(rows)
    dup = df.sample(frac=0.015, random_state=int(rng.integers(1_000_000_000)))
    df = pd.concat([df, dup], ignore_index=True).sample(frac=1.0, random_state=int(rng.integers(1_000_000_000)))
    for aid, dte in df.loc[df["_kpa"], ["_annulus_id", "_date"]].itertuples(index=False):
        ledger.dq_truth.append({"rule_id": "DQ04", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={aid};date={dte}", "detail": "kPa entered as psi (legacy)"})
    for aid, dte in dup[["_annulus_id", "_date"]].itertuples(index=False):
        ledger.dq_truth.append({"rule_id": "DQ05", "table_name": "annulus_pressure_reading",
                                "key": f"annulus_id={aid};date={dte}", "detail": "duplicate row (legacy)"})
    return df.drop(columns=["_annulus_id", "_date", "_kpa"])


def _inject_record_defects(tests, elements, anomalies, wos, ledger: Ledger, rng: np.random.Generator):
    tests = tests.copy()
    # PASS recorded with a leak rate above acceptance
    passes = tests.index[(tests.result == "PASS") & (tests.is_scheduled == 1)]
    for i in rng.choice(passes, 4, replace=False):
        acc = 15.0 if tests.at[i, "leak_unit"] == "SCF_MIN" else 400.0
        tests.at[i, "leak_rate"] = round(acc * rng.uniform(1.1, 2.0), 2)
        ledger.dq_truth.append({"rule_id": "DQ10", "table_name": "integrity_test", "key": f"test_id={tests.at[i, 'test_id']}",
                                "detail": "PASS with leak above acceptance"})
    # tests booked against an element after it was removed
    removed = elements[elements.removed_date.notna()]
    extra = []
    nxt = tests.test_id.max() + 1
    for e in removed.sample(3, random_state=int(rng.integers(1_000_000_000))).itertuples():
        d = pd.Timestamp(e.removed_date) + pd.Timedelta(days=int(rng.integers(5, 40)))
        unit = tests.loc[tests.element_id == e.element_id, "leak_unit"].iloc[0]
        extra.append({"test_id": nxt, "element_id": e.element_id, "test_date": d, "due_date": d, "is_scheduled": 1,
                      "leak_rate": 0.5, "leak_unit": unit, "result": "PASS"})
        ledger.dq_truth.append({"rule_id": "DQ11", "table_name": "integrity_test", "key": f"test_id={nxt}",
                                "detail": "test booked on a removed element"})
        nxt += 1
    # future-dated tests (year typo)
    for t in tests[tests.is_scheduled == 1].sample(2, random_state=int(rng.integers(1_000_000_000))).itertuples():
        d = t.test_date.replace(year=2052)
        extra.append({"test_id": nxt, "element_id": t.element_id, "test_date": d, "due_date": t.due_date,
                      "is_scheduled": 1, "leak_rate": t.leak_rate, "leak_unit": t.leak_unit, "result": t.result})
        ledger.dq_truth.append({"rule_id": "DQ12", "table_name": "integrity_test", "key": f"test_id={nxt}",
                                "detail": "test date typed as 2052"})
        nxt += 1
    tests = pd.concat([tests, pd.DataFrame(extra)], ignore_index=True)
    # anomalies closed while the work order is still open
    wos = wos.copy()
    cand = wos.index[(wos.wo_status == "COMPLETED") & (wos.wo_type != "ANNULUS_BLEED_DOWN")]
    for i in rng.choice(cand, 3, replace=False):
        wos.at[i, "wo_status"], wos.at[i, "completed_date"], wos.at[i, "cost_usd"] = "IN_PROGRESS", None, None
        ledger.dq_truth.append({"rule_id": "DQ13", "table_name": "anomaly",
                                "key": f"anomaly_id={wos.at[i, 'anomaly_id']}",
                                "detail": "anomaly closed, work order still open"})
    return tests, anomalies, wos


# ---------------------------------------------------------------------------
# Orchestration
# ---------------------------------------------------------------------------
def _iso(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s).dt.strftime("%Y-%m-%d").where(s.notna(), None)


def generate(cfg: Config | None = None, out_dir: Path = RAW_DIR, truth_dir: Path = TRUTH_DIR,
             seed: int | None = None) -> dict[str, int]:
    cfg = cfg or load_config()
    rng = np.random.default_rng(cfg.seed if seed is None else seed)
    out_dir, truth_dir = Path(out_dir), Path(truth_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    truth_dir.mkdir(parents=True, exist_ok=True)
    ledger = Ledger()

    wells = _wells(rng)
    casing, annuli = _casing_and_annuli(wells, rng)
    annuli = annuli.merge(calculate_mawop(annuli, casing, cfg)[["annulus_id", "mawop_psi"]], on="annulus_id")
    days = pd.date_range(cfg.start, cfg.end, freq="D")
    cond = _conditions(wells, days, rng)

    _simulate_elements(wells, annuli, cfg.test_requirements(), cfg, ledger, rng)
    _simulate_annuli(wells, annuli, cond, cfg, ledger, rng)

    # ---- assemble tables ---------------------------------------------------
    elements = pd.DataFrame(ledger.elements)
    tests = pd.DataFrame(ledger.tests).sort_values(["test_date", "element_id"]).reset_index(drop=True)
    tests.insert(0, "test_id", np.arange(1, len(tests) + 1))

    anomalies = pd.DataFrame(ledger.anomalies).sort_values(["detected_date", "anomaly_key"]).reset_index(drop=True)
    anomalies["anomaly_id"] = np.arange(1, len(anomalies) + 1)
    key_to_id = dict(zip(anomalies.anomaly_key, anomalies.anomaly_id, strict=False))
    anomalies["status"] = np.where(anomalies.closed_date.notna(), "CLOSED", "OPEN")
    wos = pd.DataFrame(ledger.work_orders)
    wos["anomaly_id"] = wos.anomaly_key.map(key_to_id)
    wos = wos.sort_values(["raised_date", "anomaly_id"]).reset_index(drop=True)
    wos.insert(0, "work_order_id", np.arange(1, len(wos) + 1))

    bleeds = pd.DataFrame(ledger.bleeds).sort_values(["bleed_date", "annulus_id"]).reset_index(drop=True)
    bleeds.insert(0, "bleed_id", np.arange(1, len(bleeds) + 1))

    readings = pd.DataFrame(ledger.readings, columns=["annulus_id", "reading_date", "pressure_psi", "source", "channel"])

    # ---- data-quality defects ----------------------------------------------
    tests, anomalies, wos = _inject_record_defects(tests, elements, anomalies, wos, ledger, rng)
    legacy = readings[readings.channel == "LEGACY"]
    current = readings[readings.channel != "LEGACY"]
    current = _inject_reading_defects(current, ledger, rng)
    logbook = _legacy_logbook(legacy, annuli, wells, ledger, rng)

    # ---- write source extracts ---------------------------------------------
    conds = []
    for w in wells.itertuples():
        c = cond[w.well_id]
        conds.append(pd.DataFrame({"well_id": w.well_id, "condition_date": days.strftime("%Y-%m-%d"),
                                   "is_flowing": c["flowing"].astype(int),
                                   "wellhead_temp_f": np.round(c["temp"], 1), "thp_psi": np.round(c["thp"], 0)}))
    files = {
        "master_field.csv": FIELDS,
        "master_facility.csv": FACILITIES,
        "master_well.csv": wells.drop(columns=["casing_program"]),
        "master_casing_string.csv": casing,
        "master_annulus.csv": annuli.drop(columns=["mawop_psi"]),
        "master_barrier_element.csv": elements,
        "scada_well_daily_condition.csv": pd.concat(conds, ignore_index=True),
        "scada_annulus_pressure.csv": current[current.channel == "SCADA"].assign(
            reading_date=lambda x: x.reading_date.dt.strftime("%Y-%m-%d")).drop(columns=["channel"]),
        "wims_manual_annulus_pressure_2025.csv": current[current.channel == "MANUAL"].assign(
            reading_date=lambda x: x.reading_date.dt.strftime("%Y-%m-%d")).drop(columns=["channel"]),
        "legacy_charlie_annulus_logbook_2024.csv": logbook,
        "wims_annulus_bleed_event.csv": bleeds.assign(bleed_date=_iso(bleeds.bleed_date)),
        "wims_integrity_test.csv": tests.assign(test_date=_iso(tests.test_date), due_date=_iso(tests.due_date)),
        "wims_anomaly.csv": anomalies.drop(columns=["anomaly_key"]).assign(
            detected_date=_iso(anomalies.detected_date), closed_date=_iso(anomalies.closed_date)),
        "cmms_work_order.csv": wos.drop(columns=["anomaly_key"]).assign(
            raised_date=_iso(wos.raised_date), completed_date=_iso(wos.completed_date)),
    }
    for name, df in files.items():
        df.to_csv(out_dir / name, index=False)

    pd.DataFrame(ledger.annulus_truth).to_csv(truth_dir / "annulus_truth.csv", index=False)
    pd.DataFrame(ledger.element_truth).to_csv(truth_dir / "element_truth.csv", index=False)
    pd.DataFrame(ledger.dq_truth).to_csv(truth_dir / "dq_injections.csv", index=False)
    pd.DataFrame([{"vendor": k, "true_time_ratio": v} for k, v in VENDOR_TIME_RATIO.items()]
                 + [{"vendor": "H2S service", "true_time_ratio": H2S_TIME_RATIO}]).to_csv(
        truth_dir / "reliability_truth.csv", index=False)
    return {name: len(df) for name, df in files.items()}


if __name__ == "__main__":  # pragma: no cover
    for k, v in generate().items():
        print(f"{k:45s} {v:>9,d}")
