-- =====================================================================
-- WIMS front-end tables for Microsoft Access (ACE / Jet SQL, ANSI-92 mode)
-- ---------------------------------------------------------------------
-- Purpose : a light desktop front end for field engineers who enter
--           barrier tests and anomalies offline. SQL Server stays the
--           system of record; these tables mirror its keys so records can
--           be appended to SQL Server (or the tables linked via ODBC).
-- Build   : run sql/msaccess/build_access_db.vba from an empty .accdb.
--           It executes each statement below through ADO
--           (CurrentProject.Connection), which accepts ANSI-92 syntax,
--           including CHECK constraints. Access runs one statement at a time.
-- Not executed in CI (needs Windows and Access); kept in step with
-- sql/sqlite/schema.sql by tests/test_schema.py (table and column names).
-- =====================================================================

CREATE TABLE field (
    field_id      LONG      NOT NULL CONSTRAINT pk_field PRIMARY KEY,
    field_code    TEXT(20)  NOT NULL CONSTRAINT uq_field_code UNIQUE,
    field_name    TEXT(100) NOT NULL,
    location_type TEXT(10)  NOT NULL
);

CREATE TABLE facility (
    facility_id   LONG     NOT NULL CONSTRAINT pk_facility PRIMARY KEY,
    field_id      LONG     NOT NULL CONSTRAINT fk_facility_field REFERENCES field (field_id),
    facility_code TEXT(30) NOT NULL CONSTRAINT uq_facility_code UNIQUE,
    facility_type TEXT(10) NOT NULL,
    is_manned     BIT      NOT NULL,
    visit_weekday BYTE     NOT NULL
);

CREATE TABLE element_type (
    element_type     TEXT(10)  NOT NULL CONSTRAINT pk_element_type PRIMARY KEY,
    description      TEXT(200) NOT NULL,
    default_envelope TEXT(10)  NOT NULL,
    failure_severity TEXT(6)   NOT NULL
);

CREATE TABLE test_requirement (
    element_type        TEXT(10) NOT NULL CONSTRAINT fk_treq_etype REFERENCES element_type (element_type),
    location_type       TEXT(10) NOT NULL,
    interval_days       LONG     NOT NULL,
    accept_liquid_ccmin DOUBLE   NOT NULL,
    accept_gas_scfmin   DOUBLE   NOT NULL,
    CONSTRAINT pk_test_requirement PRIMARY KEY (element_type, location_type)
);

CREATE TABLE well (
    well_id         LONG     NOT NULL CONSTRAINT pk_well PRIMARY KEY,
    well_name       TEXT(30) NOT NULL CONSTRAINT uq_well_name UNIQUE,
    field_id        LONG     NOT NULL CONSTRAINT fk_well_field REFERENCES field (field_id),
    facility_id     LONG     NOT NULL CONSTRAINT fk_well_facility REFERENCES facility (facility_id),
    well_type       TEXT(20) NOT NULL,
    fluid_type      TEXT(10) NOT NULL,
    h2s_flag        BIT      NOT NULL,
    completion_date DATETIME NOT NULL,
    well_status     TEXT(10) NOT NULL
);

CREATE TABLE annulus (
    annulus_id      LONG     NOT NULL CONSTRAINT pk_annulus PRIMARY KEY,
    well_id         LONG     NOT NULL CONSTRAINT fk_annulus_well REFERENCES well (well_id),
    annulus_name    TEXT(1)  NOT NULL,
    inner_casing_id LONG     NOT NULL,
    outer_casing_id LONG     NOT NULL,
    mawop_psi       DOUBLE,
    mawop_basis     TEXT(60)
);

CREATE TABLE barrier_element (
    element_id          LONG     NOT NULL CONSTRAINT pk_element PRIMARY KEY,
    well_id             LONG     NOT NULL CONSTRAINT fk_element_well REFERENCES well (well_id),
    element_type        TEXT(10) NOT NULL CONSTRAINT fk_element_type REFERENCES element_type (element_type),
    envelope            TEXT(10) NOT NULL,
    annulus_id          LONG     CONSTRAINT fk_element_annulus REFERENCES annulus (annulus_id),
    manufacturer        TEXT(60) NOT NULL,
    install_date        DATETIME NOT NULL,
    removed_date        DATETIME,
    replaces_element_id LONG
);

CREATE TABLE integrity_test (
    test_id      LONG     NOT NULL CONSTRAINT pk_itest PRIMARY KEY,
    element_id   LONG     NOT NULL CONSTRAINT fk_itest_element REFERENCES barrier_element (element_id),
    test_date    DATETIME NOT NULL,
    due_date     DATETIME NOT NULL,
    is_scheduled BIT      NOT NULL,
    leak_rate    DOUBLE   NOT NULL,
    leak_unit    TEXT(8)  NOT NULL,
    result       TEXT(4)  NOT NULL
);

CREATE TABLE annulus_bleed_event (
    bleed_id        LONG     NOT NULL CONSTRAINT pk_bleed PRIMARY KEY,
    annulus_id      LONG     NOT NULL CONSTRAINT fk_bleed_annulus REFERENCES annulus (annulus_id),
    bleed_date      DATETIME NOT NULL,
    start_psi       DOUBLE   NOT NULL,
    end_psi         DOUBLE   NOT NULL,
    bleed_hours     DOUBLE   NOT NULL,
    returns_type    TEXT(15) NOT NULL,
    is_diagnostic   BIT      NOT NULL,
    buildup_24h_psi DOUBLE,
    diagnosis       TEXT(12)
);

CREATE TABLE anomaly (
    anomaly_id    LONG     NOT NULL CONSTRAINT pk_anomaly PRIMARY KEY,
    well_id       LONG     NOT NULL CONSTRAINT fk_anomaly_well REFERENCES well (well_id),
    element_id    LONG     CONSTRAINT fk_anomaly_element REFERENCES barrier_element (element_id),
    annulus_id    LONG     CONSTRAINT fk_anomaly_annulus REFERENCES annulus (annulus_id),
    anomaly_type  TEXT(30) NOT NULL,
    envelope      TEXT(10),
    severity      TEXT(6)  NOT NULL,
    detected_date DATETIME NOT NULL,
    closed_date   DATETIME,
    status        TEXT(6)  NOT NULL
);

-- Domain rules (ANSI-92 mode through ADO)
ALTER TABLE integrity_test ADD CONSTRAINT ck_itest_result CHECK (result IN ('PASS','FAIL'));
ALTER TABLE integrity_test ADD CONSTRAINT ck_itest_leak CHECK (leak_rate >= 0);
ALTER TABLE anomaly ADD CONSTRAINT ck_anomaly_sev CHECK (severity IN ('LOW','MEDIUM','HIGH'));
ALTER TABLE anomaly ADD CONSTRAINT ck_anomaly_status CHECK (status IN ('OPEN','CLOSED'));
ALTER TABLE anomaly ADD CONSTRAINT ck_anomaly_dates CHECK (closed_date IS NULL OR closed_date >= detected_date);
ALTER TABLE annulus_bleed_event ADD CONSTRAINT ck_bleed_diag CHECK (diagnosis IN ('THERMAL','SCP','INCONCLUSIVE'));

CREATE INDEX ix_itest_element_date ON integrity_test (element_id, test_date);
CREATE INDEX ix_anomaly_well ON anomaly (well_id, status);
CREATE INDEX ix_bleed_annulus_date ON annulus_bleed_event (annulus_id, bleed_date);
