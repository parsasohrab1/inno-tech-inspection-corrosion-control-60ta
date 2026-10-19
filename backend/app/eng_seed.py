"""داده مهندسی مصنوعی: ویژگی‌های تکمیلی تجهیز (قطر، MAWP، عایق…)، حدود IOW و داده فرایندی نمونه.

اجرا روی پایگاه داده موجود:  python -m app.eng_seed
داده فرایندی تولیدشده **مصنوعی** است (جایگزین DCS/Historian واقعی نیست).
"""
from __future__ import annotations

import random
import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np

from .db import connect, init_db, rows, scalar
from .services import iow
from .services.ffs import DEFAULT_D_MM

INSUL = ["Mineral Wool", "Calcium Silicate", "Perlite", "Foam Glass", "PIR Foam"]


def seed_engineering(conn: sqlite3.Connection, seed: int = 5, n_process: int = 150, days: int = 30) -> dict:
    rnd, rng = random.Random(seed), np.random.default_rng(seed)
    if scalar(conn, "SELECT COUNT(*) FROM equipment WHERE diameter_mm IS NOT NULL") == 0:
        for e in rows(conn, "SELECT equipment_id, equipment_type, design_pressure_bar, design_temp_c, install_date FROM equipment"):
            ins = e["equipment_type"] != "Pump" and rnd.random() < 0.55 and e["design_temp_c"] < 420
            conn.execute("UPDATE equipment SET diameter_mm=?, mawp_bar=?, corrosion_allowance_mm=?, insulated=?, insulation_type=?, coating_condition=?, climate=? "
                         "WHERE equipment_id=?",
                         (DEFAULT_D_MM.get(e["equipment_type"], 1000) * rnd.uniform(0.7, 1.3), round(e["design_pressure_bar"] * 1.1, 2), rnd.choice([1.0, 1.5, 3.0]),
                          int(ins), rnd.choice(INSUL) if ins else None, rnd.choice(["Good", "Fair", "Fair", "Poor"]),
                          rnd.choice(["marine", "humid", "temperate", "dry"]), e["equipment_id"]))
        conn.commit()
    if scalar(conn, "SELECT COUNT(*) FROM iow_limits") == 0:
        for e in rows(conn, "SELECT * FROM equipment WHERE is_deleted=0"):
            for l in iow.default_limits(e):
                conn.execute("INSERT OR IGNORE INTO iow_limits(equipment_id,variable,unit,crit_low,std_low,std_high,crit_high,info_low,info_high,corrosion_effect) "
                             "VALUES(?,?,?,?,?,?,?,?,?,?)", (e["equipment_id"], l["variable"], l["unit"], l["crit_low"], l["std_low"], l["std_high"],
                                                              l["crit_high"], l["info_low"], l["info_high"], l["corrosion_effect"]))
        conn.commit()
    n_read = 0
    if scalar(conn, "SELECT COUNT(*) FROM process_readings") == 0:
        eqs = [r["equipment_id"] for r in rows(conn, "SELECT equipment_id FROM equipment WHERE status='Active' AND is_deleted=0")]
        now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
        batch = []
        for eid in rnd.sample(eqs, min(n_process, len(eqs))):
            excursion = rnd.random() < 0.18
            for lim in rows(conn, "SELECT * FROM iow_limits WHERE equipment_id=?", (eid,)):
                hi = lim["std_high"] if lim["std_high"] is not None else lim["std_low"]
                if hi is None:
                    continue
                base = (lim["info_high"] or hi * 0.8) * 0.93 if lim["std_high"] is not None else lim["std_low"] * 1.35
                for k in range(days * 4):  # هر ۶ ساعت
                    ts = (now - timedelta(hours=6 * (days * 4 - k))).isoformat(timespec="seconds")
                    v = base * (1 + rng.normal(0, 0.025))
                    if excursion and lim["corrosion_effect"] and k > days * 4 * 0.55:
                        v = (hi * rng.uniform(1.02, 1.25)) if lim["std_high"] is not None else lim["std_low"] * rng.uniform(0.7, 0.98)
                    batch.append((eid, lim["variable"], ts, float(v), "synthetic"))
        conn.executemany("INSERT OR IGNORE INTO process_readings VALUES(?,?,?,?,?)", batch)
        conn.commit()
        n_read = len(batch)
    return {"readings": n_read, **iow.refresh_alerts(conn)}


if __name__ == "__main__":
    init_db()
    c = connect()
    print(seed_engineering(c))
