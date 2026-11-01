"""تولید رادیوگراف‌های مصنوعی (دمو) و تفسیر آن‌ها؛ ردیف‌ها با is_synthetic=1 علامت می‌خورند.

اجرا روی پایگاه داده موجود:  python -m app.rt_seed [تعداد]
"""
from __future__ import annotations

import random
import sqlite3
import sys
from datetime import date, timedelta

import numpy as np
from PIL import Image

from . import config
from .db import connect, init_db, scalar
from .routers.rt import save_film
from .services import rt

KINDS = ["porosity", "slag", "crack", "incomplete_penetration", "lack_of_fusion", "tungsten", "cluster_porosity"]
SOURCES = ["film", "film", "film", "cr", "dr", "video"]


def seed_rt(conn: sqlite3.Connection, n: int = 120, seed: int = 21) -> int:
    if scalar(conn, "SELECT COUNT(*) FROM rt_films WHERE is_synthetic=1"):
        return 0
    rng, rnd = np.random.default_rng(seed), random.Random(seed)
    eqs = [r[0] for r in conn.execute("SELECT e.equipment_id FROM equipment e LEFT JOIN risk_assessments r USING(equipment_id) "
                                      "WHERE e.is_deleted=0 ORDER BY COALESCE(r.risk_score,0) DESC LIMIT 400")]
    if not eqs:
        return 0
    for i in range(1, n + 1):
        defects = [] if rnd.random() < 0.35 else rnd.sample(KINDS, rnd.choice([1, 1, 2]))
        src = rnd.choice(SOURCES)
        wall = rnd.choice([6.0, 8.0, 10.0, 12.5, 15.0, 20.0])
        pix = rnd.choice([0.1, 0.15, 0.2, 0.25])
        if src == "video":
            clean, gt = rt.synth_radiograph(rng, defects, grain=0.0, pixel_mm=pix)
            base = np.asarray(clean, dtype=np.float64) / 255
            frames = [Image.fromarray((np.clip(base + rng.normal(0, 0.03, base.shape), 0, 1) * 255).astype(np.uint8)) for _ in range(6)]
            an = rt.analyze_sequence(frames, pixel_mm=pix, wall_mm=wall)
            img = an.pop("_integrated")
            nf = len(frames)
        else:
            img, gt = rt.synth_radiograph(rng, defects, grain=rnd.choice([0.008, 0.012, 0.016]))
            an = rt.analyze_radiograph(img, pixel_mm=pix, wall_mm=wall)
            nf = 1
        cap = (date.today() - timedelta(days=rnd.randint(1, 900))).isoformat()
        save_film(conn, f"RT-{i:05d}", an, img, rnd.choice(eqs), f"W-{rnd.randint(1, 60):03d}", src, cap, pix, wall, nf, synthetic=True, gt=gt, link_ndt=True)
        conn.commit()
    conn.commit()
    return n


if __name__ == "__main__":
    init_db()
    c = connect()
    print("seeded", seed_rt(c, int(sys.argv[1]) if len(sys.argv) > 1 else config.SEED_RT))
