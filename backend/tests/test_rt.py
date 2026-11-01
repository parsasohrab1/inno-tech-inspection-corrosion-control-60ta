import io

import numpy as np
from PIL import Image

from app.services import rt


def H(tokens, u="admin"):
    return tokens[u]


def _png(img):
    b = io.BytesIO(); img.save(b, "PNG"); return b.getvalue()


def test_clean_radiograph_accepts_and_defects_found():
    rng = np.random.default_rng(3)
    clean, _ = rt.synth_radiograph(rng, [])
    assert rt.analyze_radiograph(clean)["result"] == "Accept"
    img, gt = rt.synth_radiograph(rng, ["crack"])
    a = rt.analyze_radiograph(img)
    assert a["result"] == "Reject" and any(i["type"] == "crack" for i in a["indications"])


def test_self_test_metrics():
    r = rt.self_test(24)
    assert r["recall"] >= 0.85 and r["false_alarm_rate_on_clean"] <= 0.2


def test_sequence_integration():
    rng = np.random.default_rng(4)
    clean, _ = rt.synth_radiograph(rng, ["slag"], grain=0.0)
    base = np.asarray(clean, dtype=float) / 255
    frames = [Image.fromarray((np.clip(base + rng.normal(0, .03, base.shape), 0, 1) * 255).astype(np.uint8)) for _ in range(5)]
    a = rt.analyze_sequence(frames)
    assert a["frames"]["n"] == 5 and a["indications"] and 0 < a["indications"][0]["persistence"] <= 1 and a["frames"]["noise_reduction"] > 1.5


def test_api_summary_films_and_analyze(client, tokens):
    s = client.get("/api/rt/summary", headers=H(tokens)).json()
    assert s["rt"]["n"] >= 1 and s["ndt_methods"]
    films = client.get("/api/rt/films", headers=H(tokens)).json()
    assert films["total"] >= 1
    fid = films["items"][0]["film_id"]
    d = client.get(f"/api/rt/films/{fid}", headers=H(tokens)).json()
    assert d["analysis"]["quality"] and "ground_truth" not in d
    assert client.get(f"/api/rt/films/{fid}/file?overlay=true", headers=H(tokens)).headers["content-type"] == "image/png"
    rng = np.random.default_rng(8)
    img, _ = rt.synth_radiograph(rng, ["porosity"])
    eq = client.get("/api/equipment?page_size=1", headers=H(tokens)).json()["items"][0]["equipment_id"]
    files = {"file": ("w.png", _png(img), "image/png")}
    assert client.post("/api/rt/analyze", files=files, headers=H(tokens, "hse")).status_code == 403
    r = client.post("/api/rt/analyze", files={"file": ("w.png", _png(img), "image/png")}, data={"equipment_id": eq, "save": "true", "weld_id": "W-1"}, headers=H(tokens, "ndt"))
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["film_id"] and j["ndt_id"]
    rv = client.post(f"/api/rt/films/{j['film_id']}/review", json={"decision": "approve", "result": "Accept", "comment": "ok"}, headers=H(tokens, "ndt"))
    assert rv.status_code == 200 and rv.json()["review_status"] == "approved"
    assert client.get(f"/api/ndt/{j['ndt_id']}", headers=H(tokens)).json()["method"] == "RT"
    bad = client.post("/api/rt/analyze", files={"file": ("x.png", b"nope", "image/png")}, headers=H(tokens, "ndt"))
    assert bad.status_code == 422
    assert client.get("/api/rt/validation", headers=H(tokens)).json()["recall"] > 0.8
