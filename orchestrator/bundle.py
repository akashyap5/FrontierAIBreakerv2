"""Task bundle: the unit of work that flows through every stage.

Layout (paths relative to the bundle root):
  task_prompt.md            natural-language engineering spec shown to the solver
  meta.json                 {title, domain, lever_ids, sanity_cmd, submission_files, parameters, summary}
  workspace/**              starter files shown to the solver
  reference_solution/**     golden versions of the submission files (same relative paths as in workspace/)
  oracle_grade.py           grader, NEVER shown to the solver
  oracle/**                 locked testbenches / data used by the grader, NEVER shown to the solver
  trivial_baselines/<n>/**  optional do-nothing / bypass submissions that must also fail
"""
import hashlib
import json
import re

FILE_BLOCK = re.compile(r"^<<<FILE ([^\n>]+?)>>>[ \t]*\n(.*?)\n<<<END>>>[ \t]*$", re.S | re.M)
META_REQUIRED = ("title", "domain", "sanity_cmd", "submission_files")
REQUIRED_FILES = ("task_prompt.md", "meta.json", "oracle_grade.py")
WORKSPACE_DIR, REFERENCE_DIR, ORACLE_DIR, BASELINES_DIR = "workspace", "reference_solution", "oracle", "trivial_baselines"
SHA_HEX_CHARS = 16
RENDER_MAX_FILE_CHARS = 30000         # real design files can be megabytes; the judge needs the shape, not the bulk
RENDER_HEAD_CHARS = 6000
RENDER_TAIL_CHARS = 3000


class BundleError(ValueError):
    """A generator reply that cannot become a bundle (e.g. a file path escaping the bundle)."""


def parse_files(text):
    """Extract <<<FILE path>>> ... <<<END>>> blocks from an LLM reply -> {path: content}."""
    files = {}
    for path, content in FILE_BLOCK.findall(text or ""):
        path = path.strip().lstrip("./")
        if ".." in path.split("/") or path.startswith("/"):
            raise BundleError(f"illegal path {path!r}")
        files[path] = content + "\n"
    return files


class Bundle:
    """{path: text} of one task, with views onto its parts (see the module docstring for the layout)."""

    def __init__(self, files):
        self.files = dict(files)

    # ---- views ----
    def sub(self, prefix):
        """Files under `prefix/` with the prefix stripped."""
        prefix_with_slash = prefix.rstrip("/") + "/"
        return {path[len(prefix_with_slash):]: text for path, text in self.files.items()
                if path.startswith(prefix_with_slash)}

    @property
    def meta(self):
        return json.loads(self.files["meta.json"])

    @property
    def workspace(self):
        return self.sub(WORKSPACE_DIR)

    @property
    def reference(self):
        return self.sub(REFERENCE_DIR)

    @property
    def oracle_files(self):
        """Everything the grader needs, laid out for the grading directory."""
        files = {"oracle_grade.py": self.files["oracle_grade.py"]}
        files.update({f"{ORACLE_DIR}/{path}": text for path, text in self.sub(ORACLE_DIR).items()})
        return files

    @property
    def baselines(self):
        """{baseline name: its files} from trivial_baselines/<name>/."""
        names = sorted({path.split("/")[1] for path in self.files
                        if path.startswith(BASELINES_DIR + "/") and path.count("/") >= 2})
        return {name: self.sub(f"{BASELINES_DIR}/{name}") for name in names}

    @property
    def sha(self):
        """Short content hash of every file and path."""
        digest = hashlib.sha256()
        for path in sorted(self.files):
            digest.update(path.encode() + b"\0" + self.files[path].encode() + b"\0")
        return digest.hexdigest()[:SHA_HEX_CHARS]

    def submission(self, overlay=None, drop=False):
        """Graded tree = pristine workspace, with ONLY the declared submission files taken from `overlay` (anything
        else a solver touched is ignored). drop=True removes the submission files entirely."""
        tree = dict(self.workspace)
        for path in self.meta["submission_files"]:
            if drop:
                tree.pop(path, None)
            elif overlay is not None:
                if path in overlay:
                    tree[path] = overlay[path]
                else:
                    tree.pop(path, None)
        return tree

    # ---- structural validation (cheap, before any sandbox time is spent) ----
    def validate(self):
        """List of structural problems; empty when the bundle is well formed."""
        errors = [f"missing required file: {name}" for name in REQUIRED_FILES if not self.files.get(name, "").strip()]
        if not self.workspace:
            errors.append("no files under workspace/")
        if not self.reference:
            errors.append("no files under reference_solution/")
        if "meta.json" in self.files:
            try:
                errors += self._meta_errors(self.meta)
            except (json.JSONDecodeError, AttributeError) as e:
                errors.append(f"meta.json is not valid JSON object: {e}")
        return errors

    def _meta_errors(self, meta):
        errors = [f"meta.json missing '{key}'" for key in META_REQUIRED if not meta.get(key)]
        submission_files = meta.get("submission_files") or []
        if not isinstance(submission_files, list) or not all(isinstance(path, str) for path in submission_files):
            return errors + ["meta.json submission_files must be a list of paths relative to workspace/"]
        return errors + self._submission_file_errors(submission_files)

    def _submission_file_errors(self, submission_files):
        workspace, reference = self.workspace, self.reference
        errors = []
        for path in submission_files:
            if path not in workspace:
                errors.append(f"submission file '{path}' has no starter at workspace/{path}")
            if path not in reference:
                errors.append(f"submission file '{path}' has no golden version at reference_solution/{path}")
        errors += [f"reference_solution/{path} is not listed in meta.json submission_files"
                   for path in reference if path not in submission_files]
        if submission_files and all(workspace.get(path) == reference.get(path) for path in submission_files):
            errors.append("reference_solution is identical to the starter workspace")
        return errors

    def render(self, include_hidden=True):
        """Bundle as text for LLM consumption (judge / repair)."""
        parts = []
        for path in sorted(self.files):
            if not include_hidden and not (path == "task_prompt.md" or path.startswith(WORKSPACE_DIR + "/")):
                continue
            body = self.files[path].rstrip()
            if len(body) > RENDER_MAX_FILE_CHARS:
                omitted_chars = len(body) - RENDER_HEAD_CHARS - RENDER_TAIL_CHARS
                body = (body[:RENDER_HEAD_CHARS] + f"\n...[{omitted_chars} characters of this file omitted]...\n"
                        + body[-RENDER_TAIL_CHARS:])
            parts.append(f"<<<FILE {path}>>>\n{body}\n<<<END>>>")
        return "\n\n".join(parts)
