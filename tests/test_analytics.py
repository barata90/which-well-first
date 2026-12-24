"""Statistical building blocks behave as documented."""
from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from wims import analytics as A
from wims.rules import poisson_rate_ci


def _series(ps=1200.0, tau=8.0, noise=4.0, bleeds=(60, 120), n=180, seed=0, onset=0):
    """Daily annulus pressure building towards ps (time constant tau) from day `onset`; bleeds to ~0.

    The model assumes one source regime inside the fitting window, which is why the screen uses
    trailing windows on real series.
    """
    rng = np.random.default_rng(seed)
    days = pd.date_range("2024-01-01", periods=n, freq="D")
    p, out, bl = 0.0, [], []
    for d in range(n):
        if d >= onset:
            p = p + (ps - p) * (1 - math.exp(-1 / tau))
        out.append(p + rng.normal(0, noise))
        if d in bleeds:
            bl.append({"bleed_date": days[d], "end_psi": 2.0})
            p = 2.0
    s = pd.DataFrame({"reading_date": days, "pressure_psi": out, "wellhead_temp_f": 150 + rng.normal(0, 1, n),
                      "thp_psi": 2000 + rng.normal(0, 20, n)})
    return s, pd.DataFrame(bl)


def test_buildup_model_recovers_source_pressure_and_time_constant():
    s, b = _series()
    fit = A.fit_buildup(A.buildup_pairs(s, b), step=1, min_pairs=45)
    assert fit["ps_hat"] == pytest.approx(1200, rel=0.03)
    assert fit["tau_hat"] == pytest.approx(8.0, rel=0.15)
    assert A._flag(fit, "B") == "REBUILD"


def test_flat_noisy_pressure_is_not_called_scp():
    """Errors in variables: plain least squares would see phi near -1 on pure noise around a constant."""
    rng = np.random.default_rng(1)
    days = pd.date_range("2024-01-01", periods=120, freq="D")
    s = pd.DataFrame({"reading_date": days, "pressure_psi": 1150 + rng.normal(0, 12, 120),
                      "wellhead_temp_f": 150 + rng.normal(0, 1, 120), "thp_psi": 2000 + rng.normal(0, 20, 120)})
    pairs = A.buildup_pairs(s, pd.DataFrame(columns=["bleed_date", "end_psi"]))
    fit = A.fit_buildup(pairs, step=1, min_pairs=45)
    assert A._flag(fit, "B") is None
    use = pairs.dropna()
    X = np.column_stack([np.ones(len(use)), use["p0"], use["dT"], use["dTHP"]])
    beta = np.linalg.lstsq(X, use["dp"], rcond=None)[0]
    assert beta[1] < -0.8  # what naive OLS would have concluded


def test_poisson_ci_known_values():
    lo, hi = poisson_rate_ci(np.array([0.0, 10.0]), np.array([1.0, 1.0]))
    assert lo[0] == 0 and hi[0] == pytest.approx(3.689, abs=1e-3)
    assert lo[1] == pytest.approx(4.795, abs=1e-3) and hi[1] == pytest.approx(18.390, abs=1e-3)


def test_reliability_lifecycles_are_consistent(built, cfg):
    life = A.element_lifecycles(built["con"], cfg)
    assert (life["lower"] >= life["entry"] - 1e-9).all()
    ev = life[life["event"] == 1]
    assert (ev["upper"] > ev["lower"]).all()
    assert np.isinf(life.loc[life["event"] == 0, "upper"]).all()


def test_scp_screen_has_no_false_positive_on_seed_42(built, cfg):
    con = built["con"]
    scr = A.scp_screen(con, cfg)
    truth = pd.read_csv(built["truth_dir"] / "annulus_truth.csv")
    table, _ = A.compare_scp_methods(scr, A.diagnostic_summary(con), truth)
    model = table.set_index("method").loc["SCADA build-up model"]
    assert model["FP"] == 0 and model["recall"] >= 0.8
