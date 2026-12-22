"""Continue the BUTTERSTICK-LEARN-1 track of tonight's night loop after its Astra gate could not run (ChatGPT plan
usage limit until 12-10 10:06): Kimi x3 at the 80-turn cap, then the usual summarize -> edit -> Kimi rounds, inside the
same $20 night budget (spend counted from the night loop's start).

    python3 continue_butterstick_track.py --part-of night_loop.py
(the argument keeps the breaker phase, which waits for "night_loop.py" processes, waiting for this one too)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from night_loop import KIMI_TURN_CAP, Budget, improve, kimi, levers_of, log, log_round  # noqa: E402

NIGHT_BUDGET_USD = 20.0
NIGHT_START_STAMP = "20261208-235032"          # the night loop's start: the budget covers both tracks
CODE, FOLDER = "BUTTERSTICK-LEARN-1", "learn_butterstick_new"
AUTHOR_COST = "$1.38 / 85"


def main():
    budget = Budget(NIGHT_BUDGET_USD)
    budget.start_stamp = NIGHT_START_STAMP
    log(f"{CODE}: Astra unavailable (ChatGPT plan limit); Kimi at the {KIMI_TURN_CAP}-turn cap instead")
    measured = kimi(f"tasks/_ergo_night/{FOLDER}/task_bundle", f"{FOLDER}_kimi", KIMI_TURN_CAP, budget)
    if not measured:
        log(f"{CODE}: track finished: budget")
        return
    log_round(CODE, "r0", levers_of(FOLDER), AUTHOR_COST, measured, KIMI_TURN_CAP, "new")
    result = improve(CODE, FOLDER, measured, KIMI_TURN_CAP, budget, "new")
    log(f"{CODE}: track finished: {result}")


if __name__ == "__main__":
    main()
