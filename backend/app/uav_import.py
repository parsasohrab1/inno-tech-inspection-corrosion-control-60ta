"""واردکردن مجموعه‌داده «A Dataset for Corrosion Defects in Pipelines» (Zenodo 10809418، CC-BY-4.0).

ماهیت داده: ۲ نقشه شبکه لوله × ۳ سطح (simple/average/advanced) × ۲۰۰ نمونه = ۱۲۰۰ سناریوی شبیه‌سازی‌شده
از مختصات هسته‌های آغازین (seeds) و نقاط عیب (defects) خوردگی برای مسیریابی پهپاد. **تصویر یا عکس واقعی نیست.**

اجرا:  python -m app.uav_import [--download] [مسیر data.zip]
فایل zip فقط خوانده می‌شود (استخراج/اجرای کد داخل آن انجام نمی‌شود).
"""
from __future__ import annotations

import csv
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

import numpy as np

from . import config
from .db import connect, init_db

URL = "https://zenodo.org/api/records/10809418/files/data.zip/content"
DEFAULT_ZIP = config.DATA_DIR / "public" / "drone" / "data.zip"
LEVEL_FA = {"simple": "ساده", "average": "متوسط", "advanced": "پیشرفته"}
SOURCE = "Zenodo 10809418 (CC-BY-4.0)"


def _rows(z: zipfile.ZipFile, name: str) -> list[list[int]]:
    r = csv.reader(io.StringIO(z.read(name).decode("utf-8-sig")))
    next(r, None)
    return [[int(row[0]), int(row[1])] for row in r if len(row) >= 2]


def describe(level: str, n_seeds: int, n_def: int, spread: float, density: float) -> str:
    return (f"سناریوی انتشار خوردگی روی شبکه لوله (سطح {LEVEL_FA[level]}): {n_seeds} هسته آغازین و {n_def} نقطه عیب؛ "
            f"میانگین فاصله عیوب تا نزدیک‌ترین هسته {spread:.0f} پیکسل، تراکم عیب {density:.1f}٪ نقاط شبکه. "
            "داده شبیه‌سازی‌شده برای برنامه‌ریزی مسیر پایش پهپاد است (نه عکس واقعی).")


def import_zip(path: Path, verbose: bool = True) -> dict:
    init_db()
    conn = connect()
    try:
        with zipfile.ZipFile(path) as z:
            names = set(z.namelist())
            n_inst = 0
            for m in ("map#1", "map#2"):
                nw = _rows(z, f"data/{m}/{m}_model_nwloc.csv")
                conn.execute("INSERT OR REPLACE INTO uav_network VALUES(?,?,?,?)", (m, len(nw), json.dumps(nw), SOURCE))
                for lv in ("simple", "average", "advanced"):
                    for i in range(1, 201):
                        base = f"data/{m}/{lv}/instance{i}/instance{i}_"
                        if base + "defects.csv" not in names:
                            continue
                        d, s = _rows(z, base + "defects.csv"), _rows(z, base + "seeds.csv")
                        if d and s:
                            dd = np.linalg.norm(np.array(d)[:, None, :] - np.array(s)[None, :, :], axis=2).min(axis=1)
                            spread = float(dd.mean())
                        else:
                            spread = 0.0
                        dens = len(d) / len(nw) * 100
                        conn.execute("INSERT OR REPLACE INTO uav_instances VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                     (f"{m}/{lv}/{i}", m, lv, i, len(s), len(d), round(spread, 2), round(dens, 2),
                                      describe(lv, len(s), len(d), spread, dens), json.dumps(s), json.dumps(d)))
                        n_inst += 1
        conn.commit()
    finally:
        conn.close()
    if verbose:
        print(f"[uav] imported {n_inst} instances")
    return {"instances": n_inst}


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    path = Path(args[0]) if args else DEFAULT_ZIP
    if "--download" in sys.argv:
        path.parent.mkdir(parents=True, exist_ok=True)
        print(f"downloading {URL} -> {path} (≈3MB, CC-BY-4.0)")
        urllib.request.urlretrieve(URL, path)
    if not path.exists():
        raise SystemExit(f"فایل یافت نشد: {path} — با --download دریافت کنید")
    import_zip(path)


if __name__ == "__main__":
    main()
