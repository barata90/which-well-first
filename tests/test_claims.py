"""Every sentence on the site that states a finding has a test here.

Numbers are filled in by the build, but a sentence such as "a steel patch fails again more often than cement" is typed by a
person. When new data stop supporting it, the test with its name fails and the sentence has to go.
"""

from __future__ import annotations

import json
import re

import pytest

from wims.config import ROOT


@pytest.fixture(scope="module")
def k() -> dict:
    return json.loads((ROOT / "reports" / "public" / "kpis.json").read_text())


def text_of(page: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", (ROOT / "site_src" / page).read_text(encoding="utf-8")))


def said(page: str, sentence: str) -> None:
    """The sentence is still on the page. If it was rewritten, this test needs a look too."""
    assert sentence in text_of(page), f"{page} no longer says: {sentence}"


def test_one_alarm_for_every_well_does_not_work(k):
    said("index.html", "One alarm for every well does not work.")
    lim = k["limits"]
    assert lim["b_below_flat"] > 0.10 * lim["b_count"] and lim["b_over_twice_flat"] > 0.10 * lim["b_count"]


def test_the_weak_spot_is_usually_the_pipe_behind(k):
    said("index.html", "The weak spot is usually the pipe behind")
    assert k["limits"]["b_governed"]["next casing burst"] > 0.5


def test_the_gap_never_followed_the_tubing(k):
    said("index.html", "and the gap never followed")
    assert k["shutin"]["tubing_up"] >= 30 and k["shutin"]["tubing_followed"] == 0


def test_no_north_sea_well_kept_its_pressure_when_cold(k):
    said("proof.html", "The North Sea wells in the open data turned out to be tight")
    assert k["shutin"]["verdicts"].get("STAYED", 0) == 0


def test_rock_or_pipe(k):
    said("index.html", "Rock or pipe? The pressure gives it away")
    r = k["register"]["rock_or_pipe"]
    assert r["above_rock"]["lo"] > 5 * r["below_water"]["hi"]  # far apart, even at the ends of the 95% ranges
    shares = [c["share"] for c in r["classes"]]
    assert shares == sorted(shares)  # it rises from class to class
    said("cases.html", "A second register says the same.")
    assert r["above_rock"]["other_register"] > 4 * r["below_water"]["other_register"]


def test_most_open_cases_have_no_source_depth(k):
    said("index.html", "That is the number to ask for first.")
    assert k["register"]["open_serious_without_depth"] > 0.9 * k["register"]["open_serious"]


def test_one_casing_failure_in_five_sits_in_the_top_10_metres(k):
    said("index.html", "One casing failure in five sits in the top 10 metres")
    d = k["register"]["failure_depth"]
    assert 0.17 < d["share_10m"] < 0.23
    assert d["by_period"][0]["found"] == "1996-2005" and d["by_period"][-1]["found"].startswith("2021")
    assert [p["share_10m"] for p in d["by_period"]] == sorted(p["share_10m"] for p in d["by_period"])


def test_a_patch_fails_again_more_often_than_cement(k):
    said("index.html", "A steel patch fails again more often than cement")
    repairs = {r["repair"]: r for r in k["register"]["repair_durability"]}
    assert repairs["CASING PATCH"]["lo"] > repairs["CEMENT SQUEEZE"]["hi"]
    assert k["register"]["repair_logrank_p"] < 0.001


def test_the_gap_holds_in_every_period_and_below_10_metres(k):
    said("cases.html", "The same gap shows in every period since 2000.")
    pairs = k["register"]["patch_or_cement"]
    assert all(p["patch"]["within_5y"] > 1.5 * p["cement"]["within_5y"] for p in pairs["by_period"])
    top, *deeper = pairs["by_depth"]
    assert all(p["patch"]["within_5y"] > 2 * p["cement"]["within_5y"] for p in deeper)
    said("cases.html", "In the top 10 metres a patch holds as well as cement.")
    assert top["patch"]["within_5y"] <= top["cement"]["within_5y"]
    assert deeper[0]["patch"]["lo"] > deeper[0]["cement"]["hi"]  # 10 to 300 m, the depth named in the text


def test_new_cases_take_longer_to_close(k):
    said("cases.html", "New cases take longer to close")
    first, *_, last = periods = k["register"]["time_to_close"]
    assert last["reported"].startswith("2023") and first["reported"].startswith("2003")
    assert last["median_days"] == max(p["median_days"] for p in periods)
    assert last["median_lo"] > sorted(p["median_hi"] for p in periods if p["median_hi"])[-2]


def test_repair_times_start_in_2003(k):
    """From 2000 to 2002 most serious cases were typed in on the day they were closed. Used as they are, the past looks fast."""
    said("index.html", "People typed them in when the work was done")
    s = k["register"]["same_day"]
    assert s["first_year"] == 2003 and s["share_before"] > 0.5 and s["share_since"] < 0.05


def test_the_rule_on_heat_and_leaks_was_graded(k):
    t = k["engines"]["shutin_validation"]["total"]
    assert t["leaking_flagged"] / t["leaking"] > 0.95 and t["healthy_cleared"] / t["healthy"] > 0.98


def test_four_engines_one_answer(k):
    said("database.html", "Four engines, one answer")
    s, a = k["engines"]["sqlserver"], k["engines"]["msaccess"]
    assert [s[x]["different"] for x in ("limits", "priority", "rock_or_pipe", "faults_by_owner", "data_quality")] == [0] * 5
    assert a["limits"]["different"] == a["open_serious"]["different"] == 0
    assert s["change_without_reason_refused"] and s["orphan_case_refused"] and a["orphan_case_refused"]
    assert s["limits"]["compared"] == k["limits"]["annuli"] and s["priority"]["compared"] == k["register"]["open_serious"]
