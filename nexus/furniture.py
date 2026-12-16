"""Automatic furniture layout: places typical Indian-home furniture in every room,
backed against walls, clear of door swings and of each other.

Each item: dict(type, room, level, x, y, w, d, h, face) in global metres; (x, y, w, d)
is the plan footprint, `face` is the compass side the front of the item looks at
(N, S, E, W), so a bed's headboard is on the opposite side.
"""
from __future__ import annotations

EPS = 1e-6
CLEAR = 0.05   # gap to walls


def _rect_overlap(a, b, m=0.0):
    return (a[0] < b[0] + b[2] + m and b[0] < a[0] + a[2] + m and a[1] < b[1] + b[3] + m and b[1] < a[1] + a[3] + m)


def _door_zones(room, doors):
    """Square keep-clear zones in front of every door/arch of a room."""
    zones = []
    x0, y0, x1, y1 = room["x"], room["y"], room["x"] + room["w"], room["y"] + room["d"]
    for d in doors:
        if room["id"] not in d["rooms"] and not (d.get("main") and room["id"] == d["rooms"][0]):
            continue
        (ax, ay), (bx, by) = d["a"], d["b"]
        w = max(abs(bx - ax), abs(by - ay)) + 0.15
        cx, cy = (ax + bx) / 2, (ay + by) / 2
        if abs(ay - by) < EPS:                       # horizontal door line
            if abs(ay - y0) < 0.02:
                zones.append((cx - w / 2, y0, w, w))
            elif abs(ay - y1) < 0.02:
                zones.append((cx - w / 2, y1 - w, w, w))
        else:
            if abs(ax - x0) < 0.02:
                zones.append((x0, cy - w / 2, w, w))
            elif abs(ax - x1) < 0.02:
                zones.append((x1 - w, cy - w / 2, w, w))
    return zones


class _Room:
    def __init__(self, room, doors):
        self.r = room
        self.x0, self.y0 = room["x"] + CLEAR, room["y"] + CLEAR
        self.x1, self.y1 = room["x"] + room["w"] - CLEAR, room["y"] + room["d"] - CLEAR
        self.blocked = _door_zones(room, doors)
        self.items = []

    def free(self, rect):
        x, y, w, d = rect
        if x < self.x0 - EPS or y < self.y0 - EPS or x + w > self.x1 + EPS or y + d > self.y1 + EPS:
            return False
        return not any(_rect_overlap(rect, z) for z in self.blocked) and not any(
            _rect_overlap(rect, (i["x"], i["y"], i["w"], i["d"])) for i in self.items)

    def walls(self):
        """Walls ordered longest first: (side, length)."""
        W, D = self.x1 - self.x0, self.y1 - self.y0
        return sorted([("S", W), ("N", W), ("W", D), ("E", D)], key=lambda s: -s[1])

    def against(self, side, along, depth, pos=0.5):
        """Footprint of an item backed against wall `side` at fraction `pos` along it."""
        if side in ("S", "N"):
            x = self.x0 + (self.x1 - self.x0 - along) * pos
            y = self.y0 if side == "S" else self.y1 - depth
            return (x, y, along, depth)
        y = self.y0 + (self.y1 - self.y0 - along) * pos
        x = self.x0 if side == "W" else self.x1 - depth
        return (x, y, depth, along)

    def add(self, typ, rect, h, face, **kw):
        it = dict(type=typ, room=self.r["id"], level=self.r["level"], x=round(rect[0], 3), y=round(rect[1], 3),
                  w=round(rect[2], 3), d=round(rect[3], 3), h=h, face=face, **kw)
        self.items.append(it)
        return it

    def place(self, typ, along, depth, h, sides=None, positions=(0.5, 0.0, 1.0, 0.25, 0.75), **kw):
        opp = {"S": "N", "N": "S", "E": "W", "W": "E"}
        for side, _ in (sides or self.walls()):
            for pos in positions:
                rect = self.against(side, along, depth, pos)
                if self.free(rect):
                    return self.add(typ, rect, h, opp[side], wall=side, **kw)
        return None

    def centre(self, typ, w, d, h, region=None, face="N", margin=0.6):
        """Free spot near the middle of `region`, keeping `margin` around it for chairs."""
        x0, y0, x1, y1 = region or (self.x0, self.y0, self.x1, self.y1)
        cx, cy = (x0 + x1 - w) / 2, (y0 + y1 - d) / 2
        for dx in (0, -0.3, 0.3, -0.6, 0.6):
            for dy in (0, -0.3, 0.3, -0.6, 0.6):
                rect = (cx + dx, cy + dy, w, d)
                grown = (rect[0] - margin, rect[1] - margin, w + 2 * margin, d + 2 * margin)
                if self.free(rect) and _inside(grown, (x0 - 0.06, y0 - 0.06, x1 + 0.06, y1 + 0.06)) and not any(
                        _rect_overlap(grown, (i["x"], i["y"], i["w"], i["d"])) for i in self.items):
                    return self.add(typ, rect, h, face)
        return None


def _front_of(it, gap, w, d):
    """Rectangle of size w x d placed `gap` in front of item `it`."""
    cx, cy = it["x"] + it["w"] / 2, it["y"] + it["d"] / 2
    f = it["face"]
    if f == "N":
        return (cx - w / 2, it["y"] + it["d"] + gap, w, d)
    if f == "S":
        return (cx - w / 2, it["y"] - gap - d, w, d)
    if f == "E":
        return (it["x"] + it["w"] + gap, cy - d / 2, w, d)
    return (it["x"] - gap - w, cy - d / 2, w, d)


def _flip(face):
    return {"N": "S", "S": "N", "E": "W", "W": "E"}[face]


def layout(scheme: dict) -> list[dict]:
    out = []
    doors = scheme["doors"]
    for r in scheme["rooms"]:
        R = _Room(r, doors)
        k, name = r["kind"], r["name"].lower()
        short = min(r["w"], r["d"])
        if k == "Bedroom":
            bw = 1.8 if "master" in name and short >= 3.3 else 1.5 if short >= 2.9 else 1.2
            bed = R.place("bed", bw, 2.0, 0.55)
            if bed:
                for off in (-1, 1):            # bedside tables
                    cx = bed["x"] + bed["w"] / 2 if bed["face"] in "NS" else None
                    if bed["face"] in "NS":
                        rect = (bed["x"] - 0.5 if off < 0 else bed["x"] + bed["w"] + 0.05, bed["y"] + (0 if bed["face"] == "N" else bed["d"] - 0.45), 0.45, 0.45)
                    else:
                        rect = (bed["x"] + (0 if bed["face"] == "E" else bed["w"] - 0.45), bed["y"] - 0.5 if off < 0 else bed["y"] + bed["d"] + 0.05, 0.45, 0.45)
                    if R.free(rect):
                        R.add("nightstand", rect, 0.5, bed["face"])
            R.place("wardrobe", min(1.8, max(r["w"], r["d"]) * 0.45), 0.6, 2.1)
            if short >= 3.2:
                R.place("dresser", 1.0, 0.45, 0.8)
        elif k in ("Living", "Family lounge"):
            dining = "dining" in name
            region = None
            if dining:                           # living half and dining half along the long side
                if r["w"] >= r["d"]:
                    mid = r["x"] + r["w"] * 0.5
                    region_l = (R.x0, R.y0, mid, R.y1)
                    region_d = (mid, R.y0, R.x1, R.y1)
                else:
                    mid = r["y"] + r["d"] * 0.5
                    region_l = (R.x0, R.y0, R.x1, mid)
                    region_d = (R.x0, mid, R.x1, R.y1)
            sofa_w = 2.1 if short >= 3.4 else 1.7
            sofa = None
            for side, _ in R.walls():
                for pos in (0.5, 0.15, 0.85):
                    rect = R.against(side, sofa_w, 0.85, pos)
                    if dining and not _inside(rect, region_l):
                        continue
                    if R.free(rect):
                        sofa = R.add("sofa", rect, 0.8, _flip(side), wall=side)
                        break
                if sofa:
                    break
            if sofa:
                ct = _front_of(sofa, 0.4, 1.0 if sofa["face"] in "NS" else 0.55, 0.55 if sofa["face"] in "NS" else 1.0)
                if R.free(ct):
                    R.add("coffee_table", ct, 0.4, sofa["face"])
                tv_side = sofa["face"]           # TV on the wall the sofa looks at
                R.place("tv_unit", 1.6, 0.42, 0.5, sides=[(tv_side, 0)])
            if dining:
                _dining(R, region_d, 4)
            if r["kind"] == "Living" and short >= 3.5 and not dining:
                R.place("armchair", 0.8, 0.8, 0.8)
        elif k == "Dining":
            _dining(R, None, 6 if short >= 3.2 else 4)
        elif k == "Kitchen":
            walls = R.walls()
            ctr = None
            for L_ in (min(walls[0][1] - 0.1, 3.6), 2.4, 1.8, 1.2):
                ctr = R.place("counter", L_, 0.6, 0.9, sides=walls)
                if ctr:
                    break
            if ctr:
                ctr["features"] = ["sink", "hob"]
            R.place("fridge", 0.7, 0.7, 1.8)
            if short >= 2.6:
                R.place("counter", min(walls[2][1] - 0.7, 2.0), 0.6, 0.9, sides=walls[2:])
        elif k in ("Bath", "Common bath"):
            R.place("shower", 0.9, 0.9, 0.05, positions=(0.0, 1.0))
            R.place("wc", 0.4, 0.7, 0.4)
            R.place("basin", 0.5, 0.42, 0.85)
        elif k == "Parking":
            car_w, car_l, bay = 1.8, 4.4, 2.6
            along_x = r["w"] >= r["d"] * 0.9 and r["w"] >= 2 * bay   # several bays side by side along x
            n = max(1, min(2, int((r["w"] if r["d"] >= car_l else r["d"]) / bay)))
            for i in range(n):
                if r["d"] >= car_l + 0.2:        # cars point along y
                    slot = r["w"] / n
                    rect = (r["x"] + slot * i + (slot - car_w) / 2, r["y"] + (r["d"] - car_l) / 2, car_w, car_l)
                    face = "N"
                else:
                    slot = r["d"] / n
                    rect = (r["x"] + (r["w"] - car_l) / 2, r["y"] + slot * i + (slot - car_w) / 2, car_l, car_w)
                    face = "E"
                if rect[2] <= r["w"] + EPS and rect[3] <= r["d"] + EPS:
                    R.add("car", rect, 1.45, face)
        elif k == "Puja":
            R.place("mandir", min(0.9, short - 0.2), 0.45, 1.6)
        elif k == "Study":
            desk = R.place("desk", 1.2, 0.6, 0.75)
            if desk:
                ch = _front_of(desk, 0.05, 0.5, 0.5)
                if R.free(ch):
                    R.add("chair", ch, 0.9, _flip(desk["face"]))
            R.place("bookshelf", 0.9, 0.35, 1.8)
            if short >= 2.8:
                R.place("bed", 1.0, 1.9, 0.45)
        elif k == "Utility":
            R.place("washer", 0.6, 0.6, 0.85)
            R.place("sink_unit", 0.6, 0.5, 0.85)
        elif k == "Dress":
            R.place("wardrobe", min(max(r["w"], r["d"]) - 0.2, 2.4), 0.6, 2.1)
        elif k == "Balcony":
            R.place("planter", min(max(r["w"], r["d"]) * 0.5, 2.0), 0.3, 0.5)
            R.place("chair", 0.55, 0.55, 0.85)
            R.place("chair", 0.55, 0.55, 0.85)
        elif k == "Stair":
            out.append(_stair(r))
        out += R.items
    return [i for i in out if i]


def _inside(rect, region):
    x, y, w, d = rect
    return x >= region[0] - EPS and y >= region[1] - EPS and x + w <= region[2] + EPS and y + d <= region[3] + EPS


def _dining(R, region, seats):
    x0, y0, x1, y1 = region or (R.x0, R.y0, R.x1, R.y1)
    long_x = (x1 - x0) >= (y1 - y0)
    table = None
    for tw, td in ([(1.4, 0.9)] if seats >= 6 else []) + [(1.1, 0.8), (0.9, 0.8)]:
        if not long_x:
            tw, td = td, tw
        for margin in (0.6, 0.45):
            table = R.centre("dining_table", tw, td, 0.75, (x0, y0, x1, y1), margin=margin)
            if table:
                break
        if table:
            break
    if not table:
        return
    cx, cy = table["x"] + tw / 2, table["y"] + td / 2
    spots = []
    if long_x:
        n = 3 if seats >= 6 else 2
        for i in range(n):
            px = table["x"] + tw * (i + 0.5) / n - 0.22
            spots += [((px, table["y"] - 0.5, 0.45, 0.45), "N"), ((px, table["y"] + td + 0.05, 0.45, 0.45), "S")]
    else:
        n = 3 if seats >= 6 else 2
        for i in range(n):
            py = table["y"] + td * (i + 0.5) / n - 0.22
            spots += [((table["x"] - 0.5, py, 0.45, 0.45), "E"), ((table["x"] + tw + 0.05, py, 0.45, 0.45), "W")]
    for rect, face in spots:
        if R.free(rect):
            R.add("chair", rect, 0.9, face)


def _stair(r):
    """Dog-legged stair: two flights side by side with a landing at the far end."""
    long_x = r["w"] >= r["d"]
    return dict(type="stair", room=r["id"], level=r["level"], x=r["x"], y=r["y"], w=r["w"], d=r["d"], h=0,
                face="E" if long_x else "N", long_x=long_x)
