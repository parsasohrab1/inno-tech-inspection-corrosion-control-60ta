"""Tests for maturity level 5 public-data validation helpers."""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pytest

from app.maturity5 import (
    SENSOR_MEAS_SIGMA,
    _bootstrap_mean_ci,
    forecast_backtest,
    prioritization_eval,
    series_from_daily,
    temporal_campaign_units,
)
import pandas as pd


def _synthetic_daily(n=80, rate_mm_per_year=0.12, noise=0.0015, seed=0):
    rng = np.random.default_rng(seed)
    start = date(2022, 1, 1)
    idx = [start + timedelta(days=i) for i in range(n)]
    th0 = 5.0
    vals = [th0 - rate_mm_per_year * (i / 365.25) + rng.normal(0, noise) for i in range(n)]
    return pd.Series(vals, index=idx)


def test_bootstrap_ci_basic():
    r = _bootstrap_mean_ci([0.1, 0.2, 0.15, 0.12])
    assert r["n"] == 4 and r["ci90"][0] <= r["mean"] <= r["ci90"][1]


def test_forecast_backtest_beats_persistence_on_clear_trend():
    daily = _synthetic_daily()
    series = series_from_daily(daily, "SYN", "synthetic")
    bt = forecast_backtest(series, horizons_days=(14, 30), meas_sigma=SENSOR_MEAS_SIGMA, min_history=15)
    assert bt["14"]["n"] > 10
    assert bt["14"]["beats_persistence"] is True
    assert bt["14"]["mae_model_mm"]["mean"] < bt["14"]["mae_persistence_mm"]["mean"]


def test_prioritization_thickness_ranking_positive():
    daily = _synthetic_daily(n=100, rate_mm_per_year=0.2)
    series = series_from_daily(daily, "SYN", "synthetic")
    units = temporal_campaign_units(
        daily,
        nominal=series["nominal"],
        t_min=series["t_min"],
        install=series["install"],
        min_history_days=20,
        stride_days=5,
        holdout_days=30,
    )
    assert len(units) >= 5
    prio = prioritization_eval(units, horizon_days=30, min_history=15)
    rho = prio["ranking"]["predicted_vs_actual_thickness"]["spearman_rho"]
    assert rho is not None and rho > 0.5


@pytest.mark.integration
def test_real_public_results_exist_after_run():
    from pathlib import Path
    from app import config

    results = config.REPO / "results" / "results.json"
    if not results.exists():
        pytest.skip("results.json not generated yet; run python -m app.maturity5")
    import json

    data = json.loads(results.read_text())
    assert data["maturity_level"] == 5
    assert data["headline"]["primary_14d_beats_persistence"] is True
    assert data["headline"]["prioritization_spearman_predicted_vs_actual_thickness"]["spearman_rho"] > 0.5
