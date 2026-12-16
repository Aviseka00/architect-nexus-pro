import math
def analyze(s, thickness=150, finish=1, live=2):
    # Independent simply supported one-way panel idealization; no member sizing.
    dead=thickness/1000*25+finish
    panels=[]; reactions={}
    for room in s["rooms"]:
        if room["name"] in ("Courtyard","Terrace"): continue
        x,y,w,d=[room[k]*.3048 for k in ("x","y","w","d")]
        span=min(w,d); breadth=max(w,d); area=w*d
        q=dead+live
        ends=[(x,y+d/2),(x+w,y+d/2)] if w<=d else [(x+w/2,y),(x+w/2,y+d)]
        for a,b in ends:
            key=(room["level"],round(a,4),round(b,4))
            reactions[key]=reactions.get(key,0)+q*area/2
        panels.append(dict(room=room["name"],level=room["level"],area_m2=round(area,2),span_m=round(span,2),dead_kN=round(dead*area,2),live_kN=round(live*area,2),reaction_each_kN=round(q*area/2,2),strip_moment_kNm_per_m=round(q*span**2/8,2),strip_shear_kN_per_m=round(q*span/2,2)))
    return dict(dead_kPa=dead,live_kPa=live,panels=panels,total_gravity_kN=round(sum(p["dead_kN"]+p["live_kN"] for p in panels),2),supports=[dict(level=k[0],x_m=k[1],y_m=k[2],reaction_kN=round(v,2)) for k,v in reactions.items()],limitations="Independent simply supported one-way panels, uniform unfactored gravity loads only. Support markers are idealized edge reactions, not columns. Excludes roof, terrace, walls, beams, columns, stairs, foundations, lateral loads and load combinations. No capacity or code compliance assessment.")
def dxf(s):
    # ASCII R12 DXF, coordinates in millimetres; floor layouts spaced horizontally.
    out=["0","SECTION","2","HEADER","9","$ACADVER","1","AC1009","0","ENDSEC","0","SECTION","2","ENTITIES"]
    def line(x,y,a,b,layer):
        out.extend(["0","LINE","8",layer,"10",str(x),"20",str(y),"30","0","11",str(a),"21",str(b),"31","0"])
    def label(x,y,t,layer):
        out.extend(["0","TEXT","8",layer,"10",str(x),"20",str(y),"30","0","40","180","1",t])
    for room in s["rooms"]:
        x=(room["x"]+room["level"]*(s["width"]+10))*304.8;y=room["y"]*304.8;w=room["w"]*304.8;d=room["d"]*304.8
        layer="L"+str(room["level"])+"_ROOM"
        for a,b,c,e in [(x,y,x+w,y),(x+w,y,x+w,y+d),(x+w,y+d,x,y+d),(x,y+d,x,y)]:line(a,b,c,e,layer)
        label(x+100,y+d/2,room["name"]+" "+str(round(w))+"x"+str(round(d))+" mm",layer)
    out.extend(["0","ENDSEC","0","EOF"])
    return "\n".join(out)+"\n"
