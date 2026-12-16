"""Wall geometry derived from room rectangles (global coordinates, metres).

Walls are found by walking every room edge, splitting it at all breakpoints and
asking which rooms lie on each side. Exterior walls are 230 mm, interior 115 mm;
balconies get a 1.0 m parapet and parking bays stay open to the outside.
Door and window openings are then cut out of the walls they lie on.
"""
from __future__ import annotations

EXT_T = 0.23
INT_T = 0.115
EPS = 1e-6


def _room_at(rooms, x, y):
    for r in rooms:
        if r["x"] < x < r["x"] + r["w"] and r["y"] < y < r["y"] + r["d"]:
            return r
    return None


def _classify(a, b):
    """a, b: rooms on the two sides (None = outside)."""
    if a is None and b is None:
        return None
    if a is None or b is None:
        r = a or b
        if r["kind"] == "Parking":
            return None
        if r["kind"] == "Balcony":
            return "parapet"
        return "exterior"
    if a["id"] == b["id"]:
        return None
    if {a["kind"], b["kind"]} == {"Parking"}:
        return None
    if "Balcony" in (a["kind"], b["kind"]) and "Parking" in (a["kind"], b["kind"]):
        return None
    return "interior"


def walls(scheme, level):
    rooms = [r for r in scheme["rooms"] if r["level"] == level]
    segs = []
    for horizontal in (True, False):
        lines = {}
        for r in rooms:
            if horizontal:
                for y in (r["y"], r["y"] + r["d"]):
                    lines.setdefault(round(y, 5), []).append((r["x"], r["x"] + r["w"]))
            else:
                for x in (r["x"], r["x"] + r["w"]):
                    lines.setdefault(round(x, 5), []).append((r["y"], r["y"] + r["d"]))
        for c, ivs in lines.items():
            cuts = sorted({round(v, 5) for iv in ivs for v in iv})
            run = None
            for p, q in zip(cuts, cuts[1:]):
                if q - p < EPS or not any(lo - EPS <= p and q <= hi + EPS for lo, hi in ivs):
                    kind = None
                else:
                    m = (p + q) / 2
                    if horizontal:
                        a, b = _room_at(rooms, m, c - 1e-4), _room_at(rooms, m, c + 1e-4)
                    else:
                        a, b = _room_at(rooms, c - 1e-4, m), _room_at(rooms, c + 1e-4, m)
                    kind = _classify(a, b)
                if run and run[2] == kind and abs(run[1] - p) < EPS:
                    run[1] = q
                    continue
                if run and run[2]:
                    segs.append((horizontal, c, run[0], run[1], run[2]))
                run = [p, q, kind]
            if run and run[2]:
                segs.append((horizontal, c, run[0], run[1], run[2]))
    out = []
    for horizontal, c, lo, hi, kind in segs:
        t = EXT_T if kind == "exterior" else INT_T
        a = (lo, c) if horizontal else (c, lo)
        b = (hi, c) if horizontal else (c, hi)
        out.append(dict(level=level, a=[round(a[0], 4), round(a[1], 4)], b=[round(b[0], 4), round(b[1], 4)],
                        thickness=t, kind=kind, length=round(hi - lo, 4)))
    return out


def _on_wall(w, p, q):
    (ax, ay), (bx, by) = w["a"], w["b"]
    if abs(ay - by) < EPS:   # horizontal wall
        return abs(p[1] - ay) < 1e-3 and abs(q[1] - ay) < 1e-3 and min(p[0], q[0]) >= min(ax, bx) - 1e-3 and max(p[0], q[0]) <= max(ax, bx) + 1e-3
    return abs(p[0] - ax) < 1e-3 and abs(q[0] - ax) < 1e-3 and min(p[1], q[1]) >= min(ay, by) - 1e-3 and max(p[1], q[1]) <= max(ay, by) + 1e-3


def walls_with_openings(scheme, level):
    """Solid wall pieces after cutting doors and windows, plus the openings."""
    ws = walls(scheme, level)
    openings = []
    for d in scheme["doors"]:
        if d["level"] == level:
            openings.append(dict(kind="arch" if d["opening"] else "main door" if d["main"] else "door",
                                 a=d["a"], b=d["b"], width=d["width"], rooms=d["rooms"],
                                 sill=0.0, height=2.1))
    for w in scheme["windows"]:
        if w["level"] == level:
            openings.append(dict(kind="window", a=w["a"], b=w["b"], width=w["width"], room=w["room"],
                                 sill=w["sill"], height=w["height"]))
    pieces = []
    for w in ws:
        horizontal = abs(w["a"][1] - w["b"][1]) < EPS
        lo, hi = (w["a"][0], w["b"][0]) if horizontal else (w["a"][1], w["b"][1])
        cuts = []
        for o in openings:
            if _on_wall(w, o["a"], o["b"]):
                o["wall"] = w
                o["thickness"] = w["thickness"]
                s, e = ((o["a"][0], o["b"][0]) if horizontal else (o["a"][1], o["b"][1]))
                s, e = min(s, e), max(s, e)
                if o["kind"] == "window":
                    cuts.append((s, e, "window", o))
                else:
                    cuts.append((s, e, "door", o))
        cur = lo
        for s, e, kind, o in sorted(cuts, key=lambda c: c[0]):
            if s - cur > EPS:
                pieces.append(_piece(w, horizontal, cur, s))
            # wall above/below the opening, kept for 3D and quantities
            o.setdefault("lintel", True)
            cur = max(cur, e)
        if hi - cur > EPS:
            pieces.append(_piece(w, horizontal, cur, hi))
    return pieces, openings, ws


def _piece(w, horizontal, s, e):
    c = w["a"][1] if horizontal else w["a"][0]
    a = (s, c) if horizontal else (c, s)
    b = (e, c) if horizontal else (c, e)
    return dict(level=w["level"], a=[round(a[0], 4), round(a[1], 4)], b=[round(b[0], 4), round(b[1], 4)],
                thickness=w["thickness"], kind=w["kind"], length=round(e - s, 4))
