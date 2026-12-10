## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace described above (`/sandbox/workspace`: `jetson-orin-baseboard.kicad_pcb`,
  `jetson-orin-baseboard.kicad_pro`, `jetson-orin-baseboard.kicad_dru`, `LICENSE`, `ATTRIBUTION.md`) is **not on this
  computer**. It is the working directory of a Linux container with KiCad 9 (`kicad-cli` and the `pcbnew` Python
  module), openEMS / CSXCAD, and Python 3 (numpy, scipy, scikit-rf). The container has 2 CPU cores, 2 GB of memory
  and no network.
- Run a shell command there with `./pod 'command'` (prefer single quotes; it returns the exit code, the last 20,000
  characters of stdout and the last 5,000 of stderr; a command is killed after 300 s). Copy a local file into the
  container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- This computer has no KiCad. Use this local directory only for notes and scripts you want to copy over. Do not
  read or search any other directory on this computer, and do not use the internet.
- `./pod` and `./pod-put` are the only way to reach the container: do not call `curl`, `nc` or the bridge URL
  yourself, and do not write or read files outside this local directory (not even `/tmp`). To bring a large output
  back, print it in pieces of under 20,000 characters (for example with `head -c` / `tail -c`).
- The deliverable is `/sandbox/workspace/jetson-orin-baseboard.kicad_pcb` in the container. It is graded in a fresh
  container exactly as it stands when you finish or when your budget ends, so keep your best board saved there at
  all times.
- Budget: at most 80 replies, 600,000 output tokens in total, $16.50 of model use at list prices ($8 per million input
  tokens, $0.20 per million cached input tokens, $10 / $16 per million 5-minute / 1-hour cache writes, $40 per million
  output tokens) and 360 minutes of working time. If the reply or output-token budget runs out, you get 3 more replies
  only to write your best result into the deliverable.
