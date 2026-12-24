"""Optional integration test against a real SQL Server (set WIMS_MSSQL_PASSWORD to run)."""
from __future__ import annotations

import os

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("WIMS_MSSQL_PASSWORD"), reason="no SQL Server configured")


def test_sqlserver_parity(built, cfg):
    from wims.database import month_ends
    from wims.sqlserver import deploy, load_from_sqlite, parity_report, wait_until_ready

    wait_until_ready()
    deploy("WIMS_TEST")
    load_from_sqlite(built["root"] / "wims.sqlite", "WIMS_TEST")
    rep = parity_report(built["root"] / "wims.sqlite", cfg, month_ends(cfg)[::6], "WIMS_TEST")
    assert rep["mawop_mismatch"] == 0
    assert rep["status_mismatch"] == 0
    assert rep["dq_mismatch"] == 0
    assert rep["audit_trigger_rows"] >= 1 and rep["fk_enforced"]
