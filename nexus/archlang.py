"""Export a NEXUS scheme as an ArchLang (.arch) plan - https://archlang.uk (MIT).

ArchLang works in millimetres with the origin at the top-left and y pointing down, so
plot coordinates (metres, y north) are flipped: Y = plot_depth - y.
Covered parking and balconies are written as `outdoor` surfaces; every other room is a
`room`, and `walls from rooms` derives the walls (230 mm exterior, 115 mm partitions).
"""
from __future__ import annotations

USES = {"Living": "living", "Dining": "dining", "Kitchen": "kitchen", "Bedroom": "bedroom", "Bath": "bath",
        "Common bath": "bath", "Passage": "circulation", "Stair": "circulation", "Study": "office",
        "Family lounge": "living", "Utility": "utility", "Dress": "storage", "Store": "storage"}
FLOOR = {"Bath": "tile", "Common bath": "tile", "Kitchen": "tile", "Utility": "tile", "Bedroom": "timber",
         "Living": "timber", "Dining": "timber", "Family lounge": "timber", "Study": "timber"}
FURN = {"bed": "double_bed", "nightstand": "nightstand", "wardrobe": "wardrobe", "dresser": "dresser",
        "sofa": "sofa", "armchair": "armchair", "coffee_table": "coffee_table", "tv_unit": "tv_unit",
        "dining_table": "dining_table", "chair": "chair", "counter": "counter", "fridge": "fridge", "wc": "wc",
        "basin": "basin", "shower": "shower", "desk": "desk", "bookshelf": "bookshelf", "washer": "washer",
        "sink_unit": "laundry_sink", "mandir": "console_table", "planter": "raised_bed"}
ROT = {"S": 0, "W": 90, "N": 180, "E": 270}
LEVEL_NAMES = ["Ground floor", "First floor", "Second floor", "Third floor"]


def _mm(v):
    return int(round(v * 1000))


def export(project: dict, brief) -> str:
    s = project["scheme"]
    P = s["plot"]
    Dp = P["d"]
    H = int(round(brief.floor_height_m * 1000))

    def X(x):
        return _mm(x)

    def Y(y):
        return _mm(Dp - y)

    def rect(r):
        return X(r["x"]), Y(r["y"] + r["d"]), _mm(r["w"]), _mm(r["d"])

    rooms = {r["id"]: r for r in s["rooms"]}
    outdoor_kinds = ("Parking", "Balcony")
    lines = [f'# NEXUS Pro design, scheme {s["id"]}',
             f'# Plot {brief.plot_width} x {brief.plot_depth} {brief.unit}, {brief.facing}-facing, {brief.city}.',
             "# Compile: npx @chanmeng666/archlang compile nexus.arch",
             f'plan "NEXUS {brief.bedrooms}BHK, {brief.city}" {{',
             "  units mm", "  grid 5", "  paper A3 landscape", "  north up", "  dims auto all",
             "  schedule rooms openings", "  legend",
             f'  site {{ street {brief.facing.lower()} hemisphere north boundary (0,0) ({_mm(P["w"])},0) ({_mm(P["w"])},{_mm(Dp)}) (0,{_mm(Dp)}) }}']
    for lv in range(s["floors"]):
        lr = [r for r in s["rooms"] if r["level"] == lv]
        ids = {r["id"]: f"r{r['id']}" for r in lr}
        lines.append(f'  level {lv} "{LEVEL_NAMES[lv]}" height {H} {{')
        for r in lr:
            x, y, w, d = rect(r)
            name = r["name"].replace('"', "'")
            if r["kind"] in outdoor_kinds:
                kind = "driveway" if r["kind"] == "Parking" else "balcony"
                lines.append(f'    outdoor id={ids[r["id"]]} {kind} at ({x},{y}) size {w}x{d} label "{name}"')
                continue
            extra = ""
            if r["kind"] in USES:
                extra += f" uses {USES[r['kind']]}"
            if r["kind"] in FLOOR:
                extra += f" floor {FLOOR[r['kind']]}"
            lines.append(f'    room id={ids[r["id"]]} at ({x},{y}) size {w}x{d} label "{name}"{extra}')
        lines.append("    walls from rooms exterior 230 partition 115")
        for r in lr:
            if r["kind"] == "Stair":
                x, y, w, d = rect(r)
                lines.append(f"    stair id=st at ({x},{y}) size {w}x{d} dir up")
        for d in s["doors"]:
            if d["level"] != lv:
                continue
            a, b = d["rooms"]
            ra = rooms.get(a)
            if ra is None or ra["kind"] in outdoor_kinds:
                continue
            width = _mm(d["width"])
            pos, edge = _pos(ra, d, Dp)
            if d["main"] or b < 0 or rooms.get(b, {}).get("kind") in outdoor_kinds:
                side = _side(ra, d, Dp)
                if side:
                    lines.append(f"    door on {ids[a]}.{side} at {pos} from {ids[a]}.{edge} width {width} swing into {ids[a]}")
                continue
            rb = rooms[b]
            if d["opening"]:
                lines.append(f"    opening between {ids[a]} and {ids[b]} at {pos} from {ids[a]}.{edge} width {width}")
            else:
                into = ids[a] if ra["kind"] not in ("Passage", "Living", "Dining", "Family lounge") else ids[b]
                lines.append(f"    door between {ids[a]} and {ids[b]} at {pos} from {ids[a]}.{edge} width {width} swing into {into}")
        for w in s["windows"]:
            if w["level"] != lv:
                continue
            r = rooms.get(w["room"])
            if r is None or r["kind"] in outdoor_kinds:
                continue
            side = _side(r, w, Dp)
            if not side:
                continue
            pos, edge = _pos(r, w, Dp)
            sill, head = int(w["sill"] * 1000), int((w["sill"] + w["height"]) * 1000)
            lines.append(f"    window on {ids[w['room']]}.{side} at {pos} from {ids[w['room']]}.{edge} width {_mm(w['width'])} "
                         f"sill {sill} head {head}")
        for it in s.get("furniture", []):
            if it["level"] != lv or it["type"] not in FURN:
                continue
            r = rooms.get(it["room"])
            if r is None or r["kind"] in outdoor_kinds:
                continue
            x, y = X(it["x"]), Y(it["y"] + it["d"])
            lines.append(f"    furniture {FURN[it['type']]} at ({x},{y}) size {_mm(it['w'])}x{_mm(it['d'])} rotate {ROT[it['face']]} "
                         f"in {ids[it['room']]}")
        lines.append("  }")
    lines.append(f'  title {{ project "NEXUS Pro - {brief.bedrooms} bedroom house" drawn_by "NEXUS Pro" '
                 f'number "{s["id"][:20]}" }}')
    lines.append("}")
    return "\n".join(lines) + "\n"


def _side(r, o, Dp):
    """Which edge of room r an opening (a, b points) lies on, in ArchLang terms (top = north)."""
    (ax, ay), (bx, by) = o["a"], o["b"]
    if abs(ay - by) < 1e-6:
        if abs(ay - (r["y"] + r["d"])) < 1e-3:
            return "top"
        if abs(ay - r["y"]) < 1e-3:
            return "bottom"
    else:
        if abs(ax - r["x"]) < 1e-3:
            return "left"
        if abs(ax - (r["x"] + r["w"])) < 1e-3:
            return "right"
    return None


def _pos(r, o, Dp):
    """Distance (mm) from the room's left/top datum to the opening centre."""
    (ax, ay), (bx, by) = o["a"], o["b"]
    if abs(ay - by) < 1e-6:
        return _mm((ax + bx) / 2 - r["x"]), "left"
    top = Dp - (r["y"] + r["d"])
    return _mm((Dp - (ay + by) / 2) - top), "top"
