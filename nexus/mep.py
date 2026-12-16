"""Preliminary MEP: electrical points and load, water supply, drainage, rainwater, solar.

References: IS 732 (wiring practice), IS 3043 (earthing), IS 1172 (water demand),
IS 2470 (septic tanks), NBC 2016 Part 9 (plumbing). Quantities are for estimating;
an electrical/plumbing engineer should produce the execution drawings.
"""
from __future__ import annotations

import math

# per room: (lights, fans, 6A sockets, 16A power points, 16A load W, extra notes)
POINTS = {
    "Living": (4, 2, 5, 1, 1500, "TV + data point"),
    "Dining": (2, 1, 2, 0, 0, ""),
    "Kitchen": (2, 0, 3, 3, 2500, "exhaust fan, chimney point"),
    "Bedroom": (3, 1, 4, 1, 1500, "AC point"),
    "Family lounge": (3, 1, 3, 1, 1500, "AC point"),
    "Study": (2, 1, 3, 0, 0, "data point"),
    "Bath": (1, 0, 1, 1, 2000, "geyser + exhaust fan"),
    "Common bath": (1, 0, 1, 1, 2000, "geyser + exhaust fan"),
    "Puja": (1, 0, 1, 0, 0, ""),
    "Passage": (2, 0, 1, 0, 0, ""),
    "Stair": (2, 0, 0, 0, 0, "2-way switching"),
    "Balcony": (1, 0, 1, 0, 0, ""),
    "Parking": (1, 0, 1, 1, 3300, "EV-ready 16A point"),
    "Utility": (1, 0, 1, 1, 1000, "washing machine"),
    "Dress": (1, 0, 1, 0, 0, ""),
}
W_LIGHT, W_FAN, W_SOCKET = 15, 60, 100
DIVERSITY = 0.5


def design(brief, scheme):
    rooms = scheme["rooms"]
    totals = dict(lights=0, fans=0, sockets_6A=0, power_16A=0)
    rows = []
    connected = 0.0
    big_loads = []
    for r in rooms:
        p = POINTS.get(r["kind"])
        if not p:
            continue
        l, f, s6, s16, w16, note = p
        connected += l * W_LIGHT + f * W_FAN + s6 * W_SOCKET + w16
        totals["lights"] += l
        totals["fans"] += f
        totals["sockets_6A"] += s6
        totals["power_16A"] += s16
        if w16:
            big_loads.append(w16)
        rows.append(dict(room=r["name"], level=r["level"], lights=l, fans=f, sockets_6A=s6, power_16A=s16, note=note))
    points = sum(totals.values())
    demand_kw = connected / 1000 * DIVERSITY
    three_phase = demand_kw > 7.0
    current = demand_kw * 1000 / (math.sqrt(3) * 415 * 0.9) if three_phase else demand_kw * 1000 / (230 * 0.9)
    light_circuits = math.ceil((totals["lights"] + totals["fans"]) / 10)
    socket_circuits = math.ceil(totals["sockets_6A"] / 6)
    power_circuits = totals["power_16A"]
    main = next(m for m in (32, 40, 63, 80, 100, 125) if m >= current * 1.25)
    electrical = dict(
        rooms=rows, totals=totals, total_points=points,
        connected_load_kW=round(connected / 1000, 2), demand_kW=round(demand_kw, 2), diversity=DIVERSITY,
        supply="Three-phase 415 V" if three_phase else "Single-phase 230 V",
        design_current_A=round(current, 1), main_switch=f"{main} A {'4-pole' if three_phase else 'DP'} MCB + 30 mA RCCB",
        circuits=[
            dict(type="Lighting and fans", count=light_circuits, cable="1.5 mm² Cu FR-LSH", mcb="10 A"),
            dict(type="6 A sockets", count=socket_circuits, cable="2.5 mm² Cu FR-LSH", mcb="16 A"),
            dict(type="16 A power (AC, geyser, kitchen, EV)", count=power_circuits, cable="4 mm² Cu FR-LSH", mcb="20 A"),
        ],
        distribution_boards=[f"Level {k}: {'12' if k == 0 else '8'}-way DB" for k in range(brief.floors)],
        earthing="2 pipe/plate earth electrodes to IS 3043, resistance < 5 Ω; separate earth for inverter/solar",
        note="Supply type and sanctioned load depend on the local DISCOM rules.",
    )
    beds = sum(1 for r in rooms if r["kind"] == "Bedroom")
    occupants = max(4, 2 * beds)
    daily = occupants * 135
    def pick(v, sizes):
        return next((s for s in sizes if s >= v), sizes[-1])
    oht = pick(daily * 1.0, [500, 750, 1000, 1500, 2000, 2500, 3000, 5000])
    sump = pick(daily * 1.5, [1000, 1500, 2000, 3000, 4000, 5000, 6000, 8000, 10000])
    baths = [r for r in rooms if r["kind"] in ("Bath", "Common bath")]
    kitchens = [r for r in rooms if r["kind"] == "Kitchen"]
    roof = scheme["footprint"]["w"] * scheme["footprint"]["d"]
    downtakes = max(2, math.ceil(roof / 40))
    plumbing = dict(
        occupants=occupants, demand_L_per_day=daily, basis="135 L/person/day, IS 1172",
        overhead_tank_L=oht, sump_L=sump,
        fixtures=dict(water_closets=len(baths), wash_basins=len(baths) + 1, showers=len(baths),
                      kitchen_sinks=len(kitchens), washing_machine_points=1 + sum(1 for r in rooms if r["kind"] == "Utility")),
        pipes=dict(supply_main="32 mm CPVC from sump pump to OHT", risers="25 mm CPVC", branches="20 mm / 15 mm CPVC",
                   hot_water="CPVC SDR 11", soil="110 mm uPVC SWR at 1:40 min", waste="75 mm / 50 mm uPVC SWR",
                   vent="75 mm vent pipe 1 m above terrace", rainwater=f"{downtakes} × 110 mm uPVC down-takes"),
        pump="0.5 HP sump-to-OHT pump with float switch",
        sewage="Connect to municipal sewer; else septic tank + soak pit sized to IS 2470 for "
               f"{occupants} users",
    )
    rwh = dict(roof_area_m2=round(roof, 1), recharge_volume_L=round(roof * 20),
               basis="20 L per m² of roof (typical bye-law; check local rule)",
               system="Filter chamber + recharge pit / storage tank")
    solar_kwp = round(min(roof * 0.5 / 10, max(1.0, demand_kw * 0.6)), 1)
    solar = dict(pv_kWp=solar_kwp, panels=math.ceil(solar_kwp * 1000 / 550),
                 water_heater_LPD=pick(occupants * 30, [100, 150, 200, 250, 300, 500]),
                 note="Grid-tied rooftop PV sized for about half the roof area")
    return dict(electrical=electrical, plumbing=plumbing, rainwater=rwh, solar=solar)
