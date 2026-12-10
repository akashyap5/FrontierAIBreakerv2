
## Where the files are and how to work (this computer is only a terminal to the container)
- The workspace described above (`/sandbox/workspace`) is **not on this computer**. It is the working directory of
  a Linux container that has Python 3. The container has one CPU core and no network.
- Run a shell command there with `./pod 'command'` (it returns the exit code, the last 20,000 characters of
  stdout and the last 5,000 of stderr; a command is killed after 300 s). Longer output is cut from the start, so
  read the documents a few files at a time; the whole workspace is about 33,000 characters. Copy a local text file
  into the container's working directory with `./pod-put LOCAL_FILE REMOTE_NAME`.
- Use this local directory only for notes and files you want to copy over. Do not read or search any other
  directory on this computer, and do not use the internet.
- The hand-in is the three files `bom_revB.csv`, `netlist_revB.csv` and `signoff.json` in `/sandbox/workspace` in
  the container. They are graded exactly as they stand when you finish or when your budget ends.
- Budget: at most 80 replies, 300,000 output tokens in total and 40 minutes of working time.
