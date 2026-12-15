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
