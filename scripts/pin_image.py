#!/usr/bin/env python3
"""Tag ee-worker:build with a content-addressed tag and pin deploy/overlays/<env> to it.

  python3 scripts/pin_image.py [ENV]      (ENV defaults to "local"; run from the repository root)
"""
import re
import subprocess
import sys

DEFAULT_ENV = "local"
BUILD_IMAGE = "ee-worker:build"
IMAGE_REPOSITORY = "ee-worker"
IMAGE_ID_HEX_CHARS = 12                       # short form of the sha256 id, as `docker images` shows it
KUSTOMIZATION_PATH_FORMAT = "deploy/overlays/{env}/kustomization.yaml"
NEW_TAG_LINE = re.compile(r"(?m)^(\s*newTag:).*$")


def main():
    """Tag the build image for ENV and write that tag into the overlay's kustomization."""
    env_name = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ENV
    tag = content_addressed_tag(env_name)
    subprocess.check_call(["docker", "tag", BUILD_IMAGE, f"{IMAGE_REPOSITORY}:{tag}"])
    kustomization_path = KUSTOMIZATION_PATH_FORMAT.format(env=env_name)
    pin_tag_in_kustomization(kustomization_path, tag)
    push_reminder = "" if env_name == DEFAULT_ENV else " — push it to your registry before deploying"
    print(f"{IMAGE_REPOSITORY}:{tag} pinned in {kustomization_path}" + push_reminder)


def content_addressed_tag(env_name):
    """Return '<env>-<first hex chars of the build image id>', so the tag changes whenever the image does."""
    image_id = subprocess.check_output(["docker", "image", "inspect", BUILD_IMAGE, "--format", "{{.Id}}"], text=True)
    image_hash = image_id.strip().split(":")[-1]
    return f"{env_name}-{image_hash[:IMAGE_ID_HEX_CHARS]}"


def pin_tag_in_kustomization(kustomization_path, tag):
    """Replace the single `newTag:` line of the kustomization file; exit if there is not exactly one."""
    with open(kustomization_path) as kustomization_file:
        text = kustomization_file.read()
    text, replacement_count = NEW_TAG_LINE.subn(rf"\1 {tag}", text)
    if replacement_count != 1:
        sys.exit(f"expected exactly one newTag in {kustomization_path}")
    with open(kustomization_path, "w") as kustomization_file:
        kustomization_file.write(text)


if __name__ == "__main__":
    main()
