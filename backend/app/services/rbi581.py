"""RBI کمّی — ساختار محاسبه API 581 (Pf = gff × Df × FMS ؛ ریسک = Pf × CoF) با جداول پارامتریک.

⚠ این ماژول **گواهی‌شده/منطبق بر API 581 نیست**. جداول رسمی API 581 (فراوانی عمومی خرابی، ضرایب آسیب Df، پیامدها) دارای مجوز هستند و
در اینجا با مقادیر نماینده/پارامتریک جایگزین شده‌اند. پیش از استفاده تصمیم‌گیری، جداول باید با نسخه مجاز جایگزین شوند:
فایل `data/config/rbi581_tables.json` (در صورت وجود) مقادیر پیش‌فرض را override می‌کند. خروجی باید توسط کارشناس RBI تأیید شود.

ساختار منطبق با API 581 Part 2/3: Art = max(1 − (t_rd − Cr·age)/(t_min + CA), 0) ؛ Df(Art, اثربخشی بازرسی)؛ دسته‌بندی Pf از Df؛
دسته‌بندی پیامد از مساحت (A..E)؛ ماتریس ریسک ۵×۵.
"""
from __future__ import annotations

import json
import math
from datetime import date

import numpy as np

from .. import config
from . import corrosion

# ---- جداول پیش‌فرض (نماینده، نه مقادیر رسمی API) ----
DEFAULTS = {
    "gff_per_year": {"Vessel": 3.06e-5, "Column": 3.06e-5, "Heat Exchanger": 3.06e-5, "Pipeline": 3.0e-5,
                     "Storage Tank": 1.8e-4, "Pump": 2.6e-4, "Compressor": 2.6e-4},
    "fms": 1.0,
    "df_thin_table": [[0.0, 1], [0.05, 1.5], [0.1, 3], [0.15, 6], [0.2, 12], [0.25, 25], [0.3, 50], [0.35, 90],
                      [0.4, 150], [0.5, 400], [0.6, 900], [0.8, 2500], [1.0, 5000]],
    "inspection_effectiveness_factor": {"A": 0.35, "B": 0.5, "C": 0.7, "D": 0.9, "E": 1.0},
    "pf_category_df_edges": [2, 20, 100, 1000],
    "cof_area_edges_ft2": [100, 1000, 3000, 10000],
    "ref_area_ft2": {"Acid Gas": 6000, "Natural Gas": 4500, "Hydrocarbon": 3500, "Crude Oil": 2200, "Steam": 800, "Water": 150, "Cooling Water": 100},
    "inventory_factor": {"Vessel": 1.0, "Column": 1.4, "Heat Exchanger": 0.6, "Pipeline": 0.8, "Storage Tank": 2.2, "Pump": 0.2, "Compressor": 0.4},
    "cost_per_ft2": 180.0,
    "production_loss_per_day": {"1": 5000, "2": 15000, "3": 40000, "4": 90000, "5": 200000},
    "outage_days_by_cof_cat": {"A": 1, "B": 4, "C": 12, "D": 30, "E": 75},
    "target_risk_per_year": 8000.0,
    "currency": "USD-معادل (پارامتریک)",
}
TABLE_FILE = config.DATA_DIR / "config" / "rbi581_tables.json"


def tables() -> dict:
    t = dict(DEFAULTS)
    if TABLE_FILE.exists():
        t.update(json.loads(TABLE_FILE.read_text(encoding="utf-8")))
    return t


def _interp_log(table, x):
    xs = [p[0] for p in table]
    ys = [math.log(p[1]) for p in table]
    return math.exp(float(np.interp(x, xs, ys)))


def art(t_rd: float, rate: float, age_years: float, t_min: float, ca: float) -> float:
    return max(1 - (t_rd - rate * age_years) / max(t_min + ca, 1e-6), 0.0)


def df_thinning(art_v: float, eff: str, n_insp: int, T: dict) -> float:
    base = _interp_log(T["df_thin_table"], min(art_v, 1.0))
    f = T["inspection_effectiveness_factor"].get(eff, 1.0) ** min(max(n_insp, 0), 3) if n_insp else 1.0
    return max(base * f, 1.0)


def pf_category(df: float, T: dict) -> int:
    return 1 + sum(df > e for e in T["pf_category_df_edges"])


def cof_category(area_ft2: float, T: dict) -> str:
    return "ABCDE"[sum(area_ft2 > e for e in T["cof_area_edges_ft2"])]


RISK_CLASS = {2: "Low", 3: "Low", 4: "Low", 5: "Medium", 6: "Medium", 7: "Medium-High", 8: "Medium-High", 9: "High", 10: "High"}


def risk_class(pf_cat: int, cof_cat: str) -> str:
    return RISK_CLASS[pf_cat + "ABCDE".index(cof_cat) + 1]


def consequence(eq: dict, T: dict) -> dict:
    ref = T["ref_area_ft2"].get(eq["fluid"], 1000)
    inv = T["inventory_factor"].get(eq["equipment_type"], 1.0)
    pf = 1 + min(float(eq.get("design_pressure_bar") or 0), 150) / 60
    area = ref * inv * pf
    cat = cof_category(area, T)
    outage = T["outage_days_by_cof_cat"][cat]
    loss = T["production_loss_per_day"].get(str(int(eq.get("criticality") or 3)), 40000)
    cost = area * T["cost_per_ft2"] + outage * loss
    return {"area_ft2": round(area, 0), "cof_category": cat, "financial": round(cost, 0), "outage_days": outage}


def assess(eq: dict, history: list[tuple], n_insp: int, rate: float, effectiveness: str = "C", asof: date | None = None,
           horizon_years: int = 10) -> dict | None:
    """ارزیابی کمّی یک تجهیز؛ rate = نرخ خوردگی حاکم (mm/y) از ماژول M2."""
    T = tables()
    asof = asof or date.today()
    if not history:
        return None
    pts = sorted((corrosion._d(d), float(v)) for d, v in history)
    last_d, t_rd = pts[-1]
    ca = float(eq.get("corrosion_allowance_mm") or 1.5)
    t_min, install = float(eq["min_required_thickness_mm"]), corrosion._d(eq["install_date"])
    base_age = max((asof - last_d).days / 365.25, 0)
    gff = T["gff_per_year"].get(eq["equipment_type"], 3e-5)
    coc = consequence(eq, T)

    def at(dt: float) -> dict:
        a = art(t_rd, rate, base_age + dt, t_min, ca)
        # Art در API بر مبنای زمان از آخرین بازرسی است؛ اینجا با نرخ حاکم تصحیح می‌شود
        df = df_thinning(a, effectiveness, n_insp, T)
        pf = gff * df * T["fms"]
        return {"years": dt, "art": round(a, 3), "df": round(df, 2), "pf": pf, "pf_category": pf_category(df, T),
                "risk_per_year": round(pf * coc["financial"], 2)}

    curve = [at(y) for y in range(0, horizon_years + 1)]
    now = curve[0]
    target = T["target_risk_per_year"]
    t_target = next((c["years"] for c in curve if c["risk_per_year"] >= target), None)
    return {"equipment_id": eq["equipment_id"], "tag": eq["tag"], "level": "Level 1 پارامتریک (غیرگواهی‌شده)",
            "inspection_effectiveness": effectiveness, "n_inspections": n_insp, "gff_per_year": gff, "fms": T["fms"],
            "thinning": {"art": now["art"], "df": now["df"], "corrosion_rate": round(rate, 4), "t_rd": round(t_rd, 3), "t_min": t_min, "ca": ca},
            "pf": now["pf"], "pf_category": now["pf_category"], "consequence": coc,
            "risk_per_year": now["risk_per_year"], "risk_class": risk_class(now["pf_category"], coc["cof_category"]),
            "currency": T["currency"], "target_risk_per_year": target, "years_to_target_risk": t_target,
            "recommended_inspection_within_years": (max(t_target - 1, 0.25) if t_target is not None else None), "curve": curve,
            "requires_expert_review": True,
            "disclaimer": "جداول پارامتریک؛ منطبق بر API 581 گواهی‌شده نیست. جداول رسمی را در data/config/rbi581_tables.json قرار دهید."}
