import numpy as np
import pytest

from nexus.frame import portal
from nexus.frame3d import beam_moment, solve

E, G = 25e6, 25e6 / 2.4


def mem(a, b, A=0.09, I=6.75e-4, J=1e-3):
    return dict(a=a, b=b, E=E, G=G, A=A, Iy=I, Iz=I, J=J)


@pytest.mark.parametrize("end", [(6, 0, 0), (0, 6, 0)])
def test_fixed_fixed_beam_udl_any_direction(end):
    q, L = 10.0, 6.0
    r, _ = solve([(0, 0, 0), end], [mem(0, 1)], [0, 1], {"g": dict(udl={0: -q})})
    f = r["g"]["member"][0]
    assert f[2] == pytest.approx(q * L / 2)
    assert f[4] == pytest.approx(-q * L * L / 12)
    xs, M, V = beam_moment(f, q, L)
    assert M[10] == pytest.approx(q * L * L / 24)
    assert sum(v[2] for v in r["g"]["reactions"].values()) == pytest.approx(q * L)


def test_cantilever_udl_tip_deflection():
    q, L, I = 8.0, 3.0, 4e-4
    r, _ = solve([(0, 0, 0), (L, 0, 0)], [mem(0, 1, I=I)], [0], {"g": dict(udl={0: -q})})
    assert r["g"]["disp"][1][2] == pytest.approx(-q * L**4 / (8 * E * I), rel=1e-6)


def test_matches_2d_portal():
    r2 = portal(4, 3, 25, .09, .000675, 40, 5)
    nodes = [(0, 0, 0), (4, 0, 0), (0, 0, 3), (4, 0, 3)]
    ms = [mem(0, 2), mem(1, 3), mem(2, 3)]
    r3, _ = solve(nodes, ms, [0, 1], {"c": dict(nodal={2: (2.5, 0, -20, 0, 0, 0), 3: (2.5, 0, -20, 0, 0, 0)})})
    for nd in (2, 3):
        assert r3["c"]["disp"][nd][0] == pytest.approx(r2["disp"][nd][0], rel=1e-6)
        assert r3["c"]["disp"][nd][2] == pytest.approx(r2["disp"][nd][1], rel=1e-6)


def test_rigid_diaphragm_torsion_is_resisted_by_couple():
    # 4 equal columns on a 4 m square; pure torque at the centre of a rigid floor
    pts = [(0, 0), (4, 0), (4, 4), (0, 4)]
    nodes = [(x, y, 0) for x, y in pts] + [(x, y, 3) for x, y in pts]
    ms = [mem(i, i + 4) for i in range(4)]
    r, _ = solve(nodes, ms, [0, 1, 2, 3], {"t": dict(master={0: (0, 0, 40.0)})},
                 diaphragms=[dict(nodes=[4, 5, 6, 7], centre=(2, 2))])
    reac = r["t"]["reactions"]
    mz = sum(reac[i][5] + (pts[i][0] - 2) * reac[i][1] - (pts[i][1] - 2) * reac[i][0] for i in range(4))
    assert mz == pytest.approx(-40.0, rel=1e-6)
    assert sum(reac[i][0] for i in range(4)) == pytest.approx(0, abs=1e-9)
    ux = [r["t"]["disp"][i + 4][0] for i in range(4)]
    assert ux[0] == pytest.approx(-ux[2])
