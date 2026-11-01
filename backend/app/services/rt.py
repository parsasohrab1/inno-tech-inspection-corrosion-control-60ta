"""تفسیر تصاویر و فیلم‌های رادیوگرافی (RT) جوش: شناسایی اندیکاسیون، طبقه‌بندی عیب و ارزیابی پذیرش.

روش (کلاسیک، بدون یادگیری عمیق):
  ۱) تشخیص محور و نوار جوش از پروفایل عرضی چگالی (جوش روی فیلم مثبت روشن‌تر از فلز پایه است)
  ۲) حذف پروفایل عرضی (تخت‌سازی) و برآورد نویز با MAD
  ۳) آستانه‌گذاری مقاوم (تیره = حفره/سرباره/ترک/نفوذ ناقص، روشن = ناخالصی چگال مانند تنگستن)
  ۴) ویژگی‌های شکلی (طول، عرض، نسبت ابعاد، زاویه نسبت به محور جوش، موقعیت عرضی) و طبقه‌بندی قاعده‌محور (کدگذاری ISO 6520-1)
  ۵) ارزیابی پذیرش غربالگری مشابه ASME B31.3 جدول 341.3.2 (سرویس عادی) و ASME VIII-1 UW-51

محدودیت‌ها: فیلم‌های واقعی دارای IQI، نشانگرها، دانسیته (OD) کالیبره و اثر هندسی‌اند؛ این ماژول جایگزین تفسیر
بازرس RT سطح ۲/۳ (ISO 9712 / ASNT) نیست و خروجی آن همیشه «پیشنهادی» و نیازمند تأیید کارشناس است.
معیارهای پذیرش پارامتریک‌اند و باید با کد/مشخصات پروژه تطبیق داده شوند.
"""
from __future__ import annotations

import io
import math

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage as ndi

TYPES = {  # کد ISO 6520-1 و نام فارسی
    "crack": ("100", "ترک"), "lack_of_fusion": ("401", "عدم ذوب"), "incomplete_penetration": ("402", "نفوذ ناقص"),
    "slag": ("301", "آخال سرباره"), "porosity": ("2011", "تخلخل (حفره گازی)"), "cluster_porosity": ("2013", "تخلخل خوشه‌ای"),
    "tungsten": ("3041", "آخال تنگستن"), "undercut": ("5011", "زخم کناری"), "unknown": ("—", "اندیکاسیون نامشخص"),
}
COLOR = {"crack": (220, 20, 60), "lack_of_fusion": (255, 120, 0), "incomplete_penetration": (255, 120, 0), "slag": (255, 200, 0),
         "porosity": (0, 170, 255), "cluster_porosity": (0, 110, 220), "tungsten": (190, 60, 255), "undercut": (255, 90, 160), "unknown": (150, 150, 150)}
PLANAR = {"crack", "lack_of_fusion", "incomplete_penetration"}
SOURCES = {"film": "فیلم رادیوگرافی (اسکن)", "cr": "رادیوگرافی کامپیوتری (CR)", "dr": "رادیوگرافی دیجیتال (DR/DDA)",
           "video": "رادیوگرافی بلادرنگ (فیلم ویدئویی)"}


def default_criteria(wall_mm: float) -> dict:
    """پارامترهای غربالگری پذیرش (قابل ویرایش توسط کاربر/پروژه)."""
    return {"basis": "مشابه ASME B31.3 Table 341.3.2 (Normal Fluid Service) و ASME VIII-1 UW-51 — غربالگری، نه جایگزین کد",
            "planar_allowed": False,
            "slag_max_len_mm": round(2 * wall_mm / 3, 2), "slag_max_width_mm": round(min(3.0, wall_mm / 2), 2),
            "slag_cum_len_mm_per_12T": round(wall_mm, 2),
            "pore_max_mm": round(min(wall_mm / 4, 4.0), 2), "porosity_max_area_pct": 3.0,
            "tungsten_max_mm": round(min(wall_mm / 4, 4.0), 2), "undercut_max_len_mm": round(wall_mm, 2),
            "borderline_ratio": 0.8}


# ------------------------------------------------------------------ بارگذاری
def load_frames(raw: bytes, filename: str = "", max_frames: int = 24) -> list[Image.Image]:
    """تصویر تکی، GIF/TIFF چندفریم، یا (در صورت نصب OpenCV) ویدئو."""
    name = filename.lower()
    if name.endswith((".mp4", ".avi", ".mov", ".mkv", ".webm")):
        try:
            import cv2, tempfile, os  # noqa: E401
        except ImportError:
            raise ValueError("خواندن ویدئو نیازمند OpenCV است؛ فریم‌ها را به‌صورت GIF/TIFF چندفریم یا چند تصویر ارسال کنید")
        fd, path = tempfile.mkstemp(suffix=name[-4:])
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
            cap = cv2.VideoCapture(path)
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)) or 1
            step = max(1, total // max_frames)
            out = []
            for i in range(0, total, step):
                cap.set(cv2.CAP_PROP_POS_FRAMES, i)
                ok, fr = cap.read()
                if ok:
                    out.append(Image.fromarray(cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)))
                if len(out) >= max_frames:
                    break
            cap.release()
        finally:
            os.unlink(path)
        if not out:
            raise ValueError("ویدئو قابل خواندن نیست")
        return out
    im = Image.open(io.BytesIO(raw))
    n = getattr(im, "n_frames", 1)
    idx = sorted({int(i) for i in np.linspace(0, n - 1, min(n, max_frames))}) if n > 1 else [0]
    frames = []
    for i in idx:
        im.seek(i)
        frames.append(im.copy())
    return frames


def _gray(img: Image.Image, max_side: int = 1600) -> tuple[np.ndarray, float]:
    """خاکستری float64 ∈ [0,1]؛ برگرداندن ضریب کوچک‌سازی."""
    if img.mode in ("I;16", "I", "F"):
        a = np.asarray(img, dtype=np.float64)
        a = (a - a.min()) / max(a.max() - a.min(), 1e-9)
        img = Image.fromarray((a * 255).astype(np.uint8))
    img = img.convert("L")
    k = 1.0
    if max(img.size) > max_side:
        k = max_side / max(img.size)
        img = img.resize((max(1, int(img.width * k)), max(1, int(img.height * k))), Image.LANCZOS)
    return np.asarray(img, dtype=np.float64) / 255.0, k


# ------------------------------------------------------------------ تحلیل
def _find_band(g: np.ndarray) -> tuple[int, int, int]:
    """نوار جوش (ردیف بالا، پایین، مرکز) از پروفایل عرضی هموار."""
    prof = ndi.gaussian_filter1d(np.median(g, axis=1), max(2, g.shape[0] * 0.01))
    base = np.median(prof)
    dev = prof - base
    c = int(np.argmax(np.abs(dev) * (1 + 0.0 * np.arange(len(dev)))))
    if abs(dev[c]) < 0.02:   # بدون برجستگی مشخص: میانه تصویر
        c = g.shape[0] // 2
        half = max(4, g.shape[0] // 6)
        return c - half, c + half, c
    sign = np.sign(dev[c])
    thr = 0.5 * abs(dev[c])
    lo = c
    while lo > 0 and sign * dev[lo - 1] > thr:
        lo -= 1
    hi = c
    while hi < len(dev) - 1 and sign * dev[hi + 1] > thr:
        hi += 1
    if hi - lo < 4:
        lo, hi = c - 4, c + 4
    return max(0, lo), min(len(dev) - 1, hi), (lo + hi) // 2


def quality(g: np.ndarray, band: tuple[int, int, int], noise: float, calibrated: bool) -> dict:
    lo, hi, _ = band
    base_rows = np.r_[g[: max(1, lo - 2)].ravel(), g[min(len(g) - 1, hi + 3):].ravel()]
    base = float(np.median(base_rows)) if base_rows.size else float(np.median(g))
    weld = float(np.median(g[lo:hi + 1])) if hi >= lo else base
    cnr = abs(weld - base) / max(noise, 1e-4)
    clip = float(np.mean((g < 0.01) | (g > 0.99)))
    gy = np.abs(np.diff(ndi.gaussian_filter1d(g.mean(axis=1), 1)))
    sharp = float(gy.max() / max(noise, 1e-4)) if gy.size else 0.0
    od = -math.log10(max(base, 1e-3))
    flags = []
    if noise > 0.06:
        flags.append("نویز بالا (دانه‌بندی/اسکن) — حساسیت آشکارسازی کاهش می‌یابد")
    if clip > 0.05:
        flags.append("اشباع/کلیپ چگالی در بیش از ۵٪ تصویر")
    if base < 0.08 or base > 0.92:
        flags.append("چگالی فلز پایه بسیار کم/زیاد — بازبینی شرایط نوردهی")
    if calibrated and not (0.1 <= base <= 0.5):  # OD≈۰٫۳–۱ مقیاس خطی اسکن؛ مرجع کلی
        flags.append("OD تخمینی خارج از بازه معمول؛ پروفایل کالیبراسیون اسکنر را بررسی کنید")
    if abs(weld - base) < 0.01:
        flags.append("نوار جوش از فلز پایه قابل تفکیک نیست (ممکن است تصویر RT جوش نباشد)")
    return {"noise_sigma": round(noise, 4), "base_level": round(base, 3), "weld_level": round(weld, 3), "cnr": round(cnr, 1),
            "clipped_pct": round(clip * 100, 2), "edge_sharpness": round(sharp, 1),
            "od_estimate": round(od, 2) if calibrated else None, "flags": flags, "acceptable": not flags,
            "note": "حساسیت تصویر (IQI سیم/حفره‌ای طبق ISO 19232 / ASTM E747) را کارشناس باید تأیید کند؛ این ماژول IQI را نمی‌خواند."}


def analyze_radiograph(img: Image.Image, pixel_mm: float = 0.2, wall_mm: float = 10.0, calibrated: bool = False,
                       criteria: dict | None = None, vertical_weld: bool = False, k_sigma: float = 3.0) -> dict:
    """تفسیر یک رادیوگراف. pixel_mm اندازه پیکسل روی قطعه (mm/px) در تصویر اصلی است."""
    g, k = _gray(img)
    pixel_mm = pixel_mm / k  # اگر کوچک‌سازی شد، اندازه پیکسل بزرگ‌تر می‌شود
    if vertical_weld:
        g = np.rot90(g)
    H, W = g.shape
    lo, hi, c = _find_band(g)
    # تخت‌سازی: حذف میانه هر ردیف و روند کند در راستای جوش
    res = g - np.median(g, axis=1, keepdims=True)
    trend = ndi.gaussian_filter(res, (0.0, max(16, W // 3)))
    res = res - trend
    sigma = float(1.4826 * np.median(np.abs(res - np.median(res))))
    sigma = max(sigma, 0.004)
    sm = ndi.gaussian_filter(res, 1.0)
    margin = max(3, int(0.25 * (hi - lo)))
    roi = np.zeros_like(g, bool)
    roi[max(0, lo - margin): min(H, hi + margin + 1), 4:W - 4] = True
    sv = sm[roi]
    sm_sigma = max(float(1.4826 * np.median(np.abs(sv - np.median(sv)))), 0.002)
    crit = criteria or default_criteria(wall_mm)
    q = quality(g, (lo, hi, c), sigma, calibrated)

    inds = []
    for pol, mask in (("dark", (sm < -k_sigma * sm_sigma) & roi), ("bright", (sm > k_sigma * sm_sigma) & roi)):
        if mask.any():
            mask = ndi.binary_closing(mask, structure=np.ones((3, 5)))
        lab, n = ndi.label(mask, structure=np.ones((3, 3)))
        for i, sl in enumerate(ndi.find_objects(lab), start=1):
            m = lab[sl] == i
            area = int(m.sum())
            if area < 10:
                continue
            ys, xs = np.nonzero(m)
            ys, xs = ys + sl[0].start, xs + sl[1].start
            cy, cx = ys.mean(), xs.mean()
            cov = np.cov(np.vstack([xs, ys])) if area > 2 else np.eye(2)
            ev, evec = np.linalg.eigh(cov)
            maj, mnr = 4 * math.sqrt(max(ev[1], 1e-6)), 4 * math.sqrt(max(ev[0], 1e-6))
            length_px = max(maj, xs.ptp() + 1 if xs.ptp() >= ys.ptp() else ys.ptp() + 1) if area > 2 else 1.0
            width_px = max(1.0, area / max(length_px, 1.0))
            ang = abs(math.degrees(math.atan2(evec[1, 1], evec[0, 1])))
            ang = min(ang, 180 - ang)           # 0 = موازی محور جوش
            amp = float(np.abs(sm[ys, xs]).max() / sm_sigma)
            if amp < (4.0 if pol == "dark" else 4.5):
                continue
            inds.append({"polarity": pol, "x": int(xs.min()), "y": int(ys.min()), "w": int(xs.max() - xs.min() + 1), "h": int(ys.max() - ys.min() + 1),
                         "cx": float(cx), "cy": float(cy), "area_px": area, "length_px": float(length_px), "width_px": float(width_px),
                         "aspect": float(length_px / width_px), "fill": float(area / max((xs.ptp() + 1) * (ys.ptp() + 1), 1)), "angle_deg": float(ang), "contrast_sigma": amp})
    # ادغام قطعات هم‌خط یک عیب طولی (مثلاً نفوذ ناقص که آستانه‌گذاری آن را تکه‌تکه کرده است)
    merged = True
    while merged:
        merged = False
        for a in range(len(inds)):
            for b in range(a + 1, len(inds)):
                A, B = inds[a], inds[b]
                if A["polarity"] != B["polarity"] or A["angle_deg"] > 20 or B["angle_deg"] > 20 or min(A["aspect"], B["aspect"]) < 2.5:
                    continue
                gap = max(A["x"], B["x"]) - min(A["x"] + A["w"], B["x"] + B["w"])
                if abs(A["cy"] - B["cy"]) <= 3.0 and gap <= 14:
                    x0, x1 = min(A["x"], B["x"]), max(A["x"] + A["w"], B["x"] + B["w"])
                    y0, y1 = min(A["y"], B["y"]), max(A["y"] + A["h"], B["y"] + B["h"])
                    n = A["area_px"] + B["area_px"]
                    A.update(x=x0, y=y0, w=x1 - x0, h=y1 - y0, cx=(A["cx"] * A["area_px"] + B["cx"] * B["area_px"]) / n, cy=(A["cy"] * A["area_px"] + B["cy"] * B["area_px"]) / n,
                             length_px=float(x1 - x0), area_px=n, contrast_sigma=max(A["contrast_sigma"], B["contrast_sigma"]), angle_deg=min(A["angle_deg"], B["angle_deg"]))
                    A["width_px"] = max(1.0, n / A["length_px"]); A["aspect"] = A["length_px"] / A["width_px"]; A["fill"] = min(1.0, n / max(A["w"] * A["h"], 1))
                    inds.pop(b)
                    merged = True
                    break
            if merged:
                break
    half_w = max(1.0, (hi - lo) / 2)
    out = []
    for d in inds:
        L, Wd = d["length_px"] * pixel_mm, d["width_px"] * pixel_mm
        off = (d["cy"] - c) / half_w            # -1..1 درون نوار؛ |off|≈۱ لبه جوش
        edge = abs(off) > 0.75
        if d["polarity"] == "bright":
            t = "tungsten" if d["aspect"] < 3 else "unknown"
        elif d["aspect"] >= 7 and Wd <= max(0.8, 0.08 * wall_mm) and d["angle_deg"] > 12:
            t = "crack"
        elif d["aspect"] >= 4 and d["angle_deg"] <= 20 and abs(off) <= 0.3 and Wd <= 0.55:
            t = "incomplete_penetration"
        elif d["aspect"] >= 4 and d["angle_deg"] <= 20 and edge:
            t = "lack_of_fusion"  # در RT تفکیک زخم کناری از عدم ذوب قطعی نیست؛ محافظه‌کارانه عدم ذوب و تأیید با VT/UT
        elif d["aspect"] >= 7 and d["angle_deg"] > 12:
            t = "crack"
        elif d["fill"] < 0.6 and d["area_px"] > 60 and d["aspect"] < 7 and d["polarity"] == "dark" and L < 80:
            t = "cluster_porosity"
        elif d["aspect"] >= 2.2:
            t = "slag"
        elif d["aspect"] < 2.2:
            t = "porosity"
        else:
            t = "unknown"
        d.update(type=t, iso_code=TYPES[t][0], type_fa=TYPES[t][1], length_mm=round(L, 2), width_mm=round(Wd, 2),
                 area_mm2=round(d["area_px"] * pixel_mm ** 2, 3), offset=round(float(off), 2),
                 confidence=round(float(min(0.98, 0.45 + 0.04 * min(d["contrast_sigma"], 12) + (0.1 if d["area_px"] > 20 else 0))), 2))
        out.append(d)
    # خوشه‌های تخلخل: ≥۴ حفره در پنجره ۱۲ برابر قطر بزرگ‌ترین
    pores = [d for d in out if d["type"] == "porosity"]
    for d in pores:
        r = max(15 * pixel_mm, 12 * d["length_mm"]) / pixel_mm
        near = [p for p in pores if math.hypot(p["cx"] - d["cx"], p["cy"] - d["cy"]) <= r]
        if len(near) >= 4:
            d.update(type="cluster_porosity", iso_code="2013", type_fa=TYPES["cluster_porosity"][1])
    # ارزیابی پذیرش
    weld_len_mm = W * pixel_mm
    weld_area = max((hi - lo + 1) * W * pixel_mm ** 2, 1.0)
    cum_slag = sum(d["length_mm"] for d in out if d["type"] == "slag")
    pore_area = sum(d["area_mm2"] for d in out if d["type"] in ("porosity", "cluster_porosity"))
    pore_pct = pore_area / weld_area * 100
    br = crit["borderline_ratio"]
    for d in out:
        t, v, why = d["type"], "accept", "در محدوده پذیرش غربالگری"
        if t in PLANAR and not crit["planar_allowed"]:
            v, why = "reject", "عیب صفحه‌ای (ترک/عدم ذوب/نفوذ ناقص) در هیچ سطح پذیرشی مجاز نیست"
        elif t == "slag":
            if d["length_mm"] > crit["slag_max_len_mm"] or d["width_mm"] > crit["slag_max_width_mm"]:
                v, why = "reject", f"طول {d['length_mm']} / عرض {d['width_mm']} mm فراتر از حد ({crit['slag_max_len_mm']} / {crit['slag_max_width_mm']})"
            elif d["length_mm"] > br * crit["slag_max_len_mm"]:
                v, why = "monitor", "نزدیک حد مجاز طول؛ بازبینی کارشناس"
        elif t in ("porosity", "cluster_porosity"):
            dia = max(d["length_mm"], d["width_mm"])
            if dia > crit["pore_max_mm"]:
                v, why = "reject", f"اندازه حفره {dia:.2f} mm فراتر از {crit['pore_max_mm']} mm"
            elif t == "cluster_porosity" or dia > br * crit["pore_max_mm"]:
                v, why = "monitor", "خوشه یا نزدیک حد اندازه؛ بازبینی کارشناس"
        elif t == "tungsten":
            if max(d["length_mm"], d["width_mm"]) > crit["tungsten_max_mm"]:
                v, why = "reject", "آخال تنگستن بزرگ‌تر از حد"
        elif t == "undercut":
            v, why = ("reject", "طول زخم کناری فراتر از حد") if d["length_mm"] > crit["undercut_max_len_mm"] else ("monitor", "زخم کناری؛ با اندازه‌گیری عمق (VT/UT) تأیید شود")
        elif t == "unknown":
            v, why = "monitor", "اندیکاسیون غیرقابل طبقه‌بندی؛ تفسیر کارشناس لازم است"
        d["verdict"], d["reason"] = v, why
    glob = []
    if cum_slag > crit["slag_cum_len_mm_per_12T"] * max(1.0, weld_len_mm / (12 * wall_mm)):
        glob.append(f"مجموع طول اندیکاسیون‌های سرباره ({cum_slag:.1f} mm) فراتر از حد تجمعی")
    if pore_pct > crit["porosity_max_area_pct"]:
        glob.append(f"سطح تجمعی تخلخل {pore_pct:.1f}٪ فراتر از {crit['porosity_max_area_pct']}٪")
    verdicts = [d["verdict"] for d in out]
    if "reject" in verdicts or glob:
        result = "Reject"
    elif not q["acceptable"] and not out:
        result = "Retake"
    elif "monitor" in verdicts:
        result = "Monitor"
    else:
        result = "Accept"
    if result == "Accept" and any("نوار جوش" in f or "نویز بالا" in f for f in q["flags"]):
        result = "Retake"
    counts: dict[str, int] = {}
    for d in out:
        counts[d["type"]] = counts.get(d["type"], 0) + 1
    out.sort(key=lambda d: ({"reject": 0, "monitor": 1, "accept": 2}[d["verdict"]], -d["length_mm"]))
    for i, d in enumerate(out, 1):
        d["no"] = i
        for kx in ("cx", "cy", "area_px", "length_px", "width_px", "fill"):
            d.pop(kx, None)
        d["aspect"] = round(d["aspect"], 1); d["angle_deg"] = round(d["angle_deg"], 0); d["contrast_sigma"] = round(d["contrast_sigma"], 1)
    fa = {"Accept": "پذیرفته", "Reject": "مردود", "Monitor": "نیازمند بازبینی کارشناس", "Retake": "تکرار رادیوگرافی توصیه می‌شود"}[result]
    summary = (f"{len(out)} اندیکاسیون در {weld_len_mm:.0f} mm از طول جوش: " +
               ("، ".join(f"{TYPES[t][1]} ×{n}" for t, n in counts.items()) if out else "اندیکاسیون قابل‌توجهی دیده نشد") +
               f". نتیجه پیشنهادی: {fa}." + (" " + "؛ ".join(glob) if glob else ""))
    prof = np.median(g, axis=1)
    step = max(1, len(prof) // 120)
    return {"result": result, "result_fa": fa, "summary": summary, "indications": out, "counts": counts, "global_findings": glob,
            "quality": q, "criteria": crit, "weld": {"row_lo": int(lo), "row_hi": int(hi), "center_row": int(c), "length_mm": round(weld_len_mm, 1),
                                                   "width_mm": round((hi - lo + 1) * pixel_mm, 1)},
            "porosity_area_pct": round(pore_pct, 2), "size": [int(W), int(H)], "pixel_mm": round(pixel_mm, 4), "vertical_weld": vertical_weld,
            "profile": [round(float(v), 4) for v in prof[::step]], "requires_expert_review": True}


def overlay_png(img: Image.Image, an: dict) -> bytes:
    g, _ = _gray(img)
    if an.get("vertical_weld"):
        g = np.rot90(g)
    rgb = Image.fromarray((np.clip(g, 0, 1) * 255).astype(np.uint8)).convert("RGB")
    d = ImageDraw.Draw(rgb)
    w = an["weld"]
    d.line([(0, w["row_lo"]), (rgb.width, w["row_lo"])], fill=(60, 200, 90), width=1)
    d.line([(0, w["row_hi"]), (rgb.width, w["row_hi"])], fill=(60, 200, 90), width=1)
    for i in an["indications"]:
        col = COLOR.get(i["type"], (150, 150, 150))
        d.rectangle([i["x"] - 3, i["y"] - 3, i["x"] + i["w"] + 3, i["y"] + i["h"] + 3], outline=col, width=2)
        d.text((i["x"], max(0, i["y"] - 13)), str(i["no"]), fill=col)
    buf = io.BytesIO()
    rgb.save(buf, "PNG")
    return buf.getvalue()


def analyze_sequence(frames: list[Image.Image], **kw) -> dict:
    """فیلم/دنباله فریم: میانگین‌گیری فریم‌ها (کاهش نویز) + پایداری اندیکاسیون بین فریم‌ها."""
    if len(frames) == 1:
        a = analyze_radiograph(frames[0], **kw)
        a["frames"] = {"n": 1}
        return a
    arrs = [_gray(f)[0] for f in frames]
    sh = arrs[0].shape
    arrs = [a if a.shape == sh else np.asarray(Image.fromarray((a * 255).astype(np.uint8)).resize((sh[1], sh[0])), dtype=np.float64) / 255 for a in arrs]
    # هم‌ترازی انتقالی ساده با همبستگی فاز
    ref = arrs[0]
    reg = [ref]
    for a in arrs[1:]:
        F = np.fft.fft2(ref) * np.conj(np.fft.fft2(a))
        r = np.fft.ifft2(F / (np.abs(F) + 1e-9)).real
        dy, dx = np.unravel_index(np.argmax(r), r.shape)
        dy = dy - sh[0] if dy > sh[0] // 2 else dy
        dx = dx - sh[1] if dx > sh[1] // 2 else dx
        reg.append(np.roll(a, (dy, dx), axis=(0, 1)))
    mean = np.mean(reg, axis=0)
    integ = Image.fromarray((np.clip(mean, 0, 1) * 255).astype(np.uint8))
    res = analyze_radiograph(integ, **kw)
    per = [analyze_radiograph(Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8)), **kw) for a in reg]
    for ind in res["indications"]:
        seen = sum(any(abs(p["x"] - ind["x"]) <= 6 and abs(p["y"] - ind["y"]) <= 6 for p in pf["indications"]) for pf in per)
        ind["persistence"] = round(seen / len(per), 2)
    res["frames"] = {"n": len(frames), "indications_per_frame": [len(p["indications"]) for p in per],
                     "noise_reduction": round(float(np.mean([p["quality"]["noise_sigma"] for p in per]) / max(res["quality"]["noise_sigma"], 1e-6)), 2),
                     "note": "تحلیل روی میانگین فریم‌های هم‌تراز‌شده انجام شده؛ «پایداری» نسبت فریم‌هایی است که اندیکاسیون در آن‌ها دیده شده (پایین = احتمال نویز)."}
    res["_integrated"] = integ
    return res


# ------------------------------------------------------------- دادهٔ مصنوعی
def synth_radiograph(rng: np.random.Generator, defects: list[str], size=(720, 240), pixel_mm: float = 0.2, grain: float = 0.012):
    """رادیوگراف مصنوعی جوش (فیلم مثبت: جوش روشن‌تر) + حقیقت زمینی. برای دمو و خودآزمایی؛ جایگزین فیلم واقعی نیست."""
    W, H = size
    y = np.arange(H)[:, None]
    c = H // 2 + int(rng.integers(-10, 10))
    half = int(rng.integers(26, 36))
    base = rng.uniform(0.42, 0.55)
    prof = base + 0.11 * np.exp(-0.5 * ((y - c) / (half * 0.55)) ** 4) + 0.02 * np.exp(-0.5 * ((y - c) / (half * 1.6)) ** 2)
    x = np.arange(W)[None, :]
    img = prof + 0.012 * np.sin(x / 9.0 + rng.uniform(0, 6)) * np.exp(-0.5 * ((y - c) / half) ** 2) + 0.01 * np.sin(x / 140.0)
    img = img + rng.normal(0, grain, (H, W))
    img = ndi.gaussian_filter(img, 0.7)
    gt = []

    def add(mask_fn, depth, kind, bbox):
        nonlocal img
        img = img + depth * mask_fn
        gt.append({"type": kind, "x": bbox[0], "y": bbox[1], "w": bbox[2], "h": bbox[3]})

    for kind in defects:
        cx = int(rng.integers(60, W - 60))
        if kind == "porosity":
            r = rng.uniform(1.6, 3.0)
            cy = c + int(rng.integers(-half // 2, half // 2))
            add(np.exp(-(((x - cx) ** 2 + (y - cy) ** 2) / (2 * r * r)) ** 1.0 / 1.0), -0.075 * rng.uniform(.8, 1.2), kind, (int(cx - r), int(cy - r), int(2 * r), int(2 * r)))
        elif kind == "cluster_porosity":
            cy = c + int(rng.integers(-half // 3, half // 3))
            for _ in range(6):
                px, py, r = cx + int(rng.integers(-25, 25)), cy + int(rng.integers(-10, 10)), rng.uniform(1.4, 2.2)
                add(np.exp(-((x - px) ** 2 + (y - py) ** 2) / (2 * r * r)), -0.07, "porosity", (int(px - r), int(py - r), int(2 * r), int(2 * r)))
            gt = gt[:-6] + [{"type": "cluster_porosity", "x": cx - 30, "y": cy - 14, "w": 60, "h": 28}]
        elif kind == "slag":
            L, th = int(rng.integers(28, 70)), rng.uniform(1.6, 2.6)
            cy = c + int(rng.integers(-half // 2, half // 2))
            m = np.exp(-0.5 * (((x - cx) / (L / 2)) ** 6 + ((y - cy) / th) ** 2))
            add(m, -0.075, kind, (cx - L // 2, int(cy - th), L, int(2 * th)))
        elif kind in ("incomplete_penetration", "lack_of_fusion", "undercut"):
            L = int(rng.integers(60, 150))
            cy = c if kind == "incomplete_penetration" else (c - int(half * 0.9) if rng.random() < .5 else c + int(half * 0.9))
            th = 1.3 if kind != "undercut" else 1.0
            m = np.exp(-0.5 * (((x - cx) / (L / 2)) ** 8 + ((y - cy) / th) ** 2))
            add(m, -0.085 if kind != "undercut" else -0.05, kind, (cx - L // 2, int(cy - th), L, int(2 * th) + 1))
        elif kind == "crack":
            L = int(rng.integers(50, 110))
            ang = math.radians(rng.choice([-1, 1]) * rng.uniform(25, 75))
            cy = c + int(rng.integers(-half // 3, half // 3))
            t = np.linspace(-L / 2, L / 2, L * 3)
            px = cx + t * math.cos(ang) + rng.normal(0, 0.4, t.size).cumsum() * 0.05
            py = cy + t * math.sin(ang) + np.sin(t / 4) * 1.0
            m = np.zeros((H, W))
            ix, iy = np.clip(px.astype(int), 0, W - 1), np.clip(py.astype(int), 0, H - 1)
            m[iy, ix] = 1
            m = np.clip(ndi.gaussian_filter(m, 0.9) * 4.5, 0, 1)
            add(m, -0.11, kind, (int(px.min()), int(py.min()), int(np.ptp(px)) + 1, int(np.ptp(py)) + 1))
        elif kind == "tungsten":
            r = rng.uniform(1.5, 2.4)
            cy = c + int(rng.integers(-half // 2, half // 2))
            add(np.exp(-((x - cx) ** 2 + (y - cy) ** 2) / (2 * r * r)), 0.09, kind, (int(cx - r), int(cy - r), int(2 * r), int(2 * r)))
    return Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8)), gt


def self_test(n: int = 60, seed: int = 5) -> dict:
    """خودآزمایی روی رادیوگراف مصنوعی با حقیقت زمینی (نه اعتبارسنجی روی فیلم واقعی)."""
    rng = np.random.default_rng(seed)
    kinds = ["porosity", "slag", "crack", "incomplete_penetration", "lack_of_fusion", "tungsten", "cluster_porosity"]
    tp = fp = fn = 0
    typ_ok = 0
    clean_fp = 0
    for i in range(n):
        ds = [] if i % 4 == 0 else list(rng.choice(kinds, size=int(rng.integers(1, 3)), replace=False))
        img, gt = synth_radiograph(rng, ds)
        an = analyze_radiograph(img)
        used = set()
        for g in gt:
            hit = None
            for j, d in enumerate(an["indications"]):
                if j in used:
                    continue
                if d["x"] < g["x"] + g["w"] + 6 and g["x"] < d["x"] + d["w"] + 6 and d["y"] < g["y"] + g["h"] + 6 and g["y"] < d["y"] + d["h"] + 6:
                    hit = j; break
            if hit is None:
                fn += 1
            else:
                used.add(hit); tp += 1
                same = an["indications"][hit]["type"] == g["type"] or (g["type"] in PLANAR and an["indications"][hit]["type"] in PLANAR)
                typ_ok += int(same)
        extra = len(an["indications"]) - len(used)
        fp += max(0, extra)
        if not ds:
            clean_fp += int(extra > 0)
    return {"images": n, "recall": round(tp / max(tp + fn, 1), 3), "precision": round(tp / max(tp + fp, 1), 3),
            "type_accuracy_of_detected": round(typ_ok / max(tp, 1), 3), "false_alarm_rate_on_clean": round(clean_fp / max(n // 4 + (n % 4 > 0), 1), 3),
            "note": "روی رادیوگراف مصنوعی با نویز دانه فیلم؛ اعتبارسنجی نهایی باید با فیلم‌های واقعی تفسیرشده توسط بازرس RT سطح ۲/۳ انجام شود."}
