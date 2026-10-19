"""تست‌های RBI کمّی، IOW، FFS، CUI و کانکتورها (با سرور ساختگی)."""
import json
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer


def H(tokens, role="admin"):
    return tokens[role]


def _mock_server(handler_cls):
    srv = HTTPServer(("127.0.0.1", 0), handler_cls)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_ffs_math():
    from app.services import ffs
    short = ffs.rsf_local(8.0, 10.0, 0.0, 10, 1000)
    long_ = ffs.rsf_local(8.0, 10.0, 0.0, 600, 1000)
    # عیب کوتاه (Mt→1) استحکام را کم نمی‌کند (RSF→1)؛ عیب بلند به R_t=0.8 نزدیک می‌شود
    assert short["rsf"] > 0.98 and 0.8 <= long_["rsf"] < short["rsf"]
    assert ffs.rsf_local(8.0, 10.0, 0.0, 5000, 1000)["rsf"] < long_["rsf"]
    assert ffs.rsf_local(10, 10, 0, 100, 1000)["rsf"] == 1.0


def test_rbi581_and_ranking(client, tokens):
    r = client.get("/api/rbi581/ranking?limit=10", headers=H(tokens)).json()
    assert r["items"] and r["items"][0]["rank"] == 1 and "API 581" in r["disclaimer"]
    risks = [i["risk_per_year"] for i in r["items"]]
    assert risks == sorted(risks, reverse=True)
    eid = r["items"][0]["equipment_id"]
    one = client.get(f"/api/rbi581/{eid}", headers=H(tokens)).json()
    assert one["curve"][0]["years"] == 0 and one["curve"][-1]["df"] >= one["curve"][0]["df"]
    a = client.get(f"/api/rbi581/{eid}?effectiveness=A", headers=H(tokens)).json()
    e = client.get(f"/api/rbi581/{eid}?effectiveness=E", headers=H(tokens)).json()
    assert a["thinning"]["df"] <= e["thinning"]["df"]


def test_iow_status_and_limits(client, tokens):
    s = client.get("/api/iow/status", headers=H(tokens)).json()
    assert s["monitored_equipment"] > 0 and set(s["counts"]) == {"critical", "standard", "informational", "normal"}
    eid = s["items"][0]["equipment_id"] if s["items"] else client.get("/api/equipment?page_size=1", headers=H(tokens)).json()["items"][0]["equipment_id"]
    assert client.get(f"/api/iow/{eid}", headers=H(tokens)).json()["evaluation"]
    bad = client.put(f"/api/iow/{eid}/limits", json=[{"variable": "temperature_c", "std_high": 100, "crit_high": 50}], headers=H(tokens, "corrosion"))
    assert bad.status_code == 422
    assert client.put(f"/api/iow/{eid}/limits", json=[{"variable": "x", "std_high": 1}], headers=H(tokens, "hse")).status_code == 403


def test_ffs_and_cui_api(client, tokens):
    eid = client.get("/api/risk/ranking?limit=1", headers=H(tokens)).json()["items"][0]["equipment_id"]
    f = client.post(f"/api/ffs/{eid}", json={"s_mm": 80}, headers=H(tokens, "corrosion")).json()
    assert f["local_thin_area"]["rsf"] <= 1 and f["requires_expert_review"] and "verdict" in f
    assert client.post(f"/api/ffs/{eid}", json={}, headers=H(tokens, "corrosion")).json()["assumptions"]
    assert client.post(f"/api/ffs/{eid}", json={"s_mm": -1}, headers=H(tokens, "corrosion")).status_code == 422
    r = client.get("/api/cui/ranking", headers=H(tokens)).json()
    assert r["total"] > 0 and r["items"][0]["score"] >= r["items"][-1]["score"]
    assert client.get(f"/api/cui/{r['items'][0]['equipment_id']}", headers=H(tokens)).json()["applicable"]


def test_process_data_push_and_iow_effect(client, tokens):
    eq = client.get("/api/equipment?page_size=60&type=Vessel", headers=H(tokens)).json()["items"]
    e = next(x for x in eq if x["status"] == "Active")
    lim = client.get(f"/api/iow/{e['equipment_id']}", headers=H(tokens)).json()["evaluation"]
    t = next(l for l in lim if l["variable"] == "temperature_c")
    now = datetime.now(timezone.utc)
    recs = [{"equipment_id": e["equipment_id"], "variable": "temperature_c", "ts": (now - timedelta(hours=i)).isoformat(), "value": t["crit_high"] * 1.05}
            for i in range(10)]
    assert client.post("/api/integrations/process-data", json={"readings": recs}).status_code == 401
    assert client.post("/api/integrations/process-data", json={"readings": recs}, headers={"X-API-Key": "wrong"}).status_code == 401
    bad = {"tag": "NOPE", "variable": "x", "ts": "2026-01-01T00:00:00Z", "value": 1}
    r = client.post("/api/integrations/process-data", json={"readings": recs + [bad]}, headers={"X-API-Key": "test-integration-key"}).json()
    assert r["records_ok"] == 10 and r["errors"]
    al = [a for a in client.get("/api/alerts", headers=H(tokens)).json() if a["equipment_id"] == e["equipment_id"] and "IOW" in a["message"]]
    assert al and al[0]["severity"] == "critical"
    assert client.get(f"/api/iow/{e['equipment_id']}", headers=H(tokens)).json()["corrosion_multiplier"] > 1.0


def test_integration_rest_pull_and_pi(client, tokens, monkeypatch):
    eid = client.get("/api/equipment?page_size=1", headers=H(tokens)).json()["items"][0]["equipment_id"]
    now = datetime.now(timezone.utc).isoformat()
    seen = {}

    class Mock(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            seen["auth"] = self.headers.get("Authorization")
            if self.path.startswith("/odata/Insp"):
                body = {"d": {"results": [{"Equnr": eid, "Date": "20/01/2026", "Typ": "Periodic"}, {"Equnr": "EQ-NOPE", "Date": "01/01/2026"}]}}
            else:
                body = {"Items": [{"Timestamp": now, "Value": 55.5, "Good": True}, {"Timestamp": now, "Value": "bad", "Good": False}]}
            b = json.dumps(body).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b)

    srv, url = _mock_server(Mock)
    monkeypatch.setenv("SAP_TOKEN", "t0k")
    try:
        c = client.post("/api/integrations", json={"name": "sap-insp", "kind": "rest_pull", "config": {
            "url": url + "/odata/Insp", "records_path": "d.results", "target": "inspections", "auth_env": "SAP_TOKEN",
            "columns": {"Equnr": "equipment_id", "Date": "inspection_date", "Typ": "inspection_type"}, "date_format": "%d/%m/%Y"}}, headers=H(tokens, "admin"))
        assert c.status_code == 201, c.text
        run = client.post(f"/api/integrations/{c.json()['integration_id']}/run", headers=H(tokens, "manager")).json()
        assert run["status"] == "ok" and run["records_ok"] == 1 and run["records_in"] == 2
        assert seen["auth"] == "Bearer t0k"
        p = client.post("/api/integrations", json={"name": "pi", "kind": "pi_webapi", "config": {
            "base_url": url + "/piwebapi", "tags": [{"webid": "W1", "equipment_id": eid, "variable": "temperature_c"}]}}, headers=H(tokens, "admin"))
        run = client.post(f"/api/integrations/{p.json()['integration_id']}/run", headers=H(tokens, "manager")).json()
        assert run["status"] == "ok" and run["records_ok"] == 1
        runs = client.get(f"/api/integrations/{p.json()['integration_id']}/runs", headers=H(tokens, "manager")).json()
        assert runs and runs[0]["status"] == "ok"
        listed = client.get("/api/integrations", headers=H(tokens, "manager")).json()
        assert all("t0k" not in json.dumps(i) for i in listed)
    finally:
        srv.shutdown()


def test_integration_validation_and_security(client, tokens):
    h = H(tokens, "admin")
    post = lambda body, hh=h: client.post("/api/integrations", json=body, headers=hh)  # noqa: E731
    assert post({"name": "x1", "kind": "nope", "config": {}}).status_code == 422
    assert post({"name": "x2", "kind": "rest_pull", "config": {"url": "file:///etc/passwd", "target": "equipment", "columns": {}}}).status_code == 422
    assert post({"name": "x3", "kind": "rest_pull", "config": {"url": "http://169.254.169.254/latest", "target": "equipment", "columns": {}}}).status_code == 422
    assert post({"name": "x4", "kind": "cmms_rest", "config": {"base_url": "http://127.0.0.1:1", "token": "secret"}}).status_code == 422
    assert post({"name": "x5", "kind": "csv_export", "config": {"path": "/tmp/a.csv"}}, H(tokens, "manager")).status_code == 403


def test_cmms_work_orders(client, tokens, tmp_path, monkeypatch):
    eid = client.get("/api/plans?page_size=1", headers=H(tokens)).json()["items"][0]["equipment_id"]
    d = client.post("/api/cmms/work-orders", json={"equipment_id": eid}, headers=H(tokens, "rbi")).json()  # بدون اتصال → dry run
    assert d["status"] == "dry_run" and d["payload"]["asset"]
    got = {}

    class Mock(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            got["path"], got["body"] = self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            got["key"] = self.headers.get("apikey")
            b = json.dumps({"wonum": "WO-1001"}).encode()
            self.send_response(201)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b)

    srv, url = _mock_server(Mock)
    monkeypatch.setenv("MAXIMO_KEY", "k123")
    try:
        c = client.post("/api/integrations", json={"name": "maximo", "kind": "cmms_rest", "config": {
            "base_url": url, "path": "/maximo/oslc/os/mxwo", "flavor": "maximo", "auth_env": "MAXIMO_KEY", "auth_scheme": "apikey",
            "auth_header": "apikey", "siteid": "S1"}}, headers=H(tokens, "admin"))
        wo = client.post("/api/cmms/work-orders", json={"equipment_id": eid, "integration_id": c.json()["integration_id"]}, headers=H(tokens, "manager")).json()
    finally:
        srv.shutdown()
    assert wo["status"] == "sent" and wo["external_id"] == "WO-1001"
    assert got["path"] == "/maximo/oslc/os/mxwo" and got["body"]["siteid"] == "S1" and got["body"]["worktype"] == "PM" and got["key"] == "k123"
    path = tmp_path / "wo.csv"
    c2 = client.post("/api/integrations", json={"name": "erp-csv", "kind": "csv_export", "config": {"path": str(path)}}, headers=H(tokens, "admin"))
    wo2 = client.post("/api/cmms/work-orders", json={"equipment_id": eid, "integration_id": c2.json()["integration_id"]}, headers=H(tokens, "manager")).json()
    assert wo2["status"] == "exported" and "asset" in path.read_text(encoding="utf-8-sig")
    assert client.get("/api/cmms/work-orders", headers=H(tokens)).json()
