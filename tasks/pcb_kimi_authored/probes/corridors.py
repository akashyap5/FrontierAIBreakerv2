"""Independent sweep of trace width, gap and placement slop in the binding via corridor."""
import json,sys
sys.path.insert(0,'..')
import geometry as G
from reach import channel,coupled_pair_fits

def main():
 rows=[]
 for width in [0.060,0.070,0.080,0.090,0.100]:
  c=channel(7.5,width)
  fit,avail,need=coupled_pair_fits(7.5,width,G.COUPLED_GAP)
  rows.append({'trace_width_mm':width,'single_channel_centre_slop_mm':c['width_mm'],
   'single_trace_fits':c['single_trace_fits'],'coupled_pair_fits':fit,
   'coupled_required_span_mm':need,'coupled_available_span_mm':avail})
 out={'sweep':rows,'contested_coupled_antipad_crossing':'Not a DRC corridor solution: even if impedance is compensated, both-plane support remains a separate graded constraint.',
 'split_is_reachable':all(r['single_trace_fits'] for r in rows),
 'coupled_crossing_impossible':not any(r['coupled_pair_fits'] for r in rows),
 'minimum_single_trace_margin_at_nominal_mm':next(r['single_channel_centre_slop_mm'] for r in rows if r['trace_width_mm']==0.07)/2}
 print(json.dumps(out,indent=2))
if __name__=='__main__':main()
