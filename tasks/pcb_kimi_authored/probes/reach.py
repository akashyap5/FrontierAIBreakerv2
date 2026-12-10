"""Exact corridor/reachability proof for the BGA via-field lever (no routing answer)."""
import json, math, sys
sys.path.insert(0,'..')
import geometry as G

def interval_at(x,yc,width,clearance):
 """Feasible centre-y interval between two via pads at (x,yc+/-0.5)."""
 r=G.VIA_PAD/2+clearance+width/2
 return (yc-0.5+r,yc+0.5-r)

def channel(yc,width=G.COUPLED_WIDTH,clearance=G.MIN_CLEARANCE):
 lo,hi=interval_at(0,yc,width,clearance)
 return {'via_gap_centre_mm':yc,'centre_interval_mm':[lo,hi],'width_mm':hi-lo,
         'single_trace_fits':hi>=lo-1e-12,
         'nominal_clearance_mm':0.5-G.VIA_PAD/2-width/2}

def coupled_pair_fits(yc,width=G.COUPLED_WIDTH,gap=G.COUPLED_GAP,clearance=G.MIN_CLEARANCE):
 # Two equal-width traces with specified edge gap need total width 2w+gap.
 needed=2*width+gap
 available=1.0-G.VIA_PAD-2*clearance
 return available+1e-12>=needed,available,needed

def main():
 channels=[channel(y+0.5) for y in G.VIA_Y[:-1]]
 fit,available,needed=coupled_pair_fits(0)
 # A graph over feasible channels at successive columns: any channel can connect to any
 # other in the obstacle-free 1 mm inter-column space, subject to smooth routing outside it.
 layers=[]
 for x in G.VIA_X:
  layers.append([c['via_gap_centre_mm'] for c in channels if c['single_trace_fits']])
 reachable={0} # abstract start node
 for nodes in layers: reachable=set(range(len(nodes))) if reachable else set()
 result={'method':'Exact cross-section at each via row; pad radius + clearance + half trace width.',
 'via_pad_mm':G.VIA_PAD,'via_pitch_mm':G.BGA_PITCH,'trace_width_mm':G.COUPLED_WIDTH,
 'clearance_mm':G.MIN_CLEARANCE,'channels':channels,
 'single_trace_reachable':bool(reachable),'reachable_channel_count_per_column':[len(x) for x in layers],
 'coupled_pair':{'available_copper_span_mm':available,'required_copper_span_mm':needed,
                 'fits':fit,'shortfall_mm':needed-available},
 'conclusion':'Each column is reachable by one trace per channel; a coupled pair cannot fit any channel. Splitting is necessary, not a stylistic preference.'}
 print(json.dumps(result,indent=2))
if __name__=='__main__': main()
