from frame import solve_frame
def building_frame(s,E,A,I,gravity,lateral):
    xs=sorted({round(r["x"]*.3048,5) for r in s["rooms"] if r["level"]==0}|{round((r["x"]+r["w"])*.3048,5) for r in s["rooms"] if r["level"]==0})
    n=len(xs); levels=s["floors"]
    nodes=[[x,l*3.3528] for l in range(levels+1) for x in xs]
    members=[]
    for l in range(1,levels+1):
        for i in range(n): members.append(dict(a=(l-1)*n+i,b=l*n+i,E=E,A=A,I=I))
        for i in range(n-1): members.append(dict(a=l*n+i,b=l*n+i+1,E=E,A=A,I=I))
    loads=[[0,0,0] for _ in nodes]
    for l in range(1,levels+1):
        for i in range(n): loads[l*n+i]=[lateral/n,-gravity/n,0]
    result=solve_frame(nodes,members,loads,list(range(n)))
    return dict(nodes=nodes,members=members,results=result,note="One representative planar frame derived from room x boundaries, not a whole-building 3D model. User-entered total nodal loads per storey; no automatic tributary loads or capacity verification.")
