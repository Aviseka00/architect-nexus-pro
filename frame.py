import numpy as np

def solve_frame(nodes, members, loads, fixed):
    n=3*len(nodes)
    K=np.zeros((n,n)); F=np.zeros(n); elements=[]
    for m in members:
        a,b=m["a"],m["b"]
        dx,dy=np.array(nodes[b])-np.array(nodes[a]); L=float(np.hypot(dx,dy))
        if L<1e-6: raise ValueError("Zero length member")
        c,s=dx/L,dy/L; E,A,I=m["E"]*1e9,m["A"],m["I"]
        ea=E*A/L; ei=E*I
        k=np.array([[ea,0,0,-ea,0,0],[0,12*ei/L**3,6*ei/L**2,0,-12*ei/L**3,6*ei/L**2],[0,6*ei/L**2,4*ei/L,0,-6*ei/L**2,2*ei/L],[-ea,0,0,ea,0,0],[0,-12*ei/L**3,-6*ei/L**2,0,12*ei/L**3,-6*ei/L**2],[0,6*ei/L**2,2*ei/L,0,-6*ei/L**2,4*ei/L]])
        R=np.array([[c,s,0],[-s,c,0],[0,0,1]])
        T=np.zeros((6,6));T[:3,:3]=R;T[3:,3:]=R
        ix=[3*a,3*a+1,3*a+2,3*b,3*b+1,3*b+2]
        K[np.ix_(ix,ix)]+=T.T@k@T
        elements.append((ix,k,T))
    for i,v in enumerate(loads):F[3*i:3*i+3]=np.array(v)*1000
    restrained=sorted({3*i+j for i in fixed for j in range(3)})
    free=sorted(set(range(n))-set(restrained))
    u=np.zeros(n)
    if free:
        kf=K[np.ix_(free,free)]
        if np.linalg.cond(kf)>1e14:raise ValueError("Unstable or ill-conditioned frame")
        u[free]=np.linalg.solve(kf,F[free])
    reaction=K@u-F
    return {"displacements":[[float(x*1000),float(y*1000),float(z)] for x,y,z in u.reshape(-1,3)],"reactions_kN_kNm":(reaction.reshape(-1,3)/1000).tolist(),"member_local_end_forces_kN_kNm":[(k@T@u[ix]/1000).tolist() for ix,k,T in elements],"free_residual_N":float(np.linalg.norm(reaction[free])),"note":"Linear elastic planar frame, nodal loads only, fixed supports, no self weight unless entered, no buckling, nonlinear effects, capacity or code checks."}

def portal(span,height,E,A,I,vertical,horizontal):
    nodes=[[0,0],[span,0],[0,height],[span,height]]
    members=[dict(a=a,b=b,E=E,A=A,I=I) for a,b in [(0,2),(1,3),(2,3)]]
    loads=[[0,0,0],[0,0,0],[horizontal/2,-vertical/2,0],[horizontal/2,-vertical/2,0]]
    return solve_frame(nodes,members,loads,[0,1])
