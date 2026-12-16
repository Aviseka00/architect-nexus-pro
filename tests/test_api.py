from fastapi.testclient import TestClient

from main import app

client = TestClient(app)
BRIEF = dict(plot_width=30, plot_depth=40, unit="ft", facing="East", floors=2, bedrooms=3, parking=1, city="Bengaluru")


def test_health_and_options():
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/health/solver").json()["passed"]
    o = client.get("/api/options").json()
    assert "Bengaluru" in o["cities"] and o["city_zone"]["Delhi"] == "IV"
    assert client.get("/").status_code == 200


def test_layouts_project_and_exports():
    r = client.post("/api/layouts", json={"brief": BRIEF})
    assert r.status_code == 200
    schemes = r.json()["schemes"]
    assert 1 <= len(schemes) <= 4 and schemes[0]["plans"][0].startswith("<svg")
    body = {"brief": BRIEF, "scheme_id": schemes[0]["id"]}
    p = client.post("/api/project", json=body).json()
    assert p["structure"]["columns"] and p["cost"]["total"] > 0 and p["sheets"]
    magic = {"pdf": b"%PDF", "zip": b"PK", "ifc": b"ISO-10303-21", "dxf": b"  0", "csv": b"\xef\xbb\xbfGroup", "json": b"{"}
    for fmt, head in magic.items():
        res = client.post(f"/api/export/{fmt}", json=body)
        assert res.status_code == 200, fmt
        assert res.content.startswith(head), fmt


def test_rate_override_changes_cost():
    s = client.post("/api/layouts", json={"brief": BRIEF}).json()["schemes"][0]
    base = client.post("/api/project", json={"brief": BRIEF, "scheme_id": s["id"]}).json()["cost"]["total"]
    dear = client.post("/api/project", json={"brief": BRIEF, "scheme_id": s["id"], "rates": {"steel": 120}}).json()["cost"]["total"]
    assert dear > base


def test_bad_input_is_rejected():
    assert client.post("/api/layouts", json={"brief": dict(BRIEF, plot_width=5)}).status_code == 422
    assert client.post("/api/project", json={"brief": BRIEF, "scheme_id": "t9-nope"}).status_code == 404
    assert client.post("/api/project", json={"brief": BRIEF, "scheme_id": "<script>"}).status_code == 422
    assert client.post("/ai/review", json={"brief": BRIEF, "scheme_id": "t5", "access_code": "x"}).status_code == 403


def test_member_details_and_bbs_export():
    s = client.post("/api/layouts", json={"brief": BRIEF}).json()["schemes"][0]
    body = {"brief": BRIEF, "scheme_id": s["id"]}
    p = client.post("/api/project", json=body).json()
    for kind, key in (("beam", "beams"), ("column", "columns"), ("footing", "footings")):
        mid = p["structure"][key][0]["id"]
        r = client.post(f"/api/detail/{kind}/{mid}", json=body)
        assert r.status_code == 200 and r.json()["svg"].startswith("<svg")
    assert client.post("/api/detail/beam/NOPE", json=body).status_code == 404
    r = client.post("/api/export/bbs", json=body)
    assert r.status_code == 200 and b"Bar mark" in r.content


def test_schedule_and_4d_ifc():
    s = client.post("/api/layouts", json={"brief": BRIEF}).json()["schemes"][0]
    body = {"brief": BRIEF, "scheme_id": s["id"]}
    p = client.post("/api/project", json=body).json()
    sc = p["schedule"]
    assert 100 < sc["working_days"] < 400
    ids = {t["id"]: t for t in sc["tasks"]}
    for t in sc["tasks"]:
        assert all(ids[a]["end"] + t["lag"] <= t["start"] for a in t["after"])
    phases = {e["phase"] for e in p["model"]["elements"]}
    assert {"F", "P", "C1", "S1", "M0"} <= phases and phases <= set(ids) | {"X"}
    assert client.post("/api/export/schedule", json=body).status_code == 200
    ifc = client.post("/api/export/ifc", json=body).content
    assert b"IFCTASK(" in ifc and b"IFCWORKSCHEDULE(" in ifc and b"IFCRELASSIGNSTOPRODUCT(" in ifc


def test_schedule_skips_sundays():
    from datetime import date
    from nexus.brief import Brief
    from nexus.layout import generate
    from nexus.project import build
    b = Brief()
    p = build(b, generate(b)[0]["id"])
    for t in p["schedule"]["tasks"]:
        assert date.fromisoformat(t["start_date"]).weekday() != 6
        assert date.fromisoformat(t["end_date"]).weekday() != 6


def test_plan_text_edit_and_rebuild():
    s = client.post("/api/layouts", json={"brief": BRIEF}).json()["schemes"][0]
    text = s["plan_text"]
    assert "floor 0" in text and "bands:" in text
    edited = text.replace("Puja 1.20", "Pooja room 1.50")
    r = client.post("/api/plan", json={"brief": BRIEF, "plan_text": edited})
    assert r.status_code == 200, r.text
    c = r.json()
    assert c["custom"] and c["id"].startswith("custom-") and any(x["name"] == "Pooja room" for x in c["rooms"])
    p = client.post("/api/project", json={"brief": BRIEF, "scheme_id": c["id"], "plan_text": edited}).json()
    assert p["scheme"]["id"] == c["id"] and p["structure"]["columns"] and p["blueprint"]["svg"].startswith("<svg")
    bad = client.post("/api/plan", json={"brief": BRIEF, "plan_text": edited.replace("size 7.94", "size 19.00")})
    assert bad.status_code == 422 and bad.json()["detail"]["errors"][0]["line"] > 0


def test_furniture_and_archlang_export():
    s = client.post("/api/layouts", json={"brief": BRIEF}).json()["schemes"][0]
    types = {f["type"] for f in s["furniture"]}
    assert {"bed", "wc", "car", "stair"} <= types
    for f in s["furniture"]:
        r = next(x for x in s["rooms"] if x["id"] == f["room"])
        assert r["x"] - 1e-6 <= f["x"] and f["x"] + f["w"] <= r["x"] + r["w"] + 1e-6
        assert r["y"] - 1e-6 <= f["y"] and f["y"] + f["d"] <= r["y"] + r["d"] + 1e-6
    arch = client.post("/api/export/arch", json={"brief": BRIEF, "scheme_id": s["id"]}).text
    assert arch.count("level ") == BRIEF["floors"] and "walls from rooms" in arch and "stair id=st" in arch
    assert arch.count("{") == arch.count("}")
