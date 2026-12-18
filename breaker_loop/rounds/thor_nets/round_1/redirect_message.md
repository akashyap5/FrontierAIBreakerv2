Operator update for this task (camera 1). Where it differs from earlier instructions, this wins.

Stop the stack-up search. Keep the stack-up that is in `board/` exactly as it is.

- What this experiment tests: little free space, and routes with many bends and unusual shapes. Prefer the pairs whose
  original lengths match each other most closely, and state that pair-to-pair limit in the solver prompt.
- Enforce impedance wherever the original can meet it, with a relaxed band. Cameras (variants 1 and 2): 90 ohm, one
  20% band; on the stack-up in `board/`, which stays unchanged, the original is near 75 ohm. DisplayPort (variant 3):
  85 ohm, one 10% band; dielectric 7 at 0.12 mm and dielectric 8 at 0.24 mm put the original near 78 ohm. Per net, the
  minimum share of checked length inside the band is set from the original.
- Only if the original cannot meet its band, grade trace width and gap instead, against the class in the board's own
  rule file (`board/*.kicad_dru`), and say in the prompt only that this file sets the geometry of these nets.
- Tell the solver as little as possible. The prompt gives the job, the endpoints, the stack-up, the impedance target
  with its band, the pair-to-pair limit and the files to hand in: one plain line each, no advice and no explanation.
  Never print a trace width or gap. When impedance is graded, also take the width and gap values out of the solver's
  copy of the rule and project files (keep clearances and minimum sizes) and use the same files for the grader's DRC.
- Spacing to other signals stays graded at 2x the dielectric height and stays hidden: the solver prompt must not give
  the rule, its value in mm or its share, and must not hint at it.
- Choose at least 3 camera 1 pairs whose original route passes every check, spacing included, and leave the other
  pairs on the board as they are.

This session was moved to a new sandbox. Your scripts are still in `/sandbox/scratch`, but some long searches were not
run again, so a few of their log files may be missing; their results are in this conversation. Continue from here:
build the task, grade the original and the starter, and finish the hand-in files.