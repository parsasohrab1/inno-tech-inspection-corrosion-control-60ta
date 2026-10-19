"""مدیریت یکپارچه‌سازی با CMMS/ERP/DCS و دستور کار."""
from __future__ import annotations

import hmac
import json
import os
import sqlite3

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field

from ..db import get_conn, one, rows
from ..security import current_user, require
from ..services import audit, integrations as svc

router = APIRouter(prefix="/api", tags=["integrations"])
REQUIRED_CFG = {"rest_pull": ["url", "target", "columns"], "sql_pull": ["dsn", "query", "target", "columns"], "csv_file": ["path", "target", "columns"],
                "pi_webapi": ["base_url", "tags"], "opcua": ["endpoint", "nodes"], "readings_rest": ["url"], "cmms_rest": ["base_url"], "csv_export": ["path"]}


class IntegrationIn(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    kind: str
    config: dict = {}
    enabled: bool = True


def _public(r: dict) -> dict:
    cfg = json.loads(r["config"])
    for k in ("headers",):  # هدرها ممکن است حاوی اسرار باشند
        if k in cfg:
            cfg[k] = {h: "***" for h in cfg[k]}
    return {**r, "config": cfg, "direction_fa": "ورودی" if r["direction"] == "inbound" else "خروجی"}


@router.get("/integrations/kinds")
def kinds(_=Depends(current_user)):
    return [{"kind": k, "direction": d, "description": t, "required_config": REQUIRED_CFG[k]} for k, (d, t) in svc.KINDS.items()]


@router.get("/integrations")
def list_integrations(conn: sqlite3.Connection = Depends(get_conn), _=Depends(require("manager", "asset"))):
    return [_public(r) for r in rows(conn, "SELECT * FROM integrations ORDER BY integration_id")]


@router.post("/integrations", status_code=201)
def create_integration(body: IntegrationIn, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require())):
    if body.kind not in svc.KINDS:
        raise HTTPException(422, "نوع یکپارچه‌سازی نامعتبر: " + ", ".join(svc.KINDS))
    miss = [k for k in REQUIRED_CFG[body.kind] if k not in body.config]
    if miss:
        raise HTTPException(422, "کلیدهای الزامی config: " + ", ".join(miss))
    for key in ("url", "base_url"):
        if key in body.config:
            try:
                svc.check_url(body.config[key])
            except ValueError as ex:
                raise HTTPException(422, str(ex))
    if "password" in body.config or "token" in body.config:
        raise HTTPException(422, "اسرار را در config ذخیره نکنید؛ از auth_env (نام متغیر محیطی) استفاده کنید")
    if one(conn, "SELECT 1 x FROM integrations WHERE name=?", (body.name,)):
        raise HTTPException(409, "نام تکراری است")
    cur = conn.execute("INSERT INTO integrations(name,kind,direction,config,enabled) VALUES(?,?,?,?,?)",
                       (body.name, body.kind, svc.KINDS[body.kind][0], json.dumps(body.config, ensure_ascii=False), int(body.enabled)))
    conn.commit()
    audit.log(conn, user["username"], "integration_create", "integration", str(cur.lastrowid), {"name": body.name, "kind": body.kind})
    return {"integration_id": cur.lastrowid}


@router.patch("/integrations/{iid}")
def toggle(iid: int, enabled: bool, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require())):
    conn.execute("UPDATE integrations SET enabled=? WHERE integration_id=?", (int(enabled), iid))
    audit.log(conn, user["username"], "integration_toggle", "integration", str(iid), {"enabled": enabled})
    return {"ok": True}


@router.post("/integrations/{iid}/run")
def run(iid: int, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("manager"))):
    try:
        return svc.run_integration(conn, iid, user["username"])
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    except ValueError as ex:
        raise HTTPException(422, str(ex))


@router.get("/integrations/{iid}/runs")
def runs(iid: int, conn: sqlite3.Connection = Depends(get_conn), _=Depends(require("manager", "asset"))):
    return rows(conn, "SELECT * FROM integration_runs WHERE integration_id=? ORDER BY run_id DESC LIMIT 30", (iid,))


class Reading(BaseModel):
    equipment_id: str | None = None
    tag: str | None = None
    variable: str
    ts: str | float
    value: float


class ReadingsIn(BaseModel):
    readings: list[Reading] = Field(max_length=20000)


@router.post("/integrations/process-data")
def push_readings(body: ReadingsIn, x_api_key: str | None = Header(None), conn: sqlite3.Connection = Depends(get_conn)):
    """ورود داده فرایندی به‌صورت Push (از گیت‌وی DCS/Historian) با هدر X-API-Key = متغیر محیطی INTEGRATION_API_KEY."""
    key = os.getenv("INTEGRATION_API_KEY", "")
    if not key:
        raise HTTPException(503, "INTEGRATION_API_KEY تنظیم نشده؛ این مسیر غیرفعال است")
    if not x_api_key or not hmac.compare_digest(x_api_key, key):
        raise HTTPException(401, "کلید API نامعتبر است")
    res = svc.ingest_readings(conn, [r.model_dump() for r in body.readings], "push")
    audit.log(conn, "dcs-gateway", "process_data_push", "integration", "", {"in": res["records_in"], "ok": res["records_ok"]})
    return res


class WOIn(BaseModel):
    equipment_id: str
    integration_id: int | None = None


@router.post("/cmms/work-orders", status_code=201)
def work_order(body: WOIn, conn: sqlite3.Connection = Depends(get_conn), user=Depends(require("rbi", "manager"))):
    """ایجاد دستور کار بازرسی در CMMS از روی برنامه بازرسی (یا پیش‌نمایش در صورت نبود اتصال)."""
    try:
        return svc.create_work_order(conn, body.equipment_id, user["username"], body.integration_id)
    except LookupError as ex:
        raise HTTPException(404, str(ex))
    except Exception as ex:
        raise HTTPException(502, f"ارسال به CMMS ناموفق بود: {str(ex)[:200]}")


@router.get("/cmms/work-orders")
def list_wo(conn: sqlite3.Connection = Depends(get_conn), _=Depends(current_user)):
    return rows(conn, "SELECT w.*, e.tag FROM work_orders w JOIN equipment e USING(equipment_id) ORDER BY wo_id DESC LIMIT 100")
