"""بک‌تست مدل خوردگی روی داده حسگر واقعی Zenodo 13897090 (CC-BY-4.0).

دانلود: https://zenodo.org/records/13897090 → data/public/UniformCorrosionExperiment_Ceit.json
اجرا:   python -m app.validate_public [step_days]
ضخامت از TOF تصحیح‌شده با دما: th = 5mm × tof_c / tof_c(ابتدا)؛ ضخامت اولیه ۵mm فرض شده است.
"""
import json
import sys

import numpy as np
import pandas as pd

from . import config
from .services import corrosion


def main(step=7, horizons=(14, 30, 60)):
    raw = json.load(open(config.DATA_DIR / "public" / "UniformCorrosionExperiment_Ceit.json"))
    df = pd.DataFrame([{k: v for k, v in r.items() if k != "raw"} for r in raw])
    df["t"] = pd.to_datetime(df["Fecha"])
    df = df.sort_values("t")
    df["th"] = 5.0 * df["tof_c"] / df["tof_c"].iloc[:10].median()
    daily = df.groupby(df["t"].dt.floor("D"))["th"].median()
    ins = daily[((daily.index - daily.index[0]).days % step) == 0]
    hist = [(d.date(), v) for d, v in ins.items()]
    for h in horizons:
        e, nv, cv = [], [], []
        for i in range(4, len(hist)):
            o, od = hist[:i], hist[i - 1][0]
            tgt = [(d, v) for d, v in hist[i:] if (d - od).days >= h]
            if not tgt:
                continue
            td, tv = tgt[0]
            r = corrosion.analyze(o, 5.0, 4.0, hist[0][0], asof=td)
            dt = (td - od).days / 365.25
            pred = r["current_thickness_mm"] - r["corrosion_rate"] * dt
            sd = np.sqrt((r["rate_sigma"] * dt) ** 2 + corrosion.MEAS_SIGMA ** 2)
            e.append(abs(pred - tv)); nv.append(abs(o[-1][1] - tv)); cv.append(abs(pred - tv) <= 1.645 * sd)
        if e:
            print(f"افق {h} روز: n={len(e)} MAE مدل={np.mean(e):.4f} mm | خط پایه={np.mean(nv):.4f} mm | پوشش بازه ۹۰٪={np.mean(cv):.2f}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 7)
