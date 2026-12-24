"""Load the public files into one relational database (SQLite) and put the data questions to it.

files -> wells -> pipe -> readings -> cases -> points -> questions
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import yaml

from ..config import DATA_DIR, ROOT, SQL_DIR
from . import sources as src
from .grades import read_grade
from .limits import SHALLOW_SHOE_FT, SURFACE_TOP_FT, annulus_limits, surface_strings
from .shutin import FLOWING_HOURS, shut_in_tests


def _config(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))


DB = DATA_DIR / "public" / "wells.sqlite"
SCRIPTS = SQL_DIR / "public" / "sqlite"
POINTS = _config("priority.yaml")
QUESTIONS = _config("data_questions.yaml")
DEAD_GAUGE_DAYS = 30
READERS = {
    "bsee_casing": src.read_bsee,
    "volve_daily": src.read_volve,
    "aer_vent": src.read_aer_vent,
    "aer_casing": src.read_aer_casing,
}
# fmt: off
SECTION_COLUMNS = ["well_id", "source_id", "source_row", "string_type", "od_in", "weight_ppf", "steel_text", "top_ft", "shoe_ft",
                   "reported_on"]
READING_COLUMNS = ["well_id", "reading_date", "annulus_psi", "tubing_psi", "temp_c", "hours_on"]
CASE_COLUMNS = ["source_id", "source_row", "well_id", "case_type", "severity", "fluid", "flow_m3d", "shut_in_kpa", "depth_m",
                "failure_type", "connection", "detected_on", "reported_on", "closed_on", "resolution_code"]
RESOLUTIONS = [  # code, meaning, is it a repair
    ("NONE", "No resolution on file", 0), ("DIED OUT", "The flow stopped by itself", 0), ("REPAIRED", "Repaired", 1),
    ("MONITOR", "Kept under watch", 0), ("ENTRY ERROR", "Marked by the register as a typing error", 0),
    ("CASING FAILURE", "Handed over to the casing failure register", 0), ("WELLHEAD SEAL", "Wellhead seal leak, fixed", 1),
    ("NOT SERIOUS", "Reclassified as not serious", 0), ("NOT CONVERTED", "Code of an older system, never translated", 0),
    ("ABANDONED", "Well or zone abandoned", 0), ("VENT PRODUCED", "Vent gas is produced", 0), ("CAPPED", "Capped with pressure", 0),
    ("REPAIR FAILED", "Repair did not work", 0), ("CEMENT SQUEEZE", "Cement squeezed into the hole", 1),
    ("CASING REPLACED", "Failed casing replaced", 1), ("CASING PATCH", "Steel patch inside the casing", 1),
    ("BRIDGE PLUG", "Plug set above or below the hole", 1), ("CEMENTED LINER", "Smaller pipe cemented inside", 1),
    ("PACKER", "Hole isolated between packers", 1), ("OTHER", "Other", 0),
    ("IN PRODUCING ZONE", "Failure sits in the producing zone", 0), ("SUSPENDED", "Well suspended", 0),
]
# fmt: on


def _iso(dates: pd.Series) -> pd.Series:
    return dates.dt.strftime("%Y-%m-%d").where(dates.notna(), None)


def _insert(con: sqlite3.Connection, table: str, df: pd.DataFrame) -> None:
    rows = df.astype(object).where(df.notna(), None).itertuples(index=False, name=None)
    con.executemany(f"INSERT INTO {table} ({','.join(df.columns)}) VALUES ({','.join('?' * len(df.columns))})", rows)


def build(path: Path = DB, refresh: bool = False) -> sqlite3.Connection:
    files = src.fetch(refresh)
    tables, counts = {}, {}
    for code, read in READERS.items():
        tables[code], counts[code] = read(files[code]["path"])

    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    con = sqlite3.connect(path)
    con.executescript((SCRIPTS / "schema.sql").read_text(encoding="utf-8"))
    source_id = _load_source_files(con, files, counts)
    well_id = _load_wells(con, tables)
    _load_pipe(con, tables["bsee_casing"], source_id["bsee_casing"], well_id)
    readings = _load_readings(con, tables["volve_daily"], well_id)
    _load_cases(con, tables, source_id, well_id)
    _load_points(con, as_of=max(tables["aer_vent"].reported_on.max(), tables["aer_casing"].reported_on.max()))
    con.executescript((SCRIPTS / "views.sql").read_text(encoding="utf-8"))
    _ask_questions(con, readings, source_id["volve_daily"])
    con.commit()
    con.execute("ANALYZE")
    return con


def _load_source_files(con: sqlite3.Connection, files: dict, counts: dict) -> dict[str, int]:
    """One row per file. The table itself refuses a file whose rows do not add up."""
    rows = [
        {"source_id": k, "code": code, "page_url": files[code]["page"]}
        | {c: files[code][c] for c in ("title", "publisher", "terms", "retrieved_on", "sha256")}
        | {f"rows_{what}": n for what, n in counts[code].items()}
        for k, code in enumerate(files, 1)
    ]
    _insert(con, "source_file", pd.DataFrame(rows))
    return {r["code"]: r["source_id"] for r in rows}


def _load_wells(con: sqlite3.Connection, tables: dict[str, pd.DataFrame]) -> dict[tuple[str, str], int]:
    """One row per well of each register. Returns (register, well_ref) -> well_id."""
    pipe, volve = tables["bsee_casing"], tables["volve_daily"]
    cases = pd.concat([tables["aer_vent"], tables["aer_casing"]])
    at_wellhead = pipe[(pipe.top_ft <= SURFACE_TOP_FT) & (pipe.od_in > 0) & (pipe.string_type != "LINER")]
    first_shoe = at_wellhead.groupby("well_ref").shoe_ft.min()
    us = pipe.groupby("well_ref").agg(area=("area", "last"), block=("block", "last")).reset_index()
    us["is_shallow"] = (us.well_ref.map(first_shoe).fillna(9e9) <= SHALLOW_SHOE_FT).astype(int)
    canada = cases.groupby("well_ref").agg(status=("well_status", "last"), drilled_on=("drilled_on", "max")).reset_index()

    offshore, onshore = {"setting": "OFFSHORE"}, {"setting": "ONSHORE"}
    place = (us.area + " " + us.block).str.strip()
    wells = pd.concat(
        [
            us[["well_ref", "is_shallow"]].assign(register="BSEE", area=place, **offshore),
            pd.DataFrame({"well_ref": volve.well_ref.unique()}).assign(register="VOLVE", area="Volve, block 15/9", **offshore),
            canada.assign(register="AER", area="Alberta", drilled_on=_iso(canada.drilled_on), **onshore),
        ],
        ignore_index=True,
    )
    wells.insert(0, "well_id", range(1, len(wells) + 1))
    _insert(con, "well", wells)
    return {(r.register, r.well_ref): r.well_id for r in wells.itertuples()}


def _load_pipe(con: sqlite3.Connection, pipe: pd.DataFrame, source_id: int, well_id: dict) -> None:
    """The steels and their spellings, the sections as reported, and the strings and gaps worked out from them."""
    read = {text: read_grade(text) for text in sorted(pipe.steel_text.unique())}
    con.executemany("INSERT INTO steel VALUES (?, ?)", sorted({(g.code, g.yield_psi) for g in read.values() if g.code}))
    con.executemany("INSERT INTO steel_alias VALUES (?, ?, ?)", [(t, g.code, g.rule) for t, g in read.items()])
    wells = [well_id["BSEE", ref] for ref in pipe.well_ref]
    sections = pipe.assign(well_id=wells, source_id=source_id, reported_on=_iso(pipe.reported_on))
    _insert(con, "casing_section", sections[SECTION_COLUMNS])

    shallow = [w for (w,) in con.execute("SELECT well_id FROM well WHERE is_shallow = 1")]
    sections = sections[sections.well_id.isin(shallow)].rename(columns={"steel_text": "grade_raw"})
    strings_so_far, annuli = 0, []
    for well, g in sections.groupby("well_id"):
        strings = surface_strings(g)  # outermost first
        ids = range(strings_so_far + 1, strings_so_far + 1 + len(strings))
        strings_so_far += len(strings)
        con.executemany(
            "INSERT INTO casing_string VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                (i, well, no, s.od_in, s.shoe_ft, s.sections, s.wall_in if s.burst_psi else None, s.burst_psi, s.collapse_psi, s.problem)
                for no, (i, s) in enumerate(zip(ids, strings, strict=True), 1)
            ],
        )
        for gap in annulus_limits(strings):
            k = len(strings) - 2 - "BCDEFG".index(gap["annulus"])  # position of the outer string of this gap
            annuli.append((len(annuli) + 1, well, gap["annulus"], ids[k], ids[k + 1], ids[k - 1] if k else None))
    con.executemany("INSERT INTO annulus VALUES (?,?,?,?,?,?)", annuli)


def _load_readings(con: sqlite3.Connection, volve: pd.DataFrame, well_id: dict) -> pd.DataFrame:
    """Daily pressures and temperatures, and the shut-in tests hidden in them."""
    daily = volve.assign(well_id=[well_id["VOLVE", ref] for ref in volve.well_ref], reading_date=_iso(volve.date))
    _insert(con, "daily_reading", daily[READING_COLUMNS])
    for well, g in daily.groupby("well_id"):
        tests = shut_in_tests(g)
        if len(tests):
            _insert(con, "shut_in_test", tests.assign(well_id=well, start_date=_iso(tests.start)).drop(columns="start"))
    return daily


def _load_cases(con: sqlite3.Connection, tables: dict[str, pd.DataFrame], source_id: dict, well_id: dict) -> None:
    con.executemany("INSERT INTO resolution VALUES (?, ?, ?)", RESOLUTIONS)
    for code in ("aer_vent", "aer_casing"):
        d = tables[code]
        dates = {c: _iso(d[c]) for c in ("detected_on", "reported_on", "closed_on")}
        cases = d.assign(source_id=source_id[code], well_id=[well_id["AER", ref] for ref in d.well_ref], **dates)
        _insert(con, "integrity_case", cases[CASE_COLUMNS])


def _load_points(con: sqlite3.Connection, as_of: pd.Timestamp) -> None:
    """The points of the ranking, from config/priority.yaml. They are rows, so a change is a row and not a release."""
    age, pressure, flow, fluid, history = (POINTS[k] for k in ("age", "pressure", "flow", "fluid", "history"))
    con.execute(
        "INSERT INTO report_param VALUES (1, ?, ?, ?, ?)",
        (as_of.date().isoformat(), POINTS["deadline_days"], age["max_points"], age["full_after_years"]),
    )
    rules = [("PRESSURE", f"from {at} kPa", at, pressure["max_points"] * share) for at, share in pressure["steps"]]
    rules += [("FLOW", f"from {at} m3/day", at, flow["max_points"] * share) for at, share in flow["steps"]]
    rules += [("FLUID", k, None, fluid["max_points"] * fluid[k]) for k in ("liquids", "water", "gas")]
    rules += [("HISTORY", k, None, history["max_points"] * history.get(k, 0)) for k in ("open_failure", "past_failure", "none")]
    con.executemany("INSERT INTO priority_rule VALUES (?, ?, ?, ?)", rules)


def _ask_questions(con: sqlite3.Connection, daily: pd.DataFrame, daily_source: int) -> None:
    """Run config/data_questions.yaml, then look for gauges that read zero for a month while the well produces."""
    columns = "rule_id, well_id, source_id, source_row, detail"
    for rule_id, r in QUESTIONS["questions"].items():
        con.execute("INSERT INTO dq_rule VALUES (?, ?, ?, ?)", (rule_id, r["question"], r["treatment"], r["owner"]))
        sql = r["sql"].replace("{bulk_closings}", str(QUESTIONS["bulk_closings"]))
        con.execute(f"INSERT INTO dq_finding ({columns}) SELECT '{rule_id}', x.* FROM ({sql}) x")

    question = "Does a gauge read exactly zero for a month while the well produces?"
    treatment = "Read as 'no gauge', never as 'no pressure'."
    con.execute("INSERT INTO dq_rule VALUES ('P11', ?, ?, 'Instrument team')", (question, treatment))
    for well, g in daily[daily.hours_on >= FLOWING_HOURS].groupby("well_id"):
        run = (g.annulus_psi != 0).cumsum()
        for _, zero in g[g.annulus_psi == 0].groupby(run):
            if len(zero) >= DEAD_GAUGE_DAYS:
                first, last = zero.reading_date.iloc[0], zero.reading_date.iloc[-1]
                detail = f"{len(zero)} producing days at exactly 0, {first} to {last}"
                row = ("P11", well, daily_source, int(zero.source_row.iloc[0]), detail)
                con.execute(f"INSERT INTO dq_finding ({columns}) VALUES (?, ?, ?, ?, ?)", row)
