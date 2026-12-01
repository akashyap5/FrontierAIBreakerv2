"""Runtime settings, read from flat KEY=VALUE env files.

Every setting and its default lives in configs/defaults.env (with a comment saying what it does). A run loads, in
increasing priority: the defaults, the run's env file (configs/local.env, configs/cloud.env), real environment
variables (so secrets never need to be written to disk), and explicit `--set KEY=VALUE` overrides.
"""
import os
import re

DEFAULTS_ENV_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "configs", "defaults.env")
ENV_COMMENT_MARK = "#"
ENV_ASSIGN_MARK = "="
LIST_SEPARATOR = ","
LADDER_STEP_NAME_MARK = "="     # "step_name=model_id@attempts"
LADDER_ATTEMPTS_MARK = "@"
SINGLE_STEP_LADDER_NAME = "rollout"
INT_TEXT = re.compile(r"^-?\d+$")
FLOAT_TEXT = re.compile(r"^-?\d+\.\d*$")


def read_env_file(path):
    """{KEY: value text} from an env file: blank lines and # comments ignored, surrounding quotes stripped."""
    values_by_key = {}
    with open(path) as env_file:
        for line in env_file:
            assignment = line.split(ENV_COMMENT_MARK, 1)[0].strip()
            if ENV_ASSIGN_MARK not in assignment:
                continue
            key, value = assignment.split(ENV_ASSIGN_MARK, 1)
            values_by_key[key.strip()] = value.strip().strip('"').strip("'")
    return values_by_key


def setting_type(default_text):
    """The Python type a setting has, judged from how its default is written in defaults.env."""
    if INT_TEXT.match(default_text):
        return int
    if FLOAT_TEXT.match(default_text):
        return float
    return str


def split_list(text):
    """'a, b,,c' -> ['a', 'b', 'c']."""
    return [item.strip() for item in text.split(LIST_SEPARATOR) if item.strip()]


def parse_ladder_step(step_text):
    """'screen=deepseek/deepseek-v4.1-flash-1017@2' -> {"name": "screen", "model": "deepseek/...", "k": 2}.
    The name is only a label for logs and the dashboard; the model id is what gets called; k is the attempt count."""
    step_name, model_and_attempts = step_text.split(LADDER_STEP_NAME_MARK, 1)
    model_id, _, attempts = model_and_attempts.rpartition(LADDER_ATTEMPTS_MARK)
    return {"name": step_name.strip(), "model": model_id.strip(), "k": int(attempts)}


class Cfg:
    """All run settings as attributes named like their env keys (cfg.PASS_K, cfg.SOLVER_MODEL, ...)."""

    @classmethod
    def load(cls, env_path=None, **overrides):
        """Build the settings for one run. `cls` is this class; called as Cfg.load("configs/local.env", PASS_K="2")."""
        defaults = read_env_file(DEFAULTS_ENV_PATH)
        env_file_values = read_env_file(env_path) if env_path else {}
        settings = cls()
        for key, default_text in defaults.items():
            chosen_text = _highest_priority_value(key, default_text, env_file_values, overrides)
            setattr(settings, key, setting_type(default_text)(chosen_text))
        return settings

    def as_dict(self):
        """Every setting as {KEY: value}."""
        return dict(vars(self))

    @property
    def ladder(self):
        """Solver ladder steps [{"name", "model", "k"}], cheapest first, from SOLVER_LADDER; when that is empty, one
        step running SOLVER_MODEL PASS_K times."""
        configured_steps = [parse_ladder_step(step) for step in split_list(self.SOLVER_LADDER)]
        single_model_step = {"name": SINGLE_STEP_LADDER_NAME, "model": self.SOLVER_MODEL, "k": self.PASS_K}
        return configured_steps or [single_model_step]

    @property
    def tool_list(self):
        """Worker tools from TOOLS, in order."""
        return split_list(self.TOOLS)

    @property
    def domains(self):
        """Task domains from DOMAINS."""
        return split_list(self.DOMAINS)


def _highest_priority_value(key, default_text, env_file_values, overrides):
    """Value text for one setting: an explicit override beats a real environment variable, which beats the run's
    env file, which beats the default."""
    if overrides.get(key) is not None:
        return overrides[key]
    if key in os.environ:
        return os.environ[key]
    return env_file_values.get(key, default_text)
