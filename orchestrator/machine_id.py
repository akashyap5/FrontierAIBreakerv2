"""A random name for this machine, so that data shared through R2 says which machine it came from.

Kept in data/machine_id (not in git). It says nothing about the machine or its owner.
"""
import os
import uuid

MACHINE_ID_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "machine_id")
ID_LENGTH = 12


def machine_id():
    """This machine's id, made up on first use."""
    if not os.path.isfile(MACHINE_ID_PATH):
        os.makedirs(os.path.dirname(MACHINE_ID_PATH), exist_ok=True)
        try:
            with open(MACHINE_ID_PATH, "x") as handle:
                handle.write(uuid.uuid4().hex[:ID_LENGTH])
        except FileExistsError:
            pass                            # another process made it at the same moment
    with open(MACHINE_ID_PATH) as handle:
        return handle.read().strip()
