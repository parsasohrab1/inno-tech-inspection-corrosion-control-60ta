"""RBI کمّی (API 581 پارامتریک)، IOW (API 584)، FFS (API 579 غربالگری) و CUI."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta, timezone

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..db import get_conn, one, rows, scalar
from ..security import current_user, require
from ..services import audit, engine, ffs, iow, rbi581

router = APIRouter(prefix="/api", tags=["engineering"])


def _eq(conn, eid):
    e = one(conn, "SELECT * FROM equipment WHERE equipment_id=? AND is_deleted=0", (eid,))
    if not e:
        raise HTTPException(404, "تجهیز یافت نشد")
    return e


def _effectiveness(conn, eid) -> str:
    """اثربخشی بازرسی (A–E) از روش‌های ۳ بازرسی اخیر (تقریب ساده)."""
    ms = [r[0] for r in conn.execute("SELECT method FROM inspections WHERE equipment_id=? ORDER BY inspection_date DESC LIMIT 3", (eid,))]
    if any(m in ("PAUT", "ToFD") for m in ms):
        return "B"
    if "UT" in ms:
        return "C"
    if "RT" in ms:
        return "C"
    return "E" if ms else "E"


# --------------------------------------------------------------- RBI 581
@router.get("/rbi581/tables")
def rbi_tables(_=Depends(current_user)):
    return {"tables": rbi581.tables(), "override_file": str(rbi581.TABLE_FILE),
            "disclaimer": "مقادیر پارامتریک/نماینده‌اند، نه جداول رسمی API 581."}


@router.get("/rbi581/ranking")
def rbi_ranking(limit: int = Query(30, le=500), effectiveness: str | None = Query(None, pattern="^[A-E]$"),
                conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    eqs = rows(conn, "SELECT e.*, r.corrosion_rate_mm_per_year rate FROM equipment e JOIN risk_assessments r USING(equipment_id) "
                     "WHERE e.is_deleted=0 AND e.status!='Out of Service'")
    hist = engine.load_histories(conn)
    ninsp = {r[0]: r[1] for r in conn.execute("SELECT equipment_id, COUNT(*) FROM inspections GROUP BY 1")}
    out = []
    for e in eqs:
        a = rbi581.assess(e, hist.get(e["equipment_id"], []), ninsp.get(e["equipment_id"], 0), e["rate"], effectiveness or _effectiveness(conn, e["equipment_id"]), horizon_years=5)
        if a:
            out.append({"equipment_id": e["equipment_id"], "tag": e["tag"], "equipment_type": e["equipment_type"], "df": a["thinning"]["df"], "art": a["thinning"]["art"],
                        "pf": a["pf"], "pf_category": a["pf_category"], "cof_category": a["consequence"]["cof_category"], "area_ft2": a["consequence"]["area_ft2"],
                        "risk_per_year": a["risk_per_year"], "risk_class": a["risk_class"], "years_to_target": a["years_to_target_risk"]})
    out.sort(key=lambda x: -x["risk_per_year"])
    semi = {r["equipment_id"]: r["risk_score"] for r in rows(conn, "SELECT equipment_id, risk_score FROM risk_assessments")}
    xs = [semi[o["equipment_id"]] for o in out if o["equipment_id"] in semi]
    ys = [o["risk_per_year"] for o in out if o["equipment_id"] in semi]
    rho = None
    if len(xs) > 10:
        from scipy.stats import spearmanr
        rho = round(float(spearmanr(xs, ys).statistic), 3)
    classes = {}
    for o in out:
        classes[o["risk_class"]] = classes.get(o["risk_class"], 0) + 1
    for i, o in enumerate(out[:limit], 1):
        o["rank"] = i
    return {"items": out[:limit], "total": len(out), "by_class": classes, "currency": rbi581.tables()["currency"],
            "spearman_vs_semi_quantitative": rho, "disclaimer": "RBI کمّی پارامتریک؛ منطبق بر API 581 گواهی‌شده نیست."}


@router.get("/rbi581/{eid}")
def rbi_one(eid: str, effectiveness: str | None = Query(None, pattern="^[A-E]$"), horizon_years: int = Query(10, ge=1, le=30),
            conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    e = _eq(conn, eid)
    r = one(conn, "SELECT corrosion_rate_mm_per_year rate FROM risk_assessments WHERE equipment_id=?", (eid,))
    hist = engine.load_histories(conn, [eid]).get(eid, [])
    if not r or not hist:
        raise HTTPException(422, "داده ضخامت/ارزیابی برای این تجهیز موجود نیست")
    n = scalar(conn, "SELECT COUNT(*) FROM inspections WHERE equipment_id=?", (eid,))
    return rbi581.assess(e, hist, n, r["rate"], effectiveness or _effectiveness(conn, eid), horizon_years=horizon_years)


# ------------------------------------------------------------------- IOW
@router.get("/iow/status")
def iow_status(level: str | None = Query(None, pattern="^(critical|standard|informational|normal)$"), limit: int = Query(50, le=500),
               conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    eids = [r[0] for r in conn.execute("SELECT DISTINCT equipment_id FROM process_readings")]
    tags = {r["equipment_id"]: r for r in rows(conn, "SELECT equipment_id, tag, equipment_type FROM equipment")}
    counts = {"critical": 0, "standard": 0, "informational": 0, "normal": 0}
    items = []
    for eid in eids:
        ev = [e for e in iow.evaluate(conn, eid) if e["status"] == "ok"]
        if not ev:
            continue
        worst = max((e["level"] for e in ev), key=iow.LEVELS.index)
        counts[worst] += 1
        if level and worst != level:
            continue
        items.append({"equipment_id": eid, "tag": tags[eid]["tag"], "equipment_type": tags[eid]["equipment_type"], "level": worst, "level_fa": iow.LEVEL_FA[worst],
                      "multiplier": iow.multiplier(ev),
                      "variables": [{"variable": e["variable"], "unit": e["unit"], "latest": e["latest"], "level": e["level"], "pct_std": e["pct_std"], "pct_crit": e["pct_crit"]}
                                    for e in ev if e["level"] != "normal"]})
    items.sort(key=lambda i: (-iow.LEVELS.index(i["level"]), -i["multiplier"]))
    return {"monitored_equipment": len(eids), "counts": counts, "items": items[:limit]}


@router.get("/iow/{eid}")
def iow_one(eid: str, days: int = Query(30, ge=1, le=365), conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    _eq(conn, eid)
    ev = iow.evaluate(conn, eid, days)
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    series = {}
    for e in ev:
        series[e["variable"]] = [[r["ts"], r["value"]] for r in rows(conn, "SELECT ts, value FROM process_readings WHERE equipment_id=? AND variable=? AND ts>=? ORDER BY ts",
                                                                      (eid, e["variable"], since))][-400:]
    return {"equipment_id": eid, "evaluation": ev, "corrosion_multiplier": iow.multiplier(ev), "series": series,
            "note": "حدود پیش‌فرض نمونه‌اند؛ باید توسط مهندس خوردگی/فرایند برای هر مدار تعیین و تأیید شوند."}


class Limit(BaseModel):
    variable: str = Field(min_length=1, max_length=40)
    unit: str | None = None
    crit_low: float | None = None
    std_low: float | None = None
    std_high: float | None = None
    crit_high: float | None = None
    info_low: float | None = None
    info_high: float | None = None
    corrosion_effect: str = ""


@router.put("/iow/{eid}/limits")
def iow_set_limits(eid: str, body: list[Limit], conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("corrosion", "rbi", "manager"))):
    _eq(conn, eid)
    for l in body:
        hi = [x for x in (l.info_high, l.std_high, l.crit_high) if x is not None]
        lo = [x for x in (l.crit_low, l.std_low, l.info_low) if x is not None]
        if hi != sorted(hi) or lo != sorted(lo):
            raise HTTPException(422, f"ترتیب حدود برای {l.variable} نامعتبر است (info ≤ standard ≤ critical)")
        conn.execute("INSERT INTO iow_limits(equipment_id,variable,unit,crit_low,std_low,std_high,crit_high,info_low,info_high,corrosion_effect) VALUES(?,?,?,?,?,?,?,?,?,?) "
                     "ON CONFLICT(equipment_id,variable) DO UPDATE SET unit=excluded.unit, crit_low=excluded.crit_low, std_low=excluded.std_low, std_high=excluded.std_high, "
                     "crit_high=excluded.crit_high, info_low=excluded.info_low, info_high=excluded.info_high, corrosion_effect=excluded.corrosion_effect",
                     (eid, l.variable, l.unit, l.crit_low, l.std_low, l.std_high, l.crit_high, l.info_low, l.info_high, l.corrosion_effect))
    conn.commit()
    audit.log(conn, user["username"], "iow_limits", "equipment", eid, {"variables": [l.variable for l in body]})
    res = iow.refresh_alerts(conn, [eid])
    engine.recompute(conn, [eid])
    return {"ok": True, **res}


@router.post("/iow/evaluate")
def iow_evaluate(conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("corrosion", "rbi", "manager"))):
    res = iow.refresh_alerts(conn)
    rc = engine.recompute(conn)
    audit.log(conn, user["username"], "iow_evaluate", "iow", "ALL", {**res, **rc})
    return {**res, **rc}


# ------------------------------------------------------------------- FFS
class FFSIn(BaseModel):
    s_mm: float | None = Field(None, gt=0, le=20000)
    fca_mm: float | None = Field(None, ge=0, le=50)
    mawp_bar: float | None = Field(None, gt=0)
    d_mm: float | None = Field(None, gt=0)
    life_years: float = Field(5.0, gt=0, le=50)


@router.post("/ffs/{eid}")
def ffs_assess(eid: str, body: FFSIn, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("corrosion", "rbi", "inspector", "manager"))):
    e = _eq(conn, eid)
    last = one(conn, "SELECT inspection_id FROM inspections WHERE equipment_id=? ORDER BY inspection_date DESC LIMIT 1", (eid,))
    pts = [r[0] for r in conn.execute("SELECT thickness_mm FROM thickness_measurements WHERE inspection_id=?", (last["inspection_id"],))] if last else []
    if not pts:
        raise HTTPException(422, "داده ضخامت‌سنجی برای این تجهیز موجود نیست")
    rate = (one(conn, "SELECT corrosion_rate_mm_per_year r FROM risk_assessments WHERE equipment_id=?", (eid,)) or {"r": 0.1})["r"]
    res = ffs.assess(e, float(min(pts)), float(np.mean(pts)), rate, body.s_mm, body.fca_mm, body.mawp_bar, body.d_mm, body.life_years)
    audit.log(conn, user["username"], "ffs_screen", "equipment", eid, {"verdict": res["verdict"], "rsf": res["local_thin_area"]["rsf"]})
    return {"equipment_id": eid, "tag": e["tag"], **res}


# ------------------------------------------------------------------- CUI
def _cui(conn, e):
    age = None
    try:
        age = (datetime.now().year - int(str(e["install_date"])[:4]))
    except Exception:
        pass
    last_t = one(conn, "SELECT value FROM process_readings WHERE equipment_id=? AND variable='temperature_c' ORDER BY ts DESC LIMIT 1", (e["equipment_id"],))
    return ffs.cui_assess(e, last_t["value"] if last_t else None, age)


@router.get("/cui/ranking")
def cui_ranking(limit: int = Query(30, le=500), conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    out = []
    for e in rows(conn, "SELECT * FROM equipment WHERE is_deleted=0 AND insulated=1 AND status!='Out of Service'"):
        c = _cui(conn, e)
        out.append({"equipment_id": e["equipment_id"], "tag": e["tag"], "equipment_type": e["equipment_type"], "score": c["score"], "level": c["level"],
                    "level_fa": c["level_fa"], "mechanism": c["mechanism"], "insulation_type": e["insulation_type"], "coating": e["coating_condition"], "climate": e["climate"]})
    out.sort(key=lambda x: -x["score"])
    levels = {}
    for o in out:
        levels[o["level"]] = levels.get(o["level"], 0) + 1
    return {"items": out[:limit], "total": len(out), "by_level": levels}


@router.get("/cui/{eid}")
def cui_one(eid: str, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    e = _eq(conn, eid)
    return {"equipment_id": eid, "tag": e["tag"], **_cui(conn, e)}
