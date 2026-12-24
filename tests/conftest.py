"""Shared fixtures: one synthetic build per test session (about 15 seconds)."""
from __future__ import annotations

import warnings
from pathlib import Path

import pandas as pd
import pytest

from wims.config import load_config
from wims.database import build_database, connect
from wims.generate import generate

warnings.filterwarnings("ignore", category=FutureWarning)


@pytest.fixture(scope="session")
def cfg():
    return load_config()


@pytest.fixture(scope="session")
def built(tmp_path_factory, cfg):
    """Generate seed-42 data, build the SQLite WIMS and return paths and a connection."""
    root: Path = tmp_path_factory.mktemp("wims")
    generate(cfg, root / "raw", root / "truth", seed=42)
    log = build_database(root / "wims.sqlite", root / "raw", cfg, reports_dir=root / "reports", verbose=False)
    con = connect(root / "wims.sqlite")
    yield {"root": root, "con": con, "log": log, "truth_dir": root / "truth", "raw": root / "raw",
           "dq_truth": pd.read_csv(root / "truth" / "dq_injections.csv")}
    con.close()
