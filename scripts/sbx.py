"""Dev helper: run a command on a local directory inside a fresh worker pod (same path the pipeline uses:
tar upload -> exec -> pod deleted). Optionally shadow the image's eelib with the working copy.

  .venv/bin/python scripts/sbx.py DIR "command" [--eelib] [--timeout 120] [--pull LOCALDIR]

--pull copies the text files the command left in ./out/ back to LOCALDIR before the pod is deleted.
"""
import argparse
import os
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO_ROOT)
from orchestrator.config import Cfg  # noqa: E402  (needs REPO_ROOT on sys.path)
from orchestrator.sandbox_client import SandboxPool  # noqa: E402

CONFIG_PATH = os.path.join(REPO_ROOT, "configs", "local.env")
WORKING_EELIB_PATH = os.path.join(REPO_ROOT, "docker", "eelib.py")
POOL_RUN_ID = "dev"
POD_UPLOAD_DIR = "w"                 # the local directory lands here inside the pod
POD_OUTPUT_SUBDIR = "out"            # what --pull copies back, relative to --cwd
DEFAULT_TIMEOUT_S = 120


def main():
    """Upload DIR to a fresh pod, run the command there, optionally pull ./out back, and pass on its output."""
    args = parse_args()
    files = read_directory(args.dir)
    if args.eelib:
        add_working_eelib(files)
    pool = SandboxPool(Cfg.load(CONFIG_PATH), POOL_RUN_ID)
    with pool.claim() as sandbox:
        sandbox.push(files, POD_UPLOAD_DIR)
        result = sandbox.exec(args.cmd, cwd=os.path.join(POD_UPLOAD_DIR, args.cwd), timeout=args.timeout)
        if args.pull:
            pulled_files = sandbox.pull(os.path.join(POD_UPLOAD_DIR, args.cwd, POD_OUTPUT_SUBDIR))
            write_files(pulled_files, args.pull)
    print(result["stdout"])
    print(result["stderr"], file=sys.stderr)
    sys.exit(result["exit_code"])


def parse_args():
    """Read the command line (DIR, command and the dev options)."""
    parser = argparse.ArgumentParser()
    parser.add_argument("dir")
    parser.add_argument("cmd")
    parser.add_argument("--eelib", action="store_true")
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    parser.add_argument("--cwd", default="")
    parser.add_argument("--pull", default="")
    return parser.parse_args()


def read_directory(directory):
    """Return {path relative to directory: text} for every file below directory."""
    files = {}
    for folder, _, file_names in os.walk(directory):
        for file_name in file_names:
            file_path = os.path.join(folder, file_name)
            with open(file_path, errors="replace") as source:
                files[os.path.relpath(file_path, directory)] = source.read()
    return files


def add_working_eelib(files):
    """Put the repository's docker/eelib.py next to every uploaded folder, so it shadows the image's copy."""
    with open(WORKING_EELIB_PATH) as eelib_file:
        eelib_source = eelib_file.read()
    folders = {os.path.dirname(relative_path) for relative_path in files} | {""}
    for folder in folders:
        files[os.path.join(folder, "eelib.py")] = eelib_source


def write_files(files, destination_dir):
    """Write {relative path: text} below destination_dir, creating folders as needed."""
    for relative_path, text in files.items():
        local_path = os.path.join(destination_dir, relative_path)
        os.makedirs(os.path.dirname(local_path) or ".", exist_ok=True)
        with open(local_path, "w") as local_file:
            local_file.write(text)


if __name__ == "__main__":
    main()
