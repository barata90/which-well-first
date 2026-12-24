"""Data-quality rules find the defects injected by the generator (seed 42)."""
from __future__ import annotations

import pandas as pd

from wims.quality import RULES, evaluate_against_truth


def test_every_rule_has_an_owner_and_a_dimension():
    assert len({r.rule_id for r in RULES}) == len(RULES)
    for r in RULES:
        assert r.data_owner and r.dimension and r.description


def test_injected_defects_are_caught(built):
    ev = evaluate_against_truth(built["con"], built["dq_truth"]).set_index("rule_id")
    assert (ev["recall_pct"] >= 95).all(), ev[ev["recall_pct"] < 95]


def test_reading_rules_are_precise(built):
    ev = evaluate_against_truth(built["con"], built["dq_truth"]).set_index("rule_id")
    prec = ev["precision_pct"].dropna()
    # DQ09 is an investigative rule: a weekly onshore reading can drop for a physical reason the
    # bleed log, temperature and tubing pressure do not fully explain, so its bar is lower.
    strict = prec.drop(index="DQ09", errors="ignore")
    assert (strict >= 95).all(), strict[strict < 95]
    assert prec.get("DQ09", 100) >= 75


def test_flagged_readings_are_excluded_from_analytics_but_not_deleted(built):
    con = built["con"]
    n_all = con.execute("SELECT COUNT(*) FROM annulus_pressure_reading").fetchone()[0]
    n_flag = con.execute("""SELECT COUNT(DISTINCT e.record_id) FROM dq_exception e JOIN dq_rule r ON r.rule_id = e.rule_id
                            WHERE r.excludes_from_analytics = 1 AND e.table_name = 'annulus_pressure_reading'""").fetchone()[0]
    n_valid = pd.read_sql_query("SELECT COUNT(*) n FROM vw_valid_reading", con)["n"][0]
    n_null = con.execute("SELECT COUNT(*) FROM annulus_pressure_reading WHERE pressure_psi IS NULL").fetchone()[0]
    assert n_all == built["log"]["scada_readings"] + built["log"]["legacy_readings"] + built["log"]["manual_readings"]
    # every valid reading is unflagged; null readings are flagged by DQ01 and excluded too
    assert n_valid <= n_all - n_flag + n_null
    assert n_valid > 0.99 * (n_all - n_flag)
