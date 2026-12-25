"""Claude answers worked out in the background, for the page to collect.

An answer can take minutes, longer than Cloudflare keeps a website request open. So the page's question returns an id at
once, and the page asks for the answer by that id until it is there.
"""
import threading
import time
import uuid
from http import HTTPStatus

KEEP_ANSWER_S = 3600                        # an answer nobody collected is forgotten after this long

_answers = {}                               # answer id -> (time asked, None while waiting or (HTTP status, body))
_answers_guard = threading.Lock()


def start(work):
    """Run work(), which returns (HTTP status, body), in the background; returns the id to collect its result with."""
    answer_id = uuid.uuid4().hex
    asked_at = time.time()
    with _answers_guard:
        for old_id in [one for one, (asked, _) in _answers.items() if asked_at - asked > KEEP_ANSWER_S]:
            del _answers[old_id]
        _answers[answer_id] = (asked_at, None)
    threading.Thread(target=finish, args=(answer_id, asked_at, work), daemon=True).start()
    return answer_id


def finish(answer_id, asked_at, work):
    """Do the work and keep its result; an unexpected error becomes the answer, so the page does not wait for ever."""
    try:
        result = work()
    except Exception as e:                  # anything at all: this thread has no one else to report to
        result = HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(e).__name__}: {e}"}
    with _answers_guard:
        _answers[answer_id] = (asked_at, result)


def collect(answer_id):
    """(HTTP status, body) of an answer: 202 while it is still being worked out."""
    with _answers_guard:
        if answer_id not in _answers:
            return HTTPStatus.NOT_FOUND, {"error": "this answer is gone (the dashboard restarted); ask again"}
        result = _answers[answer_id][1]
    return result or (HTTPStatus.ACCEPTED, {"answer_id": answer_id})
