"""Download the public files and read them into plain, typed tables.

Every table keeps ``source_row``, the line of the original file a record came from, so any number on the site can be
traced back. Personal data in the BSEE file (contact names, phone numbers) is not read at all.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from datetime import date
from pathlib import Path

import pandas as pd
import yaml

from ..config import ROOT

RAW = ROOT / "data" / "public" / "raw"
SOURCES = yaml.safe_load((ROOT / "config" / "sources.yaml").read_text(encoding="utf-8"))
BAR_TO_PSI = 14.5037738
_STRING_TYPE = {"C": "CASING", "L": "LINER", "T": "TIEBACK", "O": "OTHER"}
# fmt: off
_SECTION = ["source_row", "well_ref", "area", "block", "string_type", "od_in", "weight_ppf", "steel_text", "top_ft", "shoe_ft",
            "reported_on"]
# fmt: on


def fetch(refresh: bool = False) -> dict[str, dict]:
    """Download what is missing (or everything with ``refresh``). Returns file facts per source."""
    RAW.mkdir(parents=True, exist_ok=True)
    stamp_file = RAW / "retrieved.json"
    stamps = json.loads(stamp_file.read_text()) if stamp_file.exists() else {}
    for code, s in SOURCES.items():
        path = RAW / s["file"]
        if refresh or not path.exists():
            subprocess.run(
                ["curl", "-fsSL", "--retry", "3", "--max-time", "900", "-o", str(path) + ".part", s["url"]], check=True
            )
            Path(str(path) + ".part").replace(path)
            stamps[code] = date.today().isoformat()
        stamps.setdefault(code, date.today().isoformat())
    stamp_file.write_text(json.dumps(stamps, indent=1))
    return {
        code: {
            **s,
            "path": RAW / s["file"],
            "retrieved_on": stamps[code],
            "sha256": hashlib.sha256((RAW / s["file"]).read_bytes()).hexdigest(),
        }
        for code, s in SOURCES.items()
    }


def _clean(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(lambda c: c.str.strip() if c.dtype == object or str(c.dtype).startswith("str") else c)


def read_bsee(path: Path) -> tuple[pd.DataFrame, dict]:
    """Distinct casing sections per well, newest description first. Weekly reports repeat every string in every issue."""
    with zipfile.ZipFile(path) as z:

        def table(name: str, columns: str) -> pd.DataFrame:
            with z.open(f"eWellWARRawData/{name}.txt") as f:  # only these columns: contacts in the file are never read
                return pd.read_csv(f, dtype=str, encoding="latin-1", keep_default_na=False, usecols=columns.split())

        pipe = table("mv_war_tubular_summaries", "SN_WAR_FK SN_WAR_CSNG_INTV CSNG_INTV_TYPE_CD CASING_SIZE CASING_WEIGHT CASING_GRADE")
        depth = table("mv_war_tubular_summaries_prop", "SN_WAR_CSNG_INTV_FK CSNG_SETTING_TOP_MD CSNG_SETTING_BOTM_MD")
        report = table("mv_war_main", "SN_WAR WAR_END_DT API_WELL_NUMBER BOTM_AREA_CODE BOTM_BLOCK_NUM")
    received = len(pipe)
    pipe.insert(0, "source_row", range(2, received + 2))
    pipe = pipe.drop_duplicates([c for c in pipe.columns if c != "source_row"])

    depth["top_ft"] = pd.to_numeric(depth.CSNG_SETTING_TOP_MD)
    depth["shoe_ft"] = pd.to_numeric(depth.CSNG_SETTING_BOTM_MD)
    depth = depth.groupby("SN_WAR_CSNG_INTV_FK").agg(top_ft=("top_ft", "min"), shoe_ft=("shoe_ft", "max")).reset_index()
    d = pipe.merge(depth, left_on="SN_WAR_CSNG_INTV", right_on="SN_WAR_CSNG_INTV_FK", validate="many_to_one")
    d = d.merge(report, left_on="SN_WAR_FK", right_on="SN_WAR", validate="many_to_one")
    if len(d) != len(pipe):
        raise ValueError(f"{len(pipe) - len(d)} pipe rows have no depth or no report; decide what to do with them first")

    d["well_ref"] = d.API_WELL_NUMBER.str[:10]
    d["area"], d["block"] = d.BOTM_AREA_CODE.str.strip(), d.BOTM_BLOCK_NUM.str.strip()
    d["string_type"] = d.CSNG_INTV_TYPE_CD.map(_STRING_TYPE).fillna("NOT GIVEN")
    d["od_in"], d["weight_ppf"] = pd.to_numeric(d.CASING_SIZE), pd.to_numeric(d.CASING_WEIGHT)
    d["steel_text"] = d.CASING_GRADE.str.strip().str.upper()
    d["reported_on"] = pd.to_datetime(d.WAR_END_DT.str.split(" ").str[0], format="%m/%d/%Y")

    # one string = same well, type, size and shoe; its newest report describes it best
    d = d.sort_values(["reported_on", "source_row"])
    string = ["well_ref", "string_type", d.od_in.round(1).rename("od_class"), "shoe_ft"]
    d = d[d.reported_on == d.groupby(string).reported_on.transform("max")]
    d = d.drop_duplicates(["well_ref", "string_type", "od_in", "shoe_ft", "weight_ppf", "steel_text"], keep="last")
    out = d[_SECTION].sort_values(["well_ref", "od_in", "source_row"], ascending=[True, False, True]).reset_index(drop=True)
    return out, {"received": received, "loaded": len(out), "repeated": received - len(out), "rejected": 0}


def read_volve(path: Path) -> tuple[pd.DataFrame, dict]:
    """Producing wells whose annulus gauge shows more than zero on at least 100 days."""
    raw = pd.read_excel(path, sheet_name="Daily Production Data")
    raw.insert(0, "source_row", range(2, len(raw) + 2))
    d = raw[(raw.FLOW_KIND == "production") & raw.AVG_ANNULUS_PRESS.notna()]
    d = d[d.groupby("WELL_BORE_CODE").AVG_ANNULUS_PRESS.transform(lambda s: (s > 0).sum()) >= 100]
    out = pd.DataFrame(
        {
            "source_row": d.source_row,
            "well_ref": d.WELL_BORE_CODE.str.replace("NO ", "", regex=False),
            "date": pd.to_datetime(d.DATEPRD),
            "annulus_psi": (d.AVG_ANNULUS_PRESS * BAR_TO_PSI).round(1),
            "tubing_psi": (d.AVG_WHP_P * BAR_TO_PSI).round(1),
            "temp_c": d.AVG_WHT_P.round(1),
            "hours_on": d.ON_STREAM_HRS.round(1),
        }
    )
    out = out.drop_duplicates(["well_ref", "date"]).sort_values(["well_ref", "date"]).reset_index(drop=True)
    return out, {"received": len(raw), "loaded": len(out), "repeated": 0, "rejected": len(raw) - len(out)}


_RESOLUTION = {  # one meaning per code, whatever the register's spelling
    "": "NONE",
    "Died Out": "DIED OUT",
    "Repaired - SCVF/GM": "REPAIRED",
    "Problem Repaired": "REPAIRED",
    "Repaired": "REPAIRED",
    "Monitor as Required": "MONITOR",
    "Monitor As Required": "MONITOR",
    "Entry Error-Ignore": "ENTRY ERROR",
    "Casing Failure": "CASING FAILURE",
    "Wellhead Seal Leak": "WELLHEAD SEAL",
    "Considered Non-Serious": "NOT SERIOUS",
    "Not Converted": "NOT CONVERTED",
    "Well Abandoned": "ABANDONED",
    "Casing Vent Produced": "VENT PRODUCED",
    "Well Capped w/ Pressure": "CAPPED",
    "Repair Unsuccessful": "REPAIR FAILED",
    "Cement Squeeze/Plug": "CEMENT SQUEEZE",
    "Replaced Failed Casing": "CASING REPLACED",
    "Casing Patch": "CASING PATCH",
    "Bridge Plug": "BRIDGE PLUG",
    "Cemented Liner": "CEMENTED LINER",
    "Liner": "CEMENTED LINER",
    "Other": "OTHER",
    "Failure in Prod Zone": "IN PRODUCING ZONE",
    "Packer": "PACKER",
    "Well/Zone Abandoned": "ABANDONED",
    "Well Suspended": "SUSPENDED",
}


def _licence(s: pd.Series) -> pd.Series:
    return s.str.replace(r"^W\s+", "", regex=True).str.replace(" ", "", regex=False)


def read_aer_vent(path: Path) -> tuple[pd.DataFrame, dict]:
    raw = _clean(pd.read_csv(path, dtype=str, keep_default_na=False))
    raw.columns = [c.split(".", 1)[1] for c in raw.columns]
    day = "%m/%d/%Y %H:%M:%S"
    out = pd.DataFrame(
        {
            "source_row": range(2, len(raw) + 2),
            "well_ref": _licence(raw["Licence Number"]),
            "well_status": raw["Current Licence Status"],
            "case_type": raw["Type"].map(
                {
                    "Vent Flow": "VENT FLOW",
                    "Gas Migration": "GAS MIGRATION",
                    "Vent Flow/Gas Migration": "VENT FLOW AND GAS MIGRATION",
                }
            ),
            "severity": raw["Classification"].map(
                {"Serious": "SERIOUS", "Non Serious": "NOT SERIOUS", "Considered Non Serious": "NOT SERIOUS"}
            ),
            "fluid": raw["Flow Substance"].replace("", None).str.upper(),
            "flow_m3d": pd.to_numeric(raw["Flow Rate (m3/day)"], errors="coerce"),
            "shut_in_kpa": pd.to_numeric(raw["Stabilized Shut In Pressure (kPa)"], errors="coerce"),
            "depth_m": pd.to_numeric(raw["Source Depth (mkb)"], errors="coerce"),
            "detected_on": pd.NaT,
            "reported_on": pd.to_datetime(raw["Report Date"], format=day),
            "closed_on": pd.to_datetime(raw["Resolution Date"], format=day, errors="coerce"),
            "resolution_code": raw["Reported Resolution"].map(_RESOLUTION),
            "failure_type": None,
            "connection": None,
            "drilled_on": pd.NaT,
        }
    )
    bad = out.case_type.isna() | out.severity.isna() | out.resolution_code.isna()
    return out[~bad].reset_index(drop=True), {
        "received": len(raw),
        "loaded": int((~bad).sum()),
        "repeated": 0,
        "rejected": int(bad.sum()),
    }


def read_aer_casing(path: Path) -> tuple[pd.DataFrame, dict]:
    raw = _clean(pd.read_csv(path, dtype=str, keep_default_na=False))
    raw.columns = [c.split(".", 1)[1] for c in raw.columns]
    day = "%b %d, %Y"

    def when(col: str) -> pd.Series:
        return pd.to_datetime(raw[col], format=day, errors="coerce")

    out = pd.DataFrame(
        {
            "source_row": range(2, len(raw) + 2),
            "well_ref": _licence(raw["Licence Number"]),
            "well_status": raw["Current Licence Status"],
            "case_type": "CASING FAILURE",
            "severity": "NOT RATED",
            "fluid": None,
            "flow_m3d": None,
            "shut_in_kpa": None,
            "depth_m": pd.to_numeric(raw["Failure Top Depth (mKB)"], errors="coerce"),
            "detected_on": when("Detection Date"),
            "reported_on": when("Report Date"),
            "closed_on": when("Reported Resolution Date"),
            "resolution_code": raw["Reported Resolution"].map(_RESOLUTION),
            "failure_type": raw["Failure Type"].replace("", None).str.upper(),
            "connection": raw["Connection Type"].replace("", None),
            "drilled_on": when("Final Drill Date"),
        }
    )
    bad = raw["Report Status"].eq("CONFIDENTIAL")
    closed_without_date = raw["Report Status"].eq("Closed") & out.closed_on.isna()
    out["closed_flag"] = raw["Report Status"].eq("Closed").astype(int)
    out.loc[closed_without_date, "closed_on"] = pd.NaT
    return out[~bad].reset_index(drop=True), {
        "received": len(raw),
        "loaded": int((~bad).sum()),
        "repeated": 0,
        "rejected": int(bad.sum()),
    }
