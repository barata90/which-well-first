-- Access SQL. Paste each one into a new query (Create > Query Design > SQL View) and save it under its name.
-- Access has no LEAST(), so the smallest of the three parts is taken with nested IIf.

-- name: qryAnnulusLimit
SELECT p.annulus_id, p.well_ref, p.area, p.name,
       IIf(p.outer_part <= p.next_part, IIf(p.outer_part <= p.inner_part, p.outer_part, p.inner_part),
                                        IIf(p.next_part <= p.inner_part, p.next_part, p.inner_part)) AS limit_psi
FROM (
    SELECT a.annulus_id, w.well_ref, w.area, a.name,
           IIf(n.string_id Is Null, 0.3 * o.burst_psi, 0.5 * o.burst_psi) AS outer_part,
           IIf(n.string_id Is Null, o.burst_psi, 0.8 * n.burst_psi) AS next_part,
           0.75 * i.collapse_psi AS inner_part
    FROM (((annulus AS a INNER JOIN well AS w ON a.well_id = w.well_id)
          INNER JOIN casing_string AS o ON a.outer_string_id = o.string_id)
          INNER JOIN casing_string AS i ON a.inner_string_id = i.string_id)
          LEFT JOIN casing_string AS n ON a.next_string_id = n.string_id
    WHERE o.problem Is Null AND i.problem Is Null AND n.problem Is Null
) AS p;

-- name: qryOpenSerious
SELECT c.case_id, w.well_ref, w.status, c.case_type, c.fluid, c.flow_m3d, c.shut_in_kpa, c.reported_on, DateDiff('d', c.reported_on, r.as_of_date) AS days_open
FROM (integrity_case AS c INNER JOIN well AS w ON c.well_id = w.well_id), report_param AS r
WHERE c.resolution_code = 'NONE' AND c.closed_on Is Null AND c.severity = 'SERIOUS';

-- name: qryCasesByResolution
SELECT s.meaning, Count(*) AS cases
FROM integrity_case AS c INNER JOIN resolution AS s ON c.resolution_code = s.resolution_code
GROUP BY s.meaning
ORDER BY Count(*) DESC;

-- name: qryFaultsByOwner
SELECT r.owner, r.rule_id, r.question, Count(f.finding_id) AS found
FROM dq_rule AS r LEFT JOIN dq_finding AS f ON r.rule_id = f.rule_id
GROUP BY r.owner, r.rule_id, r.question
ORDER BY r.owner, Count(f.finding_id) DESC;

-- name: qryRockOrPipe
SELECT c.case_id, w.well_ref, c.reported_on, c.closed_on, c.shut_in_kpa, c.depth_m, c.shut_in_kpa / c.depth_m AS kpa_per_m,
       IIf(c.shut_in_kpa > 22.6 * c.depth_m, 'look at the pipe first', IIf(c.shut_in_kpa > 9.8 * c.depth_m, 'could be either', 'the rock can hold it')) AS reading,
       c.resolution_code
FROM integrity_case AS c INNER JOIN well AS w ON c.well_id = w.well_id
WHERE c.case_type <> 'CASING FAILURE' AND c.resolution_code <> 'ENTRY ERROR' AND c.shut_in_kpa > 0 AND c.depth_m > 0;
