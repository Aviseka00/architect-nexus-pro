"""Preliminary RCC structural design of the generated house on a 3D frame model.

1. Column grid on the layout's wall lines (spans <= 4.5 m).
2. Loads: IS 875 Part 1/2 dead and imposed loads, traced step by step.
3. Slabs: IS 456 Annex D / Table 26 moment coefficients.
4. Analysis: 3D space frame (columns, floor + plinth beams) with rigid floor diaphragms,
   cracked stiffness (IS 1893 cl. 6.4.3.1: 0.7 Ig columns, 0.35 Ig beams).
5. Seismic: IS 1893 (Part 1): 2016 equivalent static method, both directions, accidental
   eccentricity +/-5 % (cl. 7.8.2), 100 % + 30 % rule (cl. 6.3.4.1), storey drift (cl. 7.11.1).
6. Design: IS 456 limit state with IS 13920 ductile detailing; isolated footings checked
   for gravity and seismic service pressures.

Preliminary design for estimating and for a licensed structural engineer's review.
"""
from __future__ import annotations

import math

import numpy as np

from . import codes as C
from .brief import Brief
from .frame3d import beam_moment, solve, torsion_constant
from .rcc import (ast_required, bar_area, biaxial_ok, choose_bars, deflection_mf, mu_lim, slab_spacing, tau_c,
                  tau_c_max)

MAX_SPAN = 4.5
MIN_SPAN = 1.8
FOOTING_DEPTH = 1.5      # founding level below ground, m (confirm after soil test)
PLINTH = 0.45            # plinth height above ground, m
BEAM_B = 0.23
COVER_BEAM, COVER_COL, COVER_SLAB, COVER_FOOT = 25, 40, 20, 50
TAU_BD = 1.4 * 1.6       # IS 456 26.2.1.1, M25 deformed bars, tension


def ld(dia, fy=C.FY):
    """Development length (mm), IS 456 26.2.1."""
    return math.ceil(dia * 0.87 * fy / (4 * TAU_BD) / 10) * 10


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
    return lines


def _label(i, letters=True):
    return chr(ord("A") + i) if letters else str(i + 1)


def r2(v, n=2):
    return round(float(v), n)


# ----------------------------------------------------------------------------------
def design(brief: Brief, scheme: dict, transform) -> dict:
    F = brief.floors
    H = brief.floor_height_m
    B = scheme["footprint"]["local_w"]
    L = scheme["footprint"]["local_d"]
    rooms = scheme["rooms"]
    u_c = [r["local"]["u"] for r in rooms] + [r["local"]["u"] + r["local"]["w"] for r in rooms if r["kind"] != "Dress"]
    v_c = [r["local"]["v"] for r in rooms if r["kind"] not in ("Dress", "Balcony")]
    v_c += [r["local"]["v"] + r["local"]["d"] for r in rooms if r["kind"] not in ("Dress", "Balcony", "Bath")]
    us, vs = _grid_lines(u_c, B), _grid_lines(v_c, L)
    nu, nv = len(us), len(vs)
    zone = brief.zone
    fck, fy = C.FCK, C.FY
    E = C.EC * 1000           # kPa
    G = E / 2.4               # Poisson 0.2
    calc = {}

    # ---- slab loads (IS 875) and design (IS 456 Table 26) ------------------------------
    lx_max = max(min(us[i + 1] - us[i], vs[j + 1] - vs[j]) for i in range(nu - 1) for j in range(nv - 1))
    t_slab = max(0.125, math.ceil((lx_max * 1000 / 32 + 25) / 5) * 5 / 1000)
    slab_dead, slab_live, slab_calc = {}, {}, {}
    for k in range(1, F + 1):
        roof = k == F
        items = [dict(item="Slab self weight", formula=f"25 kN/m³ × {t_slab:.3f} m", value=r2(25 * t_slab, 3))]
        if roof:
            items.append(dict(item="Roof finish + waterproofing", formula="IS 875-1 (screed, tiles, membrane)", value=C.ROOF_FINISH))
        else:
            items.append(dict(item="Floor finish", formula="IS 875-1 (tiles + bedding)", value=C.FLOOR_FINISH))
            items.append(dict(item="Partition allowance", formula="IS 875-2 cl. 3.1.2", value=C.PARTITION_ALLOWANCE))
        dl = sum(i["value"] for i in items)
        ll = C.LIVE_ROOF if roof else C.LIVE_FLOOR
        slab_dead[k], slab_live[k] = dl, ll
        slab_calc[k] = dict(level=k, name="Roof" if roof else f"Floor {k}", items=items, dead_kPa=r2(dl, 3),
                            live_kPa=ll, live_basis="IS 875-2 Table 1: " + ("accessible roof" if roof else "residential floors"),
                            factored_kPa=r2(1.5 * (dl + ll), 3), factored_formula=f"1.5 × ({dl:.2f} + {ll:.2f})")
    calc["slabs"] = list(slab_calc.values())
    panels = []
    for k in range(1, F + 1):
        wu = 1.5 * (slab_dead[k] + slab_live[k])
        for i in range(nu - 1):
            for j in range(nv - 1):
                a, b_ = us[i + 1] - us[i], vs[j + 1] - vs[j]
                lx, ly = min(a, b_), max(a, b_)
                r = ly / lx
                case = "interior" if (0 < i < nu - 2 and 0 < j < nv - 2) else "corner"
                d = t_slab * 1000 - COVER_SLAB - 5
                if r > 2.0:
                    kind, ax_pos, ax_neg, ay_pos = "one-way", 1 / 10, 1 / 10, 0.0
                else:
                    kind = "two-way"
                    tb = _T26[case]
                    ax_pos, ax_neg, ay_pos = _interp(_R, tb["sx_pos"], r), _interp(_R, tb["sx_neg"], r), tb["sy_pos"]
                Mpos, Mneg, Mly = (c * wu * lx * lx for c in (ax_pos, ax_neg, ay_pos))
                amin = 0.0012 * 1000 * t_slab * 1000
                ax = max(ast_required(Mpos * 1e6, 1000, d), amin)
                an = max(ast_required(Mneg * 1e6, 1000, d), amin)
                ay = max(ast_required(Mly * 1e6, 1000, d - 8), amin)
                dx, sx, _ = slab_spacing(ax, d)
                dn, sn, _ = slab_spacing(an, d)
                dy, sy, _ = slab_spacing(ay, d - 8)
                allow = 26 * deflection_mf(100 * ax / (1000 * d), 0.58 * fy)
                panels.append(dict(level=k, cell=f"{_label(i)}{j + 1}-{_label(i + 1)}{j + 2}", i=i, j=j, lx=r2(lx), ly=r2(ly),
                                   ratio=r2(r), type=kind, edge_case=case, wu_kPa=r2(wu),
                                   alpha=dict(short_pos=r2(ax_pos, 4), short_neg=r2(ax_neg, 4), long_pos=r2(ay_pos, 4)),
                                   Mu_short_kNm_per_m=r2(Mpos), Mu_support_kNm_per_m=r2(Mneg), Mu_long_kNm_per_m=r2(Mly),
                                   d_mm=int(d), short_bottom=f"{dx} mm @ {sx} c/c", long_bottom=f"{dy} mm @ {sy} c/c",
                                   top_at_supports=f"{dn} mm @ {sn} c/c",
                                   bars=dict(short=(dx, sx), long=(dy, sy), top=(dn, sn)),
                                   deflection=dict(l_over_d=r2(lx * 1000 / d, 1), allowed=r2(allow, 1), ok=lx * 1000 / d <= allow)))

    # ---- member sizes ------------------------------------------------------------------
    col_size = {(i, j): ([0.23, 0.30] if zone == "II" and F == 1 else [0.30, 0.30]) for i in range(nu) for j in range(nv)}
    beam_D = {}
    for axis, n_lines, segs in (("u", nv, us), ("v", nu, vs)):
        for li in range(n_lines):
            for si in range(len(segs) - 1):
                span = segs[si + 1] - segs[si]
                beam_D[(axis, li, si, 0)] = max(0.30, math.ceil(span / 15 / 0.025) * 0.025)
                for k in range(1, F + 1):
                    beam_D[(axis, li, si, k)] = max(0.38, math.ceil(span / 12 / 0.025) * 0.025)

    wall_h = H - 0.45
    wall_ext = C.BRICK_UNIT_WT * 0.23 * wall_h * 0.8
    parapet = C.BRICK_UNIT_WT * 0.115 * 1.0
    base_h = FOOTING_DEPTH - 0.4 + PLINTH
    levels_z = [0.0, base_h] + [base_h + H * k for k in range(1, F + 1)]

    def perimeter(axis, li):
        return li == 0 or li == (nv - 1 if axis == "u" else nu - 1)

    def beam_loads(key):
        """Itemised UDL on a beam (kN/m, positive down): list of components."""
        axis, li, si, k = key
        D = beam_D[key]
        comps = []
        if k > 0:
            if axis == "u":
                span = us[si + 1] - us[si]
                sides = [(vs[jj + 1] - vs[jj], f"{_label(si)}{jj + 1}-{_label(si + 1)}{jj + 2}") for jj in (li - 1, li) if 0 <= jj < nv - 1]
            else:
                span = vs[si + 1] - vs[si]
                sides = [(us[ii + 1] - us[ii], f"{_label(ii)}{si + 1}-{_label(ii + 1)}{si + 2}") for ii in (li - 1, li) if 0 <= ii < nu - 1]
            for other, cell in sides:
                lx, ly = min(span, other), max(span, other)
                if ly / lx > 2:
                    f = other / 2 if span >= other else 0.0
                    shape, formula = "one-way strip", f"w × {other:.2f}/2"
                elif span >= other:
                    f = lx / 6 * (3 - (lx / ly) ** 2)
                    shape, formula = "trapezoidal (long side)", f"w·lx/6·(3−(lx/ly)²), lx={lx:.2f}, ly={ly:.2f}"
                else:
                    f = lx / 3
                    shape, formula = "triangular (short side)", f"w·lx/3, lx={lx:.2f}"
                if f > 0:
                    comps.append(dict(source=f"Slab panel {cell} ({shape})", formula=formula + " (equivalent UDL)",
                                      dead=r2(slab_dead[k] * f, 3), live=r2(slab_live[k] * f, 3)))
            comps.append(dict(source="Beam self weight (below slab)", formula=f"25 × {BEAM_B} × ({D:.3f} − {t_slab:.3f})",
                              dead=r2(25 * BEAM_B * (D - t_slab), 3), live=0.0))
        else:
            comps.append(dict(source="Plinth beam self weight", formula=f"25 × {BEAM_B} × {D:.3f}", dead=r2(25 * BEAM_B * D, 3), live=0.0))
        if perimeter(axis, li):
            if k == F:
                comps.append(dict(source="Parapet 115 mm × 1.0 m", formula="20 kN/m³ × 0.115 × 1.0", dead=r2(parapet, 3), live=0.0))
            else:
                comps.append(dict(source="External wall 230 mm", formula=f"20 kN/m³ × 0.23 × {wall_h:.2f} m × 0.8 (openings)",
                                  dead=r2(wall_ext, 3), live=0.0))
        return comps

    # ---- seismic weight and forces (IS 1893) ---------------------------------------------
    Z = C.ZONE_FACTOR[zone]
    I_imp, R_red = 1.0, 5.0
    seis_w = {}
    for k in range(1, F + 1):
        roof = k == F
        parts = [dict(item="Slab + finishes", formula=f"{slab_dead[k]:.2f} kPa × {B:.2f} × {L:.2f}", value=slab_dead[k] * B * L)]
        if not roof:
            parts.append(dict(item="25 % of imposed load", formula=f"0.25 × {slab_live[k]} kPa × area (IS 1893 Table 10)",
                              value=0.25 * slab_live[k] * B * L))
        bl = sum((us[i + 1] - us[i]) for i in range(nu - 1)) * nv + sum((vs[j + 1] - vs[j]) for j in range(nv - 1)) * nu
        parts.append(dict(item="Beams", formula=f"{bl:.1f} m × 0.23 × (0.38 − t) × 25", value=bl * BEAM_B * (0.38 - t_slab) * 25))
        ch = H / 2 if roof else H
        parts.append(dict(item="Columns", formula=f"{nu * nv} × 0.3 × 0.3 × {ch:.2f} m × 25", value=nu * nv * 0.09 * ch * 25))
        per = 2 * (B + L)
        if roof:
            parts.append(dict(item="Walls (half storey) + parapet", formula=f"{per:.1f} m × ({wall_ext:.2f}/2 + {parapet:.2f})",
                              value=per * (wall_ext / 2 + parapet)))
        else:
            parts.append(dict(item="External walls (half above + half below)", formula=f"{per:.1f} m × {wall_ext:.2f}",
                              value=per * wall_ext))
        for p in parts:
            p["value"] = r2(p["value"], 1)
        seis_w[k] = dict(level=k, parts=parts, total=r2(sum(p["value"] for p in parts), 1))
    W = sum(s["total"] for s in seis_w.values())
    h_total = F * H
    eq = {}
    for direction, dim, other in (("u", B, L), ("v", L, B)):
        T = 0.09 * h_total / math.sqrt(dim)
        Sa = C.spectrum_sa_g(T, brief.soil)
        Ah_calc = Z / 2 * I_imp / R_red * Sa
        Ah_min = {"II": .007, "III": .011, "IV": .016, "V": .024}[zone]
        Ah = max(Ah_calc, Ah_min)
        VB = Ah * W
        whh = sum(seis_w[k]["total"] * (k * H) ** 2 for k in seis_w)
        Q = {k: VB * seis_w[k]["total"] * (k * H) ** 2 / whh for k in seis_w}
        eq[direction] = dict(
            T=r2(T, 3), T_formula=f"Ta = 0.09 h / √d = 0.09 × {h_total:.2f} / √{dim:.2f} = {T:.3f} s (IS 1893 cl. 7.6.2 c)",
            Sa_g=r2(Sa, 3), Sa_basis=f"IS 1893 Fig. 2, soil type {C.SOIL_SPECTRUM[brief.soil]}",
            Ah=r2(Ah, 4), Ah_formula=f"Ah = (Z/2)(I/R)(Sa/g) = ({Z}/2)({I_imp}/{R_red})({Sa:.2f}) = {Ah_calc:.4f}"
                                     + (f", raised to the minimum {Ah_min} (Table 7)" if Ah_min > Ah_calc else ""),
            VB_kN=r2(VB, 1), VB_formula=f"VB = Ah × W = {Ah:.4f} × {W:.0f} = {VB:.1f} kN",
            storey_forces_kN={k: r2(v, 1) for k, v in Q.items()}, eccentricity_m=r2(0.05 * other, 3),
            distribution="Qi = VB · Wi·hi² / Σ Wj·hj² (IS 1893 cl. 7.7.1)")

    combos = [("1.5(DL+LL)", dict(D=1.5, L=1.5))]
    for fd, fl, fe, tag in ((1.2, 1.2, 1.2, "1.2(DL+LL{e})"), (1.5, 0, 1.5, "1.5(DL{e})"), (0.9, 0, 1.5, "0.9DL{e}")):
        for main, oth in (("X", "Y"), ("Y", "X")):
            for s in (1, -1):
                for t in (1, -1):
                    for s2 in (1, -1):
                        pre = "1.5" if tag.startswith("0.9") else ""
                        name = tag.format(e=f"{'+' if s > 0 else '−'}{pre}EL{main.lower()}{'+' if s2 > 0 else '−'}0.3"
                                            f"{pre}EL{oth.lower()}, e{'+' if t > 0 else '−'}")
                        co = dict(D=fd, L=fl)
                        co["E" + main] = s * fe
                        co["T" + main] = s * t * fe
                        co["E" + oth] = s2 * 0.3 * fe
                        co["T" + oth] = s2 * t * 0.3 * fe
                        combos.append((name, co))

    for outer in range(5):
        # ---- 3D analysis, re-sized until stable -------------------------------------------------
        for it in range(8):
            nodes, members, meta, idx = _model(us, vs, levels_z, F, col_size, beam_D, E, G)
            udl_D, udl_L, loads_trail = {}, {}, {}
            for mi, m in enumerate(meta):
                if m[0] == "beam":
                    comps = beam_loads(m[1])
                    udl_D[mi] = -sum(c["dead"] for c in comps)
                    udl_L[mi] = -sum(c["live"] for c in comps)
                    loads_trail[m[1]] = comps
            col_sw = {}
            for mi, m in enumerate(meta):
                if m[0] == "col":
                    (i, j), k = m[1], m[2]
                    b, h = col_size[(i, j)]
                    top = idx[(k + 1, i, j)]
                    col_sw[top] = col_sw.get(top, 0) + b * h * (levels_z[k + 1] - levels_z[k]) * 25
            nodal_D = {nd: (0, 0, -w, 0, 0, 0) for nd, w in col_sw.items()}
            diaph = [dict(nodes=[idx[(1 + k, i, j)] for i in range(nu) for j in range(nv)], centre=(B / 2, L / 2))
                     for k in range(1, F + 1)]
            cases = {
                "D": dict(udl=udl_D, nodal=nodal_D), "L": dict(udl=udl_L),
                "EX": dict(master={k - 1: (eq["u"]["storey_forces_kN"][k], 0, 0) for k in range(1, F + 1)}),
                "EY": dict(master={k - 1: (0, eq["v"]["storey_forces_kN"][k], 0) for k in range(1, F + 1)}),
                "TX": dict(master={k - 1: (0, 0, eq["u"]["storey_forces_kN"][k] * eq["u"]["eccentricity_m"]) for k in range(1, F + 1)}),
                "TY": dict(master={k - 1: (0, 0, eq["v"]["storey_forces_kN"][k] * eq["v"]["eccentricity_m"]) for k in range(1, F + 1)}),
            }
            supports = [idx[(0, i, j)] for i in range(nu) for j in range(nv)]
            res, lengths = solve(nodes, members, supports, cases, diaph)
            names = list(cases)
            Fcase = np.stack([res[c]["member"] for c in names], axis=-1)            # (m, 12, cases)
            coef = np.array([[co.get(c, 0.0) for c in names] for _, co in combos])  # (combos, cases)
            Fcomb = np.einsum("mkc,nc->nmk", Fcase, coef)                            # (combos, m, 12)
            wcomb = {mi: np.array([co.get("D", 0) * -udl_D[mi] + co.get("L", 0) * -udl_L[mi] for _, co in combos]) for mi in udl_D}
            changed = _resize(meta, Fcomb, wcomb, lengths, beam_D, col_size, fck, fy)
            dr = _drift(res, idx, levels_z, nu, nv, F)
            bad = {r["direction"] for r in dr["rows"] if not r["ok"]}
            if bad and max(max(v) for v in col_size.values()) < 0.6:
                for cij, (cb, ch) in col_size.items():      # stiffen: deepen columns in the drifting direction
                    col_size[cij] = [round(cb + (0.05 if "Y" in bad else 0), 3), round(ch + (0.05 if "X" in bad else 0), 3)]
                changed = True
            if not changed:
                break

        beams = _design_beams(meta, Fcomb, wcomb, lengths, beam_D, col_size, fck, fy, F)
        columns, col_notes = _design_columns(meta, Fcomb, res, col_size, levels_z, us, vs, fck, fy, transform)
        footings, foot_notes = _design_footings(res, idx, col_size, us, vs, nu, nv, brief, transform)
        drift = _drift(res, idx, levels_z, nu, nv, F)
        scwb, scwb_notes = _strong_column(beams, columns, nu, nv, F)
        col_notes += scwb_notes
        bad = [r for r in scwb["rows"] if not r["ok"]]
        if not bad or zone == "II" or outer == 4:
            break
        for r in bad:                        # IS 13920 7.2.1: enlarge columns at failing joints and re-analyse
            cid = r["joint"].split()[0]
            i, j = ord(cid[0]) - 65, int(cid[1:]) - 1
            cb, ch = col_size[(i, j)]
            if r["direction"] == "X" and ch < 0.6:
                col_size[(i, j)] = [cb, round(ch + 0.05, 3)]
            elif r["direction"] == "Y" and cb < 0.6:
                col_size[(i, j)] = [round(cb + 0.05, 3), ch]
    stair = _design_stair(H)
    _assign_types(beams, columns, footings)

    calc["beams"] = [dict(id=b["id"], components=loads_trail[b["key"]], dead=r2(sum(c["dead"] for c in loads_trail[b["key"]]), 2),
                          live=r2(sum(c["live"] for c in loads_trail[b["key"]]), 2),
                          factored=r2(1.5 * sum(c["dead"] + c["live"] for c in loads_trail[b["key"]]), 2)) for b in beams]
    calc["seismic"] = dict(Z=Z, zone=zone, I=I_imp, R=R_red, weights=list(seis_w.values()), W=r2(W, 1), u=eq["u"], v=eq["v"])
    calc["takedown"] = [dict(column=c["id"], storeys=[dict(name=s["name"], P_dead=s["P_dead_kN"], P_live=s["P_live_kN"],
                                                            Pu_gravity=r2(1.5 * (s["P_dead_kN"] + s["P_live_kN"]), 1))
                                                       for s in c["storeys"]]) for c in columns]
    calc["combinations"] = [n for n, _ in combos]
    notes = col_notes + foot_notes
    if not drift["ok"]:
        notes.append(f"Storey drift {drift['max_ratio']:.4f} exceeds 0.004 - stiffen the frame (larger columns or more bays)")
    if drift["torsion_irregular"]:
        notes.append("Torsional irregularity (max/avg drift > 1.5) - review plan symmetry")
    notes += [
        "3D frame with rigid floor diaphragms and cracked stiffness; slabs and stair are modelled as loads only.",
        f"Safe bearing capacity assumed {C.SOIL_SBC[brief.soil]:.0f} kN/m² for '{brief.soil}' soil at {FOOTING_DEPTH} m depth - "
        "confirm with a soil investigation (IS 1892).",
        "Wind load not governing for low-rise RC frames of this size; verify for coastal/cyclone zones (IS 875 Part 3).",
    ]
    from .detailing import bbs
    schedule = bbs(dict(beams=beams, columns=columns, footings=footings, panels=panels, slab_t=t_slab, levels_z=levels_z,
                        stair=stair, floors=F, us=us, vs=vs))
    return dict(
        materials=dict(concrete=f"M{int(fck)}", steel=f"Fe{int(fy)}", Ec_MPa=round(C.EC), cover_mm=dict(
            slab=COVER_SLAB, beam=COVER_BEAM, column=COVER_COL, footing=COVER_FOOT),
            development_length=f"Ld = 0.87 fy φ / (4 τbd) = {0.87 * fy / (4 * TAU_BD):.1f} φ (τbd = {TAU_BD:.2f} MPa, IS 456 26.2.1)"),
        analysis=dict(method="3D space frame, rigid floor diaphragms, cracked sections (0.7 Ig columns, 0.35 Ig beams)",
                      nodes=len(nodes), members=len(members), load_cases=names, combinations=len(combos)),
        grid=dict(u=[dict(label=_label(i), pos=r2(p, 3)) for i, p in enumerate(us)],
                  v=[dict(label=_label(j, False), pos=r2(p, 3)) for j, p in enumerate(vs)],
                  spans_u=[r2(us[i + 1] - us[i], 3) for i in range(nu - 1)], spans_v=[r2(vs[j + 1] - vs[j], 3) for j in range(nv - 1)]),
        levels_m=[r2(z, 3) for z in levels_z],
        loads=dict(slab_thickness_mm=round(t_slab * 1000), dead_kPa={k: r2(v) for k, v in slab_dead.items()},
                   live_kPa=slab_live, external_wall_kN_per_m=r2(wall_ext), parapet_kN_per_m=r2(parapet)),
        seismic=dict(zone=zone, Z=Z, I=I_imp, R=R_red, soil=brief.soil, seismic_weight_kN=r2(W, 1),
                     storey_weight_kN={k: s["total"] for k, s in seis_w.items()}, u=eq["u"], v=eq["v"],
                     system="Special RC moment-resisting frame (SMRF) with IS 13920 ductile detailing"),
        drift=drift, strong_column=scwb, combinations=[n for n, _ in combos], calc=calc,
        slabs=dict(thickness_mm=round(t_slab * 1000), panels=panels, steel_kg=schedule["totals"].get("Slabs", 0)),
        beams=beams, columns=columns, footings=footings, stair=stair, bbs=schedule,
        steel_total_kg=round(schedule["total_kg"]), notes=notes,
    )


def _model(us, vs, levels_z, F, col_size, beam_D, E, G):
    nodes, members, meta, idx = [], [], [], {}
    for n in range(F + 2):
        for i, u in enumerate(us):
            for j, v in enumerate(vs):
                idx[(n, i, j)] = len(nodes)
                nodes.append((u, v, levels_z[n]))
    for i in range(len(us)):
        for j in range(len(vs)):
            b, h = col_size[(i, j)]
            for k in range(F + 1):
                members.append(dict(a=idx[(k, i, j)], b=idx[(k + 1, i, j)], E=E, G=G, A=b * h,
                                    Iy=0.7 * b * h ** 3 / 12, Iz=0.7 * h * b ** 3 / 12, J=torsion_constant(b, h)))
                meta.append(("col", (i, j), k))
    for k in range(F + 1):
        n = k + 1
        for axis, lines, segs in (("u", vs, us), ("v", us, vs)):
            for li in range(len(lines)):
                for si in range(len(segs) - 1):
                    D = beam_D[(axis, li, si, k)]
                    a = idx[(n, si, li)] if axis == "u" else idx[(n, li, si)]
                    b = idx[(n, si + 1, li)] if axis == "u" else idx[(n, li, si + 1)]
                    members.append(dict(a=a, b=b, E=E, G=G, A=BEAM_B * D, Iy=0.35 * BEAM_B * D ** 3 / 12,
                                        Iz=0.35 * D * BEAM_B ** 3 / 12, J=0.1 * torsion_constant(BEAM_B, D)))
                    meta.append(("beam", (axis, li, si, k), k))
    return nodes, members, meta, idx


def _beam_env(mi, Fcomb, wcomb, L):
    Ms, Vs = [], []
    for ci in range(Fcomb.shape[0]):
        xs, M, V = beam_moment(Fcomb[ci, mi], wcomb[mi][ci], L)
        Ms.append(M)
        Vs.append(V)
    return xs, np.array(Ms), np.array(Vs)


def _resize(meta, Fcomb, wcomb, lengths, beam_D, col_size, fck, fy):
    changed = False
    for mi, m in enumerate(meta):
        if m[0] == "beam":
            key = m[1]
            _, Ms, _ = _beam_env(mi, Fcomb, wcomb, lengths[mi])
            Mu = float(np.abs(Ms).max()) * 1e6
            D = beam_D[key]
            while Mu > mu_lim(BEAM_B * 1000, D * 1000 - 41) and D < 0.60:
                D = round(D + 0.05, 3)
            if D != beam_D[key]:
                beam_D[key], changed = D, True
    for mi, m in enumerate(meta):
        if m[0] == "col":
            cij = m[1]
            b, h = col_size[cij]
            Pu = float(Fcomb[:, mi, 0].max()) * 1000
            while Pu > 0.36 * fck * b * h * 1e6 and max(b, h) < 0.6:
                if b <= h:
                    b = round(b + 0.05, 3)
                else:
                    h = round(h + 0.05, 3)
            if [b, h] != col_size[cij]:
                col_size[cij], changed = [b, h], True
    return changed


def _cap(As, b, d, fck=C.FCK, fy=C.FY):
    xu = 0.87 * fy * As / (0.36 * fck * b)
    return 0.87 * fy * As * (d - 0.42 * xu) / 1e6


def _design_beams(meta, Fcomb, wcomb, lengths, beam_D, col_size, fck, fy, F):
    out = []
    pmin = 0.24 * math.sqrt(fck) / fy     # IS 13920 cl. 6.2.1
    for mi, m in enumerate(meta):
        if m[0] != "beam":
            continue
        key = m[1]
        axis, li, si, k = key
        D = beam_D[key]
        b = BEAM_B * 1000
        d = D * 1000 - COVER_BEAM - 8 - 8
        span = lengths[mi]
        xs, Ms, Vs = _beam_env(mi, Fcomb, wcomb, span)
        Mmax, Mmin = Ms.max(axis=0), Ms.min(axis=0)
        Vmax, Vmin = Vs.max(axis=0), Vs.min(axis=0)
        Tu = float(np.abs(Fcomb[:, mi, 3]).max())
        Mpos = max(float(Mmax.max()), 0.0)
        hog_a, hog_b = max(-float(Mmin[0]), 0.0), max(-float(Mmin[-1]), 0.0)
        tors = Tu * (1 + D * 1000 / b) / 1.7       # IS 456 41.4.2 equivalent moment
        amin = max(pmin, 0.85 / fy) * b * d
        note = ""

        def req(Mu):
            return max(ast_required((Mu + tors) * 1e6, b, d), amin)
        at_a, at_b, ab = req(hog_a), req(hog_b), req(Mpos)
        if any(math.isinf(x) for x in (at_a, at_b, ab)):
            note = "Doubly reinforced section required - increase depth"
            at_a, at_b, ab = (min(x, 0.025 * b * d) for x in (at_a, at_b, ab))
        need_ct = max(0.25 * max(at_a, at_b), amin)           # IS 13920 6.2.3
        n_ct, d_ct, a_ct = choose_bars(need_ct, 2, 2, (12, 16, 20, 25))
        extras = []
        for end, need in (("left", at_a), ("right", at_b)):
            extra = need - a_ct
            n_x, d_x, a_x = choose_bars(extra, 1, 4, (12, 16, 20)) if extra > 1e-6 else (0, 0, 0.0)
            extras.append(dict(end=end, n=n_x, dia=d_x, area=a_x))
        top_face = [a_ct + e["area"] for e in extras]
        ab = max(ab, 0.5 * max(top_face))                     # bottom >= half of top at the face
        nb, db, ab_p = choose_bars(ab, 2, 6, (12, 16, 20, 25))
        lext = max(0.33 * span, ld(max([e["dia"] for e in extras] + [12])) / 1000)
        grav_w = 1.2 * max(wcomb[mi][0] / 1.5, 0)            # 1.2 (DL + LL)
        cap_sag = _cap(ab_p, b, d)
        cap_hog = [_cap(t, b, d) for t in top_face]
        Vcap = grav_w * span / 2 + 1.4 * max(cap_hog[0] + cap_sag, cap_hog[1] + cap_sag) / span   # IS 13920 6.3.3
        Vu_an = float(max(np.abs(Vmax).max(), np.abs(Vmin).max()))
        Vu = max(Vu_an, Vcap) + 1.6 * Tu / (b / 1000)         # IS 456 41.3.1
        tv = Vu * 1000 / (b * d)
        tc = tau_c(100 * ab_p / (b * d), fck)
        if tv > tau_c_max(fck):
            note = (note + "; " if note else "") + "Shear stress exceeds limit - increase section"
        Vus = max(Vu * 1000 - tc * b * d, 0)
        Asv = 2 * bar_area(8)
        s_req = 0.87 * fy * Asv * d / Vus if Vus > 0 else 1e9
        s_min = 0.87 * fy * Asv / (0.4 * b)
        s_mid = int(min(s_req, s_min, 0.5 * d, 300) // 10 * 10)
        s_end = int(min(s_req, d / 4, 6 * min([db, d_ct] + [e["dia"] for e in extras if e["n"]]), 100) // 10 * 10)
        pt = 100 * ab_p / (b * d)
        fs = 0.58 * fy * min(1, ab / ab_p)
        allow = 26 * deflection_mf(pt, fs)
        if axis == "u":
            c1, c2 = f"{_label(si)}{li + 1}", f"{_label(si + 1)}{li + 1}"
            colw = (col_size[(si, li)][1], col_size[(si + 1, li)][1])
        else:
            c1, c2 = f"{_label(li)}{si + 1}", f"{_label(li)}{si + 2}"
            colw = (col_size[(li, si)][0], col_size[(li, si + 1)][0])
        tag = ("PB" if k == 0 else f"B{k}") + f"-{c1}-{c2}"
        top_txt = f"{n_ct}-{d_ct}φ cont." + "".join(f" + {e['n']}-{e['dia']}φ extra {e['end']}" for e in extras if e["n"])
        out.append(dict(
            id=tag, key=key, level=k, kind="plinth beam" if k == 0 else ("roof beam" if k == F else "floor beam"),
            axis=axis, line=li, segment=si, span_m=r2(span, 3), b_mm=int(b), D_mm=int(round(D * 1000)), d_mm=int(d),
            Mu_sag_kNm=r2(Mpos, 1), Mu_hog_kNm=r2(max(hog_a, hog_b), 1), Mu_hog_ends_kNm=[r2(hog_a, 1), r2(hog_b, 1)],
            Tu_kNm=r2(Tu, 2), Vu_kN=r2(Vu, 1), Vu_analysis_kN=r2(Vu_an, 1), Vu_capacity_kN=r2(Vcap, 1),
            tau_v=r2(tv, 3), tau_c=r2(tc, 3), bottom=f"{nb}-{db}φ", top=top_txt,
            capacity_kNm=dict(hog_left=r2(cap_hog[0], 1), hog_right=r2(cap_hog[1], 1), sag=r2(cap_sag, 1)),
            bars=dict(bottom=(nb, db), top_cont=(n_ct, d_ct), extra=[(e["n"], e["dia"]) for e in extras],
                      extra_length_m=r2(lext, 2), stirrup=(8, s_end, s_mid)),
            steel_req_mm2=dict(top_left=r2(at_a, 0), top_right=r2(at_b, 0), bottom=r2(ab, 0), min=r2(amin, 0)),
            steel_prov_mm2=dict(top_left=r2(top_face[0], 0), top_right=r2(top_face[1], 0), bottom=r2(ab_p, 0)),
            stirrups=f"2L-8φ @ {s_end} c/c for {2 * d / 1000:.2f} m from each support, @ {s_mid} c/c elsewhere",
            Ld_mm=ld(max(db, d_ct)), column_widths_m=[r2(c, 3) for c in colw],
            deflection=dict(l_over_d=r2(span * 1000 / d, 1), allowed=r2(allow, 1), ok=span * 1000 / d <= allow),
            deflection_ok=span * 1000 / d <= allow, note=note,
            diagram=dict(x=[r2(x, 3) for x in xs], M_max=[r2(v) for v in Mmax], M_min=[r2(v) for v in Mmin],
                         V_max=[r2(v) for v in Vmax], V_min=[r2(v) for v in Vmin]),
            concrete_m3=r2(BEAM_B * D * span, 3)))
    out.sort(key=lambda b: (b["level"], b["axis"], b["line"], b["segment"]))
    return out


_MU_CACHE: dict = {}


def _check(b, h, n, dia, Pu, Mx, My, fck, fy):
    key = (round(b, 3), round(h, 3), n, dia, round(Pu, 0), round(Mx, 1), round(My, 1))
    if key not in _MU_CACHE:
        if len(_MU_CACHE) > 20000:
            _MU_CACHE.clear()
        _MU_CACHE[key] = biaxial_ok(b * 1000, h * 1000, n, dia, Pu * 1000, Mx * 1e6, My * 1e6, fck, fy, COVER_COL)[0]
    return _MU_CACHE[key]


def _col_demands(mi, Fcomb, b, h, Lc, lex):
    """Critical (Pu, Mux, Muy) triples for a column segment incl. minimum eccentricity and slenderness."""
    P = np.concatenate([Fcomb[:, mi, 0], -Fcomb[:, mi, 6]])
    Mx = np.concatenate([np.abs(Fcomb[:, mi, 4]), np.abs(Fcomb[:, mi, 10])])
    My = np.concatenate([np.abs(Fcomb[:, mi, 5]), np.abs(Fcomb[:, mi, 11])])
    picks = {int(np.argmax(P)), int(np.argmax(Mx)), int(np.argmax(My)), int(np.argmax(Mx + My)), int(np.argmin(P)),
             int(np.argmax(Mx / h + My / b)), int(np.argmax(P + 20 * (Mx + My)))}
    out = []
    for p in picks:
        Pu = max(float(P[p]), 0.0)
        mx = max(float(Mx[p]), Pu * max(Lc / 500 + h / 30, 0.02))
        my = max(float(My[p]), Pu * max(Lc / 500 + b / 30, 0.02))
        if lex / h > 12:
            mx += Pu * h / 2 * (lex / h) ** 2 / 1000
        if lex / b > 12:
            my += Pu * b / 2 * (lex / b) ** 2 / 1000
        out.append((Pu, mx, my))
    return out


def _design_columns(meta, Fcomb, res, col_size, levels_z, us, vs, fck, fy, transform):
    out, notes = [], []
    segs = {}
    for mi, m in enumerate(meta):
        if m[0] == "col":
            segs.setdefault(m[1], []).append((m[2], mi))
    options = [(4, 12), (4, 16), (8, 12), (4, 20), (8, 16), (4, 25), (8, 20), (12, 16), (12, 20), (8, 25), (12, 25)]
    for cij, lst in sorted(segs.items()):
        i, j = cij
        b, h = col_size[cij]
        storeys, steel_kg, conc = [], 0.0, 0.0
        for k, mi in sorted(lst):
            Lc = levels_z[k + 1] - levels_z[k]
            lex = (1.2 if k > 0 else 1.0) * Lc
            dem = _col_demands(mi, Fcomb, b, h, Lc, lex)
            best = None
            for n, dia in options:
                p = n * bar_area(dia) / (b * h * 1e6)
                if p < 0.008 or p > 0.04:
                    continue
                ratio = max(_check(b, h, n, dia, *t, fck, fy) for t in dem)
                if ratio <= 1.0:
                    best = (n, dia, ratio)
                    break
            if best is None:
                notes.append(f"Column {_label(i)}{j + 1} storey {k}: needs a larger section than {int(b * 1000)}x{int(h * 1000)} mm")
                best = (12, 25, 9.99)
            n, dia, ratio = best
            Asc = n * bar_area(dia)
            tie = 8 if dia <= 20 else 10
            s_tie = int(min(b * 1000, h * 1000, 16 * dia, 300) // 10 * 10)
            s_conf = int(min(min(b, h) * 1000 / 4, 6 * dia, 100) // 10 * 10)
            l0 = int(max(max(b, h) * 1000, Lc * 1000 / 6, 450))
            Pd, Pl = float(res["D"]["member"][mi][0]), float(res["L"]["member"][mi][0])
            storeys.append(dict(storey=k, name="Footing to plinth" if k == 0 else f"Storey {k}", length_m=r2(Lc),
                                P_dead_kN=r2(Pd, 1), P_live_kN=r2(Pl, 1), Pu_kN=r2(max(t[0] for t in dem), 1),
                                Mux_kNm=r2(max(t[1] for t in dem), 1), Muy_kNm=r2(max(t[2] for t in dem), 1),
                                slenderness=r2(max(lex / h, lex / b), 1), bars=f"{n}-{dia}φ", n=n, dia=dia,
                                steel_percent=r2(100 * Asc / (b * h * 1e6)), interaction_ratio=r2(ratio),
                                ties=f"{tie}φ @ {s_tie} c/c; @ {s_conf} c/c over {l0} mm at each end (IS 13920)",
                                tie=(tie, s_tie, s_conf, l0), lap_mm=ld(dia)))
            steel_kg += Asc / 1e6 * (Lc + ld(dia) / 1000) * 7850
            conc += b * h * Lc
        x, y = transform(us[i], vs[j])
        out.append(dict(id=f"{_label(i)}{j + 1}", i=i, j=j, x=r2(x, 3), y=r2(y, 3), u=r2(us[i], 3), v=r2(vs[j], 3),
                        b_mm=int(round(b * 1000)), h_mm=int(round(h * 1000)), storeys=storeys,
                        steel_kg=r2(steel_kg, 1), concrete_m3=r2(conc, 3)))
    return out, notes


def _design_footings(res, idx, col_size, us, vs, nu, nv, brief, transform):
    sbc = C.SOIL_SBC[brief.soil]
    fck = C.FCK
    out, notes = [], []
    for i in range(nu):
        for j in range(nv):
            nd = idx[(0, i, j)]
            r = {c: res[c]["reactions"][nd] for c in ("D", "L", "EX", "EY", "TX", "TY")}
            P = r["D"][2] + r["L"][2]
            a = max(col_size[(i, j)]) * 1000
            seismic = []
            for main, oth in (("X", "Y"), ("Y", "X")):
                for s in (1, -1):
                    for t in (1, -1):
                        e = s * (r["E" + main] + t * r["T" + main]) + 0.3 * (r["E" + oth] + t * r["T" + oth])
                        seismic.append((P + e[2], abs(r["D"][3] + r["L"][3] + e[3]), abs(r["D"][4] + r["L"][4] + e[4])))
            side = max(1.2, math.ceil(math.sqrt(1.1 * P / sbc) / 0.1) * 0.1)
            while True:
                q_g = 1.1 * P / side ** 2
                q_e = max((1.1 * Pe / side ** 2 + 6 * (Mx + My) / side ** 3) for Pe, Mx, My in seismic)
                q_e_min = min((Pe / side ** 2 - 6 * (Mx + My) / side ** 3) for Pe, Mx, My in seismic)
                if q_g <= sbc and q_e <= 1.25 * sbc and q_e_min >= -1e-6:
                    break
                side = round(side + 0.1, 2)
                if side > 4.0:
                    notes.append(f"Footing at {_label(i)}{j + 1} needs more than 4 m - use a combined/raft footing")
                    break
            qu = max(1.5 * P, 1.2 * max(Pe for Pe, _, _ in seismic)) / side ** 2 / 1000   # N/mm2
            S = side * 1000
            d = 250.0
            while True:
                Vu1 = qu * S * max(0, (S - a) / 2 - d)
                Vp = qu * (S * S - (a + d) ** 2)
                if Vu1 <= tau_c(0.25, fck) * S * d and Vp <= 0.25 * math.sqrt(fck) * 4 * (a + d) * d:
                    break
                d += 25
            Mu = qu * S * ((S - a) / 2) ** 2 / 2
            D = max(300, math.ceil((d + COVER_FOOT + 12) / 50) * 50)
            d = D - COVER_FOOT - 12
            Ast = max(ast_required(Mu, S, d), 0.0012 * S * D)
            dia, sp, _ = slab_spacing(Ast / side, d, dia_opts=(10, 12, 16))
            x, y = transform(us[i], vs[j])
            out.append(dict(id=f"F-{_label(i)}{j + 1}", column=f"{_label(i)}{j + 1}", i=i, j=j, x=r2(x, 3), y=r2(y, 3),
                            u=r2(us[i], 3), v=r2(vs[j], 3), service_load_kN=r2(P, 1),
                            seismic_load_kN=r2(max(Pe for Pe, _, _ in seismic), 1), size_m=r2(side), depth_mm=int(D),
                            d_mm=int(d), Mu_kNm=r2(Mu / 1e6, 1), bars=f"{dia}φ @ {sp} c/c both ways (bottom)", bar=(dia, sp),
                            founding_depth_m=FOOTING_DEPTH, bearing_pressure_kPa=r2(1.1 * P / side ** 2, 1),
                            seismic_pressure_kPa=r2(q_e, 1), sbc_kPa=sbc, column_mm=[int(round(c * 1000)) for c in col_size[(i, j)]],
                            concrete_m3=r2(side * side * D / 1000, 3)))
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


def _drift(res, idx, levels_z, nu, nv, F):
    rows, worst, irregular = [], 0.0, False
    for direction, comp in (("X", 0), ("Y", 1)):
        for k in range(1, F + 1):
            h = levels_z[k + 1] - levels_z[k]
            drifts = []
            for t in (1, -1):
                U = res["E" + direction]["disp"] + t * res["T" + direction]["disp"]
                d = [abs(U[idx[(k + 1, i, j)], comp] - U[idx[(k, i, j)], comp]) for i in range(nu) for j in range(nv)]
                drifts.append((max(d), sum(d) / len(d)))
            mx = max(d[0] for d in drifts)
            avg = max(d[1] for d in drifts)
            ratio = mx / h
            worst = max(worst, ratio)
            irr = avg > 1e-9 and mx / avg > 1.5
            irregular |= irr
            rows.append(dict(direction=direction, storey=k, drift_mm=r2(mx * 1000, 2), height_m=r2(h), ratio=round(ratio, 5),
                             limit=0.004, ok=ratio <= 0.004, max_over_avg=r2(mx / avg if avg > 1e-9 else 1, 2)))
    return dict(rows=rows, max_ratio=round(worst, 5), ok=worst <= 0.004, torsion_irregular=irregular,
                basis="IS 1893 cl. 7.11.1: storey drift under design lateral force (load factor 1.0) ≤ 0.004 h")


def _design_stair(H):
    n = math.ceil(H / 0.175)
    if n % 2:
        n += 1
    riser = H / n
    tread = 0.25
    going = (n // 2 - 1) * tread
    span = going + 1.0
    waist = max(0.15, math.ceil(span * 1000 / 20 / 10) * 10 / 1000)
    slope = math.hypot(riser, tread) / tread
    w = 1.5 * (C.CONCRETE_UNIT_WT * waist * slope + C.CONCRETE_UNIT_WT * riser / 2 + C.FLOOR_FINISH + C.LIVE_STAIR)
    Mu = w * span * span / 8
    d = waist * 1000 - 20 - 6
    Ast = max(ast_required(Mu * 1e6, 1000, d), 0.0012 * 1000 * waist * 1000)
    dia, sp, _ = slab_spacing(Ast, d, dia_opts=(10, 12))
    return dict(type="Dog-legged RCC stair", risers_per_floor=n, riser_mm=round(riser * 1000), tread_mm=int(tread * 1000),
                flight_width_mm=900, waist_mm=int(waist * 1000), main_bars=f"{dia}φ @ {sp} c/c", main=(dia, sp),
                distribution="8φ @ 200 c/c", headroom_m=2.2, going_m=r2(going), span_m=r2(span), wu_kN_per_m=r2(w),
                Mu_kNm=r2(Mu), nbc_ok=riser <= 0.19 and tread >= 0.25)


def _assign_types(beams, columns, footings):
    def mark(items, keyf, prefix):
        types = {}
        for it in items:
            k = keyf(it)
            if k not in types:
                types[k] = f"{prefix}{len(types) + 1}"
            it["type"] = types[k]
    mark(beams, lambda b: (b["kind"], b["b_mm"], b["D_mm"], b["bottom"],
                           tuple(sorted([tuple(b["bars"]["top_cont"])] + [tuple(e) for e in b["bars"]["extra"]])),
                           tuple(b["bars"]["stirrup"])), "BT")
    mark(columns, lambda c: (c["b_mm"], c["h_mm"], tuple(s["bars"] for s in c["storeys"])), "C")
    mark(footings, lambda f: (f["size_m"], f["depth_mm"], f["bars"]), "F")


def _strong_column(beams, columns, nu, nv, F):
    """IS 13920:2016 cl. 7.2.1: sum of column moment capacities >= 1.4 x sum of beam capacities at each joint."""
    from .rcc import column_bars, uniaxial_mu
    bk = {b["key"]: b for b in beams}
    cols = {(c["i"], c["j"]): c for c in columns}
    rows, notes, worst = [], [], 99.0
    for (i, j), c in cols.items():
        for k in range(1, F):            # roof joints are exempt
            for axis, depth_mm, width_mm in (("u", c["h_mm"], c["b_mm"]), ("v", c["b_mm"], c["h_mm"])):
                if axis == "u":
                    left, right = bk.get(("u", j, i - 1, k)), bk.get(("u", j, i, k))
                else:
                    left, right = bk.get(("v", i, j - 1, k)), bk.get(("v", i, j, k))
                mb = 0.0
                for a_, b_ in ((left, right), (right, left)):
                    m = (a_["capacity_kNm"]["hog_right"] if a_ else 0) + (b_["capacity_kNm"]["sag"] if b_ else 0)
                    mb = max(mb, m)
                if mb <= 0:
                    continue
                mc = 0.0
                for st in c["storeys"]:
                    if st["storey"] in (k, k + 1):
                        pts, a = column_bars(width_mm, depth_mm, st["n"], st["dia"], 40)
                        bars = [(y, a) for (x, y) in pts]
                        P = 1.2 * (st["P_dead_kN"] + st["P_live_kN"]) * 1000
                        mc += uniaxial_mu(width_mm, depth_mm, bars, P) / 1e6
                ratio = mc / mb
                worst = min(worst, ratio)
                rows.append(dict(joint=f"{c['id']} L{k}", direction="X" if axis == "u" else "Y", sum_Mc=r2(mc, 1),
                                 sum_Mb=r2(mb, 1), ratio=r2(ratio, 2), ok=ratio >= 1.4))
    bad = [r for r in rows if not r["ok"]]
    if bad:
        notes.append(f"Strong column-weak beam (IS 13920 7.2.1, advisory in zone II) not met at {len(bad)} joint(s), worst ratio "
                     f"{min(r['ratio'] for r in bad):.2f} < 1.4 - enlarge those columns or add column steel")
    return dict(rows=rows, min_ratio=r2(worst if rows else 0, 2), ok=not bad, basis="ΣMc ≥ 1.4 ΣMb (IS 13920:2016 cl. 7.2.1)"), notes
