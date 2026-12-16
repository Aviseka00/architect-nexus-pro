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
