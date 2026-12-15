#!/usr/bin/env bash
# One-command maturity level 5 validation on real public UT corrosion data.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
export PYTHONPATH="${ROOT}/backend:${PYTHONPATH:-}"
cd "${ROOT}/backend"
python3 -m app.maturity5
echo "Results: ${ROOT}/results/results.json"
echo "Figures: ${ROOT}/figures/"
