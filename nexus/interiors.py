"""Interior design: style packages, room-by-room finish schedule and interior quantities.

Each style defines a palette (used by the 3D presentation view) and finishes per room type. The schedule
turns them into quantities - floor finish m², paint m², dado tiles m², false ceiling m², cove light m and
downlight counts - so an interior contractor can price them.
"""
from __future__ import annotations

import math

WET = {"Bath", "Common bath", "Utility"}
HABITABLE = {"Bedroom", "Living", "Dining", "Family lounge", "Study"}

# Floor texture keys understood by the 3D viewer: wood, tile, marble, paver.
STYLES = {
    "modern": dict(
        name="Modern", blurb="Warm white walls, a charcoal feature wall, matt grey tiles and walnut wood.",
        palette=dict(wall="#f4f1ea", feature="#3f4247", wood="#7a5134", woodDark="#3e2a1c", fabric="#6b7280", fabric2="#a3a3a3",
                     cushion="#e7dccb", accent="#c2410c", metal="#1f2937"),
        swatches=[("Warm white", "#f4f1ea"), ("Charcoal", "#3f4247"), ("Walnut", "#7a5134"), ("Ash grey", "#a3a3a3"), ("Rust", "#c2410c")],
        floor=dict(default=("800×800 mm matt vitrified tile, light grey", "tile", "#e5e7eb"),
                   Bedroom=("Engineered wood laminate, walnut, 8 mm", "wood", "#b08463"),
                   Study=("Engineered wood laminate, walnut, 8 mm", "wood", "#b08463"),
                   Puja=("Polished white marble", "marble", "#f5f5f4"),
                   Bath=("600×600 mm anti-skid matt ceramic, charcoal", "tile", "#9ca3af"),
                   Parking=("Interlocking concrete pavers, 80 mm", "paver", "#d6d3d1"),
                   Balcony=("Wood-look outdoor porcelain", "paver", "#c8b29a")),
        feature=dict(Living="Charcoal matt paint with a fluted wood TV panel", Bedroom_master="Walnut veneer headboard wall"),
        ceiling="Gypsum false ceiling with LED cove in living and master bedroom; POP punning elsewhere",
        lighting="3000 K LED downlights, linear pendant over dining",
        kitchen="Matt laminate shutters (charcoal + white), quartz counter, tile dado to 600 mm above counter",
        wardrobe="Sliding wardrobes, walnut laminate with soft-close", skirting="100 mm tile skirting"),
    "indian": dict(
        name="Contemporary Indian", blurb="Ivory walls, terracotta accents, teak wood, white marble and brass.",
        palette=dict(wall="#f6efe0", feature="#b45f3c", wood="#8b5a2b", woodDark="#5a3417", fabric="#0f5257", fabric2="#7c2d12",
                     cushion="#f3d9a4", accent="#b7892e", metal="#b7892e"),
        swatches=[("Ivory", "#f6efe0"), ("Terracotta", "#b45f3c"), ("Teak", "#8b5a2b"), ("Peacock teal", "#0f5257"), ("Brass", "#b7892e")],
        floor=dict(default=("Indian white marble, mirror polished", "marble", "#f2ede4"),
                   Bedroom=("Teak-finish wooden flooring, 12 mm", "wood", "#a8743f"),
                   Kitchen=("Black granite-look vitrified tile, 600×600 mm", "tile", "#b9b3ab"),
                   Bath=("Anti-skid ceramic, sandstone tone", "tile", "#d6c7ad"),
                   Parking=("Kota stone, rough finish", "paver", "#9ca3af"),
                   Balcony=("Terracotta tiles", "paver", "#c2703d")),
        feature=dict(Living="Terracotta textured wall with a brass-inlay jaali screen", Puja="CNC jaali back panel with warm backlight",
                     Bedroom_master="Teak panelled headboard wall"),
        ceiling="Gypsum ceiling with wooden rafters in living, cove light in living, puja and master bedroom",
        lighting="2700 K warm downlights, brass pendants over dining, diya-style niches in puja",
        kitchen="Teak-laminate shutters, black granite counter, ceramic dado to 600 mm above counter",
        wardrobe="Hinged wardrobes in teak veneer with brass handles", skirting="100 mm marble skirting"),
    "minimal": dict(
        name="Minimal Scandinavian", blurb="White walls, light oak everywhere dry, soft greys and lots of daylight.",
        palette=dict(wall="#fafafa", feature="#dfe3e6", wood="#c9a47a", woodDark="#8d6e4c", fabric="#cbd5e1", fabric2="#e2e8f0",
                     cushion="#f5f0e6", accent="#5b7c6b", metal="#111827"),
        swatches=[("Snow white", "#fafafa"), ("Mist", "#dfe3e6"), ("Light oak", "#c9a47a"), ("Pebble", "#cbd5e1"), ("Sage", "#5b7c6b")],
        floor=dict(default=("Light oak engineered wood, 12 mm", "wood", "#dcc3a1"),
                   Kitchen=("600×600 mm white matt porcelain", "tile", "#f1f5f9"),
                   Bath=("Terrazzo-look anti-skid porcelain", "tile", "#e7e5e4"),
                   Utility=("600×600 mm white matt porcelain", "tile", "#f1f5f9"),
                   Puja=("White marble", "marble", "#f8fafc"),
                   Parking=("Grey concrete pavers", "paver", "#d4d4d4"),
                   Balcony=("Light grey outdoor porcelain", "paver", "#e5e5e5")),
        feature=dict(Living="Open oak shelving wall", Bedroom_master="Upholstered linen headboard"),
        ceiling="Flat POP ceiling, no false ceiling; recessed track in living",
        lighting="4000 K neutral LED, track lights in living, paper pendants in bedrooms",
        kitchen="Handle-less white matt shutters, light oak open shelves, white quartz counter",
        wardrobe="Flush white wardrobes, push-to-open", skirting="60 mm painted MDF skirting"),
    "luxury": dict(
        name="Classic luxury", blurb="Statuario marble, greige panelled walls, herringbone wood, navy velvet and gold.",
        palette=dict(wall="#e9e3d9", feature="#1e2a44", wood="#6b4226", woodDark="#2e1d12", fabric="#1e2a44", fabric2="#6b7280",
                     cushion="#efe6d5", accent="#c9a227", metal="#c9a227"),
        swatches=[("Greige", "#e9e3d9"), ("Navy velvet", "#1e2a44"), ("Mahogany", "#6b4226"), ("Champagne gold", "#c9a227"), ("Statuario", "#f3f1ec")],
        floor=dict(default=("Italian Statuario marble, 18 mm, book-matched in living", "marble", "#f3f1ec"),
                   Bedroom=("Herringbone oak wooden flooring", "wood", "#9b6b43"),
                   Study=("Herringbone oak wooden flooring", "wood", "#9b6b43"),
                   Kitchen=("Italian marble-look porcelain slab", "marble", "#ece8e1"),
                   Bath=("Onyx-look anti-skid porcelain", "tile", "#e6dccb"),
                   Parking=("Granite setts, flamed", "paver", "#a8a29e"),
                   Balcony=("Teak deck tiles", "paver", "#8a5a36")),
        feature=dict(Living="Wall panelling (wainscoting) with gold trims and a marble TV wall",
                     Bedroom_master="Tufted navy velvet headboard wall", Dining="Antique mirror panel"),
        ceiling="Layered gypsum ceiling with cornices and cove in all living spaces and bedrooms",
        lighting="Crystal chandelier in living and dining, 2700 K downlights, picture lights",
        kitchen="Lacquered shutters with gold profile handles, Italian marble counter, full-height backsplash",
        wardrobe="Hinged lacquer wardrobes with glass shutters and internal lighting", skirting="120 mm marble skirting"),
}

_CEILING_ROOMS = {"modern": {"Living", "Bedroom_master"}, "indian": {"Living", "Puja", "Bedroom_master"},
                  "minimal": set(), "luxury": {"Living", "Dining", "Family lounge", "Bedroom", "Bedroom_master", "Study"}}


def _key(room):
    if room["kind"] == "Bedroom" and "master" in room["name"].lower():
        return "Bedroom_master"
    return room["kind"]


def _floor(style, kind):
    f = STYLES[style]["floor"]
    if kind == "Common bath":
        kind = "Bath"
    return f.get(kind) or f["default"]


def schedule(scheme: dict, floor_height: float, style: str) -> dict:
    S = STYLES[style]
    rows, totals = [], dict(floor={}, paint={}, dado_m2=0.0, false_ceiling_m2=0.0, cove_m=0.0, downlights=0)
    for r in scheme["rooms"]:
        kind, key = r["kind"], _key(r)
        area = r["w"] * r["d"]
        perim = 2 * (r["w"] + r["d"])
        floor_txt, tex, tint = _floor(style, kind)
        open_air = kind in ("Parking", "Balcony")
        wall_h = floor_height - 0.15
        dado = 0.0
        if kind in ("Bath", "Common bath"):
            dado = perim * 2.1 - 0.75 * 2.1
            walls = f"Ceramic dado to 2.1 m, {S['swatches'][0][0].lower()} paint above"
            paint = max(perim * (wall_h - 2.1), 0)
            paint_label = "Moisture-resistant emulsion (above dado)"
        elif kind == "Kitchen":
            walls = "Washable emulsion; " + S["kitchen"]
            dado = 0.6 * max(r["w"], r["d"])
            paint = perim * wall_h * 0.8
            paint_label = "Washable emulsion (kitchen)"
        elif open_air:
            walls = "Exterior emulsion"
            paint = 0.0
            paint_label = ""
        else:
            walls = f"Matt emulsion, {S['swatches'][0][0].lower()}"
            paint = perim * wall_h * 0.82
            paint_label = walls
        feature = S["feature"].get(key) or S["feature"].get(kind, "")
        fc = key in _CEILING_ROOMS[style] or kind in _CEILING_ROOMS[style]
        ceiling = "Gypsum false ceiling with LED cove" if fc else ("Moisture-resistant grid ceiling" if kind in WET else
                                                                     "Exposed slab, weatherproof paint" if open_air else "POP punning + emulsion")
        lights = 0 if open_air else max(1, math.ceil(area / (2.5 if kind == "Kitchen" else 3.5 if kind in HABITABLE else 4.0)))
        extra = []
        if kind == "Bedroom":
            extra.append(S["wardrobe"])
        if kind == "Kitchen":
            extra.append("Modular kitchen with chimney and hob")
        if kind == "Puja":
            extra.append("Mandir unit with bells and storage drawers")
        rows.append(dict(level=r["level"], room=r["name"], kind=kind, area_m2=round(area, 2), floor=floor_txt, floor_tex=tex,
                         floor_tint=tint, skirting=S["skirting"] if kind not in WET and not open_air else "-", walls=walls,
                         feature=feature, ceiling=ceiling, lighting=f"{lights} × downlight" + (f" + {perim:.1f} m cove" if fc else ""),
                         joinery="; ".join(extra), paint_m2=round(paint, 1), dado_m2=round(dado, 1)))
        totals["floor"][floor_txt] = totals["floor"].get(floor_txt, 0) + area
        if paint:
            totals["paint"][paint_label] = totals["paint"].get(paint_label, 0) + paint
        totals["dado_m2"] += dado
        if fc:
            totals["false_ceiling_m2"] += area
            totals["cove_m"] += perim
        totals["downlights"] += lights
    quantities = ([dict(item=k, unit="m²", qty=round(v, 1)) for k, v in totals["floor"].items()]
                  + [dict(item=f"Wall paint - {k}", unit="m²", qty=round(v, 1)) for k, v in totals["paint"].items()]
                  + [dict(item="Ceramic wall dado (baths and kitchen)", unit="m²", qty=round(totals["dado_m2"], 1)),
                     dict(item="Gypsum false ceiling", unit="m²", qty=round(totals["false_ceiling_m2"], 1)),
                     dict(item="LED cove strip", unit="m", qty=round(totals["cove_m"], 1)),
                     dict(item="LED downlights", unit="nos", qty=totals["downlights"])])
    return dict(style=style, rows=rows, quantities=quantities)


def design(scheme: dict, floor_height: float) -> dict:
    return dict(default="modern",
                styles={k: dict(name=v["name"], blurb=v["blurb"], palette=v["palette"], swatches=[dict(name=a, hex=b) for a, b in v["swatches"]],
                                ceiling=v["ceiling"], lighting=v["lighting"], kitchen=v["kitchen"], wardrobe=v["wardrobe"])
                        for k, v in STYLES.items()},
                schedules={k: schedule(scheme, floor_height, k) for k in STYLES})
