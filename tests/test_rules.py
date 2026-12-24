"""Rule engine: MAWOP, diagnostic test classification, categorization precedence, SQL parity."""
from __future__ import annotations

import pandas as pd
import pytest

from wims.database import compute_status, month_ends, sql_status
from wims.generate import CASING_PROGRAMS
from wims.rules import calculate_mawop, categorize_wells, diagnose_bleed_test


def _well(program: str, drop_conductor: bool = False):
    rows = [{"casing_id": i, "well_id": 1, "string_order": o, "string_type": t, "miyp_psi": float(b),
             "collapse_psi": float(c)} for i, (o, t, _, _, _, _, b, c) in enumerate(CASING_PROGRAMS[program], start=1)]
    casing = pd.DataFrame(rows)
    if drop_conductor:
        casing = casing[casing.string_type != "CONDUCTOR"]
    annuli = pd.DataFrame({"annulus_id": [1, 2, 3], "well_id": 1, "annulus_name": list("ABC"),
                           "inner_casing_id": [1, 2, 3], "outer_casing_id": [2, 3, 4]})
    return annuli, casing


@pytest.mark.parametrize("program, expected", [
    # hand calculation from API 5CT ratings:
    # OIL A: min(0.5*8160, 0.8*6870, 0.75*7500) = 4080 ; B: min(0.5*6870, 0.8*3450, 0.75*7020) = 2760
    # OIL C: min(0.5*3450, 0.8*2110, 0.75*4750) = 1688 ; GAS A: min(0.5*6870, 0.8*5380, 0.75*6290) = 3435
    # GAS B: min(0.5*5380, 0.8*2250, 0.75*4750) = 1800 ; GAS C: min(0.5*2250, 0.8*1896, 0.75*2670) = 1125
    ("OIL", [(4080.0, "50% MIYP outer string"), (2760.0, "80% MIYP next outer string"),
             (1688.0, "80% MIYP next outer string")]),
    ("GAS", [(3435.0, "50% MIYP outer string"), (1800.0, "80% MIYP next outer string"),
             (1125.0, "50% MIYP outer string")]),
])
def test_mawop_matches_hand_calculation(cfg, program, expected):
    annuli, casing = _well(program)
    res = calculate_mawop(annuli, casing, cfg).set_index("annulus_id")
    for aid, (psi, basis) in enumerate(expected, start=1):
        assert res.loc[aid, "mawop_psi"] == pytest.approx(psi, abs=0.1)
        assert res.loc[aid, "mawop_basis"] == basis


def test_mawop_without_next_outer_string_uses_remaining_limits(cfg):
    annuli, casing = _well("OIL", drop_conductor=True)
    res = calculate_mawop(annuli, casing, cfg).set_index("annulus_id")
    assert res.loc[3, "mawop_psi"] == pytest.approx(0.5 * 3450)  # 80% next-outer term is gone
    assert res.loc[3, "mawop_basis"] == "50% MIYP outer string"


@pytest.mark.parametrize("initial, final, buildup, returns, hours, expected", [
    (900, 250, 0, "GAS", 24, "SCP"),            # cannot bleed to zero in 24 h
    (900, 250, 0, "GAS", 4, "INCONCLUSIVE"),    # stopped before 24 h
    (900, 3, 120, "GAS", 3, "SCP"),             # rebuilds 120 psi in 24 h
    (150, 3, 20, "GAS", 3, "SCP"),              # small annulus: 20 psi > 10% of 150
    (150, 3, 8, "LIQUID", 3, "THERMAL"),        # below the 10 psi floor, liquid returns
    (900, 3, 30, "LIQUID", 3, "THERMAL"),       # 30 psi < 50 psi limit
    (900, 3, 30, "GAS", 3, "INCONCLUSIVE"),     # gas but no clear rebuild: repeat the test
])
def test_diagnostic_test_classification(cfg, initial, final, buildup, returns, hours, expected):
    assert diagnose_bleed_test(initial, final, buildup, returns, hours, cfg) == expected


def test_categorization_precedence(cfg):
    wells = pd.DataFrame({"well_id": range(1, 9)})
    latest = pd.DataFrame([
        (1, "A", 3500.0, 3435.0),   # above MAWOP -> RED even with nothing else
        (2, "A", 50.0, 3435.0), (3, "B", 50.0, 1800.0), (4, "A", 3000.0, 3435.0),
        (5, "A", 50.0, 3435.0), (6, "B", 150.0, 1800.0), (7, "A", 20.0, 3435.0), (8, "A", 10.0, 3435.0),
    ], columns=["well_id", "annulus_name", "pressure_psi", "mawop_psi"])
    anoms = pd.DataFrame([
        (2, "BARRIER_ELEMENT_FAILURE", "PRIMARY", "HIGH", "SCSSV failure"),
        (2, "SUSTAINED_CASING_PRESSURE", "SECONDARY", "MEDIUM", "B-annulus SCP"),
        (3, "SUSTAINED_CASING_PRESSURE", "SECONDARY", "MEDIUM", "B-annulus SCP"),
        (7, "LEAK_RATE_TREND", "SECONDARY", "LOW", "LMV leak-rate trend"),
        (4, "LEAK_RATE_TREND", "PRIMARY", "LOW", "SCSSV leak-rate trend"),   # lower rule, must not win
    ], columns=["well_id", "anomaly_type", "envelope", "severity", "label"])
    comp = pd.DataFrame([(5, "AAV", 1), (6, "LMV", 0), (1, "UMV", 1)], columns=["well_id", "element_type", "is_overdue"])
    res = categorize_wells(wells, latest, anoms, comp, cfg).set_index("well_id")["rule_code"]
    assert res.to_dict() == {
        1: "RED_ABOVE_MAWOP", 2: "RED_DUAL_ENVELOPE", 3: "ORANGE_SINGLE_ENVELOPE", 4: "ORANGE_APPROACHING_MAWOP",
        5: "YELLOW_OVERDUE_TEST", 6: "YELLOW_ANNULUS_ABOVE_100", 7: "YELLOW_LOW_ANOMALY", 8: "GREEN"}


def test_python_and_sql_categorization_agree_every_month(built, cfg):
    con = built["con"]
    for d in month_ends(cfg):
        py = compute_status(con, d, cfg)
        sq = sql_status(con, d, cfg)
        m = py.merge(sq, on="well_id", suffixes=("_py", "_sql"))
        assert len(m) == 160
        bad = m[(m["category_py"] != m["category_sql"]) | (m["rule_code_py"] != m["rule_code_sql"])]
        assert bad.empty, f"{d:%Y-%m}: {bad.head().to_dict('records')}"
