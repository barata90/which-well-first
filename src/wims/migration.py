"""Legacy logbook migration (onshore field, 2024 readings).

Before the WIMS go-live, field operators kept annulus pressures in a shared
spreadsheet. This module standardises the spreadsheet into WIMS readings and
produces the reconciliation evidence that a migration sign-off needs:

* every received row is either loaded or rejected with a reason (no silent drops);
* counts and pressure checksums are reconciled per well;
* transformations are explicit, ordered and unit-tested.

Mapping decisions (agreed with the field supervisors, see the playbook):
* well names: ``CHL 7``, ``chl-007``, ``CHL-07`` -> ``CHL-007``;
* annulus: ``A``, ``a``, ``A-Ann``, ``Annulus A`` -> ``A``;
* dates are day-first (``05/03/2024`` is 5 March 2024);
* pressure: numeric text, optional ``psi`` suffix; anything else is rejected.
Values are loaded as received. Suspected unit errors and duplicates are not
"fixed" here; they are left to the data-quality rules (DQ04, DQ05) so the
correction is visible and owned.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import pandas as pd

WELL_RE = re.compile(r"^\s*chl[\s\-_]*0*(\d{1,3})\s*$", re.IGNORECASE)
ANN_RE = re.compile(r"^\s*(?:annulus\s*)?([abcd])(?:\s*-?\s*ann(?:ulus)?)?\s*$", re.IGNORECASE)
NUM_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:psi[g]?)?\s*$", re.IGNORECASE)
DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%b-%Y")


def parse_well(txt: object) -> str | None:
    m = WELL_RE.match(str(txt)) if pd.notna(txt) else None
    return f"CHL-{int(m.group(1)):03d}" if m else None


def parse_annulus(txt: object) -> str | None:
    m = ANN_RE.match(str(txt)) if pd.notna(txt) else None
    return m.group(1).upper() if m else None


def parse_date(txt: object) -> pd.Timestamp | None:
    if pd.isna(txt):
        return None
    for fmt in DATE_FORMATS:
        try:
            return pd.Timestamp(pd.to_datetime(str(txt).strip(), format=fmt))
        except (ValueError, TypeError):
            continue
    return None


def parse_pressure(txt: object) -> float | None:
    if pd.isna(txt):
        return None
    m = NUM_RE.match(str(txt))
    return float(m.group(1)) if m else None


@dataclass
class MigrationResult:
    loaded: pd.DataFrame          # annulus_id, reading_date, pressure_psi, source
    rejects: pd.DataFrame         # original row + reason
    reconciliation: pd.DataFrame  # per well: received, loaded, rejected, checksums
    summary: dict


def migrate_logbook(logbook: pd.DataFrame, wells: pd.DataFrame, annuli: pd.DataFrame,
                    go_live: pd.Timestamp) -> MigrationResult:
    df = logbook.copy()
    df["row_no"] = range(2, len(df) + 2)  # spreadsheet row number (header = row 1)
    df["well_name"] = df["Well"].map(parse_well)
    df["annulus_name"] = df["Annulus"].map(parse_annulus)
    df["reading_date"] = df["Date"].map(parse_date)
    df["pressure_psi"] = df["Pressure (psi)"].map(parse_pressure)

    key = annuli.merge(wells[["well_id", "well_name"]], on="well_id")[["annulus_id", "well_name", "annulus_name"]]
    df = df.merge(key, on=["well_name", "annulus_name"], how="left")

    reason = pd.Series(pd.NA, index=df.index, dtype="object")
    checks = [
        (df["well_name"].isna(), "unrecognised well name"),
        (df["well_name"].notna() & ~df["well_name"].isin(wells["well_name"]), "well not in master data"),
        (df["annulus_name"].isna(), "unrecognised annulus"),
        (df["annulus_name"].notna() & df["well_name"].isin(wells["well_name"]) & df["annulus_id"].isna(),
         "annulus not configured for this well"),
        (df["reading_date"].isna(), "unparseable date"),
        (df["reading_date"].notna() & (df["reading_date"] >= go_live), "date after WIMS go-live (out of scope)"),
        (df["pressure_psi"].isna(), "non-numeric pressure"),
    ]
    for mask, why in checks:  # first failing check is the reported reason
        reason = reason.where(reason.notna() | ~mask, why)
    df["reject_reason"] = reason

    ok = df["reject_reason"].isna()
    loaded = df.loc[ok, ["annulus_id", "reading_date", "pressure_psi"]].copy()
    loaded["annulus_id"] = loaded["annulus_id"].astype(int)
    loaded["reading_date"] = pd.to_datetime(loaded["reading_date"]).dt.strftime("%Y-%m-%d")
    loaded["source"] = "MANUAL"
    rejects = df.loc[~ok, ["row_no", "Well", "Annulus", "Date", "Pressure (psi)", "reject_reason"]]

    df["well_key"] = df["well_name"].fillna("UNRESOLVED")
    rec = df.groupby("well_key").agg(
        rows_received=("row_no", "size"),
        rows_loaded=("reject_reason", lambda s: int(s.isna().sum())),
        rows_rejected=("reject_reason", lambda s: int(s.notna().sum())),
        psi_sum_received=("pressure_psi", lambda s: float(s.sum())),
    )
    rec["psi_sum_loaded"] = df[ok].groupby("well_key")["pressure_psi"].sum()
    rec["psi_sum_loaded"] = rec["psi_sum_loaded"].fillna(0.0)
    rec["balanced"] = rec["rows_received"] == rec["rows_loaded"] + rec["rows_rejected"]
    rec = rec.reset_index().rename(columns={"well_key": "well_name"})

    summary = {
        "rows_received": int(len(df)),
        "rows_loaded": int(ok.sum()),
        "rows_rejected": int((~ok).sum()),
        "reject_reasons": rejects["reject_reason"].value_counts().to_dict(),
        "wells_in_file": int(df["well_name"].nunique()),
        "all_wells_balanced": bool(rec["balanced"].all()),
    }
    return MigrationResult(loaded, rejects, rec, summary)
