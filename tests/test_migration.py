"""Legacy logbook migration: parsing rules, rejects with reasons, reconciliation."""
from __future__ import annotations

import pandas as pd
import pytest

from wims.migration import migrate_logbook, parse_annulus, parse_date, parse_pressure, parse_well


@pytest.mark.parametrize("txt, expected", [("CHL-007", "CHL-007"), ("CHL 7", "CHL-007"), ("chl-007 ", "CHL-007"),
                                           ("CHL-07", "CHL-007"), ("CHL_12", "CHL-012"), ("BRV-007", None), ("", None)])
def test_parse_well(txt, expected):
    assert parse_well(txt) == expected


@pytest.mark.parametrize("txt, expected", [("A", "A"), ("a", "A"), ("A-Ann", "A"), ("Annulus B", "B"), ("X", None)])
def test_parse_annulus(txt, expected):
    assert parse_annulus(txt) == expected


@pytest.mark.parametrize("txt, expected", [("2024-03-05", "2024-03-05"), ("05/03/2024", "2024-03-05"),
                                           ("5-Mar-2024", "2024-03-05"), ("31/02/2024", None), ("yesterday", None)])
def test_parse_date_is_day_first(txt, expected):
    got = parse_date(txt)
    assert (got.strftime("%Y-%m-%d") if got is not None else None) == expected


@pytest.mark.parametrize("txt, expected", [("120", 120.0), ("120 psi", 120.0), ("85.5psig", 85.5), ("N/A", None),
                                           ("", None), ("gauge broken", None)])
def test_parse_pressure(txt, expected):
    assert parse_pressure(txt) == expected


def test_migration_rejects_with_reason_and_reconciles():
    wells = pd.DataFrame({"well_id": [1, 2], "well_name": ["CHL-001", "CHL-002"]})
    annuli = pd.DataFrame({"annulus_id": [10, 11, 20], "well_id": [1, 1, 2], "annulus_name": ["A", "B", "A"]})
    book = pd.DataFrame({
        "Well": ["CHL 1", "chl-001", "CHL-02", "CHL-003", "CHL-002", "CHL-001", "CHL-001"],
        "Annulus": ["A", "B-Ann", "a", "A", "C", "A", "A"],
        "Date": ["01/02/2024", "2024-02-01", "1-Feb-2024", "01/02/2024", "01/02/2024", "02/02/2025", "03/02/2024"],
        "Pressure (psi)": ["50", "40 psi", "30", "20", "10", "15", "N/A"],
    })
    res = migrate_logbook(book, wells, annuli, pd.Timestamp("2025-01-01"))
    assert res.summary["rows_received"] == 7
    assert res.summary["rows_loaded"] == 3
    assert set(res.rejects["reject_reason"]) == {"well not in master data", "annulus not configured for this well",
                                                 "date after WIMS go-live (out of scope)", "non-numeric pressure"}
    assert res.reconciliation["balanced"].all()
    assert sorted(res.loaded["annulus_id"]) == [10, 11, 20]
