"""Deploy the WIMS schema to SQL Server, load the SQLite build and check parity.

Usage (SQL Server 2022 in a container):
    docker run -d --name wims-mssql -e ACCEPT_EULA=Y -e MSSQL_SA_PASSWORD=<strong password> \
        -p 1433:1433 mcr.microsoft.com/mssql/server:2022-latest
    export WIMS_MSSQL_PASSWORD=<strong password>
    python -m wims all                      # builds data/wims.sqlite
    python scripts/sqlserver_integration.py # writes reports/sqlserver_parity.md

Exit code 1 if any parity check fails.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wims.config import DB_PATH, REPORTS_DIR, load_config  # noqa: E402
from wims.database import month_ends  # noqa: E402
from wims.sqlserver import deploy, load_from_sqlite, parity_report, wait_until_ready  # noqa: E402


def main() -> int:
    cfg = load_config()
    t0 = time.time()
    version = wait_until_ready()
    print("server:", version.splitlines()[0])
    print("deploy:", deploy())
    counts = load_from_sqlite(DB_PATH)
    print("loaded rows:", json.dumps(counts))
    rep = parity_report(DB_PATH, cfg, month_ends(cfg))
    rep["rows_loaded"] = counts
    rep["seconds"] = round(time.time() - t0, 1)
    ok = (rep["mawop_mismatch"] == 0 and rep["status_mismatch"] == 0 and rep["dq_mismatch"] == 0
          and rep["audit_trigger_rows"] >= 1 and rep["fk_enforced"])
    rep["all_checks_passed"] = ok
    (REPORTS_DIR / "sqlserver_parity.json").write_text(json.dumps(rep, indent=2))
    lines = [
        "# SQL Server parity check",
        "",
        f"Server: {rep['server_version']}  ",
        f"Checked: {rep['checked_at']} ({rep['seconds']} s, {sum(counts.values()):,} rows loaded from SQLite)",
        "",
        "| Check | Result |",
        "|---|---|",
        f"| MAWOP from `usp_CalculateMAWOP` vs Python rule engine ({rep['mawop_annuli']} annuli) | "
        f"{rep['mawop_mismatch']} mismatches |",
        f"| Category and rule code from `usp_RefreshWellIntegrityStatus` vs Python, every month end "
        f"({rep['status_rows_compared']:,} well-months) | {rep['status_mismatch']} mismatches |",
        f"| Reading-level DQ rules in T-SQL (`usp_RunDataQualityChecks`) vs Python engine | {rep['dq_mismatch']} mismatches |",
        f"| Audit trigger writes a change-log row when a test result is corrected | "
        f"{'yes' if rep['audit_trigger_rows'] >= 1 else 'no'} |",
        f"| Foreign key refuses a reading for an unknown annulus | {'yes' if rep['fk_enforced'] else 'no'} |",
        "",
        "DQ rule counts (Python on SQLite / T-SQL on SQL Server): "
        + ", ".join(f"{k} {v['python_sqlite']}/{v['tsql']}" for k, v in rep["dq_counts"].items()),
        "",
        f"**All checks passed: {'yes' if ok else 'NO'}**",
    ]
    (REPORTS_DIR / "sqlserver_parity.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
