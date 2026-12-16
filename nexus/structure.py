"""Preliminary RCC structural design for the generated house.

Method (a common hand/office method, automated):
1. Column grid on the layout's wall lines, spans <= 4.5 m.
2. Loads to IS 875 (dead, imposed), seismic to IS 1893 (Part 1): 2016 equivalent static.
3. Slab panels: IS 456 Annex D / Table 26 moment coefficients.
4. Beams and columns: plane substitute frames along every grid line, solved by the
   direct stiffness method for DL, LL and EQ; IS 456 Table 18 / IS 1893 cl. 6.3 combinations.
5. Members sized and reinforced to IS 456 with IS 13920 ductile-detailing minimums.
6. Isolated footings on the assumed safe bearing capacity.

This is a preliminary design for estimating and for an engineer's review; it is
not a substitute for a licensed structural engineer's design and drawings.
"""
from __future__ import annotations

import math

from . import codes as C
from .brief import Brief
from .frame import solve
from .rcc import (BARS, ast_required, bar_area, biaxial_ok, choose_bars, deflection_mf, mu_lim,
                  slab_spacing, tau_c, tau_c_max)

MAX_SPAN = 4.5
MIN_SPAN = 1.8
FOOTING_DEPTH = 1.5      # below ground level, m (confirm after soil test)
PLINTH = 0.45            # plinth height above ground, m
BEAM_B = 0.23
COVER_BEAM, COVER_COL, COVER_SLAB, COVER_FOOT = 25, 40, 20, 50

# IS 456 Table 26 coefficients, ly/lx = 1.0 1.1 1.2 1.3 1.4 1.5 1.75 2.0
_R = [1.0, 1.1, 1.2, 1.3, 1.4, 1.5, 1.75, 2.0]
_T26 = {
    "interior": dict(sx_neg=[.032, .037, .043, .047, .051, .053, .060, .065],
                     sx_pos=[.024, .028, .032, .036, .039, .041, .045, .049], sy_neg=.032, sy_pos=.024),
    "corner": dict(sx_neg=[.047, .053, .060, .065, .071, .075, .084, .091],
                   sx_pos=[.035, .040, .045, .049, .053, .056, .063, .069], sy_neg=.047, sy_pos=.035),
}


def _interp(xs, ys, x):
    x = min(max(x, xs[0]), xs[-1])
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            t = (x - xs[i]) / (xs[i + 1] - xs[i])
            return ys[i] + t * (ys[i + 1] - ys[i])
    return ys[-1]


def _grid_lines(cands, total):
    """Choose grid lines from candidate wall lines so spans stay within limits."""
    cnt = {}
    for c in cands:
        if 0.3 < c < total - 0.3:
            k = round(c, 3)
            cnt[k] = cnt.get(k, 0) + 1
    lines, cur = [0.0], 0.0
    while total - cur > MAX_SPAN + 1e-6:
        opts = [(n, c) for c, n in cnt.items() if cur + MIN_SPAN <= c <= cur + MAX_SPAN and total - c >= MIN_SPAN]
        if opts:
            n, c = max(opts, key=lambda nc: (nc[0], nc[1]))
        else:
            k = math.ceil((total - cur) / MAX_SPAN)
            c = cur + (total - cur) / k
        lines.append(c)
        cur = c
    lines.append(total)
    # use a well-supported wall line inside a long remaining span as well
    return lines


def _label(i, letters=True):
    return chr(ord("A") + i) if letters else str(i + 1)


def design(brief: Brief, scheme: dict, transform) -> dict:
    F = brief.floors
    H = brief.floor_height_m
    B = scheme["footprint"]["local_w"]
    L = scheme["footprint"]["local_d"]
    rooms = scheme["rooms"]
    u_c = [r["local"]["u"] for r in rooms] + [r["local"]["u"] + r["local"]["w"] for r in rooms
                                               if r["kind"] not in ("Dress",)]
    v_c = [r["local"]["v"] for r in rooms if r["kind"] not in ("Dress", "Balcony")]
    v_c += [r["local"]["v"] + r["local"]["d"] for r in rooms if r["kind"] not in ("Dress", "Balcony", "Bath")]
    us = _grid_lines(u_c, B)
    vs = _grid_lines(v_c, L)
    nu, nv = len(us), len(vs)
    zone = brief.zone
    fck, fy = C.FCK, C.FY
    E = C.EC * 1000  # kPa

    # ---------- slab design ---------------------------------------------------
    lx_max = max(min(us[i + 1] - us[i], vs[j + 1] - vs[j]) for i in range(nu - 1) for j in range(nv - 1))
    t_slab = max(0.125, math.ceil((lx_max * 1000 / 32 + 25) / 5) * 5 / 1000)
    slab_dead = {k: C.CONCRETE_UNIT_WT * t_slab + (C.ROOF_FINISH if k == F else C.FLOOR_FINISH + C.PARTITION_ALLOWANCE)
                 for k in range(1, F + 1)}
    slab_live = {k: (C.LIVE_ROOF if k == F else C.LIVE_FLOOR) for k in range(1, F + 1)}
    panels = []
    for k in range(1, F + 1):
        wu = 1.5 * (slab_dead[k] + slab_live[k])
        for i in range(nu - 1):
            for j in range(nv - 1):
                a, b_ = us[i + 1] - us[i], vs[j + 1] - vs[j]
                lx, ly = min(a, b_), max(a, b_)
                r = ly / lx
                interior = 0 < i < nu - 2 and 0 < j < nv - 2
                case = "interior" if interior else "corner"
                d = t_slab * 1000 - COVER_SLAB - 5
                if r > 2.0:
                    kind = "one-way"
                    Mpos = wu * lx * lx / 10 * 1e6
                    Mneg = Mpos
                    Mly = 0.0
                else:
                    kind = "two-way"
                    tbl = _T26[case]
                    Mpos = _interp(_R, tbl["sx_pos"], r) * wu * lx * lx * 1e6
                    Mneg = _interp(_R, tbl["sx_neg"], r) * wu * lx * lx * 1e6
                    Mly = tbl["sy_pos"] * wu * lx * lx * 1e6
                amin = 0.0012 * 1000 * t_slab * 1000
                ax = max(ast_required(Mpos, 1000, d), amin)
                an = max(ast_required(Mneg, 1000, d), amin)
                ay = max(ast_required(Mly, 1000, d - 8), amin)
                dx, sx, _ = slab_spacing(ax, d)
                dn, sn, _ = slab_spacing(an, d)
                dy, sy, _ = slab_spacing(ay, d - 8)
                panels.append(dict(level=k, cell=f"{_label(i)}{j + 1}-{_label(i + 1)}{j + 2}", lx=round(lx, 2), ly=round(ly, 2),
                                   type=kind, edge_case=case, wu_kPa=round(wu, 2),
                                   short_bottom=f"{dx} mm @ {sx} c/c", long_bottom=f"{dy} mm @ {sy} c/c",
                                   top_at_supports=f"{dn} mm @ {sn} c/c",
                                   Mu_short_kNm_per_m=round(Mpos / 1e6, 2), Mu_support_kNm_per_m=round(Mneg / 1e6, 2)))

    # ---------- member loads ------------------------------------------------
    def tributary(line_axis, line_pos_idx, seg_idx, k):
        """Equivalent UDL (kN/m) from slab panels on both sides of a beam segment."""
        dead = live = 0.0
        if line_axis == "u":  # beam along u at v = vs[j]
            j, i = line_pos_idx, seg_idx
            span = us[i + 1] - us[i]
            sides = [j - 1, j]
            for jj in sides:
                if 0 <= jj < nv - 1:
                    other = vs[jj + 1] - vs[jj]
                    lx, ly = min(span, other), max(span, other)
                    if span >= other:   # beam on the long side: trapezoidal
                        f = lx / 6 * (3 - (lx / ly) ** 2)
                    else:
                        f = lx / 3
                    dead += slab_dead[k] * f
                    live += slab_live[k] * f
        else:
            i, j = line_pos_idx, seg_idx
            span = vs[j + 1] - vs[j]
            for ii in (i - 1, i):
                if 0 <= ii < nu - 1:
                    other = us[ii + 1] - us[ii]
                    lx, ly = min(span, other), max(span, other)
                    f = lx / 6 * (3 - (lx / ly) ** 2) if span >= other else lx / 3
                    dead += slab_dead[k] * f
                    live += slab_live[k] * f
        return dead, live

    def on_perimeter(axis, idx):
        return idx == 0 or idx == (nv - 1 if axis == "u" else nu - 1)

    beam_D = {}
    col_size = {}
    for i in range(nu):
        for j in range(nv):
            col_size[(i, j)] = [0.23, 0.30] if zone == "II" and F == 1 else [0.30, 0.30]

    def initial_D(span):
        return max(0.38, math.ceil(span / 12 / 0.025) * 0.025)

    for axis, n_lines in (("u", nv), ("v", nu)):
        segs = us if axis == "u" else vs
        for li in range(n_lines):
            for si in range(len(segs) - 1):
                span = segs[si + 1] - segs[si]
                beam_D[(axis, li, si, 0)] = max(0.30, math.ceil(span / 15 / 0.025) * 0.025)   # plinth beam
                for k in range(1, F + 1):
                    beam_D[(axis, li, si, k)] = initial_D(span)

    # ---------- seismic (IS 1893) ---------------------------------------------
    Z = C.ZONE_FACTOR[zone]
    I_imp, R_red = 1.0, 5.0
    h_total = F * H
    storey_w = {}
    wall_ext = C.BRICK_UNIT_WT * 0.23 * (H - 0.45) * 0.8   # 20% openings
    parapet = C.BRICK_UNIT_WT * 0.115 * 1.0
    perim = 2 * (B + L)
    for k in range(1, F + 1):
        w = (slab_dead[k] + (0.25 * slab_live[k] if k < F else 0)) * B * L
        beams_len = nv * B + nu * L
        w += beams_len * BEAM_B * 0.3 * C.CONCRETE_UNIT_WT
        w += nu * nv * 0.3 * 0.3 * H * C.CONCRETE_UNIT_WT
        w += wall_ext * perim * (0.5 if k == F else 1.0) + (parapet * perim if k == F else 0)
        storey_w[k] = w
    W = sum(storey_w.values())
    eq = {}
    for direction, dim in (("u", B), ("v", L)):
        T = 0.09 * h_total / math.sqrt(dim)
        Sa = C.spectrum_sa_g(T, brief.soil)
        Ah = max(Z / 2 * I_imp / R_red * Sa, {"II": .007, "III": .011, "IV": .016, "V": .024}[zone])
        VB = Ah * W
        whh = sum(storey_w[k] * (k * H) ** 2 for k in storey_w)
        Q = {k: VB * storey_w[k] * (k * H) ** 2 / whh for k in storey_w}
        eq[direction] = dict(T=round(T, 3), Sa_g=round(Sa, 3), Ah=round(Ah, 4), VB_kN=round(VB, 1),
                             storey_forces_kN={k: round(v, 1) for k, v in Q.items()})

    # ---------- frame analysis, iterate sizes twice -----------------------------
    base_h = FOOTING_DEPTH - 0.4 + PLINTH   # footing top (~0.4 m footing) to plinth
    # node levels: 0 footing top, 1 plinth, 1 + k floor k
    levels_y = [0.0, base_h] + [base_h + H * k for k in range(1, F + 1)]

    combos = {
        "1.5(DL+LL)": dict(D=1.5, L=1.5, E=0.0),
        "1.2(DL+LL+EL)": dict(D=1.2, L=1.2, E=1.2), "1.2(DL+LL-EL)": dict(D=1.2, L=1.2, E=-1.2),
        "1.5(DL+EL)": dict(D=1.5, L=0, E=1.5), "1.5(DL-EL)": dict(D=1.5, L=0, E=-1.5),
        "0.9DL+1.5EL": dict(D=0.9, L=0, E=1.5), "0.9DL-1.5EL": dict(D=0.9, L=0, E=-1.5),
    }
    results = {}
    for it in range(3):
        results = {}
        for axis, n_lines in (("u", nv), ("v", nu)):
            pos = us if axis == "u" else vs     # node positions along the frame
            frames_in_dir = n_lines
            for li in range(n_lines):
                nodes, mem, meta = [], [], []
                idx = {}
                for n in range(F + 2):
                    for p_i, p in enumerate(pos):
                        idx[(n, p_i)] = len(nodes)
                        nodes.append((p, levels_y[n]))
                udl_D, udl_L, nodal_E = {}, {}, {}
                for p_i in range(len(pos)):
                    for k in range(F + 1):          # segment 0 = stub below plinth
                        cij = (p_i, li) if axis == "u" else (li, p_i)
                        b, h = col_size[cij]
                        depth = h if axis == "u" else b
                        width = b if axis == "u" else h
                        mem.append(dict(a=idx[(k, p_i)], b=idx[(k + 1, p_i)], E=E, A=b * h, I=width * depth ** 3 / 12))
                        meta.append(("col", cij, k))
                for k in range(0, F + 1):          # beam level k sits at node level k + 1
                    for si in range(len(pos) - 1):
                        Dk = beam_D[(axis, li, si, k)]
                        mi = len(mem)
                        flange = 1.5 if k > 0 else 1.0
                        mem.append(dict(a=idx[(k + 1, si)], b=idx[(k + 1, si + 1)], E=E, A=BEAM_B * Dk,
                                        I=BEAM_B * Dk ** 3 / 12 * flange))
                        meta.append(("beam", (axis, li, si, k), k))
                        if k > 0:
                            dl, ll = tributary(axis, li, si, k)
                            dl += BEAM_B * (Dk - t_slab) * C.CONCRETE_UNIT_WT
                        else:
                            dl, ll = BEAM_B * Dk * C.CONCRETE_UNIT_WT, 0.0
                        if on_perimeter(axis, li):
                            dl += parapet if k == F else wall_ext
                        udl_D[mi], udl_L[mi] = -dl, -ll
                Q = eq[axis]["storey_forces_kN"]
                for k in range(1, F + 1):
                    share = Q[k] / frames_in_dir / len(pos)
                    for p_i in range(len(pos)):
                        nodal_E[idx[(k + 1, p_i)]] = (share, 0.0, 0.0)
                fixed = [idx[(0, p_i)] for p_i in range(len(pos))]
                res = solve(nodes, mem, fixed, {"D": dict(udl=udl_D), "L": dict(udl=udl_L), "E": dict(nodal=nodal_E)})
                results[(axis, li)] = (nodes, mem, meta, res, udl_D, udl_L)
        beams_out, cols_force = _envelopes(results, combos)
        changed = _resize(beams_out, cols_force, beam_D, col_size, us, vs, F, fck, fy)
        if not changed:
            break

    beams = _design_beams(beams_out, beam_D, us, vs, fck, fy)
    columns, col_notes = _design_columns(cols_force, col_size, us, vs, levels_y, F, fck, fy, transform)
    footings, foot_notes = _design_footings(results, col_size, us, vs, brief, transform)
    stair = _design_stair(H)

    grid_u = [dict(label=_label(i), pos=round(p, 3)) for i, p in enumerate(us)]
    grid_v = [dict(label=_label(j, False), pos=round(p, 3)) for j, p in enumerate(vs)]
    steel = sum(c["steel_kg"] for c in columns) + sum(b["steel_kg"] for b in beams) + sum(f["steel_kg"] for f in footings)
    slab_area = B * L * F
    slab_steel = slab_area * t_slab * 85  # kg, typical 0.85% vol x 7850 for two-way slabs (estimate)
    return dict(
        materials=dict(concrete=f"M{int(fck)}", steel=f"Fe{int(fy)}", Ec_MPa=round(C.EC), cover_mm=dict(
            slab=COVER_SLAB, beam=COVER_BEAM, column=COVER_COL, footing=COVER_FOOT)),
        grid=dict(u=grid_u, v=grid_v, spans_u=[round(us[i + 1] - us[i], 3) for i in range(nu - 1)],
                  spans_v=[round(vs[j + 1] - vs[j], 3) for j in range(nv - 1)]),
        levels_m=[round(y, 3) for y in levels_y],
        loads=dict(slab_thickness_mm=round(t_slab * 1000), dead_kPa={k: round(v, 2) for k, v in slab_dead.items()},
                   live_kPa=slab_live, external_wall_kN_per_m=round(wall_ext, 2), parapet_kN_per_m=round(parapet, 2)),
        seismic=dict(zone=zone, Z=Z, I=I_imp, R=R_red, soil=brief.soil, seismic_weight_kN=round(W, 1),
                     storey_weight_kN={k: round(v, 1) for k, v in storey_w.items()}, u=eq["u"], v=eq["v"],
                     system="Special RC moment-resisting frame (SMRF) with IS 13920 ductile detailing"),
        combinations=list(combos),
        slabs=dict(thickness_mm=round(t_slab * 1000), panels=panels, steel_kg=round(slab_steel)),
        beams=beams, columns=columns, footings=footings, stair=stair,
        steel_total_kg=round(steel + slab_steel),
        notes=col_notes + foot_notes + [
            "Preliminary design by substitute plane frames; accidental torsion, soft-storey and drift checks "
            "need a 3D analysis by the structural engineer.",
            f"Safe bearing capacity assumed {C.SOIL_SBC[brief.soil]:.0f} kN/m² for '{brief.soil}' soil at "
            f"{FOOTING_DEPTH} m depth - confirm with a soil investigation (IS 1892).",
            "Wind load not governing for low-rise RC frames of this size; verify for coastal/cyclone zones (IS 875 Part 3).",
        ],
    )


def _envelopes(results, combos):
    beams, cols = {}, {}
    for (axis, li), (nodes, mem, meta, res, udl_D, udl_L) in results.items():
        for mi, (kind, key, k) in enumerate(meta):
            fD, fL, fE = res["D"]["member"][mi], res["L"]["member"][mi], res["E"]["member"][mi]
            if kind == "beam":
                a, b = mem[mi]["a"], mem[mi]["b"]
                Lb = abs(nodes[b][0] - nodes[a][0])
                env = dict(pos=0.0, neg_a=0.0, neg_b=0.0, V=0.0, span=Lb, wD=-udl_D[mi], wL=-udl_L[mi])
                for name, cf in combos.items():
                    f = [cf["D"] * x + cf["L"] * y + cf["E"] * z for x, y, z in zip(fD, fL, fE)]
                    w = cf["D"] * env["wD"] + cf["L"] * env["wL"]
                    Va, Ma = f[1], f[2]
                    xs = [Lb * t / 20 for t in range(21)]
                    Ms = [-Ma + Va * x - w * x * x / 2 for x in xs]
                    env["pos"] = max(env["pos"], max(Ms))
                    env["neg_a"] = min(env["neg_a"], Ms[0])
                    env["neg_b"] = min(env["neg_b"], Ms[-1])
                    env["V"] = max(env["V"], abs(f[1]), abs(f[4]))
                env["gravity_shear"] = 1.2 * (env["wD"] + env["wL"]) * Lb / 2
                beams[key] = env
            else:
                cij = key
                c = cols.setdefault((cij, k), dict(D=[0, 0, 0], L=[0, 0, 0], Eu=[0, 0, 0], Ev=[0, 0, 0]))
                # store axial (sum of both frames) and in-plane moments per direction
                N = (fD[0], fL[0], fE[0])
                Mm = (max(abs(fD[2]), abs(fD[5])), max(abs(fL[2]), abs(fL[5])), max(abs(fE[2]), abs(fE[5])))
                slot = 0 if axis == "u" else 1
                c["D"][2] += N[0]
                c["L"][2] += N[1]
                c["D"][slot] = Mm[0]
                c["L"][slot] = Mm[1]
                if axis == "u":
                    c["Eu"] = [Mm[2], 0, N[2]]
                else:
                    c["Ev"] = [0, Mm[2], N[2]]
    return beams, cols


def _col_combos(c):
    """Factored (Pu kN, Mux, Muy kNm) for IS 1893 6.3.4 combinations with 100% + 30% rule."""
    out = []
    D, L = c["D"], c["L"]
    for fd, fl in ((1.5, 1.5),):
        out.append((fd * D[2] + fl * L[2], fd * D[0] + fl * L[0], fd * D[1] + fl * L[1]))
    for fd, fl, fe in ((1.2, 1.2, 1.2), (1.5, 0, 1.5), (0.9, 0, 1.5)):
        for main, other in ((c["Eu"], c["Ev"]), (c["Ev"], c["Eu"])):
            for s in (1, -1):
                P = fd * D[2] + fl * L[2] + s * fe * (abs(main[2]) + 0.3 * abs(other[2]))
                Mx = fd * D[0] + fl * L[0] + fe * (main[0] + 0.3 * other[0])
                My = fd * D[1] + fl * L[1] + fe * (main[1] + 0.3 * other[1])
                out.append((P, Mx, My))
    return out


def _resize(beams, cols, beam_D, col_size, us, vs, F, fck, fy):
    changed = False
    for key, env in beams.items():
        D = beam_D[key]
        d = D * 1000 - COVER_BEAM - 8 - 8
        Mu = max(env["pos"], -env["neg_a"], -env["neg_b"]) * 1e6
        while Mu > mu_lim(BEAM_B * 1000, d) and D < 0.60:
            D = round(D + 0.05, 3)
            d = D * 1000 - COVER_BEAM - 16
        if D != beam_D[key]:
            beam_D[key] = D
            changed = True
    for (cij, k), c in cols.items():
        b, h = col_size[cij]
        Pu = max(p for p, _, _ in _col_combos(c)) * 1000
        while Pu > 0.4 * fck * b * h * 1e6 * 0.9 and max(b, h) < 0.6:
            if b <= h:
                b = round(b + 0.05, 3)
            else:
                h = round(h + 0.05, 3)
        if [b, h] != col_size[cij]:
            col_size[cij] = [b, h]
            changed = True
    return changed


def _design_beams(beams, beam_D, us, vs, fck, fy):
    out = []
    for key, env in sorted(beams.items(), key=lambda kv: (kv[0][3], kv[0][0], kv[0][1], kv[0][2])):
        axis, li, si, k = key
        D = beam_D[key]
        b = BEAM_B * 1000
        d = D * 1000 - COVER_BEAM - 8 - 8
        span = env["span"]
        Mpos, Mneg = env["pos"] * 1e6, -min(env["neg_a"], env["neg_b"]) * 1e6
        amin = 0.85 * b * d / fy
        ab = max(ast_required(Mpos, b, d), amin)
        at = max(ast_required(Mneg, b, d), amin)
        note = ""
        if math.isinf(ab) or math.isinf(at):
            note = "Doubly reinforced section required - increase depth"
            ab = min(ab, 0.04 * b * D * 1000)
            at = min(at, 0.04 * b * D * 1000)
        ab = max(ab, 0.5 * at)   # IS 13920: bottom steel at face >= half of top steel
        nb, db, ab_p = choose_bars(ab)
        nt, dt, at_p = choose_bars(at)
        # capacity-based design shear (IS 13920 cl. 6.3.3)
        def cap(As):
            xu = 0.87 * fy * As / (0.36 * fck * b)
            return 0.87 * fy * As * (d - 0.42 * xu) / 1e6
        Vcap = env["gravity_shear"] + 1.4 * (cap(at_p) + cap(ab_p)) / span
        Vu = max(env["V"], Vcap) * 1000
        tv = Vu / (b * d)
        tc = tau_c(100 * ab_p / (b * d), fck)
        if tv > tau_c_max(fck):
            note = (note + "; " if note else "") + "Shear stress exceeds limit - increase section"
        Vus = max(Vu - tc * b * d, 0)
        Asv = 2 * bar_area(8)
        s_shear = 0.87 * fy * Asv * d / Vus if Vus > 0 else 1e9
        s_min = 0.87 * fy * Asv / (0.4 * b)
        s_mid = int(min(s_shear, s_min, 0.5 * d, 300) // 10 * 10)
        s_end = int(min(s_mid, d / 4, 6 * min(db, dt), 100) // 10 * 10)
        pt = 100 * ab_p / (b * d)
        fs = 0.58 * fy * min(1, ab / ab_p)
        allow = 26 * deflection_mf(pt, fs)
        defl_ok = span * 1000 / d <= allow
        steel = (ab_p + at_p) / 1e6 * (span + 0.6) * 7850 + Asv / 1e6 * (2 * (b + D * 1000 - 100) / 1000) * (span * 1000 / max(s_mid, 75) + 1) * 7850
        if axis == "u":   # beam along u at v-line li, between u-lines si and si+1
            c1, c2 = f"{_label(si)}{li + 1}", f"{_label(si + 1)}{li + 1}"
        else:
            c1, c2 = f"{_label(li)}{si + 1}", f"{_label(li)}{si + 2}"
        tag = ("PB" if k == 0 else f"B{k}") + f"-{c1}-{c2}"
        out.append(dict(id=tag, level=k, kind="plinth beam" if k == 0 else "floor beam" if k < max(kk[3] for kk in beams) else "roof beam", axis=axis, line=li, segment=si, span_m=round(span, 3),
                        b_mm=int(b), D_mm=int(round(D * 1000)),
                        Mu_sag_kNm=round(env["pos"], 1), Mu_hog_kNm=round(-min(env["neg_a"], env["neg_b"]), 1),
                        Vu_kN=round(Vu / 1000, 1),
                        bottom=f"{nb}-{db}φ", top=f"{nt}-{dt}φ",
                        stirrups=f"2L-8φ @ {s_end} c/c for 2d from supports, @ {s_mid} c/c elsewhere",
                        deflection_ok=defl_ok, note=note, steel_kg=round(steel, 1),
                        concrete_m3=round(BEAM_B * D * span, 3)))
    return out


def _column_trial(cij, segs, size, levels_y, fck, fy):
    """True if every storey works with <= 2.5 % steel at this size, else None."""
    b, h = size
    for k, c in segs:
        Lc = levels_y[k + 1] - levels_y[k]
        lex = (1.2 if k > 0 else 1.0) * Lc
        ok_any = False
        for n, dia in ((4, 12), (4, 16), (8, 12), (4, 20), (8, 16), (4, 25), (8, 20), (12, 16), (12, 20)):
            Asc = n * bar_area(dia)
            if Asc / (b * h * 1e6) > 0.025 or Asc / (b * h * 1e6) < 0.008:
                continue
            good = True
            for Pu, Mx, My in _col_combos(c):
                Pu = max(Pu, 0.0)
                Mx = max(abs(Mx), Pu * max(Lc / 500 + h / 30, 0.02))
                My = max(abs(My), Pu * max(Lc / 500 + b / 30, 0.02))
                if lex / h > 12:
                    Mx += Pu * h / 2 * (lex / h) ** 2 / 1000
                if lex / b > 12:
                    My += Pu * b / 2 * (lex / b) ** 2 / 1000
                if biaxial_ok(b * 1000, h * 1000, n, dia, Pu * 1000, Mx * 1e6, My * 1e6, fck, fy, COVER_COL)[0] > 1:
                    good = False
                    break
            if good:
                ok_any = True
                break
        if not ok_any:
            return None
    return True


def _design_columns(cols, col_size, us, vs, levels_y, F, fck, fy, transform):
    out, notes = [], []
    by_col = {}
    for (cij, k), c in cols.items():
        by_col.setdefault(cij, []).append((k, c))
    for cij, segs in sorted(by_col.items()):
        i, j = cij
        for _ in range(6):
            trial = _column_trial(cij, segs, col_size[cij], levels_y, fck, fy)
            if trial is not None or max(col_size[cij]) >= 0.6:
                break
            b0, h0 = col_size[cij]
            col_size[cij] = [b0, round(h0 + 0.05, 3)] if h0 <= b0 else [round(b0 + 0.05, 3), h0]
        b, h = col_size[cij]
        storeys = []
        steel_kg = 0.0
        conc = 0.0
        for k, c in sorted(segs):
            Lc = levels_y[k + 1] - levels_y[k]
            lex = (1.2 if k > 0 else 1.0) * Lc     # sway frame, IS 456 Annex E (conservative)
            best = None
            for n in (4, 8, 12):
                for dia in (12, 16, 20, 25):
                    Asc = n * bar_area(dia)
                    p = Asc / (b * h * 1e6)
                    if p < 0.008 or p > 0.04:
                        continue
                    ok_all, worst = True, 0.0
                    for Pu, Mx, My in _col_combos(c):
                        Pu = max(Pu, 0.0)
                        emin_x = max(Lc * 1000 / 500 + h * 1000 / 30, 20) / 1000
                        emin_y = max(Lc * 1000 / 500 + b * 1000 / 30, 20) / 1000
                        Mx = max(abs(Mx), Pu * emin_x)
                        My = max(abs(My), Pu * emin_y)
                        if lex / h > 12:
                            Mx += Pu * h / 2000 * (lex / h) ** 2
                        if lex / b > 12:
                            My += Pu * b / 2000 * (lex / b) ** 2
                        ratio, _ = biaxial_ok(b * 1000, h * 1000, n, dia, Pu * 1000, Mx * 1e6, My * 1e6, fck, fy, COVER_COL)
                        worst = max(worst, ratio)
                        if ratio > 1.0:
                            ok_all = False
                            break
                    if ok_all:
                        best = (Asc, n, dia, worst)
                        break
                if best:
                    break
            if best is None:
                notes.append(f"Column {_label(i)}{j + 1} storey {k}: needs a larger section than {int(b*1000)}x{int(h*1000)} mm")
                best = (12 * bar_area(25), 12, 25, 9.99)
            Asc, n, dia, ratio = best
            ties_dia = 8 if dia <= 20 else 10
            s_ties = int(min(b * 1000, h * 1000, 16 * dia, 300) // 10 * 10)
            s_conf = int(min(min(b, h) * 1000 / 4, 6 * dia, 100) // 10 * 10)
            l0 = max(max(b, h) * 1000, Lc * 1000 / 6, 450)
            Pu_max = max(p for p, _, _ in _col_combos(c))
            storeys.append(dict(storey=k, name="Footing to plinth" if k == 0 else f"Storey {k}", length_m=round(Lc, 2), Pu_kN=round(Pu_max, 1),
                                bars=f"{n}-{dia}φ", steel_percent=round(100 * Asc / (b * h * 1e6), 2),
                                interaction_ratio=round(ratio, 2),
                                ties=f"{ties_dia}φ @ {s_ties} c/c; @ {s_conf} c/c over {int(l0)} mm at each end (IS 13920)"))
            steel_kg += Asc / 1e6 * (Lc + 0.6) * 7850 + bar_area(ties_dia) / 1e6 * 2 * (b + h) * (Lc * 1000 / s_ties + 6) * 7850
            conc += b * h * Lc
        x, y = transform(us[i], vs[j])
        out.append(dict(id=f"{_label(i)}{j + 1}", i=i, j=j, x=round(x, 3), y=round(y, 3), u=round(us[i], 3),
                        v=round(vs[j], 3), b_mm=int(round(b * 1000)), h_mm=int(round(h * 1000)), storeys=storeys,
                        steel_kg=round(steel_kg, 1), concrete_m3=round(conc, 3)))
    return out, notes


def _design_footings(results, col_size, us, vs, brief, transform):
    sbc = C.SOIL_SBC[brief.soil]
    fck, fy = C.FCK, C.FY
    base = {}
    for (axis, li), (nodes, mem, meta, res, *_rest) in results.items():
        npos = len(us) if axis == "u" else len(vs)
        for p_i in range(npos):
            cij = (p_i, li) if axis == "u" else (li, p_i)
            rD, rL = res["D"]["reactions"][p_i][1], res["L"]["reactions"][p_i][1]
            b = base.setdefault(cij, [0.0, 0.0])
            b[0] += rD
            b[1] += rL
    out, notes = [], []
    for cij, (Pd, Pl) in sorted(base.items()):
        i, j = cij
        P = Pd + Pl
        a = max(col_size[cij]) * 1000
        side = max(1.2, math.ceil(math.sqrt(1.1 * P / sbc) / 0.1) * 0.1)
        qu = 1.5 * P / side ** 2 / 1000   # N/mm2
        S = side * 1000
        d = 250.0
        while True:
            Vu1 = qu * S * max(0, (S - a) / 2 - d)
            tc = tau_c(0.25, fck)
            Vp = qu * (S * S - (a + d) ** 2)
            tp = 0.25 * math.sqrt(fck)
            if Vu1 <= tc * S * d and Vp <= tp * 4 * (a + d) * d:
                break
            d += 25
        Mu = qu * S * ((S - a) / 2) ** 2 / 2
        D = math.ceil((d + COVER_FOOT + 12) / 50) * 50
        D = max(D, 300)
        d = D - COVER_FOOT - 12
        Ast = max(ast_required(Mu, S, d), 0.0012 * S * D)
        per_m = Ast / side
        dia, sp, _ = slab_spacing(per_m, d, dia_opts=(10, 12, 16))
        n_bars = int(S / sp) + 1
        steel = 2 * n_bars * bar_area(dia) / 1e6 * (side - 0.1) * 7850
        x, y = transform(us[i], vs[j])
        out.append(dict(id=f"F-{_label(i)}{j + 1}", column=f"{_label(i)}{j + 1}", x=round(x, 3), y=round(y, 3),
                        u=round(us[i], 3), v=round(vs[j], 3),
                        service_load_kN=round(P, 1), size_m=round(side, 2), depth_mm=int(D),
                        bars=f"{dia}φ @ {sp} c/c both ways (bottom)", founding_depth_m=FOOTING_DEPTH,
                        bearing_pressure_kPa=round(1.1 * P / side ** 2, 1), sbc_kPa=sbc,
                        steel_kg=round(steel, 1), concrete_m3=round(side * side * D / 1000, 3)))
    # overlap check
    for f1 in out:
        for f2 in out:
            if f1 is f2:
                continue
            du, dv = abs(f1["u"] - f2["u"]), abs(f1["v"] - f2["v"])
            gap = (f1["size_m"] + f2["size_m"]) / 2
            if (du < 1e-6 and dv < gap) or (dv < 1e-6 and du < gap):
                notes.append(f"Footings {f1['id']} and {f2['id']} overlap - use a combined or strip footing")
                break
    return out, sorted(set(notes))


def _design_stair(H):
    n = math.ceil(H / 0.175)
    if n % 2:
        n += 1
    riser = H / n
    tread = 0.25
    flight_risers = n // 2
    going = (flight_risers - 1) * tread
    span = going + 1.0
    waist = max(0.15, math.ceil(span * 1000 / 20 / 10) * 10 / 1000)
    slope = math.hypot(riser, tread) / tread
    w = 1.5 * (C.CONCRETE_UNIT_WT * waist * slope + C.CONCRETE_UNIT_WT * riser / 2 + C.FLOOR_FINISH + C.LIVE_STAIR)
    Mu = w * span * span / 8 * 1e6
    d = waist * 1000 - 20 - 6
    Ast = max(ast_required(Mu, 1000, d), 0.0012 * 1000 * waist * 1000)
    dia, sp, _ = slab_spacing(Ast, d, dia_opts=(10, 12))
    return dict(type="Dog-legged RCC stair", risers_per_floor=n, riser_mm=round(riser * 1000), tread_mm=int(tread * 1000),
                flight_width_mm=900, waist_mm=int(waist * 1000), main_bars=f"{dia}φ @ {sp} c/c",
                distribution="8φ @ 200 c/c", headroom_m=2.2,
                nbc_ok=riser <= 0.19 and tread >= 0.25)
