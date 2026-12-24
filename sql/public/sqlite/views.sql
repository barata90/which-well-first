-- How much pressure may each annulus hold? (US notice NTL 2009-G01, from API RP 90)
CREATE VIEW v_annulus_limit AS
WITH part AS (
    SELECT a.annulus_id, a.well_id, a.name,
           o.od_in AS outer_od_in, i.od_in AS inner_od_in, n.od_in AS next_od_in,
           CASE WHEN n.string_id IS NULL THEN 0.30 ELSE 0.50 END * o.burst_psi AS outer_part_psi,
           0.80 * n.burst_psi    AS next_part_psi,
           0.75 * i.collapse_psi AS inner_part_psi,
           n.string_id,
           COALESCE(o.problem, i.problem, n.problem) AS problem
    FROM annulus a
    JOIN casing_string o ON o.string_id = a.outer_string_id
    JOIN casing_string i ON i.string_id = a.inner_string_id
    LEFT JOIN casing_string n ON n.string_id = a.next_string_id
)
SELECT p.annulus_id, p.well_id, w.well_ref, w.area, p.name, p.outer_od_in, p.inner_od_in, p.next_od_in,
       CASE WHEN p.problem IS NULL
            THEN MIN(p.outer_part_psi, COALESCE(p.next_part_psi, 1e9), p.inner_part_psi) END AS limit_psi,
       CASE WHEN p.problem IS NOT NULL THEN NULL
            WHEN p.inner_part_psi < MIN(p.outer_part_psi, COALESCE(p.next_part_psi, 1e9)) THEN 'inner casing collapse'
            WHEN p.string_id IS NULL THEN 'last casing burst'
            WHEN p.next_part_psi < p.outer_part_psi THEN 'next casing burst'
            ELSE 'outer casing burst' END AS governed_by,
       p.problem
FROM part p
JOIN well w ON w.well_id = p.well_id;

-- Cases with no resolution on file, and how long they have waited
CREATE VIEW v_open_case AS
SELECT c.case_id, c.well_id, w.well_ref, w.status AS well_status, c.case_type, c.severity, c.fluid, c.flow_m3d, c.shut_in_kpa, c.reported_on,
       CAST(julianday(p.as_of_date) - julianday(c.reported_on) AS INTEGER) AS days_open,
       (SELECT COUNT(*) FROM integrity_case f WHERE f.well_id = c.well_id AND f.case_type = 'CASING FAILURE' AND f.resolution_code <> 'ENTRY ERROR') AS casing_failures,
       (SELECT COUNT(*) FROM integrity_case f WHERE f.well_id = c.well_id AND f.case_type = 'CASING FAILURE' AND f.resolution_code = 'NONE') AS open_casing_failures
FROM integrity_case c
JOIN well w ON w.well_id = c.well_id
CROSS JOIN report_param p
WHERE c.resolution_code = 'NONE' AND c.closed_on IS NULL;

-- Which well first? Serious vent-flow and gas-migration cases, points added up in the open
CREATE VIEW v_priority AS
WITH scored AS (
    SELECT o.*,
           ROUND(p.age_points * MIN(1.0, MAX(0.0, (o.days_open - p.deadline_days) / (365.25 * p.age_full_years))), 1) AS age_points,
           COALESCE((SELECT MAX(r.points) FROM priority_rule r WHERE r.factor = 'PRESSURE' AND o.shut_in_kpa >= r.at_least), 0) AS pressure_points,
           COALESCE((SELECT MAX(r.points) FROM priority_rule r WHERE r.factor = 'FLOW' AND o.flow_m3d >= r.at_least), 0) AS flow_points,
           COALESCE((SELECT r.points FROM priority_rule r WHERE r.factor = 'FLUID' AND r.label =
               CASE WHEN o.fluid IN ('CRUDE OIL', 'CONDENSATE', 'HYDROCARBON LIQUID', 'CRUDE BITUMEN') THEN 'liquids'
                    WHEN o.fluid IN ('SALINE', 'NON-SALINE', 'USABLE WATER', 'UNUSABLE WATER') THEN 'water' ELSE 'gas' END), 0) AS fluid_points,
           COALESCE((SELECT r.points FROM priority_rule r WHERE r.factor = 'HISTORY' AND r.label =
               CASE WHEN o.open_casing_failures > 0 THEN 'open_failure' WHEN o.casing_failures > 0 THEN 'past_failure' ELSE 'none' END), 0) AS history_points
    FROM v_open_case o
    CROSS JOIN report_param p
    WHERE o.severity = 'SERIOUS'
)
SELECT s.*, ROUND(s.age_points + s.pressure_points + s.flow_points + s.fluid_points + s.history_points, 1) AS points
FROM scored s;

-- Rock or pipe? Rock holds back about as much pressure as it weighs (22.6 kPa per metre). More than that comes through the pipe
CREATE VIEW v_rock_or_pipe AS
SELECT c.case_id, c.well_id, w.well_ref, c.severity, c.reported_on, c.closed_on, c.shut_in_kpa, c.depth_m, ROUND(c.shut_in_kpa / c.depth_m, 1) AS kpa_per_m,
       CASE WHEN c.shut_in_kpa > 22.6 * c.depth_m THEN 'look at the pipe first'
            WHEN c.shut_in_kpa > 9.8 * c.depth_m THEN 'could be either'
            ELSE 'the rock can hold it' END AS reading,
       c.resolution_code
FROM integrity_case c
JOIN well w ON w.well_id = c.well_id
WHERE c.case_type <> 'CASING FAILURE' AND c.resolution_code <> 'ENTRY ERROR' AND c.shut_in_kpa > 0 AND c.depth_m > 0;

-- What stops a limit from being computed? The call list for the data owner
CREATE VIEW v_missing_pipe_data AS
SELECT w.well_ref, w.area, s.string_no, s.od_in, s.problem
FROM casing_string s
JOIN well w ON w.well_id = s.well_id
WHERE s.problem IS NOT NULL;

-- What is wrong with the data, and who fixes it? The weekly page of the focal point
CREATE VIEW v_fault_by_owner AS
SELECT r.owner, r.rule_id, r.question, COUNT(f.finding_id) AS found, COUNT(DISTINCT f.well_id) AS wells, r.treatment
FROM dq_rule r
LEFT JOIN dq_finding f ON f.rule_id = r.rule_id
GROUP BY r.owner, r.rule_id, r.question, r.treatment;
