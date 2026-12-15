from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from pathlib import Path
import random
app=FastAPI(title="Nexus Pro")
class Project(BaseModel):
    width: float=Field(40,ge=30,le=100)
    depth: float=Field(60,ge=40,le=150)
    facing: str="East"
    vastu: float=Field(0.9,ge=0,le=1)
@app.get("/",response_class=HTMLResponse)
def home():
    return Path(__file__).with_name("index.html").read_text()
@app.post("/design")
def design(p:Project):
    # Partition an inset envelope into non-overlapping cells; no code compliance implied.
    w,d=(p.depth,p.width) if p.facing in ("East","West") else (p.width,p.depth)
    rng=random.Random(42)
    schemes=[]
    for i in range(120):
        x=[4,4+(w-8)*rng.uniform(.28,.38),4+(w-8)*rng.uniform(.60,.72),w-4]
        y=[4,4+(d-8)*rng.uniform(.43,.57),d-4]
        cells=[dict(x=x[a],y=y[b],w=x[a+1]-x[a],d=y[b+1]-y[b]) for b in range(2) for a in range(3)]
        names=["Bedroom","Stair / lobby","Puja / entry","Master suite","Living / dining","Kitchen"]
        if i%2: names[0],names[1]=names[1],names[0]
        if i%3==0: names[2],names[4]=names[4],names[2]
        rooms=[dict(c,name=n,level=0) for c,n in zip(cells,names)]
        rooms += [dict(cells[j],name=n,level=1) for j,n in [(0,"Bedroom 3"),(1,"Stair / lobby"),(3,"Family lounge"),(4,"Terrace")]]
        targets={"Master suite":(0,1),"Kitchen":(1,1),"Puja / entry":(1,0)}
        score=sum(1-((r["x"]+r["w"]/2)/w-targets[r["name"]][0])**2-((r["y"]+r["d"]/2)/d-targets[r["name"]][1])**2 for r in rooms if r["name"] in targets)/3
        schemes.append(dict(id=i,rooms=rooms,score=round(score*100,2),width=w,depth=d))
    return {"schemes":sorted(schemes,key=lambda s:s["score"],reverse=True)[:6],"status":"Concept only; circulation, structural capacity, setbacks and services unverified"}
