"""Configuration loader and project paths.

All thresholds live in ``config/wims_rules.yaml``. Code never hard-codes a
limit, so a rule change is a reviewed change to one file.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import pandas as pd
import yaml

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "wims_rules.yaml"
SQL_DIR = ROOT / "sql"
DATA_DIR = ROOT / "data"
RAW_DIR = DATA_DIR / "raw"
TRUTH_DIR = DATA_DIR / "ground_truth"
DB_PATH = DATA_DIR / "wims.sqlite"
REPORTS_DIR = ROOT / "reports"
FIG_DIR = REPORTS_DIR / "figures"
DOCS_DIR = ROOT / "docs"


@dataclass(frozen=True)
class Config:
    raw: dict[str, Any] = field(repr=False)

    # ---- study window -------------------------------------------------
    @property
    def start(self) -> pd.Timestamp:
        return pd.Timestamp(self.raw["study"]["start_date"])

    @property
    def end(self) -> pd.Timestamp:
        return pd.Timestamp(self.raw["study"]["end_date"])

    @property
    def as_of(self) -> pd.Timestamp:
        return pd.Timestamp(self.raw["study"]["as_of_date"])

    @property
    def go_live_onshore(self) -> pd.Timestamp:
        return pd.Timestamp(self.raw["study"]["wims_go_live_onshore"])

    @property
    def history_start(self) -> pd.Timestamp:
        return pd.Timestamp(self.raw["study"].get("history_start", self.raw["study"]["start_date"]))

    @property
    def seed(self) -> int:
        return int(self.raw["study"]["random_seed"])

    # ---- rule sections --------------------------------------------------
    @property
    def mawop(self) -> dict[str, float]:
        return self.raw["mawop"]

    @property
    def pressure(self) -> dict[str, float]:
        return self.raw["annulus_pressure"]

    @property
    def diagnostic(self) -> dict[str, float]:
        return self.raw["diagnostic_test"]

    @property
    def barrier_tests(self) -> dict[str, float]:
        return self.raw["barrier_tests"]

    @property
    def risk(self) -> dict[str, Any]:
        return self.raw["risk"]

    @property
    def categories(self) -> list[dict[str, str]]:
        return self.raw["integrity_categories"]

    def element_types(self) -> pd.DataFrame:
        rows = [
            {"element_type": k, "description": v[0], "default_envelope": v[1], "failure_severity": v[2]}
            for k, v in self.raw["element_types"].items()
        ]
        return pd.DataFrame(rows)

    def test_requirements(self) -> pd.DataFrame:
        rows = []
        for etype, spec in self.raw["test_requirements"].items():
            for loc in ("OFFSHORE", "ONSHORE"):
                rows.append(
                    {
                        "element_type": etype,
                        "location_type": loc,
                        "interval_days": int(spec[loc]),
                        "accept_liquid_ccmin": float(spec["liquid"]),
                        "accept_gas_scfmin": float(spec["gas"]),
                    }
                )
        return pd.DataFrame(rows)


@lru_cache(maxsize=4)
def load_config(path: str | Path = CONFIG_PATH) -> Config:
    with open(path, encoding="utf-8") as fh:
        return Config(yaml.safe_load(fh))
