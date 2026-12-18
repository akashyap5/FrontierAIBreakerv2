"""How open is a routing task: run in the KiCad container on STARTER and GOLD. Prints one JSON line."""
import sys,json,math,pcbnew,numpy as np
from PIL import Image,ImageDraw
PX=0.05; PAIR_HALF=0.20; SIG=0.25; GNDC=0.15; NEAR=0.5
MM=pcbnew.ToMM; IU=pcbnew.FromMM
starter=pcbnew.LoadBoard(sys.argv[1]); gold=pcbnew.LoadBoard(sys.argv[2]); targets=set(sys.argv[3].split(","))
isgnd=lambda n: n.upper().split("/")[-1] in("GND","GNDA","GNDREF","DGND","PGND","VSS") 
gt=[t for t in gold.GetTracks() if t.GetNetname() in targets]
segs=[t for t in gt if t.Type()!=pcbnew.PCB_VIA_T]; vias=[t for t in gt if t.Type()==pcbnew.PCB_VIA_T]
by={}
for t in segs: by.setdefault(t.GetLayer(),[]).append(t)
total=sum(MM(int(t.GetLength())) for t in segs)
layers=[l for l in by if sum(MM(int(t.GetLength())) for t in by[l])>=0.1*total]
def hull(pts):
    pts=sorted(set(pts)); 
    def half(ps):
        h=[]
        for p in ps:
            while len(h)>1 and (h[-1][0]-h[-2][0])*(p[1]-h[-2][1])-(h[-1][1]-h[-2][1])*(p[0]-h[-2][0])<=0: h.pop()
            h.append(p)
        return h[:-1]
    return half(pts)+half(pts[::-1])
pads=[p for p in starter.GetPads() if p.GetNetname() in targets]
P=[(MM(e.x),MM(e.y)) for t in segs for e in(t.GetStart(),t.GetEnd())]+[(MM(p.GetPosition().x),MM(p.GetPosition().y)) for p in pads]
P=[(x+dx,y+dy) for x,y in P for dx,dy in((1,0),(-1,0),(0,1),(0,-1))]
x0=min(p[0] for p in P);y0=min(p[1] for p in P);W=int((max(p[0] for p in P)-x0)/PX)+1;H=int((max(p[1] for p in P)-y0)/PX)+1
reg=Image.new("1",(W,H),0); ImageDraw.Draw(reg).polygon([((x-x0)/PX,(y-y0)/PX) for x,y in hull(P)],fill=1); reg=np.array(reg)
def paint(d,poly):
    for i in range(poly.OutlineCount()):
        o=poly.Outline(i); pts=[((MM(o.CPoint(k).x)-x0)/PX,(MM(o.CPoint(k).y)-y0)/PX) for k in range(o.PointCount())]
        if len(pts)>2: d.polygon(pts,fill=1)
def items(board,l):
    for t in board.GetTracks():
        if t.IsOnLayer(l) and t.GetNetname() not in targets: yield t
    for p in board.GetPads():
        if p.GetNetname() in targets: continue
        if p.IsOnLayer(l) or p.GetDrillSize().x>0: yield p
def mask(l,extra,signals_only=False,with_zones=True):
    im=Image.new("1",(W,H),0); d=ImageDraw.Draw(im)
    for t in items(starter,l):
        g=isgnd(t.GetNetname()) or not t.GetNetname()
        if signals_only and g: continue
        poly=pcbnew.SHAPE_POLY_SET(); t.TransformShapeToPolygon(poly,l,IU(extra if signals_only else PAIR_HALF+(GNDC if g else SIG)),IU(0.01),pcbnew.ERROR_INSIDE); paint(d,poly)
    if with_zones:
        for z in starter.Zones():
            if z.GetIsRuleArea() or not z.IsOnLayer(l) or isgnd(z.GetNetname()) or not z.GetNetname(): continue
            f=pcbnew.SHAPE_POLY_SET(z.GetFilledPolysList(l)); f.Inflate(IU(PAIR_HALF+GNDC),pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS,IU(0.02))
            im2=Image.new("1",(W,H),0); d2=ImageDraw.Draw(im2)
            for i in range(f.OutlineCount()):
                o=f.Outline(i); d2.polygon([((MM(o.CPoint(k).x)-x0)/PX,(MM(o.CPoint(k).y)-y0)/PX) for k in range(o.PointCount())],fill=1)
                for h in range(f.HoleCount(i)):
                    o=f.Hole(i,h); pts=[((MM(o.CPoint(k).x)-x0)/PX,(MM(o.CPoint(k).y)-y0)/PX) for k in range(o.PointCount())]
                    if len(pts)>2: d2.polygon(pts,fill=0)
            im.paste(1,mask=im2)
    return np.array(im)
out={"nets":len(targets),"mm":round(total,1),"vias":len(vias),"area_mm2":round(float(reg.sum())*PX*PX,0),"layers":{}}
near=0;nl=0
for l in by:
    L=sum(MM(int(t.GetLength())) for t in by[l]); m=mask(l,NEAR,True,False); hit=0;n=0
    for t in by[l]:
        a,b=t.GetStart(),t.GetEnd(); ln=MM(int(t.GetLength())); k=max(1,int(ln/0.1)); w=MM(t.GetWidth())/2; dx=MM(b.x-a.x);dy=MM(b.y-a.y);q=math.hypot(dx,dy) or 1
        for i in range(k):
            f=(i+.5)/k; c=False
            for s in(-1,0,1):
                X=int((MM(a.x)+f*dx-s*w*dy/q-x0)/PX);Y=int((MM(a.y)+f*dy+s*w*dx/q-y0)/PX); c|=bool(m[min(max(Y,0),H-1),min(max(X,0),W-1)])
            hit+=c*ln/k
    near+=hit
    if l in layers: out["layers"][starter.GetLayerName(l)]={"mm":round(L,1),"free_pct":round(100*float((reg&~mask(l,0,with_zones=False)).sum())/float(reg.sum()),1),"near_pct":round(100*hit/L,1)}
out["near_pct"]=round(100*near/total,1)
lay=out["layers"].values(); out["free_pct"]=round(sum(v["free_pct"]*v["mm"] for v in lay)/sum(v["mm"] for v in lay),1)
print("RESULT "+json.dumps(out))
