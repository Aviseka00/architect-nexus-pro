"""Linear-elastic 2D frame solver (direct stiffness), SI units (m, kN, kN m).

Supports nodal loads and uniformly distributed loads on members (local y),
several load cases solved at once, fixed supports.
"""
from __future__ import annotations

import numpy as np


def _k_local(E, A, I, L):
    ea, ei = E * A / L, E * I
    return np.array([
        [ea, 0, 0, -ea, 0, 0],
        [0, 12 * ei / L**3, 6 * ei / L**2, 0, -12 * ei / L**3, 6 * ei / L**2],
        [0, 6 * ei / L**2, 4 * ei / L, 0, -6 * ei / L**2, 2 * ei / L],
        [-ea, 0, 0, ea, 0, 0],
        [0, -12 * ei / L**3, -6 * ei / L**2, 0, 12 * ei / L**3, -6 * ei / L**2],
        [0, 6 * ei / L**2, 2 * ei / L, 0, -6 * ei / L**2, 4 * ei / L],
    ])


def solve(nodes, members, fixed, cases):
    """Solve a planar frame.

    nodes:   [(x, y)] in m
    members: [dict(a, b, E [kPa], A [m2], I [m4])]
    fixed:   node indices with all 3 dofs restrained
    cases:   {name: dict(nodal={node: (Fx, Fy, Mz)}, udl={member: w})}
             udl w is in kN/m along local y (negative = downward for a beam drawn left->right)
    Returns {name: dict(disp=[[ux,uy,rz]], reactions=[[Fx,Fy,Mz]], member=[[N1,V1,M1,N2,V2,M2]])}
    Member end forces are forces *on the member* in local axes.
    """
    n = 3 * len(nodes)
    K = np.zeros((n, n))
    elems = []
    for m in members:
        a, b = m["a"], m["b"]
        (x1, y1), (x2, y2) = nodes[a], nodes[b]
        L = float(np.hypot(x2 - x1, y2 - y1))
        if L < 1e-6:
            raise ValueError("zero-length member")
        c, s = (x2 - x1) / L, (y2 - y1) / L
        R = np.array([[c, s, 0], [-s, c, 0], [0, 0, 1]])
        T = np.zeros((6, 6))
        T[:3, :3] = R
        T[3:, 3:] = R
        k = _k_local(m["E"], m["A"], m["I"], L)
        ix = [3 * a, 3 * a + 1, 3 * a + 2, 3 * b, 3 * b + 1, 3 * b + 2]
        K[np.ix_(ix, ix)] += T.T @ k @ T
        elems.append((ix, k, T, L))
    restrained = sorted({3 * i + j for i in fixed for j in range(3)})
    free = np.array(sorted(set(range(n)) - set(restrained)))
    names = list(cases)
    F = np.zeros((n, len(names)))
    fef = np.zeros((len(members), 6, len(names)))
    for ci, name in enumerate(names):
        case = cases[name]
        for node, (fx, fy, mz) in case.get("nodal", {}).items():
            F[3 * node:3 * node + 3, ci] += (fx, fy, mz)
        for mi, w in case.get("udl", {}).items():
            ix, k, T, L = elems[mi]
            r = np.array([0, -w * L / 2, -w * L**2 / 12, 0, -w * L / 2, w * L**2 / 12])  # fixed-end reactions
            fef[mi, :, ci] = r
            F[ix, ci] += T.T @ (-r)
    U = np.zeros((n, len(names)))
    if len(free):
        kf = K[np.ix_(free, free)]
        if np.linalg.cond(kf) > 1e13:
            raise ValueError("unstable or ill-conditioned frame")
        U[free] = np.linalg.solve(kf, F[free])
    reac = K @ U - F
    out = {}
    for ci, name in enumerate(names):
        mem = []
        for mi, (ix, k, T, L) in enumerate(elems):
            mem.append((k @ T @ U[ix, ci] + fef[mi, :, ci]).tolist())
        out[name] = dict(disp=U[:, ci].reshape(-1, 3).tolist(), reactions=reac[:, ci].reshape(-1, 3).tolist(),
                         member=mem, residual=float(np.linalg.norm(reac[free, ci])) if len(free) else 0.0)
    return out


def portal(span, height, E_gpa, A, I, vertical, horizontal):
    """Single-bay portal with nodal loads (kept for the /health/solver self-check)."""
    nodes = [(0, 0), (span, 0), (0, height), (span, height)]
    mem = [dict(a=a, b=b, E=E_gpa * 1e6, A=A, I=I) for a, b in [(0, 2), (1, 3), (2, 3)]]
    res = solve(nodes, mem, [0, 1], {"c": dict(nodal={2: (horizontal / 2, -vertical / 2, 0),
                                                      3: (horizontal / 2, -vertical / 2, 0)})})["c"]
    return res
