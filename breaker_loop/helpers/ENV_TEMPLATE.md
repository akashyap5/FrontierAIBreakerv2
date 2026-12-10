## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace described above (`/sandbox/workspace`: {workspace_files}, `LICENSE`, `starter/` (untouched copies))
  is **not on this computer**. It is the working directory of a Linux container with KiCad 9 (`kicad-cli` and the
  `pcbnew` Python module), openEMS / CSXCAD, and Python 3 (numpy, scipy, scikit-rf). The container has 2 CPU cores,
  3 GB of memory and no network.
- Run a shell command there with `./pod 'command'` (prefer single quotes; it returns the exit code, the last 20,000
  characters of stdout and the last 5,000 of stderr; a command is killed after 300 s). Copy a local file into the
  container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- This computer has no KiCad. Use this local directory only for notes and scripts you want to copy over. Do not
  read or search any other directory on this computer, and do not use the internet.
- `./pod` and `./pod-put` are the only way to reach the container: do not call `curl`, `nc` or the bridge URL
  yourself, and do not write or read files outside this local directory (not even `/tmp`). To bring a large output
  back, print it in pieces of under 20,000 characters (for example with `head -c` / `tail -c`).
- The deliverable is `/sandbox/workspace/{deliverable}` in the container{companions}. It is graded in a fresh
  container exactly as it stands when you finish or when your budget ends, so keep your best board saved there at
  all times.
- Container disk: `/sandbox` holds at most 2 GB and `/tmp` at most 1 GB; going over either wipes the container. The
  board is large, so keep few copies and delete scratch boards and reports you no longer need.
- Budget: at most {max_replies} replies, {max_output_tokens:,} output tokens in total, ${cost_cap_usd:.2f} of model use at
  list prices ({prices}) and {timeout_min} minutes of working time. If the reply or output-token budget runs out, you
  get 3 more replies only to write your best result into the deliverable.
