#!/usr/bin/env python3
"""Tag ee-worker:build with a content-addressed tag and pin deploy/overlays/<env> to it."""
import re, subprocess, sys

env = sys.argv[1] if len(sys.argv) > 1 else "local"
image_id = subprocess.check_output(["docker", "image", "inspect", "ee-worker:build", "--format", "{{.Id}}"], text=True)
tag = f"{env}-{image_id.strip().split(':')[-1][:12]}"
subprocess.check_call(["docker", "tag", "ee-worker:build", f"ee-worker:{tag}"])
path = f"deploy/overlays/{env}/kustomization.yaml"
with open(path) as f:
    text = f.read()
text, n = re.subn(r"(?m)^(\s*newTag:).*$", rf"\1 {tag}", text)
if n != 1:
    sys.exit(f"expected exactly one newTag in {path}")
with open(path, "w") as f:
    f.write(text)
print(f"ee-worker:{tag} pinned in {path}" + ("" if env == "local" else " — push it to your registry before deploying"))
