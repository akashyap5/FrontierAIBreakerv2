"""Space a routing solution uses up. usage: used.py STARTER LABEL=BOARD [LABEL=BOARD ...]
A spot is usable when a new 0.10 mm trace could be centred there: 0.20 mm to other signals, 0.10 mm to ground copper, board edge kept clear.
Poured copper counts as usable because it clears around new traces. Per board: area used up, small pockets cut off, copper area."""
import sys,json,math,pcbnew,numpy as np
from PIL import Image,ImageDraw
from scipy import ndimage
PX=0.05; HALF=0.05; SIG=0.20; GND=0.10; POCKET_MM2=25.0; MARGIN=5.0
mm=pcbnew.ToMM; IU=pcbnew.FromMM
starter=pcbnew.LoadBoard(sys.argv[1]); boards=[(a.split("=",1)[0],pcbnew.LoadBoard(a.split("=",1)[1])) for a in sys.argv[2:]]
key=lambda t:(t.GetNetname(),t.GetLayer(),t.GetStart().x,t.GetStart().y,t.GetEnd().x,t.GetEnd().y,t.Type())
base={key(t) for t in starter.GetTracks()}; added={n:[t for t in b.GetTracks() if key(t) not in base] for n,b in boards}
targets={t.GetNetname() for v in added.values() for t in v if t.GetNetname().split("/")[-1]!="GND"}
pts=[(mm(e.x),mm(e.y)) for v in added.values() for t in v for e in(t.GetStart(),t.GetEnd())]
x0=min(p[0] for p in pts)-MARGIN;y0=min(p[1] for p in pts)-MARGIN;W=int((max(p[0] for p in pts)+MARGIN-x0)/PX)+1;H=int((max(p[1] for p in pts)+MARGIN-y0)/PX)+1
isg=lambda n:n.split("/")[-1].upper() in("GND","GNDA","DGND","PGND","") 
def paint(d,poly):
    for i in range(poly.OutlineCount()):
        o=poly.Outline(i); q=[((mm(o.CPoint(k).x)-x0)/PX,(mm(o.CPoint(k).y)-y0)/PX) for k in range(o.PointCount())]
        if len(q)>2: d.polygon(q,fill=1)
def blocked(items,l):
    im=Image.new("1",(W,H),0); d=ImageDraw.Draw(im)
    for t in items:
        if not(t.IsOnLayer(l) or (hasattr(t,"GetDrillSize") and t.GetDrillSize().x>0)): continue
        p=pcbnew.SHAPE_POLY_SET(); t.TransformShapeToPolygon(p,l,IU(HALF+(GND if isg(t.GetNetname()) else SIG)),IU(0.01),pcbnew.ERROR_INSIDE); paint(d,p)
    return np.array(im)
edge=pcbnew.SHAPE_POLY_SET(); starter.GetBoardPolygonOutlines(edge); im=Image.new("1",(W,H),0); paint(ImageDraw.Draw(im),edge); inside=np.array(im)
fixed=[t for t in starter.GetTracks()]+[p for p in starter.GetPads()]
layers=sorted({t.GetLayer() for v in added.values() for t in v if t.Type()!=pcbnew.PCB_VIA_T}); free0={l:inside&~blocked(fixed,l) for l in layers}; a=PX*PX
def big(mask): 
    lab,n=ndimage.label(mask); s=ndimage.sum_labels(mask,lab,range(n+1)) if n else np.array([0]); return (s*a>=POCKET_MM2)[lab]&mask
big0={l:big(free0[l]) for l in layers}
for n,v in added.items():
    used=pocket=0; per={}; 
    for l in layers:
        f1=free0[l]&~blocked(v,l); u=float((free0[l]&~f1).sum())*a; p=float((big0[l]&f1&~big(f1)).sum())*a; used+=u; pocket+=p; per[starter.GetLayerName(l)]=round(u,1)
    seg=[t for t in v if t.Type()!=pcbnew.PCB_VIA_T and t.GetNetname() in targets]; L=sum(mm(int(t.GetLength())) for t in seg); cu=sum(mm(int(t.GetLength()))*mm(t.GetWidth()) for t in seg)
    print("RESULT",json.dumps({"board":n,"nets":len(targets),"trace_mm":round(L,1),"copper_mm2":round(cu,1),"used_mm2":round(used,1),"pockets_mm2":round(pocket,1),"total_mm2":round(used+pocket,1),"mm2_per_mm":round((used+pocket)/L,3),"per_layer":per}))
