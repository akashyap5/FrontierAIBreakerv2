"""Re-score free space on every calibration task, with poured copper of any net counted as open."""
import glob,json,os,re,subprocess
ROOT=os.path.expanduser("~/ee-rlvr-project/tasks/_ergo_night/"); SC="/private/tmp/claude-501/s/813011735550/scratchpad/"; M=ROOT+"thor_nets_source/measure/"
open(SC+"open_pours.py","w").write(open(M+"open.py").read().replace("m=mask(l,NEAR,True,False)","m=mask(l,NEAR,True,False)").replace("~mask(l,0)).sum()","~mask(l,0,with_zones=False)).sum()"))
find_nets=open(M+"openall.py").read().split("code=r'''")[1].split("'''")[0]
def score(name,starter,gold,nets=None):
    base=["docker","run","--rm","--network","none","--memory","2g","-v",os.path.dirname(starter)+":/s:ro","-v",os.path.dirname(gold)+":/g:ro"]
    image=["--entrypoint","python3","ee-worker:local-adb46"]
    if not nets:
        found=re.search(r"NETS (.*)",subprocess.run(base+image+["-c",find_nets%(os.path.basename(gold),os.path.basename(starter))],capture_output=True,text=True).stdout); nets=found.group(1).split("|") if found else []
    row=[name,len(nets)]
    for script in(M+"open.py",SC+"open_pours.py"):
        out=subprocess.run(base+["-v",script+":/o.py:ro"]+image+["/o.py","/s/"+os.path.basename(starter),"/g/"+os.path.basename(gold),",".join(nets)],capture_output=True,text=True)
        hit=re.search(r"RESULT (.*)",out.stdout); row.append(json.loads(hit.group(1))["free_pct"] if hit else out.stderr[-120:])
    print("%-14s nets %2d  old score %s  corrected %s"%tuple(row),flush=True)
TASKS=dict(JETSON_NETS2="jetson_nets_r2",JETSON_NETS1="jetson_nets_r1",JETSON_CLA="jetson_claude_r1",JETSON_ERG="jetson_ergo_lean_r1",THOR_PCIE2="thor_pcie_r2",THOR_PCIE3="thor_pcie_r3",MARBLE1="marble_r1",MARBLE_DQSA="marble_dqsa_r1",MARBLE_DQSB="marble_dqsb_r1",MARBLE_NEXT1="marble_next_r1",MARBLE_NEXT2="marble_next_r2",MNT1="mnt_next_r1",MNT2="mnt_next_r2",THOR_CAM1="thor_nets_r1",THOR_CAM0="thor_nets_r2")
for name,folder in TASKS.items():
    s=glob.glob(ROOT+folder+"/task_bundle/workspace/starter/*.kicad_pcb"); g=glob.glob(ROOT+folder+"/task_bundle/reference_solution/*.kicad_pcb")
    if s and g: score(name,s[0],g[0])
    else: print(name,"no board files")
b=ROOT+"thor_nets_source/board/jetson-agx-thor-baseboard.kicad_pcb"; t=open(b).read()
dp=sorted(set(re.findall(r'"([^"]*DP2[^"]*(?:[+-]|_[PN]))"',t))); print("DP2 nets",dp[:14])
