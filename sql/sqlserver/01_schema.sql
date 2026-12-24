/* =====================================================================
   WIMS: Well Integrity Management System
   Target : Microsoft SQL Server 2022 (T-SQL)
   Purpose: production schema. Same entities and constraints as
            sql/sqlite/schema.sql, organised in three schemas:
              ref   - reference data owned by well integrity engineering
              wims  - wells, construction, equipment register, transactions
              audit - data governance (load batches, DQ register, change log)
   Run    : sqlcmd -S <server> -d WIMS -i 01_schema.sql   (GO separates batches)
   ===================================================================== */
SET NOCOUNT ON;
GO
IF SCHEMA_ID('ref')   IS NULL EXEC('CREATE SCHEMA ref');
IF SCHEMA_ID('wims')  IS NULL EXEC('CREATE SCHEMA wims');
IF SCHEMA_ID('audit') IS NULL EXEC('CREATE SCHEMA audit');
GO

/* ---------- 1. Reference data ---------------------------------------- */
CREATE TABLE ref.field (
    field_id        INT           NOT NULL CONSTRAINT pk_field PRIMARY KEY,
    field_code      VARCHAR(20)   NOT NULL CONSTRAINT uq_field_code UNIQUE,
    field_name      NVARCHAR(100) NOT NULL,
    location_type   VARCHAR(10)   NOT NULL CONSTRAINT ck_field_loc CHECK (location_type IN ('ONSHORE','OFFSHORE'))
);

CREATE TABLE ref.facility (
    facility_id     INT          NOT NULL CONSTRAINT pk_facility PRIMARY KEY,
    field_id        INT          NOT NULL CONSTRAINT fk_facility_field REFERENCES ref.field(field_id),
    facility_code   VARCHAR(30)  NOT NULL CONSTRAINT uq_facility_code UNIQUE,
    facility_type   VARCHAR(10)  NOT NULL CONSTRAINT ck_facility_type CHECK (facility_type IN ('PLATFORM','WELLPAD')),
    is_manned       BIT          NOT NULL,
    visit_weekday   TINYINT      NOT NULL CONSTRAINT ck_facility_visit CHECK (visit_weekday BETWEEN 0 AND 6)
);

CREATE TABLE ref.element_type (
    element_type     VARCHAR(10)   NOT NULL CONSTRAINT pk_element_type PRIMARY KEY,
    description      NVARCHAR(200) NOT NULL,
    default_envelope VARCHAR(10)   NOT NULL CONSTRAINT ck_etype_env CHECK (default_envelope IN ('PRIMARY','SECONDARY')),
    failure_severity VARCHAR(6)    NOT NULL CONSTRAINT ck_etype_sev CHECK (failure_severity IN ('LOW','MEDIUM','HIGH'))
);

CREATE TABLE ref.test_requirement (
    element_type        VARCHAR(10)   NOT NULL CONSTRAINT fk_treq_etype REFERENCES ref.element_type(element_type),
    location_type       VARCHAR(10)   NOT NULL CONSTRAINT ck_treq_loc CHECK (location_type IN ('ONSHORE','OFFSHORE')),
    interval_days       INT           NOT NULL CONSTRAINT ck_treq_interval CHECK (interval_days > 0),
    accept_liquid_ccmin DECIMAL(10,2) NOT NULL,
    accept_gas_scfmin   DECIMAL(10,2) NOT NULL,
    CONSTRAINT pk_test_requirement PRIMARY KEY (element_type, location_type)
);

/* ---------- 2. Wells and construction -------------------------------- */
CREATE TABLE wims.well (
    well_id         INT          NOT NULL CONSTRAINT pk_well PRIMARY KEY,
    well_name       VARCHAR(30)  NOT NULL CONSTRAINT uq_well_name UNIQUE,
    field_id        INT          NOT NULL CONSTRAINT fk_well_field REFERENCES ref.field(field_id),
    facility_id     INT          NOT NULL CONSTRAINT fk_well_facility REFERENCES ref.facility(facility_id),
    well_type       VARCHAR(20)  NOT NULL CONSTRAINT ck_well_type CHECK (well_type IN ('PRODUCER','WATER_INJECTOR','GAS_INJECTOR')),
    fluid_type      VARCHAR(10)  NOT NULL CONSTRAINT ck_well_fluid CHECK (fluid_type IN ('OIL','GAS','WATER')),
    h2s_flag        BIT          NOT NULL,
    completion_date DATE         NOT NULL,
    well_status     VARCHAR(10)  NOT NULL CONSTRAINT ck_well_status CHECK (well_status IN ('ACTIVE','SHUT_IN','SUSPENDED'))
);

CREATE TABLE wims.casing_string (
    casing_id        INT          NOT NULL CONSTRAINT pk_casing PRIMARY KEY,
    well_id          INT          NOT NULL CONSTRAINT fk_casing_well REFERENCES wims.well(well_id),
    string_order     TINYINT      NOT NULL CONSTRAINT ck_casing_order CHECK (string_order >= 1),
    string_type      VARCHAR(15)  NOT NULL CONSTRAINT ck_casing_type
                         CHECK (string_type IN ('TUBING','PRODUCTION','INTERMEDIATE','SURFACE','CONDUCTOR')),
    od_in            DECIMAL(6,3) NOT NULL CONSTRAINT ck_casing_od CHECK (od_in > 0),
    weight_ppf       DECIMAL(6,2) NOT NULL CONSTRAINT ck_casing_wt CHECK (weight_ppf > 0),
    grade            VARCHAR(10)  NOT NULL,
    setting_depth_ft DECIMAL(8,1) NOT NULL CONSTRAINT ck_casing_depth CHECK (setting_depth_ft > 0),
    miyp_psi         DECIMAL(8,1) NOT NULL CONSTRAINT ck_casing_miyp CHECK (miyp_psi > 0),
    collapse_psi     DECIMAL(8,1) NOT NULL CONSTRAINT ck_casing_col  CHECK (collapse_psi > 0),
    CONSTRAINT uq_casing_order UNIQUE (well_id, string_order)
);

CREATE TABLE wims.annulus (
    annulus_id      INT          NOT NULL CONSTRAINT pk_annulus PRIMARY KEY,
    well_id         INT          NOT NULL CONSTRAINT fk_annulus_well REFERENCES wims.well(well_id),
    annulus_name    CHAR(1)      NOT NULL CONSTRAINT ck_annulus_name CHECK (annulus_name IN ('A','B','C','D')),
    inner_casing_id INT          NOT NULL CONSTRAINT fk_annulus_inner REFERENCES wims.casing_string(casing_id),
    outer_casing_id INT          NOT NULL CONSTRAINT fk_annulus_outer REFERENCES wims.casing_string(casing_id),
    mawop_psi       DECIMAL(8,1) NULL,
    mawop_basis     VARCHAR(60)  NULL,
    CONSTRAINT ck_annulus_strings CHECK (inner_casing_id <> outer_casing_id),
    CONSTRAINT uq_annulus UNIQUE (well_id, annulus_name)
);

/* ---------- 3. Equipment register ------------------------------------ */
CREATE TABLE wims.barrier_element (
    element_id          INT          NOT NULL CONSTRAINT pk_element PRIMARY KEY,
    well_id             INT          NOT NULL CONSTRAINT fk_element_well REFERENCES wims.well(well_id),
    element_type        VARCHAR(10)  NOT NULL CONSTRAINT fk_element_type REFERENCES ref.element_type(element_type),
    envelope            VARCHAR(10)  NOT NULL CONSTRAINT ck_element_env CHECK (envelope IN ('PRIMARY','SECONDARY')),
    annulus_id          INT          NULL CONSTRAINT fk_element_annulus REFERENCES wims.annulus(annulus_id),
    manufacturer        NVARCHAR(60) NOT NULL,
    install_date        DATE         NOT NULL,
    removed_date        DATE         NULL,
    replaces_element_id INT          NULL CONSTRAINT fk_element_replaces REFERENCES wims.barrier_element(element_id),
    is_active AS CAST(CASE WHEN removed_date IS NULL THEN 1 ELSE 0 END AS BIT),
    CONSTRAINT ck_element_dates CHECK (removed_date IS NULL OR removed_date >= install_date)
);
CREATE INDEX ix_element_well ON wims.barrier_element (well_id, element_type);

/* ---------- 4. Data governance ---------------------------------------- */
CREATE TABLE audit.data_load_batch (
    batch_id        INT           NOT NULL CONSTRAINT pk_batch PRIMARY KEY,
    source_system   VARCHAR(20)   NOT NULL CONSTRAINT ck_batch_src
                        CHECK (source_system IN ('SCADA_HISTORIAN','WIMS_ENTRY','LEGACY_LOGBOOK','MAINTENANCE_CMMS')),
    source_file     NVARCHAR(260) NOT NULL,
    loaded_at       DATETIME2(0)  NOT NULL CONSTRAINT df_batch_loaded DEFAULT SYSUTCDATETIME(),
    rows_received   INT           NOT NULL CONSTRAINT ck_batch_recv CHECK (rows_received >= 0),
    rows_loaded     INT           NOT NULL CONSTRAINT ck_batch_load CHECK (rows_loaded >= 0),
    rows_rejected   INT           NOT NULL CONSTRAINT ck_batch_rej  CHECK (rows_rejected >= 0),
    CONSTRAINT ck_batch_balance CHECK (rows_loaded + rows_rejected = rows_received)
);

/* ---------- 5. Transactions ------------------------------------------- */
CREATE TABLE wims.well_daily_condition (
    well_id         INT          NOT NULL CONSTRAINT fk_cond_well REFERENCES wims.well(well_id),
    condition_date  DATE         NOT NULL,
    is_flowing      BIT          NOT NULL,
    wellhead_temp_f DECIMAL(6,1) NULL,
    thp_psi         DECIMAL(8,1) NULL,
    batch_id        INT          NOT NULL CONSTRAINT fk_cond_batch REFERENCES audit.data_load_batch(batch_id),
    CONSTRAINT pk_well_daily_condition PRIMARY KEY (well_id, condition_date)
);

CREATE TABLE wims.annulus_pressure_reading (
    reading_id      BIGINT       NOT NULL CONSTRAINT pk_reading PRIMARY KEY NONCLUSTERED,
    annulus_id      INT          NOT NULL CONSTRAINT fk_reading_annulus REFERENCES wims.annulus(annulus_id),
    reading_date    DATE         NOT NULL,
    pressure_psi    DECIMAL(8,1) NULL,          -- NULL kept: reported by DQ01
    source          VARCHAR(10)  NOT NULL CONSTRAINT ck_reading_src CHECK (source IN ('SCADA','MANUAL')),
    batch_id        INT          NOT NULL CONSTRAINT fk_reading_batch REFERENCES audit.data_load_batch(batch_id)
);
-- Time-series access pattern: cluster on (annulus, date); duplicates allowed and reported by DQ05
CREATE CLUSTERED INDEX cix_reading ON wims.annulus_pressure_reading (annulus_id, reading_date);

CREATE TABLE wims.annulus_bleed_event (
    bleed_id        INT          NOT NULL CONSTRAINT pk_bleed PRIMARY KEY,
    annulus_id      INT          NOT NULL CONSTRAINT fk_bleed_annulus REFERENCES wims.annulus(annulus_id),
    bleed_date      DATE         NOT NULL,
    start_psi       DECIMAL(8,1) NOT NULL CONSTRAINT ck_bleed_start CHECK (start_psi >= 0),
    end_psi         DECIMAL(8,1) NOT NULL CONSTRAINT ck_bleed_end CHECK (end_psi >= 0),
    bleed_hours     DECIMAL(5,1) NOT NULL CONSTRAINT ck_bleed_hours CHECK (bleed_hours > 0),
    returns_type    VARCHAR(15)  NOT NULL CONSTRAINT ck_bleed_returns
                        CHECK (returns_type IN ('GAS','LIQUID','GAS_AND_LIQUID','NONE')),
    is_diagnostic   BIT          NOT NULL,
    buildup_24h_psi DECIMAL(8,1) NULL,
    diagnosis       VARCHAR(12)  NULL CONSTRAINT ck_bleed_diag CHECK (diagnosis IN ('THERMAL','SCP','INCONCLUSIVE')),
    CONSTRAINT ck_bleed_diag_only CHECK (is_diagnostic = 1 OR (buildup_24h_psi IS NULL AND diagnosis IS NULL))
);
CREATE INDEX ix_bleed_annulus_date ON wims.annulus_bleed_event (annulus_id, bleed_date);

CREATE TABLE wims.integrity_test (
    test_id      INT           NOT NULL CONSTRAINT pk_itest PRIMARY KEY,
    element_id   INT           NOT NULL CONSTRAINT fk_itest_element REFERENCES wims.barrier_element(element_id),
    test_date    DATE          NOT NULL,
    due_date     DATE          NOT NULL,
    is_scheduled BIT           NOT NULL,
    leak_rate    DECIMAL(10,2) NOT NULL CONSTRAINT ck_itest_leak CHECK (leak_rate >= 0),
    leak_unit    VARCHAR(8)    NOT NULL CONSTRAINT ck_itest_unit CHECK (leak_unit IN ('CC_MIN','SCF_MIN')),
    result       VARCHAR(4)    NOT NULL CONSTRAINT ck_itest_result CHECK (result IN ('PASS','FAIL')),
    days_late AS (CASE WHEN test_date > due_date THEN DATEDIFF(DAY, due_date, test_date) ELSE 0 END)
);
CREATE INDEX ix_itest_element_date ON wims.integrity_test (element_id, test_date) INCLUDE (result);

CREATE TABLE wims.anomaly (
    anomaly_id    INT          NOT NULL CONSTRAINT pk_anomaly PRIMARY KEY,
    well_id       INT          NOT NULL CONSTRAINT fk_anomaly_well REFERENCES wims.well(well_id),
    element_id    INT          NULL CONSTRAINT fk_anomaly_element REFERENCES wims.barrier_element(element_id),
    annulus_id    INT          NULL CONSTRAINT fk_anomaly_annulus REFERENCES wims.annulus(annulus_id),
    anomaly_type  VARCHAR(30)  NOT NULL CONSTRAINT ck_anomaly_type CHECK (anomaly_type IN
                      ('BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE','ANNULUS_ABOVE_MAWOP','LEAK_RATE_TREND')),
    envelope      VARCHAR(10)  NULL CONSTRAINT ck_anomaly_env CHECK (envelope IN ('PRIMARY','SECONDARY')),
    severity      VARCHAR(6)   NOT NULL CONSTRAINT ck_anomaly_sev CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    detected_date DATE         NOT NULL,
    closed_date   DATE         NULL,
    status        VARCHAR(6)   NOT NULL CONSTRAINT ck_anomaly_status CHECK (status IN ('OPEN','CLOSED')),
    CONSTRAINT ck_anomaly_dates  CHECK (closed_date IS NULL OR closed_date >= detected_date),
    CONSTRAINT ck_anomaly_closed CHECK ((status = 'OPEN' AND closed_date IS NULL) OR (status = 'CLOSED' AND closed_date IS NOT NULL)),
    CONSTRAINT ck_anomaly_target CHECK (element_id IS NOT NULL OR annulus_id IS NOT NULL)
);
CREATE INDEX ix_anomaly_open ON wims.anomaly (well_id) INCLUDE (anomaly_type, envelope, severity) WHERE status = 'OPEN';

CREATE TABLE wims.work_order (
    work_order_id  INT           NOT NULL CONSTRAINT pk_wo PRIMARY KEY,
    anomaly_id     INT           NOT NULL CONSTRAINT fk_wo_anomaly REFERENCES wims.anomaly(anomaly_id),
    wo_type        VARCHAR(40)   NOT NULL,
    raised_date    DATE          NOT NULL,
    completed_date DATE          NULL,
    cost_usd       DECIMAL(12,2) NULL CONSTRAINT ck_wo_cost CHECK (cost_usd >= 0),
    wo_status      VARCHAR(12)   NOT NULL CONSTRAINT ck_wo_status CHECK (wo_status IN ('PLANNED','IN_PROGRESS','COMPLETED')),
    CONSTRAINT ck_wo_completed CHECK ((wo_status = 'COMPLETED' AND completed_date IS NOT NULL)
                                   OR (wo_status <> 'COMPLETED' AND completed_date IS NULL))
);

/* ---------- 6. Derived status ----------------------------------------- */
CREATE TABLE wims.well_integrity_status (
    well_id     INT           NOT NULL CONSTRAINT fk_wis_well REFERENCES wims.well(well_id),
    status_date DATE          NOT NULL,
    category    VARCHAR(6)    NOT NULL CONSTRAINT ck_wis_cat CHECK (category IN ('GREEN','YELLOW','ORANGE','RED')),
    rule_code   VARCHAR(30)   NOT NULL,
    rationale   NVARCHAR(400) NOT NULL,
    CONSTRAINT pk_wis PRIMARY KEY (well_id, status_date)
);

/* ---------- 7. Data-quality register and change log -------------------- */
CREATE TABLE audit.dq_rule (
    rule_id                 VARCHAR(6)    NOT NULL CONSTRAINT pk_dq_rule PRIMARY KEY,
    dimension               VARCHAR(15)   NOT NULL CONSTRAINT ck_dq_dim CHECK (dimension IN
                                ('COMPLETENESS','VALIDITY','UNIQUENESS','CONSISTENCY','TIMELINESS','INTEGRITY')),
    table_name              SYSNAME       NOT NULL,
    description             NVARCHAR(300) NOT NULL,
    severity                VARCHAR(6)    NOT NULL CONSTRAINT ck_dq_sev CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    excludes_from_analytics BIT           NOT NULL,
    data_owner              NVARCHAR(80)  NOT NULL
);

CREATE TABLE audit.dq_exception (
    exception_id  BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT pk_dq_exception PRIMARY KEY,
    rule_id       VARCHAR(6)    NOT NULL CONSTRAINT fk_dq_exception_rule REFERENCES audit.dq_rule(rule_id),
    table_name    SYSNAME       NOT NULL,
    record_id     BIGINT        NULL,
    record_ref    NVARCHAR(200) NOT NULL,
    detail        NVARCHAR(400) NULL,
    run_date      DATE          NOT NULL
);
CREATE INDEX ix_dq_exception_record ON audit.dq_exception (table_name, record_id) INCLUDE (rule_id);

CREATE TABLE audit.change_log (
    audit_id    BIGINT IDENTITY(1,1) NOT NULL CONSTRAINT pk_change_log PRIMARY KEY,
    table_name  SYSNAME       NOT NULL,
    record_key  VARCHAR(50)   NOT NULL,
    action      VARCHAR(6)    NOT NULL CONSTRAINT ck_change_action CHECK (action IN ('INSERT','UPDATE','DELETE')),
    changed_by  SYSNAME       NOT NULL CONSTRAINT df_change_user DEFAULT SUSER_SNAME(),
    changed_at  DATETIME2(3)  NOT NULL CONSTRAINT df_change_time DEFAULT SYSUTCDATETIME(),
    old_values  NVARCHAR(MAX) NULL,
    new_values  NVARCHAR(MAX) NULL
);
GO

/* Every correction or deletion of a barrier test result is traceable */
CREATE TRIGGER wims.trg_integrity_test_audit
ON wims.integrity_test
AFTER UPDATE, DELETE
AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO audit.change_log (table_name, record_key, action, old_values, new_values)
    SELECT 'wims.integrity_test',
           CAST(d.test_id AS VARCHAR(50)),
           CASE WHEN i.test_id IS NULL THEN 'DELETE' ELSE 'UPDATE' END,
           (SELECT d.result, d.leak_rate, d.test_date FOR JSON PATH, WITHOUT_ARRAY_WRAPPER),
           CASE WHEN i.test_id IS NULL THEN NULL
                ELSE (SELECT i.result, i.leak_rate, i.test_date FOR JSON PATH, WITHOUT_ARRAY_WRAPPER) END
    FROM deleted d
    LEFT JOIN inserted i ON i.test_id = d.test_id;
END;
GO

/* Opening or closing an anomaly is traceable */
CREATE TRIGGER wims.trg_anomaly_status_audit
ON wims.anomaly
AFTER UPDATE
AS
BEGIN
    SET NOCOUNT ON;
    INSERT INTO audit.change_log (table_name, record_key, action, old_values, new_values)
    SELECT 'wims.anomaly', CAST(i.anomaly_id AS VARCHAR(50)), 'UPDATE',
           (SELECT d.status, d.closed_date FOR JSON PATH, WITHOUT_ARRAY_WRAPPER),
           (SELECT i.status, i.closed_date FOR JSON PATH, WITHOUT_ARRAY_WRAPPER)
    FROM inserted i
    JOIN deleted d ON d.anomaly_id = i.anomaly_id
    WHERE ISNULL(d.status, '') <> ISNULL(i.status, '');
END;
GO
