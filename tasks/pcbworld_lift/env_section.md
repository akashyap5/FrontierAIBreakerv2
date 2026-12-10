

## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace (`board.kicad_pcb`, `board_unrouted.kicad_pcb`, `board.kicad_pro`, `check_board.py`, `sizes.json`) is
  **not on this computer**. It is the working directory of a Linux container that has KiCad 9 (`kicad-cli`, the
  `pcbnew` Python module), Python 3 with numpy and scipy, and the `eelib` Python module. The container has two CPU
  cores, 2 GB of memory and no network.
- Run a shell command there with `./pod 'command'` (it returns the exit code, the last 20,000 characters of
  stdout and the last 5,000 of stderr; a command is killed after 300 s). Copy a local text file into the
  container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- This computer has no KiCad. Use this local directory only for notes and files you want to copy over. Do not
  read or search any other directory on this computer, and do not use the internet.
- The deliverable is `board.kicad_pcb` in the container's working directory. It is graded exactly as it stands
  when you finish or when your budget ends, so keep your best board there at all times.
- Budget: at most 100 replies, 600,000 output tokens in total and two hours of working time.
