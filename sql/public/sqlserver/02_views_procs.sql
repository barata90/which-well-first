CREATE OR ALTER VIEW pub.v_annulus_limit AS
WITH part AS (
    SELECT a.annulus_id, a.well_id, a.name, o.od_in AS outer_od_in, i.od_in AS inner_od_in, n.od_in AS next_od_in, n.string_id,
           CASE WHEN n.string_id IS NULL THEN 0.30 ELSE 0.50 END * o.burst_psi AS outer_part_psi,
           0.80 * n.burst_psi    AS next_part_psi,
           0.75 * i.collapse_psi AS inner_part_psi,
           COALESCE(o.problem, i.problem, n.problem) AS problem
    FROM pub.annulus a
    JOIN pub.casing_string o ON o.string_id = a.outer_string_id
    JOIN pub.casing_string i ON i.string_id = a.inner_string_id
    LEFT JOIN pub.casing_string n ON n.string_id = a.next_string_id
)
SELECT p.annulus_id, p.well_id, w.well_ref, w.area, p.name, p.outer_od_in, p.inner_od_in, p.next_od_in,
       CASE WHEN p.problem IS NULL THEN LEAST(p.outer_part_psi, p.next_part_psi, p.inner_part_psi) END AS limit_psi,   -- LEAST skips NULLs
       CASE WHEN p.problem IS NOT NULL THEN NULL
            WHEN p.inner_part_psi < LEAST(p.outer_part_psi, p.next_part_psi) THEN 'inner casing collapse'
            WHEN p.string_id IS NULL THEN 'last casing burst'
            WHEN p.next_part_psi < p.outer_part_psi THEN 'next casing burst'
            ELSE 'outer casing burst' END AS governed_by,
       p.problem
FROM part p
JOIN pub.well w ON w.well_id = p.well_id;
GO
CREATE OR ALTER VIEW pub.v_open_case AS
SELECT c.case_id, c.well_id, w.well_ref, w.status AS well_status, c.case_type, c.severity, c.fluid, c.flow_m3d, c.shut_in_kpa, c.reported_on,
       DATEDIFF(DAY, c.reported_on, p.as_of_date) AS days_open, f.casing_failures, f.open_casing_failures
FROM pub.integrity_case c
JOIN pub.well w ON w.well_id = c.well_id
CROSS JOIN pub.report_param p
CROSS APPLY (SELECT COUNT(CASE WHEN x.resolution_code <> 'ENTRY ERROR' THEN 1 END) AS casing_failures,
                    COUNT(CASE WHEN x.resolution_code = 'NONE' THEN 1 END) AS open_casing_failures
             FROM pub.integrity_case x WHERE x.well_id = c.well_id AND x.case_type = 'CASING FAILURE') f
WHERE c.resolution_code = 'NONE' AND c.closed_on IS NULL;
GO
CREATE OR ALTER VIEW pub.v_priority AS
SELECT o.*, s.age_points, s.pressure_points, s.flow_points, s.fluid_points, s.history_points,
       ROUND(s.age_points + s.pressure_points + s.flow_points + s.fluid_points + s.history_points, 1) AS points
FROM pub.v_open_case o
CROSS JOIN pub.report_param p
CROSS APPLY (SELECT
    ROUND(p.age_points * LEAST(1.0, GREATEST(0.0, (o.days_open - p.deadline_days) / (365.25 * p.age_full_years))), 1) AS age_points,
    COALESCE((SELECT MAX(r.points) FROM pub.priority_rule r WHERE r.factor = 'PRESSURE' AND o.shut_in_kpa >= r.at_least), 0) AS pressure_points,
    COALESCE((SELECT MAX(r.points) FROM pub.priority_rule r WHERE r.factor = 'FLOW' AND o.flow_m3d >= r.at_least), 0) AS flow_points,
    COALESCE((SELECT r.points FROM pub.priority_rule r WHERE r.factor = 'FLUID' AND r.label =
        CASE WHEN o.fluid IN ('CRUDE OIL', 'CONDENSATE', 'HYDROCARBON LIQUID', 'CRUDE BITUMEN') THEN 'liquids'
             WHEN o.fluid IN ('SALINE', 'NON-SALINE', 'USABLE WATER', 'UNUSABLE WATER') THEN 'water' ELSE 'gas' END), 0) AS fluid_points,
    COALESCE((SELECT r.points FROM pub.priority_rule r WHERE r.factor = 'HISTORY' AND r.label =
        CASE WHEN o.open_casing_failures > 0 THEN 'open_failure' WHEN o.casing_failures > 0 THEN 'past_failure' ELSE 'none' END), 0) AS history_points) s
WHERE o.severity = 'SERIOUS';
GO
/* Rock or pipe? Rock holds back about as much pressure as it weighs (22.6 kPa per metre). More than that comes through the pipe. */
CREATE OR ALTER VIEW pub.v_rock_or_pipe AS
SELECT c.case_id, c.well_id, w.well_ref, c.severity, c.reported_on, c.closed_on, c.shut_in_kpa, c.depth_m, ROUND(c.shut_in_kpa / c.depth_m, 1) AS kpa_per_m,
       CASE WHEN c.shut_in_kpa > 22.6 * c.depth_m THEN 'look at the pipe first'
            WHEN c.shut_in_kpa > 9.8 * c.depth_m THEN 'could be either'
            ELSE 'the rock can hold it' END AS reading,
       c.resolution_code
FROM pub.integrity_case c
JOIN pub.well w ON w.well_id = c.well_id
WHERE c.case_type <> 'CASING FAILURE' AND c.resolution_code <> 'ENTRY ERROR' AND c.shut_in_kpa > 0 AND c.depth_m > 0;
GO
/* What is wrong with the data, and who fixes it: the weekly page of the focal point. */
CREATE OR ALTER VIEW pub.v_fault_by_owner AS
SELECT r.owner, r.rule_id, r.question, COUNT(f.finding_id) AS found, COUNT(DISTINCT f.well_id) AS wells, r.treatment
FROM pub.dq_rule r
LEFT JOIN pub.dq_finding f ON f.rule_id = r.rule_id
GROUP BY r.owner, r.rule_id, r.question, r.treatment;
GO
/* Everything on file about one well, in one call: pipe, limits, cases, faults in its data. */
CREATE OR ALTER PROCEDURE pub.usp_WellFile @WellRef VARCHAR(30) AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @id INT = (SELECT TOP (1) well_id FROM pub.well WHERE well_ref = @WellRef ORDER BY well_id);
    IF @id IS NULL THROW 50001, 'No well with this reference.', 1;
    SELECT register, well_ref, setting, area, status, drilled_on FROM pub.well WHERE well_id = @id;
    SELECT string_no, od_in, shoe_ft, burst_psi, collapse_psi, problem FROM pub.casing_string WHERE well_id = @id ORDER BY string_no;
    SELECT name, limit_psi, governed_by, problem FROM pub.v_annulus_limit WHERE well_id = @id ORDER BY name;
    SELECT case_type, severity, reported_on, closed_on, resolution_code FROM pub.integrity_case WHERE well_id = @id ORDER BY reported_on;
    SELECT r.question, f.detail, r.owner FROM pub.dq_finding f JOIN pub.dq_rule r ON r.rule_id = f.rule_id WHERE f.well_id = @id ORDER BY f.finding_id;
END;
GO
/* The ranking can be changed, but never silently: a reason is required and the old value is kept. */
CREATE OR ALTER PROCEDURE pub.usp_ChangePriorityPoints @Factor VARCHAR(10), @Label VARCHAR(30), @Points FLOAT, @Reason NVARCHAR(400) AS
BEGIN
    SET NOCOUNT ON; SET XACT_ABORT ON;
    IF LEN(TRIM(COALESCE(@Reason, ''))) < 10 THROW 50002, 'Write down why the points change (at least 10 characters).', 1;
    BEGIN TRANSACTION;
    UPDATE pub.priority_rule SET points = @Points
    OUTPUT inserted.factor, inserted.label, deleted.points, inserted.points, @Reason INTO pub.priority_rule_log (factor, label, old_points, new_points, reason)
    WHERE factor = @Factor AND label = @Label;
    IF @@ROWCOUNT = 0 THROW 50003, 'There is no such rule.', 1;
    COMMIT;
END;
GO
