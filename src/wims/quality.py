"""Data-quality rule engine.

Each rule is a SQL query that returns the offending rows of one table
(record_id, record_ref, detail) plus a population query for the pass rate.
Results go to ``dq_exception``; rules flagged ``excludes_from_analytics``
remove the offending rows from the analytics views without deleting them.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass

import pandas as pd

READING_REF = "w.well_name || ' ' || a.annulus_name || '-ann ' || r.reading_date"
READING_JOIN = ("annulus_pressure_reading r JOIN annulus a ON a.annulus_id = r.annulus_id "
                "JOIN well w ON w.well_id = a.well_id")


@dataclass(frozen=True)
class DQRule:
    rule_id: str
    dimension: str
    table_name: str
    description: str
    severity: str
    excludes_from_analytics: int
    data_owner: str
    sql: str
    population_sql: str


RULES: list[DQRule] = [
    DQRule("DQ01", "COMPLETENESS", "annulus_pressure_reading", "Pressure value missing (NULL)", "LOW", 1,
           "Production engineering (SCADA)",
           f"SELECT r.reading_id, {READING_REF}, 'pressure is NULL' FROM {READING_JOIN} WHERE r.pressure_psi IS NULL",
           "SELECT COUNT(*) FROM annulus_pressure_reading"),
    DQRule("DQ02", "VALIDITY", "annulus_pressure_reading", "Negative gauge pressure", "MEDIUM", 1,
           "Production engineering (SCADA)",
           f"SELECT r.reading_id, {READING_REF}, 'value ' || r.pressure_psi || ' psi' FROM {READING_JOIN} "
           "WHERE r.pressure_psi < 0",
           "SELECT COUNT(*) FROM annulus_pressure_reading WHERE pressure_psi IS NOT NULL"),
    DQRule("DQ03", "VALIDITY", "annulus_pressure_reading",
           "Isolated spike (>4x both neighbours) or value above the outer-string burst rating", "HIGH", 1,
           "Production engineering (SCADA)",
           """WITH s AS (
                 SELECT r.reading_id, r.annulus_id, r.reading_date, r.pressure_psi, r.source,
                        LAG(r.pressure_psi)  OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS prv,
                        LEAD(r.pressure_psi) OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS nxt
                 FROM annulus_pressure_reading r WHERE r.pressure_psi >= 0)
               SELECT s.reading_id, w.well_name || ' ' || a.annulus_name || '-ann ' || s.reading_date,
                      'value ' || s.pressure_psi || ' psi; neighbours ' || s.prv || ' / ' || s.nxt
               FROM s JOIN annulus a ON a.annulus_id = s.annulus_id
                      JOIN well w ON w.well_id = a.well_id
                      JOIN casing_string cs ON cs.casing_id = a.outer_casing_id
               WHERE s.pressure_psi > cs.miyp_psi
                  OR (s.source = 'SCADA' AND s.prv IS NOT NULL AND s.nxt IS NOT NULL
                      AND s.pressure_psi > 4 * MAX(s.prv, s.nxt)
                      AND s.pressure_psi > s.prv + 100 AND s.pressure_psi > s.nxt + 100)""",
           "SELECT COUNT(*) FROM annulus_pressure_reading WHERE pressure_psi >= 0"),
    DQRule("DQ04", "VALIDITY", "annulus_pressure_reading",
           "Manual entry 4.5-12x one neighbour and >3x the other, not confirmed by a same-day bleed: kPa typed as psi", "HIGH", 1,
           "Field operations (manual readings)",
           """WITH s AS (
                 SELECT r.reading_id, r.annulus_id, r.reading_date, r.pressure_psi,
                        LAG(r.pressure_psi)  OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS prv,
                        LEAD(r.pressure_psi) OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS nxt
                 FROM annulus_pressure_reading r
                 WHERE r.source = 'MANUAL' AND r.pressure_psi > 0)
               SELECT s.reading_id, w.well_name || ' ' || a.annulus_name || '-ann ' || s.reading_date,
                      'value ' || s.pressure_psi || ' psi; neighbours ' || s.prv || ' / ' || s.nxt
               FROM s JOIN annulus a ON a.annulus_id = s.annulus_id JOIN well w ON w.well_id = a.well_id
               WHERE s.pressure_psi > 100
                 AND ((s.prv > 10 AND s.pressure_psi / s.prv BETWEEN 4.5 AND 12
                       AND (s.nxt IS NULL OR s.pressure_psi > 3 * s.nxt))
                   OR (s.nxt > 10 AND s.pressure_psi / s.nxt BETWEEN 4.5 AND 12
                       AND (s.prv IS NULL OR s.pressure_psi > 3 * s.prv)))
                 AND NOT EXISTS (SELECT 1 FROM annulus_bleed_event b      -- a real peak is bled the same day
                                 WHERE b.annulus_id = s.annulus_id AND b.bleed_date = s.reading_date
                                   AND ABS(b.start_psi - s.pressure_psi) < 0.3 * s.pressure_psi)""",
           "SELECT COUNT(*) FROM annulus_pressure_reading WHERE source = 'MANUAL'"),
    DQRule("DQ05", "UNIQUENESS", "annulus_pressure_reading",
           "More than one reading for the same annulus and date (extra rows flagged)", "MEDIUM", 1,
           "Field operations (manual readings)",
           f"""SELECT r.reading_id, {READING_REF}, 'duplicate of reading ' || k.first_id
               FROM {READING_JOIN}
               JOIN (SELECT annulus_id, reading_date, MIN(reading_id) AS first_id
                     FROM annulus_pressure_reading GROUP BY annulus_id, reading_date HAVING COUNT(*) > 1) k
                 ON k.annulus_id = r.annulus_id AND k.reading_date = r.reading_date
               WHERE r.reading_id > k.first_id""",
           "SELECT COUNT(*) FROM annulus_pressure_reading"),
    DQRule("DQ06", "VALIDITY", "annulus_pressure_reading", "Reading dated after the reporting date", "MEDIUM", 1,
           "Field operations (manual readings)",
           f"SELECT r.reading_id, {READING_REF}, 'future date' FROM {READING_JOIN} "
           "WHERE r.reading_date > (SELECT as_of_date FROM report_param)",
           "SELECT COUNT(*) FROM annulus_pressure_reading"),
    DQRule("DQ07", "VALIDITY", "annulus_pressure_reading",
           "Stuck transmitter: same non-zero SCADA value for 14 or more consecutive readings", "HIGH", 1,
           "Instrumentation",
           """WITH s AS (
                 SELECT reading_id, annulus_id, reading_date, pressure_psi,
                        LAG(pressure_psi) OVER (PARTITION BY annulus_id ORDER BY reading_date, reading_id) AS prv
                 FROM annulus_pressure_reading WHERE source = 'SCADA' AND pressure_psi IS NOT NULL),
               g AS (
                 SELECT s.*, SUM(CASE WHEN prv = pressure_psi THEN 0 ELSE 1 END)
                        OVER (PARTITION BY annulus_id ORDER BY reading_date, reading_id ROWS UNBOUNDED PRECEDING) AS grp
                 FROM s),
               runs AS (
                 SELECT annulus_id, grp, COUNT(*) AS n, MIN(reading_date) AS d0, MAX(reading_date) AS d1,
                        MAX(pressure_psi) AS p
                 FROM g GROUP BY annulus_id, grp HAVING COUNT(*) >= 14 AND MAX(pressure_psi) > 5)
               SELECT g.reading_id, w.well_name || ' ' || a.annulus_name || '-ann ' || g.reading_date,
                      'flat at ' || runs.p || ' psi for ' || runs.n || ' readings (' || runs.d0 || ' to ' || runs.d1 || ')'
               FROM g JOIN runs ON runs.annulus_id = g.annulus_id AND runs.grp = g.grp
                      JOIN annulus a ON a.annulus_id = g.annulus_id JOIN well w ON w.well_id = a.well_id""",
           "SELECT COUNT(*) FROM annulus_pressure_reading WHERE source = 'SCADA' AND pressure_psi IS NOT NULL"),
    DQRule("DQ08", "TIMELINESS", "annulus",
           "No valid reading within the expected frequency (SCADA 7 days, manual 21 days)", "HIGH", 0,
           "Production engineering (SCADA)",
           """WITH p AS (SELECT as_of_date FROM report_param),
               last AS (
                 SELECT r.annulus_id, MAX(r.reading_date) AS last_date, MAX(r.source) AS source
                 FROM annulus_pressure_reading r, p
                 WHERE r.pressure_psi IS NOT NULL AND r.reading_date <= p.as_of_date
                 GROUP BY r.annulus_id)
               SELECT a.annulus_id, w.well_name || ' ' || a.annulus_name || '-ann',
                      'last valid reading ' || COALESCE(l.last_date, 'never')
               FROM annulus a JOIN well w ON w.well_id = a.well_id
               LEFT JOIN last l ON l.annulus_id = a.annulus_id
               CROSS JOIN p
               WHERE l.last_date IS NULL
                  OR julianday(p.as_of_date) - julianday(l.last_date) >
                     CASE WHEN l.source = 'SCADA' THEN 7 ELSE 21 END""",
           "SELECT COUNT(*) FROM annulus"),
    DQRule("DQ09", "CONSISTENCY", "annulus_pressure_reading",
           "Pressure drop >35% and >150 psi not explained by a logged bleed, cooling or a tubing-pressure drop", "MEDIUM", 0,
           "Field operations (bleed log)",
           """WITH s AS (
                 SELECT r.reading_id, r.annulus_id, r.reading_date, r.pressure_psi,
                        LAG(r.pressure_psi) OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS prv,
                        LAG(r.reading_date) OVER (PARTITION BY r.annulus_id ORDER BY r.reading_date, r.reading_id) AS prv_date
                 FROM annulus_pressure_reading r
                 WHERE r.pressure_psi >= 0
                   AND NOT EXISTS (SELECT 1 FROM dq_exception e WHERE e.table_name = 'annulus_pressure_reading'
                                   AND e.record_id = r.reading_id AND e.rule_id IN ('DQ03','DQ04','DQ05','DQ07')))
               SELECT s.reading_id, w.well_name || ' ' || a.annulus_name || '-ann ' || s.reading_date,
                      'drop ' || s.prv || ' -> ' || s.pressure_psi || ' psi since ' || s.prv_date
               FROM s JOIN annulus a ON a.annulus_id = s.annulus_id JOIN well w ON w.well_id = a.well_id
               LEFT JOIN well_daily_condition c0 ON c0.well_id = a.well_id AND c0.condition_date = s.prv_date
               LEFT JOIN well_daily_condition c1 ON c1.well_id = a.well_id AND c1.condition_date = s.reading_date
               WHERE s.prv - s.pressure_psi > 150 AND s.pressure_psi < 0.65 * s.prv
                 AND COALESCE(c0.wellhead_temp_f - c1.wellhead_temp_f, 0) < 5
                 AND COALESCE(c0.thp_psi - c1.thp_psi, 0) < 0.3 * COALESCE(c0.thp_psi, 1e9)
                 AND NOT EXISTS (SELECT 1 FROM annulus_bleed_event b
                                 WHERE b.annulus_id = s.annulus_id
                                   AND b.bleed_date BETWEEN s.prv_date AND s.reading_date)""",
           "SELECT COUNT(*) FROM annulus_pressure_reading WHERE pressure_psi >= 0"),
    DQRule("DQ10", "CONSISTENCY", "integrity_test", "Result PASS but leak rate above the acceptance criterion",
           "HIGH", 0, "Well integrity engineering",
           """SELECT t.test_id, w.well_name || ' ' || be.element_type || ' ' || t.test_date,
                     'leak ' || t.leak_rate || ' ' || t.leak_unit || ' > ' ||
                     CASE t.leak_unit WHEN 'SCF_MIN' THEN tr.accept_gas_scfmin ELSE tr.accept_liquid_ccmin END
              FROM integrity_test t
              JOIN barrier_element be ON be.element_id = t.element_id
              JOIN well w ON w.well_id = be.well_id
              JOIN field f ON f.field_id = w.field_id
              JOIN test_requirement tr ON tr.element_type = be.element_type AND tr.location_type = f.location_type
              WHERE t.result = 'PASS'
                AND t.leak_rate > CASE t.leak_unit WHEN 'SCF_MIN' THEN tr.accept_gas_scfmin
                                                   ELSE tr.accept_liquid_ccmin END""",
           "SELECT COUNT(*) FROM integrity_test"),
    DQRule("DQ11", "CONSISTENCY", "integrity_test", "Test dated outside the life of the element (wrong element?)",
           "HIGH", 1, "Well integrity engineering",
           """SELECT t.test_id, w.well_name || ' ' || be.element_type || ' ' || t.test_date,
                     'element installed ' || be.install_date || ', removed ' || COALESCE(be.removed_date, '-')
              FROM integrity_test t
              JOIN barrier_element be ON be.element_id = t.element_id
              JOIN well w ON w.well_id = be.well_id
              WHERE t.test_date > COALESCE(be.removed_date, '9999-12-31')
                 OR t.test_date < be.install_date""",
           "SELECT COUNT(*) FROM integrity_test"),
    DQRule("DQ12", "VALIDITY", "integrity_test", "Test dated after the reporting date", "MEDIUM", 1,
           "Well integrity engineering",
           """SELECT t.test_id, w.well_name || ' ' || be.element_type || ' ' || t.test_date, 'future date'
              FROM integrity_test t JOIN barrier_element be ON be.element_id = t.element_id
              JOIN well w ON w.well_id = be.well_id
              WHERE t.test_date > (SELECT as_of_date FROM report_param)""",
           "SELECT COUNT(*) FROM integrity_test"),
    DQRule("DQ13", "CONSISTENCY", "anomaly", "MEDIUM/HIGH anomaly closed without a completed work order", "HIGH", 0,
           "Well integrity engineering",
           """SELECT an.anomaly_id, w.well_name || ' ' || an.anomaly_type || ' ' || an.detected_date,
                     'closed ' || an.closed_date || '; no completed work order'
              FROM anomaly an JOIN well w ON w.well_id = an.well_id
              WHERE an.status = 'CLOSED' AND an.severity IN ('MEDIUM','HIGH')
                AND NOT EXISTS (SELECT 1 FROM work_order wo
                                WHERE wo.anomaly_id = an.anomaly_id AND wo.wo_status = 'COMPLETED')""",
           "SELECT COUNT(*) FROM anomaly WHERE status = 'CLOSED' AND severity IN ('MEDIUM','HIGH')"),
    DQRule("DQ14", "CONSISTENCY", "work_order", "Work order completed before it was raised", "MEDIUM", 0,
           "Maintenance planning (CMMS)",
           """SELECT wo.work_order_id, 'WO ' || wo.work_order_id, wo.raised_date || ' > ' || wo.completed_date
              FROM work_order wo WHERE wo.completed_date < wo.raised_date""",
           "SELECT COUNT(*) FROM work_order WHERE completed_date IS NOT NULL"),
    DQRule("DQ15", "COMPLETENESS", "annulus", "Annulus without a calculated MAWOP", "HIGH", 0,
           "Well integrity engineering",
           """SELECT a.annulus_id, w.well_name || ' ' || a.annulus_name || '-ann', 'MAWOP missing'
              FROM annulus a JOIN well w ON w.well_id = a.well_id WHERE a.mawop_psi IS NULL""",
           "SELECT COUNT(*) FROM annulus"),
    DQRule("DQ16", "INTEGRITY", "barrier_element", "More than one element in service in the same slot", "HIGH", 0,
           "Well integrity engineering",
           """WITH p AS (SELECT as_of_date FROM report_param),
               act AS (SELECT be.* FROM barrier_element be, p
                       WHERE be.install_date <= p.as_of_date
                         AND (be.removed_date IS NULL OR be.removed_date > p.as_of_date))
               SELECT x.element_id, w.well_name || ' ' || x.element_type, 'slot has ' || k.n || ' active elements'
               FROM act x
               JOIN (SELECT well_id, element_type, COALESCE(annulus_id, 0) AS slot, COUNT(*) AS n
                     FROM act GROUP BY well_id, element_type, COALESCE(annulus_id, 0) HAVING COUNT(*) > 1) k
                 ON k.well_id = x.well_id AND k.element_type = x.element_type AND k.slot = COALESCE(x.annulus_id, 0)
               JOIN well w ON w.well_id = x.well_id""",
           "SELECT COUNT(*) FROM barrier_element WHERE removed_date IS NULL"),
    DQRule("DQ17", "COMPLETENESS", "well_daily_condition", "Missing day in the daily well-condition series", "LOW", 0,
           "Production engineering (SCADA)",
           """WITH s AS (
                 SELECT well_id, condition_date,
                        LAG(condition_date) OVER (PARTITION BY well_id ORDER BY condition_date) AS prv
                 FROM well_daily_condition)
               SELECT NULL, w.well_name || ' ' || s.condition_date, 'gap since ' || s.prv
               FROM s JOIN well w ON w.well_id = s.well_id
               WHERE julianday(s.condition_date) - julianday(s.prv) > 1""",
           "SELECT COUNT(*) FROM well_daily_condition"),
]


SHORT_NAMES = {
    "DQ01": "Missing pressure value", "DQ02": "Negative pressure", "DQ03": "Spike / above burst rating",
    "DQ04": "kPa entered as psi", "DQ05": "Duplicate reading", "DQ06": "Reading in the future",
    "DQ07": "Stuck transmitter", "DQ08": "Reading overdue (timeliness)", "DQ09": "Unlogged bleed",
    "DQ10": "PASS above acceptance", "DQ11": "Test outside element life", "DQ12": "Test in the future",
    "DQ13": "Closed without work order", "DQ14": "WO completed before raised", "DQ15": "MAWOP missing",
    "DQ16": "Two elements in one slot", "DQ17": "Gap in daily conditions",
}


def run_quality(con: sqlite3.Connection, run_date: str) -> pd.DataFrame:
    """Run every rule, refresh dq_rule / dq_exception, return the scorecard."""
    con.execute("DELETE FROM dq_exception")
    con.execute("DELETE FROM dq_rule")
    con.executemany(
        "INSERT INTO dq_rule VALUES (?,?,?,?,?,?,?)",
        [(r.rule_id, r.dimension, r.table_name, r.description, r.severity, r.excludes_from_analytics, r.data_owner)
         for r in RULES],
    )
    rows = []
    for r in RULES:  # order matters: DQ09 uses the exceptions of DQ03-DQ07
        failing = con.execute(r.sql).fetchall()
        con.executemany(
            "INSERT INTO dq_exception(rule_id, table_name, record_id, record_ref, detail, run_date) VALUES (?,?,?,?,?,?)",
            [(r.rule_id, r.table_name, f[0], f[1], f[2], run_date) for f in failing],
        )
        population = con.execute(r.population_sql).fetchone()[0]
        rows.append({
            "rule_id": r.rule_id, "short_name": SHORT_NAMES[r.rule_id], "dimension": r.dimension,
            "table_name": r.table_name,
            "description": r.description, "severity": r.severity,
            "excluded_from_analytics": bool(r.excludes_from_analytics), "data_owner": r.data_owner,
            "records_checked": population, "records_failed": len(failing),
            "pass_rate_pct": round(100.0 * (1 - len(failing) / population), 3) if population else 100.0,
        })
    con.commit()
    return pd.DataFrame(rows)


def dimension_scores(scorecard: pd.DataFrame) -> pd.DataFrame:
    """Record-weighted pass rate per DQ dimension."""
    g = scorecard.groupby("dimension")[["records_checked", "records_failed"]].sum()
    g["pass_rate_pct"] = (100 * (1 - g["records_failed"] / g["records_checked"])).round(2)
    return g.reset_index()


# ---------------------------------------------------------------------------
# Validation against the synthetic ground truth (not available in real life)
# ---------------------------------------------------------------------------
def evaluate_against_truth(con: sqlite3.Connection, truth: pd.DataFrame) -> pd.DataFrame:
    """Recall of every injected defect: caught by its intended rule, or by any excluding rule."""
    ex = pd.read_sql_query(
        """SELECT e.rule_id, e.table_name, e.record_id, r.annulus_id, r.reading_date, a.well_id
           FROM dq_exception e
           LEFT JOIN annulus_pressure_reading r ON e.table_name = 'annulus_pressure_reading' AND r.reading_id = e.record_id
           LEFT JOIN annulus a ON a.annulus_id = COALESCE(r.annulus_id, CASE WHEN e.table_name = 'annulus' THEN e.record_id END)""",
        con)
    excluding = {r.rule_id for r in RULES if r.excludes_from_analytics}
    rd = ex[ex["annulus_id"].notna() & ex["reading_date"].notna()].copy()
    rd["key"] = "annulus_id=" + rd["annulus_id"].astype(int).astype(str) + ";date=" + rd["reading_date"]
    by_key = rd.groupby("key")["rule_id"].apply(set).to_dict()
    rows = []
    for t in truth.itertuples():
        kv = dict(part.split("=", 1) for part in t.key.split(";"))
        if t.rule_id == "DQ07":
            aid, d0, d1 = int(kv["annulus_id"]), kv["start"], kv["end"]
            seg = rd[(rd["annulus_id"] == aid) & (rd["reading_date"] >= d0) & (rd["reading_date"] <= d1)]
            hit = (seg["rule_id"] == "DQ07").any()
            hit_any = hit
        elif t.rule_id == "DQ08":
            wells = set(ex.loc[ex["rule_id"] == "DQ08", "well_id"].dropna().astype(int))
            hit = hit_any = int(kv["well_id"]) in wells
        elif t.rule_id == "DQ09":
            aid, d = int(kv["annulus_id"]), pd.Timestamp(kv["date"])
            near = rd[(rd["annulus_id"] == aid) & (rd["rule_id"] == "DQ09")]
            dd = pd.to_datetime(near["reading_date"])
            hit = hit_any = bool(((dd >= d) & (dd <= d + pd.Timedelta(days=8))).any())
        elif "test_id" in kv or "anomaly_id" in kv:
            rid = int(kv.get("test_id", kv.get("anomaly_id")))
            got = set(ex.loc[(ex["record_id"] == rid) & ex["table_name"].isin(["integrity_test", "anomaly"]), "rule_id"])
            hit, hit_any = t.rule_id in got, bool(got)
        else:
            got = by_key.get(t.key, set())
            hit, hit_any = t.rule_id in got, bool(got & excluding) or t.rule_id in got
        rows.append({"rule_id": t.rule_id, "detail": t.detail, "caught_by_rule": hit, "caught_by_any_rule": hit_any})
    res = pd.DataFrame(rows)
    out = res.groupby("rule_id").agg(injected=("detail", "size"), caught_by_rule=("caught_by_rule", "sum"),
                                     caught_by_any_rule=("caught_by_any_rule", "sum")).reset_index()
    out["recall_pct"] = (100 * out["caught_by_any_rule"] / out["injected"]).round(1)

    # precision for reading-level rules: share of flagged readings that are a known injected defect
    truth_keys = set(truth["key"])
    for kv in truth.loc[truth["rule_id"] == "DQ09", "key"]:  # DQ09 flags the reading after the unlogged bleed
        a, d = (p.split("=", 1)[1] for p in kv.split(";"))
        for k in range(0, 9):
            truth_keys.add(f"annulus_id={a};date={(pd.Timestamp(d) + pd.Timedelta(days=int(k))).date()}")
    flagged = rd[rd["rule_id"].isin(["DQ01", "DQ02", "DQ03", "DQ04", "DQ05", "DQ06", "DQ09"])].copy()
    known = flagged["key"].isin(truth_keys)
    # a DQ09 drop that follows an injected defect (e.g. a kPa value) is a true finding too
    det = pd.read_sql_query("SELECT record_id, detail FROM dq_exception WHERE rule_id = 'DQ09'", con)
    prev_date = det.set_index("record_id")["detail"].str.extract(r"since (\d{4}-\d{2}-\d{2})")[0]
    is9 = flagged["rule_id"] == "DQ09"
    prev_key = ("annulus_id=" + flagged.loc[is9, "annulus_id"].astype(int).astype(str) + ";date="
                + flagged.loc[is9, "record_id"].map(prev_date).fillna(""))
    known.loc[is9] = known.loc[is9] | prev_key.isin(truth_keys)
    prec = flagged.assign(known=known).groupby("rule_id").agg(
        flagged=("key", "size"), flagged_known_defect=("known", "sum")).reset_index()
    prec["precision_pct"] = (100 * prec["flagged_known_defect"] / prec["flagged"]).round(1)
    return out.merge(prec, on="rule_id", how="left")
