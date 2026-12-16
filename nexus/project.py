"""Full pipeline for one chosen scheme: structure, MEP, cost, 3D model."""
from __future__ import annotations

from . import VERSION, boq, mep, structure
from .brief import Brief
from .geometry import walls_with_openings
from .layout import find, transform_for

_CACHE: dict = {}


def build(brief: Brief, scheme_id: str, rate_overrides: dict | None = None) -> dict:
    key = (brief.key(), scheme_id)
    if key not in _CACHE:
        scheme = find(brief, scheme_id)
        T = transform_for(brief)
        struct = _clean(structure.design(brief, scheme, T))
        services = mep.design(brief, scheme)
        if len(_CACHE) > 32:
            _CACHE.clear()
        _CACHE[key] = (scheme, struct, services)
    scheme, struct, services = _CACHE[key]
    cost = boq.estimate(brief, scheme, struct, services, rate_overrides)
    return dict(version=VERSION, brief=brief.model_dump(), scheme=scheme, structure=struct, mep=services,
                cost=cost, model=model3d(brief, scheme, struct),
                disclaimer="Preliminary concept and engineering design generated automatically. It must be "
                           "reviewed, completed and signed by a licensed architect and structural engineer "
                           "before approval or construction.")


def model3d(brief: Brief, scheme: dict, struct: dict) -> dict:
    """Simple box model (metres, z up) for the browser viewer and IFC export."""
    H = brief.floor_height_m
    base = 0.45  # plinth
    els = []
    for lv in range(brief.floors):
        z0 = base + lv * H
        pieces, openings, _ = walls_with_openings(scheme, lv)
        for p in pieces:
            h = 1.0 if p["kind"] == "parapet" else H - struct["slabs"]["thickness_mm"] / 1000
            els.append(_box("wall" if p["kind"] != "parapet" else "parapet", p, z0, h, lv))
        for o in openings:
            w = o.get("wall")
            if not w:
                continue
            seg = dict(a=o["a"], b=o["b"], thickness=w["thickness"])
            top = o["sill"] + o["height"]
            wall_h = H - struct["slabs"]["thickness_mm"] / 1000
            if o["kind"] == "window":
                els.append(_box("wall", seg, z0, o["sill"], lv))
                els.append(_box("glass", dict(seg, thickness=0.04), z0 + o["sill"], o["height"], lv))
            if top < wall_h and o["kind"] != "parapet":
                els.append(_box("wall", seg, z0 + top, wall_h - top, lv))
            if o["kind"] in ("door", "main door"):
                els.append(_box("door", dict(seg, thickness=0.05), z0, o["height"], lv))
        for r in scheme["rooms"]:
            if r["level"] == lv:
                els.append(dict(kind="floor", level=lv, room=r["name"], x=r["x"], y=r["y"], z=z0 - 0.02,
                                w=r["w"], d=r["d"], h=0.02, zone=r["kind"]))
    fp = scheme["footprint"]
    t = struct["slabs"]["thickness_mm"] / 1000
    for k in range(1, brief.floors + 1):
        els.append(dict(kind="slab", level=k, x=fp["x"], y=fp["y"], z=base + k * H - t, w=fp["w"], d=fp["d"], h=t))
    els.append(dict(kind="plinth", level=0, x=fp["x"] - 0.3, y=fp["y"] - 0.3, z=0, w=fp["w"] + 0.6, d=fp["d"] + 0.6, h=base - 0.02))
    from .layout import transform_for as _tf
    T = _tf(brief)
    for c in struct["columns"]:
        from .drawing import col_xy
        b, h = col_xy(c, T)
        els.append(dict(kind="column", level=0, x=c["x"] - b / 2, y=c["y"] - h / 2, z=-1.1, w=b, d=h,
                        h=1.1 + base + brief.floors * H, id=c["id"]))
    from .layout import transform_for
    T = transform_for(brief)
    us = [g["pos"] for g in struct["grid"]["u"]]
    vs = [g["pos"] for g in struct["grid"]["v"]]
    for bm in struct["beams"]:
        k = bm["level"]
        top = base if k == 0 else base + k * H
        if bm["axis"] == "u":
            p, q = T(us[bm["segment"]], vs[bm["line"]]), T(us[bm["segment"] + 1], vs[bm["line"]])
        else:
            p, q = T(us[bm["line"]], vs[bm["segment"]]), T(us[bm["line"]], vs[bm["segment"] + 1])
        bw, D = bm["b_mm"] / 1000, bm["D_mm"] / 1000
        if abs(p[1] - q[1]) < 1e-9:
            box = dict(x=min(p[0], q[0]), y=p[1] - bw / 2, w=abs(q[0] - p[0]), d=bw)
        else:
            box = dict(x=p[0] - bw / 2, y=min(p[1], q[1]), w=bw, d=abs(q[1] - p[1]))
        els.append(dict(kind="beam", level=k, z=round(top - D, 4), h=D, id=bm["id"],
                        **{kk: round(vv, 4) for kk, vv in box.items()}))
    for f in struct["footings"]:
        s = f["size_m"]
        els.append(dict(kind="footing", level=0, x=f["x"] - s / 2, y=f["y"] - s / 2, z=-f["founding_depth_m"],
                        w=s, d=s, h=f["depth_mm"] / 1000, id=f["id"]))
    return dict(units="m", up="z", plot=scheme["plot"], elements=els)


def _box(kind, seg, z, h, level):
    (ax, ay), (bx, by) = seg["a"], seg["b"]
    t = seg["thickness"]
    if abs(ay - by) < 1e-9:
        x, w = min(ax, bx), abs(bx - ax)
        y, d = ay - t / 2, t
    else:
        y, d = min(ay, by), abs(by - ay)
        x, w = ax - t / 2, t
    return dict(kind=kind, level=level, x=round(x, 4), y=round(y, 4), z=round(z, 4), w=round(w, 4), d=round(d, 4), h=round(h, 4))


def _clean(o):
    """Convert numpy scalars/arrays and tuples to plain JSON types."""
    import numpy as np
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.floating):
        return float(o)
    return o
