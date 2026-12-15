"""Maturity level 5 validation: remaining-life / inspection prioritization on public UT corrosion data.

One-command entry point (from repo root or backend/):
  python -m app.maturity5

Claim (distinct from techinco-RBI and iran-yasa):
  Thickness forecast + remaining-life / health-index inspection prioritization on
  public ultrasonic corrosion monitoring series — NOT PHMSA incident RBI screening
  and NOT integrity-incident feature risk ranking.

Outputs:
  results/results.json
  results/data_manifest.json
  figures/fig_thickness_forecast.png
  figures/fig_prioritization_spearman.png
  figures/fig_external_mae.png
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from . import config
from .download_public import PUBLIC, ensure_datasets
from .services import corrosion

RESULTS_DIR = config.REPO / "results"
FIGURES_DIR = config.REPO / "figures"
SENSOR_MEAS_SIGMA = 0.0025  # mm — median within-day UT noise on primary set
DEFAULT_T_MIN_MARGIN = 0.05  # mm below observed minimum used as screening floor


def _bootstrap_mean_ci(values: list[float], n_boot: int = 1000, seed: int = 42) -> dict:
    a = np.asarray(values, dtype=float)
    if a.size == 0:
        return {"mean": None, "ci90": [None, None], "n": 0}
    rng = np.random.default_rng(seed)
    means = [float(rng.choice(a, size=a.size, replace=True).mean()) for _ in range(n_boot)]
    lo, hi = np.percentile(means, [5, 95])
    return {"mean": round(float(a.mean()), 6), "ci90": [round(float(lo), 6), round(float(hi), 6)], "n": int(a.size)}


def load_uniform_daily() -> pd.Series:
    path = PUBLIC / "UniformCorrosionExperiment_Ceit.json"
    raw = json.loads(path.read_text(encoding="utf-8"))
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "raw"} for r in raw])
    df["t"] = pd.to_datetime(df["Fecha"])
    df = df.sort_values("t")
    # Nominal 5 mm steel; thickness from temperature-corrected TOF ratio
    tof0 = float(df["tof_c"].iloc[:10].median())
    df["th"] = 5.0 * df["tof_c"] / tof0
    daily = df.groupby(df["t"].dt.floor("D"))["th"].median()
    daily.index = daily.index.date
    return daily


def load_harshlab_series(filename: str, asset_id: str) -> dict:
    path = PUBLIC / filename
    df = pd.read_excel(path)
    df = df[df["valid"] == True].copy()  # noqa: E712
    df["t"] = pd.to_datetime(df["timestamp"])
    df = df.sort_values("t")
    # Prefer daily median of backwall TOF thickness (mm)
    daily = df.groupby(df["t"].dt.floor("D"))["metrics_backwall_tof_mm"].median()
    daily.index = daily.index.date
    nominal = float(daily.iloc[:3].mean())
    t_min = float(daily.min() - DEFAULT_T_MIN_MARGIN)
    install = daily.index[0]
    hist = [(d, float(v)) for d, v in daily.items()]
    return {
        "asset_id": asset_id,
        "source": filename,
        "nominal": nominal,
        "t_min": t_min,
        "install": install,
        "history": hist,
        "n_days": len(hist),
    }


def series_from_daily(daily: pd.Series, asset_id: str, source: str) -> dict:
    nominal = float(daily.iloc[:3].mean())
    t_min = float(daily.min() - DEFAULT_T_MIN_MARGIN)
    install = daily.index[0]
    hist = [(d, float(v)) for d, v in daily.items()]
    return {
        "asset_id": asset_id,
        "source": source,
        "nominal": nominal,
        "t_min": t_min,
        "install": install,
        "history": hist,
        "n_days": len(hist),
    }


def forecast_backtest(
    series: dict,
    horizons_days: tuple[int, ...] = (7, 14, 30, 60),
    step_days: int = 1,
    meas_sigma: float = SENSOR_MEAS_SIGMA,
    min_history: int = 10,
) -> dict:
    """Rolling thickness forecast vs persistence and long-term linear baselines."""
    # Temporarily lower measurement sigma for fixed-sensor UT
    old = corrosion.MEAS_SIGMA
    corrosion.MEAS_SIGMA = meas_sigma
    try:
        hist = series["history"]
        out = {}
        for h in horizons_days:
            model_err, persist_err, lt_err, resid, cover_raw = [], [], [], [], []
            for i in range(min_history, len(hist)):
                if (hist[i][0].toordinal() - hist[0][0].toordinal()) % step_days != 0:
                    continue
                train = hist[:i]
                od, ov = train[-1]
                # find first point at least h days ahead
                tgt = next(((d, v) for d, v in hist[i:] if (d - od).days >= h), None)
                if tgt is None:
                    continue
                td, tv = tgt
                r = corrosion.analyze(
                    train, series["nominal"], series["t_min"], series["install"], asof=td
                )
                if not r.get("ok"):
                    continue
                dt = (td - od).days / 365.25
                pred = r["current_thickness_mm"] - r["corrosion_rate"] * dt
                sd = float(np.sqrt((r["rate_sigma"] * dt) ** 2 + meas_sigma**2))
                model_err.append(abs(pred - tv))
                persist_err.append(abs(ov - tv))
                resid.append(pred - tv)
                # LT-only baseline: (nominal - current) / age
                age = max((od - series["install"]).days / 365.25, 0.01)
                lt = max((series["nominal"] - ov) / age, 0.0)
                lt_pred = ov - lt * dt
                lt_err.append(abs(lt_pred - tv))
                cover_raw.append(abs(pred - tv) <= 1.645 * sd)
            if not model_err:
                out[str(h)] = {"n": 0}
                continue
            # Residual-calibrated 90% interval using empirical residual scale (honest uncertainty)
            resid_sd = float(np.std(resid, ddof=1)) if len(resid) > 2 else meas_sigma
            cover_cal = [abs(e) <= 1.645 * resid_sd for e in resid]
            out[str(h)] = {
                "horizon_days": h,
                "n": len(model_err),
                "mae_model_mm": _bootstrap_mean_ci(model_err),
                "mae_persistence_mm": _bootstrap_mean_ci(persist_err),
                "mae_lt_only_mm": _bootstrap_mean_ci(lt_err),
                "interval90_coverage_parametric": round(float(np.mean(cover_raw)), 4),
                "interval90_coverage_residual_calibrated": round(float(np.mean(cover_cal)), 4),
                "residual_sd_mm": round(resid_sd, 6),
                "beats_persistence": bool(np.mean(model_err) < np.mean(persist_err)),
                "beats_lt_only": bool(np.mean(model_err) < np.mean(lt_err)),
            }
        return out
    finally:
        corrosion.MEAS_SIGMA = old


def temporal_campaign_units(
    daily: pd.Series,
    nominal: float,
    t_min: float,
    install: date,
    min_history_days: int = 28,
    stride_days: int = 7,
    holdout_days: int = 45,
) -> list[dict]:
    """Expanding-prefix campaign states on one coupon (shared nominal/install/t_min).

    Each unit is the monitoring state at a cut date (all observations up to that date),
    with future days retained in `history` only for evaluation (evaluator cuts before scoring).
    Framed honestly as temporal campaign states, not separate plant assets.
    """
    full = [(d, float(v)) for d, v in daily.items()]
    units = []
    k = 0
    # Cut indices that leave enough future for holdout
    for i in range(min_history_days, len(full) - holdout_days, stride_days):
        # Provide history through end so evaluator can form train/future split
        units.append(
            {
                "asset_id": f"UNIFORM-T{k:02d}",
                "source": "zenodo-13897090-prefix",
                "nominal": nominal,
                "t_min": t_min,
                "install": install,
                "history": full[: i + holdout_days],
                "n_days": i + holdout_days,
                "eval_cut_index": i,
            }
        )
        k += 1
    return units


def prioritization_eval(
    units: list[dict],
    horizon_days: int = 45,
    min_history: int = 14,
    meas_sigma: float = SENSOR_MEAS_SIGMA,
) -> dict:
    """Inspection prioritization: predicted remaining wall / urgency vs realized future thickness.

    Short horizons (~14 d) are dominated by UT noise on these coupons (~0.11 mm/year), so the
    primary ranking target is remaining wall thickness at a longer horizon (default 45 d).
    """
    old = corrosion.MEAS_SIGMA
    corrosion.MEAS_SIGMA = meas_sigma
    try:
        pred_th, act_th, pred_loss, realized_loss, urg_rl, urg_hi, margins = (
            [],
            [],
            [],
            [],
            [],
            [],
            [],
        )
        rows = []
        hz_years = horizon_days / 365.25
        for u in units:
            hist = u["history"]
            if len(hist) < min_history + 5:
                continue
            if "eval_cut_index" in u:
                cut = int(u["eval_cut_index"])
            else:
                cut = max(min_history, len(hist) - max(5, int(horizon_days * 0.9)))
            train = hist[:cut]
            if len(train) < min_history:
                continue
            od, ov = train[-1]
            future = [(d, v) for d, v in hist[cut:] if 0 < (d - od).days <= horizon_days]
            if len(future) < 3:
                continue
            tv = float(future[-1][1])
            loss = float(ov - tv)
            r = corrosion.analyze(train, u["nominal"], u["t_min"], u["install"], asof=od)
            if not r.get("ok"):
                continue
            predicted_loss = float(r["corrosion_rate"] * hz_years)
            predicted_th = float(ov - predicted_loss)
            urg_rl_i = 1.0 / max(r["remaining_life_years"], 1e-3)
            urg_hi_i = 1.0 - float(r["health_index"])
            margin_future = tv - u["t_min"]
            pred_th.append(predicted_th)
            act_th.append(tv)
            pred_loss.append(predicted_loss)
            realized_loss.append(loss)
            urg_rl.append(urg_rl_i)
            urg_hi.append(urg_hi_i)
            margins.append(margin_future)
            rows.append(
                {
                    "asset_id": u["asset_id"],
                    "realized_loss_mm": round(loss, 5),
                    "predicted_loss_mm": round(predicted_loss, 5),
                    "predicted_thickness_mm": round(predicted_th, 5),
                    "actual_thickness_mm": round(tv, 5),
                    "future_margin_mm": round(margin_future, 5),
                    "urgency_rl": round(urg_rl_i, 5),
                    "urgency_hi": round(urg_hi_i, 5),
                    "corrosion_rate": r["corrosion_rate"],
                    "remaining_life_years": r["remaining_life_years"],
                    "health_index": r["health_index"],
                }
            )

        def _sp(x, y):
            if len(x) < 3:
                return {"spearman_rho": None, "p_value": None, "n": len(x)}
            rho, p = spearmanr(x, y)
            return {"spearman_rho": round(float(rho), 4), "p_value": float(p), "n": len(x)}

        # Lower future margin = higher inspection priority; urgency should anti-correlate with margin
        return {
            "horizon_days": horizon_days,
            "n_units_scored": len(rows),
            "ranking": {
                "predicted_vs_actual_thickness": _sp(pred_th, act_th),
                "predicted_vs_realized_loss": _sp(pred_loss, realized_loss),
                "rl_urgency_vs_future_margin": _sp(urg_rl, margins),
                "hi_urgency_vs_future_margin": _sp(urg_hi, margins),
            },
            "note": (
                "Primary ranking target is remaining wall thickness / margin at the horizon. "
                "rl/hi urgency should be negatively correlated with future margin (higher urgency → thinner remaining wall)."
            ),
            "rows": rows,
        }
    finally:
        corrosion.MEAS_SIGMA = old


def plot_forecast(primary_bt: dict, path: Path) -> None:
    hs, model, pers, lt = [], [], [], []
    for h, d in sorted(primary_bt.items(), key=lambda kv: int(kv[0])):
        if d.get("n", 0) == 0:
            continue
        hs.append(int(h))
        model.append(d["mae_model_mm"]["mean"])
        pers.append(d["mae_persistence_mm"]["mean"])
        lt.append(d["mae_lt_only_mm"]["mean"])
    fig, ax = plt.subplots(figsize=(7.2, 4.2))
    ax.plot(hs, model, "o-", label="Governing rate (LT/ST max)", color="#1f4e79")
    ax.plot(hs, pers, "s--", label="Persistence baseline", color="#c55a11")
    ax.plot(hs, lt, "^:", label="Long-term-only baseline", color="#548235")
    ax.set_xlabel("Forecast horizon (days)")
    ax.set_ylabel("MAE thickness (mm)")
    ax.set_title("Uniform corrosion UT — thickness forecast MAE")
    ax.legend(frameon=False)
    ax.grid(True, alpha=0.3)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def plot_prioritization(prio: dict, path: Path) -> None:
    rows = prio.get("rows") or []
    if not rows:
        return
    df = pd.DataFrame(rows)
    fig, axes = plt.subplots(1, 3, figsize=(10.8, 3.5))
    axes[0].scatter(df["predicted_thickness_mm"], df["actual_thickness_mm"], c="#1f4e79", alpha=0.8)
    lims = [
        min(df["predicted_thickness_mm"].min(), df["actual_thickness_mm"].min()),
        max(df["predicted_thickness_mm"].max(), df["actual_thickness_mm"].max()),
    ]
    axes[0].plot(lims, lims, "--", color="#888", lw=1)
    axes[0].set_xlabel("Predicted thickness (mm)")
    axes[0].set_ylabel("Actual thickness (mm)")
    axes[0].set_title("Remaining-wall ranking")
    axes[0].grid(True, alpha=0.3)

    axes[1].scatter(df["urgency_rl"], df["future_margin_mm"], c="#1f4e79", alpha=0.8)
    axes[1].set_xlabel("1 / remaining life")
    axes[1].set_ylabel("Future margin to t_min (mm)")
    axes[1].set_title("RL urgency vs margin")
    axes[1].grid(True, alpha=0.3)

    axes[2].scatter(df["urgency_hi"], df["future_margin_mm"], c="#1f4e79", alpha=0.8)
    axes[2].set_xlabel("1 − health index")
    axes[2].set_ylabel("Future margin to t_min (mm)")
    axes[2].set_title("Health urgency vs margin")
    axes[2].grid(True, alpha=0.3)

    fig.suptitle("Inspection prioritization on public UT campaigns", y=1.02)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160, bbox_inches="tight")
    plt.close(fig)


def plot_external(ext: dict, path: Path) -> None:
    labels, mae_m, mae_p = [], [], []
    for aid, bt in ext.items():
        # pick 14-day horizon if present else first
        key = "14" if "14" in bt else next(iter(bt), None)
        if key is None or bt[key].get("n", 0) == 0:
            continue
        labels.append(aid)
        mae_m.append(bt[key]["mae_model_mm"]["mean"])
        mae_p.append(bt[key]["mae_persistence_mm"]["mean"])
    if not labels:
        return
    x = np.arange(len(labels))
    w = 0.35
    fig, ax = plt.subplots(figsize=(7.2, 4.0))
    ax.bar(x - w / 2, mae_m, w, label="Model", color="#1f4e79")
    ax.bar(x + w / 2, mae_p, w, label="Persistence", color="#c55a11")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=15)
    ax.set_ylabel("MAE (mm) @ 14-day horizon")
    ax.set_title("External HarshLab backwall-TOF thickness forecast")
    ax.legend(frameon=False)
    ax.grid(True, axis="y", alpha=0.3)
    fig.tight_layout()
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=160)
    plt.close(fig)


def run() -> dict:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    FIGURES_DIR.mkdir(parents=True, exist_ok=True)
    manifest = ensure_datasets()

    daily = load_uniform_daily()
    primary = series_from_daily(daily, "UNIFORM-S355", "zenodo-13897090")
    primary_bt = forecast_backtest(primary)

    v212 = load_harshlab_series("Harshlab_V212_2mm_0p7mm_pit_evolution.xlsx", "HARSHLAB-V212")
    v116 = load_harshlab_series("Harshlab_V116_1mm_0p5mm_pit_evolution.xlsx", "HARSHLAB-V116")
    external_bt = {
        v212["asset_id"]: forecast_backtest(v212, horizons_days=(7, 14, 30)),
        v116["asset_id"]: forecast_backtest(v116, horizons_days=(7, 14, 30)),
    }

    campaigns = temporal_campaign_units(
        daily,
        nominal=primary["nominal"],
        t_min=primary["t_min"],
        install=primary["install"],
        min_history_days=28,
        stride_days=7,
        holdout_days=45,
    )
    # Portfolio: temporal campaigns on primary + two independent HarshLab series
    portfolio = campaigns + [v212, v116]
    prio = prioritization_eval(portfolio, horizon_days=45)

    # Chronological expanding-window hold-out on the last 30% of primary days
    cut = int(0.7 * len(primary["history"]))
    test_pts = primary["history"][cut:]
    old = corrosion.MEAS_SIGMA
    corrosion.MEAS_SIGMA = SENSOR_MEAS_SIGMA
    hold_errs = []
    for td, tv in test_pts[::3]:
        train_hist = [p for p in primary["history"] if p[0] < td]
        if len(train_hist) < 10:
            continue
        r = corrosion.analyze(
            train_hist, primary["nominal"], primary["t_min"], primary["install"], asof=td
        )
        if not r.get("ok"):
            continue
        od = train_hist[-1][0]
        dt = (td - od).days / 365.25
        pred = r["current_thickness_mm"] - r["corrosion_rate"] * dt
        hold_errs.append(abs(pred - tv))
    corrosion.MEAS_SIGMA = old
    chronological = {
        "train_frac": 0.7,
        "n_eval": len(hold_errs),
        "mae_mm": _bootstrap_mean_ci(hold_errs),
    }

    fig_forecast = FIGURES_DIR / "fig_thickness_forecast.png"
    fig_prio = FIGURES_DIR / "fig_prioritization_spearman.png"
    fig_ext = FIGURES_DIR / "fig_external_mae.png"
    plot_forecast(primary_bt, fig_forecast)
    plot_prioritization(prio, fig_prio)
    plot_external(external_bt, fig_ext)

    # Headline metrics
    h14 = primary_bt.get("14", {})
    results = {
        "product_slug": "corrosion-60ta",
        "maturity_level": 5,
        "claim": (
            "Validated prototype for ultrasonic thickness forecast and remaining-life / "
            "health-index inspection prioritization on public CEIT corrosion monitoring data. "
            "Not plant deployment, not API 581 conformance, not PHMSA incident RBI screening."
        ),
        "mutex": {
            "vs_techinco_RBI": "Different dataset and claim: thickness/remaining-life UT screening, not RBI risk-matrix on integrity incident tables.",
            "vs_iran_yasa": "Different dataset and claim: CEIT UT remaining-life prioritization, not risk-ranked inspection planning on PHMSA/NDE incident features.",
        },
        "run_utc": datetime.now(timezone.utc).isoformat(),
        "measurement_sigma_mm_sensor": SENSOR_MEAS_SIGMA,
        "datasets": manifest["datasets"],
        "primary": {
            "asset_id": primary["asset_id"],
            "n_days": primary["n_days"],
            "nominal_mm": primary["nominal"],
            "t_min_mm": primary["t_min"],
            "thickness_start_mm": primary["history"][0][1],
            "thickness_end_mm": primary["history"][-1][1],
            "forecast_backtest": primary_bt,
            "chronological_holdout": chronological,
        },
        "external": external_bt,
        "prioritization": {
            "n_campaign_windows": len(campaigns),
            "evaluation": prio,
        },
        "figures": [
            str(fig_forecast.relative_to(config.REPO)),
            str(fig_prio.relative_to(config.REPO)),
            str(fig_ext.relative_to(config.REPO)),
        ],
        "headline": {
            "primary_14d_mae_model_mm": h14.get("mae_model_mm"),
            "primary_14d_mae_persistence_mm": h14.get("mae_persistence_mm"),
            "primary_14d_beats_persistence": h14.get("beats_persistence"),
            "primary_14d_interval90_coverage_parametric": h14.get("interval90_coverage_parametric"),
            "primary_14d_interval90_coverage_calibrated": h14.get(
                "interval90_coverage_residual_calibrated"
            ),
            "prioritization_spearman_predicted_vs_actual_thickness": (prio.get("ranking") or {}).get(
                "predicted_vs_actual_thickness"
            ),
            "prioritization_spearman_rl_vs_margin": (prio.get("ranking") or {}).get(
                "rl_urgency_vs_future_margin"
            ),
            "prioritization_spearman_hi_vs_margin": (prio.get("ranking") or {}).get(
                "hi_urgency_vs_future_margin"
            ),
        },
        "limits": [
            "Public datasets are coastal/field coupon or prepitted plate UT monitors — not multi-CML plant piping portfolios.",
            "Remaining-life uses a screening t_min = observed_min − 0.05 mm; not code-minimum wall from design drawings.",
            "Temporal campaign windows are segments of one coupon; ranking metrics are software-methods evidence, not fleet deployment KPIs.",
            "Default product MEAS_SIGMA=0.25 mm targets manual UT; this study uses sensor-calibrated 0.0025 mm for fixed nodes.",
            "No closed-loop inspection scheduling or certified API 580/581 conformance is claimed.",
        ],
    }
    out = RESULTS_DIR / "results.json"
    out.write_text(json.dumps(results, indent=2, default=str), encoding="utf-8")
    print(json.dumps(results["headline"], indent=2))
    print(f"Wrote {out}")
    return results


def main():
    run()


if __name__ == "__main__":
    main()
