"""Write what the reports and the site need: reports/public/*.csv, kpis.json, and the data and download files of the site.

Every number on the site comes from kpis.json, and kpis.json comes from the database. Nothing is typed in by hand.
"""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
import zipfile
from pathlib import Path

import pandas as pd
import yaml

from ..config import REPORTS_DIR, ROOT, SQL_DIR
from . import register
from .build import DB, build
from .grades import read_grade
from .limits import SURFACE_TOP_FT, rate_section

SITE = ROOT / "site"
OUT = REPORTS_DIR / "public"
AREAS = yaml.safe_load((ROOT / "config" / "us_offshore_areas.yaml").read_text(encoding="utf-8"))
FLAT_ALARM = 1000  # psi, the "one alarm for every well" example
TUBING_ROSE_PSI = 300  # a shut-in where the tubing rose this much also tests the tubing
SAMPLE_WELL = "15/9-F-15 D"
# wells that open the home page: a spread of sizes, steels and weak spots
FEATURED = ["1770640826", "4270941120", "1771241184", "1771141184", "1770940153", "4271140559", "1770240280", "1771541133"]
STRING_FIELDS = ["od_in", "shoe_ft", "wall_in", "burst_psi", "collapse_psi", "problem", "weight", "steel_text", "steel"]


def run(refresh: bool = False, engines: bool = False) -> dict:
    build(refresh=refresh).close()
    if engines:
        from . import access, sqlserver

        access.main()
        sqlserver.main()
    with sqlite3.connect(DB) as con:
        return export(con)


def export(con: sqlite3.Connection) -> dict:
    for folder in (OUT, SITE / "data", SITE / "files"):
        folder.mkdir(parents=True, exist_ok=True)
    kpis = figures(con)
    (OUT / "kpis.json").write_text(json.dumps(kpis, indent=1, default=str, allow_nan=False))
    write_tables(con)
    write_site_data(con, kpis["register"])
    write_downloads()
    return kpis


def site_db() -> Path:
    """The database that ships with the site, unpacked. Lets tests run without downloading anything."""
    target = DB if DB.exists() else DB.with_name("from_site.sqlite")
    if not target.exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(gzip.decompress((SITE / "data" / "wells.sqlite.gz").read_bytes()))
    return target


# ---- queries used more than once ----------------------------------------------------------------------------------------
def _limits(con) -> pd.DataFrame:
    return pd.read_sql_query("SELECT * FROM v_annulus_limit", con)


def _spellings(con) -> pd.DataFrame:
    return pd.read_sql_query("SELECT steel_text, steel_code FROM steel_alias WHERE steel_code IS NOT NULL", con)


def _tests(con) -> pd.DataFrame:
    sql = "SELECT t.*, w.well_ref FROM shut_in_test t JOIN well w USING (well_id) ORDER BY t.well_id, t.start_date"
    return pd.read_sql_query(sql, con)


def _questions(con) -> pd.DataFrame:
    sql = """SELECT r.rule_id, r.question, r.treatment, r.owner, COUNT(f.finding_id) AS found
             FROM dq_rule r LEFT JOIN dq_finding f USING (rule_id) GROUP BY r.rule_id ORDER BY r.rule_id"""
    return pd.read_sql_query(sql, con)


def _ranked_cases(con) -> pd.DataFrame:
    sql = """SELECT p.*, c.depth_m AS source_depth_m FROM v_priority p JOIN integrity_case c USING (case_id)
             ORDER BY p.points DESC, p.days_open DESC"""
    return pd.read_sql_query(sql, con)


def _strings(con) -> pd.DataFrame:
    """One row per string of every shallow offshore well, with the weakest of its pipes, which decides the rating."""
    strings = pd.read_sql_query(
        "SELECT s.*, w.well_ref, w.area FROM casing_string s JOIN well w USING (well_id) ORDER BY s.well_id, s.string_no", con
    )
    pipe = pd.read_sql_query(
        f"""SELECT s.well_id, s.od_in, s.weight_ppf, s.steel_text FROM casing_section s JOIN well w USING (well_id)
            WHERE w.is_shallow = 1 AND s.top_ft <= {SURFACE_TOP_FT} AND s.string_type <> 'LINER' AND s.od_in > 0""",
        con,
    )
    pipe["burst"] = [rate_section(*p)[1] for p in pipe[["od_in", "weight_ppf", "steel_text"]].itertuples(index=False)]
    pipe["rank"] = pipe.burst.fillna(1e12)
    key = ["well_id", "od_in"]
    weakest = pipe.sort_values("rank").drop_duplicates(key).set_index(key).reindex(pd.MultiIndex.from_frame(strings[key]))
    strings["weight_ppf"], strings["steel_text"] = weakest.weight_ppf.to_numpy(), weakest.steel_text.to_numpy()
    strings["steel_code"] = [read_grade(t).code if isinstance(t, str) else None for t in strings.steel_text]
    return strings


# ---- the numbers --------------------------------------------------------------------------------------------------------
def figures(con: sqlite3.Connection) -> dict:
    files, questions, reg = pd.read_sql_query("SELECT * FROM source_file", con), _questions(con), register.summary(con)
    found = {k: OUT / f"{k}.json" for k in ("sqlserver", "msaccess", "shutin_validation")}
    return {
        **oddities(con),
        "as_of": reg["as_of"],
        "wells_total": _one(con, "SELECT COUNT(*) FROM well"),
        "rows_received": int(files.rows_received.sum()),
        "limits": limit_figures(con) | {"file_rows": int(files.set_index("code").rows_received["bsee_casing"])},
        "shutin": shut_in_figures(con),
        "register": reg,
        "data_quality": {
            "questions": len(questions),
            "findings": int(questions.found.sum()),
            "rules": questions.to_dict("records"),
        },
        "engines": {k: json.loads(p.read_text()) for k, p in found.items() if p.exists()},
        "files": files.drop(columns="source_id").to_dict("records"),
    }


def _one(con: sqlite3.Connection, sql: str):
    return con.execute(sql).fetchone()[0]


def limit_figures(con: sqlite3.Connection) -> dict:
    limits, per_steel = _limits(con), _spellings(con).steel_code.value_counts()
    known = limits[limits.limit_psi.notna()]
    b = known[known.name == "B"]
    wells_with_gap = limits.well_id.nunique()
    complete = int(limits.groupby("well_id").limit_psi.apply(lambda v: v.notna().all()).sum())
    return {
        "sections": _one(con, "SELECT COUNT(*) FROM casing_section"),
        "offshore_wells": _one(con, "SELECT COUNT(*) FROM well WHERE register = 'BSEE'"),
        "shallow_wells": _one(con, "SELECT COUNT(*) FROM well WHERE is_shallow = 1"),
        "wells_with_gap": wells_with_gap,
        "wells_with_limit": known.well_id.nunique(),
        "wells_complete": complete,
        "share_complete": complete / wells_with_gap,
        "annuli": len(limits),
        "annuli_with_limit": len(known),
        "b_count": len(b),
        "b_median": float(b.limit_psi.median()),
        "b_p05": float(b.limit_psi.quantile(0.05)),
        "b_p95": float(b.limit_psi.quantile(0.95)),
        "b_governed": b.governed_by.value_counts(normalize=True).round(4).to_dict(),
        "flat_alarm": FLAT_ALARM,
        "b_below_flat": int((b.limit_psi < FLAT_ALARM).sum()),
        "b_over_twice_flat": int((b.limit_psi > 2 * FLAT_ALARM).sum()),
        "steel_spellings": _one(con, "SELECT COUNT(*) FROM steel_alias"),
        "steels": _one(con, "SELECT COUNT(*) FROM steel"),
        "top_steel": per_steel.index[0],
        "top_steel_spellings": int(per_steel.iloc[0]),
        "sections_unreadable": _one(con, "SELECT COUNT(*) FROM dq_finding WHERE rule_id = 'P02'"),
        "sections_missing": _one(con, "SELECT COUNT(*) FROM dq_finding WHERE rule_id = 'P01'"),
    }


def shut_in_figures(con: sqlite3.Connection) -> dict:
    tests = _tests(con)
    rose = tests[(tests.tubing_high_psi - tests.tubing_before_psi) >= TUBING_ROSE_PSI]
    return {
        "tests": len(tests),
        "wells": tests.well_ref.nunique(),
        "verdicts": tests.verdict.value_counts().to_dict(),
        "median_lost": float(tests.lost_share.median()),
        "tubing_up": len(rose),
        "tubing_followed": int((rose.annulus_low_psi >= rose.annulus_before_psi).sum()),
        "readings": _one(con, "SELECT COUNT(*) FROM daily_reading"),
    }


def oddities(con: sqlite3.Connection) -> dict:
    """The day with the most closings, and the gauge that read zero for longest."""
    day, cases = con.execute(
        """SELECT closed_on, COUNT(*) AS n FROM integrity_case WHERE closed_on IS NOT NULL
           GROUP BY source_id, closed_on ORDER BY n DESC LIMIT 1"""
    ).fetchone()
    well, detail = con.execute(
        """SELECT w.well_ref, f.detail FROM dq_finding f JOIN well w USING (well_id)
           WHERE f.rule_id = 'P11' ORDER BY CAST(f.detail AS INTEGER) DESC LIMIT 1"""
    ).fetchone()
    gauge = {"well": well.replace("15/9-", ""), "days": int(detail.split()[0]), "detail": detail}
    return {"bulk_day": {"date": day, "cases": cases}, "dead_gauge": gauge}


# ---- tables for people --------------------------------------------------------------------------------------------------
def write_tables(con: sqlite3.Connection) -> None:
    files = SITE / "files"
    _limits(con).drop(columns="well_id").round(1).to_csv(OUT / "annulus_limits.csv", index=False)
    _tests(con).drop(columns=["test_id", "well_id"]).round(3).to_csv(OUT / "shut_in_tests.csv", index=False)
    _ranked_cases(con).drop(columns=["case_id", "well_id", "severity"]).to_csv(OUT / "open_serious_cases.csv", index=False)
    _questions(con).to_csv(OUT / "data_quality.csv", index=False)
    shutil.copy(OUT / "annulus_limits.csv", files / "annulus-limits.csv")
    shutil.copy(OUT / "open_serious_cases.csv", files / "open-serious-cases.csv")
    pd.read_sql_query("SELECT * FROM v_missing_pipe_data ORDER BY area, well_ref, string_no", con).to_csv(
        files / "call-list-missing-pipe-data.csv", index=False
    )
    pd.read_sql_query(
        """SELECT d.reading_date AS date, d.annulus_psi AS gap_psi, d.tubing_psi, d.temp_c, d.hours_on
           FROM daily_reading d JOIN well w USING (well_id) WHERE w.well_ref = ? ORDER BY 1""",
        con,
        params=(SAMPLE_WELL,),
    ).to_csv(files / "sample-daily-readings.csv", index=False)


# ---- data of the site ---------------------------------------------------------------------------------------------------
def _r(x, digits: int = 0):
    """Rounded for the site; None when there is no value."""
    if x is None or pd.isna(x):
        return None
    return round(float(x), digits) if digits else int(round(float(x)))


def _place(area: str) -> str:
    code, _, block = area.partition(" ")
    return f"{AREAS.get(code, code)} {block}".strip()


def _dump(name: str, obj) -> None:
    (SITE / "data" / name).write_text(json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")


def write_site_data(con: sqlite3.Connection, reg: dict) -> None:
    wells = _site_wells(con)
    _dump("wells.json", {"fields": STRING_FIELDS, "wells": wells})
    _dump("readings.json", _site_readings(con))

    by_ref, spellings = {w[0]: w for w in wells}, _spellings(con)
    per_steel = spellings.steel_code.value_counts()
    top = per_steel.index[0]
    limits = _limits(con)
    b = limits[(limits.name == "B") & limits.limit_psi.notna()].limit_psi
    home = {
        "bores": [by_ref[ref] for ref in FEATURED if ref in by_ref],
        "limitsB": sorted(int(round(v)) for v in b),
        "spellings": {top: sorted(spellings[spellings.steel_code == top].steel_text)},
        "steelCounts": [[k, int(v)] for k, v in per_steel.head(12).items()],
        "tests": _site_tests(con),
        "cases": _site_cases(con),
        "stock": [[x["date"], x["open"]] for x in reg["open_stock"]],
        "close": reg["time_to_close"],
        "repairs": reg["repair_durability"],
        "depth": reg["failure_depth"],
        "patch": reg["patch_or_cement"]["by_depth"],
        "rock": reg["rock_or_pipe"],
        "asOf": reg["as_of"],
    }
    _dump("home.json", home)


# fmt: off
def _site_wells(con: sqlite3.Connection) -> list:
    """[API number, place, strings from the outside in]; the columns of a string are STRING_FIELDS."""
    def string(s) -> list:
        return [s.od_in, _r(s.shoe_ft), _r(s.wall_in, 3), _r(s.burst_psi, 1), _r(s.collapse_psi, 1), s.problem, _r(s.weight_ppf, 2),
                s.steel_text, s.steel_code]
    groups = _strings(con).groupby(["well_ref", "area"], sort=False)
    return [[ref, _place(area), [string(s) for s in g.itertuples()]] for (ref, area), g in groups if len(g) > 1]


def _site_tests(con: sqlite3.Connection) -> list:
    return [[t.well_ref, t.start_date, t.days, _r(t.annulus_before_psi), _r(t.annulus_low_psi), _r(t.annulus_end_psi), _r(t.lost_share, 3),
             _r(t.temp_before_c, 1), _r(t.temp_low_c, 1), _r(t.tubing_before_psi), _r(t.tubing_high_psi), t.topped_up, t.verdict]
            for t in _tests(con).itertuples()]


def _site_cases(con: sqlite3.Connection) -> list:
    return [[c.well_ref, c.well_status, c.case_type, c.fluid, _r(c.flow_m3d, 1), _r(c.shut_in_kpa), c.days_open, c.casing_failures,
             c.open_casing_failures, c.reported_on, _r(c.source_depth_m)] for c in _ranked_cases(con).itertuples()]
# fmt: on


def _site_readings(con: sqlite3.Connection) -> dict:
    sql = "SELECT w.well_ref, d.* FROM daily_reading d JOIN well w USING (well_id) ORDER BY w.well_ref, d.reading_date"
    out = {}
    for ref, d in pd.read_sql_query(sql, con, parse_dates=["reading_date"]).groupby("well_ref"):
        first = d.reading_date.iloc[0]
        out[ref] = {
            "from": first.date().isoformat(),
            "day": (d.reading_date - first).dt.days.tolist(),
            "annulus": [_r(v) for v in d.annulus_psi],
            "tubing": [_r(v) for v in d.tubing_psi],
            "temp": [_r(v, 1) for v in d.temp_c],
            "hours": [_r(v) for v in d.hours_on],
        }
    return out


# ---- files to take away -------------------------------------------------------------------------------------------------
def write_downloads() -> None:
    """The database for the browser, the SQL Server scripts and the Access file."""
    slim = DB.with_name("site.sqlite")
    shutil.copy(DB, slim)
    with sqlite3.connect(slim) as con:
        for index in ("ix_section_well", "ix_case_open", "ix_finding_rule"):  # the browser copy can do without them
            con.execute(f"DROP INDEX {index}")
        con.commit()
        con.execute("VACUUM")
    (SITE / "data" / "wells.sqlite.gz").write_bytes(gzip.compress(slim.read_bytes(), 9, mtime=0))
    slim.unlink()

    scripts = sorted((SQL_DIR / "public" / "sqlserver").glob("*.sql"))
    _zip("well-records-sql-server.zip", {f: f.name for f in scripts})
    accdb = DB.with_name("WellRecords.accdb")
    if accdb.exists():
        _zip("well-records-access.zip", {accdb: accdb.name, SQL_DIR / "public" / "msaccess" / "queries.sql": "queries.sql"})


def _zip(name: str, members: dict[Path, str]) -> None:
    with zipfile.ZipFile(SITE / "files" / name, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for path, inside in members.items():
            info = zipfile.ZipInfo(inside, date_time=(2026, 1, 1, 0, 0, 0))  # fixed date: same content, same file
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, path.read_bytes(), compresslevel=9)
