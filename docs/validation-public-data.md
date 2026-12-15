# Public-data validation (maturity level 5)

**Reproduce:** `bash scripts/run_maturity5.sh` or `cd backend && python -m app.maturity5`

## Datasets

| Role | Source | Licence | File | SHA-256 (prefix) |
|---|---|---|---|---|
| Primary | [Zenodo 13897090](https://doi.org/10.5281/zenodo.13897090) coastal S355 UT | CC-BY-4.0 | `UniformCorrosionExperiment_Ceit.json` | `87033b35…` |
| External | [Zenodo 22673386](https://doi.org/10.5281/zenodo.22673386) HarshLab V212/V116 | CC-BY-4.0 | `Harshlab_V212_*.xlsx`, `Harshlab_V116_*.xlsx` | see `results/data_manifest.json` |

**Mutex:** CEIT ultrasonic thickness / backwall TOF series only — **not** PHMSA incident tables (sibling products).

## Headline results (from last local run of `results/results.json`)

- Primary 14-day thickness MAE **0.0053 mm** (90% bootstrap CI ≈ 0.0046–0.0058, n=116) vs persistence **0.0067 mm** — model beats baseline.
- Residual-calibrated 90% interval coverage ≈ **0.87** (parametric sensor-σ coverage alone under-covers ≈0.49 — reported honestly).
- Chronological expanding hold-out MAE ≈ **0.0017 mm** (n=14).
- Inspection prioritization (45-day horizon, expanding prefixes + HarshLab): predicted vs actual remaining-wall Spearman **ρ≈0.78**; RL/HI urgency vs future margin **ρ≈−0.62 / −0.68** (higher urgency → thinner remaining wall).
- HarshLab short-horizon MAE does **not** beat persistence — external transfer is weaker under local pitting dynamics.

## Limits

- Laboratory / field coupon monitors with nearly uniform or prepitted corrosion — **not** multi-CML industrial piping portfolios.
- Screening `t_min` = observed minimum − 0.05 mm (not design code minimum wall).
- Sensor measurement σ = 0.0025 mm for this study; product default 0.25 mm targets manual UT.
- No plant deployment, closed-loop scheduling, or certified API 580/581 conformance.
