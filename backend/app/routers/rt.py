"""تفسیر داده‌ها: رادیوگرافی (RT) فیلم/تصویر/ویدئو + خلاصهٔ یکپارچهٔ تمام داده‌های تفسیری (RT، NDT، تصاویر، پهپاد)."""
from __future__ import annotations

import base64
import io
import json
import sqlite3
from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image
from pydantic import BaseModel, Field

from .. import config
from ..db import get_conn, one, rows, scalar
from ..security import current_user, require
from ..services import audit, engine, rt

router = APIRouter(prefix="/api/rt", tags=["rt"])
ROLES = ("inspector", "ndt")
NDT_TYPE = {"crack": "Crack", "porosity": "Porosity", "cluster_porosity": "Porosity", "slag": "Slag", "tungsten": "Slag",
            "lack_of_fusion": "Lack of Fusion", "incomplete_penetration": "Lack of Fusion", "undercut": "Lack of Fusion"}
SEV = {"crack": 5, "lack_of_fusion": 4, "incomplete_penetration": 4, "slag": 3, "cluster_porosity": 3, "undercut": 3, "tungsten": 2, "porosity": 2, "unknown": 1}
_val_cache: dict = {}


def _clean(an: dict) -> dict:
    return {k: v for k, v in an.items() if not k.startswith("_")}


def save_film(conn: sqlite3.Connection, film_id: str, an: dict, img: Image.Image, equipment_id, weld_id, source, captured, pixel_mm, wall_mm,
              n_frames=1, synthetic=False, gt=None, user="system", link_ndt=True) -> str | None:
    fn = f"{config.RT_DIR.name}/{film_id}.png"
    img.convert("L").save(config.DATA_DIR / fn)
    ndt_id = None
    if link_ndt and equipment_id:
        worst = max(an["indications"], key=lambda d: (d["verdict"] == "reject", SEV.get(d["type"], 0), d["length_mm"]), default=None)
        n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(ndt_id,5) AS INTEGER)) FROM ndt_records") or 0) + 1
        ndt_id = f"NDT-{n:07d}"
        res = {"Accept": "Accept", "Reject": "Reject"}.get(an["result"], "Monitor")
        prio = 0 if worst is None else min(100, SEV.get(worst["type"], 1) * 15 + (25 if an["result"] == "Reject" else 0) + worst["length_mm"] * 0.5)
        conn.execute("INSERT INTO ndt_records(ndt_id,equipment_id,inspection_id,method,date,defect_type,defect_size_mm,defect_depth_mm,defect_length_mm,"
                     "result,confidence,inspector,signal_file,priority_score,review_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending')",
                     (ndt_id, equipment_id, None, "RT", captured, NDT_TYPE.get(worst["type"], "None") if worst else "None",
                      worst["width_mm"] if worst else 0, None, worst["length_mm"] if worst else 0, res,
                      worst["confidence"] if worst else 0.9, user, None, round(prio, 1)))
    conn.execute("INSERT OR REPLACE INTO rt_films(film_id,equipment_id,weld_id,source,file,captured_at,width,height,pixel_mm,wall_mm,n_frames,n_indications,"
                 "result,summary,quality_flags,analysis,ground_truth,is_synthetic,review_status,ndt_id,analyzed_at) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,'pending',?,datetime('now'))",
                 (film_id, equipment_id, weld_id, source, fn, captured, an["size"][0], an["size"][1], pixel_mm, wall_mm, n_frames,
                  len(an["indications"]), an["result"], an["summary"], "؛ ".join(an["quality"]["flags"]),
                  json.dumps({k: v for k, v in _clean(an).items() if k != "overlay"}, ensure_ascii=False), json.dumps(gt) if gt else None, int(synthetic), ndt_id))
    return ndt_id


def next_id(conn) -> str:
    return f"RT-{(scalar(conn, 'SELECT MAX(CAST(SUBSTR(film_id,4) AS INTEGER)) FROM rt_films') or 0) + 1:05d}"


@router.post("/analyze")
async def analyze(file: UploadFile = File(...), equipment_id: str | None = Form(None), weld_id: str = Form(""), source: str = Form("film"),
                  pixel_mm: float = Form(0.2), wall_mm: float = Form(10.0), vertical_weld: bool = Form(False), calibrated: bool = Form(False),
                  save: bool = Form(False), conn: sqlite3.Connection = Depends(get_conn), user=Depends(require(*ROLES))):
    """تفسیر رادیوگراف/فیلم: تصویر تکی، GIF/TIFF چندفریم یا ویدئو (با OpenCV). با save=true ذخیره و به رکورد NDT (روش RT) پیوند می‌خورد."""
    raw = await file.read()
    if len(raw) > 60 * 1024 * 1024:
        raise HTTPException(413, "حجم فایل بیش از ۶۰ مگابایت است")
    if source not in rt.SOURCES:
        raise HTTPException(422, "منبع باید film / cr / dr / video باشد")
    if not (0.005 <= pixel_mm <= 5) or not (1 <= wall_mm <= 200):
        raise HTTPException(422, "اندازه پیکسل (۰٫۰۰۵–۵ mm) یا ضخامت جداره (۱–۲۰۰ mm) نامعتبر است")
    try:
        frames = rt.load_frames(raw, file.filename or "")
    except ValueError as ex:
        raise HTTPException(422, str(ex))
    except Exception:
        raise HTTPException(422, "فایل تصویر/فیلم نامعتبر است")
    an = rt.analyze_sequence(frames, pixel_mm=pixel_mm, wall_mm=wall_mm, calibrated=calibrated, vertical_weld=vertical_weld)
    integ = an.pop("_integrated", frames[0])
    an["overlay"] = "data:image/png;base64," + base64.b64encode(rt.overlay_png(integ, an)).decode()
    if save:
        if not equipment_id or not one(conn, "SELECT 1 x FROM equipment WHERE equipment_id=? AND is_deleted=0", (equipment_id,)):
            raise HTTPException(422, "برای ذخیره، equipment_id معتبر لازم است")
        fid = next_id(conn)
        an["ndt_id"] = save_film(conn, fid, an, integ, equipment_id, weld_id, source, date.today().isoformat(), pixel_mm, wall_mm, len(frames),
                                 user=user["username"])
        an["film_id"] = fid
        audit.log(conn, user["username"], "rt_save", "rt", fid, {"equipment_id": equipment_id, "result": an["result"], "n": len(an["indications"])})
        conn.commit()
    return an


def _film(conn, fid):
    r = one(conn, "SELECT f.*, e.tag FROM rt_films f LEFT JOIN equipment e USING(equipment_id) WHERE film_id=?", (fid,))
    if not r:
        raise HTTPException(404, "رادیوگراف یافت نشد")
    return r


@router.get("/films")
def films(equipment_id: str | None = None, result: str | None = None, review_status: str | None = None, source: str | None = None,
          page: int = 1, page_size: int = Query(12, le=100), conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    where, p = ["1=1"], []
    for col, v in (("f.equipment_id", equipment_id), ("f.result", result), ("f.review_status", review_status), ("f.source", source)):
        if v:
            where.append(f"{col}=?"); p.append(v)
    w = " AND ".join(where)
    total = scalar(conn, f"SELECT COUNT(*) FROM rt_films f WHERE {w}", p)
    items = rows(conn, "SELECT f.film_id,f.equipment_id,f.weld_id,f.source,f.captured_at,f.n_frames,f.n_indications,f.result,f.summary,f.quality_flags,"
                       "f.is_synthetic,f.review_status,f.ndt_id,e.tag FROM rt_films f LEFT JOIN equipment e USING(equipment_id) "
                       f"WHERE {w} ORDER BY CASE f.result WHEN 'Reject' THEN 0 WHEN 'Monitor' THEN 1 WHEN 'Retake' THEN 2 ELSE 3 END, f.n_indications DESC, f.film_id "
                       "LIMIT ? OFFSET ?", p + [page_size, (max(page, 1) - 1) * page_size])
    for it in items:
        it["source_fa"] = rt.SOURCES.get(it["source"], it["source"])
    return {"total": total, "items": items}


@router.get("/films/{film_id}")
def film_detail(film_id: str, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    r = _film(conn, film_id)
    r["analysis"] = json.loads(r["analysis"]) if r["analysis"] else None
    r["source_fa"] = rt.SOURCES.get(r["source"], r["source"])
    r.pop("ground_truth", None)
    return r


@router.get("/films/{film_id}/file")
def film_file(film_id: str, overlay: bool = False, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    r = _film(conn, film_id)
    path = config.DATA_DIR / r["file"]
    if not path.exists():
        raise HTTPException(404, "فایل تصویر موجود نیست")
    if overlay:
        an = json.loads(r["analysis"])
        return Response(rt.overlay_png(Image.open(path), an), media_type="image/png")
    return FileResponse(path, media_type="image/png")


class Review(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    result: str | None = Field(None, pattern="^(Accept|Monitor|Reject|Retake)$")
    comment: str = ""


@router.post("/films/{film_id}/review")
def review(film_id: str, body: Review, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require(*ROLES))):
    """Human-in-the-Loop: تأیید/رد یا اصلاح نتیجه توسط بازرس RT؛ نتیجه به رکورد NDT پیوندی نیز اعمال می‌شود."""
    r = _film(conn, film_id)
    st = "approved" if body.decision == "approve" else "rejected"
    res = body.result or r["result"]
    conn.execute("UPDATE rt_films SET review_status=?, reviewed_by=?, review_comment=?, result=? WHERE film_id=?", (st, user["username"], body.comment, res, film_id))
    if r["ndt_id"]:
        conn.execute("UPDATE ndt_records SET review_status=?, reviewed_by=?, reviewed_at=?, review_comment=?, result=? WHERE ndt_id=?",
                     (st, user["username"], datetime.now(timezone.utc).isoformat(timespec="seconds"), body.comment, "Monitor" if res == "Retake" else res, r["ndt_id"]))
    audit.log(conn, user["username"], f"rt_{body.decision}", "rt", film_id, {"before": r["result"], "after": res, "comment": body.comment})
    conn.commit()
    if r["equipment_id"]:
        engine.recompute(conn, [r["equipment_id"]])
    return {"ok": True, "review_status": st, "result": res}


@router.get("/validation")
def validation(refresh: bool = False, _=Depends(current_user)):
    """خودآزمایی روی رادیوگراف مصنوعی با حقیقت زمینی (نه جایگزین اعتبارسنجی روی فیلم واقعی)."""
    if refresh or "v" not in _val_cache:
        _val_cache["v"] = rt.self_test(60)
    return _val_cache["v"]


@router.get("/criteria")
def criteria(wall_mm: float = Query(10.0, ge=1, le=200), _=Depends(current_user)):
    return rt.default_criteria(wall_mm)


@router.get("/summary")
def summary(conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    """خلاصه یکپارچه: RT، سایر روش‌های NDT و تصاویر (برای صفحه «تفسیر داده‌ها»)."""
    f = one(conn, "SELECT COUNT(*) n, SUM(result='Reject') reject, SUM(result='Monitor') monitor, SUM(result='Retake') retake, SUM(result='Accept') accept, "
                  "SUM(review_status='pending') pending, SUM(is_synthetic) synthetic, SUM(n_frames>1) sequences FROM rt_films")
    res = {k: (v or 0) for k, v in f.items()}
    types: dict[str, int] = {}
    for (a,) in conn.execute("SELECT analysis FROM rt_films WHERE analysis IS NOT NULL"):
        for t, n in json.loads(a).get("counts", {}).items():
            types[t] = types.get(t, 0) + n
    by_type = [{"type": t, "type_fa": rt.TYPES[t][1], "iso": rt.TYPES[t][0], "n": n} for t, n in sorted(types.items(), key=lambda x: -x[1])]
    methods = rows(conn, "SELECT method, COUNT(*) n, SUM(defect_type!='None') defects, SUM(review_status='pending') pending FROM ndt_records GROUP BY 1 ORDER BY n DESC")
    return {"rt": res, "by_type": by_type, "ndt_methods": methods, "sources": rt.SOURCES,
            "note": "رادیوگراف‌های «مصنوعی» برای دمو تولید شده‌اند؛ تفسیر خودکار پیشنهادی است و نیاز به تأیید بازرس RT سطح ۲/۳ دارد."}
