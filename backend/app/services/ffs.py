"""FFS (غربالگری سطح ۱/۲ شبیه API 579-1 Part 4/5) و ارزیابی CUI (امتیازدهی).

⚠ ابزار **غربالگری** است و جایگزین ارزیابی FFS گواهی‌شده توسط مهندس صلاحیت‌دار نیست. معادلات: Folias (Part 5 Level 2):
λ = 1.285·s/√(D·t_c) ، M_t = √(1 + 0.48·λ²) ، R_t = (t_mm − FCA)/t_c ، RSF = R_t / (1 − (1 − R_t)/M_t) ؛ پذیرش: RSF ≥ RSF_a (۰٫۹).
MAWP کاهش‌یافته = MAWP × RSF/RSF_a. هندسه عیب (s) باید از بازرسی واقعی ارائه شود؛ مقدار پیش‌فرض فرض محافظه‌کارانه و علامت‌گذاری می‌شود.
"""
from __future__ import annotations

import math

DEFAULT_D_MM = {"Vessel": 1800, "Column": 2400, "Heat Exchanger": 900, "Pipeline": 400, "Storage Tank": 12000, "Pump": 300, "Compressor": 400}
RSFA = 0.90


def rsf_local(t_mm: float, t_c: float, fca: float, s: float, d: float) -> dict:
    rt = max(min((t_mm - fca) / max(t_c, 1e-6), 1.0), 0.0)
    lam = 1.285 * s / math.sqrt(max(d * t_c, 1e-6))
    mt = math.sqrt(1 + 0.48 * lam ** 2) if lam <= 9 else math.sqrt(1 + 0.48 * 81)
    denom = 1 - (1 - rt) / mt
    rsf = rt / denom if denom > 1e-9 else 0.0
    return {"rt": round(rt, 4), "lambda": round(lam, 3), "mt": round(mt, 3), "rsf": round(min(rsf, 1.0), 4)}


def assess(eq: dict, t_mm: float, t_mean: float, rate: float, s_mm: float | None = None, fca_mm: float | None = None,
           mawp_bar: float | None = None, d_mm: float | None = None, life_years: float = 5.0) -> dict:
    t_min = float(eq["min_required_thickness_mm"])
    fca = float(fca_mm if fca_mm is not None else (eq.get("corrosion_allowance_mm") or 0.0))
    D = float(d_mm or eq.get("diameter_mm") or DEFAULT_D_MM.get(eq["equipment_type"], 1000))
    mawp = float(mawp_bar or eq.get("mawp_bar") or eq.get("design_pressure_bar") or 0)
    assumed = []
    if s_mm is None:
        s_mm = 100.0
        assumed.append("طول محوری عیب (s) ارائه نشد؛ مقدار محافظه‌کارانه ۱۰۰ mm فرض شد")
    if d_mm is None and not eq.get("diameter_mm"):
        assumed.append(f"قطر داخلی ارائه نشد؛ مقدار پیش‌فرض نوع تجهیز ({D:.0f} mm) فرض شد")
    t_c = max(t_mean - fca, t_mm - fca, 0.1)
    future_fca = rate * life_years

    # بررسی تلفات عمومی (Part 4 Level 1): ضخامت میانگین منهای FCA آینده در برابر t_min
    gml_ok = (t_mean - future_fca) >= t_min
    # بررسی سطح ۱ عیب موضعی: محدودیت‌های حداقل ضخامت باقیمانده
    lvl1_floor = max(0.2 * t_min, 2.5)
    lvl1_ok = (t_mm - fca) >= lvl1_floor
    r = rsf_local(t_mm, t_c, fca, s_mm, D)
    accept_now = lvl1_ok and r["rsf"] >= RSFA
    mawp_r = mawp * min(r["rsf"] / RSFA, 1.0) if mawp else None

    # عمر باقیمانده عیب: تا زمانی که RSF ≥ RSFa
    life = None
    if rate > 1e-6:
        y = 0.0
        while y <= 50:
            tt = t_mm - rate * y
            rr = rsf_local(tt, t_c, fca, s_mm, D)
            if (tt - fca) < lvl1_floor or rr["rsf"] < RSFA:
                life = round(y, 2)
                break
            y += 0.25
    else:
        life = 50.0
    verdict = "پذیرفتنی" if accept_now and gml_ok else "پذیرفتنی با کاهش MAWP/پایش" if accept_now or (lvl1_ok and r["rsf"] > 0.6) else "غیرقابل‌پذیرش — ارزیابی Level 2/3 یا ترمیم"
    return {"standard_ref": "API 579-1 Part 4/5 (غربالگری)", "inputs": {"t_mm": round(t_mm, 3), "t_mean": round(t_mean, 3), "t_min": t_min, "fca": fca, "s_mm": s_mm,
                                                                        "D_mm": D, "mawp_bar": mawp, "corrosion_rate": round(rate, 4), "life_years": life_years},
            "general_metal_loss": {"acceptable": bool(gml_ok), "t_mean_after_future_loss": round(t_mean - future_fca, 3)},
            "local_thin_area": {**r, "rsf_allowable": RSFA, "level1_floor_mm": round(lvl1_floor, 2), "level1_ok": bool(lvl1_ok), "acceptable": bool(accept_now)},
            "mawp_reduced_bar": round(mawp_r, 2) if mawp_r is not None else None, "remaining_life_years": life, "verdict": verdict,
            "assumptions": assumed, "requires_expert_review": True,
            "disclaimer": "غربالگری؛ جایگزین ارزیابی FFS گواهی‌شده نیست و باید توسط مهندس صلاحیت‌دار تأیید شود."}


# ------------------------------------------------------------------ CUI
INSUL_ABSORB = {"Mineral Wool": 1.0, "Calcium Silicate": 0.9, "Perlite": 0.7, "Foam Glass": 0.3, "PIR Foam": 0.4, "": 0.6}
CLIMATE = {"marine": 1.0, "humid": 0.8, "temperate": 0.5, "dry": 0.2, "": 0.5}
COATING = {"Poor": 1.0, "Fair": 0.55, "Good": 0.2, "": 0.6}


def cui_assess(eq: dict, op_temp_c: float | None = None, age_years: float | None = None) -> dict:
    """امتیاز خطر CUI (۰–۱۰۰) بر پایه دمای کاری، عایق، پوشش، اقلیم و سن (غربالگری الهام‌گرفته از API 581/583)."""
    t = float(op_temp_c if op_temp_c is not None else (eq.get("design_temp_c") or 0)) * (1.0 if op_temp_c is not None else 0.8)
    mat = eq.get("material") or ""
    ss = "Stainless" in mat or "Duplex" in mat
    lo, hi = (50, 150) if ss else (-12, 175)  # ESCC برای زنگ‌نزن / خوردگی زیر عایق برای فولاد کربنی
    if not eq.get("insulated"):
        return {"applicable": False, "score": 0, "level": "Low", "level_fa": "کم", "reason": "تجهیز بدون عایق است؛ CUI مصداق ندارد", "factors": {},
                "mechanism": None, "recommendation": "—", "requires_expert_review": True}
    if not (lo <= t <= hi):
        temp_f = 0.1
    else:
        peak = 80 if not ss else 100
        temp_f = max(0.35, 1 - abs(t - peak) / 120)  # حداکثر در محدوده ~۶۰–۱۲۰°C
    ins = INSUL_ABSORB.get(eq.get("insulation_type") or "", 0.6)
    cl = CLIMATE.get(eq.get("climate") or "", 0.5)
    ct = COATING.get(eq.get("coating_condition") or "", 0.6)
    age = age_years if age_years is not None else 10
    age_f = min(age / 25, 1.0)
    score = 100 * (0.30 * temp_f + 0.20 * ins + 0.20 * cl + 0.20 * ct + 0.10 * age_f)
    level = "High" if score >= 60 else "Medium" if score >= 40 else "Low"
    rec = {"High": "حذف عایق در نقاط نمونه‌برداری (به‌ویژه نقاط پایین، اتصالات و نفوذها) + PRT/UT؛ بازبینی پوشش و آب‌بندی عایق ظرف ۱۲ ماه.",
           "Medium": "بازرسی چشمی عایق/ژاکت و رادیوگرافی پروفایل نمونه‌ای در دوره بازرسی بعدی.",
           "Low": "پایش معمول وضعیت ژاکت عایق."}[level]
    return {"applicable": True, "score": round(score, 1), "level": level, "level_fa": {"High": "زیاد", "Medium": "متوسط", "Low": "کم"}[level],
            "mechanism": "ESCC (ترک تنشی کلریدی زیر عایق)" if ss else "خوردگی زیر عایق (CUI) فولاد کربنی/کم‌آلیاژ",
            "in_susceptible_temp_range": bool(lo <= t <= hi), "assumed_operating_temp_c": round(t, 1),
            "factors": {"temperature": round(temp_f, 2), "insulation_type": ins, "climate": cl, "coating": ct, "age": round(age_f, 2)},
            "recommendation": rec, "requires_expert_review": True,
            "disclaimer": "غربالگری امتیازی؛ برای تصمیم بازرسی با برنامه CUI رسمی (API 583) و داده میدانی تکمیل شود."}
