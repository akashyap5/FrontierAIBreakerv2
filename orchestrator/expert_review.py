"""The expert review list: breaker tasks handed to a human expert, with Claude's fairness notes and the
expert's reviewed flag and improvement notes. Stored as breaker_loop/expert_review.json (kept in git);
the dashboard's Expert review tab reads and edits it."""
import json
import os
import threading
import time

from orchestrator.errors import ExpertReviewError

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REVIEW_PATH = os.path.join(PROJECT_ROOT, "breaker_loop", "expert_review.json")
REVIEW_DOC = ("Breaker tasks for expert review. key = '<breaker loop> <task code>' as in run titles "
              "'[BREAKER LOOP <loop>] <CODE> ...'; aliases are other keys of the same task version. fairness_notes "
              "and verdict are Claude's grader critique; reviewed and improvement_notes are the expert's.")
TIME_FORMAT = "%Y-%m-%d %H:%M"
KEY_MAX_CHARS = 200
NOTES_MAX_CHARS = 20_000
EXPERT_FIELDS = {"reviewed": bool, "improvement_notes": str}   # what the page may change on an entry
_file_lock = threading.Lock()


def load_review():
    """The review file's content, or an empty list when it does not exist yet."""
    if not os.path.exists(REVIEW_PATH):
        return {"_doc": REVIEW_DOC, "tasks": []}
    with open(REVIEW_PATH, encoding="utf-8") as review_file:
        return json.load(review_file)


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
    """Set the expert's fields (reviewed, improvement_notes) on one listed task."""
    key = checked_key(key)
    with _file_lock:
        review = load_review()
        entry = find_entry(review, key)
        if entry is None:
            raise ExpertReviewError(f"{key} is not in the review list")
        entry.update(checked_changes(changes))
        entry["updated_at"] = time.strftime(TIME_FORMAT)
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
    temporary_path = REVIEW_PATH + ".tmp"
    with open(temporary_path, "w", encoding="utf-8") as review_file:
        json.dump(review, review_file, indent=1, ensure_ascii=False)
        review_file.write("\n")
    os.replace(temporary_path, REVIEW_PATH)
