"""IOW — پنجره‌های عملیاتی یکپارچگی (الهام‌گرفته از API 584): حدود Critical / Standard / Informational،
ارزیابی داده فرایندی (DCS/Historian)، هشدار و اثر بر نرخ خوردگی.

حدود پیش‌فرض نمونه‌اند و باید توسط مهندس خوردگی/فرایند برای هر مدار خوردگی تعیین و تأیید شوند.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

from ..db import one, rows

# متغیرهای وابسته به سیال (واحد، crit_low, std_low, std_high, crit_high, اثر خوردگی)
FLUID_VARS = {
    "Cooling Water": [("chloride_ppm", "ppm", None, None, 200, 500, "pitting/SCC"), ("ph", "pH", 5.5, 6.5, 9.0, 10.0, "اسیدی/قلیایی")],
    "Acid Gas": [("ph", "pH", 3.5, 4.5, None, None, "خوردگی اسیدی (CO2/H2S)"), ("h2s_ppm", "ppm", None, None, 50, 150, "SSC/HIC")],
    "Water": [("oxygen_ppb", "ppb", None, None, 20, 50, "خوردگی اکسیژنی")],
    "Crude Oil": [("water_cut_pct", "%", None, None, 5, 15, "خوردگی فاز آبی")],
    "Steam": [("conductivity_us", "µS/cm", None, None, 10, 30, "حمل ناخالصی")],
}
LEVELS = ["normal", "informational", "standard", "critical"]
LEVEL_FA = {"normal": "عادی", "informational": "اطلاعاتی", "standard": "استاندارد", "critical": "بحرانی"}


def default_limits(eq: dict) -> list[dict]:
    out = []
    t, p = eq.get("design_temp_c"), eq.get("mawp_bar") or eq.get("design_pressure_bar")
    if t:
        out.append(dict(variable="temperature_c", unit="°C", crit_low=None, std_low=None, std_high=round(t * 0.92, 1), crit_high=float(t),
                        info_low=None, info_high=round(t * 0.85, 1), corrosion_effect="سرعت خوردگی/خزش"))
    if p:
        out.append(dict(variable="pressure_bar", unit="bar", crit_low=None, std_low=None, std_high=round(p * 0.92, 2), crit_high=float(p),
                        info_low=None, info_high=round(p * 0.85, 2), corrosion_effect=""))
    for v, u, cl, sl, sh, ch, eff in FLUID_VARS.get(eq["fluid"], []):
        out.append(dict(variable=v, unit=u, crit_low=cl, std_low=sl, std_high=sh, crit_high=ch, info_low=None, info_high=None, corrosion_effect=eff))
    return out


def level_of(value: float, lim: dict) -> str:
    if (lim["crit_high"] is not None and value >= lim["crit_high"]) or (lim["crit_low"] is not None and value <= lim["crit_low"]):
        return "critical"
    if (lim["std_high"] is not None and value >= lim["std_high"]) or (lim["std_low"] is not None and value <= lim["std_low"]):
        return "standard"
    if (lim["info_high"] is not None and value >= lim["info_high"]) or (lim["info_low"] is not None and value <= lim["info_low"]):
        return "informational"
    return "normal"


def evaluate(conn: sqlite3.Connection, equipment_id: str, days: int = 30) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    res = []
    for lim in rows(conn, "SELECT * FROM iow_limits WHERE equipment_id=?", (equipment_id,)):
        rd = rows(conn, "SELECT ts, value FROM process_readings WHERE equipment_id=? AND variable=? AND ts>=? ORDER BY ts",
                  (equipment_id, lim["variable"], since))
        if not rd:
            res.append({**lim, "n": 0, "status": "no_data", "level": "normal", "latest": None, "pct_std": 0, "pct_crit": 0})
            continue
        lv = [level_of(r["value"], lim) for r in rd]
        n = len(rd)
        pct_crit = lv.count("critical") / n
        pct_std = (lv.count("standard") + lv.count("critical")) / n
        latest = lv[-1]
        worst = max(lv, key=LEVELS.index)
        vals = [r["value"] for r in rd]
        res.append({**lim, "n": n, "latest": rd[-1]["value"], "latest_ts": rd[-1]["ts"], "level": latest, "worst_level": worst,
                    "pct_std": round(pct_std, 3), "pct_crit": round(pct_crit, 3), "min": min(vals), "max": max(vals), "status": "ok"})
    return res


def multiplier(evals: list[dict]) -> float:
    """ضریب شتاب خوردگی رو‌به‌جلو از تداوم عبور از حدود (فقط متغیرهای دارای اثر خوردگی)."""
    m = 1.0
    for e in evals:
        if e.get("status") == "ok" and e.get("corrosion_effect"):
            m += 1.0 * (e["pct_std"] - e["pct_crit"]) + 3.0 * e["pct_crit"]
    return round(min(m, 3.0), 3)


def multipliers(conn: sqlite3.Connection, ids: list[str] | None = None) -> dict[str, float]:
    out = {}
    eids = ids or [r[0] for r in conn.execute("SELECT DISTINCT equipment_id FROM iow_limits")]
    for eid in eids:
        m = multiplier(evaluate(conn, eid))
        if m > 1.0:
            out[eid] = m
    return out


def refresh_alerts(conn: sqlite3.Connection, ids: list[str] | None = None) -> dict:
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    eids = ids or [r[0] for r in conn.execute("SELECT DISTINCT equipment_id FROM iow_limits")]
    n = 0
    for eid in eids:
        tag = (one(conn, "SELECT tag FROM equipment WHERE equipment_id=?", (eid,)) or {}).get("tag", eid)
        ev = [e for e in evaluate(conn, eid) if e["status"] == "ok"]
        bad = [e for e in ev if e["level"] in ("critical", "standard")]
        cur = conn.execute("SELECT alert_id FROM alerts WHERE equipment_id=? AND kind='iow' AND acknowledged=0", (eid,)).fetchone()
        if bad:
            sev = "critical" if any(e["level"] == "critical" for e in bad) else "high"
            msg = f"{tag}: خروج از پنجره IOW — " + "، ".join(f"{e['variable']}={e['latest']:.4g}{e['unit'] or ''} ({LEVEL_FA[e['level']]})" for e in bad)
            if cur:
                conn.execute("UPDATE alerts SET severity=?, message=?, created_at=? WHERE alert_id=?", (sev, msg, now, cur[0]))
            else:
                conn.execute("INSERT INTO alerts(equipment_id,severity,message,created_at,kind) VALUES(?,?,?,?,'iow')", (eid, sev, msg, now))
            n += 1
        elif cur:
            conn.execute("DELETE FROM alerts WHERE alert_id=?", (cur[0],))
    conn.commit()
    return {"excursions": n}
