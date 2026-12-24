-- Public well records: three registers, one set of tables. Dates are ISO text (yyyy-mm-dd).
PRAGMA foreign_keys = ON;

CREATE TABLE report_param (                                  -- one row: the date every age is counted to
    param_id        INTEGER PRIMARY KEY CHECK (param_id = 1),
    as_of_date      TEXT NOT NULL,
    deadline_days   INTEGER NOT NULL CHECK (deadline_days > 0),
    age_points      REAL NOT NULL,
    age_full_years  REAL NOT NULL CHECK (age_full_years > 0)
);

CREATE TABLE source_file (                                   -- where the rows came from, and proof that none got lost
    source_id       INTEGER PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,
    title           TEXT NOT NULL,
    publisher       TEXT NOT NULL,
    page_url        TEXT NOT NULL,
    terms           TEXT NOT NULL,
    retrieved_on    TEXT NOT NULL,
    sha256          TEXT NOT NULL CHECK (length(sha256) = 64),
    rows_received   INTEGER NOT NULL,
    rows_loaded     INTEGER NOT NULL,
    rows_repeated   INTEGER NOT NULL,
    rows_rejected   INTEGER NOT NULL,
    CHECK (rows_received = rows_loaded + rows_repeated + rows_rejected)
);

CREATE TABLE well (
    well_id         INTEGER PRIMARY KEY,
    register        TEXT NOT NULL CHECK (register IN ('BSEE', 'VOLVE', 'AER')),
    well_ref        TEXT NOT NULL,                           -- API number, Norwegian well name or Alberta licence number
    setting         TEXT NOT NULL CHECK (setting IN ('OFFSHORE', 'ONSHORE')),
    area            TEXT,                                    -- offshore block, e.g. 'HI 85'
    status          TEXT,                                    -- as written in the register
    is_shallow      INTEGER CHECK (is_shallow IN (0, 1)),    -- offshore: casing comes back to the platform
    drilled_on      TEXT,
    UNIQUE (register, well_ref)
);

CREATE TABLE steel (
    steel_code      TEXT PRIMARY KEY,                        -- 'Q-125'
    yield_psi       INTEGER NOT NULL CHECK (yield_psi BETWEEN 30000 AND 160000)
);

CREATE TABLE steel_alias (                                   -- every spelling found, and the steel it stands for
    steel_text      TEXT PRIMARY KEY,
    steel_code      TEXT REFERENCES steel(steel_code),       -- NULL: a person has to look
    decided_by      TEXT NOT NULL
);

CREATE TABLE casing_section (                                -- as reported, repeats removed
    section_id      INTEGER PRIMARY KEY,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    source_id       INTEGER NOT NULL REFERENCES source_file(source_id),
    source_row      INTEGER NOT NULL,                        -- line in the original file
    string_type     TEXT NOT NULL CHECK (string_type IN ('CASING', 'LINER', 'TIEBACK', 'OTHER', 'NOT GIVEN')),
    od_in           REAL NOT NULL,
    weight_ppf      REAL NOT NULL,
    steel_text      TEXT NOT NULL REFERENCES steel_alias(steel_text),
    top_ft          REAL NOT NULL,
    shoe_ft         REAL NOT NULL,
    reported_on     TEXT NOT NULL
);

CREATE TABLE casing_string (                                 -- one row per string that reaches the wellhead, weakest section counts
    string_id       INTEGER PRIMARY KEY,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    string_no       INTEGER NOT NULL CHECK (string_no >= 1), -- 1 = outermost
    od_in           REAL NOT NULL CHECK (od_in > 0),
    shoe_ft         REAL NOT NULL,
    sections        INTEGER NOT NULL CHECK (sections >= 1),
    wall_in         REAL CHECK (wall_in > 0),
    burst_psi       REAL CHECK (burst_psi > 0),
    collapse_psi    REAL CHECK (collapse_psi > 0),
    problem         TEXT,                                    -- why there is no rating
    UNIQUE (well_id, string_no),
    CHECK ((burst_psi IS NULL) = (problem IS NOT NULL))
);

CREATE TABLE annulus (                                       -- the gap between two strings; the limit is computed, never typed in
    annulus_id      INTEGER PRIMARY KEY,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    name            TEXT NOT NULL CHECK (name IN ('B', 'C', 'D', 'E', 'F', 'G')),
    outer_string_id INTEGER NOT NULL REFERENCES casing_string(string_id),
    inner_string_id INTEGER NOT NULL REFERENCES casing_string(string_id),
    next_string_id  INTEGER REFERENCES casing_string(string_id), -- the string outside the outer one, if there is one
    UNIQUE (well_id, name),
    CHECK (outer_string_id <> inner_string_id)
);

CREATE TABLE daily_reading (
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    reading_date    TEXT NOT NULL,
    annulus_psi     REAL,
    tubing_psi      REAL,
    temp_c          REAL,
    hours_on        REAL CHECK (hours_on BETWEEN 0 AND 25),
    PRIMARY KEY (well_id, reading_date)
);

CREATE TABLE shut_in_test (                                  -- found by src/wims/real/shutin.py
    test_id             INTEGER PRIMARY KEY,
    well_id             INTEGER NOT NULL REFERENCES well(well_id),
    start_date          TEXT NOT NULL,
    days                INTEGER NOT NULL CHECK (days >= 1),
    annulus_before_psi  REAL NOT NULL,
    annulus_low_psi     REAL NOT NULL,
    annulus_end_psi     REAL NOT NULL,
    lost_share          REAL NOT NULL,
    temp_before_c       REAL NOT NULL,
    temp_low_c          REAL NOT NULL,
    tubing_before_psi   REAL,
    tubing_high_psi     REAL,
    topped_up           INTEGER NOT NULL CHECK (topped_up IN (0, 1)),
    verdict             TEXT NOT NULL CHECK (verdict IN ('HEAT', 'STAYED', 'REBUILT', 'UNCLEAR')),
    UNIQUE (well_id, start_date)
);

CREATE TABLE resolution (
    resolution_code TEXT PRIMARY KEY,
    meaning         TEXT NOT NULL,
    is_repair       INTEGER NOT NULL CHECK (is_repair IN (0, 1))
);

CREATE TABLE integrity_case (
    case_id         INTEGER PRIMARY KEY,
    source_id       INTEGER NOT NULL REFERENCES source_file(source_id),
    source_row      INTEGER NOT NULL,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    case_type       TEXT NOT NULL CHECK (case_type IN ('VENT FLOW', 'GAS MIGRATION', 'VENT FLOW AND GAS MIGRATION', 'CASING FAILURE')),
    severity        TEXT NOT NULL CHECK (severity IN ('SERIOUS', 'NOT SERIOUS', 'NOT RATED')),
    fluid           TEXT,
    flow_m3d        REAL CHECK (flow_m3d >= 0),
    shut_in_kpa     REAL CHECK (shut_in_kpa >= 0),
    depth_m         REAL CHECK (depth_m >= 0),
    failure_type    TEXT,
    connection      TEXT,
    detected_on     TEXT,
    reported_on     TEXT NOT NULL,
    closed_on       TEXT,
    resolution_code TEXT NOT NULL REFERENCES resolution(resolution_code),
    UNIQUE (source_id, source_row)
);

CREATE TABLE priority_rule (                                 -- points are data, so a change is a row, not a release
    factor          TEXT NOT NULL CHECK (factor IN ('PRESSURE', 'FLOW', 'FLUID', 'HISTORY')),
    label           TEXT NOT NULL,
    at_least        REAL,                                    -- for PRESSURE (kPa) and FLOW (m3/day)
    points          REAL NOT NULL CHECK (points >= 0),
    PRIMARY KEY (factor, label)
);

CREATE TABLE dq_rule (
    rule_id         TEXT PRIMARY KEY,
    question        TEXT NOT NULL,                           -- the check, as a question a colleague would ask
    treatment       TEXT NOT NULL,                           -- what the analysis does about it
    owner           TEXT NOT NULL
);

CREATE TABLE dq_finding (
    finding_id      INTEGER PRIMARY KEY,
    rule_id         TEXT NOT NULL REFERENCES dq_rule(rule_id),
    well_id         INTEGER REFERENCES well(well_id),
    source_id       INTEGER NOT NULL REFERENCES source_file(source_id),
    source_row      INTEGER,
    detail          TEXT NOT NULL
);

CREATE INDEX ix_section_well ON casing_section(well_id);
CREATE INDEX ix_case_well ON integrity_case(well_id, case_type);
CREATE INDEX ix_case_open ON integrity_case(severity, closed_on);
CREATE INDEX ix_finding_rule ON dq_finding(rule_id);
