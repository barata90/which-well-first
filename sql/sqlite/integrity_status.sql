-- =====================================================================
-- Well integrity categorization in pure SQL (SQLite).
-- Mirror of rules.categorize_wells and wims.usp_RefreshWellIntegrityStatus.
-- First matching rule wins. tests/test_rules.py checks parity with Python
-- for every month-end of the study window.
-- =====================================================================
WITH p AS (SELECT * FROM report_param WHERE param_id = 1),
press AS (
    SELECT l.well_id,
           MAX(CASE WHEN l.pressure_psi > l.mawop_psi                    THEN 1 ELSE 0 END) AS above_mawop,
           MAX(CASE WHEN l.pressure_psi > p.approach_ratio * l.mawop_psi THEN 1 ELSE 0 END) AS approaching,
           MAX(CASE WHEN l.pressure_psi > p.monitor_threshold_psi        THEN 1 ELSE 0 END) AS above_monitor
    FROM vw_annulus_latest l CROSS JOIN p
    GROUP BY l.well_id
),
anom AS (
    SELECT o.well_id,
           MAX(CASE WHEN o.envelope = 'PRIMARY'   AND o.severity IN ('MEDIUM','HIGH')
                     AND o.anomaly_type IN ('BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE') THEN 1 ELSE 0 END) AS primary_breach,
           MAX(CASE WHEN o.envelope = 'SECONDARY' AND o.severity IN ('MEDIUM','HIGH')
                     AND o.anomaly_type IN ('BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE') THEN 1 ELSE 0 END) AS secondary_breach,
           MAX(CASE WHEN o.severity = 'LOW' THEN 1 ELSE 0 END) AS low_open
    FROM vw_open_anomaly o
    GROUP BY o.well_id
),
overdue AS (
    SELECT c.well_id, SUM(c.is_overdue) AS n_overdue
    FROM vw_test_compliance c
    GROUP BY c.well_id
)
SELECT  w.well_id,
        CASE
            WHEN COALESCE(pr.above_mawop, 0) = 1                                         THEN 'RED'
            WHEN COALESCE(an.primary_breach, 0) = 1 AND COALESCE(an.secondary_breach, 0) = 1 THEN 'RED'
            WHEN COALESCE(an.primary_breach, 0) = 1 OR  COALESCE(an.secondary_breach, 0) = 1 THEN 'ORANGE'
            WHEN COALESCE(pr.approaching, 0) = 1                                         THEN 'ORANGE'
            WHEN COALESCE(od.n_overdue, 0) > 0                                           THEN 'YELLOW'
            WHEN COALESCE(pr.above_monitor, 0) = 1                                       THEN 'YELLOW'
            WHEN COALESCE(an.low_open, 0) = 1                                            THEN 'YELLOW'
            ELSE 'GREEN'
        END AS category,
        CASE
            WHEN COALESCE(pr.above_mawop, 0) = 1                                         THEN 'RED_ABOVE_MAWOP'
            WHEN COALESCE(an.primary_breach, 0) = 1 AND COALESCE(an.secondary_breach, 0) = 1 THEN 'RED_DUAL_ENVELOPE'
            WHEN COALESCE(an.primary_breach, 0) = 1 OR  COALESCE(an.secondary_breach, 0) = 1 THEN 'ORANGE_SINGLE_ENVELOPE'
            WHEN COALESCE(pr.approaching, 0) = 1                                         THEN 'ORANGE_APPROACHING_MAWOP'
            WHEN COALESCE(od.n_overdue, 0) > 0                                           THEN 'YELLOW_OVERDUE_TEST'
            WHEN COALESCE(pr.above_monitor, 0) = 1                                       THEN 'YELLOW_ANNULUS_ABOVE_100'
            WHEN COALESCE(an.low_open, 0) = 1                                            THEN 'YELLOW_LOW_ANOMALY'
            ELSE 'GREEN'
        END AS rule_code
FROM well w
LEFT JOIN press pr  ON pr.well_id = w.well_id
LEFT JOIN anom an   ON an.well_id = w.well_id
LEFT JOIN overdue od ON od.well_id = w.well_id
ORDER BY w.well_id;
