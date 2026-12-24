/* Public well records in SQL Server 2022, schema pub.
   Same tables as sql/public/sqlite/schema.sql, with real DATE types, named constraints and a change log for the ranking points. */
IF SCHEMA_ID('pub') IS NULL EXEC('CREATE SCHEMA pub');
GO
CREATE TABLE pub.report_param (
    param_id        TINYINT      NOT NULL CONSTRAINT pk_report_param PRIMARY KEY CONSTRAINT ck_param_one CHECK (param_id = 1),
    as_of_date      DATE         NOT NULL,
    deadline_days   INT          NOT NULL CONSTRAINT ck_deadline CHECK (deadline_days > 0),
    age_points      FLOAT        NOT NULL,
    age_full_years  FLOAT        NOT NULL CONSTRAINT ck_age_years CHECK (age_full_years > 0)
);
CREATE TABLE pub.source_file (
    source_id       INT           NOT NULL CONSTRAINT pk_source_file PRIMARY KEY,
    code            VARCHAR(30)   NOT NULL CONSTRAINT uq_source_code UNIQUE,
    title           NVARCHAR(200) NOT NULL,
    publisher       NVARCHAR(200) NOT NULL,
    page_url        VARCHAR(300)  NOT NULL,
    terms           NVARCHAR(400) NOT NULL,
    retrieved_on    DATE          NOT NULL,
    sha256          CHAR(64)      NOT NULL,
    rows_received   INT           NOT NULL,
    rows_loaded     INT           NOT NULL,
    rows_repeated   INT           NOT NULL,
    rows_rejected   INT           NOT NULL,
    CONSTRAINT ck_source_balance CHECK (rows_received = rows_loaded + rows_repeated + rows_rejected)
);
CREATE TABLE pub.well (
    well_id         INT          NOT NULL CONSTRAINT pk_well PRIMARY KEY,
    register        VARCHAR(10)  NOT NULL CONSTRAINT ck_well_register CHECK (register IN ('BSEE', 'VOLVE', 'AER')),
    well_ref        VARCHAR(30)  NOT NULL,
    setting         VARCHAR(10)  NOT NULL CONSTRAINT ck_well_setting CHECK (setting IN ('OFFSHORE', 'ONSHORE')),
    area            VARCHAR(40)  NULL,
    status          VARCHAR(30)  NULL,
    is_shallow      BIT          NULL,
    drilled_on      DATE         NULL,
    CONSTRAINT uq_well UNIQUE (register, well_ref)
);
CREATE TABLE pub.steel (
    steel_code      VARCHAR(12)  NOT NULL CONSTRAINT pk_steel PRIMARY KEY,
    yield_psi       INT          NOT NULL CONSTRAINT ck_steel_yield CHECK (yield_psi BETWEEN 30000 AND 160000)
);
CREATE TABLE pub.steel_alias (
    steel_text      NVARCHAR(60) COLLATE Latin1_General_BIN2 NOT NULL CONSTRAINT pk_steel_alias PRIMARY KEY,
    steel_code      VARCHAR(12)  NULL CONSTRAINT fk_alias_steel REFERENCES pub.steel(steel_code),
    decided_by      VARCHAR(60)  NOT NULL
);
CREATE TABLE pub.casing_section (
    section_id      INT          NOT NULL CONSTRAINT pk_casing_section PRIMARY KEY,
    well_id         INT          NOT NULL CONSTRAINT fk_section_well REFERENCES pub.well(well_id),
    source_id       INT          NOT NULL CONSTRAINT fk_section_source REFERENCES pub.source_file(source_id),
    source_row      INT          NOT NULL,
    string_type     VARCHAR(10)  NOT NULL CONSTRAINT ck_section_type CHECK (string_type IN ('CASING', 'LINER', 'TIEBACK', 'OTHER', 'NOT GIVEN')),
    od_in           FLOAT        NOT NULL,
    weight_ppf      FLOAT        NOT NULL,
    steel_text      NVARCHAR(60) COLLATE Latin1_General_BIN2 NOT NULL CONSTRAINT fk_section_steel REFERENCES pub.steel_alias(steel_text),
    top_ft          FLOAT        NOT NULL,
    shoe_ft         FLOAT        NOT NULL,
    reported_on     DATE         NOT NULL
);
CREATE TABLE pub.casing_string (
    string_id       INT          NOT NULL CONSTRAINT pk_casing_string PRIMARY KEY,
    well_id         INT          NOT NULL CONSTRAINT fk_string_well REFERENCES pub.well(well_id),
    string_no       INT          NOT NULL CONSTRAINT ck_string_no CHECK (string_no >= 1),
    od_in           FLOAT        NOT NULL CONSTRAINT ck_string_od CHECK (od_in > 0),
    shoe_ft         FLOAT        NOT NULL,
    sections        INT          NOT NULL,
    wall_in         FLOAT        NULL,
    burst_psi       FLOAT        NULL,
    collapse_psi    FLOAT        NULL,
    problem         VARCHAR(80)  NULL,
    CONSTRAINT uq_string UNIQUE (well_id, string_no),
    CONSTRAINT ck_string_rating CHECK ((burst_psi IS NULL AND problem IS NOT NULL) OR (burst_psi > 0 AND problem IS NULL))
);
CREATE TABLE pub.annulus (
    annulus_id      INT          NOT NULL CONSTRAINT pk_annulus PRIMARY KEY,
    well_id         INT          NOT NULL CONSTRAINT fk_annulus_well REFERENCES pub.well(well_id),
    name            CHAR(1)      NOT NULL CONSTRAINT ck_annulus_name CHECK (name IN ('B', 'C', 'D', 'E', 'F', 'G')),
    outer_string_id INT          NOT NULL CONSTRAINT fk_annulus_outer REFERENCES pub.casing_string(string_id),
    inner_string_id INT          NOT NULL CONSTRAINT fk_annulus_inner REFERENCES pub.casing_string(string_id),
    next_string_id  INT          NULL     CONSTRAINT fk_annulus_next REFERENCES pub.casing_string(string_id),
    CONSTRAINT uq_annulus UNIQUE (well_id, name),
    CONSTRAINT ck_annulus_strings CHECK (outer_string_id <> inner_string_id)
);
CREATE TABLE pub.daily_reading (
    well_id         INT          NOT NULL CONSTRAINT fk_reading_well REFERENCES pub.well(well_id),
    reading_date    DATE         NOT NULL,
    annulus_psi     FLOAT        NULL,
    tubing_psi      FLOAT        NULL,
    temp_c          FLOAT        NULL,
    hours_on        FLOAT        NULL CONSTRAINT ck_reading_hours CHECK (hours_on BETWEEN 0 AND 25),
    CONSTRAINT pk_daily_reading PRIMARY KEY (well_id, reading_date)
);
CREATE TABLE pub.shut_in_test (
    test_id             INT          NOT NULL CONSTRAINT pk_shut_in_test PRIMARY KEY,
    well_id             INT          NOT NULL CONSTRAINT fk_test_well REFERENCES pub.well(well_id),
    start_date          DATE         NOT NULL,
    days                INT          NOT NULL,
    annulus_before_psi  FLOAT        NOT NULL,
    annulus_low_psi     FLOAT        NOT NULL,
    annulus_end_psi     FLOAT        NOT NULL,
    lost_share          FLOAT        NOT NULL,
    temp_before_c       FLOAT        NOT NULL,
    temp_low_c          FLOAT        NOT NULL,
    tubing_before_psi   FLOAT        NULL,
    tubing_high_psi     FLOAT        NULL,
    topped_up           BIT          NOT NULL,
    verdict             VARCHAR(10)  NOT NULL CONSTRAINT ck_test_verdict CHECK (verdict IN ('HEAT', 'STAYED', 'REBUILT', 'UNCLEAR')),
    CONSTRAINT uq_test UNIQUE (well_id, start_date)
);
CREATE TABLE pub.resolution (
    resolution_code VARCHAR(20)  NOT NULL CONSTRAINT pk_resolution PRIMARY KEY,
    meaning         NVARCHAR(100) NOT NULL,
    is_repair       BIT          NOT NULL
);
CREATE TABLE pub.integrity_case (
    case_id         INT          NOT NULL CONSTRAINT pk_integrity_case PRIMARY KEY,
    source_id       INT          NOT NULL CONSTRAINT fk_case_source REFERENCES pub.source_file(source_id),
    source_row      INT          NOT NULL,
    well_id         INT          NOT NULL CONSTRAINT fk_case_well REFERENCES pub.well(well_id),
    case_type       VARCHAR(30)  NOT NULL CONSTRAINT ck_case_type CHECK (case_type IN ('VENT FLOW', 'GAS MIGRATION', 'VENT FLOW AND GAS MIGRATION', 'CASING FAILURE')),
    severity        VARCHAR(12)  NOT NULL CONSTRAINT ck_case_severity CHECK (severity IN ('SERIOUS', 'NOT SERIOUS', 'NOT RATED')),
    fluid           VARCHAR(30)  NULL,
    flow_m3d        FLOAT        NULL,
    shut_in_kpa     FLOAT        NULL,
    depth_m         FLOAT        NULL,
    failure_type    VARCHAR(20)  NULL,
    connection      VARCHAR(20)  NULL,
    detected_on     DATE         NULL,
    reported_on     DATE         NOT NULL,
    closed_on       DATE         NULL,
    resolution_code VARCHAR(20)  NOT NULL CONSTRAINT fk_case_resolution REFERENCES pub.resolution(resolution_code),
    CONSTRAINT uq_case_row UNIQUE (source_id, source_row)
);
CREATE TABLE pub.priority_rule (
    factor          VARCHAR(10)  NOT NULL CONSTRAINT ck_priority_factor CHECK (factor IN ('PRESSURE', 'FLOW', 'FLUID', 'HISTORY')),
    label           VARCHAR(30)  NOT NULL,
    at_least        FLOAT        NULL,
    points          FLOAT        NOT NULL CONSTRAINT ck_priority_points CHECK (points >= 0),
    CONSTRAINT pk_priority_rule PRIMARY KEY (factor, label)
);
CREATE TABLE pub.priority_rule_log (                       -- who changed the ranking, when, and why
    log_id          INT IDENTITY NOT NULL CONSTRAINT pk_priority_rule_log PRIMARY KEY,
    factor          VARCHAR(10)  NOT NULL,
    label           VARCHAR(30)  NOT NULL,
    old_points      FLOAT        NOT NULL,
    new_points      FLOAT        NOT NULL,
    reason          NVARCHAR(400) NOT NULL,
    changed_by      SYSNAME      NOT NULL CONSTRAINT df_log_by DEFAULT SUSER_SNAME(),
    changed_at      DATETIME2(0) NOT NULL CONSTRAINT df_log_at DEFAULT SYSUTCDATETIME()
);
CREATE TABLE pub.dq_rule (
    rule_id         CHAR(3)       NOT NULL CONSTRAINT pk_dq_rule PRIMARY KEY,
    question        NVARCHAR(200) NOT NULL,                 -- the check, as a question a colleague would ask
    treatment       NVARCHAR(200) NOT NULL,
    owner           NVARCHAR(50)  NOT NULL
);
CREATE TABLE pub.dq_finding (
    finding_id      INT           NOT NULL CONSTRAINT pk_dq_finding PRIMARY KEY,
    rule_id         CHAR(3)       NOT NULL CONSTRAINT fk_finding_rule REFERENCES pub.dq_rule(rule_id),
    well_id         INT           NULL     CONSTRAINT fk_finding_well REFERENCES pub.well(well_id),
    source_id       INT           NOT NULL CONSTRAINT fk_finding_source REFERENCES pub.source_file(source_id),
    source_row      INT           NULL,
    detail          NVARCHAR(300) NOT NULL
);
CREATE INDEX ix_section_well ON pub.casing_section(well_id);
CREATE INDEX ix_case_well ON pub.integrity_case(well_id, case_type) INCLUDE (resolution_code);
CREATE INDEX ix_case_open ON pub.integrity_case(severity, reported_on) INCLUDE (well_id, fluid, flow_m3d, shut_in_kpa) WHERE closed_on IS NULL;
CREATE INDEX ix_finding_rule ON pub.dq_finding(rule_id) INCLUDE (well_id);
GO
