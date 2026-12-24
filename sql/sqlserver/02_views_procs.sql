/* =====================================================================
   WIMS reporting layer for SQL Server: inline table-valued functions,
   views and stored procedures. The logic mirrors sql/sqlite/views.sql,
   sql/sqlite/integrity_status.sql and src/wims/rules.py; the script
   scripts/sqlserver_integration.py checks that all three agree for every
   month end of the study window.
   ===================================================================== */
SET NOCOUNT ON;
GO

/* Valid readings at a date: not NULL, not in the future, not flagged by an excluding DQ rule */
CREATE OR ALTER FUNCTION wims.fn_valid_reading (@as_of DATE)
RETURNS TABLE
AS
RETURN
    SELECT r.reading_id, r.annulus_id, r.reading_date, r.pressure_psi, r.source
    FROM wims.annulus_pressure_reading r
    WHERE r.pressure_psi IS NOT NULL
      AND r.reading_date <= @as_of
      AND NOT EXISTS (SELECT 1
                      FROM audit.dq_exception e
                      JOIN audit.dq_rule dr ON dr.rule_id = e.rule_id
                      WHERE dr.excludes_from_analytics = 1
                        AND e.table_name = 'annulus_pressure_reading'
                        AND e.record_id = r.reading_id);
GO

/* Latest valid reading per annulus against MAWOP */
CREATE OR ALTER FUNCTION wims.fn_annulus_latest (@as_of DATE, @monitor_psi DECIMAL(8,1), @approach_ratio DECIMAL(4,3))
RETURNS TABLE
AS
RETURN
    WITH ranked AS (
        SELECT v.*, ROW_NUMBER() OVER (PARTITION BY v.annulus_id
                                       ORDER BY v.reading_date DESC, v.pressure_psi DESC) AS rn
        FROM wims.fn_valid_reading(@as_of) v
    )
    SELECT w.well_id, w.well_name, a.annulus_id, a.annulus_name, a.mawop_psi,
           r.reading_date, r.pressure_psi,
           CAST(r.pressure_psi / NULLIF(a.mawop_psi, 0) AS DECIMAL(7,3)) AS pct_of_mawop,
           DATEDIFF(DAY, r.reading_date, @as_of) AS reading_age_days,
           CASE WHEN r.pressure_psi > a.mawop_psi                    THEN 'ABOVE_MAWOP'
                WHEN r.pressure_psi > @approach_ratio * a.mawop_psi THEN 'APPROACHING_MAWOP'
                WHEN r.pressure_psi > @monitor_psi                  THEN 'ABOVE_MONITOR_THRESHOLD'
                ELSE 'WITHIN_LIMITS' END AS pressure_state
    FROM ranked r
    JOIN wims.annulus a ON a.annulus_id = r.annulus_id
    JOIN wims.well w    ON w.well_id    = a.well_id
    WHERE r.rn = 1;
GO

/* Barrier elements in service at a date, with next due date and overdue flag */
CREATE OR ALTER FUNCTION wims.fn_test_compliance (@as_of DATE)
RETURNS TABLE
AS
RETURN
    WITH active AS (
        SELECT be.*
        FROM wims.barrier_element be
        WHERE be.install_date <= @as_of
          AND (be.removed_date IS NULL OR be.removed_date > @as_of)
    ),
    last_test AS (
        SELECT t.element_id, MAX(t.test_date) AS last_test_date
        FROM wims.integrity_test t
        WHERE t.test_date <= @as_of
        GROUP BY t.element_id
    ),
    open_failure AS (
        SELECT DISTINCT an.element_id
        FROM wims.anomaly an
        WHERE an.anomaly_type = 'BARRIER_ELEMENT_FAILURE'
          AND an.detected_date <= @as_of
          AND (an.closed_date IS NULL OR an.closed_date > @as_of)
    ),
    base AS (
        SELECT w.well_id, w.well_name, f.field_code, f.location_type, fac.facility_code, fac.is_manned,
               a.element_id, a.element_type, a.envelope, a.manufacturer, tr.interval_days,
               COALESCE(lt.last_test_date, a.install_date) AS reference_date,
               DATEADD(DAY, tr.interval_days, COALESCE(lt.last_test_date, a.install_date)) AS next_due_date,
               CASE WHEN ofl.element_id IS NOT NULL THEN 1 ELSE 0 END AS awaiting_repair
        FROM active a
        JOIN wims.well w             ON w.well_id = a.well_id
        JOIN ref.facility fac        ON fac.facility_id = w.facility_id
        JOIN ref.field f             ON f.field_id = w.field_id
        JOIN ref.test_requirement tr ON tr.element_type = a.element_type AND tr.location_type = f.location_type
        LEFT JOIN last_test lt       ON lt.element_id = a.element_id
        LEFT JOIN open_failure ofl   ON ofl.element_id = a.element_id
    )
    SELECT b.*,
           CASE WHEN b.awaiting_repair = 0 AND b.next_due_date < @as_of THEN 1 ELSE 0 END AS is_overdue,
           CASE WHEN b.awaiting_repair = 0 AND b.next_due_date < @as_of
                THEN DATEDIFF(DAY, b.next_due_date, @as_of) ELSE 0 END AS days_overdue
    FROM base b;
GO

/* Anomalies open at a date, with a readable label */
CREATE OR ALTER FUNCTION wims.fn_open_anomaly (@as_of DATE)
RETURNS TABLE
AS
RETURN
    SELECT an.anomaly_id, an.well_id, w.well_name, an.anomaly_type, an.envelope, an.severity, an.detected_date,
           DATEDIFF(DAY, an.detected_date, @as_of) AS age_days,
           CASE an.anomaly_type
               WHEN 'BARRIER_ELEMENT_FAILURE'   THEN be.element_type + ' failure'
               WHEN 'SUSTAINED_CASING_PRESSURE' THEN a.annulus_name + '-annulus SCP'
               WHEN 'ANNULUS_ABOVE_MAWOP'       THEN a.annulus_name + '-annulus above MAWOP'
               WHEN 'LEAK_RATE_TREND'           THEN be.element_type + ' leak-rate trend'
           END AS label
    FROM wims.anomaly an
    JOIN wims.well w ON w.well_id = an.well_id
    LEFT JOIN wims.barrier_element be ON be.element_id = an.element_id
    LEFT JOIN wims.annulus a          ON a.annulus_id  = an.annulus_id
    WHERE an.detected_date <= @as_of
      AND (an.closed_date IS NULL OR an.closed_date > @as_of);
GO

/* "Today" views for Power BI / SSRS */
CREATE OR ALTER VIEW wims.vw_test_compliance AS
    SELECT * FROM wims.fn_test_compliance(CAST(GETDATE() AS DATE));
GO
CREATE OR ALTER VIEW wims.vw_open_anomaly AS
    SELECT * FROM wims.fn_open_anomaly(CAST(GETDATE() AS DATE));
GO
CREATE OR ALTER VIEW wims.vw_well_integrity_dashboard AS
    SELECT w.well_id, w.well_name, f.field_code, f.location_type, fac.facility_code, fac.is_manned,
           w.well_type, w.fluid_type, w.h2s_flag, w.well_status,
           s.status_date, s.category, s.rule_code, s.rationale
    FROM wims.well w
    JOIN ref.field f      ON f.field_id = w.field_id
    JOIN ref.facility fac ON fac.facility_id = w.facility_id
    OUTER APPLY (SELECT TOP (1) s2.*
                 FROM wims.well_integrity_status s2
                 WHERE s2.well_id = w.well_id
                 ORDER BY s2.status_date DESC) s;
GO

/* ---------------------------------------------------------------------
   usp_CalculateMAWOP
   Simplified MAWOP after API RP 90 (fixed platform wells), lowest of:
     50% MIYP of the outer string, 80% MIYP of the next outer string,
     75% collapse rating of the inner string.
   Percentages are parameters (config/wims_rules.yaml in the Python layer).
   --------------------------------------------------------------------- */
CREATE OR ALTER PROCEDURE wims.usp_CalculateMAWOP
    @pct_outer_burst      DECIMAL(4,2) = 0.50,
    @pct_next_outer_burst DECIMAL(4,2) = 0.80,
    @pct_inner_collapse   DECIMAL(4,2) = 0.75
AS
BEGIN
    SET NOCOUNT ON;
    WITH limits AS (
        SELECT a.annulus_id,
               @pct_outer_burst      * outer_cs.miyp_psi     AS lim_outer_burst,
               @pct_next_outer_burst * next_cs.miyp_psi      AS lim_next_outer_burst,
               @pct_inner_collapse   * inner_cs.collapse_psi AS lim_inner_collapse
        FROM wims.annulus a
        JOIN wims.casing_string inner_cs ON inner_cs.casing_id = a.inner_casing_id
        JOIN wims.casing_string outer_cs ON outer_cs.casing_id = a.outer_casing_id
        LEFT JOIN wims.casing_string next_cs
               ON next_cs.well_id = outer_cs.well_id AND next_cs.string_order = outer_cs.string_order + 1
    ),
    candidates AS (
        SELECT l.annulus_id, v.basis, v.limit_psi,
               ROW_NUMBER() OVER (PARTITION BY l.annulus_id ORDER BY v.limit_psi ASC, v.priority ASC) AS rn
        FROM limits l
        CROSS APPLY (VALUES (1, '50% MIYP outer string',      l.lim_outer_burst),
                            (2, '80% MIYP next outer string', l.lim_next_outer_burst),
                            (3, '75% collapse inner string',  l.lim_inner_collapse)) v(priority, basis, limit_psi)
        WHERE v.limit_psi IS NOT NULL
    )
    UPDATE a
       SET a.mawop_psi   = ROUND(c.limit_psi, 1),
           a.mawop_basis = c.basis
    FROM wims.annulus a
    JOIN candidates c ON c.annulus_id = a.annulus_id AND c.rn = 1;
END;
GO

/* ---------------------------------------------------------------------
   usp_RefreshWellIntegrityStatus
   Traffic-light categorization at @as_of_date; first matching rule wins.
     RED    : latest valid pressure above MAWOP; or MEDIUM/HIGH breach in both envelopes
     ORANGE : MEDIUM/HIGH breach in one envelope (failed element or confirmed SCP);
              or pressure above @approach_ratio x MAWOP
     YELLOW : overdue barrier test; or pressure above @monitor_psi; or open LOW anomaly
     GREEN  : none of the above
   --------------------------------------------------------------------- */
CREATE OR ALTER PROCEDURE wims.usp_RefreshWellIntegrityStatus
    @as_of_date     DATE          = NULL,
    @monitor_psi    DECIMAL(8,1)  = 100,
    @approach_ratio DECIMAL(4,3)  = 0.80
AS
BEGIN
    SET NOCOUNT ON;
    SET @as_of_date = COALESCE(@as_of_date, CAST(GETDATE() AS DATE));

    WITH press AS (
        SELECT l.well_id,
               MAX(CASE WHEN l.pressure_psi > l.mawop_psi                    THEN 1 ELSE 0 END) AS above_mawop,
               MAX(CASE WHEN l.pressure_psi > @approach_ratio * l.mawop_psi THEN 1 ELSE 0 END) AS approaching,
               MAX(CASE WHEN l.pressure_psi > @monitor_psi                  THEN 1 ELSE 0 END) AS above_monitor
        FROM wims.fn_annulus_latest(@as_of_date, @monitor_psi, @approach_ratio) l
        GROUP BY l.well_id
    ),
    anom AS (
        SELECT o.well_id,
               MAX(CASE WHEN o.envelope = 'PRIMARY' AND o.severity IN ('MEDIUM','HIGH')
                         AND o.anomaly_type IN ('BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE') THEN 1 ELSE 0 END) AS primary_breach,
               MAX(CASE WHEN o.envelope = 'SECONDARY' AND o.severity IN ('MEDIUM','HIGH')
                         AND o.anomaly_type IN ('BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE') THEN 1 ELSE 0 END) AS secondary_breach,
               MAX(CASE WHEN o.severity = 'LOW' THEN 1 ELSE 0 END) AS low_open
        FROM wims.fn_open_anomaly(@as_of_date) o
        GROUP BY o.well_id
    ),
    overdue AS (
        SELECT c.well_id, SUM(c.is_overdue) AS n_overdue
        FROM wims.fn_test_compliance(@as_of_date) c
        GROUP BY c.well_id
    ),
    flags AS (
        SELECT w.well_id,
               COALESCE(p.above_mawop, 0)      AS above_mawop,
               COALESCE(p.approaching, 0)      AS approaching,
               COALESCE(p.above_monitor, 0)    AS above_monitor,
               COALESCE(a.primary_breach, 0)   AS primary_breach,
               COALESCE(a.secondary_breach, 0) AS secondary_breach,
               COALESCE(a.low_open, 0)         AS low_open,
               COALESCE(d.n_overdue, 0)        AS n_overdue
        FROM wims.well w
        LEFT JOIN press p   ON p.well_id = w.well_id
        LEFT JOIN anom a    ON a.well_id = w.well_id
        LEFT JOIN overdue d ON d.well_id = w.well_id
    ),
    coded AS (
        SELECT f.*,
               CASE
                   WHEN f.above_mawop = 1                                THEN 'RED_ABOVE_MAWOP'
                   WHEN f.primary_breach = 1 AND f.secondary_breach = 1  THEN 'RED_DUAL_ENVELOPE'
                   WHEN f.primary_breach = 1 OR  f.secondary_breach = 1  THEN 'ORANGE_SINGLE_ENVELOPE'
                   WHEN f.approaching = 1                                THEN 'ORANGE_APPROACHING_MAWOP'
                   WHEN f.n_overdue > 0                                  THEN 'YELLOW_OVERDUE_TEST'
                   WHEN f.above_monitor = 1                              THEN 'YELLOW_ANNULUS_ABOVE_100'
                   WHEN f.low_open = 1                                   THEN 'YELLOW_LOW_ANOMALY'
                   ELSE 'GREEN'
               END AS rule_code
        FROM flags f
    )
    MERGE wims.well_integrity_status AS tgt
    USING (SELECT well_id, @as_of_date AS status_date,
                  CASE WHEN rule_code LIKE 'RED%' THEN 'RED' WHEN rule_code LIKE 'ORANGE%' THEN 'ORANGE'
                       WHEN rule_code LIKE 'YELLOW%' THEN 'YELLOW' ELSE 'GREEN' END AS category,
                  rule_code,
                  CONCAT('above_mawop=', above_mawop, '; primary_breach=', primary_breach,
                         '; secondary_breach=', secondary_breach, '; approaching=', approaching,
                         '; overdue_tests=', n_overdue, '; above_monitor=', above_monitor,
                         '; low_open=', low_open) AS rationale
           FROM coded) AS src
       ON tgt.well_id = src.well_id AND tgt.status_date = src.status_date
    WHEN MATCHED THEN
        UPDATE SET tgt.category = src.category, tgt.rule_code = src.rule_code, tgt.rationale = src.rationale
    WHEN NOT MATCHED THEN
        INSERT (well_id, status_date, category, rule_code, rationale)
        VALUES (src.well_id, src.status_date, src.category, src.rule_code, src.rationale);
END;
GO

/* ---------------------------------------------------------------------
   usp_RunDataQualityChecks
   T-SQL versions of the reading-level rules DQ01, DQ02, DQ05, DQ06, DQ07
   (the full catalogue runs in src/wims/quality.py). Re-runnable: the
   exceptions of these rules are replaced on every run.
   --------------------------------------------------------------------- */
CREATE OR ALTER PROCEDURE wims.usp_RunDataQualityChecks
    @as_of_date DATE = NULL
AS
BEGIN
    SET NOCOUNT ON;
    SET @as_of_date = COALESCE(@as_of_date, CAST(GETDATE() AS DATE));
    DECLARE @run DATE = CAST(GETDATE() AS DATE);

    DELETE FROM audit.dq_exception WHERE rule_id IN ('DQ01','DQ02','DQ05','DQ06','DQ07');

    -- DQ01 completeness: NULL pressure
    INSERT INTO audit.dq_exception (rule_id, table_name, record_id, record_ref, detail, run_date)
    SELECT 'DQ01', 'annulus_pressure_reading', r.reading_id,
           CONCAT(w.well_name, ' ', a.annulus_name, '-ann ', CONVERT(CHAR(10), r.reading_date, 23)), 'pressure is NULL', @run
    FROM wims.annulus_pressure_reading r
    JOIN wims.annulus a ON a.annulus_id = r.annulus_id
    JOIN wims.well w    ON w.well_id = a.well_id
    WHERE r.pressure_psi IS NULL;

    -- DQ02 validity: negative gauge pressure
    INSERT INTO audit.dq_exception (rule_id, table_name, record_id, record_ref, detail, run_date)
    SELECT 'DQ02', 'annulus_pressure_reading', r.reading_id,
           CONCAT(w.well_name, ' ', a.annulus_name, '-ann ', CONVERT(CHAR(10), r.reading_date, 23)),
           CONCAT('value ', r.pressure_psi, ' psi'), @run
    FROM wims.annulus_pressure_reading r
    JOIN wims.annulus a ON a.annulus_id = r.annulus_id
    JOIN wims.well w    ON w.well_id = a.well_id
    WHERE r.pressure_psi < 0;

    -- DQ05 uniqueness: extra rows for the same annulus and date
    WITH k AS (
        SELECT r.reading_id, r.annulus_id, r.reading_date,
               MIN(r.reading_id) OVER (PARTITION BY r.annulus_id, r.reading_date) AS first_id
        FROM wims.annulus_pressure_reading r
    )
    INSERT INTO audit.dq_exception (rule_id, table_name, record_id, record_ref, detail, run_date)
    SELECT 'DQ05', 'annulus_pressure_reading', k.reading_id,
           CONCAT(w.well_name, ' ', a.annulus_name, '-ann ', CONVERT(CHAR(10), k.reading_date, 23)),
           CONCAT('duplicate of reading ', k.first_id), @run
    FROM k
    JOIN wims.annulus a ON a.annulus_id = k.annulus_id
    JOIN wims.well w    ON w.well_id = a.well_id
    WHERE k.reading_id > k.first_id;

    -- DQ06 validity: reading dated after the reporting date
    INSERT INTO audit.dq_exception (rule_id, table_name, record_id, record_ref, detail, run_date)
    SELECT 'DQ06', 'annulus_pressure_reading', r.reading_id,
           CONCAT(w.well_name, ' ', a.annulus_name, '-ann ', CONVERT(CHAR(10), r.reading_date, 23)), 'future date', @run
    FROM wims.annulus_pressure_reading r
    JOIN wims.annulus a ON a.annulus_id = r.annulus_id
    JOIN wims.well w    ON w.well_id = a.well_id
    WHERE r.reading_date > @as_of_date;

    -- DQ07 validity: stuck transmitter (gaps and islands over identical consecutive SCADA values)
    WITH s AS (
        SELECT reading_id, annulus_id, reading_date, pressure_psi,
               LAG(pressure_psi) OVER (PARTITION BY annulus_id ORDER BY reading_date, reading_id) AS prv
        FROM wims.annulus_pressure_reading
        WHERE source = 'SCADA' AND pressure_psi IS NOT NULL
    ),
    g AS (
        SELECT s.*, SUM(CASE WHEN prv = pressure_psi THEN 0 ELSE 1 END)
                        OVER (PARTITION BY annulus_id ORDER BY reading_date, reading_id ROWS UNBOUNDED PRECEDING) AS grp
        FROM s
    ),
    runs AS (
        SELECT annulus_id, grp, COUNT(*) AS n, MIN(reading_date) AS d0, MAX(reading_date) AS d1, MAX(pressure_psi) AS p
        FROM g
        GROUP BY annulus_id, grp
        HAVING COUNT(*) >= 14 AND MAX(pressure_psi) > 5
    )
    INSERT INTO audit.dq_exception (rule_id, table_name, record_id, record_ref, detail, run_date)
    SELECT 'DQ07', 'annulus_pressure_reading', g.reading_id,
           CONCAT(w.well_name, ' ', a.annulus_name, '-ann ', CONVERT(CHAR(10), g.reading_date, 23)),
           CONCAT('flat at ', runs.p, ' psi for ', runs.n, ' readings'), @run
    FROM g
    JOIN runs           ON runs.annulus_id = g.annulus_id AND runs.grp = g.grp
    JOIN wims.annulus a ON a.annulus_id = g.annulus_id
    JOIN wims.well w    ON w.well_id = a.well_id;
END;
GO
