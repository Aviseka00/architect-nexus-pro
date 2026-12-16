"""Drawing sheets as renderer-neutral primitives (metres, y up), plus an SVG renderer.

The same Sheet objects are rendered to SVG (browser), PDF (report) and DXF (CAD),
so every output shows identical geometry.
"""
from __future__ import annotations

import html
import math

from .geometry import walls_with_openings

LAYER_STYLE = {   # (stroke, width in mm at 1:100, fill)
    "PLOT": ("#6b7280", 0.25, None), "SETBACK": ("#9ca3af", 0.18, None), "WALL": ("#111827", 0.18, "#374151"),
    "PARAPET": ("#374151", 0.25, "#d1d5db"), "DOOR": ("#2563eb", 0.18, None), "WINDOW": ("#0891b2", 0.18, None),
    "TEXT": ("#111827", 0, None), "ROOMTEXT": ("#111827", 0, None), "DIM": ("#6b7280", 0.13, None),
    "GRID": ("#dc2626", 0.13, None), "COLUMN": ("#111827", 0.2, "#111827"), "BEAM": ("#7c3aed", 0.25, None),
    "FOOTING": ("#92400e", 0.25, "#fde68a"), "ROOM": (None, 0, None), "NORTH": ("#111827", 0.25, None),
    "STAIR": ("#4b5563", 0.13, None), "ELEV": ("#111827", 0.3, None), "GLASS": ("#0e7490", 0.18, "#cffafe"),
    "GROUND": ("#78350f", 0.5, None), "TITLE": ("#111827", 0, None), "FURN": ("#64748b", 0.12, "#ffffff"),
}
ROOM_FILL = {"Bedroom": "#eef2ff", "Living": "#fef3c7", "Dining": "#fef9c3", "Kitchen": "#fee2e2", "Bath": "#e0f2fe",
             "Common bath": "#e0f2fe", "Puja": "#fae8ff", "Stair": "#f3f4f6", "Passage": "#f9fafb", "Parking": "#f5f5f4",
             "Balcony": "#ecfdf5", "Family lounge": "#fef3c7", "Study": "#ede9fe", "Utility": "#f1f5f9", "Dress": "#f8fafc"}


class Sheet:
    def __init__(self, title, subtitle=""):
        self.title, self.subtitle = title, subtitle
        self.items = []

    def line(self, a, b, layer, dash=None):
        self.items.append(("line", layer, dict(a=a, b=b, dash=dash)))

    def poly(self, pts, layer, fill=None, closed=True, dash=None):
        self.items.append(("poly", layer, dict(pts=pts, fill=fill, closed=closed, dash=dash)))

    def arc(self, c, r, a0, a1, layer):
        self.items.append(("arc", layer, dict(c=c, r=r, a0=a0, a1=a1)))

    def circle(self, c, r, layer, fill=None):
        self.items.append(("circle", layer, dict(c=c, r=r, fill=fill)))

    def text(self, p, s, layer="TEXT", size=0.25, anchor="middle", bold=False, rot=0):
        self.items.append(("text", layer, dict(p=p, s=str(s), size=size, anchor=anchor, bold=bold, rot=rot)))

    def bounds(self):
        xs, ys = [], []
        for kind, _, g in self.items:
            if kind == "line":
                xs += [g["a"][0], g["b"][0]]
                ys += [g["a"][1], g["b"][1]]
            elif kind == "poly":
                xs += [p[0] for p in g["pts"]]
                ys += [p[1] for p in g["pts"]]
            elif kind in ("arc", "circle"):
                xs += [g["c"][0] - g["r"], g["c"][0] + g["r"]]
                ys += [g["c"][1] - g["r"], g["c"][1] + g["r"]]
            elif kind == "text":
                w = len(g["s"]) * g["size"] * 0.55
                x, y = g["p"]
                if g["rot"]:
                    xs += [x - g["size"], x + g["size"]]
                    ys += [y - w / 2, y + w / 2]
                else:
                    lo = {"start": x, "middle": x - w / 2, "end": x - w}[g["anchor"]]
                    xs += [lo, lo + w]
                    ys += [y - g["size"], y + g["size"]]
        return min(xs), min(ys), max(xs), max(ys)


def col_xy(c, transform):
    """Column plan size along global x and y (h is measured along the local u axis)."""
    p0, p1 = transform(0, 0), transform(1, 0)
    b, h = c["b_mm"] / 1000, c["h_mm"] / 1000
    return (h, b) if abs(p1[0] - p0[0]) > 0.5 else (b, h)


def ft_in(m):
    total = m / 0.0254
    ft = int(total // 12)
    inch = round(total - ft * 12)
    if inch == 12:
        ft, inch = ft + 1, 0
    return f"{ft}'{inch}\""


# ---------------------------------------------------------------------------
def _wall_poly(p):
    (ax, ay), (bx, by) = p["a"], p["b"]
    t = p["thickness"] / 2
    if abs(ay - by) < 1e-9:
        x0, x1 = min(ax, bx), max(ax, bx)
        return [(x0, ay - t), (x1, ay - t), (x1, ay + t), (x0, ay + t)]
    y0, y1 = min(ay, by), max(ay, by)
    return [(ax - t, y0), (ax + t, y0), (ax + t, y1), (ax - t, y1)]


def _room_center(scheme, rid):
    for r in scheme["rooms"]:
        if r["id"] == rid:
            return r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
    return None


def _grid(sheet, struct, transform, fp, ext=1.2):
    if not struct:
        return
    us = struct["grid"]["u"]
    vs = struct["grid"]["v"]
    v_lo, v_hi = vs[0]["pos"], vs[-1]["pos"]
    u_lo, u_hi = us[0]["pos"], us[-1]["pos"]
    for g in us:
        a, b = transform(g["pos"], v_lo), transform(g["pos"], v_hi)
        _grid_line(sheet, a, b, g["label"], ext)
    for g in vs:
        a, b = transform(u_lo, g["pos"]), transform(u_hi, g["pos"])
        _grid_line(sheet, a, b, g["label"], ext)


def _grid_line(sheet, a, b, label, ext):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L = math.hypot(dx, dy) or 1
    ux, uy = dx / L, dy / L
    a2 = (a[0] - ux * ext, a[1] - uy * ext)
    b2 = (b[0] + ux * ext, b[1] + uy * ext)
    sheet.line(a2, b2, "GRID", dash=(0.4, 0.1, 0.05, 0.1))
    for p in (a2,):
        c = (p[0] - ux * 0.3, p[1] - uy * 0.3)
        sheet.circle(c, 0.3, "GRID")
        sheet.text((c[0], c[1] - 0.1), label, "GRID", 0.28, bold=True)


def _north(sheet, x, y):
    sheet.circle((x, y), 0.6, "NORTH")
    sheet.poly([(x, y + 0.55), (x - 0.22, y - 0.35), (x, y - 0.15), (x + 0.22, y - 0.35)], "NORTH", fill="#111827")
    sheet.text((x, y + 0.75), "N", "NORTH", 0.35, bold=True)


def _plot(sheet, scheme, brief):
    P = scheme["plot"]
    sheet.poly([(0, 0), (P["w"], 0), (P["w"], P["d"]), (0, P["d"])], "PLOT", dash=(0.3, 0.15))
    fp = scheme["footprint"]
    road = {"North": ((0, P["d"] + 0.8), (P["w"] / 2, P["d"] + 1.5)), "South": ((0, -0.8), (P["w"] / 2, -1.7)),
            "East": ((P["w"] + 0.8, 0), (P["w"] + 1.7, P["d"] / 2)), "West": ((-0.8, 0), (-1.7, P["d"] / 2))}[brief.facing]
    rot = 90 if brief.facing in ("East", "West") else 0
    sheet.text(road[1], f"ROAD ({brief.facing.upper()})", "TEXT", 0.4, bold=True, rot=rot)
    _north(sheet, P["w"] + 2.5, P["d"] - 0.5)
    return fp


def floor_plan(brief, scheme, struct, transform, level):
    names = ["GROUND FLOOR", "FIRST FLOOR", "SECOND FLOOR", "THIRD FLOOR"]
    sh = Sheet(f"{names[level]} PLAN", f"Scheme {scheme['id']} · dimensions in feet-inches (metres)")
    fp = _plot(sh, scheme, brief)
    sb = scheme["plot"]
    rooms = [r for r in scheme["rooms"] if r["level"] == level]
    for r in rooms:
        sh.poly([(r["x"], r["y"]), (r["x"] + r["w"], r["y"]), (r["x"] + r["w"], r["y"] + r["d"]), (r["x"], r["y"] + r["d"])],
                "ROOM", fill=ROOM_FILL.get(r["kind"], "#ffffff"))
    _grid(sh, struct, transform, fp)
    pieces, openings, _ = walls_with_openings(scheme, level)
    for p in pieces:
        sh.poly(_wall_poly(p), "PARAPET" if p["kind"] == "parapet" else "WALL",
                fill=LAYER_STYLE["PARAPET" if p["kind"] == "parapet" else "WALL"][2])
    for o in openings:
        (ax, ay), (bx, by) = o["a"], o["b"]
        t = o.get("thickness", 0.115) / 2
        horizontal = abs(ay - by) < 1e-9
        if o["kind"] == "window":
            if horizontal:
                for off in (-t, 0, t):
                    sh.line((ax, ay + off), (bx, by + off), "WINDOW")
            else:
                for off in (-t, 0, t):
                    sh.line((ax + off, ay), (bx + off, by), "WINDOW")
            continue
        if o["kind"] == "arch":
            continue
        # door leaf + swing into the room the door belongs to
        target = o["rooms"][0]
        c = _room_center(scheme, target)
        w = o["width"]
        if horizontal:
            side = 1 if c and c[1] > ay else -1
            hinge = (min(ax, bx), ay)
            leaf_end = (hinge[0], ay + side * w)
            a0, a1 = (0, 90) if side > 0 else (270, 360)
        else:
            side = 1 if c and c[0] > ax else -1
            hinge = (ax, min(ay, by))
            leaf_end = (ax + side * w, hinge[1])
            a0, a1 = (0, 90) if side > 0 else (90, 180)
        sh.line(hinge, leaf_end, "DOOR")
        sh.arc(hinge, w, a0, a1, "DOOR")
    # stair treads
    for r in rooms:
        if r["kind"] == "Stair":
            long_x = r["w"] > r["d"]
            n = 9
            for k in range(1, n):
                if long_x:
                    x = r["x"] + r["w"] * 0.25 + (r["w"] * 0.7) * k / n
                    sh.line((x, r["y"]), (x, r["y"] + r["d"]), "STAIR")
                else:
                    y = r["y"] + r["d"] * 0.25 + (r["d"] * 0.7) * k / n
                    sh.line((r["x"], y), (r["x"] + r["w"], y), "STAIR")
            if long_x:
                sh.line((r["x"] + r["w"] * 0.25, r["y"] + r["d"] / 2), (r["x"] + r["w"], r["y"] + r["d"] / 2), "STAIR")
            else:
                sh.line((r["x"] + r["w"] / 2, r["y"] + r["d"] * 0.25), (r["x"] + r["w"] / 2, r["y"] + r["d"]), "STAIR")
    for it in scheme.get("furniture", []):
        if it["level"] == level and it["type"] != "stair":
            _furn(sh, it)
    # columns
    if struct:
        for c in struct["columns"]:
            b, h = col_xy(c, transform)
            sh.poly([(c["x"] - b / 2, c["y"] - h / 2), (c["x"] + b / 2, c["y"] - h / 2), (c["x"] + b / 2, c["y"] + h / 2),
                     (c["x"] - b / 2, c["y"] + h / 2)], "COLUMN", fill="#111827")
    # labels
    for r in rooms:
        cx, cy = r["x"] + r["w"] / 2, r["y"] + r["d"] / 2
        small = min(r["w"], r["d"]) < 1.6
        size = 0.18 if small else 0.24
        rot = 90 if (r["d"] > r["w"] * 1.6 and r["w"] < 1.8) else 0
        name = r["name"].upper()
        sh.text((cx, cy + (0.12 if not small else 0.08)), name, "ROOMTEXT", size, bold=True, rot=rot)
        if not (small and min(r["w"], r["d"]) < 1.25):
            dims = f"{ft_in(r['w'])} x {ft_in(r['d'])}"
            sh.text((cx, cy - 0.25), dims, "ROOMTEXT", size * 0.8, rot=rot)
    # overall dimensions of the footprint
    x0, y0, w, d = fp["x"], fp["y"], fp["w"], fp["d"]
    _dim(sh, (x0, y0 - 0.9), (x0 + w, y0 - 0.9), f"{ft_in(w)} ({w:.2f} m)")
    _dim(sh, (x0 - 0.9, y0), (x0 - 0.9, y0 + d), f"{ft_in(d)} ({d:.2f} m)", vertical=True)
    P = scheme["plot"]
    _dim(sh, (0, -2.6 if brief.facing != "South" else P["d"] + 2.6), (P["w"], -2.6 if brief.facing != "South" else P["d"] + 2.6),
         f"PLOT {ft_in(P['w'])} ({P['w']:.2f} m)")
    return sh


def _furn(sh, it):
    """Plan symbol of a furniture item."""
    x, y, w, d, f, t = it["x"], it["y"], it["w"], it["d"], it["face"], it["type"]
    rect = [(x, y), (x + w, y), (x + w, y + d), (x, y + d)]
    sh.poly(rect, "FURN", fill="#ffffff")
    cx, cy = x + w / 2, y + d / 2
    back = {"N": ("y", y), "S": ("y", y + d), "E": ("x", x), "W": ("x", x + w)}[f]   # side against the wall

    def band(depth):          # strip along the back side
        if back[0] == "y":
            y0 = back[1] if f == "N" else back[1] - depth
            return [(x, y0), (x + w, y0), (x + w, y0 + depth), (x, y0 + depth)]
        x0 = back[1] if f == "E" else back[1] - depth
        return [(x0, y), (x0 + depth, y), (x0 + depth, y + d), (x0, y + d)]
    if t == "bed":
        sh.poly(band(0.35), "FURN")
        sh.poly(band(0.08), "FURN", fill="#e2e8f0")
    elif t in ("sofa", "armchair"):
        sh.poly(band(0.22), "FURN", fill="#e2e8f0")
    elif t == "wc":
        sh.poly(band(0.18), "FURN")
        off = {"N": (0, 0.12), "S": (0, -0.12), "E": (0.12, 0), "W": (-0.12, 0)}[f]
        sh.circle((cx + off[0], cy + off[1]), min(w, d) * 0.42, "FURN", fill="#ffffff")
    elif t in ("basin", "sink_unit", "washer"):
        sh.circle((cx, cy), min(w, d) * 0.35, "FURN", fill="#ffffff")
    elif t == "shower":
        sh.line((x, y), (x + w, y + d), "FURN")
        sh.line((x + w, y), (x, y + d), "FURN")
    elif t == "counter":
        n = max(w, d)
        along_x = w >= d
        for k, rad in ((0.25, 0.08), (0.55, 0.06)):           # sink and hob burners
            px, py = (x + w * k, cy) if along_x else (cx, y + d * k)
            sh.circle((px, py), rad, "FURN", fill="#ffffff")
    elif t == "car":
        along_y = d > w
        if along_y:
            sh.poly([(x + 0.15, y + d * 0.3), (x + w - 0.15, y + d * 0.3), (x + w - 0.15, y + d * 0.68), (x + 0.15, y + d * 0.68)], "FURN")
        else:
            sh.poly([(x + w * 0.3, y + 0.15), (x + w * 0.68, y + 0.15), (x + w * 0.68, y + d - 0.15), (x + w * 0.3, y + d - 0.15)], "FURN")
    elif t == "dining_table":
        pass
    elif t in ("wardrobe", "bookshelf"):
        sh.line((x, y), (x + w, y + d), "FURN")
    elif t == "mandir":
        sh.poly(band(0.15), "FURN", fill="#fde68a")


def _dim(sh, a, b, label, vertical=False):
    sh.line(a, b, "DIM")
    for p in (a, b):
        if vertical:
            sh.line((p[0] - 0.12, p[1]), (p[0] + 0.12, p[1]), "DIM")
        else:
            sh.line((p[0], p[1] - 0.12), (p[0], p[1] + 0.12), "DIM")
    mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
    if vertical:
        sh.text((mid[0] - 0.15, mid[1]), label, "DIM", 0.22, rot=90)
    else:
        sh.text((mid[0], mid[1] + 0.12), label, "DIM", 0.22)


def framing_plan(brief, scheme, struct, transform, level):
    title = "FOUNDATION + PLINTH BEAM PLAN" if level == 0 else ("ROOF FRAMING PLAN" if level == brief.floors else f"LEVEL {level} FRAMING PLAN")
    sh = Sheet(title, f"Slab {struct['slabs']['thickness_mm']} mm · beams {struct['materials']['concrete']} / {struct['materials']['steel']}")
    fp = scheme["footprint"]
    sh.poly([(fp["x"], fp["y"]), (fp["x"] + fp["w"], fp["y"]), (fp["x"] + fp["w"], fp["y"] + fp["d"]), (fp["x"], fp["y"] + fp["d"])],
            "PLOT", dash=(0.2, 0.1))
    _grid(sh, struct, transform, fp)
    us = [g["pos"] for g in struct["grid"]["u"]]
    vs = [g["pos"] for g in struct["grid"]["v"]]
    if level == 0:
        for f in struct["footings"]:
            s = f["size_m"]
            sh.poly([(f["x"] - s / 2, f["y"] - s / 2), (f["x"] + s / 2, f["y"] - s / 2), (f["x"] + s / 2, f["y"] + s / 2),
                     (f["x"] - s / 2, f["y"] + s / 2)], "FOOTING", fill="#fde68a")
            sh.text((f["x"], f["y"] - s / 2 - 0.2), f"{f['id']} {s:.1f}x{s:.1f}", "TEXT", 0.16)
    for b in struct["beams"]:
        if b["level"] != level:
            continue
        if b["axis"] == "u":
            p, q = transform(us[b["segment"]], vs[b["line"]]), transform(us[b["segment"] + 1], vs[b["line"]])
        else:
            p, q = transform(us[b["line"]], vs[b["segment"]]), transform(us[b["line"]], vs[b["segment"] + 1])
        horizontal = abs(p[1] - q[1]) < 1e-9
        t = b["b_mm"] / 2000
        if horizontal:
            sh.line((p[0], p[1] - t), (q[0], q[1] - t), "BEAM", dash=(0.15, 0.08))
            sh.line((p[0], p[1] + t), (q[0], q[1] + t), "BEAM", dash=(0.15, 0.08))
            sh.text(((p[0] + q[0]) / 2, p[1] + 0.22), f"{b['id']} {b['b_mm']}x{b['D_mm']}", "TEXT", 0.15)
        else:
            sh.line((p[0] - t, p[1]), (q[0] - t, q[1]), "BEAM", dash=(0.15, 0.08))
            sh.line((p[0] + t, p[1]), (q[0] + t, q[1]), "BEAM", dash=(0.15, 0.08))
            sh.text((p[0] - 0.22, (p[1] + q[1]) / 2), f"{b['id']} {b['b_mm']}x{b['D_mm']}", "TEXT", 0.15, rot=90)
    for c in struct["columns"]:
        b_, h_ = col_xy(c, transform)
        sh.poly([(c["x"] - b_ / 2, c["y"] - h_ / 2), (c["x"] + b_ / 2, c["y"] - h_ / 2), (c["x"] + b_ / 2, c["y"] + h_ / 2),
                 (c["x"] - b_ / 2, c["y"] + h_ / 2)], "COLUMN", fill="#111827")
        sh.text((c["x"] + 0.35, c["y"] + 0.3), c["id"], "TEXT", 0.17, anchor="start", bold=True)
    _north(sh, fp["x"] + fp["w"] + 2.0, fp["y"] + fp["d"] - 0.5)
    return sh


def front_elevation(brief, scheme, struct):
    """Elevation of the road-facing side, looking from the road."""
    sh = Sheet("FRONT ELEVATION", f"Facing {brief.facing} road")
    H = brief.floor_height_m
    base = 0.45
    fp = scheme["footprint"]
    f = brief.facing
    P = scheme["plot"]
    # horizontal axis runs from the viewer's left to right, standing on the road
    if f == "South":
        along, front_c, horiz = (lambda p: p[0]), fp["y"], True
    elif f == "North":
        along, front_c, horiz = (lambda p: P["w"] - p[0]), fp["y"] + fp["d"], True
    elif f == "East":
        along, front_c, horiz = (lambda p: p[1]), fp["x"] + fp["w"], False
    else:
        along, front_c, horiz = (lambda p: P["d"] - p[1]), fp["x"], False

    inward = -1 if f in ("North", "East") else 1

    def is_front(o, recess=0.0):
        k = 1 if horiz else 0
        da, db = (o["a"][k] - front_c) * inward, (o["b"][k] - front_c) * inward
        return abs(da - db) < 1e-3 and -1e-3 < da < recess + 1e-3

    corners = [(fp["x"], fp["y"]), (fp["x"] + fp["w"], fp["y"] + fp["d"])]
    lo, hi = sorted(along(c) for c in corners)
    top = base + brief.floors * H
    sh.line((lo - 2, 0), (hi + 2, 0), "GROUND")
    sh.poly([(lo - 0.15, 0), (hi + 0.15, 0), (hi + 0.15, base), (lo - 0.15, base)], "ELEV", fill="#e5e7eb")
    sh.poly([(lo, base), (hi, base), (hi, top), (lo, top)], "ELEV", fill="#f8fafc")
    sh.poly([(lo, top), (hi, top), (hi, top + 1.0), (lo, top + 1.0)], "ELEV", fill="#e2e8f0")
    for k in range(1, brief.floors):
        z = base + k * H
        sh.poly([(lo - 0.05, z - 0.15), (hi + 0.05, z - 0.15), (hi + 0.05, z), (lo - 0.05, z)], "ELEV", fill="#cbd5e1")
    for lv in range(brief.floors):
        _, openings, ws = walls_with_openings(scheme, lv)
        z0 = base + lv * H
        for o in openings:
            if not is_front(o, recess=1.1):
                continue
            a, b = sorted((along(o["a"]), along(o["b"])))
            z1, z2 = z0 + o["sill"], z0 + o["sill"] + o["height"]
            if o["kind"] == "window":
                sh.poly([(a, z1), (b, z1), (b, z2), (a, z2)], "GLASS", fill="#cffafe")
                sh.line(((a + b) / 2, z1), ((a + b) / 2, z2), "GLASS")
            elif o["kind"] in ("door", "main door"):
                sh.poly([(a, z1), (b, z1), (b, z2), (a, z2)], "ELEV", fill="#b45309")
        for w in ws:
            if w["kind"] == "parapet" and is_front(w):
                a, b = sorted((along(w["a"]), along(w["b"])))
                sh.poly([(a, z0), (b, z0), (b, z0 + 1.0), (a, z0 + 1.0)], "ELEV", fill="#d1fae5")
        # open parking bay
        for r in scheme["rooms"]:
            if r["level"] == lv and r["kind"] == "Parking":
                rect = [(r["x"], r["y"]), (r["x"] + r["w"], r["y"] + r["d"])]
                a, b = sorted((along((rect[0][0], rect[0][1])), along((rect[1][0], rect[1][1]))))
                sh.poly([(a + 0.1, z0), (b - 0.1, z0), (b - 0.1, z0 + H - 0.5), (a + 0.1, z0 + H - 0.5)], "ELEV", fill="#e7e5e4")
                sh.text(((a + b) / 2, z0 + 1.2), "PARKING", "TEXT", 0.22)
    for k in range(brief.floors + 1):
        z = base + k * H
        sh.text((hi + 0.6, z), f"+{z:.2f}", "DIM", 0.2, anchor="start")
    sh.text((hi + 0.6, 0), "±0.00 GL", "DIM", 0.2, anchor="start")
    return sh


def all_sheets(brief, scheme, struct, transform):
    out = [floor_plan(brief, scheme, struct, transform, lv) for lv in range(brief.floors)]
    out.append(front_elevation(brief, scheme, struct))
    if struct:
        out += [framing_plan(brief, scheme, struct, transform, k) for k in range(brief.floors + 1)]
    return out


# --- SVG ---------------------------------------------------------------------
def svg_frame(sheet: Sheet, px_per_m=40, pad=1.2, title=True):
    """Metres <-> SVG pixels: pixel (0, 0) is metre (x0, y1); px_per_m pixels per metre."""
    x0, y0, x1, y1 = sheet.bounds()
    x0 -= pad
    y0 -= pad
    x1 += pad
    W0 = (x1 - x0) * px_per_m
    fs_title = max(14.0, min(0.42 * px_per_m, 0.035 * W0, 30.0))
    band = fs_title * 2.6 if title else 0
    y1 += pad + band / px_per_m
    return dict(x0=x0, y0=y0, x1=x1, y1=y1, px=px_per_m, fs_title=fs_title,
                width=(x1 - x0) * px_per_m, height=(y1 - y0) * px_per_m)


def to_svg(sheet: Sheet, px_per_m=40, pad=1.2, title=True):
    fr = svg_frame(sheet, px_per_m, pad, title)
    x0, y0, x1, y1, fs_title = fr["x0"], fr["y0"], fr["x1"], fr["y1"], fr["fs_title"]
    W, H = fr["width"], fr["height"]

    def P(p):
        return (p[0] - x0) * px_per_m, (y1 - p[1]) * px_per_m

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W:.1f} {H:.1f}" width="{W:.0f}" height="{H:.0f}" '
           f'font-family="Inter, Arial, sans-serif" data-ppm="{px_per_m}" data-x0="{x0:.4f}" data-y1="{y1:.4f}">'
           f'<rect width="100%" height="100%" fill="#ffffff"/>']
    for kind, layer, g in sheet.items:
        stroke, sw, fill = LAYER_STYLE.get(layer, ("#000", 0.18, None))
        sw_px = max(0.6, sw * px_per_m / 10 * 1.2)
        st = (f'stroke="{stroke}" stroke-width="{sw_px:.2f}"' if stroke else 'stroke="none"') + f' class="L-{layer}"'
        dash = g.get("dash")
        if dash:
            st += f' stroke-dasharray="{",".join(f"{d * px_per_m:.1f}" for d in dash)}"'
        if kind == "line":
            (ax, ay), (bx, by) = P(g["a"]), P(g["b"])
            out.append(f'<line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" {st}/>')
        elif kind == "poly":
            pts = " ".join(f"{P(p)[0]:.1f},{P(p)[1]:.1f}" for p in g["pts"])
            f = g.get("fill") or "none"
            tag = "polygon" if g.get("closed", True) else "polyline"
            out.append(f'<{tag} points="{pts}" fill="{f}" {st}/>')
        elif kind == "circle":
            cx, cy = P(g["c"])
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{g["r"] * px_per_m:.1f}" fill="{g.get("fill") or "#fff"}" {st}/>')
        elif kind == "arc":
            cx, cy = g["c"]
            r = g["r"]
            a0, a1 = math.radians(g["a0"]), math.radians(g["a1"])
            p0 = P((cx + r * math.cos(a0), cy + r * math.sin(a0)))
            p1 = P((cx + r * math.cos(a1), cy + r * math.sin(a1)))
            out.append(f'<path d="M{p0[0]:.1f},{p0[1]:.1f} A{r * px_per_m:.1f},{r * px_per_m:.1f} 0 0 0 {p1[0]:.1f},{p1[1]:.1f}" '
                       f'fill="none" {st} stroke-dasharray="3,2"/>')
        elif kind == "text":
            x, y = P(g["p"])
            fs = g["size"] * px_per_m
            anchor = {"middle": "middle", "start": "start", "end": "end"}[g["anchor"]]
            rot = f' transform="rotate({-g["rot"]} {x:.1f} {y:.1f})"' if g["rot"] else ""
            color = LAYER_STYLE.get(layer, ("#111827",))[0] or "#111827"
            out.append(f'<text class="L-{layer}" x="{x:.1f}" y="{y:.1f}" font-size="{fs:.1f}" text-anchor="{anchor}" dominant-baseline="middle" '
                       f'fill="{color}"{" font-weight=\"700\"" if g["bold"] else ""}{rot}>{html.escape(g["s"])}</text>')
    if title:
        out.append(f'<text x="{min(pad * px_per_m, 24):.1f}" y="{fs_title * 1.2:.1f}" font-size="{fs_title:.1f}" font-weight="700" '
                   f'fill="#111827">{html.escape(sheet.title)}</text>')
        out.append(f'<text x="{min(pad * px_per_m, 24):.1f}" y="{fs_title * 2.1:.1f}" font-size="{fs_title * 0.6:.1f}" '
                   f'fill="#4b5563">{html.escape(sheet.subtitle)}</text>')
    out.append("</svg>")
    return "".join(out)
