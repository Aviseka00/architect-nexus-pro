# NEXUS Pro

Enter a plot and a few requirements; get a complete **preliminary** house design:

| Stage | What you get |
|---|---|
| Architecture | Up to 4 ranked floor-plan layouts, oriented to the real compass and road side |
| Checks | NBC 2016 Part 3 room sizes and daylight, door access to every room, setbacks, coverage, FAR, Vastu score |
| Structure | RCC frame on a column grid: IS 875 loads, IS 1893:2016 seismic (equivalent static), frame analysis, IS 456 / IS 13920 design of slabs, beams, columns, isolated footings and the stair |
| Services | Electrical points, load, circuits and supply type; water demand, tanks, pipes, drainage; rainwater harvesting; rooftop solar |
| Cost | Bill of quantities, editable rates, total and per-ft² cost, cement/steel/sand/aggregate/bricks |
| Files | A3 PDF report, DXF drawings (AutoCAD/LibreCAD), IFC4 BIM model (Revit/BlenderBIM/FreeCAD), BOQ CSV, SVG sheets, ZIP of everything |
| Viewer | Mobile-friendly web app with plans, 3D model (walls + frame + footings), schedules and downloads |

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
| POST | `/api/export/{pdf,dxf,ifc,zip,csv,json}` | `{brief, scheme_id, rates?}` | file download |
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
- `structure.py`, `frame.py`, `rcc.py` – grid, loads, seismic, direct-stiffness frame solver, member design.
- `mep.py`, `boq.py` – services and cost. Rates are indicative 2026 values; edit them in the app.
- `drawing.py`, `exports.py` – one set of drawing primitives rendered to SVG, PDF and DXF; IFC via IfcOpenShell.

## Known limits

- Rectangular footprints and rectangular rooms; no courtyards, curved or angled walls yet.
- Structural analysis uses plane substitute frames; a 3D analysis (torsion, drift, soft storey) is still needed.
- Setbacks, coverage and FAR default to generic values; enter your authority's numbers under *Local rules*.
- Very small or tightly-regulated plots may not fit the requested program; the app reports this instead of
  producing an unsafe plan.
