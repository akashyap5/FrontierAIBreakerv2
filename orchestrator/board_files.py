"""The files the board viewer needs for a handed-in board, from disk or, one file at a time, from R2.

A board is named by its outside run id or, when a re-author job graded it again, by "regrade.<loop>.<control>".

Most finished runs are kept in R2 only and their folders are large, so a file that is not on disk is downloaded alone
into data/board_views/<run>/files instead of restoring the whole folder.
"""
import fnmatch
import functools
import glob
import json
import os
import re

from orchestrator import run_bundle
from orchestrator.errors import RunBundleError

VIEWS_DIR = os.path.join(run_bundle.PROJECT_ROOT, "data", "board_views")
FETCHED_FOLDER = "files"
BOARD_PATTERN = "*.kicad_pcb"
SUBMITTED_BOARD = "deliverable/" + BOARD_PATTERN
STARTER_BOARD = "workspace/starter/" + BOARD_PATTERN
ORIGINAL_BOARD = "reference_solution/" + BOARD_PATTERN
GRADE_FILE = "grade.json"
PROMPT_FILE = "task_prompt.md"
GRADER_PATTERN = "oracle/*.py"            # fnmatch's * also crosses folders
REGRADE_ID = re.compile(r"^regrade\.(\w+)\.([\w.-]+)$")
ROUNDS_FOLDER = "breaker_loop/rounds"
JOB_FILE = "job.json"
REGRADE_GRADES = "regrade/grade.json"     # {control: grade} of every board the job graded again
REGRADE_BOARD = "regrade/controls/{control}/" + BOARD_PATTERN


class StoredFolder:
    """One folder of the repo whose files may be on disk or in R2. needed_file: a file without which the folder on disk
    does not count (git holds a few small files of folders that are otherwise in R2)."""

    def __init__(self, folder, fetched_dir, needed_file=""):
        self.folder, self.fetched_dir = folder, fetched_dir
        self.is_local = os.path.exists(os.path.join(run_bundle.PROJECT_ROOT, folder, needed_file))
        self.store, self.stored_files = None, {}
        if not self.is_local:
            self.read_manifest()

    def read_manifest(self):
        """List the folder's files as they are kept in R2."""
        from orchestrator.r2_store import R2Store   # needs boto3 and the R2 keys: only loaded when fetching
        archived = run_bundle.pushed_folder_holding(self.folder)
        self.store = R2Store()
        manifest = self.store.get_manifest(archived) or {"folder": archived, "files": {}}
        prefix = self.folder[len(archived) + 1:]
        prefix = prefix + "/" if prefix else ""
        self.stored_files = {name[len(prefix):]: sha256 for name, sha256 in run_bundle.stored_hashes(manifest).items() if name.startswith(prefix)}

    def names(self, pattern):
        """The folder's files matching a pattern."""
        if self.is_local:
            files = [entry["path"] for entry in run_bundle.list_bundle_files(self.folder)]
        else:
            files = sorted(self.stored_files)
        return [name for name in files if fnmatch.fnmatch(name, pattern)]

    def path(self, name):
        """The file's path on disk, downloading it first when it is only in R2."""
        if self.is_local:
            return os.path.join(run_bundle.PROJECT_ROOT, self.folder, name)
        path = os.path.join(self.fetched_dir, name)
        if not os.path.isfile(path):
            content = self.store.get_blob(self.stored_files[name])
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path + ".part", "wb") as handle:
                handle.write(content)
            os.replace(path + ".part", path)
        return path

    def first(self, pattern):
        """The path of the first file matching a pattern, or None."""
        names = self.names(pattern)
        return self.path(names[0]) if names else None


def view_dir(run_id):
    """Where a run's viewer data is kept."""
    return os.path.join(VIEWS_DIR, run_id)


class BoardFiles:
    """The files behind one handed-in board, each found (and downloaded if need be) when first asked for.

    Subclasses set fetched_dir and bundle, and say where the submitted board and its grade are.
    """
    starter = functools.cached_property(lambda self: self.bundle and self.bundle.first(STARTER_BOARD))
    original = functools.cached_property(lambda self: self.bundle and self.bundle.first(ORIGINAL_BOARD))
    prompt = functools.cached_property(lambda self: self.bundle and self.bundle.first(PROMPT_FILE))

    @functools.cached_property
    def grader(self):
        """The paths of the grader's source files."""
        return [self.bundle.path(name) for name in self.bundle.names(GRADER_PATTERN)] if self.bundle else []

    def drop_fetched_boards(self):
        """Delete the boards downloaded into this viewer's own folder (up to 50 MB each; R2 keeps them)."""
        for path in glob.glob(os.path.join(glob.escape(self.fetched_dir), "**", BOARD_PATTERN), recursive=True):
            os.remove(path)


class RunFiles(BoardFiles):
    """The files of one outside run."""

    def __init__(self, run_id, run_info):
        output_dir = run_bundle.repo_relative_path(run_info.get("source"))
        if not output_dir:
            raise RunBundleError("this run's files were kept outside the repo, so the board cannot be measured again")
        self.fetched_dir = os.path.join(view_dir(run_id), FETCHED_FOLDER)
        self.output = StoredFolder(output_dir, os.path.join(self.fetched_dir, "output"))
        if not self.output.names(SUBMITTED_BOARD) or not self.output.names(GRADE_FILE):
            raise RunBundleError(f"{output_dir} has no handed-in board or no grade")
        self.bundle = bundle_folder(self.output.first(run_bundle.BUNDLE_DIR_FILE), os.path.join(self.fetched_dir, "bundle"))

    submitted = functools.cached_property(lambda self: self.output.first(SUBMITTED_BOARD))
    grade = functools.cached_property(lambda self: self.output.first(GRADE_FILE))


class RegradeFiles(BoardFiles):
    """The files of one board that a re-author job graded again with its new grader."""

    def __init__(self, board_id):
        loop, control = REGRADE_ID.match(board_id).groups()
        self.fetched_dir = os.path.join(view_dir(board_id), FETCHED_FOLDER)
        self.round = StoredFolder(f"{ROUNDS_FOLDER}/{loop}", os.path.join(self.fetched_dir, "round"), REGRADE_GRADES)
        self.control = control
        grades = read_json(self.round.first(REGRADE_GRADES))
        if control not in grades:
            raise RunBundleError(f"{loop} graded no board called {control}")
        self.control_grade = grades[control]
        bundle_dir = read_json(self.round.first(JOB_FILE)).get("new_bundle")
        self.bundle = StoredFolder(bundle_dir, os.path.join(self.fetched_dir, "bundle")) if bundle_dir else None

    submitted = functools.cached_property(lambda self: self.round.first(REGRADE_BOARD.format(control=self.control)))

    @functools.cached_property
    def grade(self):
        """The path of this board's own grade, cut out of the job's grade file."""
        path = os.path.join(self.fetched_dir, GRADE_FILE)
        os.makedirs(self.fetched_dir, exist_ok=True)
        with open(path, "w") as handle:
            json.dump(self.control_grade, handle)
        return path


def open_files(board_id, run_info):
    """The files of a board: a regraded one, or an outside run's hand-in."""
    return RegradeFiles(board_id) if REGRADE_ID.match(board_id) else RunFiles(board_id, run_info)


def regraded_at(board_id):
    """When a regraded board was last graded, as a file time (0 for runs, and for grades that are only in R2)."""
    match = REGRADE_ID.match(board_id)
    path = os.path.join(run_bundle.PROJECT_ROOT, ROUNDS_FOLDER, match.group(1), REGRADE_GRADES) if match else ""
    return os.path.getmtime(path) if os.path.isfile(path) else 0


def read_json(path):
    """A JSON file's contents ({} when there is no path)."""
    if not path:
        return {}
    with open(path) as handle:
        return json.load(handle)


def bundle_folder(bundle_dir_file, fetched_dir):
    """The task bundle an output folder names, or None when it names none or it was never kept."""
    if not bundle_dir_file:
        return None
    with open(bundle_dir_file) as handle:
        bundle_dir = run_bundle.repo_relative_path(handle.read().strip())
    try:
        return StoredFolder(bundle_dir, fetched_dir) if bundle_dir else None
    except RunBundleError:
        return None
