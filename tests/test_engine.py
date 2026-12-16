import math

import pytest

from nexus import codes
from nexus.brief import Brief
from nexus.frame import portal, solve
from nexus.layout import Infeasible, find, generate, transform_for
from nexus.project import build
from nexus.rcc import ast_required, mu_lim, tau_c

E_KPA = 25e6


# --- frame solver against closed-form results ---------------------------------
def test_fixed_fixed_beam_udl():
    L, w = 6.0, 10.0
    r = solve([(0, 0), (L, 0)], [dict(a=0, b=1, E=E_KPA, A=0.1, I=1e-3)], [0, 1], {"c": dict(udl={0: -w})})["c"]
    N1, V1, M1, N2, V2, M2 = r["member"][0]
    assert V1 == pytest.approx(w * L / 2)
    assert M1 == pytest.approx(w * L * L / 12)
    assert M2 == pytest.approx(-w * L * L / 12)


def test_cantilever_tip_deflection():
    L, P, I = 3.0, 12.0, 2e-4
    r = solve([(0, 0), (L, 0)], [dict(a=0, b=1, E=E_KPA, A=0.1, I=I)], [0], {"c": dict(nodal={1: (0, -P, 0)})})["c"]
    assert r["disp"][1][1] == pytest.approx(-P * L ** 3 / (3 * E_KPA * I), rel=1e-6)


def test_portal_equilibrium():
    r = portal(4, 3, 25, .09, .000675, 40, 5)
    assert sum(v[0] for v in r["reactions"][:2]) == pytest.approx(-5)
    assert sum(v[1] for v in r["reactions"][:2]) == pytest.approx(40)
    assert r["residual"] < 1e-6


# --- IS 456 helpers ---------------------------------------------------------------
@pytest.mark.parametrize("pt,expected", [(0.25, 0.36), (0.5, 0.49), (1.0, 0.64), (2.0, 0.82)])
def test_tau_c_matches_is456_table19_m25(pt, expected):
    assert tau_c(pt, 25) == pytest.approx(expected, abs=0.02)


def test_flexure_steel_is_consistent():
    b, d = 230, 400
    Mu = 0.6 * mu_lim(b, d)
    ast = ast_required(Mu, b, d)
    xu = 0.87 * 500 * ast / (0.36 * 25 * b)
    assert 0.87 * 500 * ast * (d - 0.42 * xu) == pytest.approx(Mu, rel=3e-3)  # IS 456 G-1.1 rounds 0.42*0.87/0.36 to 1
    assert math.isinf(ast_required(1.5 * mu_lim(b, d), b, d)) or ast_required(1.5 * mu_lim(b, d), b, d) > ast


# --- layout ---------------------------------------------------------------------------
def test_default_brief_gives_compliant_reachable_layout():
    s = generate(Brief())[0]
    assert s["scores"]["access"]
    assert s["scores"]["compliance"] == 100
    kinds = {r["kind"] for r in s["rooms"]}
    assert {"Living", "Kitchen", "Bedroom", "Bath", "Stair", "Parking"} <= kinds
    assert sum(r["kind"] == "Bedroom" for r in s["rooms"]) == 3


def test_facing_changes_orientation():
    def zones(f):
        s = generate(Brief(facing=f))[0]
        return {(r["name"], r["level"]): r["zone"] for r in s["rooms"]}, s
    east, se = zones("East")
    west, sw = zones("West")
    assert east != west
    living_e = next(r for r in se["rooms"] if r["kind"] == "Living")
    living_w = next(r for r in sw["rooms"] if r["kind"] == "Living")
    assert "E" in living_e["zone"] and "W" in living_w["zone"]


def test_rooms_stay_inside_plot_and_do_not_overlap():
    b = Brief(plot_width=40, plot_depth=60, bedrooms=4, facing="North")
    for s in generate(b):
        P = s["plot"]
        for r in s["rooms"]:
            assert -1e-6 <= r["x"] and r["x"] + r["w"] <= P["w"] + 1e-6
            assert -1e-6 <= r["y"] and r["y"] + r["d"] <= P["d"] + 1e-6
        for lv in range(b.floors):
            rs = [r for r in s["rooms"] if r["level"] == lv]
            for i, a in enumerate(rs):
                for c in rs[:i]:
                    ox = min(a["x"] + a["w"], c["x"] + c["w"]) - max(a["x"], c["x"])
                    oy = min(a["y"] + a["d"], c["y"] + c["d"]) - max(a["y"], c["y"])
                    assert ox <= 1e-6 or oy <= 1e-6, (a["name"], c["name"])


def test_setbacks_respected():
    b = Brief(setbacks_m=dict(front=3, rear=2, left=1, right=1), plot_width=40, plot_depth=60, facing="South")
    s = generate(b)[0]
    fp = s["footprint"]
    assert fp["y"] >= 3 - 1e-6 and fp["x"] >= 1 - 1e-6
    assert fp["x"] + fp["w"] <= s["plot"]["w"] - 1 + 1e-6
    assert fp["y"] + fp["d"] <= s["plot"]["d"] - 2 + 1e-6


def test_scheme_id_round_trips():
    b = Brief(floors=3, bedrooms=5, plot_width=30, plot_depth=50)
    s = generate(b)[1]
    assert find(b, s["id"])["rooms"] == s["rooms"]


def test_impossible_plot_is_reported():
    with pytest.raises(Exception):
        Brief(plot_width=10, plot_depth=10)   # below supported plot size
    b = Brief(plot_width=20, plot_depth=30, setbacks_m=dict(front=3, rear=3, left=2, right=2))
    with pytest.raises(Infeasible):
        generate(b)


# --- structure -------------------------------------------------------------------------
@pytest.fixture(scope="module")
def delhi():
    b = Brief(city="Delhi", plot_width=40, plot_depth=60, bedrooms=4)
    s = generate(b)[0]
    return b, build(b, s["id"])


def test_seismic_coefficient_follows_is1893(delhi):
    b, p = delhi
    z = p["structure"]["seismic"]
    assert z["zone"] == "IV" and z["Z"] == 0.24
    assert z["u"]["Ah"] == pytest.approx(0.24 / 2 * 1.0 / 5.0 * z["u"]["Sa_g"], rel=1e-3)
    assert sum(z["u"]["storey_forces_kN"].values()) == pytest.approx(z["u"]["VB_kN"], rel=1e-2)


def test_members_meet_minimums(delhi):
    _, p = delhi
    st = p["structure"]
    assert all(c["b_mm"] >= 300 and c["h_mm"] >= 300 for c in st["columns"])   # IS 13920 for zone IV
    assert all(b["b_mm"] >= 200 for b in st["beams"])
    assert all(all(s["interaction_ratio"] <= 1.0 for s in c["storeys"]) for c in st["columns"])
    assert st["slabs"]["thickness_mm"] >= 125


def test_footings_carry_the_building(delhi):
    _, p = delhi
    st = p["structure"]
    assert all(f["bearing_pressure_kPa"] <= f["sbc_kPa"] + 1e-6 for f in st["footings"])
    total = sum(f["service_load_kN"] for f in st["footings"])
    fp = p["scheme"]["footprint"]
    per_m2 = total / (fp["w"] * fp["d"] * p["brief"]["floors"])
    assert 8 < per_m2 < 25   # typical RCC house: roughly 10-18 kN/m2 per floor


def test_cost_is_plausible(delhi):
    _, p = delhi
    c = p["cost"]
    assert 1500 < c["per_ft2"] < 4000
    assert 2.5 < c["material_summary"]["steel_tonnes"] * 1000 / c["builtup_ft2"] < 6   # kg/ft2
