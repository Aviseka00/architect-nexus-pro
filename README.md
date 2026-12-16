# NEXUS Pro

Enter a plot and a few requirements; get a complete **preliminary** house design:

| Stage | What you get |
|---|---|
| Architecture | Up to 4 ranked floor-plan layouts, oriented to the real compass and road side |
| Checks | NBC 2016 Part 3 room sizes and daylight, door access to every room, setbacks, coverage, FAR, Vastu score |
| Structure | RCC frame on a column grid, analysed as a **3D space frame** with rigid floor diaphragms and cracked stiffness. IS 875 loads with a step-by-step load calculation; IS 1893:2016 seismic in both directions with ±5 % accidental eccentricity and 100 % + 30 %; 49 load combinations; storey drift (0.004 h) and strong column–weak beam (IS 13920) checks with automatic resizing |
| Members | Slabs (IS 456 Table 26), beams (flexure, torsion, capacity-design shear, curtailment, deflection), columns (biaxial strain-compatibility interaction, slenderness, confinement), isolated footings (gravity + seismic pressure, punching, one-way shear), stair |
| Engineering checks | Utilisation (demand ÷ capacity) for every beam, column, footing and slab with the governing check, **steel percentage** against IS 456 / IS 13920 limits, whole-building checks, steel intensity (kg/m³), and an **IS 10262 concrete mix design** (cement : sand : aggregate, w/c, kg per m³ and per bag, exposure-based grade) |
| Detailing | Bending moment and shear envelopes per beam, reinforcement drawings for every beam, column and footing type, bar bending schedule with cut lengths and weights |
| Services | Electrical points, load, circuits and supply type; water demand, tanks, pipes, drainage; rainwater harvesting; rooftop solar |
| Cost | Bill of quantities, editable rates, total and per-ft² cost, cement/steel/sand/aggregate/bricks |
| Files | A3 PDF report (incl. load calculations, detail sheets, BBS), DXF drawings + details, IFC4 BIM model, BOQ CSV, BBS CSV, SVG sheets, ZIP of everything |
| 4D | Construction programme (quantity-based durations, IS 456 curing/striking times, critical path) linked to every 3D element; play it in the viewer, read it as a Gantt, or open the IFC work schedule in BlenderBIM/Navisworks |
| Presentation | Furnished dollhouse view standing on its own dimensioned plan, wood/tile/stone floors, soft shadows, **day and night** lighting, roof toggle, turntable, exploded **by layer** (slab · floors · furniture · walls · roof) or by floor |
| Interiors | Four styles (Modern, Contemporary Indian, Minimal Scandinavian, Classic luxury) with palettes, room-by-room finish schedule (floor, walls, feature wall, ceiling, lighting, joinery) and interior quantities; the 3D view follows the chosen style, with **eye-level views inside each room** |
| CAD tools | Zoom, layer toggles (furniture, dimensions, grid/columns, labels, openings) and a **measure tool** that snaps to wall and column corners, in metres and feet-inches |
| Design | Every layout is also a short **editable text plan** (rename, resize, reorder, add rooms) that rebuilds the whole package; export to [ArchLang](https://archlang.uk) `.arch` |
| Viewer | Mobile-friendly web app with plans, 3D model, **4D build playback**, structural details and downloads |

> **Important:** everything is a preliminary design for planning, budgeting and discussion. Drawings must be
> reviewed, completed and signed by a licensed architect and structural engineer before approval or construction.
> Soil values are assumptions until a soil test (IS 1892) is done.

## Run

```bash
pip install -r requirements.txt
uvicorn main:app --reload
# open http://localhost:8000
```

Tests: `pip install -r requirements-dev.txt && pytest -q`

Deploy: `render.yaml` runs the same app on Render (Python 3.12). Optional AI review needs `GROQ_API_KEY`,
`GEMINI_API_KEY` and `NEXUS_ACCESS_CODE`.

## API

| Method | Path | Body | Returns |
|---|---|---|---|
| GET | `/api/options` | | cities with seismic zones, soils, default brief, rate table |
| POST | `/api/layouts` | `{brief}` | ranked schemes with plans (SVG), scores, checks |
| POST | `/api/project` | `{brief, scheme_id, rates?}` | structure, MEP, cost, 3D model, all drawing sheets |
| POST | `/api/export/{pdf,dxf,ifc,zip,csv,bbs,json}` | `{brief, scheme_id, rates?}` | file download |
| POST | `/api/detail/{beam,column,footing}/{id}` | `{brief, scheme_id}` | reinforcement detail drawing (SVG) |
| GET | `/health`, `/health/solver` | | service and frame-solver self checks |

Example brief:

```json
{"plot_width": 30, "plot_depth": 40, "unit": "ft", "facing": "East", "floors": 2, "bedrooms": 3,
 "parking": 1, "puja": true, "vastu": true, "city": "Bengaluru", "soil": "medium", "quality": "standard"}
```

## How it works (`nexus/`)

- `brief.py` – input model and derived values (metres, zone, setbacks).
- `layout.py` – plans the house as bands that stack on every floor (front, hub, passage, rear), tries ~1,000
  variants (templates, mirroring, room orders, proportions, bedroom split per floor, shared or attached baths),
  drops optional rooms when space is short, checks NBC sizes, daylight and reachability through doors,
  rotates the plan to true north from the road side, scores Vastu, and returns the best distinct schemes.
- `geometry.py` – walls (230 mm exterior, 115 mm interior, parapets) and door/window openings from the rooms.
- `frame3d.py` – 3D space-frame solver (12-DOF members, rigid diaphragms by constraint transformation).
- `structure.py`, `rcc.py` – grid, load trail, seismic, combinations, drift, member design and checks.
- `detailing.py` – reinforcement detail drawings and the bar bending schedule.
- `mep.py`, `boq.py` – services and cost. Rates are indicative 2026 values; edit them in the app.
- `schedule.py` – 4D construction programme and element phases.
- `furniture.py` – door-aware furniture layout used by plans, 3D and the ArchLang export.
- `plantext.py` – the editable text plan (export, parse with line-numbered errors, rebuild).
- `engineering.py` – member utilisation, steel percentages, whole-building checks, IS 10262 mix design.
- `interiors.py` – interior style packages, finish schedule and interior quantities.
- `archlang.py` – `.arch` export (rooms, outdoor parking/balconies, walls from rooms, openings, stair, furniture).
- `drawing.py`, `exports.py` – one set of drawing primitives rendered to SVG, PDF and DXF; IFC via IfcOpenShell.

## Known limits

- Rectangular footprints and rectangular rooms; no courtyards, curved or angled walls yet.
- Slabs and the stair are applied as loads (not modelled as plates); equivalent static seismic only (no response spectrum).
- Setbacks, coverage and FAR default to generic values; enter your authority's numbers under *Local rules*.
- Very small or tightly-regulated plots may not fit the requested program; the app reports this instead of
  producing an unsafe plan.
