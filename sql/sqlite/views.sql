-- =====================================================================
-- WIMS reporting views (SQLite). Same logic as the table-valued functions
-- in sql/sqlserver/02_views_procs.sql. Every view reads the as-of date
-- from report_param, so any past month can be reproduced exactly.
-- Readings flagged by a data-quality rule with excludes_from_analytics = 1
-- are ignored; they stay in the table for the data steward to correct.
-- =====================================================================

DROP VIEW IF EXISTS vw_valid_reading;
CREATE VIEW vw_valid_reading AS
SELECT r.reading_id, r.annulus_id, r.reading_date, r.pressure_psi, r.source
FROM annulus_pressure_reading r
WHERE r.pressure_psi IS NOT NULL
  AND r.reading_date <= (SELECT as_of_date FROM report_param WHERE param_id = 1)
  AND NOT EXISTS (
        SELECT 1
        FROM dq_exception e
        JOIN dq_rule dr ON dr.rule_id = e.rule_id
        WHERE dr.excludes_from_analytics = 1
          AND e.table_name = 'annulus_pressure_reading'
          AND e.record_id = r.reading_id);

-- Latest valid reading per annulus against MAWOP
DROP VIEW IF EXISTS vw_annulus_latest;
CREATE VIEW vw_annulus_latest AS
WITH p AS (SELECT * FROM report_param WHERE param_id = 1),
ranked AS (
    SELECT v.*,
           ROW_NUMBER() OVER (PARTITION BY v.annulus_id
                              ORDER BY v.reading_date DESC, v.pressure_psi DESC) AS rn
    FROM vw_valid_reading v
)
SELECT  w.well_id,
        w.well_name,
        a.annulus_id,
        a.annulus_name,
        a.mawop_psi,
        r.reading_date,
        r.pressure_psi,
        ROUND(r.pressure_psi / a.mawop_psi, 3)                                  AS pct_of_mawop,
        CAST(julianday(p.as_of_date) - julianday(r.reading_date) AS INTEGER)    AS reading_age_days,
        CASE WHEN r.pressure_psi > a.mawop_psi                    THEN 'ABOVE_MAWOP'
             WHEN r.pressure_psi > p.approach_ratio * a.mawop_psi THEN 'APPROACHING_MAWOP'
             WHEN r.pressure_psi > p.monitor_threshold_psi        THEN 'ABOVE_MONITOR_THRESHOLD'
             ELSE 'WITHIN_LIMITS' END                                           AS pressure_state
FROM ranked r
CROSS JOIN p
JOIN annulus a ON a.annulus_id = r.annulus_id
JOIN well w    ON w.well_id    = a.well_id
WHERE r.rn = 1;

-- Barrier elements in service at the as-of date with their test status
DROP VIEW IF EXISTS vw_test_compliance;
CREATE VIEW vw_test_compliance AS
WITH p AS (SELECT * FROM report_param WHERE param_id = 1),
active AS (
    SELECT be.*
    FROM barrier_element be, p
    WHERE be.install_date <= p.as_of_date
      AND (be.removed_date IS NULL OR be.removed_date > p.as_of_date)
),
last_test AS (
    SELECT t.element_id, MAX(t.test_date) AS last_test_date
    FROM integrity_test t, p
    WHERE t.test_date <= p.as_of_date
    GROUP BY t.element_id
),
open_failure AS (
    SELECT DISTINCT an.element_id
    FROM anomaly an, p
    WHERE an.anomaly_type = 'BARRIER_ELEMENT_FAILURE'
      AND an.detected_date <= p.as_of_date
      AND (an.closed_date IS NULL OR an.closed_date > p.as_of_date)
),
base AS (
    SELECT  w.well_id, w.well_name, f.field_code, f.location_type,
            fac.facility_code, fac.is_manned, fac.facility_type,
            a.element_id, a.element_type, a.envelope, a.manufacturer, tr.interval_days,
            COALESCE(lt.last_test_date, a.install_date) AS reference_date,
            date(COALESCE(lt.last_test_date, a.install_date), '+' || tr.interval_days || ' days') AS next_due_date,
            CASE WHEN ofl.element_id IS NOT NULL THEN 1 ELSE 0 END AS awaiting_repair
    FROM active a
    JOIN well w            ON w.well_id = a.well_id
    JOIN facility fac      ON fac.facility_id = w.facility_id
    JOIN field f           ON f.field_id = w.field_id
    JOIN test_requirement tr ON tr.element_type = a.element_type AND tr.location_type = f.location_type
    LEFT JOIN last_test lt ON lt.element_id = a.element_id
    LEFT JOIN open_failure ofl ON ofl.element_id = a.element_id
)
SELECT  b.*,
        CASE WHEN b.awaiting_repair = 0 AND b.next_due_date < p.as_of_date THEN 1 ELSE 0 END AS is_overdue,
        CASE WHEN b.awaiting_repair = 0 AND b.next_due_date < p.as_of_date
             THEN CAST(julianday(p.as_of_date) - julianday(b.next_due_date) AS INTEGER) ELSE 0 END AS days_overdue
FROM base b CROSS JOIN p;

-- Anomalies open at the as-of date, with the envelope they affect and a readable label
DROP VIEW IF EXISTS vw_open_anomaly;
CREATE VIEW vw_open_anomaly AS
WITH p AS (SELECT * FROM report_param WHERE param_id = 1)
SELECT  an.anomaly_id,
        an.well_id,
        w.well_name,
        f.field_code,
        an.anomaly_type,
        an.envelope,
        an.severity,
        an.detected_date,
        CAST(julianday(p.as_of_date) - julianday(an.detected_date) AS INTEGER) AS age_days,
        CASE an.anomaly_type
            WHEN 'BARRIER_ELEMENT_FAILURE'   THEN be.element_type || ' failure'
            WHEN 'SUSTAINED_CASING_PRESSURE' THEN a.annulus_name || '-annulus SCP'
            WHEN 'ANNULUS_ABOVE_MAWOP'       THEN a.annulus_name || '-annulus above MAWOP'
            WHEN 'LEAK_RATE_TREND'           THEN be.element_type || ' leak-rate trend'
        END AS label
FROM anomaly an
CROSS JOIN p
JOIN well w  ON w.well_id = an.well_id
JOIN field f ON f.field_id = w.field_id
LEFT JOIN barrier_element be ON be.element_id = an.element_id
LEFT JOIN annulus a          ON a.annulus_id  = an.annulus_id
WHERE an.detected_date <= p.as_of_date
  AND (an.closed_date IS NULL OR an.closed_date > p.as_of_date);

-- Latest status per well for the dashboard and Power BI
DROP VIEW IF EXISTS vw_well_integrity_dashboard;
CREATE VIEW vw_well_integrity_dashboard AS
SELECT  w.well_id,
        w.well_name,
        f.field_code,
        f.location_type,
        fac.facility_code,
        fac.is_manned,
        w.well_type,
        w.fluid_type,
        w.h2s_flag,
        w.well_status,
        s.status_date,
        s.category,
        s.rule_code,
        s.rationale
FROM well w
JOIN field f      ON f.field_id = w.field_id
JOIN facility fac ON fac.facility_id = w.facility_id
LEFT JOIN well_integrity_status s
       ON s.well_id = w.well_id
      AND s.status_date = (SELECT MAX(s2.status_date) FROM well_integrity_status s2 WHERE s2.well_id = w.well_id);
