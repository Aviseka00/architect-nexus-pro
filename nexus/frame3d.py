"""Linear-elastic 3D space-frame solver with rigid floor diaphragms.

Units: m, kN, kN m, kPa. Six DOF per node (ux, uy, uz, rx, ry, rz), z up.

Member local axes: x' along the member. Non-vertical members: y' = Z x x' (horizontal),
z' = x' x y' (up for horizontal beams). Vertical members: y' = global Y, z' = x' x y'.
Iy is about y' (for a beam: bending in the vertical plane, depth along z');
Iz is about z'. Distributed loads act along local z' (negative = downward on a beam).

Floor diaphragms are rigid in plane: every node of a floor shares (Ux, Uy, Rz) of a
master point, eliminated by a constraint transformation.
"""
from __future__ import annotations

import numpy as np


def _axes(p1, p2):
    d = np.asarray(p2, float) - np.asarray(p1, float)
    L = float(np.linalg.norm(d))
    if L < 1e-9:
        raise ValueError("zero-length member")
    x = d / L
    if abs(x[2]) > 0.999:          # vertical member
        y = np.array([0.0, 1.0, 0.0])
        z = np.cross(x, y)
    else:
        y = np.cross([0.0, 0.0, 1.0], x)
        y /= np.linalg.norm(y)
        z = np.cross(x, y)
    return L, np.vstack([x, y, z])


def _k_local(E, G, A, Iy, Iz, J, L):
    k = np.zeros((12, 12))
    ea, gj = E * A / L, G * J / L
    k[0, 0] = k[6, 6] = ea
    k[0, 6] = k[6, 0] = -ea
    k[3, 3] = k[9, 9] = gj
    k[3, 9] = k[9, 3] = -gj
    # bending about z' (deflection along y')
    a, b, c, d = 12 * E * Iz / L**3, 6 * E * Iz / L**2, 4 * E * Iz / L, 2 * E * Iz / L
    for (i, j, v) in [(1, 1, a), (7, 7, a), (1, 7, -a), (1, 5, b), (1, 11, b), (5, 7, -b), (7, 11, -b),
                      (5, 5, c), (11, 11, c), (5, 11, d)]:
        k[i, j] = k[j, i] = v
    # bending about y' (deflection along z')
    a, b, c, d = 12 * E * Iy / L**3, 6 * E * Iy / L**2, 4 * E * Iy / L, 2 * E * Iy / L
    for (i, j, v) in [(2, 2, a), (8, 8, a), (2, 8, -a), (2, 4, -b), (2, 10, -b), (4, 8, b), (8, 10, b),
                      (4, 4, c), (10, 10, c), (4, 10, d)]:
        k[i, j] = k[j, i] = v
    return k


def torsion_constant(b, h):
    a, t = max(b, h), min(b, h)
    return a * t**3 * (1 / 3 - 0.21 * t / a * (1 - t**4 / (12 * a**4)))


def solve(nodes, members, supports, cases, diaphragms=None):
    """nodes: [(x, y, z)]; members: [dict(a, b, E, G, A, Iy, Iz, J)];
    supports: fixed node indices; cases: {name: dict(nodal={node: 6-tuple}, udl={member: w_z'},
    master={diaphragm index: (Fx, Fy, Mz)})}; diaphragms: [dict(nodes=[...], centre=(x, y))].
    Returns {case: dict(disp=(n,6) array, member=(m,12) local end forces on members,
    reactions={node: 6 array}, master=[(Ux, Uy, Rz)])}.
    """
    nn = len(nodes)
    n = 6 * nn
    K = np.zeros((n, n))
    elems = []
    for m in members:
        L, lam = _axes(nodes[m["a"]], nodes[m["b"]])
        T = np.zeros((12, 12))
        for i in range(4):
            T[3 * i:3 * i + 3, 3 * i:3 * i + 3] = lam
        k = _k_local(m["E"], m["G"], m["A"], m["Iy"], m["Iz"], m["J"], L)
        ix = [6 * m["a"] + i for i in range(6)] + [6 * m["b"] + i for i in range(6)]
        K[np.ix_(ix, ix)] += T.T @ k @ T
        elems.append((ix, k, T, L))
    diaphragms = diaphragms or []
    fixed = {6 * s + i for s in supports for i in range(6)}
    slave = {}
    for di, d in enumerate(diaphragms):
        for nd in d["nodes"]:
            slave[nd] = di
    # reduced DOF numbering
    red = []
    for nd in range(nn):
        for i in range(6):
            g = 6 * nd + i
            if g in fixed:
                continue
            if nd in slave and i in (0, 1, 5):
                continue
            red.append(("n", g))
    for di in range(len(diaphragms)):
        for i in range(3):
            red.append(("m", di, i))
    pos = {r: k for k, r in enumerate(red)}
    C = np.zeros((n, len(red)))
    for k, r in enumerate(red):
        if r[0] == "n":
            C[r[1], k] = 1.0
    for nd, di in slave.items():
        xc, yc = diaphragms[di]["centre"]
        x, y, _ = nodes[nd]
        mx, my, mr = pos[("m", di, 0)], pos[("m", di, 1)], pos[("m", di, 2)]
        C[6 * nd + 0, mx] = 1.0
        C[6 * nd + 0, mr] = -(y - yc)
        C[6 * nd + 1, my] = 1.0
        C[6 * nd + 1, mr] = x - xc
        C[6 * nd + 5, mr] = 1.0
    Kr = C.T @ K @ C
    names = list(cases)
    F = np.zeros((n, len(names)))
    Fm = np.zeros((len(red), len(names)))
    fef = np.zeros((len(members), 12, len(names)))
    for ci, name in enumerate(names):
        cs = cases[name]
        for nd, f in cs.get("nodal", {}).items():
            F[6 * nd:6 * nd + 6, ci] += f
        for mi, w in cs.get("udl", {}).items():
            ix, k, T, L = elems[mi]
            r = np.zeros(12)          # fixed-end reactions for load w along local z'
            r[2] = r[8] = -w * L / 2
            r[4] = w * L**2 / 12
            r[10] = -w * L**2 / 12
            fef[mi, :, ci] = r
            F[ix, ci] -= T.T @ r
        for di, (fx, fy, mz) in cs.get("master", {}).items():
            Fm[pos[("m", di, 0)], ci] += fx
            Fm[pos[("m", di, 1)], ci] += fy
            Fm[pos[("m", di, 2)], ci] += mz
    Fr = C.T @ F + Fm
    if len(red):
        if np.linalg.cond(Kr) > 1e14:
            raise ValueError("unstable or ill-conditioned structure")
        Ur = np.linalg.solve(Kr, Fr)
    else:
        Ur = np.zeros((0, len(names)))
    U = C @ Ur
    R = K @ U - F
    out = {}
    for ci, name in enumerate(names):
        mem = np.array([k @ T @ U[ix, ci] + fef[mi, :, ci] for mi, (ix, k, T, L) in enumerate(elems)])
        out[name] = dict(disp=U[:, ci].reshape(-1, 6), member=mem,
                         reactions={s: R[6 * s:6 * s + 6, ci] for s in supports},
                         master=[tuple(Ur[pos[("m", di, i)], ci] for i in range(3)) for di in range(len(diaphragms))])
    return out, [L for (_, _, _, L) in elems]


def beam_moment(f, w, L, npts=21):
    """Sagging-positive moment and shear along a horizontal member from local end forces.

    f: 12 local end forces, w: downward UDL (kN/m, positive down). Returns xs, M, V.
    """
    xs = np.linspace(0, L, npts)
    M = f[4] + f[2] * xs - w * xs**2 / 2
    V = f[2] - w * xs
    return xs, M, V
