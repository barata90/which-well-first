"""The real-data part: pipe ratings, limits, steel spellings, shut-ins, the register and the published files.

Nothing is downloaded. The database under test is the one that ships with the site (site/data/wells.sqlite.gz).
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from wims.config import ROOT
from wims.real import register
from wims.real.export import SITE, site_db
from wims.real.grades import read_grade
from wims.real.limits import String, annulus_limits, surface_strings
from wims.real.pipe import ratings, wall_thickness
from wims.real.shutin import HEAT, REBUILT, STAYED, shut_in_tests, well_verdict

# Published tables, read on 24 Dec 2026. "global-steel": globalsteel.ca, Casing Performance Ratings (Imperial);
# "seah": seahsteelusa.com, OCTG Casing Technical Data 20 in.
PUBLISHED = pd.read_csv(Path(__file__).parent / "data" / "published_pipe_ratings.csv")


@pytest.fixture(scope="module")
def con():
    c = sqlite3.connect(site_db())
    yield c
    c.close()


@pytest.fixture(scope="module")
def kpis() -> dict:
    return json.loads((ROOT / "reports" / "public" / "kpis.json").read_text())


# ---- pipe ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "row", list(PUBLISHED.itertuples(index=False)), ids=lambda r: f"{r.od_in}in-{r.weight_ppf}-{r.grade}"
)
def test_ratings_match_published_tables(row):
    _, burst, collapse = ratings(row.od_in, row.weight_ppf, row.yield_ksi * 1000)
    assert abs(burst - row.burst_psi) <= 10
    assert abs(collapse - row.collapse_psi) <= 10


def test_wall_from_weight_agrees_with_the_api_table():
    """Unlisted weights go through the weight formula. On all 75 listed pipes it lands within 4% of the API wall."""
    from wims.real.pipe import API_WALL

    for (od, weight), wall in API_WALL.items():
        plain = weight * (0.985 if od < 14 else 1.0)
        from_weight = (od - np.sqrt(od * od - 4 * plain / 10.69)) / 2
        assert from_weight == pytest.approx(wall, rel=0.04), (od, weight)
    assert wall_thickness(7, 500) is None and wall_thickness(0, 26) is None and wall_thickness(7, 0) is None


# ---- the limit of a gap -------------------------------------------------------------------------------------------------
def pipe(od, burst, collapse, problem=None):
    return String(od, 5000, 0.4, burst, collapse, problem)


def test_limit_by_hand():
    """Three strings, worked on paper: 20 in (burst 2,110), 13 3/8 in (3,450), 9 5/8 in (collapse 4,750)."""
    b, c = annulus_limits([pipe(20, 2110, 520), pipe(13.375, 3450, 1950), pipe(9.625, 6870, 4750)])
    assert (b["annulus"], b["governed_by"]) == ("B", "next casing burst")
    assert b["limit_psi"] == pytest.approx(0.80 * 2110)  # 1,688 beats 50% of 3,450 and 75% of 4,750
    assert (c["annulus"], c["governed_by"]) == ("C", "last casing burst")
    assert c["limit_psi"] == pytest.approx(0.30 * 2110)  # the last string of the well: 633


def test_a_weak_inner_pipe_can_decide():
    b = annulus_limits([pipe(13.375, 9000, 5000), pipe(9.625, 9000, 1000)])[0]
    assert b["governed_by"] == "inner casing collapse" and b["limit_psi"] == pytest.approx(750)


def test_no_limit_without_a_reason():
    rows = annulus_limits([pipe(20, None, None, "weight missing"), pipe(13.375, 3450, 1950), pipe(9.625, 6870, 4750)])
    assert all(r["limit_psi"] is None and r["problem"] == "weight missing" for r in rows)


def test_which_pipes_count():
    s = pd.DataFrame(
        [  # od, weight, steel, top, shoe, type
            (26, 200, "X-56", 0, 400, "CASING"),  # drive pipe: not a pressure barrier
            (13.375, 68, "J-55", 0, 3000, "CASING"),
            (9.875, 62.8, "P-110", 0, 4000, "CASING"),  # crossover: 9 7/8 on top of 9 5/8 is one string
            (9.625, 53.5, "P-110", 0, 9000, "CASING"),
            (7, 29, "P-110", 8500, 12000, "LINER"),  # hangs below, does not come back to the wellhead
        ],
        columns=["od_in", "weight_ppf", "grade_raw", "top_ft", "shoe_ft", "string_type"],
    )
    got = surface_strings(s)
    assert [x.od_in for x in got] == [13.375, 9.875]
    assert got[1].burst_psi == pytest.approx(10900, abs=10) and got[1].shoe_ft == 9000  # the weaker of the two counts


def test_python_and_sql_give_the_same_limits(con):
    sections = pd.read_sql_query(
        """SELECT s.well_id, s.od_in, s.weight_ppf, s.steel_text AS grade_raw, s.top_ft, s.shoe_ft, s.string_type
                                    FROM casing_section s JOIN well w USING (well_id) WHERE w.is_shallow = 1 ORDER BY s.section_id""",
        con,
    )
    want = pd.read_sql_query("SELECT well_id, name, limit_psi, governed_by FROM v_annulus_limit", con).set_index(
        ["well_id", "name"]
    )
    seen = 0
    for well_id, g in sections.groupby("well_id"):
        for r in annulus_limits(surface_strings(g)):
            w = want.loc[(well_id, r["annulus"])]
            assert (r["limit_psi"] is None and pd.isna(w.limit_psi)) or r["limit_psi"] == pytest.approx(w.limit_psi)
            assert r["governed_by"] == w.governed_by or pd.isna(w.governed_by)
            seen += 1
    assert seen == len(want) > 6000


# ---- steel, the way people type it --------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, code",
    [
        ("Q-125", "Q-125"),
        ("q125", "Q-125"),
        ("HC Q - 125", "Q-125"),
        ("Q--125", "Q-125"),
        ("N-8O", "N-80"),
        ("N/80", "N-80"),
        ("X - 80", "X-80"),
        ("P110 HC", "P-110"),
        ("GR B", "B"),
        ("TN125HC", "PROP-125"),
        ("13CR110", "PROP-110"),
        ("banana", None),
        ("", None),
        (None, None),
        ("0", None),
    ],
)
def test_steel_spellings(text, code):
    assert read_grade(text).code == code


def test_missing_is_not_the_same_as_unreadable():
    assert read_grade("").rule == "missing" and read_grade("banana").rule != "missing"


# ---- heat or a leak -----------------------------------------------------------------------------------------------------
def month(annulus_off: list[float], temp_off: float = 20, base: float = 400) -> pd.DataFrame:
    """Twenty warm producing days at ``base`` psi, then a shut-in with the given pressures."""
    on, off = 20, len(annulus_off)
    return pd.DataFrame(
        {
            "date": pd.date_range("2024-01-01", periods=on + off),
            "annulus_psi": [base] * on + annulus_off,
            "tubing_psi": [800.0] * on + [1500.0] * off,
            "temp_c": [90.0] * on + [temp_off] * off,
            "hours_on": [24.0] * on + [0.0] * off,
        }
    )


@pytest.mark.parametrize(
    "pressures, verdict, topped_up",
    [
        ([200, 80, 30, 20, 20], HEAT, 0),  # leaves with the heat
        ([395, 390, 390, 392, 391], STAYED, 0),  # the well is cold and the pressure is still there
        ([100, 60, 110, 160, 210, 260], REBUILT, 0),  # comes back while cold, a little every day
        ([100, 40, 40, 300, 300, 300], HEAT, 1),  # one jump in one day: somebody topped it up
    ],
)
def test_shut_in_verdicts(pressures, verdict, topped_up):
    t = shut_in_tests(month(pressures))
    assert t.verdict.tolist() == [verdict] and t.topped_up.tolist() == [topped_up]


def test_no_verdict_without_evidence():
    assert shut_in_tests(month([390, 390], temp_off=85)).empty  # the well did not cool
    assert shut_in_tests(month([5, 5], base=20)).empty  # nothing to explain
    assert well_verdict(pd.DataFrame()) == "NO TEST"


# ---- the database -------------------------------------------------------------------------------------------------------
def test_every_row_is_accounted_for(con):
    for code, received, loaded, repeated, rejected in con.execute(
        "SELECT code, rows_received, rows_loaded, rows_repeated, rows_rejected FROM source_file"
    ):
        assert received == loaded + repeated + rejected, code
    loaded = dict(con.execute("SELECT code, rows_loaded FROM source_file"))
    count = lambda t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]  # noqa: E731
    assert loaded["bsee_casing"] == count("casing_section") and loaded["volve_daily"] == count("daily_reading")
    assert loaded["aer_vent"] + loaded["aer_casing"] == count("integrity_case")


def test_no_orphans(con):
    assert (
        con.execute("PRAGMA foreign_key_check").fetchall() == []
        and con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    )


def test_the_database_refuses_a_file_that_does_not_balance(con):
    c = sqlite3.connect(":memory:")
    con.backup(c)
    with pytest.raises(sqlite3.IntegrityError):
        c.execute("UPDATE source_file SET rows_loaded = rows_loaded - 1 WHERE source_id = 1")
    c.close()


def test_points_never_exceed_their_maximum(con):
    p = pd.read_sql_query("SELECT * FROM v_priority", con)
    parts = p[["age_points", "pressure_points", "flow_points", "fluid_points", "history_points"]]
    assert (parts.max() <= [30, 25, 20, 10, 15]).all() and np.allclose(parts.sum(axis=1), p.points, atol=0.051)


# ---- the register -------------------------------------------------------------------------------------------------------
def test_published_numbers_come_from_the_database(con, kpis):
    fresh = register.summary(con)
    for key in (
        "open_serious",
        "open_serious_past_deadline",
        "open_serious_over_10y",
        "open_serious_on_abandoned",
        "wells_in_both",
    ):
        assert fresh[key] == kpis["register"][key], key
    assert fresh["open_serious_median_years"] == pytest.approx(kpis["register"]["open_serious_median_years"])
    assert kpis["wells_total"] == con.execute("SELECT COUNT(*) FROM well").fetchone()[0]
    assert (
        kpis["limits"]["annuli_with_limit"] == con.execute("SELECT COUNT(limit_psi) FROM v_annulus_limit").fetchone()[0]
    )
    assert kpis["data_quality"]["findings"] == con.execute("SELECT COUNT(*) FROM dq_finding").fetchone()[0]


def test_a_system_load_does_not_count_as_work(con):
    c = register.load_cases(con)
    bulk = c[(c.closed_on == "2002-11-30") & (c.case_type == "CASING FAILURE")]
    assert len(bulk) > 500 and not bulk.dates_usable.any()


# ---- what is published --------------------------------------------------------------------------------------------------
def test_no_company_names_or_contacts_in_the_published_files(con):
    columns = {
        c[1].lower()
        for (t,) in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        for c in con.execute(f"PRAGMA table_info({t})")
    }
    for f in (SITE / "files").glob("*.csv"):
        with open(f, encoding="utf-8") as h:
            columns |= {c.lower() for c in next(csv.reader(h))}
    assert not [c for c in columns if re.search(r"licensee|operator|company|contact|phone|e.?mail|person", c)]


def test_personal_columns_are_never_read():
    code = (ROOT / "src" / "wims" / "real" / "sources.py").read_text(encoding="utf-8")
    assert not re.search(r"CONTACT_NAME|PHONE_NUMBER|Licensee", code)
