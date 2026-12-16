"""NEXUS Pro web API.

Run locally:  uvicorn main:app --reload
"""
from __future__ import annotations

import os
import secrets
import threading
import time
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field

from nexus import VERSION, ai, codes, exports
from nexus.boq import RATES
from nexus.brief import Brief
from nexus.drawing import all_sheets, to_svg
from nexus.frame import portal
from nexus.layout import Infeasible, generate, transform_for
from nexus.plantext import PlanError
from nexus.plantext import build as build_plan
from nexus.project import build

app = FastAPI(title="NEXUS Pro", version=VERSION,
              description="Automatic house concept design with preliminary structural, MEP and cost engineering (India).")
STATIC = Path(__file__).with_name("static")


class LayoutRequest(BaseModel):
    brief: Brief


class ProjectRequest(BaseModel):
    brief: Brief
    scheme_id: str = Field(max_length=80, pattern=r"^[a-z0-9-]+$")
    rates: Optional[dict[str, float]] = None
    plan_text: Optional[str] = Field(None, max_length=20000, description="Edited plan; overrides scheme_id")


class PlanRequest(BaseModel):
    brief: Brief
    plan_text: str = Field(max_length=20000)


class ReviewRequest(ProjectRequest):
    notes: str = Field("", max_length=3000)
    access_code: str = Field(max_length=256)


def _project(req: ProjectRequest) -> dict:
    try:
        return build(req.brief, req.scheme_id, req.rates, req.plan_text)
    except PlanError as e:
        raise HTTPException(422, {"message": "The plan has errors", "errors": e.errors})
    except KeyError:
        raise HTTPException(404, "That scheme no longer matches the brief - generate the layouts again")
    except Infeasible as e:
        raise HTTPException(422, str(e))


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html")


@app.get("/health")
def health():
    return {"status": "ok", "version": VERSION}


@app.get("/health/solver")
def solver_health():
    """Equilibrium self-check of the frame solver on a portal frame."""
    r = portal(4, 3, 25, .09, .000675, 40, 5)
    rx = sum(v[0] for v in r["reactions"][:2])
    ry = sum(v[1] for v in r["reactions"][:2])
    passed = abs(rx + 5) < 1e-6 and abs(ry - 40) < 1e-6 and r["residual"] < 1e-6
    return {"passed": passed, "horizontal_reaction_kN": rx, "vertical_reaction_kN": ry, "residual": r["residual"]}


@app.get("/api/options")
def options():
    return dict(
        cities=sorted(codes.CITY_ZONE), city_zone=codes.CITY_ZONE, zones=list(codes.ZONE_FACTOR),
        soils={k: v for k, v in codes.SOIL_SBC.items()}, quality=["basic", "standard", "premium"],
        rates={k: dict(unit=v[0], basic=v[1], standard=v[2], premium=v[3]) for k, v in RATES.items()},
        defaults=Brief().model_dump(), version=VERSION,
    )


@app.post("/api/layouts")
def layouts(req: LayoutRequest):
    b = req.brief
    try:
        schemes = generate(b)
    except Infeasible as e:
        raise HTTPException(422, str(e))
    T = transform_for(b)
    from nexus.drawing import floor_plan
    out = []
    for s in schemes:
        out.append(dict(s, plans=[to_svg(floor_plan(b, s, None, T, lv), px_per_m=36) for lv in range(b.floors)]))
    return {"schemes": out, "zone": b.zone, "setbacks": b.setbacks}


@app.post("/api/plan")
def plan(req: PlanRequest):
    """Rebuild a user-edited text plan into a full scheme (checks, doors, windows, furniture)."""
    try:
        s = build_plan(req.brief, req.plan_text)
    except PlanError as e:
        raise HTTPException(422, {"message": "The plan has errors", "errors": e.errors})
    from nexus.drawing import floor_plan
    T = transform_for(req.brief)
    return dict(s, plans=[to_svg(floor_plan(req.brief, s, None, T, lv), px_per_m=36) for lv in range(req.brief.floors)])


@app.post("/api/project")
def project(req: ProjectRequest):
    p = _project(req)
    sheets = all_sheets(req.brief, p["scheme"], p["structure"], transform_for(req.brief))
    p["sheets"] = [dict(title=s.title, svg=to_svg(s, px_per_m=36)) for s in sheets]
    from nexus.drawing import floor_plan, svg_frame
    bp = floor_plan(req.brief, p["scheme"], None, transform_for(req.brief), 0)
    bp.title, bp.subtitle = p["scheme"].get("name", "Ground floor"), ""
    p["blueprint"] = dict(svg=to_svg(bp, px_per_m=80, pad=1.5, title=False), frame=svg_frame(bp, 80, 1.5, False))
    return p


MEDIA = {
    "pdf": ("application/pdf", "NEXUS-design-report.pdf"),
    "dxf": ("application/dxf", "NEXUS-drawings.dxf"),
    "ifc": ("application/x-step", "NEXUS-model.ifc"),
    "zip": ("application/zip", "NEXUS-design-package.zip"),
    "csv": ("text/csv", "NEXUS-boq.csv"),
    "bbs": ("text/csv", "NEXUS-bar-bending-schedule.csv"),
    "schedule": ("text/csv", "NEXUS-construction-schedule.csv"),
    "arch": ("text/plain", "nexus.arch"),
    "json": ("application/json", "NEXUS-project.json"),
}


@app.post("/api/export/{fmt}")
def export(fmt: Literal["pdf", "dxf", "ifc", "zip", "csv", "bbs", "schedule", "arch", "json"], req: ProjectRequest):
    p = _project(req)
    b = req.brief
    if fmt == "pdf":
        data = exports.to_pdf(p, b)
    elif fmt == "dxf":
        data = exports.to_dxf(p, b)
    elif fmt == "ifc":
        data = exports.to_ifc(p, b)
    elif fmt == "zip":
        data = exports.to_zip(p, b)
    elif fmt == "csv":
        data = exports.boq_csv(p)
    elif fmt == "bbs":
        data = exports.bbs_csv(p)
    elif fmt == "schedule":
        data = exports.schedule_csv(p)
    elif fmt == "arch":
        from nexus.archlang import export as to_arch
        data = to_arch(p, b).encode()
    else:
        import json
        data = json.dumps(p, indent=1, default=str).encode()
    media, name = MEDIA[fmt]
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/api/detail/{kind}/{member_id}")
def detail(kind: Literal["beam", "column", "footing"], member_id: str, req: ProjectRequest):
    """Reinforcement detail drawing (SVG) of one member."""
    from nexus.detailing import beam_detail, column_detail, footing_detail
    if len(member_id) > 40:
        raise HTTPException(422, "Bad member id")
    st = _project(req)["structure"]
    pool = {"beam": st["beams"], "column": st["columns"], "footing": st["footings"]}[kind]
    m = next((x for x in pool if x["id"] == member_id), None)
    if m is None:
        raise HTTPException(404, "No such member")
    if kind == "beam":
        sh, px = beam_detail(m, st["slabs"]["thickness_mm"]), 170
    elif kind == "column":
        sh, px = column_detail(m), 110
    else:
        sh, px = footing_detail(m), 160
    return {"svg": to_svg(sh, px_per_m=px, pad=0.3)}


# --- optional AI second opinion -------------------------------------------------
_review_lock = threading.Lock()
_last_review = 0.0


@app.get("/ai/status")
def ai_status():
    return {"groq": bool(os.getenv("GROQ_API_KEY")), "gemini": bool(os.getenv("GEMINI_API_KEY")),
            "protected": bool(os.getenv("NEXUS_ACCESS_CODE"))}


@app.post("/ai/review")
def ai_review(req: ReviewRequest):
    global _last_review
    code = os.getenv("NEXUS_ACCESS_CODE")
    if not code or not secrets.compare_digest(req.access_code, code):
        raise HTTPException(403, "Configure or enter your private NEXUS access code")
    with _review_lock:
        if time.monotonic() - _last_review < 15:
            raise HTTPException(429, "Wait 15 seconds between reviews")
        _last_review = time.monotonic()
    return ai.review(req.notes, _project(req))
