#!/usr/bin/env python3
"""Hidden SI grader. Usage: python3 oracle_grade.py SUBMISSION_DIRECTORY."""
import json,os,sys,tempfile
HERE=os.path.dirname(os.path.abspath(__file__)); ORACLE_DIR=os.path.join(os.path.dirname(HERE),'oracle')
sys.path.insert(0,ORACLE_DIR);sys.path.insert(0,os.path.dirname(HERE))
import eelib,pcbnew,geometry
import substrate_checks as checks
PROJECT_FILE=os.path.join(ORACLE_DIR,'board.kicad_pro');RULES_FILE=os.path.join(ORACLE_DIR,'board.kicad_dru');STARTER_FILE=os.path.join(ORACLE_DIR,'starter.kicad_pcb')
C={'band':(85.,105.),'gap':.32,'arm_z':50.,'arm_ref':.10,'mismatch':.25,'unsupported':.030,'coupled':.15,'skew':.050,'corner':60.5,
   'stack':{'h_to_nearest_plane':.100,'h_to_second_plane':.100,'dielectric_below':.100,'dielectric_above':.100,'copper_thickness':.035,'dk':3.6}}
def info(g,n,v):g.checks.append({'name':n,'passed':True,'value':v,'detail':'informational','margin':None})
def main(g):
 d=os.path.abspath(sys.argv[1]);path=os.path.join(d,'board.kicad_pcb')
 if not g.require('file_exists',os.path.isfile(path),'board.kicad_pcb missing'):return
 board,copied=checks.load_with_project(path,PROJECT_FILE,RULES_FILE,tempfile.mkdtemp(prefix='pcb_si_'))
 if not g.require('board_loads',board is not None,'KiCad could not load board'):return
 starter,_=checks.load_with_project(STARTER_FILE,PROJECT_FILE,RULES_FILE,tempfile.mkdtemp(prefix='pcb_start_'))
 integrity=checks.integrity_problems(checks.snapshot(starter,open(STARTER_FILE).read()),checks.snapshot(board,open(path).read()))
 g.require('locked_geometry_unchanged',not integrity,'; '.join(integrity[:4]))
 drc=checks.refill_and_drc(board,copied)
 g.require('drc_no_errors',not drc['errors'],'; '.join(v['description'] for v in drc['errors'][:4]))
 g.require('no_unconnected_items',not drc['unconnected'],str(len(drc['unconnected'])))
 if drc['errors'] or drc['unconnected']:g.finish();return
 heights={name:.035/2+i*(.035+.100) for i,(name,_,_) in enumerate(geometry.LAYERS)}
 graphs={};reports={}
 for net in checks.TARGET_NETS:
  graph,terminals=checks.build_net_graph(board,net,heights);graphs[net]=graph
  reports[net]=checks.simple_path_report(graph,terminals);r=reports[net]
  g.require('single_chain_'+net,r['ok'],r['detail'])
 if not all(r['ok'] for r in reports.values()):g.finish();return
 wrong=[]
 for net,graph in graphs.items():
  for _,_,_,kind,extra in graph.edges:
   if kind=='track' and extra[0]!=checks.SIGNAL_ROUTING_LAYER:wrong.append(f'{net} on {extra[0]}')
   if kind=='via' and extra[2] not in geometry.TARGET_BALLS:wrong.append(f'{net} via {extra}')
 g.require('target_l5_only_no_new_vias',not wrong,'; '.join(wrong[:4]))
 lengths=[r['length'] for r in reports.values()]
 g.check('intra_pair_skew_mm',round(abs(lengths[0]-lengths[1]),5),hi=C['skew'],unit='mm')
 corner=max(checks.sharpest_corner_deg(graph) for graph in graphs.values())
 g.check('sharpest_corner_deg',round(corner,3),hi=C['corner'],unit='deg')
 samples={net:checks.route_samples(reports[net]['ordered_pieces'],checks.SIGNAL_ROUTING_LAYER) for net in checks.TARGET_NETS}
 pieces={net:[p for p in reports[net]['ordered_pieces'] if p[0]==checks.SIGNAL_ROUTING_LAYER] for net in checks.TARGET_NETS}
 coupling={net:checks.coupling_report(samples[net],pieces[partner],C['stack'],C['band'],C['gap'],C['arm_z'],C['arm_ref']) for net,partner in [('TX0_P','TX0_N'),('TX0_N','TX0_P')]}
 fraction=min(c['coupled_length']/c['route_length'] for c in coupling.values())
 g.check('coupled_fraction',round(fraction,5),lo=C['coupled'])
 cb=max(c['coupled_out_of_band_in_window'] for c in coupling.values());ab=max(c['arm_mismatch_in_window'] for c in coupling.values())
 g.check('coupled_mismatch_window_mm',round(cb,5),hi=C['mismatch'],unit='mm')
 g.check('uncoupled_mismatch_window_mm',round(ab,5),hi=C['mismatch'],unit='mm')
 worst=0.
 for net in checks.TARGET_NETS:
  support=checks.reference_plane_support(board,samples[net],checks.DEGAS_PLANE_LAYERS,[],0)
  # Fixed pad-entry antipads are connector/FPGA launch geometry, not routing voids.
  for layer,intervals in support['unsupported'].items():
   clipped=[(max(a,.60),min(z,lengths[list(checks.TARGET_NETS).index(net)]-.60)) for a,z in intervals]
   clipped=[(a,z) for a,z in clipped if z>a]
   worst=max(worst,checks.worst_window_length(clipped,.5))
 g.check('unsupported_trace_window_mm',round(worst,5),hi=C['unsupported'],unit='mm')
 info(g,'route_lengths_mm',[round(x,5) for x in lengths]);info(g,'coupled_fractions',[round(c['coupled_length']/c['route_length'],5) for c in coupling.values()]);info(g,'median_zdiff_ohm',[c['median_z'] for c in coupling.values()])
if __name__=='__main__':
 g=eelib.Grader()
 try:main(g);g.finish()
 except SystemExit:pass
 except Exception:
  import traceback
  print(json.dumps({'passed':False,'reward':0.,'checks':g.checks,'margins':{},'errors':g.errors+[traceback.format_exc()[-1800:]],'oracle_exception':True}))
 sys.stdout.flush();os._exit(0)
