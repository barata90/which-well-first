# SQL Server parity check

Server: Microsoft SQL Server 2022 (RTM-CU28-GDR) (KB5133578) - 16.0.4335.5 (X64)   
Checked: 2026-12-18 20:02 UTC (65.5 s, 351,356 rows loaded from SQLite)

| Check | Result |
|---|---|
| MAWOP from `usp_CalculateMAWOP` vs Python rule engine (420 annuli) | 0 mismatches |
| Category and rule code from `usp_RefreshWellIntegrityStatus` vs Python, every month end (3,840 well-months) | 0 mismatches |
| Reading-level DQ rules in T-SQL (`usp_RunDataQualityChecks`) vs Python engine | 0 mismatches |
| Audit trigger writes a change-log row when a test result is corrected | yes |
| Foreign key refuses a reading for an unknown annulus | yes |

DQ rule counts (Python on SQLite / T-SQL on SQL Server): DQ01 857/857, DQ02 107/107, DQ05 115/115, DQ06 3/3, DQ07 104/104

**All checks passed: yes**
