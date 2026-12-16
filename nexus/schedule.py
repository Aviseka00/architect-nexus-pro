"""4D construction schedule: tasks with quantity-based durations and dependencies,
linked to the 3D model elements through a `phase` code.

Productivity rates are typical for a small-house contractor crew in India and are
indicative only. Formwork striking times follow IS 456 Table 11 (OPC):
slab props 7 days (spans up to 4.5 m), beam props 14 days (spans up to 6 m).
"""
from __future__ import annotations

import math
from datetime import date, timedelta

# crew productivity (per working day)
RATE = dict(excavation_m3=12.0, masonry_m3=1.6, plaster_m2=30.0, flooring_m2=12.0, paint_m2=60.0)


def phase_of(el: dict, floors: int) -> str:
    k, lv = el["kind"], el.get("level", 0)
    if k == "footing":
        return "F"
    if k == "plinth":
        return "P"
    if k == "column":
        return "P" if lv == 0 else f"C{lv}"
    if k == "beam":
        return "P" if lv == 0 else f"S{lv}"
    if k == "slab":
        return f"S{lv}"
    if k in ("wall", "parapet"):
        return f"M{lv}"
    if k in ("door", "glass"):
        return "DW"
    if k == "floor":
        return "FL"
    return "X"


def build(brief, scheme, struct, cost, start: date | None = None) -> dict:
    F = brief.floors
    q = {it["key"]: it["qty"] for it in cost["items"]}
    walls_per_storey = (q.get("masonry_230", 0) + q.get("masonry_115", 0) * 0.115) / max(F, 1)
    tasks = []

    def add(tid, name, days, after=(), lag=0, phase=None, group="Structure"):
        tasks.append(dict(id=tid, name=name, days=max(1, int(math.ceil(days))), after=list(after), lag=lag,
                          phase=phase, group=group))

    add("SP", "Site clearing, setting out, soil test", 4, group="Preparation")
    add("EX", "Excavation for footings", q.get("excavation", 20) / RATE["excavation_m3"], ["SP"], group="Substructure")
    add("F", f"Footings: PCC, reinforcement, concrete ({len(struct['footings'])} nos)", 4 + 0.25 * len(struct["footings"]),
        ["EX"], phase="F", group="Substructure")
    add("P", "Column stubs, plinth beams, plinth filling and PCC", 8, ["F"], lag=3, phase="P", group="Substructure")
    prev = "P"
    for k in range(1, F + 1):
        add(f"C{k}", f"Level {k - 1} columns: rebar, shuttering, concrete", 4, [prev], lag=1 if k == 1 else 7, phase=f"C{k}")
        add(f"S{k}", f"{'Roof' if k == F else f'Level {k}'} beams and slab: shuttering, rebar, concrete",
            6 + 0.03 * scheme["footprint"]["w"] * scheme["footprint"]["d"], [f"C{k}"], lag=1, phase=f"S{k}")
        add(f"K{k}", f"Curing; slab props stay 7 days, beam props 14 days (IS 456 Table 11)", 14, [f"S{k}"], group="Curing")
        prev = f"S{k}"
    for k in range(F):
        add(f"M{k}", f"Level {k} brick/block masonry", walls_per_storey / RATE["masonry_m3"],
            [f"K{k + 1}"] if k + 1 <= F else [f"S{F}"], phase=f"M{k}", group="Masonry")
    add("WP", "Terrace waterproofing and parapet", 5, [f"K{F}"], group="Finishes")
    last_m = f"M{F - 1}"
    add("MEP", "Electrical conduits and plumbing rough-in", 6 + 3 * F, [last_m], group="Services")
    add("PL", "Internal and external plastering", (q.get("plaster_int", 200) + q.get("plaster_ext", 100)) / RATE["plaster_m2"],
        ["MEP"], group="Finishes")
    add("DW", "Door and window frames, shutters, glazing", 6 + F * 2, ["PL"], phase="DW", group="Finishes")
    add("FL", "Flooring, wall tiles, kitchen platform", (q.get("flooring", 100) + q.get("wall_tiles", 50)) / RATE["flooring_m2"],
        ["PL"], phase="FL", group="Finishes")
    add("PT", "Painting (putty, primer, two coats)", (q.get("paint_int", 300) + q.get("paint_ext", 100)) / RATE["paint_m2"],
        ["FL", "DW"], group="Finishes")
    add("FX", "Electrical and sanitary fixtures, testing", 6, ["PT"], group="Services")
    add("HO", "Cleaning, snag list, handover", 3, ["FX", "WP"], group="Handover")

    by = {t["id"]: t for t in tasks}
    for t in tasks:     # forward pass (task list is already topologically ordered)
        t["start"] = max([by[a]["end"] for a in t["after"]] + [0]) + t["lag"]
        t["end"] = t["start"] + t["days"]
    # every working day counts; add Sundays off when converting to dates
    start = start or date.today()

    def to_date(d):
        """Working day d (0-based) -> calendar date, Sundays off."""
        cur = start
        while cur.weekday() == 6:
            cur += timedelta(days=1)
        for _ in range(int(d)):
            cur += timedelta(days=1)
            while cur.weekday() == 6:
                cur += timedelta(days=1)
        return cur
    total = max(t["end"] for t in tasks)
    for t in tasks:
        t["start_date"] = to_date(t["start"]).isoformat()
        t["end_date"] = to_date(max(t["end"] - 1, t["start"])).isoformat()
    crit = _critical(tasks, by, total)
    for t in tasks:
        t["critical"] = t["id"] in crit
    return dict(tasks=tasks, working_days=total, start=start.isoformat(), finish=to_date(total).isoformat(),
                months=round(total * 7 / 6 / 30.4, 1),
                note="Indicative 6-day-week programme for a single contractor crew; monsoon, approvals and material "
                     "lead times are not included.")


def _critical(tasks, by, total):
    succ = {t["id"]: [] for t in tasks}
    for t in tasks:
        for a in t["after"]:
            succ[a].append(t["id"])
    late = {}
    for t in reversed(tasks):
        lf = min([late[s] - by[s]["days"] - by[s]["lag"] for s in succ[t["id"]]] + [total])
        late[t["id"]] = lf
    return {t["id"] for t in tasks if abs(late[t["id"]] - t["end"]) < 1e-9}
