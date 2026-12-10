"""Build the PCB task bundle and grade all controls with its own hidden grader."""
import json,os,shutil,subprocess,sys
ROOT=os.path.dirname(os.path.abspath(__file__));PARENT=os.path.dirname(ROOT)
sys.path.insert(0,ROOT);import board_gen as B
BUNDLE=os.path.join(ROOT,'bundle')
CONTROLS={'reference':'pass','alternate':'pass','neg_stub':'fail: single_chain_TX0_P'}
def write_bundle():
 shutil.rmtree(BUNDLE,ignore_errors=True)
 for d in ['workspace','oracle','oracle_src','controls']:os.makedirs(os.path.join(BUNDLE,d))
 open(BUNDLE+'/workspace/board.kicad_pcb','w').write(B.board_text(B.starter_board()))
 open(BUNDLE+'/oracle/starter.kicad_pcb','w').write(B.board_text(B.starter_board()))
 for n,t in [('board.kicad_pro',B.project_json()),('board.kicad_dru',B.RULES_TEXT)]:open(BUNDLE+'/oracle/'+n,'w').write(t)
 for n in ['geometry.py','zdiff2d.py']:shutil.copy(ROOT+'/'+n,BUNDLE+'/'+n)
 shutil.copy(PARENT+'/eelib.py',BUNDLE+'/oracle/eelib.py')
 for n in ['oracle_grade.py','substrate_checks.py']:shutil.copy(ROOT+'/oracle_src/'+n,BUNDLE+'/oracle_src/'+n)
 for name in CONTROLS:
  d=BUNDLE+'/controls/'+name;os.makedirs(d)
  fault=name[4:] if name.startswith('neg_') else None
  board=B.golden_board(alternate=name=='alternate',fault=fault)
  open(d+'/board.kicad_pcb','w').write(B.board_text(board))
def grade_all():
 results={}
 for name in CONTROLS:
  p=subprocess.run([sys.executable,BUNDLE+'/oracle_src/oracle_grade.py',BUNDLE+'/controls/'+name],capture_output=True,text=True)
  try:r=json.loads(p.stdout.strip().splitlines()[-1])
  except Exception:r={'passed':False,'errors':['grader output parse failure',p.stdout[-500:],p.stderr[-500:]]}
  results[name]=r
 return results
if __name__=='__main__':
 write_bundle();results=grade_all();open(ROOT+'/control_grades.json','w').write(json.dumps(results,indent=2))
 expected={n:('pass' if r['passed'] else 'fail: '+next((c['name'] for c in r['checks'] if not c['passed']),'unknown')) for n,r in results.items()}
 open(ROOT+'/controls_expected.json','w').write(json.dumps(expected,indent=2));print(json.dumps(expected,indent=2))
