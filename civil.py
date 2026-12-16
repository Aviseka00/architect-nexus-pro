import math
def quantities(s, slab_mm, wall_mm, height_m):
    rows=[]
    for l in range(s["floors"]):
        rooms=[r for r in s["rooms"] if r["level"]==l and r["name"] not in ("Courtyard","Terrace")]
        area=sum(r["w"]*r["d"]*.3048**2 for r in rooms)
        # Union of collinear room edges, avoiding double counting shared boundaries.
        edges={}
        for r in rooms:
            x,y,w,d=[r[k]*.3048 for k in ("x","y","w","d")]
            for axis,k,a,b in [('x',x,y,y+d),('x',x+w,y,y+d),('y',y,x,x+w),('y',y+d,x,x+w)]:
                edges.setdefault((axis,round(k,5)),[]).append((a,b))
        length=0
        for intervals in edges.values():
            end=-math.inf
            for a,b in sorted(intervals):
                length+=max(0,b-max(a,end));end=max(end,b)
        rows.append(dict(level=l,area_m2=round(area,3),slab_m3=round(area*slab_mm/1000,3),gross_wall_length_m=round(length,3),gross_wall_m3=round(length*height_m*wall_mm/1000,3),floor_finish_m2=round(area,3)))
    return {"levels":rows,"note":"Concept quantities from room envelopes, gross walls without openings; excludes roof, stairs, foundations, beams, columns, waste and overlap corrections."}
def beam(L,q,E,I):
    # Euler Bernoulli, simply supported, uniform load, SI inputs.
    return {"reaction_kN":q*L/2,"moment_kNm":q*L**2/8,"shear_kN":q*L/2,"deflection_mm":1000*5*q*1000*L**4/(384*E*1e9*I),"note":"Elastic idealization only; excludes self-weight unless included in q, cracking, creep, combinations and capacity checks."}
def drainage(length,fall_mm):
    return {"gradient_percent":fall_mm/1000/length*100,"gradient_ratio":length/(fall_mm/1000) if fall_mm else None,"note":"Geometric slope only; no hydraulic sizing."}
