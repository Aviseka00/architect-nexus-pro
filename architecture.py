"""Concept geometry in metres, Y vertical. Not construction documentation."""
def generate(s):
    elements=[]
    def add(kind,center,size,level,material):
        elements.append(dict(id=f"E{len(elements)+1:05}",kind=kind,center=center,size=size,level=level,material=material))
    edges={}
    for r in s["rooms"]:
        if r["name"] in ("Courtyard","Terrace"):continue
        x,z,w,d=[r[k]*.3048 for k in ("x","y","w","d")]
        l=r["level"];y=l*3.35
        add("slab",[x+w/2,y-.09,z+d/2],[w,.18,d],l,"concrete")
        add("ceiling",[x+w/2,y+3.26,z+d/2],[w,.18,d],l,"concrete")
        for axis,p,a,b in [("x",x,z,z+d),("x",x+w,z,z+d),("z",z,x,x+w),("z",z+d,x,x+w)]:
            edges.setdefault((l,axis,round(p,5)),[]).append((round(a,5),round(b,5)))
    for (l,axis,p),intervals in edges.items():
        cuts=sorted({v for ab in intervals for v in ab})
        for a,b in zip(cuts,cuts[1:]):
            count=sum(u<=a+1e-6 and v>=b-1e-6 for u,v in intervals)
            if not count:continue
            y=l*3.35;length=b-a
            def wall(lo,hi,bottom,height,kind="wall",material="masonry"):
                if hi-lo<1e-5:return
                c=(lo+hi)/2
                add(kind,[p,y+bottom+height/2,c] if axis=="x" else [c,y+bottom+height/2,p],[.18,height,hi-lo] if axis=="x" else [hi-lo,height,.18],l,material)
            if count==1 and length>2.2:
                lo=a+length*.2;hi=b-length*.2
                wall(a,lo,0,3.17);wall(hi,b,0,3.17)
                wall(lo,hi,0,.85);wall(lo,hi,2.65,.52)
                wall(lo,hi,.85,1.8,"window","glass")
            else:wall(a,b,0,3.17)
    return {"units":"m","elements":elements,"limitations":["No verified circulation or doors","Window positions are heuristic","No structural or regulatory approval"]}
