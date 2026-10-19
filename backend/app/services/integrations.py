"""کانکتورهای یکپارچه‌سازی: CMMS/ERP (SAP PM، Maximo، REST عمومی، CSV)، DCS/Historian (PI Web API، OPC UA، REST/SQL).

⚠ آداپتورها فقط با سرور ساختگی (mock) و فایل/SQLite تست شده‌اند؛ روی SAP/Maximo/PI/OPC UA واقعی تست نشده‌اند.
قالب فیلدهای هر سیستم در `config` قابل تنظیم است (نام‌ها و مسیرها در هر استقرار متفاوت‌اند).
اسرار (توکن/گذرواژه) هرگز در پایگاه داده ذخیره نمی‌شوند؛ فقط نام متغیر محیطی (`auth_env`) نگهداری می‌شود.
"""
from __future__ import annotations

import csv
import ipaddress
import json
import os
import socket
import sqlite3
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

import httpx
import pandas as pd

from ..db import one, rows, scalar
from . import audit, engine, iow
from .ingest import REQUIRED, ingest_dataframe

KINDS = {
    "rest_pull": ("inbound", "دریافت داده پایه/بازرسی از REST (SAP OData، Maximo، ...)"),
    "sql_pull": ("inbound", "دریافت از پایگاه داده SQL (SQLite؛ سایر با SQLAlchemy)"),
    "csv_file": ("inbound", "دریافت از فایل CSV/Excel در مسیر مشخص"),
    "pi_webapi": ("inbound", "داده فرایندی از OSIsoft/AVEVA PI Web API"),
    "opcua": ("inbound", "داده فرایندی از OPC UA (نیازمند بسته asyncua)"),
    "readings_rest": ("inbound", "داده فرایندی از REST/JSON عمومی"),
    "cmms_rest": ("outbound", "ارسال دستور کار به CMMS (maximo | sap_pm | generic)"),
    "csv_export": ("outbound", "خروجی CSV دستور کار برای ورود به ERP/CMMS"),
}


# ------------------------------------------------------------------ helpers
def check_url(url: str) -> None:
    """جلوگیری از SSRF: فقط http(s)؛ مسدودسازی آدرس‌های link-local/metadata؛ در صورت تنظیم، فقط میزبان‌های مجاز."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("فقط URL با http/https مجاز است")
    allowed = [h.strip() for h in os.getenv("INTEGRATION_ALLOWED_HOSTS", "").split(",") if h.strip()]
    if allowed and u.hostname not in allowed:
        raise ValueError(f"میزبان {u.hostname} در INTEGRATION_ALLOWED_HOSTS نیست")
    try:
        for fam, *_rest, sa in socket.getaddrinfo(u.hostname, u.port or 80):
            ip = ipaddress.ip_address(sa[0])
            if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
                raise ValueError("آدرس مقصد مجاز نیست (link-local/metadata)")
    except socket.gaierror:
        raise ValueError("میزبان قابل resolve نیست")


def _auth_headers(cfg: dict) -> dict:
    h = dict(cfg.get("headers", {}))
    env = cfg.get("auth_env")
    if env:
        val = os.getenv(env)
        if not val:
            raise ValueError(f"متغیر محیطی {env} تنظیم نشده است")
        scheme = cfg.get("auth_scheme", "Bearer")
        if scheme == "apikey":
            h[cfg.get("auth_header", "apikey")] = val
        else:
            h["Authorization"] = f"{scheme} {val}"
    return h


def _dig(obj, path: str | None):
    for k in (path or "").split("."):
        if k:
            obj = obj[int(k)] if isinstance(obj, list) else obj[k]
    return obj


def _client(cfg: dict) -> httpx.Client:
    return httpx.Client(timeout=float(cfg.get("timeout", 15)), headers=_auth_headers(cfg), verify=cfg.get("verify_tls", True),
                        follow_redirects=False)


def _ts(v) -> str:
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, tz=timezone.utc).isoformat(timespec="seconds")
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.astimezone(timezone.utc).isoformat(timespec="seconds")


def ingest_readings(conn: sqlite3.Connection, recs: list[dict], source: str) -> dict:
    """recs: [{equipment_id|tag, variable, ts, value}] — اعتبارسنجی و ثبت داده فرایندی."""
    tags = {r[0]: r[1] for r in conn.execute("SELECT tag, equipment_id FROM equipment WHERE is_deleted=0")}
    eids = set(tags.values())
    ok, errs, touched = 0, [], set()
    for i, r in enumerate(recs):
        try:
            eid = r.get("equipment_id") or tags.get(r.get("tag"))
            if eid not in eids:
                raise ValueError("تجهیز ناشناخته")
            v = float(r["value"])
            if v != v or abs(v) > 1e9:
                raise ValueError("مقدار نامعتبر")
            conn.execute("INSERT OR REPLACE INTO process_readings VALUES(?,?,?,?,?)", (eid, str(r["variable"]), _ts(r["ts"]), v, source))
            touched.add(eid)
            ok += 1
        except Exception as ex:
            if len(errs) < 20:
                errs.append({"index": i, "error": str(ex)})
    conn.commit()
    if touched:
        iow.refresh_alerts(conn, sorted(touched))
        engine.recompute(conn, sorted(touched)[:500], alerts=True)
    return {"records_in": len(recs), "records_ok": ok, "errors": errs}


# --------------------------------------------------------------- inbound runners
def _master_data(conn, cfg: dict, df: pd.DataFrame, username: str) -> dict:
    from ..normalize import normalize
    kind = cfg["target"]
    if kind not in REQUIRED:
        raise ValueError("target باید یکی از equipment/inspections/thickness/ndt باشد")
    out, rep = normalize(df, {"kind": kind, **{k: cfg[k] for k in ("columns", "units", "date_format", "dayfirst") if k in cfg}})
    ok, bad, errors, touched = ingest_dataframe(conn, kind, out, username)
    if touched:
        engine.recompute(conn, sorted(touched)[:500])
    return {"records_in": int(rep["input_rows"]), "records_ok": ok, "errors": errors[:20], "normalize": rep}


def run_rest_pull(conn, cfg, username):
    check_url(cfg["url"])
    with _client(cfg) as c:
        r = c.request(cfg.get("method", "GET"), cfg["url"], params=cfg.get("params"))
        r.raise_for_status()
        data = _dig(r.json(), cfg.get("records_path"))
    return _master_data(conn, cfg, pd.DataFrame(data), username)


def run_sql_pull(conn, cfg, username):
    from ..normalize import read_source
    return _master_data(conn, cfg, read_source(f"{cfg['dsn']}::{cfg['query']}"), username)


def run_csv_file(conn, cfg, username):
    from ..normalize import read_source
    return _master_data(conn, cfg, read_source(cfg["path"]), username)


def run_pi_webapi(conn, cfg, username):
    """GET {base}/streams/{webId}/recorded?startTime=*-Nh&endTime=*  → {"Items":[{"Timestamp","Value","Good"}]}"""
    check_url(cfg["base_url"])
    recs = []
    with _client(cfg) as c:
        for t in cfg["tags"]:
            r = c.get(f"{cfg['base_url'].rstrip('/')}/streams/{t['webid']}/recorded",
                      params={"startTime": f"*-{int(cfg.get('hours', 24))}h", "endTime": "*", "maxCount": int(cfg.get("max_count", 5000))})
            r.raise_for_status()
            for it in r.json().get("Items", []):
                if it.get("Good", True) and isinstance(it.get("Value"), (int, float)):
                    recs.append({"equipment_id": t.get("equipment_id"), "tag": t.get("tag"), "variable": t["variable"], "ts": it["Timestamp"], "value": it["Value"]})
    return ingest_readings(conn, recs, "pi_webapi")


def run_readings_rest(conn, cfg, username):
    check_url(cfg["url"])
    f = cfg.get("fields", {"equipment_id": "equipment_id", "variable": "variable", "ts": "ts", "value": "value"})
    with _client(cfg) as c:
        r = c.get(cfg["url"], params=cfg.get("params"))
        r.raise_for_status()
        data = _dig(r.json(), cfg.get("records_path"))
    recs = [{"equipment_id": d.get(f["equipment_id"]), "tag": d.get(f.get("tag", "tag")), "variable": d.get(f["variable"]), "ts": d.get(f["ts"]), "value": d.get(f["value"])} for d in data]
    return ingest_readings(conn, recs, "readings_rest")


def run_opcua(conn, cfg, username):
    try:
        from asyncua.sync import Client  # type: ignore
    except ImportError:
        raise ValueError("بسته asyncua نصب نیست: pip install asyncua")
    now = datetime.now(timezone.utc).isoformat()
    recs = []
    client = Client(cfg["endpoint"], timeout=int(cfg.get("timeout", 10)))
    if cfg.get("auth_env_user") and os.getenv(cfg["auth_env_user"]):
        client.set_user(os.getenv(cfg["auth_env_user"]))
        client.set_password(os.getenv(cfg.get("auth_env_password", ""), ""))
    client.connect()
    try:
        for n in cfg["nodes"]:
            val = client.get_node(n["node_id"]).read_value()
            if isinstance(val, (int, float)):
                recs.append({"equipment_id": n.get("equipment_id"), "tag": n.get("tag"), "variable": n["variable"], "ts": now, "value": val})
    finally:
        client.disconnect()
    return ingest_readings(conn, recs, "opcua")


RUNNERS = {"rest_pull": run_rest_pull, "sql_pull": run_sql_pull, "csv_file": run_csv_file, "pi_webapi": run_pi_webapi,
           "readings_rest": run_readings_rest, "opcua": run_opcua}


def run_integration(conn: sqlite3.Connection, integration_id: int, username: str) -> dict:
    row = one(conn, "SELECT * FROM integrations WHERE integration_id=?", (integration_id,))
    if not row:
        raise LookupError("یکپارچه‌سازی یافت نشد")
    if row["direction"] != "inbound" or row["kind"] not in RUNNERS:
        raise ValueError("این یکپارچه‌سازی قابل اجرای مستقیم نیست (خروجی/دستور کار است)")
    if not row["enabled"]:
        raise ValueError("یکپارچه‌سازی غیرفعال است")
    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
        res = RUNNERS[row["kind"]](conn, json.loads(row["config"]), username)
        status, msg = "ok", f"{res.get('records_ok', 0)}/{res.get('records_in', 0)} رکورد"
    except Exception as ex:
        res, status, msg = {"records_in": 0, "records_ok": 0, "errors": [{"error": str(ex)}]}, "error", str(ex)[:300]
    conn.execute("INSERT INTO integration_runs(integration_id,started_at,status,records_in,records_ok,message) VALUES(?,?,?,?,?,?)",
                 (integration_id, started, status, res.get("records_in", 0), res.get("records_ok", 0), msg))
    conn.execute("UPDATE integrations SET last_run=?, last_status=?, last_message=? WHERE integration_id=?", (started, status, msg, integration_id))
    conn.commit()
    audit.log(conn, username, "integration_run", "integration", str(integration_id), {"status": status, "message": msg})
    return {"status": status, "message": msg, **res}


# --------------------------------------------------------------- outbound: work orders
PRIORITY = {"P1": 1, "P2": 2, "P3": 3}


def build_payload(flavor: str, cfg: dict, eq: dict, plan: dict) -> dict:
    desc = f"بازرسی {plan['recommended_method']} — {eq['tag']} ({plan['standard']}) — اولویت {plan['priority']}"
    if flavor == "maximo":  # MXWO (OSLC)؛ نام فیلدها مطابق رویه رایج Maximo
        return {"description": desc, "assetnum": eq.get("cmms_asset") or eq["tag"], "siteid": cfg.get("siteid", "SITE1"), "worktype": cfg.get("worktype", "PM"),
                "wopriority": PRIORITY.get(plan["priority"], 3), "targstartdate": plan["recommended_date"] + "T08:00:00+00:00",
                "longdescription": plan.get("rationale", "")}
    if flavor == "sap_pm":  # شبیه API_MAINTENANCEORDER؛ نگاشت دقیق باید با مشاور SAP تأیید شود
        return {"MaintenanceOrderType": cfg.get("order_type", "PM03"), "MaintenanceOrderDesc": desc[:40], "MaintenancePlanningPlant": cfg.get("plant", "1000"),
                "TechnicalObject": eq.get("cmms_asset") or eq["tag"], "MaintPriority": str(PRIORITY.get(plan["priority"], 3)),
                "MaintOrdBasicStartDate": plan["recommended_date"], "MaintenanceOrderLongText": plan.get("rationale", "")}
    tpl = cfg.get("template") or {"description": "{desc}", "asset": "{tag}", "priority": "{priority}", "due": "{date}", "method": "{method}"}
    vals = {"desc": desc, "tag": eq["tag"], "priority": PRIORITY.get(plan["priority"], 3), "date": plan["recommended_date"], "method": plan["recommended_method"],
            "standard": plan["standard"], "equipment_id": eq["equipment_id"]}
    return {k: (v.format(**vals) if isinstance(v, str) else v) for k, v in tpl.items()}


def create_work_order(conn: sqlite3.Connection, equipment_id: str, username: str, integration_id: int | None = None) -> dict:
    eq = one(conn, "SELECT * FROM equipment WHERE equipment_id=? AND is_deleted=0", (equipment_id,))
    plan = one(conn, "SELECT * FROM inspection_plans WHERE equipment_id=?", (equipment_id,))
    if not eq or not plan:
        raise LookupError("تجهیز یا برنامه بازرسی یافت نشد")
    q = "SELECT * FROM integrations WHERE direction='outbound' AND enabled=1" + (" AND integration_id=?" if integration_id else "") + " ORDER BY integration_id LIMIT 1"
    integ = one(conn, q, (integration_id,) if integration_id else ())
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    desc = f"بازرسی {plan['recommended_method']} — {eq['tag']}"
    ext, status, resp = None, "dry_run", None
    payload = None
    if integ:
        cfg = json.loads(integ["config"])
        if integ["kind"] == "csv_export":
            path = cfg["path"]
            new = not os.path.exists(path)
            payload = build_payload("generic", cfg, eq, plan)
            with open(path, "a", newline="", encoding="utf-8-sig") as f:
                w = csv.DictWriter(f, fieldnames=list(payload))
                if new:
                    w.writeheader()
                w.writerow(payload)
            status = "exported"
        else:
            check_url(cfg["base_url"])
            payload = build_payload(cfg.get("flavor", "generic"), cfg, eq, plan)
            with _client(cfg) as c:
                r = c.post(cfg["base_url"].rstrip("/") + cfg.get("path", ""), json=payload)
                r.raise_for_status()
                resp = r.text[:1000]
                try:
                    j = r.json()
                    ext = str(j.get(cfg.get("id_field", "wonum")) or j.get("MaintenanceOrder") or j.get("id") or "")
                except Exception:
                    ext = r.headers.get("Location")
            status = "sent"
    else:
        payload = build_payload("generic", {}, eq, plan)
    cur = conn.execute("INSERT INTO work_orders(equipment_id,integration_id,external_id,description,priority,planned_date,status,created_at,created_by,response) VALUES(?,?,?,?,?,?,?,?,?,?)",
                       (equipment_id, integ["integration_id"] if integ else None, ext, desc, plan["priority"], plan["recommended_date"], status, now, username,
                        resp or json.dumps(payload, ensure_ascii=False)))
    conn.execute("UPDATE inspection_plans SET plan_status='scheduled' WHERE equipment_id=? AND plan_status='proposed'", (equipment_id,)) if status in ("sent", "exported") else None
    conn.commit()
    audit.log(conn, username, "work_order", "equipment", equipment_id, {"status": status, "external_id": ext})
    return {"wo_id": cur.lastrowid, "status": status, "external_id": ext, "payload": payload,
            "note": None if integ else "هیچ یکپارچه‌سازی خروجی فعالی تنظیم نشده؛ فقط پیش‌نمایش (dry run) ثبت شد"}
