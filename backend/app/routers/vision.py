"""تحلیل تصاویر خوردگی (بازرسی چشمی/پهپاد/ربات) و داده سناریوهای پهپاد."""
from __future__ import annotations

import io
import json
import sqlite3
from datetime import date

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, Response
from PIL import Image, ImageDraw
from pydantic import BaseModel, Field

from .. import config
from ..db import get_conn, one, rows, scalar
from ..security import current_user, require
from ..services import audit, vision
from ..visual_seed import save_and_analyze

router = APIRouter(prefix="/api", tags=["vision"])
SOURCES = {"drone": "پهپاد", "handheld": "دوربین دستی", "robot": "ربات"}


@router.post("/vision/analyze")
async def analyze(file: UploadFile = File(...), equipment_id: str | None = Form(None), source: str = Form("handheld"),
                  save: bool = Form(False), conn: sqlite3.Connection = Depends(get_conn),
                  user=Depends(require("inspector", "ndt", "corrosion"))):
    """تحلیل تصویر خوردگی: درصد پوشش، درجه ASTM D610، شدت و توصیف (در صورت save ذخیره می‌شود)."""
    raw = await file.read()
    if len(raw) > 25 * 1024 * 1024:
        raise HTTPException(413, "حجم تصویر بیش از ۲۵ مگابایت است")
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception:
        raise HTTPException(422, "تصویر نامعتبر است")
    if source not in SOURCES:
        raise HTTPException(422, "منبع باید drone / handheld / robot باشد")
    res = vision.analyze_corrosion(img)
    res.pop("_mask")
    if save:
        if not equipment_id or not one(conn, "SELECT 1 x FROM equipment WHERE equipment_id=? AND is_deleted=0", (equipment_id,)):
            raise HTTPException(422, "برای ذخیره، equipment_id معتبر لازم است")
        n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(image_id,5) AS INTEGER)) FROM visual_inspections") or 0) + 1
        iid = f"VIS-{n:05d}"
        save_and_analyze(conn, iid, img, equipment_id, source, date.today().isoformat(), False, commit=True)
        audit.log(conn, user["username"], "vision_save", "visual", iid, {"equipment_id": equipment_id, "grade": res["rust_grade"]})
        res["image_id"] = iid
    return res


def _row(conn, image_id):
    r = one(conn, "SELECT v.*, e.tag FROM visual_inspections v LEFT JOIN equipment e USING(equipment_id) WHERE image_id=?", (image_id,))
    if not r:
        raise HTTPException(404, "تصویر یافت نشد")
    return r


@router.get("/vision/images")
def images(equipment_id: str | None = None, min_grade: int | None = Query(None, ge=1, le=10), max_grade: int | None = Query(None, ge=1, le=10),
           source: str | None = None, review_status: str | None = None, sort: str = "worst", page: int = 1,
           page_size: int = Query(24, le=100), conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    where, p = ["1=1"], []
    for col, v in (("v.equipment_id", equipment_id), ("v.source", source), ("v.review_status", review_status)):
        if v:
            where.append(f"{col}=?"); p.append(v)
    if min_grade:
        where.append("v.rust_grade>=?"); p.append(min_grade)
    if max_grade:
        where.append("v.rust_grade<=?"); p.append(max_grade)
    w = " AND ".join(where)
    order = {"worst": "v.rust_grade ASC, v.corrosion_pct DESC", "new": "v.captured_at DESC"}.get(sort, "v.image_id")
    total = scalar(conn, f"SELECT COUNT(*) FROM visual_inspections v WHERE {w}", p)
    items = rows(conn, f"SELECT v.*, e.tag FROM visual_inspections v LEFT JOIN equipment e USING(equipment_id) WHERE {w} ORDER BY {order} LIMIT ? OFFSET ?",
                 p + [page_size, (max(page, 1) - 1) * page_size])
    return {"total": total, "items": items}


@router.get("/vision/images/{image_id}")
def image_detail(image_id: str, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    return _row(conn, image_id)


@router.get("/vision/images/{image_id}/file")
def image_file(image_id: str, overlay: bool = False, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    r = _row(conn, image_id)
    path = config.DATA_DIR / r["file"]
    if not path.exists():
        raise HTTPException(404, "فایل تصویر موجود نیست")
    if overlay:
        return Response(vision.overlay_png(Image.open(path)), media_type="image/png")
    return FileResponse(path, media_type="image/jpeg")


class Review(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")


@router.post("/vision/images/{image_id}/review")
def review(image_id: str, body: Review, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("inspector", "ndt", "corrosion"))):
    _row(conn, image_id)
    st = "approved" if body.decision == "approve" else "rejected"
    conn.execute("UPDATE visual_inspections SET review_status=?, reviewed_by=? WHERE image_id=?", (st, user["username"], image_id))
    audit.log(conn, user["username"], f"vision_{body.decision}", "visual", image_id)
    return {"ok": True, "review_status": st}


@router.get("/vision/summary")
def summary(conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    """خلاصه وضعیت تصاویر و سناریوهای پهپاد برای داشبورد."""
    tot = one(conn, "SELECT COUNT(*) n, ROUND(AVG(corrosion_pct),2) avg_pct, SUM(rust_grade<=4) severe, SUM(review_status='pending') pending, "
                    "SUM(is_synthetic) synthetic FROM visual_inspections")
    sev = rows(conn, "SELECT severity, COUNT(*) n FROM visual_inspections GROUP BY 1 ORDER BY MIN(rust_grade)")
    grades = rows(conn, "SELECT rust_grade g, COUNT(*) n FROM visual_inspections GROUP BY 1 ORDER BY 1")
    src = rows(conn, "SELECT source, COUNT(*) n, ROUND(AVG(corrosion_pct),2) avg_pct FROM visual_inspections GROUP BY 1")
    for s in src:
        s["source_fa"] = SOURCES.get(s["source"], s["source"])
    worst = rows(conn, "SELECT v.image_id, v.equipment_id, e.tag, v.source, v.captured_at, v.corrosion_pct, v.rust_grade, v.severity, v.description, v.is_synthetic "
                       "FROM visual_inspections v LEFT JOIN equipment e USING(equipment_id) ORDER BY v.rust_grade ASC, v.corrosion_pct DESC LIMIT 6")
    for w in worst:
        w["source_fa"] = SOURCES.get(w["source"], w["source"])
    uav = rows(conn, "SELECT map, level, COUNT(*) instances, ROUND(AVG(n_defects),1) avg_defects, ROUND(AVG(n_seeds),1) avg_seeds, "
                     "ROUND(AVG(mean_spread_px),1) avg_spread, ROUND(AVG(density_pct),1) avg_density FROM uav_instances GROUP BY 1,2 ORDER BY 1, "
                     "CASE level WHEN 'simple' THEN 0 WHEN 'average' THEN 1 ELSE 2 END")
    samples = rows(conn, "SELECT instance_id, map, level, n_defects, description FROM uav_instances WHERE instance=1 ORDER BY map, "
                         "CASE level WHEN 'simple' THEN 0 WHEN 'average' THEN 1 ELSE 2 END")
    return {"images": tot, "severity": sev, "grades": grades, "sources": src, "worst": worst,
            "uav": {"instances": scalar(conn, "SELECT COUNT(*) FROM uav_instances"), "by_group": uav, "samples": samples,
                    "source": "Zenodo 10809418 (CC-BY-4.0) — سناریوهای شبیه‌سازی‌شده، نه عکس واقعی"},
            "note": "تصاویر با علامت «مصنوعی» برای دمو تولید شده‌اند؛ تحلیل خودکار پیشنهادی است و نیاز به تأیید کارشناس دارد."}


@router.get("/uav/instances/{map_id:path}/map.png")
def uav_map(map_id: str, conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    """رندر نقشه سناریوی پهپاد: شبکه لوله (خاکستری)، عیوب (قرمز)، هسته‌های آغازین (زرد)."""
    r = one(conn, "SELECT * FROM uav_instances WHERE instance_id=?", (map_id,))
    net = one(conn, "SELECT points FROM uav_network WHERE map=?", (r["map"],)) if r else None
    if not r or not net:
        raise HTTPException(404, "سناریو یافت نشد")
    nw, de, se = json.loads(net["points"]), json.loads(r["defects"]), json.loads(r["seeds"])
    xs, ys = [p[0] for p in nw], [p[1] for p in nw]
    x0, y0, W, H, pad = min(xs), min(ys), 520, 520, 14
    sc = min((W - 2 * pad) / max(max(xs) - x0, 1), (H - 2 * pad) / max(max(ys) - y0, 1))
    T = lambda p: (pad + (p[0] - x0) * sc, pad + (p[1] - y0) * sc)  # noqa: E731
    img = Image.new("RGB", (W, H), (247, 249, 251))
    d = ImageDraw.Draw(img)
    for p in nw:
        x, y = T(p); d.ellipse([x - 1, y - 1, x + 1, y + 1], fill=(150, 160, 172))
    for p in de:
        x, y = T(p); d.ellipse([x - 2.5, y - 2.5, x + 2.5, y + 2.5], fill=(200, 30, 50))
    for p in se:
        x, y = T(p); d.ellipse([x - 6, y - 6, x + 6, y + 6], outline=(230, 160, 0), width=3)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return Response(buf.getvalue(), media_type="image/png")
