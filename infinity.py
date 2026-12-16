import io,json,zipfile,math
from engineering import analyze,dxf
from civil import quantities
from planning import elevation
def audit(s):
    rooms=s["rooms"]; issues=[]
    for i,a in enumerate(rooms):
        if min(a["w"],a["d"])<=0 or a["x"]<0 or a["y"]<0 or a["x"]+a["w"]>s["width"]+1e-6 or a["y"]+a["d"]>s["depth"]+1e-6:
            issues.append({"type":"boundary","room":i})
        for j,b in enumerate(rooms[:i]):
            if a["level"]!=b["level"]:continue
            overlap=max(0,min(a["x"]+a["w"],b["x"]+b["w"])-max(a["x"],b["x"]))*max(0,min(a["y"]+a["d"],b["y"]+b["d"])-max(a["y"],b["y"]))
            if overlap>1e-6:issues.append({"type":"overlap","rooms":[j,i],"area_ft2":round(overlap,3)})
    return {"room_count":len(rooms),"issues":issues,"geometry_pass":not issues,"unverified":["egress","accessibility","local regulations","structural capacity","MEP clashes","soil","fire safety"]}
def package(s,thickness,finish,live):
    data={"scheme":s,"audit":audit(s),"gravity":analyze(s,thickness,finish,live),"quantities":quantities(s,thickness,150,3)}
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",zipfile.ZIP_DEFLATED) as z:
        z.writestr("project.json",json.dumps(data,indent=2))
        z.writestr("concept.dxf",dxf(s))
        z.writestr("elevation.svg",elevation(s))
        z.writestr("README.txt","Concept package only. Not construction documents. Wall thickness 150 mm and height 3 m are quantity assumptions. No structural certification or MEP coordination.")
    return buf.getvalue()
