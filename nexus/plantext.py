"""Editable plan text: every generated layout can be written out as a short text plan,
edited by the user (rename, resize, reorder, add or remove rooms) and rebuilt.

    size 7.94 x 9.69
    bands: front 5.11, passage 1.05, back 3.53

    floor 0
      front: Parking 2.75 | Living / dining | Puja 1.20
      passage: Passage
      back: Stair 2.00 | Master bedroom 2.80 | Master bath 1.20 | Kitchen

Rooms in a row run from the left to the right as seen from the road. A room without a
width takes the space that is left. Bands run from the road side to the back and are the
same on every floor, so walls, the stair and the column grid stack.
"""
from __future__ import annotations

import hashlib
import re

from .brief import Brief
from .layout import (BALCONY_D, BATH_D, MIN_W, PASSAGE, WEIGHT, Infeasible, Room, _finish, _footprint)

KINDS = [  # (keyword regex, kind) - first match wins
    (r"common bath|common toilet|guest toilet|powder|^toilet|^wc\b", "Common bath"),
    (r"bath|toilet|\bwc\b|washroom", "Bath"),
    (r"bed|guest room", "Bedroom"),
    (r"kitchen|pantry", "Kitchen"),
    (r"living|drawing|hall", "Living"),
    (r"dining", "Dining"),
    (r"stair|staircase", "Stair"),
    (r"puja|pooja|prayer|mandir", "Puja"),
    (r"parking|car|garage|porch", "Parking"),
    (r"passage|corridor|lobby|foyer", "Passage"),
    (r"lounge|family|theatre|tv", "Family lounge"),
    (r"study|office|library|guest / study", "Study"),
    (r"utility|wash|laundry", "Utility"),
    (r"store|storage", "Store"),
    (r"dress|wardrobe|closet", "Dress"),
    (r"balcony|sit-?out|deck", "Balcony"),
]
BAND_NAMES = ("front", "middle", "passage", "back")


def kind_of(name: str) -> str:
    n = name.lower().strip()
    for pat, kind in KINDS:
        if re.search(pat, n):
            return kind
    return "Study"


class PlanError(ValueError):
    def __init__(self, errors):
        super().__init__("; ".join(f"line {ln}: {msg}" if ln else msg for ln, msg in errors))
        self.errors = [dict(line=ln, message=msg) for ln, msg in errors]


# ---------------------------------------------------------------------------------
def export(scheme: dict) -> str:
    rooms = [r for r in scheme["rooms"] if r["kind"] not in ("Dress", "Balcony")]
    B, L = scheme["footprint"]["local_w"], scheme["footprint"]["local_d"]
    # band order by depth position; dress/balcony strips are folded back into their room
    owners = {r["owner"]: r for r in scheme["rooms"] if r["kind"] in ("Dress", "Balcony") and r["owner"] is not None}
    bands = {}
    for r in rooms:
        bands.setdefault(r["band"], [])
    ordered = sorted(bands, key=lambda b: min(_full(r, scheme)["v"] for r in rooms if r["band"] == b))
    names = _band_names(ordered)
    depth = {b: max(_full(r, scheme)["d"] for r in rooms if r["band"] == b) for b in ordered}
    out = ["# NEXUS plan - edit names and widths in metres (write 3.00 or 3m), then press Rebuild.",
           "# Rooms run left to right as seen from the road. A room with no width takes what is left.",
           "# Bath next to a bedroom = attached. Balconies and dressing areas are added automatically.",
           f"size {B:.2f} x {L:.2f}",
           "bands: " + ", ".join(f"{names[b]} {depth[b]:.2f}" for b in ordered), ""]
    for lv in range(scheme["floors"]):
        out.append(f"floor {lv}")
        for b in ordered:
            row = sorted([r for r in rooms if r["level"] == lv and r["band"] == b], key=lambda r: r["local"]["u"])
            if not row:
                continue
            flex = max(row, key=lambda r: (r["kind"] in ("Living", "Bedroom", "Family lounge", "Dining", "Kitchen", "Study"),
                                           r["local"]["w"]))
            items = []
            for r in row:
                items.append(r["name"] if r is flex else f"{r['name']} {r['local']['w']:.2f}")
            out.append(f"  {names[b]}: " + " | ".join(items))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def _full(r, scheme):
    """Room extent in the band including its balcony/dress strip."""
    v, d = r["local"]["v"], r["local"]["d"]
    for o in scheme["rooms"]:
        if (o["owner"] == r["id"] and o["kind"] in ("Balcony", "Dress") and o["band"] == r["band"]
                and abs(o["local"]["u"] - r["local"]["u"]) < 1e-6):
            v, d = min(v, o["local"]["v"]), d + o["local"]["d"]
    for o in scheme["rooms"]:      # a bath split with a dress strip
        if (r["kind"] == "Bath" and o["kind"] == "Dress" and o["band"] == r["band"] and o["level"] == r["level"]
                and abs(o["local"]["u"] - r["local"]["u"]) < 1e-6):
            v, d = min(v, o["local"]["v"]), r["local"]["d"] + o["local"]["d"]
    return dict(v=v, d=d)


def _band_names(ordered):
    n = len(ordered)
    out = {}
    for i, b in enumerate(ordered):
        if b == "P":
            out[b] = "passage"
        elif i == 0:
            out[b] = "front"
        elif i == n - 1:
            out[b] = "back"
        else:
            out[b] = "middle"
    return out


# ---------------------------------------------------------------------------------
class CustomVariant:
    def __init__(self, text, parking):
        self.text_hash = hashlib.sha1(text.encode()).hexdigest()[:10]
        self.parking = parking
        self.ensuite = True
        self.template = "custom"

    def sig(self):
        return f"custom-{self.text_hash}"


def parse(text: str, brief: Brief):
    errors = []
    lines = text.splitlines()
    size = bands = None
    floors, cur = {}, None
    balconies = True
    for ln, raw in enumerate(lines, 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        low = line.lower()
        if low.startswith("size"):
            m = re.match(r"size\s+([\d.]+)\s*[x×]\s*([\d.]+)$", low)
            if not m:
                errors.append((ln, "write the size as: size 7.94 x 9.69"))
                continue
            size = (float(m.group(1)), float(m.group(2)), ln)
        elif low.startswith("bands"):
            parts = [p.strip() for p in line.split(":", 1)[1].split(",") if p.strip()] if ":" in line else []
            bands = []
            for p in parts:
                m = re.match(r"(front|middle|passage|back)\s+([\d.]+)$", p.lower())
                if not m:
                    errors.append((ln, f"band '{p}' should look like 'front 5.10' (names: front, middle, passage, back)"))
                    continue
                bands.append((m.group(1), float(m.group(2))))
            names = [b for b, _ in bands]
            if len(set(names)) != len(names) or not names or names[0] != "front" or names[-1] != "back":
                errors.append((ln, "bands must start with 'front', end with 'back' and not repeat"))
            bands_ln = ln
        elif low.startswith("balconies"):
            balconies = "no" not in low
        elif low.startswith("floor"):
            m = re.match(r"floor\s+(\d+)$", low)
            if not m:
                errors.append((ln, "write a floor heading as: floor 0"))
                continue
            cur = int(m.group(1))
            floors[cur] = {}
        elif ":" in line:
            if cur is None:
                errors.append((ln, "put rows under a 'floor 0' heading"))
                continue
            band, rest = line.split(":", 1)
            band = band.strip().lower()
            if band not in BAND_NAMES:
                errors.append((ln, f"unknown band '{band}' - use front, middle, passage or back"))
                continue
            items = []
            for part in rest.split("|"):
                part = part.strip()
                if not part:
                    continue
                # a width needs a decimal point or an 'm' ("3.00", "3m"), so "Bedroom 2" stays a name
                m = re.match(r"^(.*?)\s+(\d+\.\d+|\d+(?:\.\d+)?\s*m)$", part)
                if m:
                    name, width = m.group(1).strip(), float(m.group(2).rstrip("m ").strip())
                else:
                    name, width = part, None
                if not name:
                    errors.append((ln, f"room '{part}' has no name"))
                    continue
                if width is not None and not (0.6 <= width <= 15):
                    errors.append((ln, f"{name}: width {width} m is out of range (0.6 - 15 m)"))
                items.append(dict(name=name[:40], kind=kind_of(name), width=width))
            floors[cur][band] = (items, ln)
        else:
            errors.append((ln, f"cannot read '{line[:40]}'"))
    if size is None:
        errors.append((0, "missing 'size W x D' line"))
    if not bands:
        errors.append((0, "missing 'bands: front …, back …' line"))
    if errors:
        raise PlanError(errors)
    B, L, size_ln = size
    Bmax, Lmax, sb, _ = _footprint(brief)
    Bmax = brief.width_m - sb["left"] - sb["right"]
    if B > Bmax + 0.01:
        errors.append((size_ln, f"width {B:.2f} m is more than the {Bmax:.2f} m allowed inside the setbacks"))
    if L > Lmax + 0.01:
        errors.append((size_ln, f"depth {L:.2f} m is more than the {Lmax:.2f} m allowed by setbacks/coverage/FAR"))
    if abs(sum(d for _, d in bands) - L) > 0.05:
        errors.append((bands_ln, f"bands add up to {sum(d for _, d in bands):.2f} m but the depth is {L:.2f} m"))
    if sorted(floors) != list(range(brief.floors)):
        errors.append((0, f"the plan needs floors 0 to {brief.floors - 1} (the brief has {brief.floors} floor(s))"))
    if errors:
        raise PlanError(errors)
    # internal band ids keep the generator's meaning (R0 = front, P = passage)
    names = [b for b, _ in bands]
    ids = {}
    k = 0
    for b in names:
        if b == "passage":
            ids[b] = "P"
        else:
            ids[b] = f"R{k}"
            k += 1
    if "middle" not in names:
        ids["back"] = "R1"
    v0, acc = {}, 0.0
    for b, d in bands:
        v0[b] = acc
        acc += d
    depth_of = dict(bands)
    rooms: list[Room] = []
    stair_pos = {}
    per_floor = []
    for lv in range(brief.floors):
        rows = floors[lv]
        beds = 0
        for b in names:
            if b not in rows:
                if b == "passage":
                    rows[b] = ([dict(name="Passage", kind="Passage", width=None)], 0)
                else:
                    errors.append((0, f"floor {lv} has no '{b}' row"))
                    continue
            items, ln = rows[b]
            if not items:
                errors.append((ln, "a row needs at least one room"))
                continue
            fixed = sum(i["width"] for i in items if i["width"] is not None)
            flex = [i for i in items if i["width"] is None]
            rest = B - fixed
            if not flex:
                if abs(rest) > 0.05:
                    errors.append((ln, f"widths add up to {fixed:.2f} m but the house is {B:.2f} m wide - leave one width out"))
                    continue
                items[-1]["width"] += rest
            else:
                tw = sum(WEIGHT.get(i["kind"], 1.0) for i in flex)
                for i in flex:
                    i["width"] = rest * WEIGHT.get(i["kind"], 1.0) / tw
                short = [i for i in flex if i["width"] < MIN_W.get(i["kind"], 1.0) - 1e-6]
                if rest <= 0 or short:
                    errors.append((ln, f"no space left for {', '.join(i['name'] for i in (short or flex))} "
                                       f"({rest:.2f} m left) - reduce the other widths"))
                    continue
            u = 0.0
            row_rooms = []
            for it in items:
                r = Room(it["name"], it["kind"], lv, u, v0[b], it["width"], depth_of[b], ids[b])
                row_rooms.append(r)
                u += it["width"]
                if it["kind"] == "Stair":
                    stair_pos.setdefault(round(r.u, 2), []).append(lv)
                if it["kind"] == "Bedroom":
                    beds += 1
            # attach baths to a neighbouring bedroom
            taken = set()
            for i, r in enumerate(row_rooms):
                if r.kind != "Bath":
                    continue
                for j in (i - 1, i + 1):
                    if 0 <= j < len(row_rooms) and row_rooms[j].kind == "Bedroom" and j not in taken:
                        r.owner = id(row_rooms[j])
                        taken.add(j)
                        break
                if r.owner is None:
                    r.kind = "Common bath"
            rooms += row_rooms
        per_floor.append(beds)
    if brief.floors > 1 and not errors:
        stairs = [r for r in rooms if r.kind == "Stair"]
        spots = {(round(r.u, 2), round(r.v, 2), round(r.w, 2)) for r in stairs}
        if len(stairs) != brief.floors or len(spots) != 1:
            errors.append((0, "a G+ house needs exactly one Stair per floor, in the same place and width on every floor"))
    if errors:
        raise PlanError(errors)
    _derive(rooms, ids, depth_of, balconies)
    for i, r in enumerate(rooms):
        r.id = i
    by_py = {id(r): r.id for r in rooms}
    for r in rooms:
        if r.owner is not None:
            r.owner = by_py[r.owner]
    depth = {ids[b]: d for b, d in bands if b != "passage"}
    built = dict(rooms=rooms, B=B, L=L, sb=sb, notes=["Custom plan edited by the user"], depth=depth,
                 per_floor=per_floor, dropped=[])
    var = CustomVariant(text, any(r.kind == "Parking" for r in rooms))
    return var, built


def _derive(rooms, ids, depth_of, balconies):
    front = ids["front"]
    extra = []
    for r in rooms:
        if r.kind == "Bath" and r.owner is not None and r.d >= BATH_D + 1.2:
            dress_d = r.d - BATH_D
            if r.band == front:
                dress = Room("Dress", "Dress", r.level, r.u, r.v + BATH_D, r.w, dress_d, r.band)
            else:
                dress = Room("Dress", "Dress", r.level, r.u, r.v, r.w, dress_d, r.band)
                r.v += dress_d
            r.d = BATH_D
            dress.owner = r.owner
            extra.append(dress)
    if balconies and depth_of["front"] >= 4.0:
        for r in rooms:
            if r.level > 0 and r.band == front and r.kind in ("Bedroom", "Study", "Family lounge"):
                bal = Room("Balcony", "Balcony", r.level, r.u, r.v, r.w, BALCONY_D, r.band)
                bal.owner = id(r)
                r.v += BALCONY_D
                r.d -= BALCONY_D
                extra.append(bal)
    rooms += extra


def build(brief: Brief, text: str) -> dict:
    if len(text) > 20000:
        raise PlanError([(0, "plan text is too long")])
    var, built = parse(text, brief)
    try:
        s = _finish(brief, var, built, full=True)
    except Infeasible as e:
        raise PlanError([(0, str(e))])
    from .furniture import layout as furnish
    s["plan_text"] = text
    s["custom"] = True
    s["furniture"] = furnish(s)
    return s
