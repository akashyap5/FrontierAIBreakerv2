"""The expert review list: breaker tasks handed to a human expert, with Claude's fairness notes and the
expert's reviewed flag, improvement notes and approval (Submit moves a task to the Expert approved tab). Stored as breaker_loop/expert_review.json (kept in git);
the dashboard's Expert review tab reads and edits it. Only one machine owns the list at a time; on the others the tab
shows a copy that cannot be edited (orchestrator/review_sync.py)."""
import copy
import json
import os
import threading
import time

from orchestrator.errors import ExpertReviewError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVIEW_PATH = os.path.join(PROJECT_ROOT, "breaker_loop", "expert_review.json")
REVIEW_DOC = ("Breaker tasks for expert review. key = '<breaker loop> <task code>' as in run titles "
              "'[BREAKER LOOP <loop>] <CODE> ...'; aliases are other keys of the same task version. fairness_notes "
              "and verdict are Claude's grader critique; reviewed, improvement_notes and approved are the expert's.")
TIME_FORMAT = "%Y-%m-%d %H:%M"
KEY_MAX_CHARS = 200
NOTES_MAX_CHARS = 20_000
EXPERT_FIELDS = {"reviewed": bool, "improvement_notes": str, "approved": bool}   # what the page may change on an entry
VERDICTS = ("fair", "fair with caveats", "questionable", "unfair")   # Claude's fairness verdicts, as the page colours them
_file_lock = threading.Lock()
_shown_copy = {"review": None}              # the owner's list, while this machine only shows it


def load_review():
    """The review file's content, or an empty list when it does not exist yet; the owner's list on a machine that only
    shows it, with the website it is edited on as "copy_of"."""
    if is_copy():
        return copy.deepcopy(_shown_copy["review"])
    return load_own_list()


def load_own_list():
    """This machine's own review file."""
    if not os.path.exists(REVIEW_PATH):
        return {"_doc": REVIEW_DOC, "tasks": []}
    with open(REVIEW_PATH, encoding="utf-8") as review_file:
        return json.load(review_file)


def show_copy(review, site_hostname):
    """From now on show this list, owned by the machine behind that website, instead of the file."""
    _shown_copy["review"] = {**review, "copy_of": site_hostname}


def show_own_list():
    """Show and edit this machine's own file (again)."""
    _shown_copy["review"] = None


def is_copy():
    """Whether this machine only shows another machine's list."""
    return _shown_copy["review"] is not None


def replace_list(review):
    """Make a list taken over from another machine this machine's own."""
    with _file_lock:
        save_review(review)


def add_task(key, label):
    """Move a task into review (an entry with empty notes); a task already listed is left as it is."""
    key = checked_key(key)
    with _file_lock:
        review = load_review()
        if find_entry(review, key) is None:
            review["tasks"].append(new_entry(key, str(label or key)[:KEY_MAX_CHARS]))
            save_review(review)
        return review


def update_task(key, changes):
    """Set the expert's fields (reviewed, improvement_notes, approved) on one listed task. Approving also stamps
    approved_at; taking approval back clears it."""
    key = checked_key(key)
    with _file_lock:
        review = load_review()
        entry = find_entry(review, key)
        if entry is None:
            raise ExpertReviewError(f"{key} is not in the review list")
        accepted = checked_changes(changes)
        entry.update(accepted)
        entry["updated_at"] = time.strftime(TIME_FORMAT)
        if "approved" in accepted:
            entry["approved_at"] = entry["updated_at"] if accepted["approved"] else ""
        save_review(review)
        return review


def remove_task(key):
    """Take a task out of review."""
    key = checked_key(key)
    with _file_lock:
        review = load_review()
        review["tasks"] = [entry for entry in review["tasks"] if entry["key"] != key]
        save_review(review)
        return review


def set_analysis(key, verdict, fairness_notes):
    """Write Claude's verdict and fairness notes on a listed task (from a review analysis job)."""
    if verdict not in VERDICTS:
        raise ExpertReviewError(f"unknown verdict {verdict!r}")
    return edit_entry(key, lambda entry: entry.update({"verdict": verdict, "fairness_notes": str(fairness_notes)[:NOTES_MAX_CHARS],
                                                       "analysed_at": time.strftime(TIME_FORMAT)}))


def add_alias(key, alias):
    """List another review key (e.g. a re-authored loop of the same task) under this entry, so its runs show here."""
    return edit_entry(key, lambda entry: entry["aliases"].append(alias) if alias not in entry["aliases"] else None)


def add_job(key, job_dir, kind):
    """Record a review job (analysis or re-author) on the entry; its live status is read from the job folder."""
    job = {"kind": kind, "job_dir": job_dir, "started_at": time.strftime(TIME_FORMAT)}
    return edit_entry(key, lambda entry: entry.setdefault("jobs", []).append(job))


def edit_entry(key, change):
    """Apply change(entry) to one listed task and save."""
    key = checked_key(key)
    with _file_lock:
        review = load_review()
        entry = find_entry(review, key)
        if entry is None:
            raise ExpertReviewError(f"{key} is not in the review list")
        change(entry)
        save_review(review)
        return review


def new_entry(key, label):
    """A freshly moved task: no fairness notes yet, not reviewed."""
    return {"key": key, "aliases": [], "label": label, "board": "", "verdict": "", "fairness_notes": "",
            "reviewed": False, "improvement_notes": "", "added_at": time.strftime(TIME_FORMAT), "updated_at": ""}


def find_entry(review, key):
    """The entry whose key or alias is this key, or None."""
    return next((entry for entry in review["tasks"] if key == entry["key"] or key in entry.get("aliases", [])), None)


def checked_key(key):
    """The key if it is a non-empty string of sane length."""
    if not isinstance(key, str) or not key.strip() or len(key) > KEY_MAX_CHARS:
        raise ExpertReviewError("bad task key")
    return key.strip()


def checked_changes(changes):
    """Only the expert's fields, each of the right type and size."""
    accepted = {}
    for field, field_type in EXPERT_FIELDS.items():
        if field not in (changes or {}):
            continue
        value = changes[field]
        if not isinstance(value, field_type) or (field_type is str and len(value) > NOTES_MAX_CHARS):
            raise ExpertReviewError(f"bad value for {field}")
        accepted[field] = value
    return accepted


def save_review(review):
    """Write the file whole and swap it in, so a reader never sees half of it."""
    if is_copy():
        raise ExpertReviewError(f"this is a copy; edit reviews on {_shown_copy['review']['copy_of']}")
    temporary_path = REVIEW_PATH + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as review_file:
        json.dump(review, review_file, indent=1, ensure_ascii=False)
        review_file.write("\n")
    os.replace(temporary_path, REVIEW_PATH)
