"""Bill of quantities and an indicative cost estimate.

Rates are indicative 2026 Indian market rates (material + labour, excluding GST,
approvals, design fees and furniture). Users can override any rate.
"""
from __future__ import annotations

from .geometry import walls_with_openings

RATES = {
    "excavation": ("m³", 350, 350, 350),
    "pcc": ("m³", 5200, 5200, 5200),
    "rcc": ("m³", 7200, 7400, 7800),
    "steel": ("kg", 78, 78, 80),
    "formwork": ("m²", 550, 550, 600),
    "plinth_fill": ("m³", 600, 600, 600),
    "masonry_230": ("m³", 6800, 7000, 7600),
    "masonry_115": ("m²", 850, 900, 1000),
    "plaster_int": ("m²", 300, 320, 360),
    "plaster_ext": ("m²", 400, 420, 480),
    "flooring": ("m²", 900, 1300, 3200),
    "bath_floor": ("m²", 900, 1100, 1900),
    "wall_tiles": ("m²", 950, 1300, 2800),
    "paint_int": ("m²", 160, 200, 320),
    "paint_ext": ("m²", 140, 180, 260),
    "waterproofing": ("m²", 850, 950, 1200),
    "main_door": ("nos", 18000, 35000, 90000),
    "door": ("nos", 12000, 16000, 35000),
    "bath_door": ("nos", 6000, 9000, 14000),
    "window": ("m²", 5500, 8000, 16000),
    "elec_point": ("point", 1400, 1800, 3500),
    "bath_plumbing": ("nos", 45000, 70000, 180000),
    "kitchen_plumbing": ("nos", 25000, 35000, 60000),
    "kitchen_platform": ("m", 9000, 14000, 35000),
    "tanks": ("L", 14, 14, 16),
    "stair_railing": ("m", 2500, 3500, 7000),
    "parapet_railing": ("m", 2000, 3000, 6000),
}
TIER = {"basic": 1, "standard": 2, "premium": 3}


def estimate(brief, scheme, struct, mep, overrides: dict | None = None):
    t = TIER[brief.quality]
    rates = {k: v[t] for k, v in RATES.items()}
    units = {k: v[0] for k, v in RATES.items()}
    for k, v in (overrides or {}).items():
        if k in rates and isinstance(v, (int, float)) and 0 <= v < 1e7:
            rates[k] = float(v)
    H = brief.floor_height_m
    fp = scheme["footprint"]
    rooms = scheme["rooms"]
    q = {}
    # substructure
    q["excavation"] = sum((f["size_m"] + 0.6) ** 2 * f["founding_depth_m"] for f in struct["footings"])
    q["pcc"] = sum((f["size_m"] + 0.2) ** 2 * 0.1 for f in struct["footings"]) + fp["w"] * fp["d"] * 0.1
    q["plinth_fill"] = fp["w"] * fp["d"] * 0.35
    # RCC
    slab = sum(fp["w"] * fp["d"] * struct["slabs"]["thickness_mm"] / 1000 for _ in range(brief.floors))
    stair = (brief.floors - 1) * 2 * 0.9 * 3.0 * struct["stair"]["waist_mm"] / 1000 * 1.4
    lintel_len = 0.0
    wall_230 = wall_115 = parapet_len = 0.0
    door_counts = dict(main=0, door=0, bath=0)
    window_area = 0.0
    for lv in range(brief.floors):
        pieces, openings, ws = walls_with_openings(scheme, lv)
        for w in ws:
            if w["kind"] == "exterior":
                wall_230 += w["length"] * (H - 0.4)
            elif w["kind"] == "interior":
                wall_115 += w["length"] * (H - 0.4)
            else:
                parapet_len += w["length"]
        for o in openings:
            area = o["width"] * o["height"]
            if o["kind"] == "window":
                window_area += area
                lintel_len += o["width"] + 0.3
            elif o["kind"] == "arch":
                lintel_len += o["width"] + 0.3
                if o.get("thickness", 0.115) > 0.2:
                    wall_230 -= area
                else:
                    wall_115 -= area
                continue
            else:
                lintel_len += o["width"] + 0.3
                kinds = {r["id"]: r["kind"] for r in rooms}
                if o["kind"] == "main door":
                    door_counts["main"] += 1
                elif any(kinds.get(i) in ("Bath", "Common bath") for i in o["rooms"]):
                    door_counts["bath"] += 1
                else:
                    door_counts["door"] += 1
            if o.get("thickness", 0.115) > 0.2:
                wall_230 -= area
            else:
                wall_115 -= area
    roof_parapet = 2 * (fp["w"] + fp["d"])
    q["rcc"] = (sum(f["concrete_m3"] for f in struct["footings"]) + sum(c["concrete_m3"] for c in struct["columns"])
                + sum(b["concrete_m3"] for b in struct["beams"]) + slab + stair + lintel_len * 0.23 * 0.15)
    q["steel"] = struct["steel_total_kg"] + lintel_len * 2.5 + stair * 90
    q["formwork"] = (sum(2 * (c["b_mm"] + c["h_mm"]) / 1000 * sum(s["length_m"] for s in c["storeys"]) for c in struct["columns"])
                     + sum((b["b_mm"] + 2 * (b["D_mm"] - struct["slabs"]["thickness_mm"])) / 1000 * b["span_m"] for b in struct["beams"] if b["level"] > 0)
                     + sum(2 * b["D_mm"] / 1000 * b["span_m"] for b in struct["beams"] if b["level"] == 0)
                     + fp["w"] * fp["d"] * brief.floors + sum(4 * f["size_m"] * f["depth_mm"] / 1000 for f in struct["footings"]))
    q["masonry_230"] = max(wall_230, 0) * 0.23 + roof_parapet * 1.0 * 0.115
    q["masonry_115"] = max(wall_115, 0)
    q["plaster_int"] = 2 * max(wall_115, 0) + max(wall_230, 0) + fp["w"] * fp["d"] * brief.floors
    q["plaster_ext"] = max(wall_230, 0) + roof_parapet * 1.0 * 2
    wet = [r for r in rooms if r["kind"] in ("Bath", "Common bath")]
    dry = [r for r in rooms if r["kind"] not in ("Bath", "Common bath", "Parking")]
    q["flooring"] = sum(r["area_m2"] for r in dry)
    q["bath_floor"] = sum(r["area_m2"] for r in wet)
    kitchens = [r for r in rooms if r["kind"] == "Kitchen"]
    q["wall_tiles"] = sum(2 * (r["w"] + r["d"]) * 2.1 for r in wet) + sum(max(r["w"], r["d"]) * 0.6 for r in kitchens)
    q["paint_int"] = q["plaster_int"] - sum(2 * (r["w"] + r["d"]) * 2.1 for r in wet)
    q["paint_ext"] = q["plaster_ext"]
    q["waterproofing"] = fp["w"] * fp["d"] + q["bath_floor"]
    q["main_door"] = door_counts["main"]
    q["door"] = door_counts["door"]
    q["bath_door"] = door_counts["bath"]
    q["window"] = window_area
    q["elec_point"] = mep["electrical"]["total_points"]
    q["bath_plumbing"] = len(wet)
    q["kitchen_plumbing"] = len(kitchens)
    q["kitchen_platform"] = sum(max(r["w"], r["d"]) + min(r["w"], r["d"]) * 0.5 for r in kitchens)
    q["tanks"] = mep["plumbing"]["overhead_tank_L"] + mep["plumbing"]["sump_L"]
    q["stair_railing"] = (brief.floors - 1) * 7.0 + 3.0
    q["parapet_railing"] = parapet_len
    labels = {
        "excavation": "Earthwork excavation for footings", "pcc": "PCC 1:4:8 below footings and floors",
        "plinth_fill": "Plinth filling with compacted earth", "rcc": f"RCC {struct['materials']['concrete']} (footings, columns, beams, slabs, stair, lintels)",
        "steel": f"Reinforcement {struct['materials']['steel']} incl. cutting and bending", "formwork": "Centering and shuttering",
        "masonry_230": "230 mm brick/AAC masonry (external)", "masonry_115": "115 mm brick partition walls",
        "plaster_int": "Internal plaster 12 mm (walls + ceiling)", "plaster_ext": "External plaster 20 mm",
        "flooring": "Vitrified tile flooring", "bath_floor": "Anti-skid ceramic floor tiles (baths)",
        "wall_tiles": "Glazed wall tiles (baths to 2.1 m, kitchen dado)", "paint_int": "Interior emulsion paint",
        "paint_ext": "Exterior weatherproof paint", "waterproofing": "Waterproofing (terrace + wet areas)",
        "main_door": "Main door with frame and hardware", "door": "Internal flush doors with frames",
        "bath_door": "Bathroom doors (WPC/FRP)", "window": "UPVC windows with glazing and grills",
        "elec_point": "Electrical wiring points incl. switches, DBs, cables", "bath_plumbing": "Bathroom plumbing + sanitary fittings",
        "kitchen_plumbing": "Kitchen plumbing + sink", "kitchen_platform": "Granite kitchen platform",
        "tanks": "Sump + overhead tank", "stair_railing": "Stair handrail", "parapet_railing": "Balcony railing",
    }
    groups = {
        "Substructure": ["excavation", "pcc", "plinth_fill"],
        "Structure (RCC frame)": ["rcc", "steel", "formwork"],
        "Masonry and plaster": ["masonry_230", "masonry_115", "plaster_int", "plaster_ext"],
        "Finishes": ["flooring", "bath_floor", "wall_tiles", "paint_int", "paint_ext", "waterproofing", "kitchen_platform"],
        "Doors and windows": ["main_door", "door", "bath_door", "window", "stair_railing", "parapet_railing"],
        "Services (MEP)": ["elec_point", "bath_plumbing", "kitchen_plumbing", "tanks"],
    }
    items, summary = [], []
    subtotal = 0.0
    for g, keys in groups.items():
        gsum = 0.0
        for k in keys:
            amt = q[k] * rates[k]
            gsum += amt
            items.append(dict(group=g, item=labels[k], key=k, qty=round(q[k], 2), unit=units[k], rate=rates[k], amount=round(amt)))
        summary.append(dict(group=g, amount=round(gsum)))
        subtotal += gsum
    extras = [("Electrical/plumbing external works, sump pump, RWH pit", 0.03),
              ("Contingency", 0.05), ("Contractor overheads and profit", 0.10)]
    total = subtotal
    for name, f in extras:
        amt = subtotal * f
        summary.append(dict(group=name, amount=round(amt)))
        total += amt
    builtup = scheme["areas"]["builtup_m2"]
    return dict(
        quality=brief.quality, currency="INR", items=items, summary=summary,
        total=round(total), builtup_m2=builtup, builtup_ft2=scheme["areas"]["builtup_ft2"],
        per_ft2=round(total / scheme["areas"]["builtup_ft2"]), per_m2=round(total / builtup),
        material_summary=dict(cement_bags=round(q["rcc"] * 8 + q["pcc"] * 3.4 + q["masonry_230"] * 1.3 + q["masonry_115"] * 0.15
                                                + (q["plaster_int"] + q["plaster_ext"]) * 0.11),
                              steel_tonnes=round(q["steel"] / 1000, 2), sand_m3=round(q["rcc"] * 0.45 + q["masonry_230"] * 0.3 + (q["plaster_int"] + q["plaster_ext"]) * 0.018, 1),
                              aggregate_m3=round(q["rcc"] * 0.9 + q["pcc"] * 0.9, 1),
                              bricks=round(q["masonry_230"] * 500 + q["masonry_115"] * 55)),
        note="Indicative rates (material + labour), excluding GST, approvals, design fees, compound wall, "
             "furniture and interiors. Edit the rates to your city's current prices.",
    )
