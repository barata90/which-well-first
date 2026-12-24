"""Generate the data dictionaries and diagrams from the SQLite schemas.

    docs/public_database.md                  the 15 tables for the real records
    docs/data_dictionary.md, docs/erd.md     the 20 tables of the simulated field

Columns and keys come from the live schema, so the text cannot drift from it. Only the one-line descriptions are written here.
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from wims.config import DOCS_DIR, SQL_DIR  # noqa: E402

TABLES = {
    "field": ("Reference", "Oil or gas field; onshore or offshore."),
    "facility": ("Reference", "Platform or well pad; manned flag and routine visit day drive test and bleed logistics."),
    "element_type": ("Reference", "Barrier element types with default envelope and failure severity (from the rule book)."),
    "test_requirement": ("Reference", "Test interval and leak acceptance per element type and location type."),
    "well": ("Master", "Well header: type, fluid, sour service, completion date, status."),
    "casing_string": ("Master", "Tubing and casing strings with burst (MIYP) and collapse ratings."),
    "annulus": ("Master", "Annuli A/B/C between two strings; MAWOP and its governing limit."),
    "barrier_element": ("Master", "Equipment register of barrier elements; replacements keep the chain."),
    "data_load_batch": ("Governance", "One row per source file load with a received = loaded + rejected balance."),
    "well_daily_condition": ("Transaction", "Daily flowing flag, wellhead temperature and tubing head pressure."),
    "annulus_pressure_reading": ("Transaction", "Annulus pressure readings as received (SCADA daily or manual weekly)."),
    "annulus_bleed_event": ("Transaction", "Bleed log; diagnostic bleed-down/build-up tests carry the 24-h build-up and diagnosis."),
    "integrity_test": ("Transaction", "Barrier element tests: due date, leak rate, PASS/FAIL."),
    "anomaly": ("Transaction", "Integrity anomalies (element failure, SCP, above MAWOP, leak-rate watch item)."),
    "work_order": ("Transaction", "Maintenance work orders raised against anomalies (from the CMMS)."),
    "well_integrity_status": ("Derived", "Category and deciding rule per well and month end (rule engine output)."),
    "dq_rule": ("Governance", "Data-quality rule catalogue with dimension, severity, owner and exclusion flag."),
    "dq_exception": ("Governance", "Exception register: one row per record that fails a rule."),
    "audit_log": ("Governance", "Change log written by triggers on test results and anomaly status."),
    "report_param": ("Helper", "As-of date and thresholds read by every view (reproducible history)."),
}


PUBLIC = {
    "report_param": "One row: the date every age is counted to, the deadline, and how age turns into points.",
    "source_file": "One row per file: publisher, terms, checksum, and the balance of its rows.",
    "well": "One row per well of each register, offshore and onshore.",
    "steel": "The steels that exist, with their yield strength.",
    "steel_alias": "Every spelling found, the steel it stands for and the rule that decided it.",
    "casing_section": "Pipe as reported, repeats removed.",
    "casing_string": "One row per string that reaches the wellhead, with burst and collapse of its weakest section.",
    "annulus": "The gap between two strings. Its limit is computed by a view and never typed in.",
    "daily_reading": "Pressure in the gap and in the tubing, temperature and hours on, one row per well and day.",
    "shut_in_test": "The leak tests hidden in the daily readings, with their verdict.",
    "resolution": "What a resolution code means, and whether it is a repair.",
    "integrity_case": "One row per vent flow, gas migration or casing failure.",
    "priority_rule": "The points of the ranking. A change is a row, not a release.",
    "dq_rule": "The questions for the data, with treatment and owner.",
    "dq_finding": "Every record that a question found, with its line in the source file.",
}
VIEWS = {
    "v_annulus_limit": "The limit of every gap and the pipe that sets it.",
    "v_open_case": "Cases without a resolution, and how long they have waited.",
    "v_priority": "Open serious cases with their points, one column per reason.",
    "v_missing_pipe_data": "What stops a limit from being worked out: the call list.",
    "v_fault_by_owner": "Findings of the data questions per owner: the weekly page of the focal point.",
}


def public_database() -> None:
    con = sqlite3.connect(":memory:")
    schema = (SQL_DIR / "public" / "sqlite" / "schema.sql").read_text(encoding="utf-8")
    con.executescript(schema)
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
    assert names == list(PUBLIC), "describe every table of the schema, in its order"
    links = [(t, fk) for t in names for fk in con.execute(f"PRAGMA foreign_key_list({t})").fetchall()]
    out = [
        "# The database, table by table", "",
        "Written by `scripts/make_docs.py` from `sql/public/sqlite/schema.sql`. SQL Server has the same tables in the "
        "schema `pub`, plus a log of every change of points. The Access file has all of them except the raw pipe sections.", "",
        "```mermaid", "erDiagram", *sorted({f'    {fk[2]} ||--o{{ {t} : "{fk[3]}"' for t, fk in links}), "```", "",
        "| Table | What one row is |", "|---|---|", *(f"| [{t}](#{t}) | {d} |" for t, d in PUBLIC.items()), "",
        "| View | What it answers |", "|---|---|", *(f"| {v} | {d} |" for v, d in VIEWS.items()), "",
    ]
    for t in names:
        fks = {fk[3]: f"{fk[2]}.{fk[4]}" for x, fk in links if x == t}
        block = schema.split(f"CREATE TABLE {t} (", 1)[1].split("\n);", 1)[0]
        notes = dict(re.findall(r"^    (\w+) .*?-- (.+)$", block, flags=re.M))
        out += [f"## {t}", "", PUBLIC[t], "", "| Column | Type | May be empty | Key | Note |", "|---|---|---|---|---|"]
        for _, name, kind, required, _, key in con.execute(f"PRAGMA table_info({t})"):
            role = "PK" if key else ""
            if name in fks:
                role = (role + " " if role else "") + f"FK to {fks[name]}"
            out.append(f"| {name} | {kind} | {'no' if required or key else 'yes'} | {role} | {notes.get(name, '')} |")
        out.append("")
    (DOCS_DIR / "public_database.md").write_text("\n".join(out), encoding="utf-8")
    print("wrote", DOCS_DIR / "public_database.md")


def main() -> None:
    public_database()
    con = sqlite3.connect(":memory:")
    con.executescript((SQL_DIR / "sqlite" / "schema.sql").read_text())
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY rowid")]
    lines = ["# Data dictionary", "",
             "Generated by `scripts/make_docs.py` from `sql/sqlite/schema.sql` (the SQL Server and MS Access "
             "scripts use the same table and column names).", ""]
    erd = ["# Entity relationship diagram", "", "```mermaid", "erDiagram"]
    rels = []
    for t in names:
        layer, desc = TABLES.get(t, ("", ""))
        cols = con.execute(f"PRAGMA table_info({t})").fetchall()
        fks = {r[3]: f"{r[2]}.{r[4]}" for r in con.execute(f"PRAGMA foreign_key_list({t})").fetchall()}
        lines += [f"## {t}", "", f"*{layer}.* {desc}", "", "| Column | Type | Null | Key |", "|---|---|---|---|"]
        erd.append(f"    {t} {{")
        for _cid, name, typ, notnull, _default, pk in cols:
            key = "PK" if pk else (f"FK -> {fks[name]}" if name in fks else "")
            lines.append(f"| {name} | {typ} | {'no' if notnull or pk else 'yes'} | {key} |")
            tag = " PK" if pk else (" FK" if name in fks else "")
            erd.append(f"        {typ.split('(')[0].lower() or 'text'} {name}{tag}")
        erd.append("    }")
        for col, target in fks.items():
            parent = target.split(".")[0]
            if parent != t:
                rels.append(f'    {parent} ||--o{{ {t} : "{col}"')
        lines.append("")
    erd += sorted(set(rels)) + ["```", ""]
    (DOCS_DIR / "data_dictionary.md").write_text("\n".join(lines))
    (DOCS_DIR / "erd.md").write_text("\n".join(erd))
    print("wrote", DOCS_DIR / "data_dictionary.md", DOCS_DIR / "erd.md")


if __name__ == "__main__":
    main()
