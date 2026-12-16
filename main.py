from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from pathlib import Path
from typing import Literal
import random, math
app=FastAPI(title="Nexus Pro")
class Project(BaseModel):
    width: float=Field(40,ge=30,le=100)
    depth: float=Field(60,ge=40,le=150)
    facing: Literal["East","West","North","South"]="East"
    vastu: float=Field(.9,ge=0,le=1)
    floors: int=Field(2,ge=1,le=3)
@app.get("/",response_class=HTMLResponse)
def home(): return Path(__file__).with_name("index.html").read_text()
@app.get("/health")
def health(): return {"version":"2.0","status":"ok"}
@app.post("/design")
def design(p:Project):
    w,d=(p.depth,p.width) if p.facing in ("East","West") else (p.width,p.depth)
    rng=random.Random(42)
    schemes=[]
    targets={"Master suite":(.15,.85),"Kitchen":(.85,.85),"Puja":(.85,.15)}
    for i in range(240):
        x=[4,4+(w-8)*rng.uniform(.30,.36),4+(w-8)*rng.uniform(.62,.69),w-4]
        y=[4,4+(d-8)*rng.uniform(.38,.46),4+(d-8)*rng.uniform(.55,.63),d-4]
        rooms=[]
        def add(name,a,b,c,e,l=0):
            rooms.append(dict(name=name,x=x[a],y=y[b],w=x[c]-x[a],d=y[e]-y[b],level=l))
        add("Guest bedroom",0,0,1,1)
        add("Living",1,0,2,1)
        add("Puja",2,0,3,1)
        add("Gallery",0,1,1,2)
        add("Courtyard",1,1,2,2)
        add("Entry gallery",2,1,3,2)
        add("Master suite",0,2,1,3)
        add("Dining / stair",1,2,2,3)
        add("Kitchen",2,2,3,3)
        # Separate bathroom zone from master envelope.
        m=rooms[6]; bw=m["w"]*.34
        m["w"]-=bw
        rooms.append(dict(name="Bath",x=m["x"]+m["w"],y=m["y"],w=bw,d=m["d"],level=0))
        for l in range(1,p.floors):
            add("Bedroom",0,0,1,1,l);add("Family lounge",1,0,2,1,l)
            add("Terrace",2,0,3,1,l);add("Gallery",0,1,1,2,l)
            add("Master suite",0,2,1,3,l);add("Dining / stair",1,2,2,3,l)
            add("Bath",2,2,3,3,l)
        checks=[]
        for r in rooms:
            if r["level"]==0 and r["name"] in targets:
                a,b=targets[r["name"]]; v=1-math.hypot((r["x"]+r["w"]/2)/w-a,(r["y"]+r["d"]/2)/d-b)/math.sqrt(2)
                checks.append(dict(room=r["name"],score=round(v*100,1)))
        vs=sum(c["score"] for c in checks)/len(checks)
        usable=sum(min(1,r["w"]*r["d"]/120) for r in rooms if r["name"] in ("Bedroom","Guest bedroom","Master suite","Living","Kitchen"))/sum(r["name"] in ("Bedroom","Guest bedroom","Master suite","Living","Kitchen") for r in rooms)*100
        schemes.append(dict(id=i,rooms=rooms,score=round(p.vastu*vs+(1-p.vastu)*usable,2),width=w,depth=d,checks=checks,facing=p.facing,floors=p.floors))
    return {"schemes":sorted(schemes,key=lambda s:s["score"],reverse=True)[:6],"status":"Concept only. Directional preference and room area ranking; access, setbacks, structural and MEP design unverified."}

from intelligence import review
from fastapi import HTTPException
import os, time, threading
class ReviewRequest(BaseModel):
    project: Project
    brief: str=Field(max_length=3000)
    scheme_id: int
    access_code: str=Field(max_length=256)
_review_lock=threading.Lock()
_last_review=0.0
@app.get("/ai/status")
def ai_status():
    return {"groq":bool(os.getenv("GROQ_API_KEY")),"gemini":bool(os.getenv("GEMINI_API_KEY")),"protected":bool(os.getenv("NEXUS_ACCESS_CODE"))}
@app.post("/ai/review")
def ai_review(req:ReviewRequest):
    global _last_review
    import secrets
    code=os.getenv("NEXUS_ACCESS_CODE")
    if not code or not secrets.compare_digest(req.access_code,code):
        raise HTTPException(403,"Configure or enter your private NEXUS access code")
    with _review_lock:
        if time.monotonic()-_last_review<15:
            raise HTTPException(429,"Wait 15 seconds between reviews")
        _last_review=time.monotonic()
    scheme=next((s for s in design(req.project)["schemes"] if s["id"]==req.scheme_id),None)
    if scheme is None: raise HTTPException(400,"Regenerate the project before review")
    return review(req.brief,scheme)

from engineering import analyze, dxf
from fastapi.responses import Response
class EngineeringRequest(BaseModel):
    project: Project
    scheme_id: int
    thickness: float=Field(150,ge=50,le=500)
    finish: float=Field(1,ge=0,le=10)
    live: float=Field(2,ge=0,le=20)
def selected(req):
    s=next((s for s in design(req.project)["schemes"] if s["id"]==req.scheme_id),None)
    if s is None: raise HTTPException(400,"Regenerate project")
    return s
@app.post("/engineering")
def engineering(req:EngineeringRequest):
    return analyze(selected(req),req.thickness,req.finish,req.live)
@app.post("/cad/dxf")
def cad(req:EngineeringRequest):
    return Response(dxf(selected(req)),media_type="application/dxf",headers={"Content-Disposition":"attachment; filename=nexus-concept.dxf"})

from civil import quantities, beam, drainage
class QuantityRequest(EngineeringRequest):
    wall_mm: float=Field(150,gt=0,le=600)
    height_m: float=Field(3,gt=0,le=10)
@app.post("/civil/quantities")
def quantity_api(req:QuantityRequest):
    return quantities(selected(req),req.thickness,req.wall_mm,req.height_m)
class BeamRequest(BaseModel):
    span: float=Field(gt=0,le=100)
    udl: float=Field(ge=0,le=10000)
    modulus: float=Field(gt=0,le=1000)
    inertia: float=Field(gt=0,le=100)
@app.post("/civil/beam")
def beam_api(req:BeamRequest):
    return beam(req.span,req.udl,req.modulus,req.inertia)
class DrainRequest(BaseModel):
    length: float=Field(gt=0,le=10000)
    fall_mm: float=Field(ge=0,le=100000)
@app.post("/civil/drainage")
def drain_api(req:DrainRequest):
    return drainage(req.length,req.fall_mm)

from planning import study, elevation
from datetime import date
class PlanningRequest(EngineeringRequest):
    start: date
    durations: list[int]=Field(min_length=6,max_length=6)
    occupants: int=Field(4,ge=1,le=1000)
    watts: float=Field(30,ge=0,le=1000)
    voltage: float=Field(230,gt=0)
    pf: float=Field(.9,gt=0,le=1)
    water: float=Field(135,ge=0,le=1000)
    cooling: float=Field(100,ge=0,le=1000)
@app.post("/planning")
def planning_api(req:PlanningRequest):
    if any(d<1 or d>3650 for d in req.durations): raise HTTPException(400,"Invalid durations")
    return study(selected(req),req.start.isoformat(),req.durations,req.occupants,req.watts,req.voltage,req.pf,req.water,req.cooling)
@app.post("/cad/elevation")
def elevation_api(req:EngineeringRequest):
    return Response(elevation(selected(req)),media_type="image/svg+xml")

from frame import portal
class PortalRequest(BaseModel):
    span: float=Field(gt=0,le=30)
    height: float=Field(gt=0,le=20)
    E: float=Field(gt=0,le=500)
    A: float=Field(gt=0,le=10)
    I: float=Field(gt=0,le=10)
    vertical: float=Field(ge=0,le=10000)
    horizontal: float=Field(ge=-10000,le=10000)
@app.post("/civil/portal")
def portal_api(p:PortalRequest):
    try: return portal(p.span,p.height,p.E,p.A,p.I,p.vertical,p.horizontal)
    except (ValueError,ArithmeticError) as e: raise HTTPException(422,str(e))

from infinity import audit, package
@app.post("/project/audit")
def project_audit(req:EngineeringRequest):
    return audit(selected(req))
@app.post("/project/package")
def project_package(req:EngineeringRequest):
    return Response(package(selected(req),req.thickness,req.finish,req.live),media_type="application/zip",headers={"Content-Disposition":"attachment; filename=nexus-project.zip"})

from building import building_frame
class BuildingRequest(EngineeringRequest):
    E: float=Field(25,gt=0,le=500)
    A: float=Field(.09,gt=0,le=10)
    I: float=Field(.000675,gt=0,le=10)
    gravity: float=Field(100,ge=0,le=10000)
    lateral: float=Field(10,ge=-10000,le=10000)
@app.post("/civil/building")
def building_api(req:BuildingRequest):
    return building_frame(selected(req),req.E,req.A,req.I,req.gravity,req.lateral)
@app.get("/health/solver")
def solver_health():
    a=portal(4,3,25,.09,.000675,40,5)
    rx=sum(v[0] for v in a["reactions_kN_kNm"])
    ry=sum(v[1] for v in a["reactions_kN_kNm"])
    passed=abs(rx+5)<1e-6 and abs(ry-40)<1e-6 and a["free_residual_N"]<1e-5
    return {"passed":passed,"horizontal_reaction_kN":rx,"vertical_reaction_kN":ry,"residual_N":a["free_residual_N"]}

from architecture import generate as generate_architecture
@app.post("/architecture/model")
def architecture_model(req:EngineeringRequest):
    return generate_architecture(selected(req))
