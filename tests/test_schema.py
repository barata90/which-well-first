"""Relational integrity of the SQLite schema and consistency of the three dialects."""
from __future__ import annotations

import re
import sqlite3

import pytest

from wims.config import SQL_DIR

SCHEMA = (SQL_DIR / "sqlite" / "schema.sql").read_text()


@pytest.fixture()
def con():
    c = sqlite3.connect(":memory:")
    c.execute("PRAGMA foreign_keys = ON")
    c.executescript(SCHEMA)
    c.executescript("""
        INSERT INTO field VALUES (1, 'F1', 'Field 1', 'OFFSHORE');
        INSERT INTO facility VALUES (1, 1, 'P1', 'PLATFORM', 1, 0);
        INSERT INTO element_type VALUES ('SCSSV', 'SSSV', 'PRIMARY', 'HIGH');
        INSERT INTO well VALUES (1, 'W-001', 1, 1, 'PRODUCER', 'GAS', 0, '2010-01-01', 'ACTIVE');
        INSERT INTO barrier_element VALUES (1, 1, 'SCSSV', 'PRIMARY', NULL, 'Vendor A', '2015-01-01', NULL, NULL);
        INSERT INTO integrity_test VALUES (1, 1, '2024-01-10', '2024-01-10', 1, 2.0, 'SCF_MIN', 'PASS');
    """)
    yield c
    c.close()


def test_foreign_key_is_enforced(con):
    with pytest.raises(sqlite3.IntegrityError):
        con.execute("INSERT INTO well VALUES (2, 'W-002', 9, 1, 'PRODUCER', 'GAS', 0, '2010-01-01', 'ACTIVE')")


@pytest.mark.parametrize("sql", [
    "INSERT INTO well VALUES (3, 'W-003', 1, 1, 'OBSERVER', 'GAS', 0, '2010-01-01', 'ACTIVE')",        # bad well type
    "INSERT INTO integrity_test VALUES (2, 1, '2024-02-01', '2024-02-01', 1, -1, 'SCF_MIN', 'PASS')",  # negative leak
    "INSERT INTO anomaly VALUES (1, 1, 1, NULL, 'BARRIER_ELEMENT_FAILURE', 'PRIMARY', 'HIGH', "
    "'2024-02-01', NULL, 'CLOSED')",                                                                   # closed w/o date
    "INSERT INTO anomaly VALUES (2, 1, NULL, NULL, 'LEAK_RATE_TREND', NULL, 'LOW', '2024-02-01', NULL, 'OPEN')",  # no target
    "INSERT INTO data_load_batch(source_system, source_file, rows_received, rows_loaded, rows_rejected) "
    "VALUES ('WIMS_ENTRY', 'x.csv', 10, 7, 2)",                                                        # does not balance
])
def test_check_constraints(con, sql):
    with pytest.raises(sqlite3.IntegrityError):
        con.execute(sql)


def test_audit_trigger_records_a_corrected_result(con):
    con.execute("UPDATE integrity_test SET result = 'FAIL', leak_rate = 30 WHERE test_id = 1")
    row = con.execute("SELECT table_name, record_key, action, detail FROM audit_log").fetchone()
    assert row[:3] == ("integrity_test", "1", "UPDATE")
    assert "PASS->FAIL" in row[3]


def _tables(sql: str, qualified: bool = False) -> set[str]:
    pat = r"CREATE TABLE\s+(?:\w+\.)?(\w+)" if qualified else r"CREATE TABLE\s+(\w+)"
    return set(re.findall(pat, sql, flags=re.IGNORECASE))


def test_sqlserver_schema_has_every_sqlite_table():
    lite = _tables(SCHEMA) - {"report_param", "audit_log"}           # SQLite-only helpers
    ms = _tables((SQL_DIR / "sqlserver" / "01_schema.sql").read_text(), qualified=True)
    assert lite <= ms | {"audit_log"}, lite - ms


def test_access_front_end_tables_exist_in_sqlite_schema():
    acc = _tables((SQL_DIR / "msaccess" / "01_schema_jet.sql").read_text())
    assert acc <= _tables(SCHEMA), acc - _tables(SCHEMA)
