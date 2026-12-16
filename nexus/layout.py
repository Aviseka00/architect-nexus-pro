"""Layout engine: turns a Brief into ranked, code-checked floor plans.

The house is planned in *local* coordinates (u along the road frontage, v away
from the road) as horizontal bands that are identical on every floor, so walls,
the stair and the structural grid stack:

    R0  front band   - living / parking / puja (ground), bedrooms + balcony (upper)
    R1  hub band     - stair, dining, kitchen (ground), stair + family lounge (upper)
    P   passage      - 1.05 m corridor serving the rear band
    R2  rear band    - bedrooms with attached baths, common bath, utility

Many variants (mirroring, room orders, band proportions, bedroom split per
floor) are generated, checked for NBC minimum sizes and door access, scored for
Vastu and space quality, and the best distinct ones are returned. Finally the
plan is rotated into real compass coordinates (x = East, y = North) using the
road-facing side, so Vastu is evaluated on true directions.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field

from .brief import Brief
from .codes import CIRCULATION, OPEN_SPACES, ROOM_CATEGORY, ROOM_MINIMUMS

PASSAGE = 1.05
STAIR_W = 2.0      # two 0.9 m flights + 0.1 m gap + finishes
STAIR_L = 3.4      # 8 treads x 250 mm + 1.0 m mid landing + nosing
BATH_W = 1.6
BATH_D = 2.4       # 1.2 m x 2.4 m = 2.88 m2 >= NBC 2.8 m2 for bath + WC
PARK_W = 2.75
PARK_D = 5.0
BALCONY_D = 1.0
MAX_HOUSE_W = 15.0
MAX_BAND = {"R0": 6.0, "R2": 5.2, "R1": 5.0}
MIN_BAND = {"R0": 3.0, "R1": 3.0, "R2": 3.0}

MIN_W = {  # practical minimum widths (>= NBC) for flexible rooms
    "Living": 3.0, "Dining": 2.4, "Kitchen": 1.9, "Bedroom": 2.6, "Family lounge": 2.1,
    "Study": 2.1, "Utility": 1.0, "Store": 1.0, "Bath": 1.2, "Common bath": 1.2, "Puja": 1.2,
}
MAX_W = {"Bath": 1.8, "Common bath": 1.8, "Puja": 2.0, "Utility": 2.0, "Kitchen": 4.2, "Bedroom": 4.8,
         "Study": 3.6, "Dining": 5.0, "Living": 7.5, "Family lounge": 6.0}
WEIGHT = {"Living": 1.6, "Dining": 1.1, "Kitchen": 0.9, "Bedroom": 1.3, "Family lounge": 1.2,
          "Study": 0.8, "Utility": 0.3, "Store": 0.3, "Bath": 0.35, "Common bath": 0.3, "Puja": 0.3}
FIXED_W = {"Stair": STAIR_W}
# lower number = dropped first when a row does not fit
OPTIONAL = {"Utility": 1, "Study": 2, "Family lounge": 2.5, "Common bath": 3, "Puja": 4}

# Vastu preferences on a 3x3 grid of the house footprint.
VASTU = {
    "Master bedroom": ({"SW": 1.0, "S": .75, "W": .75}, {"NE": 0.0, "SE": .2, "C": .2}),
    "Bedroom": ({"SW": .8, "S": .8, "W": .8, "NW": .75}, {"NE": .2, "SE": .35}),
    "Kitchen": ({"SE": 1.0, "NW": .75, "E": .6}, {"NE": 0.0, "SW": .1, "N": .25, "C": .1}),
    "Puja": ({"NE": 1.0, "E": .8, "N": .8}, {"S": .1, "SW": 0.0, "SE": .2, "W": .3}),
    "Living": ({"N": 1.0, "E": 1.0, "NE": 1.0, "NW": .75}, {"SW": .2}),
    "Stair": ({"SW": 1.0, "S": .9, "W": .9, "SE": .6, "NW": .6}, {"NE": 0.0, "C": 0.0}),
    "Bath": ({"NW": 1.0, "W": .8, "S": .7}, {"NE": 0.0, "SW": .2, "C": 0.0}),
    "Common bath": ({"NW": 1.0, "W": .8, "S": .7}, {"NE": 0.0, "SW": .2, "C": 0.0}),
}
VASTU_WEIGHT = {"Master bedroom": 3, "Kitchen": 3, "Puja": 2, "Stair": 2, "Living": 1.5,
                "Bedroom": .5, "Bath": .5, "Common bath": .5}


@dataclass
class Room:
    name: str
    kind: str
    level: int
    u: float
    v: float
    w: float
    d: float
    band: str
    owner: int | None = None   # index of bedroom that an attached bath/dress/balcony belongs to
    id: int = -1
    # filled after transform
    x: float = 0.0
    y: float = 0.0
    gw: float = 0.0
    gd: float = 0.0
    zone: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def area(self):
        return self.w * self.d


class Infeasible(Exception):
    pass


# ---------------------------------------------------------------------------
def _alloc(items, width, dropped):
    """Split `width` among row items (fixed widths, or min/max/weight water-filling).

    Optional rooms are dropped (lowest priority first) until the row fits; the
    names of dropped rooms are appended to `dropped`.
    """
    items[:] = list(items)
    while True:
        fixed = sum(i["fixed"] for i in items if i["fixed"])
        flex = [i for i in items if not i["fixed"]]
        rest = width - fixed
        if rest + 1e-9 >= sum(i["minw"] for i in flex) and (flex or rest > -1e-9):
            break
        opts = [i for i in items if i["kind"] in OPTIONAL and not i.get("required")]
        if not opts:
            raise Infeasible("row too narrow")
        worst = min(opts, key=lambda i: OPTIONAL[i["kind"]])
        items.remove(worst)
        dropped.append(worst["name"])
    if not flex:
        items[-1] = dict(items[-1], fixed=items[-1]["fixed"] + rest)
        return [i["fixed"] for i in items]
    caps = [i["maxw"] for i in flex]
    if sum(caps) < rest:      # everything capped: let all rooms grow past their caps
        caps = [math.inf] * len(flex)
    # water-filling between per-room min and max widths
    out = [None] * len(flex)
    free = list(range(len(flex)))
    remaining = rest
    while free:
        tw = sum(flex[k]["weight"] for k in free)
        t = remaining / tw
        clamped = False
        for k in list(free):
            want = t * flex[k]["weight"]
            if want < flex[k]["minw"]:
                out[k] = flex[k]["minw"]
            elif want > caps[k]:
                out[k] = caps[k]
            else:
                continue
            remaining -= out[k]
            free.remove(k)
            clamped = True
        if not clamped:
            for k in free:
                out[k] = t * flex[k]["weight"]
            break
    fw = {id(i): w for i, w in zip(flex, out)}
    return [i["fixed"] if i["fixed"] else fw[id(i)] for i in items]


def _item(kind, name=None, **kw):
    fixed = kw.pop("fixed", FIXED_W.get(kind))
    return dict(kind=kind, name=name or kind, fixed=fixed, minw=MIN_W.get(kind, 1.0),
                maxw=MAX_W.get(kind, math.inf), weight=WEIGHT.get(kind, 1.0), **kw)


def _bed_pairs(n, reverse=False, baths=None):
    """n bedrooms; the first `baths` of them get an attached bath beside them."""
    baths = n if baths is None else baths
    out = []
    for i in range(n):
        pair = [_item("Bedroom", pair=i)] + ([_item("Bath", pair=i)] if i < baths else [])
        if (i % 2 == 1) != reverse:
            pair.reverse()
        out += pair
    return out


@dataclass
class Variant:
    template: int      # 4: front/hub/passage/rear, 3: no passage, 2: front + rear, 5: front/passage/rear
    mirror: bool
    r0: int
    r1: int
    r2rev: bool
    ground_beds: int
    ratio: int
    parking: bool
    front_beds: int = 0   # ground bedrooms placed beside the living room
    ensuite: bool = True  # False: one attached bath per floor, others share a common bath

    def sig(self):
        return (f"t{self.template}-m{int(self.mirror)}-a{self.r0}-b{self.r1}-c{int(self.r2rev)}"
                f"-g{self.ground_beds}-r{self.ratio}-p{int(self.parking)}-f{self.front_beds}-e{int(self.ensuite)}")


RATIOS = [(1.0, 0.9, 1.0), (1.2, 0.8, 1.0), (0.9, 1.0, 1.15)]
BANDS = {4: ["R0", "R1", "P", "R2"], 3: ["R0", "R1", "R2"], 2: ["R0", "R1"], 5: ["R0", "P", "R1"]}


def _program(brief: Brief, var: Variant):
    """Return ({level: {band: [items]}}, bedrooms per floor)."""
    F, N, t = brief.floors, brief.bedrooms, var.template
    has_stair = F > 1
    g = N if F == 1 else var.ground_beds
    per_floor = [0] * F
    per_floor[0] = g
    for k in range(N - g):
        per_floor[1 + (k % (F - 1))] += 1
    compact = t in (2, 5)

    def split(front, rear, rev_front, rev_rear):
        """Bed/bath items for the front and rear rows of one floor (+ shared bath if needed)."""
        if var.ensuite:
            return _bed_pairs(front, rev_front), _bed_pairs(rear, rev_rear), False
        rb = min(rear, 1)
        fb_ = min(front, 1 - rb)
        need_common = (front - fb_) + (rear - rb) > 0
        return _bed_pairs(front, rev_front, fb_), _bed_pairs(rear, rev_rear, rb), need_common

    prog = {}
    living = _item("Living", name="Living / dining" if compact else "Living")
    fb = min(var.front_beds, g)
    front_items, rear_items, shared = split(fb, g - fb, True, var.r2rev)
    r0 = [living] + ([_item("Puja")] if brief.puja else []) + front_items
    if var.parking:
        park = _item("Parking", fixed=PARK_W * brief.parking)
        r0 = [park] + r0 if var.r0 == 0 else r0 + [park]
    elif var.r0 == 1:
        r0.reverse()
    stair = [_item("Stair")] if has_stair else []
    tail = [_item("Common bath", required=shared)] + ([] if compact else [_item("Utility")])
    if compact:
        kitchen = [_item("Kitchen")]
        body = (kitchen + rear_items if var.r1 == 0 else rear_items + kitchen) + tail
        if var.r2rev:
            body.reverse()
        prog[0] = {"R0": r0, "R1": stair + body}
    else:
        kitchen_in_r1 = var.r1 in (0, 1)
        r1 = stair + ([_item("Dining"), _item("Kitchen")] if var.r1 == 0 else
                      [_item("Kitchen"), _item("Dining")] if var.r1 == 1 else [_item("Dining")])
        r2 = [] if kitchen_in_r1 else [_item("Kitchen")]
        r2 += rear_items if rear_items else ([_item("Study", name="Guest / study")] if F > 1 else [])
        r2 += tail
        if var.r2rev:
            r2.reverse()
        prog[0] = {"R0": r0, "R1": r1, "R2": r2}
    for lvl in range(1, F):
        b = per_floor[lvl]
        rear = (b + 1) // 2
        front = b - rear
        f_items, r_items, shared = split(front, rear, var.r0 == 1, var.r2rev)
        u_r0 = f_items or [_item("Study")]
        lounge = [_item("Stair"), _item("Family lounge")]
        u_rear = r_items or ([] if compact else [_item("Study")])
        if shared:
            u_rear = u_rear + [_item("Common bath", required=True)]
        if compact:
            prog[lvl] = {"R0": u_r0, "R1": lounge + u_rear}
        else:
            prog[lvl] = {"R0": u_r0, "R1": lounge, "R2": u_rear}
    return prog, per_floor


def _footprint(brief: Brief):
    sb = brief.setbacks
    B = brief.width_m - sb["left"] - sb["right"]
    L = brief.depth_m - sb["front"] - sb["rear"]
    area = brief.width_m * brief.depth_m
    notes = []
    B = min(B, MAX_HOUSE_W)
    L = min(L, sum(MAX_BAND.values()) + PASSAGE)
    cap = min(brief.max_coverage * area, brief.max_far * area / brief.floors)
    if B * L > cap + 1e-6:
        L2 = cap / B
        notes.append(f"Footprint depth limited to {L2:.2f} m by the coverage/FAR limits")
        L = L2
    if B < 4.5 or L < 6.0:
        raise Infeasible("Buildable area after setbacks is too small for a house")
    return B, L, sb, notes


def _bands(L, var: Variant, has_stair):
    names = BANDS[var.template]
    mins = {b: MIN_BAND.get(b, PASSAGE) for b in names}
    if var.parking:
        mins["R0"] = max(mins["R0"], PARK_D)
    if has_stair:
        mins["R1"] = max(mins["R1"], STAIR_L)
    maxs = {b: MAX_BAND.get(b, PASSAGE) for b in names}
    if var.template in (2, 5):
        maxs["R1"] = MAX_BAND["R2"]
    extra = L - sum(mins.values())
    if extra < 0:
        raise Infeasible("plot too shallow")
    wts = {b: w for b, w in zip(["R0", "R1", "R2"], RATIOS[var.ratio]) if b in names}
    depth = dict(mins)
    pool, rem = dict(wts), extra
    for _ in range(4):
        if rem <= 1e-9 or not pool:
            break
        tw = sum(pool.values())
        nxt, used = {}, 0.0
        for b, wgt in pool.items():
            add = rem * wgt / tw
            take = min(add, maxs[b] - depth[b])
            depth[b] += take
            used += take
            if take >= add - 1e-9:
                nxt[b] = wgt
        rem -= used
        pool = nxt
    return depth, sum(depth.values())


def _build(brief: Brief, var: Variant):
    B, L, sb, notes = _footprint(brief)
    notes = list(notes)
    prog, per_floor = _program(brief, var)
    depth, Lused = _bands(L, var, brief.floors > 1)
    v0, acc = {}, 0.0
    for b in BANDS[var.template]:
        v0[b] = acc
        acc += depth[b]
    # do not stretch rooms across very wide plots: size the house to its rows
    needs = sorted(sum(i["fixed"] or i["maxw"] for i in items) for bands in prog.values() for items in bands.values())
    mins = max(sum(i["fixed"] or i["minw"] for i in items) for bands in prog.values() for items in bands.values())
    B = min(B, max(mins, needs[len(needs) // 2] + 1.5))
    rooms: list[Room] = []
    dropped: list[str] = []
    for lvl, bands in prog.items():
        pair_owner = {}
        for band, items in bands.items():
            items = list(items)
            widths = _alloc(items, B, dropped)
            u = 0.0
            for it, w in zip(items, widths):
                r = Room(it["name"], it["kind"], lvl, u, v0[band], w, depth[band], band)
                if "pair" in it:
                    key = (band, it["pair"])
                    if it["kind"] == "Bedroom":
                        pair_owner[key] = r
                    else:
                        r.extra["pair"] = key
                rooms.append(r)
                u += w
        if "P" in v0:
            rooms.append(Room("Passage", "Passage", lvl, 0.0, v0["P"], B, PASSAGE, "P"))
        # attach baths to their bedroom, split deep bath columns, add balconies
        for r in [r for r in rooms if r.level == lvl]:
            if r.kind == "Bath" and "pair" in r.extra:
                owner = pair_owner.get(r.extra["pair"])
                if owner is None:
                    continue
                r.owner = id(owner)
                if r.d >= BATH_D + 1.2:
                    front_side = r.band == "R0"   # bath goes to the exterior edge
                    dress_d = r.d - BATH_D
                    if front_side:
                        dress = Room("Dress", "Dress", lvl, r.u, r.v + BATH_D, r.w, dress_d, r.band)
                    else:
                        dress = Room("Dress", "Dress", lvl, r.u, r.v, r.w, dress_d, r.band)
                        r.v += dress_d
                    r.d = BATH_D
                    dress.owner = id(owner)
                    rooms.append(dress)
        if lvl > 0 and depth["R0"] >= 4.0:
            for r in [r for r in rooms if r.level == lvl and r.band == "R0" and r.kind in ("Bedroom", "Study", "Family lounge")]:
                bal = Room("Balcony", "Balcony", lvl, r.u, r.v, r.w, BALCONY_D, "R0")
                bal.owner = id(r)
                r.v += BALCONY_D
                r.d -= BALCONY_D
                rooms.append(bal)
    if dropped:
        notes.append("Left out to fit the plot: " + ", ".join(sorted(set(dropped))))
    if brief.parking and not var.parking:
        notes.append("Covered parking left out: the plot is too shallow for a 5 m car bay with this program")
    if var.mirror:
        for r in rooms:
            r.u = B - r.u - r.w
    for i, r in enumerate(rooms):
        r.id = i
    by_pyid = {id(r): r.id for r in rooms}
    for r in rooms:
        if r.owner is not None:
            r.owner = by_pyid[r.owner]
    return dict(rooms=rooms, B=B, L=Lused, sb=sb, notes=notes, depth=depth, per_floor=per_floor,
                dropped=dropped)


# --- access: doors and reachability -----------------------------------------
def _shared(a: Room, b: Room):
    """Shared edge between two rectangles in local coords: (axis, pos, lo, hi) or None."""
    eps = 1e-6
    if a.level != b.level:
        return None
    for (p1, p2, axis) in ((a.u + a.w, b.u, "u"), (b.u + b.w, a.u, "u"), (a.v + a.d, b.v, "v"), (b.v + b.d, a.v, "v")):
        if abs(p1 - p2) < eps:
            if axis == "u":
                lo, hi = max(a.v, b.v), min(a.v + a.d, b.v + b.d)
            else:
                lo, hi = max(a.u, b.u), min(a.u + a.w, b.u + b.w)
            if hi - lo > eps:
                return (axis, p1, lo, hi)
    return None


DOOR_W = {"Bath": 0.75, "Common bath": 0.75, "Dress": 0.9, "Balcony": 0.9, "Puja": 0.75, "Utility": 0.75}
DOOR_TARGETS = {
    "Bath": None, "Dress": None, "Balcony": None,           # owner room
    "Kitchen": ("Dining", "Passage", "Living"),
    "Utility": ("Kitchen", "Passage", "Dining"),
    "Stair": ("Passage", "Dining", "Living", "Family lounge"),
}


def _doors(rooms, B):
    doors, problems = [], []
    idx = {r.id: r for r in rooms}

    def add(a, b, w):
        s = _shared(a, b)
        if not s or s[3] - s[2] < w + 0.2:
            return False
        axis, pos, lo, hi = s
        # door near the passage end / centred on short overlaps
        c = (lo + hi) / 2 if hi - lo < 2.5 else lo + 0.25 + w / 2
        doors.append(dict(level=a.level, axis=axis, pos=pos, c=c, w=w, rooms=[a.id, b.id]))
        return True

    for r in rooms:
        if r.kind in ("Passage", "Parking"):
            continue
        w = DOOR_W.get(r.kind, 0.9)
        ok = False
        if r.kind in ("Bath", "Dress", "Balcony") and r.owner is not None:
            ok = add(r, idx[r.owner], w)
            if not ok and r.kind == "Dress":
                ok = any(add(r, o, w) for o in rooms if o.kind == "Bath" and o.owner == r.owner)
        elif r.kind in CIRCULATION and (r.kind != "Stair" or r.level > 0):
            ok = True  # open-plan circulation; an upper stair landing is itself a lobby
        else:
            targets = DOOR_TARGETS.get(r.kind, ("Passage", "Family lounge", "Dining", "Living"))
            if r.level > 0 and r.kind != "Stair":
                targets = tuple(targets) + ("Stair",)   # upstairs rooms may open off the stair lobby
            for t in targets:
                for o in rooms:
                    if o.kind == t and o.level == r.level and add(r, o, w):
                        ok = True
                        break
                if ok:
                    break
        if not ok:
            problems.append(r)
    # circulation spaces connect by open arches where they touch
    circ = [r for r in rooms if r.kind in CIRCULATION and (r.kind != "Stair" or r.level > 0)]
    for a, b in itertools.combinations(circ, 2):
        s = _shared(a, b)
        if s and s[3] - s[2] >= 1.0:
            axis, pos, lo, hi = s
            doors.append(dict(level=a.level, axis=axis, pos=pos, c=(lo + hi) / 2, w=min(1.5, hi - lo - 0.2), rooms=[a.id, b.id], opening=True))
    # main entrance from the road into living
    for r in rooms:
        if r.kind == "Living" and r.level == 0 and abs(r.v) < 1e-6:
            doors.append(dict(level=0, axis="v", pos=0.0, c=r.u + r.w / 2, w=1.05, rooms=[r.id, -1], main=True))
    return doors, problems


def _reachable(rooms, doors):
    adj = {r.id: set() for r in rooms}
    for d in doors:
        a, b = d["rooms"]
        if b >= 0:
            adj[a].add(b)
            adj[b].add(a)
    stairs = [r for r in rooms if r.kind == "Stair"]
    for a, b in itertools.combinations(stairs, 2):
        if abs(a.level - b.level) == 1:
            adj[a.id].add(b.id)
            adj[b.id].add(a.id)
    start = [d["rooms"][0] for d in doors if d.get("main")]
    if not start:
        return set()
    seen, stack = set(start), list(start)
    while stack:
        n = stack.pop()
        for m in adj[n]:
            if m not in seen:
                seen.add(m)
                stack.append(m)
    return seen


# --- orientation -------------------------------------------------------------
def _transform(brief: Brief, B, sb):
    Wp, Dp = brief.width_m, brief.depth_m
    f = brief.facing
    Wg, Dg = (Wp, Dp) if f in ("North", "South") else (Dp, Wp)
    ox, oy = sb["left"], sb["front"]

    def T(u, v):
        u, v = u + ox, v + oy
        if f == "South":
            return u, v
        if f == "North":
            return Wg - u, Dg - v
        if f == "East":
            return Wg - v, u
        return v, Dg - u  # West

    def rect(u, v, w, d):
        x1, y1 = T(u, v)
        x2, y2 = T(u + w, v + d)
        return min(x1, x2), min(y1, y2), abs(x2 - x1), abs(y2 - y1)

    return T, rect, Wg, Dg


def _zone(cx, cy, fx, fy, fw, fd):
    i = min(2, max(0, int(3 * (cx - fx) / fw)))
    j = min(2, max(0, int(3 * (cy - fy) / fd)))
    return [["SW", "S", "SE"], ["W", "C", "E"], ["NW", "N", "NE"]][j][i]


def _vastu(rooms, entrance_side):
    total, wsum, details = 0.0, 0.0, []
    for r in rooms:
        kind = r.name if r.name == "Master bedroom" else r.kind
        if kind not in VASTU or (kind in ("Bath", "Bedroom") and r.level > 0 and kind == "Bath"):
            continue
        good, bad = VASTU[kind]
        s = good.get(r.zone, bad.get(r.zone, 0.5))
        wt = VASTU_WEIGHT.get(kind, 0.5)
        if kind in ("Bath", "Common bath", "Bedroom"):
            wt = wt / max(1, sum(1 for o in rooms if o.kind == r.kind))
        total += s * wt
        wsum += wt
        if kind in ("Master bedroom", "Kitchen", "Puja", "Stair", "Living"):
            details.append(dict(room=r.name, level=r.level, zone=r.zone, score=round(s * 100),
                                verdict="ideal" if s >= .95 else "good" if s >= .7 else "acceptable" if s >= .45 else "avoid"))
    ent = {"North": 1.0, "East": 1.0, "West": .7, "South": .4}[entrance_side]
    details.append(dict(room="Main entrance", level=0, zone=entrance_side[0], score=round(ent * 100),
                        verdict="ideal" if ent == 1 else "acceptable", note="Fixed by the road side"))
    return (100 * total / wsum if wsum else 50.0), details


# --- NBC checks ---------------------------------------------------------------
def _exterior_edges(r, B, L, rooms):
    """Edges of r open to outside air: footprint boundary or its own balcony."""
    out = []
    if abs(r.u) < 1e-6:
        out.append(("u", 0.0, r.v, r.v + r.d))
    if abs(r.u + r.w - B) < 1e-6:
        out.append(("u", B, r.v, r.v + r.d))
    if abs(r.v) < 1e-6:
        out.append(("v", 0.0, r.u, r.u + r.w))
    if abs(r.v + r.d - L) < 1e-6:
        out.append(("v", L, r.u, r.u + r.w))
    for o in rooms:
        if o.kind == "Balcony" and o.owner == r.id:
            s = _shared(r, o)
            if s:
                out.append(s)
    return out


LIGHT_AIR = {"Living", "Dining", "Bedroom", "Kitchen", "Family lounge", "Study"}


def _nbc(rooms, B, L):
    checks, notes = [], []
    for r in rooms:
        cat = ROOM_CATEGORY.get(r.name, ROOM_CATEGORY.get(r.kind))
        if not cat:
            continue
        amin, wmin = ROOM_MINIMUMS[cat]
        least = min(r.w, r.d)
        if r.kind == "Stair":
            least = (r.w - 0.1) / 2   # flight width
        ok = r.area + 1e-6 >= amin and least + 1e-6 >= wmin
        ext = _exterior_edges(r, B, L, rooms)
        vent = bool(ext) if r.kind in LIGHT_AIR else True
        if r.kind in ("Bath", "Common bath") and not ext:
            notes.append(f"L{r.level} {r.name}: no outside wall - provide an exhaust fan and duct (NBC Part 8)")
        checks.append(dict(room=r.name, level=r.level, area_m2=round(r.area, 2), least_width_m=round(least, 2),
                           min_area_m2=amin, min_width_m=wmin, daylight=vent, ok=ok and vent))
    return checks, notes


def _space_score(rooms):
    pen, n = 0.0, 0
    ideal = {"Bedroom": (10.5, 16), "Living": (14, 28), "Kitchen": (6, 11), "Dining": (8, 16),
             "Family lounge": (8, 20)}
    for r in rooms:
        if r.kind in ideal:
            lo, hi = ideal[r.kind]
            a = r.area
            pen += 2 * max(0, lo - a) / lo + max(0, a - hi) / hi * 0.5
            ar = max(r.w, r.d) / max(1e-6, min(r.w, r.d))
            pen += max(0, ar - 1.8) * 0.4
            n += 1
    return max(0.0, 100 * (1 - pen / max(1, n)))


# --- main -----------------------------------------------------------------------
_CACHE: dict = {}


def _all(brief: Brief):
    """Score every variant (cheap) and return [(total, Variant)] best first."""
    key = brief.key()
    if key in _CACHE:
        return _CACHE[key]
    scored = []
    F, N = brief.floors, brief.bedrooms
    g_opts = [N] if F == 1 else sorted({min(N, g) for g in (1, 0, 2)})
    p_opts = (True, False) if brief.parking else (False,)
    for t, mirror, r0, r1, r2rev, g, ratio, park, fb, ens in itertools.product(
            (4, 3, 2, 5), (False, True), (0, 1), (0, 1, 2), (False, True), g_opts, range(3), p_opts, (0, 1, 2),
            (True, False)):
        if (t in (2, 5) and r1 == 2) or (fb > g) or (fb == 2 and F > 1) or (not ens and N < 2):
            continue
        var = Variant(t, mirror, r0, r1, r2rev, g, ratio, park, fb, ens)
        try:
            built = _build(brief, var)
        except Infeasible:
            continue
        scored.append((_finish(brief, var, built, full=False), var))
    if not scored:
        raise Infeasible("No layout fits this plot with the requested rooms. Try fewer bedrooms, "
                         "more floors, no parking, or smaller setbacks.")
    scored.sort(key=lambda sv: sv[0], reverse=True)
    if len(_CACHE) > 64:
        _CACHE.clear()
    _CACHE[key] = scored
    return scored


def _full(brief: Brief, var: Variant):
    from .plantext import export
    from .furniture import layout as furnish
    s = _finish(brief, var, _build(brief, var), full=True)
    s["plan_text"] = export(s)
    s["furniture"] = furnish(s)
    return s


def generate(brief: Brief, top: int = 4):
    """Best distinct schemes, ranked."""
    chosen, seen = [], set()
    for _, v in _all(brief):
        key = (v.template, v.mirror, v.r1, v.ground_beds, v.r0, v.front_beds, v.ensuite)
        if key in seen:
            continue
        seen.add(key)
        chosen.append(dict(_full(brief, v), rank=len(chosen) + 1))
        if len(chosen) == top:
            break
    return chosen


def find(brief: Brief, scheme_id: str):
    for _, v in _all(brief):
        if v.sig() == scheme_id:
            return _full(brief, v)
    raise KeyError(scheme_id)


def _finish(brief: Brief, var: Variant, built, full=True):
    rooms: list[Room] = built["rooms"]
    B, L, sb = built["B"], built["L"], built["sb"]
    T, rect, Wg, Dg = _transform(brief, B, sb)
    fx, fy, fw, fd = rect(0, 0, B, L)
    for r in rooms:
        r.x, r.y, r.gw, r.gd = rect(r.u, r.v, r.w, r.d)
        r.zone = _zone(r.x + r.gw / 2, r.y + r.gd / 2, fx, fy, fw, fd)
    # master bedroom: the bedroom with best Vastu position, then largest
    beds = [r for r in rooms if r.kind == "Bedroom"]
    if beds and getattr(var, "template", None) != "custom":     # user-named plans keep their names
        good = VASTU["Master bedroom"][0]
        m = max(beds, key=lambda r: (good.get(r.zone, 0) if brief.vastu else 0, r.area, r.level))
        m.name = "Master bedroom"
        k = 1
        for r in sorted(beds, key=lambda r: (r.level, r.id)):
            if r is not m:
                k += 1
                r.name = f"Bedroom {k}"
        for r in rooms:
            if r.owner == m.id and r.kind == "Bath":
                r.name = "Master bath"
    doors, problems = _doors(rooms, B)
    reach = _reachable(rooms, doors)
    unreachable = [r for r in rooms if r.id not in reach and r.kind not in ("Parking",)]
    checks, vent_notes = _nbc(rooms, B, L)
    vastu, vdetails = _vastu(rooms, brief.facing)
    space = _space_score(rooms)
    compliance = 100 * sum(c["ok"] for c in checks) / max(1, len(checks))
    access_ok = not unreachable and not problems
    total = (0.45 * vastu if brief.vastu else 0) + (0.55 if not brief.vastu else 0.3) * space + 0.25 * compliance
    if not access_ok:
        total -= 60
    if compliance < 100:
        total -= 25
    if brief.parking and not var.parking:
        total -= 30
    total -= 4 * len(built["dropped"])
    if not var.ensuite:
        total -= 6
    if not full:
        return total
    windows = _windows(rooms, B, L, doors)
    issues = []
    for c in checks:
        if c["ok"]:
            continue
        if not c["daylight"]:
            issues.append(f"L{c['level']} {c['room']}: no outside wall for daylight and ventilation")
        if c["area_m2"] + 1e-6 < c["min_area_m2"] or c["least_width_m"] + 1e-6 < c["min_width_m"]:
            issues.append(f"L{c['level']} {c['room']}: {c['area_m2']} m², least width {c['least_width_m']} m is below NBC minimum "
                          f"({c['min_area_m2']} m², {c['min_width_m']} m)")
    for r in sorted({r.id: r for r in problems + unreachable}.values(), key=lambda r: r.id):
        issues.append(f"L{r.level} {r.name}: no door access from circulation")
    plot_area = brief.width_m * brief.depth_m
    covered = [r for r in rooms if r.level == 0]
    builtup = sum(r.area for r in rooms)
    sid = var.sig()

    def room_json(r: Room):
        return dict(id=r.id, name=r.name, kind=r.kind, level=r.level, band=r.band, owner=r.owner,
                    x=round(r.x, 4), y=round(r.y, 4), w=round(r.gw, 4), d=round(r.gd, 4),
                    area_m2=round(r.area, 2), area_ft2=round(r.area / 0.092903, 1), zone=r.zone,
                    local=dict(u=round(r.u, 4), v=round(r.v, 4), w=round(r.w, 4), d=round(r.d, 4)))

    def door_json(d):
        if d["axis"] == "u":
            p1, p2 = T(d["pos"], d["c"] - d["w"] / 2), T(d["pos"], d["c"] + d["w"] / 2)
        else:
            p1, p2 = T(d["c"] - d["w"] / 2, d["pos"]), T(d["c"] + d["w"] / 2, d["pos"])
        return dict(level=d["level"], a=[round(p1[0], 4), round(p1[1], 4)], b=[round(p2[0], 4), round(p2[1], 4)],
                    width=round(d["w"], 3), rooms=d["rooms"], opening=d.get("opening", False), main=d.get("main", False))

    issues += vent_notes
    return dict(
        id=sid,
        variant=var.__dict__.copy(),
        facing=brief.facing,
        plot=dict(w=round(Wg, 4), d=round(Dg, 4), area_m2=round(plot_area, 2), setbacks=sb),
        footprint=dict(x=round(fx, 4), y=round(fy, 4), w=round(fw, 4), d=round(fd, 4), local_w=round(B, 4), local_d=round(L, 4)),
        bands={k: round(v, 4) for k, v in built["depth"].items()},
        floors=brief.floors,
        floor_height=brief.floor_height_m,
        bedrooms_per_floor=built["per_floor"],
        rooms=[room_json(r) for r in rooms],
        doors=[door_json(d) for d in doors],
        windows=[dict(level=w["level"], room=w["room"], a=list(map(lambda t: round(t, 4), T(*w["p1"]))),
                      b=list(map(lambda t: round(t, 4), T(*w["p2"]))), width=round(w["w"], 3), sill=w["sill"],
                      height=w["h"]) for w in windows],
        scores=dict(vastu=round(vastu, 1), space=round(space, 1), compliance=round(compliance, 1),
                    access=access_ok, total=round(total, 2)),
        vastu=vdetails,
        nbc=checks,
        issues=issues + built["notes"],
        areas=dict(plot_m2=round(plot_area, 2), ground_m2=round(sum(r.area for r in covered), 2),
                   builtup_m2=round(builtup, 2), builtup_ft2=round(builtup / 0.092903),
                   coverage=round(B * L / plot_area, 3), far=round(builtup / plot_area, 3)),
    )


def _windows(rooms, B, L, doors):
    """One window per room on its longest outside edge (a ventilator for baths)."""
    out = []
    for r in rooms:
        if r.kind in ("Passage", "Parking", "Balcony"):
            continue
        edges = _exterior_edges(r, B, L, rooms)
        if r.kind == "Living" and r.level == 0:
            edges = [e for e in edges if not (e[0] == "v" and abs(e[1]) < 1e-6)]
            if abs(r.v) < 1e-6 and r.w / 2 - 0.6 > 0.8:   # beside the main door
                edges.append(("v", 0.0, r.u, r.u + r.w / 2 - 0.6))
        if not edges:
            continue
        axis, pos, lo, hi = max(edges, key=lambda e: e[3] - e[2])
        length = hi - lo
        bathlike = r.kind in ("Bath", "Common bath", "Utility", "Dress", "Store", "Puja")
        w = min(0.6 if bathlike else 1.8, length * 0.6)
        if w < 0.45:
            continue
        c = (lo + hi) / 2
        p1, p2 = ((pos, c - w / 2), (pos, c + w / 2)) if axis == "u" else ((c - w / 2, pos), (c + w / 2, pos))
        out.append(dict(level=r.level, room=r.id, p1=p1, p2=p2, w=w,
                        sill=1.5 if bathlike else 0.9, h=0.6 if bathlike else 1.2))
    return out


def transform_for(brief: Brief):
    """Local (u, v) in the footprint -> global (x = East, y = North), metres."""
    return _transform(brief, None, brief.setbacks)[0]
