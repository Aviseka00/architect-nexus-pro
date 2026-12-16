"""Reinforcement detailing drawings and bar bending schedule (IS 2502 practice, IS 13920 detailing)."""
from __future__ import annotations

import math

from .drawing import Sheet
from .rcc import column_bars


def unit_wt(dia):
    """kg per metre of a bar (d²/162)."""
    return dia * dia / 162.0


def _ld(dia):
    from .structure import ld
    return ld(dia) / 1000


def _row(rows, group, member, mark, desc, dia, nos, cut, shape):
    if nos <= 0 or cut <= 0:
        return
    total = nos * cut
    rows.append(dict(group=group, member=member, mark=mark, description=desc, dia=dia, nos=int(nos),
                     cut_length_m=round(cut, 3), total_length_m=round(total, 2), weight_kg=round(total * unit_wt(dia), 2),
                     shape=shape))


def _stirrup_cut(b, D, cover, dia):
    """Closed stirrup with 135° hooks: 2(A + B) + 24 φ (A, B inner dimensions), metres."""
    A, B = (b - 2 * cover) / 1000, (D - 2 * cover) / 1000
    return 2 * (A + B) + 24 * dia / 1000


def bbs(s):
    rows = []
    for b in s["beams"]:
        span = b["span_m"]
        nb, db = b["bars"]["bottom"]
        nt, dt = b["bars"]["top_cont"]
        _, s_end, s_mid = b["bars"]["stirrup"]
        d = b["d_mm"] / 1000
        grp = "Beams"
        _row(rows, grp, b["id"], "a", "Bottom bars, continuous (incl. lap/anchorage Ld)", db, nb, span + _ld(db), "straight")
        _row(rows, grp, b["id"], "b", "Top bars, continuous (incl. lap/anchorage Ld)", dt, nt, span + _ld(dt), "straight")
        for k, (n, dia) in enumerate(b["bars"]["extra"]):
            cw = b["column_widths_m"][k]
            _row(rows, grp, b["id"], "c" if k == 0 else "d", f"Extra top bars at {'left' if k == 0 else 'right'} support",
                 dia, n, b["bars"]["extra_length_m"] + cw / 2 + 12 * dia / 1000, "straight with 90° bend at end support")
        n_end = 2 * math.ceil(2 * d / (s_end / 1000))
        n_mid = max(0, math.ceil(max(span - 4 * d, 0) / (s_mid / 1000)))
        _row(rows, grp, b["id"], "e", f"Stirrups 2L @ {s_end}/{s_mid} c/c", 8, n_end + n_mid + 1,
             _stirrup_cut(b["b_mm"], b["D_mm"], 25, 8), "closed stirrup, 135° hooks")
    for c in s["columns"]:
        grp = "Columns"
        for st in c["storeys"]:
            n, dia = st["n"], st["dia"]
            Lc = st["length_m"]
            extra = 0.3 + 0.5 if st["storey"] == 0 else 0.0           # L-bend into footing
            lap = 0.0 if st["storey"] == len(c["storeys"]) - 1 else st["lap_mm"] / 1000
            _row(rows, grp, c["id"], f"{st['storey']}a", f"{st['name']}: main bars", dia, n, Lc + lap + extra,
                 "L-bend into footing" if st["storey"] == 0 else "straight, lap in middle half of storey")
            tie, s_t, s_c, l0 = st["tie"]
            count = 2 * math.ceil(l0 / s_c) + max(0, math.ceil((Lc * 1000 - 2 * l0) / s_t)) + 1
            _row(rows, grp, c["id"], f"{st['storey']}b", f"{st['name']}: ties @ {s_c}/{s_t} c/c", tie, count,
                 _stirrup_cut(c["b_mm"], c["h_mm"], 40, tie), "closed tie, 135° hooks")
            if n >= 8:
                _row(rows, grp, c["id"], f"{st['storey']}c", f"{st['name']}: cross ties", tie, count,
                     (max(c["b_mm"], c["h_mm"]) - 80) / 1000 + 20 * tie / 1000, "cross tie, 135°/90° hooks")
    for f in s["footings"]:
        dia, sp = f["bar"]
        S = f["size_m"]
        n = math.floor((S * 1000 - 100) / sp) + 1
        _row(rows, "Footings", f["id"], "a", f"Bottom mesh, direction 1 @ {sp}", dia, n, S - 0.1 + 0.2, "straight with 100 mm up-bends")
        _row(rows, "Footings", f["id"], "b", f"Bottom mesh, direction 2 @ {sp}", dia, n, S - 0.1 + 0.2, "straight with 100 mm up-bends")
    t = s["slab_t"]
    for p in s["panels"]:
        lx, ly = p["lx"], p["ly"]
        tag = f"S{p['level']}-{p['cell']}"
        (ds, ss), (dl, sl), (dn, sn) = p["bars"]["short"], p["bars"]["long"], p["bars"]["top"]
        _row(rows, "Slabs", tag, "a", f"Bottom, short span @ {ss}", ds, math.floor(ly * 1000 / ss) + 1, lx + 0.2, "straight")
        _row(rows, "Slabs", tag, "b", f"Bottom, long span @ {sl}", dl, math.floor(lx * 1000 / sl) + 1, ly + 0.2, "straight")
        edges = 2 * (math.floor(ly * 1000 / sn) + 1) + 2 * (math.floor(lx * 1000 / sn) + 1)
        _row(rows, "Slabs", tag, "c", f"Top at supports @ {sn} (0.3 lx into panel)", dn, edges, 0.3 * lx + t, "straight with 90° bends")
    if s["floors"] > 1:
        st = s["stair"]
        dia, sp = st["main"]
        flights = 2 * (s["floors"] - 1)
        slope = math.hypot(st["going_m"], st["riser_mm"] / 1000 * st["risers_per_floor"] / 2)
        n = math.floor(900 / sp) + 1
        _row(rows, "Stair", "Stair", "a", f"Waist main bars @ {sp}", dia, n * flights, slope + 1.0 + 0.6, "cranked")
        _row(rows, "Stair", "Stair", "b", "Distribution bars @ 200", 8, math.ceil((slope + 1.0) / 0.2) * flights, 0.85, "straight")
    totals, by_dia = {}, {}
    for r in rows:
        totals[r["group"]] = totals.get(r["group"], 0) + r["weight_kg"]
        by_dia[r["dia"]] = by_dia.get(r["dia"], 0) + r["weight_kg"]
    total = sum(totals.values())
    return dict(rows=rows, totals={k: round(v, 1) for k, v in totals.items()},
                by_dia={f"{k} mm": round(v, 1) for k, v in sorted(by_dia.items())},
                total_kg=round(total * 1.03, 1), net_kg=round(total, 1),
                note="Cut lengths follow IS 2502 practice; stirrups 2(A+B)+24φ with 135° hooks; 3 % wastage added to the total.")


# --- detail drawings ---------------------------------------------------------------------
def _bar_dot(sh, x, y, dia, layer="COLUMN"):
    sh.circle((x, y), max(dia / 2000, 0.006), layer, fill="#111827")


def beam_detail(b, slab_t_mm):
    """Longitudinal elevation (vertical scale x2.5) and two cross-sections (x2.5)."""
    V = 2.5
    span = b["span_m"]
    D, W = b["D_mm"] / 1000 * V, b["b_mm"] / 1000 * V
    cw1, cw2 = b["column_widths_m"]
    t = slab_t_mm / 1000 * V
    nb, db = b["bars"]["bottom"]
    nt, dt = b["bars"]["top_cont"]
    _, s_end, s_mid = b["bars"]["stirrup"]
    d = b["d_mm"] / 1000
    c = 0.025 * V
    sh = Sheet(f"BEAM {b['id']} · type {b.get('type', '')}",
               f"{b['b_mm']} × {b['D_mm']} mm · span {span:.2f} m c/c · M25 / Fe500 · cover 25 mm · Ld = {b['Ld_mm']} mm · "
               f"vertical scale exaggerated 2.5×")
    for x0, cw in ((0, cw1), (span, cw2)):
        sh.poly([(x0 - cw / 2, -0.5), (x0 + cw / 2, -0.5), (x0 + cw / 2, D + 0.4), (x0 - cw / 2, D + 0.4)], "STAIR", fill="#e5e7eb")
    sh.poly([(cw1 / 2, 0), (span - cw2 / 2, 0), (span - cw2 / 2, D), (cw1 / 2, D)], "ELEV", fill="#ffffff")
    sh.line((-0.5, D), (span + 0.5, D), "ELEV")
    sh.line((-0.5, D - t), (span + 0.5, D - t), "DIM", dash=(0.05, 0.03))
    yb, yt = c + 0.03, D - c - 0.03
    sh.line((-cw1 / 2 + 0.05, yb), (span + cw2 / 2 - 0.05, yb), "BEAM")
    sh.line((-cw1 / 2 + 0.05, yt), (span + cw2 / 2 - 0.05, yt), "BEAM")
    for x in (-cw1 / 2 + 0.05, span + cw2 / 2 - 0.05):
        sh.line((x, yb), (x, yb + 0.3), "BEAM")
        sh.line((x, yt), (x, yt - 0.3), "BEAM")
    lext = b["bars"]["extra_length_m"]
    ye = yt - 0.07
    (n1, d1), (n2, d2) = b["bars"]["extra"]
    _, s_end, s_mid = b["bars"]["stirrup"]
    xs, x = [], cw1 / 2 + 0.05
    end_zone = 2 * d
    while x < span - cw2 / 2 - 0.02:
        xs.append(x)
        in_end = (x - cw1 / 2) < end_zone or (span - cw2 / 2 - x) < end_zone
        x += (s_end if in_end else s_mid) / 1000
    for x in xs:
        sh.line((x, c), (x, D - c), "DOOR")
    if n1:
        sh.line((-cw1 / 2 + 0.05, ye), (cw1 / 2 + lext, ye), "GRID")
        sh.text((cw1 / 2 + lext / 2, D + 0.55), f"{n1}-{d1}φ extra top, {lext:.2f} m from face", "GRID", 0.075, bold=True)
        sh.line((cw1 / 2 + lext / 2, D + 0.48), (cw1 / 2 + lext / 2, ye), "GRID")
    if n2:
        sh.line((span - cw2 / 2 - lext, ye), (span + cw2 / 2 - 0.05, ye), "GRID")
        sh.text((span - cw2 / 2 - lext / 2, D + 0.55), f"{n2}-{d2}φ extra top, {lext:.2f} m from face", "GRID", 0.075, bold=True)
        sh.line((span - cw2 / 2 - lext / 2, D + 0.48), (span - cw2 / 2 - lext / 2, ye), "GRID")
    sh.text((span / 2, D + 0.3), f"{nt}-{dt}φ continuous top", "BEAM", 0.08, bold=True)
    sh.line((span / 2, D + 0.24), (span / 2, yt), "BEAM")
    sh.text((span / 2, -0.75), f"{nb}-{db}φ continuous bottom", "BEAM", 0.08, bold=True)
    sh.line((span / 2, -0.68), (span / 2, yb), "BEAM")
    y_dim = -0.3
    a_, b2 = cw1 / 2, cw1 / 2 + end_zone
    for (x1, x2, label) in ((a_, b2, f"2d = {end_zone * 1000:.0f} mm @ {s_end}"), (b2, span - cw2 / 2 - end_zone, f"stirrups @ {s_mid} c/c"),
                            (span - cw2 / 2 - end_zone, span - cw2 / 2, f"2d @ {s_end}")):
        if x2 - x1 > 0.05:
            sh.line((x1, y_dim), (x2, y_dim), "DIM")
            sh.line((x1, y_dim - 0.05), (x1, y_dim + 0.05), "DIM")
            sh.line((x2, y_dim - 0.05), (x2, y_dim + 0.05), "DIM")
            sh.text(((x1 + x2) / 2, y_dim - 0.12), label, "DIM", 0.065)
    sh.line((0, -1.0), (span, -1.0), "DIM")
    sh.text((span / 2, -1.1), f"{span:.3f} m c/c of columns {b['id'].split('-', 1)[1]}", "DIM", 0.07)
    sh.text((span / 2, -1.3), "2L-8φ closed stirrups, 135° hooks with 10φ (≥ 75 mm) extensions; no laps within 2d of joints "
                              "or at mid-depth of hinges (IS 13920)", "DIM", 0.06)
    ox = span + 0.8
    for k, (title, top_extra) in enumerate((("SECTION A-A at support", True), ("SECTION B-B at mid-span", False))):
        x0 = ox + k * (W + 0.7)
        sh.poly([(x0, 0), (x0 + W, 0), (x0 + W, D), (x0, D)], "ELEV", fill="#ffffff")
        sh.poly([(x0 + c, c), (x0 + W - c, c), (x0 + W - c, D - c), (x0 + c, D - c)], "DOOR")
        for i in range(nb):
            _bar_dot(sh, x0 + c + 0.05 + (W - 2 * c - 0.1) * (i / max(nb - 1, 1)), yb, db * V)
        for i in range(nt):
            _bar_dot(sh, x0 + c + 0.05 + (W - 2 * c - 0.1) * (i / max(nt - 1, 1)), yt, dt * V)
        if top_extra:
            extra = max(n1, n2)
            for i in range(extra):
                _bar_dot(sh, x0 + W / 2 + (i - (extra - 1) / 2) * 0.09, ye, max(d1, d2) * V)
        sh.text((x0 + W / 2, D + 0.2), title, "TEXT", 0.07, bold=True)
        sh.text((x0 + W / 2, -0.15), f"{b['b_mm']} × {b['D_mm']}", "DIM", 0.065)
    sh.text((ox, -0.55), f"Mu+ {b['Mu_sag_kNm']} kNm · Mu− {max(b['Mu_hog_ends_kNm'])} kNm · Vu {b['Vu_kN']} kN", "TEXT", 0.07,
            anchor="start")
    sh.text((ox, -0.75), f"Steel req./prov. (mm²): top {b['steel_req_mm2']['top_left']:.0f}/{b['steel_prov_mm2']['top_left']:.0f}, "
                         f"bottom {b['steel_req_mm2']['bottom']:.0f}/{b['steel_prov_mm2']['bottom']:.0f}", "TEXT", 0.065, anchor="start")
    return sh


def column_detail(c):
    b, h = c["b_mm"] / 1000, c["h_mm"] / 1000
    st0 = max(c["storeys"], key=lambda s: s["n"] * s["dia"] ** 2)
    sh = Sheet(f"COLUMN {c['id']} · type {c.get('type', '')}", f"{c['b_mm']} × {c['h_mm']} mm · cover 40 mm · M25 / Fe500")
    # section (scaled 3x for legibility)
    k = 3.0
    pts, _ = column_bars(c["h_mm"], c["b_mm"], st0["n"], st0["dia"], 40)
    sh.poly([(0, 0), (h * k, 0), (h * k, b * k), (0, b * k)], "ELEV", fill="#ffffff")
    cv = 0.04 * k
    sh.poly([(cv, cv), (h * k - cv, cv), (h * k - cv, b * k - cv), (cv, b * k - cv)], "DOOR")
    if st0["n"] >= 8:
        sh.line((h * k / 2, cv), (h * k / 2, b * k - cv), "DOOR")
        sh.line((cv, b * k / 2), (h * k - cv, b * k / 2), "DOOR")
    for x, y in pts:
        sh.circle((x / 1000 * k, y / 1000 * k), st0["dia"] / 2000 * k, "COLUMN", fill="#111827")
    sh.text((h * k / 2, b * k + 0.2), f"SECTION ({st0['bars']}, ties {st0['tie'][0]}φ)", "TEXT", 0.12, bold=True)
    sh.text((h * k / 2, -0.15), f"{c['h_mm']} (along grid letters) × {c['b_mm']}", "DIM", 0.09)
    # elevation of a typical storey, to the right of the section
    s1 = c["storeys"][min(1, len(c["storeys"]) - 1)]
    Lc = s1["length_m"]
    ex = h * k + 1.2
    ey = b * k - Lc
    sh.poly([(ex, ey), (ex + h, ey), (ex + h, ey + Lc), (ex, ey + Lc)], "ELEV", fill="#ffffff")
    tie, s_t, s_c, l0 = s1["tie"]
    l0m = l0 / 1000
    yy = ey + 0.05
    while yy < ey + Lc - 0.02:
        sh.line((ex + 0.03, yy), (ex + h - 0.03, yy), "DOOR")
        in_conf = (yy - ey) < l0m or (ey + Lc - yy) < l0m
        yy += (s_c if in_conf else s_t) / 1000
    for xx in (ex + 0.05, ex + h - 0.05):
        sh.line((xx, ey), (xx, ey + Lc), "BEAM")
    lap = s1["lap_mm"] / 1000
    ym = ey + Lc / 2
    sh.line((ex + 0.08, ym - lap / 2), (ex + 0.08, ym + lap / 2), "GRID")
    sh.text((ex + h + 0.1, ym), f"Lap {s1['lap_mm']} mm in middle half only", "GRID", 0.08, anchor="start")
    sh.text((ex + h + 0.1, ey + Lc - l0m / 2), f"Confining zone l0 = {l0} mm, ties @ {s_c}", "DIM", 0.08, anchor="start")
    sh.text((ex + h + 0.1, ey + l0m / 2), f"Confining zone l0 = {l0} mm, ties @ {s_c}", "DIM", 0.08, anchor="start")
    sh.text((ex + h + 0.1, ym - 0.45), f"Ties @ {s_t} c/c", "DIM", 0.08, anchor="start")
    y = ey - 0.5
    sh.text((0, y), "Storey · main bars · ties (end/middle) · Pu · interaction ratio", "TEXT", 0.1, anchor="start", bold=True)
    for s in c["storeys"]:
        y -= 0.2
        t_, st_, sc_, _ = s["tie"]
        sh.text((0, y), f"{s['name']}: {s['bars']} · {t_}φ @ {sc_}/{st_} · Pu {s['Pu_kN']} kN · {s['interaction_ratio']}", "TEXT",
                0.085, anchor="start")
    sh.text((ex + h / 2, ey - 0.2), f"ELEVATION, {s1['name']} ({Lc:.2f} m)", "TEXT", 0.1, bold=True)
    return sh


def footing_detail(f):
    S = f["size_m"]
    D = f["depth_mm"] / 1000
    a, bcol = f["column_mm"][0] / 1000, f["column_mm"][1] / 1000
    dia, sp = f["bar"]
    sh = Sheet(f"FOOTING {f['id']} · type {f.get('type', '')}",
               f"{S:.2f} × {S:.2f} m × {f['depth_mm']} mm · founding {f['founding_depth_m']} m below GL · cover 50 mm")
    # plan
    sh.poly([(0, 0), (S, 0), (S, S), (0, S)], "FOOTING", fill="#fef3c7")
    sh.poly([(S / 2 - a / 2, S / 2 - bcol / 2), (S / 2 + a / 2, S / 2 - bcol / 2), (S / 2 + a / 2, S / 2 + bcol / 2),
             (S / 2 - a / 2, S / 2 + bcol / 2)], "COLUMN", fill="#334155")
    n = math.floor((S * 1000 - 100) / sp) + 1
    step = max(1, n // 14)
    for i in range(0, n, step):
        p = 0.05 + i * sp / 1000
        sh.line((p, 0.05), (p, S - 0.05), "BEAM")
        sh.line((0.05, p), (S - 0.05, p), "BEAM")
    sh.text((S / 2, S + 0.15), f"PLAN · {dia}φ @ {sp} c/c both ways ({n} bars each way)", "TEXT", 0.07, bold=True)
    # section
    ox = S + 0.8
    sh.poly([(ox - 0.1, -0.1), (ox + S + 0.1, -0.1), (ox + S + 0.1, 0), (ox - 0.1, 0)], "PLOT", fill="#e7e5e4")
    sh.poly([(ox, 0), (ox + S, 0), (ox + S, D), (ox, D)], "FOOTING", fill="#fef3c7")
    sh.poly([(ox + S / 2 - a / 2, D), (ox + S / 2 + a / 2, D), (ox + S / 2 + a / 2, D + 0.9), (ox + S / 2 - a / 2, D + 0.9)],
            "ELEV", fill="#ffffff")
    yb = 0.05 + dia / 2000
    sh.line((ox + 0.05, yb + 0.1), (ox + 0.05, yb), "BEAM")
    sh.line((ox + 0.05, yb), (ox + S - 0.05, yb), "BEAM")
    sh.line((ox + S - 0.05, yb), (ox + S - 0.05, yb + 0.1), "BEAM")
    for i in range(0, n, step):
        _bar_dot(sh, ox + 0.05 + i * sp / 1000, yb + dia / 1000, dia)
    for xx in (ox + S / 2 - a / 2 + 0.05, ox + S / 2 + a / 2 - 0.05):
        sh.line((xx, D + 0.9), (xx, yb + 0.02), "BEAM")
        sh.line((xx, yb + 0.02), (xx + (0.3 if xx > ox + S / 2 else -0.3), yb + 0.02), "BEAM")
    sh.text((ox + S / 2, -0.3), "SECTION · 100 mm PCC 1:4:8 below", "TEXT", 0.07, bold=True)
    sh.text((ox + S + 0.2, D / 2), f"D = {f['depth_mm']}", "DIM", 0.07, anchor="start")
    sh.text((ox + S + 0.2, D + 0.6), "Column bars with 300 mm L-bend", "DIM", 0.06, anchor="start")
    sh.text((0, -0.6), f"Service load {f['service_load_kN']} kN · pressure {f['bearing_pressure_kPa']} kPa "
                       f"(seismic {f['seismic_pressure_kPa']}) · SBC {f['sbc_kPa']} kPa", "TEXT", 0.065, anchor="start")
    return sh
