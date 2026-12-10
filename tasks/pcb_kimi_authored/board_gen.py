"""Generate a locked 12-layer FPGA board and reference L5 differential routes."""
import json, math, os
import geometry as G

KICAD_IDS={name:i for i,(name,_,_) in enumerate(G.LAYERS)}
NET_NAMES=['','GND','TX0_P','TX0_N']+[f'NC_{x}_{y}' for x in range(12) for y in range(12)]
NET_INDEX={n:i for i,n in enumerate(NET_NAMES)}
PLANE_LAYERS=['In1.Cu','In3.Cu','In5.Cu','In6.Cu','In8.Cu','In10.Cu']
ROUTE_Y=12.0
CHANNEL_Y=[7.5,8.5,9.5,10.5,12.5,13.5,14.5,15.5]
SPLIT_X=7.8
JOIN_X=14.4

def fmt(x):
 s=f'{x:.6f}'.rstrip('0').rstrip('.')
 return '0' if s in ('','-0') else s

def netref(n): return f'(net {NET_INDEX[n]} "{n}")'
def netnum(n): return f'(net {NET_INDEX[n]})'
def dedupe(ps):
 out=[]
 for p in ps:
  if not out or math.dist(p,out[-1])>1e-7: out.append(tuple(p))
 return out

class Board:
 def __init__(self): self.tracks=[]; self.vias=[]
 def track(self,net,layer,width,a,b):
  if math.dist(a,b)>1e-8: self.tracks.append((net,layer,width,a,b))
 def polyline(self,net,layer,width,points):
  for a,b in zip(points,points[1:]): self.track(net,layer,width,a,b)

def circle_points(c,r,n=32):
 return [(c[0]+r*math.cos(2*math.pi*i/n),c[1]+r*math.sin(2*math.pi*i/n)) for i in range(n)]

def stackup_lines():
 lines=['    (stackup','      (layer "F.Mask" (type "Top Solder Mask") (thickness 0.015))']
 for i,(layer,_,_) in enumerate(G.LAYERS):
  lines.append(f'      (layer "{layer}" (type "copper") (thickness {fmt(G.COPPER_THICKNESS)}))')
  if i<len(G.LAYERS)-1:
   lines.append(f'      (layer "dielectric {i+1}" (type "prepreg") (thickness {fmt(G.DIELECTRIC_HEIGHT)}) (material "low-loss FR4") (epsilon_r {G.DK}) (loss_tangent {G.DF}))')
 lines += ['      (layer "B.Mask" (type "Bottom Solder Mask") (thickness 0.015))','      (copper_finish "ENIG")','      (dielectric_constraints no)','    )']
 return lines

def header_lines():
 total=len(G.LAYERS)*G.COPPER_THICKNESS+(len(G.LAYERS)-1)*G.DIELECTRIC_HEIGHT+0.03
 lines=['(kicad_pcb (version 20221018) (generator "pcbnew")',f'  (general (thickness {fmt(total)}))','  (paper "A3")','  (layers']
 lines += [f'    ({KICAD_IDS[n]} "{n}" signal "{task}")' for n,task,_ in G.LAYERS]
 lines += ['    (32 "B.Adhes" user "B.Adhesive")','    (33 "F.Adhes" user "F.Adhesive")','    (34 "B.Paste" user)','    (35 "F.Paste" user)','    (36 "B.SilkS" user "B.Silkscreen")','    (37 "F.SilkS" user "F.Silkscreen")','    (38 "B.Mask" user)','    (39 "F.Mask" user)','    (40 "Dwgs.User" user "User.Drawings")','    (44 "Edge.Cuts" user)','    (45 "Margin" user)','    (46 "B.CrtYd" user "B.Courtyard")','    (47 "F.CrtYd" user "F.Courtyard")','    (48 "B.Fab" user)','    (49 "F.Fab" user)','  )','  (setup']+stackup_lines()+['    (pad_to_mask_clearance 0)','    (allow_soldermask_bridges_in_footprints yes)','  )']
 lines += [f'  (net {i} "{n}")' for i,n in enumerate(NET_NAMES)]
 return lines

def via_line(net,p,size=G.VIA_PAD,drill=G.VIA_DRILL,locked=True):
 return f'  (via {"(locked yes) " if locked else ""}(at {fmt(p[0])} {fmt(p[1])}) (size {fmt(size)}) (drill {fmt(drill)}) (layers "F.Cu" "B.Cu") {netnum(net)})'

def track_line(net,layer,w,a,b):
 return f'  (segment (start {fmt(a[0])} {fmt(a[1])}) (end {fmt(b[0])} {fmt(b[1])}) (width {fmt(w)}) (layer "{layer}") {netnum(net)})'

def polygon_text(points):
 return '(pts '+' '.join(f'(xy {fmt(x)} {fmt(y)})' for x,y in points)+')'
def keepout_lines(name,layer,points):
 return [f'  (zone (net 0) (net_name "") (layer "{layer}") (name "{name}") (hatch edge 0.05)',
  '    (connect_pads (clearance 0))','    (min_thickness 0.05)',
  '    (keepout (tracks allowed) (vias allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))',
  '    (fill (thermal_gap 0.02) (thermal_bridge_width 0.02))',f'    (polygon {polygon_text(points)})','  )']

def footprint_lines():
 lines=['  (footprint "FPGA_BGA_1mm" (locked yes) (layer "F.Cu") (at 0 0) (attr through_hole)','    (fp_text reference "U1" (at 8 1.5) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))']
 for x in range(G.BGA_SHAPE[0]):
  for y in range(G.BGA_SHAPE[1]):
   nc=f'NC_{x}_{y}'
   p=(G.BGA_ORIGIN[0]+x,G.BGA_ORIGIN[1]+y)
   if p not in G.TARGET_BALLS:
    lines.append(f'    (pad "A{x+1}_{y+1}" smd circle (at {fmt(p[0])} {fmt(p[1])}) (size {G.BGA_PAD} {G.BGA_PAD}) (layers "F.Cu") {netref(nc)})')
 lines.append('  )')
 lines += ['  (footprint "EDGE_CONNECTOR" (locked yes) (layer "F.Cu") (at 0 0) (attr through_hole)','    (fp_text reference "J1" (at 27 10.5) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))']
 for i,p in enumerate(G.CONNECTOR_PADS):
  lines.append(f'    (pad "{i+1}" thru_hole rect (at {fmt(p[0])} {fmt(p[1])}) (size 0.6 0.45) (drill 0.3) (layers "*.Cu") {netref(G.TARGET_NETS[i])})')
 lines.append('  )')
 return lines

def plane_zone_lines(layer):
 outline=[(0.2,0.2),(31.8,0.2),(31.8,23.8),(0.2,23.8)]
 return [f'  (zone (net 1) (net_name "GND") (layer "{layer}") (name "GND_{layer}") (hatch edge 0.05)',
  '    (connect_pads (clearance 0.025))','    (min_thickness 0.05)',
  '    (fill yes (thermal_gap 0.02) (thermal_bridge_width 0.02))',f'    (polygon {polygon_text(outline)})','  )']

def board_text(board):
 lines=header_lines()+footprint_lines()
 lines += ['  (gr_rect (start 0 0) (end 32 24) (stroke (width 0.02) (type default)) (fill none) (layer "Edge.Cuts"))']
 for layer in PLANE_LAYERS: lines += plane_zone_lines(layer)
 for i,p in enumerate(G.VIA_CENTRES):
  for layer in G.DEGAS_PLANE_LAYERS:
   lines += keepout_lines(f'ANTIPAD_{layer}_{i}',layer,circle_points(p,0.32))
 for p in G.VIA_CENTRES: lines.append(via_line('GND',p))
 # Fixed L5 landing pads connect the FPGA fanout and connector to the permitted routing layer.
 for net,p in zip(G.TARGET_NETS,G.TARGET_BALLS):
  lines.append(f'  (via blind (locked yes) (at {fmt(p[0])} {fmt(p[1])}) (size 0.45) (drill 0.25) (layers "F.Cu" "In4.Cu") {netnum(net)})')
 lines += [track_line(*t) for t in board.tracks]
 lines += [via_line(*v,locked=False) for v in board.vias]
 lines.append(')')
 return '\n'.join(lines)+'\n'

DESIGN_RULES={'allow_blind_buried_vias':True,'allow_microvias':True,'max_error':0.001,'min_clearance':G.MIN_CLEARANCE,'min_copper_edge_clearance':G.BOARD_EDGE_CLEARANCE,'min_hole_clearance':0.05,'min_hole_to_hole':0.05,'min_through_hole_diameter':0.20,'min_track_width':G.MIN_TRACK_WIDTH,'min_via_annular_width':0.075,'min_via_diameter':0.40,'min_hole_clearance':0.05,'solder_mask_clearance':0.0,'solder_mask_min_width':0.0,'use_height_for_length_calcs':True}
def project_json():
 c={'name':'Default','clearance':0.020,'track_width':G.COUPLED_WIDTH,'via_diameter':G.VIA_PAD,'via_drill':G.VIA_DRILL,'microvia_diameter':0.4,'microvia_drill':0.2,'diff_pair_gap':G.COUPLED_GAP,'diff_pair_via_gap':0.25,'diff_pair_width':G.COUPLED_WIDTH,'bus_width':12.0,'line_style':0,'wire_width':6.0,'pcb_color':'rgba(0,0,0,0)','schematic_color':'rgba(0,0,0,0)'}
 return json.dumps({'board':{'design_settings':{'defaults':{},'rules':DESIGN_RULES,'rule_severities':{'via_dangling':'ignore','isolated_copper':'ignore'}}},'meta':{'filename':'board.kicad_pro','version':1},'net_settings':{'classes':[c],'meta':{'version':3}}},indent=2)
RULES_TEXT='''(version 1)
(rule "pcb_clearance" (constraint clearance (min 0.1mm)))
(rule "gnd_plane_same_net" (condition "A.Type == 'Via' && B.Type == 'Zone' && A.NetName == 'GND'") (constraint clearance (min 0.02mm)))
(rule "pcb_width" (constraint track_width (min 0.06mm) (max 0.1mm)))
(rule "edge" (constraint edge_clearance (min 0.2mm)))
(rule "target L5 only"
 (condition "(A.NetName == 'TX0_P' || A.NetName == 'TX0_N') && A.Type == 'Track' && A.Layer != 'In4.Cu'")
 (constraint disallow track))
'''

def starter_board(): return Board()

def route_paths(alternate=False):
 paths=[]
 for idx,(start,end) in enumerate(zip(G.TARGET_BALLS,G.CONNECTOR_PADS)):
  side=-1 if idx==0 else 1;lane=ROUTE_Y+side*G.COUPLED_CENTRE_PITCH/2
  channel=([0] if not alternate else [2]) if idx==0 else ([7] if not alternate else [5])
  y=CHANNEL_Y[channel[0]]
  # Horizontal through all three via columns. 45-degree entry and exit ramps.
  pts=[start,(6.2,start[1]),(6.2+abs(y-start[1]),y),(13.1,y),(13.1+abs(lane-y),lane),(25.0,lane),(26.0,end[1]),end]
  paths.append(dedupe(pts))
 lengths=[sum(math.dist(a,b) for a,b in zip(p,p[1:])) for p in paths]
 shorter=0 if lengths[0]<lengths[1] else 1;p=paths[shorter]
 base=[q for q in p if q[0]<20];tail=[q for q in p if q[0]>=25];sign=-1 if shorter==0 else 1
 lane=ROUTE_Y+side_for(shorter)*G.COUPLED_CENTRE_PITCH/2
 def with_offset(off):
  q=base+[(20.0,lane),(20.0+off,lane+sign*off),(23.0-off,lane+sign*off),(23.0,lane)]
  return dedupe(q+tail)
 lo,hi=0.,1.4
 for _ in range(60):
  mid=(lo+hi)/2;q=with_offset(mid);length=sum(math.dist(a,b) for a,b in zip(q,q[1:]))
  if length<max(lengths):lo=mid
  else:hi=mid
 paths[shorter]=with_offset((lo+hi)/2)
 return paths

def side_for(idx): return -1 if idx==0 else 1

def golden_board(alternate=False,fault=None):
 b=Board(); paths=route_paths(alternate)
 for idx,(net,path) in enumerate(zip(G.TARGET_NETS,paths)):
  if fault=='skew' and idx==1:
   # Shallow 45-degree dogleg adds length without introducing a corner violation.
   p=path[:];p.insert(-2,(25.0,ROUTE_Y+0.35));path=p
  if fault=='sharp':
   # Identical added path length on both nets; P has a 90-degree corner, N remains 45 degrees.
   if idx==0:path=[path[0],(6.2,path[0][1]),(6.2,path[2][1])]+path[2:]
   else:
    # Add a compensating 45-degree detour outside the field, solved approximately by a fixed bump.
    path=path[:-4]+[(20.0,ROUTE_Y+0.185),(20.5,ROUTE_Y+0.685),(23.0,ROUTE_Y+0.685),(23.5,ROUTE_Y+0.185)]+path[-4:]
  if fault=='stub' and idx==0:
   b.track(net,G.SIGNAL_ROUTING_LAYER,G.COUPLED_WIDTH,(18,11.84),(18,10.9))
  if fault=='sharp' and idx==0:
   # Replace one 45-degree entry by a right-angle dogleg with identical Manhattan length.
   path=[path[0],(6.2,path[0][1]),(6.2,path[2][1])]+path[2:]
  if fault=='wrong_layer' and idx==0:
   b.vias.append((net,(18,11.84),0.5,0.25)); b.vias.append((net,(18.4,11.84),0.5,0.25))
   b.track(net,'In2.Cu',0.07,(18,11.84),(18.4,11.84))
  b.polyline(net,G.SIGNAL_ROUTING_LAYER,G.COUPLED_WIDTH,path)
 return b

def write_outputs(root='bundle'):
 os.makedirs(root+'/workspace',exist_ok=True); os.makedirs(root+'/oracle',exist_ok=True)
 for name,b in [('board',starter_board()),('golden',golden_board())]:
  open(f'{root}/workspace/{name}.kicad_pcb','w').write(board_text(b))
 open(root+'/workspace/board.kicad_pro','w').write(project_json())
 open(root+'/workspace/board.kicad_dru','w').write(RULES_TEXT)
