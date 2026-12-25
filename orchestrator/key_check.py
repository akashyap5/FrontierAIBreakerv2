"""Finds this project's API keys in file contents, so that no upload carries one along.

An authoring run's log can hold a key: a model that prints its sandbox's environment prints the key it runs on.
"""
import os
import re

KEY_NAMES = ("AWS_BEARER_TOKEN_BEDROCK", "AWS_SECRET_ACCESS_KEY", "KIRO_API_KEY", "OPENROUTER_API_KEY", "ANTHROPIC_API_KEY",
             "R2_ACCESS_KEY_ID", "R2_SECRET_ACCESS_KEY")
PRINTED_KEY = re.compile(rb"\b(?:" + "|".join(KEY_NAMES).encode() + rb")=[A-Za-z0-9+/=_.-]{20,}")   # as env prints it, also a past key


def holds_key(content):
    """Whether these bytes hold one of the keys set on this machine, or a line of a printed environment with one."""
    current_keys = [os.environ[name].encode() for name in KEY_NAMES if os.environ.get(name)]
    return any(key in content for key in current_keys) or PRINTED_KEY.search(content) is not None
