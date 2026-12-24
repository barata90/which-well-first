-- =====================================================================
-- WIMS: Well Integrity Management System, portable relational schema
-- Dialect : SQLite 3.35+ (used by the Python pipeline and the CI tests)
-- Mirrors : sql/sqlserver/01_schema.sql   (production target, T-SQL)
--           sql/msaccess/01_schema_jet.sql (end-user desktop front end)
-- Design  : 3NF. Reference data, well construction, equipment register,
--           transactions, derived status and data governance are kept in
--           separate tables. Business rules that need history (overdue
--           tests, latest pressure) live in views and in the rule engine.
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- 1. Reference data
-- ---------------------------------------------------------------------
CREATE TABLE field (
    field_id        INTEGER PRIMARY KEY,
    field_code      TEXT    NOT NULL UNIQUE,
    field_name      TEXT    NOT NULL,
    location_type   TEXT    NOT NULL CHECK (location_type IN ('ONSHORE','OFFSHORE'))
);

CREATE TABLE facility (
    facility_id     INTEGER PRIMARY KEY,
    field_id        INTEGER NOT NULL REFERENCES field(field_id),
    facility_code   TEXT    NOT NULL UNIQUE,
    facility_type   TEXT    NOT NULL CHECK (facility_type IN ('PLATFORM','WELLPAD')),
    is_manned       INTEGER NOT NULL CHECK (is_manned IN (0,1)),
    visit_weekday   INTEGER NOT NULL CHECK (visit_weekday BETWEEN 0 AND 6) -- routine operator visit day
);

CREATE TABLE element_type (
    element_type     TEXT PRIMARY KEY,
    description      TEXT NOT NULL,
    default_envelope TEXT NOT NULL CHECK (default_envelope IN ('PRIMARY','SECONDARY')),
    failure_severity TEXT NOT NULL CHECK (failure_severity IN ('LOW','MEDIUM','HIGH'))
);

-- Test regime depends on the element type AND on the location type
CREATE TABLE test_requirement (
    element_type        TEXT    NOT NULL REFERENCES element_type(element_type),
    location_type       TEXT    NOT NULL CHECK (location_type IN ('ONSHORE','OFFSHORE')),
    interval_days       INTEGER NOT NULL CHECK (interval_days > 0),
    accept_liquid_ccmin REAL    NOT NULL CHECK (accept_liquid_ccmin >= 0),
    accept_gas_scfmin   REAL    NOT NULL CHECK (accept_gas_scfmin >= 0),
    PRIMARY KEY (element_type, location_type)
);

-- ---------------------------------------------------------------------
-- 2. Well and well construction
-- ---------------------------------------------------------------------
CREATE TABLE well (
    well_id         INTEGER PRIMARY KEY,
    well_name       TEXT    NOT NULL UNIQUE,
    field_id        INTEGER NOT NULL REFERENCES field(field_id),
    facility_id     INTEGER NOT NULL REFERENCES facility(facility_id),
    well_type       TEXT    NOT NULL CHECK (well_type IN ('PRODUCER','WATER_INJECTOR','GAS_INJECTOR')),
    fluid_type      TEXT    NOT NULL CHECK (fluid_type IN ('OIL','GAS','WATER')),
    h2s_flag        INTEGER NOT NULL CHECK (h2s_flag IN (0,1)),
    completion_date TEXT    NOT NULL,
    well_status     TEXT    NOT NULL CHECK (well_status IN ('ACTIVE','SHUT_IN','SUSPENDED'))
);

CREATE TABLE casing_string (
    casing_id        INTEGER PRIMARY KEY,
    well_id          INTEGER NOT NULL REFERENCES well(well_id),
    string_order     INTEGER NOT NULL CHECK (string_order >= 1),   -- 1 = innermost (tubing)
    string_type      TEXT    NOT NULL CHECK (string_type IN ('TUBING','PRODUCTION','INTERMEDIATE','SURFACE','CONDUCTOR')),
    od_in            REAL    NOT NULL CHECK (od_in > 0),
    weight_ppf       REAL    NOT NULL CHECK (weight_ppf > 0),
    grade            TEXT    NOT NULL,
    setting_depth_ft REAL    NOT NULL CHECK (setting_depth_ft > 0),
    miyp_psi         REAL    NOT NULL CHECK (miyp_psi > 0),      -- minimum internal yield (burst) rating
    collapse_psi     REAL    NOT NULL CHECK (collapse_psi > 0),
    UNIQUE (well_id, string_order)
);

CREATE TABLE annulus (
    annulus_id      INTEGER PRIMARY KEY,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    annulus_name    TEXT    NOT NULL CHECK (annulus_name IN ('A','B','C','D')),
    inner_casing_id INTEGER NOT NULL REFERENCES casing_string(casing_id),
    outer_casing_id INTEGER NOT NULL REFERENCES casing_string(casing_id),
    mawop_psi       REAL,          -- set by rules.calculate_mawop (mirror: usp_CalculateMAWOP)
    mawop_basis     TEXT,
    CHECK (inner_casing_id <> outer_casing_id),
    UNIQUE (well_id, annulus_name)
);

-- ---------------------------------------------------------------------
-- 3. Equipment register: well barrier elements
-- ---------------------------------------------------------------------
CREATE TABLE barrier_element (
    element_id          INTEGER PRIMARY KEY,
    well_id             INTEGER NOT NULL REFERENCES well(well_id),
    element_type        TEXT    NOT NULL REFERENCES element_type(element_type),
    envelope            TEXT    NOT NULL CHECK (envelope IN ('PRIMARY','SECONDARY')),
    annulus_id          INTEGER REFERENCES annulus(annulus_id),   -- annulus access valves only
    manufacturer        TEXT    NOT NULL,
    install_date        TEXT    NOT NULL,
    removed_date        TEXT,
    replaces_element_id INTEGER REFERENCES barrier_element(element_id),
    CHECK (removed_date IS NULL OR removed_date >= install_date)
);

-- ---------------------------------------------------------------------
-- 4. Data governance: every transactional row carries its load batch
-- ---------------------------------------------------------------------
CREATE TABLE data_load_batch (
    batch_id        INTEGER PRIMARY KEY,
    source_system   TEXT    NOT NULL CHECK (source_system IN ('SCADA_HISTORIAN','WIMS_ENTRY','LEGACY_LOGBOOK','MAINTENANCE_CMMS')),
    source_file     TEXT    NOT NULL,
    loaded_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    rows_received   INTEGER NOT NULL CHECK (rows_received >= 0),
    rows_loaded     INTEGER NOT NULL CHECK (rows_loaded >= 0),
    rows_rejected   INTEGER NOT NULL CHECK (rows_rejected >= 0),
    CHECK (rows_loaded + rows_rejected = rows_received)
);

-- ---------------------------------------------------------------------
-- 5. Transactions
-- ---------------------------------------------------------------------
CREATE TABLE well_daily_condition (
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    condition_date  TEXT    NOT NULL,
    is_flowing      INTEGER NOT NULL CHECK (is_flowing IN (0,1)),
    wellhead_temp_f REAL,
    thp_psi         REAL,                                  -- tubing head pressure
    batch_id        INTEGER NOT NULL REFERENCES data_load_batch(batch_id),
    PRIMARY KEY (well_id, condition_date)
);

CREATE TABLE annulus_pressure_reading (
    reading_id      INTEGER PRIMARY KEY,
    annulus_id      INTEGER NOT NULL REFERENCES annulus(annulus_id),
    reading_date    TEXT    NOT NULL,
    pressure_psi    REAL,                    -- NULL kept on purpose: reported by DQ rules
    source          TEXT    NOT NULL CHECK (source IN ('SCADA','MANUAL')),
    batch_id        INTEGER NOT NULL REFERENCES data_load_batch(batch_id)
    -- No UNIQUE(annulus_id, reading_date): source rows are stored as received and
    -- duplicates are reported by rule DQ05, never silently dropped.
);

CREATE TABLE annulus_bleed_event (
    bleed_id        INTEGER PRIMARY KEY,
    annulus_id      INTEGER NOT NULL REFERENCES annulus(annulus_id),
    bleed_date      TEXT    NOT NULL,
    start_psi       REAL    NOT NULL CHECK (start_psi >= 0),
    end_psi         REAL    NOT NULL CHECK (end_psi >= 0),
    bleed_hours     REAL    NOT NULL CHECK (bleed_hours > 0),
    returns_type    TEXT    NOT NULL CHECK (returns_type IN ('GAS','LIQUID','GAS_AND_LIQUID','NONE')),
    is_diagnostic   INTEGER NOT NULL CHECK (is_diagnostic IN (0,1)),   -- bleed-down / build-up test
    buildup_24h_psi REAL,                                              -- diagnostic tests only
    diagnosis       TEXT    CHECK (diagnosis IN ('THERMAL','SCP','INCONCLUSIVE')),
    CHECK (is_diagnostic = 1 OR (buildup_24h_psi IS NULL AND diagnosis IS NULL))
);

CREATE TABLE integrity_test (
    test_id         INTEGER PRIMARY KEY,
    element_id      INTEGER NOT NULL REFERENCES barrier_element(element_id),
    test_date       TEXT    NOT NULL,
    due_date        TEXT    NOT NULL,
    is_scheduled    INTEGER NOT NULL CHECK (is_scheduled IN (0,1)),     -- 0 = after repair / on demand
    leak_rate       REAL    NOT NULL CHECK (leak_rate >= 0),
    leak_unit       TEXT    NOT NULL CHECK (leak_unit IN ('CC_MIN','SCF_MIN')),
    result          TEXT    NOT NULL CHECK (result IN ('PASS','FAIL'))
);

CREATE TABLE anomaly (
    anomaly_id      INTEGER PRIMARY KEY,
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    element_id      INTEGER REFERENCES barrier_element(element_id),
    annulus_id      INTEGER REFERENCES annulus(annulus_id),
    anomaly_type    TEXT    NOT NULL CHECK (anomaly_type IN (
                        'BARRIER_ELEMENT_FAILURE','SUSTAINED_CASING_PRESSURE',
                        'ANNULUS_ABOVE_MAWOP','LEAK_RATE_TREND')),
    envelope        TEXT    CHECK (envelope IN ('PRIMARY','SECONDARY')),
    severity        TEXT    NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    detected_date   TEXT    NOT NULL,
    closed_date     TEXT,
    status          TEXT    NOT NULL CHECK (status IN ('OPEN','CLOSED')),
    CHECK (closed_date IS NULL OR closed_date >= detected_date),
    CHECK ((status = 'OPEN' AND closed_date IS NULL) OR (status = 'CLOSED' AND closed_date IS NOT NULL)),
    CHECK (element_id IS NOT NULL OR annulus_id IS NOT NULL)
);

CREATE TABLE work_order (
    work_order_id   INTEGER PRIMARY KEY,
    anomaly_id      INTEGER NOT NULL REFERENCES anomaly(anomaly_id),
    wo_type         TEXT    NOT NULL,
    raised_date     TEXT    NOT NULL,
    completed_date  TEXT,
    cost_usd        REAL    CHECK (cost_usd >= 0),
    wo_status       TEXT    NOT NULL CHECK (wo_status IN ('PLANNED','IN_PROGRESS','COMPLETED')),
    CHECK ((wo_status = 'COMPLETED') = (completed_date IS NOT NULL))
);

-- ---------------------------------------------------------------------
-- 6. Derived status (written by the rule engine / usp_RefreshWellIntegrityStatus)
-- ---------------------------------------------------------------------
CREATE TABLE well_integrity_status (
    well_id         INTEGER NOT NULL REFERENCES well(well_id),
    status_date     TEXT    NOT NULL,
    category        TEXT    NOT NULL CHECK (category IN ('GREEN','YELLOW','ORANGE','RED')),
    rule_code       TEXT    NOT NULL,
    rationale       TEXT    NOT NULL,
    PRIMARY KEY (well_id, status_date)
);

CREATE TABLE audit_log (
    audit_id        INTEGER PRIMARY KEY,
    table_name      TEXT    NOT NULL,
    record_key      TEXT    NOT NULL,
    action          TEXT    NOT NULL CHECK (action IN ('INSERT','UPDATE','DELETE')),
    changed_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    detail          TEXT
);

-- Data-quality rule catalogue and exception register (owned by the WIMS focal point)
CREATE TABLE dq_rule (
    rule_id                 TEXT PRIMARY KEY,
    dimension               TEXT NOT NULL CHECK (dimension IN
                                ('COMPLETENESS','VALIDITY','UNIQUENESS','CONSISTENCY','TIMELINESS','INTEGRITY')),
    table_name              TEXT NOT NULL,
    description             TEXT NOT NULL,
    severity                TEXT NOT NULL CHECK (severity IN ('LOW','MEDIUM','HIGH')),
    excludes_from_analytics INTEGER NOT NULL CHECK (excludes_from_analytics IN (0,1)),
    data_owner              TEXT NOT NULL
);

CREATE TABLE dq_exception (
    exception_id    INTEGER PRIMARY KEY,
    rule_id         TEXT    NOT NULL REFERENCES dq_rule(rule_id),
    table_name      TEXT    NOT NULL,
    record_id       INTEGER,              -- primary key of the offending row
    record_ref      TEXT    NOT NULL,     -- readable reference for the data steward
    detail          TEXT,
    run_date        TEXT    NOT NULL
);
CREATE INDEX ix_dq_exception_record ON dq_exception(table_name, record_id);

-- Single-row parameter table: "as of" date and thresholds used by every view.
CREATE TABLE report_param (
    param_id              INTEGER PRIMARY KEY CHECK (param_id = 1),
    as_of_date            TEXT NOT NULL,
    monitor_threshold_psi REAL NOT NULL,
    approach_ratio        REAL NOT NULL
);

-- ---------------------------------------------------------------------
-- 7. Indexes for the reporting and data-quality queries
-- ---------------------------------------------------------------------
CREATE INDEX ix_reading_annulus_date ON annulus_pressure_reading(annulus_id, reading_date);
CREATE INDEX ix_bleed_annulus_date   ON annulus_bleed_event(annulus_id, bleed_date);
CREATE INDEX ix_test_element_date    ON integrity_test(element_id, test_date);
CREATE INDEX ix_element_well         ON barrier_element(well_id, element_type);
CREATE INDEX ix_anomaly_well_status  ON anomaly(well_id, status);
CREATE INDEX ix_wo_anomaly           ON work_order(anomaly_id);

-- ---------------------------------------------------------------------
-- 8. Audit triggers: corrections to test results and anomaly closure are traceable
-- ---------------------------------------------------------------------
CREATE TRIGGER trg_integrity_test_update
AFTER UPDATE OF result, leak_rate, test_date ON integrity_test
BEGIN
    INSERT INTO audit_log(table_name, record_key, action, detail)
    VALUES ('integrity_test', NEW.test_id, 'UPDATE',
            'result ' || OLD.result || '->' || NEW.result ||
            '; leak ' || OLD.leak_rate || '->' || NEW.leak_rate ||
            '; date ' || OLD.test_date || '->' || NEW.test_date);
END;

CREATE TRIGGER trg_integrity_test_delete
AFTER DELETE ON integrity_test
BEGIN
    INSERT INTO audit_log(table_name, record_key, action, detail)
    VALUES ('integrity_test', OLD.test_id, 'DELETE',
            'element ' || OLD.element_id || '; ' || OLD.test_date || '; ' || OLD.result);
END;

CREATE TRIGGER trg_anomaly_status
AFTER UPDATE OF status ON anomaly
BEGIN
    INSERT INTO audit_log(table_name, record_key, action, detail)
    VALUES ('anomaly', NEW.anomaly_id, 'UPDATE', 'status ' || OLD.status || '->' || NEW.status);
END;
