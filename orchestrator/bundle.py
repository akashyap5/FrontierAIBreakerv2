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
import hashlib, json, re

FILE_RE = re.compile(r"^<<<FILE ([^\n>]+?)>>>[ \t]*\n(.*?)\n<<<END>>>[ \t]*$", re.S | re.M)
META_REQUIRED = ("title", "domain", "sanity_cmd", "submission_files")


class BundleError(ValueError):
    pass


def parse_files(text):
    """Extract <<<FILE path>>> ... <<<END>>> blocks from an LLM reply -> {path: content}."""
    files = {}
    for path, content in FILE_RE.findall(text or ""):
        path = path.strip().lstrip("./")
        if ".." in path.split("/") or path.startswith("/"):
            raise BundleError(f"illegal path {path!r}")
        files[path] = content + "\n"
    return files


class Bundle:
    def __init__(self, files):
        self.files = dict(files)

    # ---- views ----
    def sub(self, prefix):
        """Files under `prefix/` with the prefix stripped."""
        p = prefix.rstrip("/") + "/"
        return {k[len(p):]: v for k, v in self.files.items() if k.startswith(p)}

    @property
    def meta(self):
        return json.loads(self.files["meta.json"])

    @property
    def workspace(self):
        return self.sub("workspace")

    @property
    def reference(self):
        return self.sub("reference_solution")

    @property
    def oracle_files(self):
        """Everything the grader needs, laid out for the grading directory."""
        out = {"oracle_grade.py": self.files["oracle_grade.py"]}
        out.update({"oracle/" + k: v for k, v in self.sub("oracle").items()})
        return out

    @property
    def baselines(self):
        names = sorted({k.split("/")[1] for k in self.files if k.startswith("trivial_baselines/") and k.count("/") >= 2})
        return {n: self.sub(f"trivial_baselines/{n}") for n in names}

    @property
    def sha(self):
        h = hashlib.sha256()
        for k in sorted(self.files):
            h.update(k.encode() + b"\0" + self.files[k].encode() + b"\0")
        return h.hexdigest()[:16]

    def submission(self, overlay=None, drop=False):
        """Graded tree = pristine workspace, with ONLY the declared submission files taken from `overlay`
        (anything else a solver touched is ignored). drop=True removes the submission files entirely."""
        tree = dict(self.workspace)
        for f in self.meta["submission_files"]:
            if drop:
                tree.pop(f, None)
            elif overlay is not None:
                if f in overlay:
                    tree[f] = overlay[f]
                else:
                    tree.pop(f, None)
        return tree

    # ---- structural validation (cheap, before any sandbox time is spent) ----
    def validate(self):
        errs = []
        for req in ("task_prompt.md", "meta.json", "oracle_grade.py"):
            if not self.files.get(req, "").strip():
                errs.append(f"missing required file: {req}")
        if not self.workspace:
            errs.append("no files under workspace/")
        if not self.reference:
            errs.append("no files under reference_solution/")
        if "meta.json" in self.files:
            try:
                meta = self.meta
                for k in META_REQUIRED:
                    if not meta.get(k):
                        errs.append(f"meta.json missing '{k}'")
                subs = meta.get("submission_files") or []
                if not isinstance(subs, list) or not all(isinstance(s, str) for s in subs):
                    errs.append("meta.json submission_files must be a list of paths relative to workspace/")
                else:
                    for s in subs:
                        if s not in self.workspace:
                            errs.append(f"submission file '{s}' has no starter at workspace/{s}")
                        if s not in self.reference:
                            errs.append(f"submission file '{s}' has no golden version at reference_solution/{s}")
                    for r in self.reference:
                        if r not in subs:
                            errs.append(f"reference_solution/{r} is not listed in meta.json submission_files")
                    if subs and all(self.workspace.get(s) == self.reference.get(s) for s in subs):
                        errs.append("reference_solution is identical to the starter workspace")
            except (json.JSONDecodeError, AttributeError) as e:
                errs.append(f"meta.json is not valid JSON object: {e}")
        return errs

    def render(self, include_hidden=True):
        """Bundle as text for LLM consumption (judge / repair)."""
        parts = []
        for k in sorted(self.files):
            if not include_hidden and not (k == "task_prompt.md" or k.startswith("workspace/")):
                continue
            body = self.files[k].rstrip()
            if len(body) > 30000:       # real design files can be megabytes; the judge needs the shape, not the bulk
                body = (body[:6000] + f"\n...[{len(body) - 9000} characters of this file omitted]...\n" + body[-3000:])
            parts.append(f"<<<FILE {k}>>>\n{body}\n<<<END>>>")
        return "\n\n".join(parts)
