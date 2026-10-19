"""منطق مشترک ورود داده (آپلود فایل، کانکتورهای CMMS/ERP، و ...)؛ هر ردیف اعتبارسنجی می‌شود."""
from __future__ import annotations

import sqlite3
from datetime import date

import pandas as pd

from ..db import scalar

EQ_COLS = ["tag", "equipment_type", "material", "fluid", "location", "install_date", "design_pressure_bar",
           "design_temp_c", "nominal_thickness_mm", "min_required_thickness_mm", "criticality", "status"]
REQUIRED = {
    "equipment": ["tag", "equipment_type", "material", "fluid", "install_date", "nominal_thickness_mm", "min_required_thickness_mm"],
    "inspections": ["equipment_id", "inspection_date"],
    "thickness": ["equipment_id", "inspection_id", "point_id", "measurement_date", "thickness_mm"],
    "ndt": ["equipment_id", "method", "date", "defect_type"],
}


def ingest_dataframe(conn: sqlite3.Connection, kind: str, df: pd.DataFrame, username: str):
    """returns (ok, bad, errors, touched_equipment_ids)"""
    ok = bad = 0
    errors: list[dict] = []
    eq_ids = {r[0]: r for r in conn.execute("SELECT equipment_id, nominal_thickness_mm, min_required_thickness_mm FROM equipment")}
    touched = set()
    for i, r in df.iterrows():
        try:
            r = r.where(pd.notna(r), None)
            if kind == "equipment":
                if float(r["min_required_thickness_mm"]) >= float(r["nominal_thickness_mm"]):
                    raise ValueError("ضخامت حداقل ≥ اسمی")
                date.fromisoformat(str(r["install_date"])[:10])
                n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(equipment_id,4) AS INTEGER)) FROM equipment") or 0) + 1
                v = [r.get(c) for c in EQ_COLS]
                v[5] = str(v[5])[:10]
                v[6] = v[6] if v[6] is not None else 0
                v[7] = v[7] if v[7] is not None else 25
                v[10] = int(v[10]) if v[10] is not None else 3
                v[11] = v[11] or "Active"
                conn.execute(f"INSERT INTO equipment(equipment_id,{','.join(EQ_COLS)}) VALUES(?,{','.join('?' * len(EQ_COLS))})", [f"EQ-{n:06d}"] + v)
            else:
                if r["equipment_id"] not in eq_ids:
                    raise ValueError("تجهیز ناشناخته")
                touched.add(r["equipment_id"])
                if kind == "inspections":
                    n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(inspection_id,5) AS INTEGER)) FROM inspections") or 0) + 1
                    d = str(r["inspection_date"])[:10]
                    date.fromisoformat(d)
                    conn.execute("INSERT INTO inspections VALUES(?,?,?,?,?,?,?)",
                                 (f"INS-{n:07d}", r["equipment_id"], d, r.get("inspection_type") or "Periodic", r.get("inspector") or username,
                                  r.get("method") or "UT", r.get("remarks") or ""))
                elif kind == "thickness":
                    th = float(r["thickness_mm"])
                    if not (0 < th < 500):
                        raise ValueError("ضخامت خارج از محدوده")
                    if not scalar(conn, "SELECT 1 FROM inspections WHERE inspection_id=? AND equipment_id=?", (r["inspection_id"], r["equipment_id"])):
                        raise ValueError("بازرسی ناشناخته")
                    n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(thickness_id,5) AS INTEGER)) FROM thickness_measurements") or 0) + 1
                    _, nom, tm = eq_ids[r["equipment_id"]]
                    conn.execute("INSERT INTO thickness_measurements VALUES(?,?,?,?,?,?,?,?,?)",
                                 (f"THK-{n:08d}", r["inspection_id"], r["equipment_id"], r["point_id"], str(r["measurement_date"])[:10], th, nom, tm, None))
                else:
                    n = (scalar(conn, "SELECT MAX(CAST(SUBSTR(ndt_id,5) AS INTEGER)) FROM ndt_records") or 0) + 1
                    conn.execute("INSERT INTO ndt_records(ndt_id,equipment_id,inspection_id,method,date,defect_type,defect_size_mm,defect_depth_mm,"
                                 "defect_length_mm,result,confidence,inspector,priority_score) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                                 (f"NDT-{n:07d}", r["equipment_id"], r.get("inspection_id"), r["method"], str(r["date"])[:10], r["defect_type"],
                                  r.get("defect_size_mm") or 0, r.get("defect_depth_mm") or 0, r.get("defect_length_mm") or 0,
                                  r.get("result") or "Monitor", r.get("confidence") or 0.8, r.get("inspector") or username, 0))
            ok += 1
        except Exception as ex:
            bad += 1
            if len(errors) < 50:
                errors.append({"row": int(i) + 2, "error": str(ex)})
    conn.commit()
    return ok, bad, errors, touched
