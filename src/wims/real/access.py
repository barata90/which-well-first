"""Build a Microsoft Access file from the public-records database and check its answers.

The file is written with Jackcess and queried with UCanAccess (both open source, Java), so this runs without Windows.

    python -m wims.real.access      (needs a JDK 17 or newer; the libraries come from Maven Central on first use)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
from pathlib import Path

import pandas as pd

from ..config import REPORTS_DIR, ROOT, SQL_DIR

TOOL = ROOT / "tools" / "access"
LIB = TOOL / "lib"
WORK = ROOT / "data" / "public" / "access_work"
OUT = ROOT / "data" / "public" / "WellRecords.accdb"
QUERIES = SQL_DIR / "public" / "msaccess" / "queries.sql"
MAVEN = [  # the second address is Google's mirror, for when the first one is busy; the checksum decides either way
    "https://repo1.maven.org/maven2/",
    "https://maven-central.storage-download.googleapis.com/maven2/",
]
JARS = {  # path on Maven Central -> SHA-256 of the file this was tested with
    "io/github/spannm/jackcess/5.1.2/jackcess-5.1.2.jar": "526ddd5e656ae89b1e35075f994ac35e134fd3e4f6faad7322b415a6a3ff1d73",
    "io/github/spannm/ucanaccess/5.1.2/ucanaccess-5.1.2.jar": "d0ffe721b44fbecd3e72323e637cd88a32f1f1f49828a9a2aa0ceaf76262105d",
    "org/hsqldb/hsqldb/2.7.4/hsqldb-2.7.4.jar": "5fab2bb4384ac06b762638c8fa2740c944b8d080e4796c0c6c2af8b90dd4e5ad",
}
# fmt: off
TABLES = ["report_param", "source_file", "well", "steel", "steel_alias", "casing_string", "annulus", "daily_reading", "shut_in_test",
          "resolution", "integrity_case", "priority_rule", "dq_rule", "dq_finding"]
# fmt: on
SKIP = {"casing_section"}  # the weekly raw sections stay in SQL Server and SQLite
MEMO = {"terms", "page_url"}  # longer than an Access short text may be


def _access_type(name: str, sqlite_type: str, longest: int) -> str:
    if sqlite_type == "INTEGER":
        return "BOOL" if name.startswith("topped") else "LONG"
    if sqlite_type == "REAL":
        return "DOUBLE"
    if re.search(r"(_on|_date)$", name):
        return "DATE"
    return "MEMO" if name in MEMO else f"TEXT{min(255, max(20, int(longest * 1.5)))}"


def _describe(con: sqlite3.Connection, table: str) -> list[str]:
    """The table in the small language that tools/access/BuildAccess.java reads."""
    lines, info = [f"TABLE {table}"], con.execute(f"PRAGMA table_info({table})").fetchall()
    for _, name, kind, required, _, key in info:
        longest = con.execute(f"SELECT MAX(LENGTH({name})) FROM {table}").fetchone()[0] or 1
        lines.append(f"COL {name} {_access_type(name, kind, longest)}" + (" required" if required or key else ""))
    lines.append("PK " + " ".join(c[1] for c in sorted((c for c in info if c[5]), key=lambda c: c[5])))
    for _, index, unique, origin, _ in con.execute(f"PRAGMA index_list({table})").fetchall():
        if origin != "pk":
            columns = " ".join(c[2] for c in con.execute(f"PRAGMA index_info({index})").fetchall())
            lines.append(("UNIQUE " if unique else "INDEX ") + columns)
    links = con.execute(f"PRAGMA foreign_key_list({table})").fetchall()
    return lines + [f"FK {fk[3]} {fk[2]} {fk[4]}" for fk in links if fk[2] not in SKIP]


def _write_rows(con: sqlite3.Connection, table: str, path: Path) -> None:
    def text(v) -> str:
        return "\\N" if v is None else str(v).replace("\t", " ").replace("\n", " ")

    with open(path, "w", encoding="utf-8") as f:
        for row in con.execute(f"SELECT * FROM {table}"):
            f.write("\t".join(map(text, row)) + "\n")


def _java() -> str:
    """Fetch and check the libraries, compile the small Java program and return the class path."""
    LIB.mkdir(parents=True, exist_ok=True)
    paths = []
    for source, sha256 in JARS.items():
        jar = LIB / Path(source).name
        for address in MAVEN:
            if not jar.exists():
                subprocess.run(["curl", "-fsSL", "--retry", "2", "--retry-delay", "5", "-o", str(jar), address + source], check=False)
        if not jar.exists():
            raise RuntimeError(f"{jar.name} could not be downloaded; put it into {LIB} by hand")
        if hashlib.sha256(jar.read_bytes()).hexdigest() != sha256:
            raise RuntimeError(f"{jar.name} is not the file this was tested with")
        paths.append(str(jar))
    class_path = os.pathsep.join([*paths, str(WORK)])
    compile_it = ["javac", "-proc:none", "-cp", class_path, "-d", str(WORK), str(TOOL / "BuildAccess.java")]
    subprocess.run(compile_it, check=True, capture_output=True)
    return class_path


def _run(class_path: str, *args) -> dict[str, str]:
    r = subprocess.run(["java", "-Xmx3g", "-cp", class_path, "BuildAccess", *map(str, args)], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError("\n".join(x for x in r.stderr.splitlines() if not x.startswith("Picked up"))[-1500:])
    return dict(line.split("\t") for line in r.stdout.strip().splitlines() if "\t" in line)


def _compare(want: pd.DataFrame, answer: Path, column: int) -> dict:
    """``want`` holds an id and a value; the answer file of Access has the id first and the value in ``column``."""
    got = pd.read_csv(answer, sep="\t", header=None).sort_values(0)
    if got[0].tolist() != want.iloc[:, 0].tolist():
        return {"compared": len(want), "different": -1}
    off = abs(got[column].to_numpy(float) - want.iloc[:, 1].to_numpy(float)) > 1e-6
    return {"compared": len(want), "different": int(off.sum())}


def main() -> dict:
    from .export import site_db

    WORK.mkdir(parents=True, exist_ok=True)
    class_path = _java()
    with sqlite3.connect(site_db()) as con:
        (WORK / "spec.txt").write_text("\n".join(line for t in TABLES for line in _describe(con, t)) + "\n")
        for t in TABLES:
            _write_rows(con, t, WORK / f"{t}.tsv")
        built = _run(class_path, "build", WORK / "spec.txt", WORK, OUT)
        asked = _run(class_path, "query", OUT, QUERIES, WORK / "answers")
        limits = "SELECT annulus_id, limit_psi FROM v_annulus_limit WHERE limit_psi IS NOT NULL ORDER BY annulus_id"
        waiting = "SELECT case_id, days_open FROM v_open_case WHERE severity = 'SERIOUS' ORDER BY case_id"
        result = {
            "file": OUT.name,
            "size_mb": round(OUT.stat().st_size / 1e6, 1),
            "relationships": int(built.pop("relationships")),
            "rows": {k: int(v) for k, v in built.items()},
            "limits": _compare(pd.read_sql_query(limits, con), WORK / "answers" / "qryAnnulusLimit.tsv", 4),
            "open_serious": _compare(pd.read_sql_query(waiting, con), WORK / "answers" / "qryOpenSerious.tsv", 8),
            "orphan_case_refused": asked["orphan case refused"] == "true",
        }
    target = REPORTS_DIR / "public" / "msaccess.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(result, indent=1))
    return result


if __name__ == "__main__":
    answer = main()
    print(json.dumps(answer, indent=1))
    if answer["limits"]["different"] or answer["open_serious"]["different"] or not answer["orphan_case_refused"]:
        raise SystemExit("the Access file does not agree")
