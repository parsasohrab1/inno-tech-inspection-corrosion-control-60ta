"""تولید تصاویر بازرسی چشمی مصنوعی (دمو) و تحلیل آن‌ها؛ ردیف‌ها با is_synthetic=1 علامت می‌خورند.

اجرا روی پایگاه داده موجود:  python -m app.visual_seed [تعداد]
"""
from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta

import numpy as np

from . import config
from .db import connect, init_db, scalar
from .services import vision

SOURCES = ["drone", "drone", "handheld", "robot"]


def save_and_analyze(conn: sqlite3.Connection, image_id: str, img, equipment_id, source, captured, synthetic: bool, commit=False) -> dict:
    fn = f"{config.VISUAL_DIR.name}/{image_id}.jpg"
    img.convert("RGB").save(config.DATA_DIR / fn, quality=88)
    from PIL import Image
    r = vision.analyze_corrosion(Image.open(config.DATA_DIR / fn))
    conn.execute("INSERT OR REPLACE INTO visual_inspections(image_id,equipment_id,source,file,captured_at,width,height,corrosion_pct,rust_grade,patches,"
                 "largest_patch_pct,severity,description,quality_flags,is_synthetic,review_status,analyzed_at) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',datetime('now'))",
                 (image_id, equipment_id, source, fn, captured, r["size"][0], r["size"][1], r["corrosion_pct"], r["rust_grade"], r["patches"],
                  r["largest_patch_pct"], r["severity"], r["description"], "؛ ".join(r["quality_flags"]), int(synthetic)))
    if commit:
        conn.commit()
    return r


def seed_visual(conn: sqlite3.Connection, n: int = 300, seed: int = 11) -> int:
    if scalar(conn, "SELECT COUNT(*) FROM visual_inspections WHERE is_synthetic=1"):
        return 0
    rng, rnd = np.random.default_rng(seed), random.Random(seed)
    eqs = conn.execute("SELECT e.equipment_id, COALESCE(r.risk_score,20) FROM equipment e LEFT JOIN risk_assessments r USING(equipment_id) "
                       "WHERE e.is_deleted=0").fetchall()
    for i in range(1, n + 1):
        eid, risk = rnd.choice(eqs)
        # پوشش زنگ هدف: وابسته به ریسک تجهیز (برای انسجام دمو) + تصادف
        target = max(0.0, min(55.0, (risk / 100) ** 1.5 * 45 * rng.uniform(0.2, 1.6) + rng.normal(0, 0.5)))
        if rnd.random() < 0.15:
            target = 0.0
        img, _gt = vision.synth_photo(rng, target)
        cap = (date.today() - timedelta(days=rnd.randint(1, 700))).isoformat()
        save_and_analyze(conn, f"VIS-{i:05d}", img, eid, rnd.choice(SOURCES), cap, True)
    conn.commit()
    return n


if __name__ == "__main__":
    init_db()
    c = connect()
    print("seeded", seed_visual(c, int(sys.argv[1]) if len(sys.argv) > 1 else config.SEED_VISUAL))
