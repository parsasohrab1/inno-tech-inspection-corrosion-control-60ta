"""تحلیل تصویر خوردگی (بازرسی چشمی / پهپاد / ربات): جداسازی زنگ، درصد پوشش، درجه زنگ‌زدگی و توصیف.

روش: قطعه‌بندی رنگی در فضای HSV (محدوده نارنجی-قهوه‌ای با اشباع کافی) + پاک‌سازی مورفولوژیک + مؤلفه‌های متصل.
درجه‌بندی بر پایه جدول ASTM D610 / SSPC-VIS 2 (۱۰ = بدون زنگ، ۱ = بیش از ۵۰٪ سطح).
این یک روش کلاسیک (بدون یادگیری عمیق) است و به نور، سایه و رنگ سطح حساس است؛ خروجی پیشنهادی است و نیاز به تأیید کارشناس دارد.
"""
from __future__ import annotations

import io

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

# درصد پوشش (حد بالا) → درجه ASTM D610
D610 = [(0.01, 10), (0.03, 9), (0.1, 8), (0.3, 7), (1.0, 6), (3.0, 5), (10.0, 4), (16.0, 3), (33.0, 2)]
SEVERITY = {10: "بدون زنگ", 9: "ناچیز", 8: "خفیف", 7: "خفیف", 6: "متوسط", 5: "متوسط", 4: "شدید", 3: "شدید", 2: "بحرانی", 1: "بحرانی"}
ACTION = {"بدون زنگ": "اقدام ویژه لازم نیست؛ ادامه بازرسی دوره‌ای.",
          "ناچیز": "پایش در بازرسی چشمی بعدی.",
          "خفیف": "ثبت و پایش؛ در بازرسی بعدی وضعیت پوشش بررسی شود.",
          "متوسط": "بازرسی تکمیلی (ضخامت‌سنجی UT موضعی) و برنامه‌ریزی ترمیم پوشش پیشنهاد می‌شود.",
          "شدید": "ضخامت‌سنجی UT/PAUT در ناحیه، ارزیابی ظرفیت باقیمانده و ترمیم در اولین فرصت.",
          "بحرانی": "ارزیابی فوری یکپارچگی (FFS) و بررسی لزوم توقف/ایزولاسیون توسط کارشناس."}


def rust_grade(pct: float) -> int:
    for hi, g in D610:
        if pct <= hi:
            return g
    return 1


def rust_mask(rgb: np.ndarray) -> np.ndarray:
    """rgb: uint8 HxWx3 → ماسک بولی ناحیه زنگ."""
    hsv = np.asarray(Image.fromarray(rgb).convert("HSV"), dtype=np.float64)
    h, s, v = hsv[..., 0] * 360 / 255, hsv[..., 1] / 255, hsv[..., 2] / 255
    r, g, b = (rgb[..., i].astype(np.int16) for i in range(3))
    m = (h >= 3) & (h <= 42) & (s >= 0.26) & (v >= 0.14) & (v <= 0.92) & (r > g + 8) & (g >= b - 4)
    m = ndi.binary_opening(m, structure=np.ones((3, 3)))
    m = ndi.binary_closing(m, structure=np.ones((5, 5)))
    lab, n = ndi.label(m)
    if n:
        sizes = ndi.sum(m, lab, range(1, n + 1))
        keep = np.isin(lab, [i + 1 for i, sz in enumerate(sizes) if sz >= max(12, 0.0002 * m.size)])
        m = keep
    return m


def quality_flags(rgb: np.ndarray) -> list[str]:
    gray = rgb.mean(axis=2)
    flags = []
    if gray.mean() < 45:
        flags.append("تصویر بسیار تاریک")
    if gray.mean() > 225:
        flags.append("تصویر بیش‌ازحد روشن")
    lap = ndi.laplace(gray)
    if lap.var() < 8:
        flags.append("احتمال تاری/کم‌جزئیات بودن تصویر")
    if min(rgb.shape[:2]) < 96:
        flags.append("وضوح پایین")
    return flags


def describe(pct: float, patches: int, largest_pct: float, grade: int, sev: str, flags: list[str]) -> str:
    if patches == 0:
        base = "زنگ‌زدگی قابل‌ملاحظه‌ای در تصویر شناسایی نشد."
    else:
        share = largest_pct / pct if pct > 0 else 0
        spread = "متمرکز در یک ناحیه" if share > 0.6 else "پراکنده در چند ناحیه" if patches > 4 else "در چند لکه"
        base = (f"حدود {pct:.1f}٪ سطح تصویر دچار زنگ‌زدگی است ({patches} لکه، {spread}؛ بزرگ‌ترین لکه {largest_pct:.1f}٪). "
                f"درجه زنگ‌زدگی (ASTM D610) {grade} از ۱۰ — شدت «{sev}».")
    txt = base + " " + ACTION[sev]
    if flags:
        txt += " ⚠ کیفیت تصویر: " + "، ".join(flags) + " (دقت تحلیل کاهش می‌یابد)."
    return txt


def analyze_corrosion(img: Image.Image) -> dict:
    img = img.convert("RGB")
    if max(img.size) > 1600:
        img.thumbnail((1600, 1600))
    rgb = np.asarray(img)
    m = rust_mask(rgb)
    pct = float(m.mean() * 100)
    lab, n = ndi.label(m)
    sizes = ndi.sum(m, lab, range(1, n + 1)) if n else []
    largest = float(max(sizes) / m.size * 100) if n else 0.0
    grade = rust_grade(pct)
    sev = SEVERITY[grade]
    flags = quality_flags(rgb)
    ys, xs = np.where(m)
    bbox = [int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())] if n else None
    return {"corrosion_pct": round(pct, 3), "rust_grade": grade, "severity": sev, "patches": int(n),
            "largest_patch_pct": round(largest, 3), "bbox": bbox, "quality_flags": flags,
            "description": describe(pct, int(n), largest, grade, sev, flags),
            "size": [int(rgb.shape[1]), int(rgb.shape[0])], "requires_expert_review": True, "_mask": m}


def overlay_png(img: Image.Image, mask: np.ndarray | None = None) -> bytes:
    img = img.convert("RGB")
    rgb = np.asarray(img).copy()
    m = rust_mask(rgb) if mask is None else mask
    edge = m & ~ndi.binary_erosion(m, iterations=2)
    out = rgb.astype(np.float64)
    out[m] = out[m] * 0.55 + np.array([220, 30, 60]) * 0.45
    out[edge] = [255, 255, 0]
    buf = io.BytesIO()
    Image.fromarray(out.astype(np.uint8)).save(buf, "PNG")
    return buf.getvalue()


# --------------------------------------------------------- synthetic photos
def _fractal(rng, h, w, octaves=5):
    out = np.zeros((h, w))
    for o in range(octaves):
        sz = (max(2, h >> (octaves - o)), max(2, w >> (octaves - o)))
        small = rng.random(sz)
        out += np.asarray(Image.fromarray((small * 255).astype(np.uint8)).resize((w, h), Image.BICUBIC), dtype=np.float64) / 255 * (0.55 ** (octaves - o))
    return (out - out.min()) / (out.max() - out.min() + 1e-9)


def synth_photo(rng: np.random.Generator, target_pct: float, size=(320, 240)) -> tuple[Image.Image, np.ndarray]:
    """تصویر مصنوعی سطح فولادی با لکه‌های زنگ + ماسک مرجع (برای اعتبارسنجی/دمو؛ جایگزین عکس واقعی نیست)."""
    w, h = size
    base = rng.uniform(95, 140)
    tex = _fractal(rng, h, w, 6)
    steel = np.stack([base + 40 * (tex - .5)] * 3, axis=-1) + rng.normal(0, 3, (h, w, 3))
    steel[..., 2] += 4  # فولاد کمی سرد
    field = ndi.gaussian_filter(_fractal(rng, h, w, 4), 4)
    if target_pct <= 0.0:
        gt = np.zeros((h, w), bool)
    else:
        thr = np.quantile(field, 1 - target_pct / 100)
        gt = field >= thr
    soft = ndi.gaussian_filter(gt.astype(float), 0.7)[..., None]
    rust_c = np.array([rng.uniform(150, 185), rng.uniform(65, 90), rng.uniform(20, 40)])
    rust = rust_c * (0.7 + 0.5 * tex[..., None]) + rng.normal(0, 5, (h, w, 3))
    out = steel * (1 - soft) + rust * soft
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)), gt
