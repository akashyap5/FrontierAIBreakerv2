"""Stage 0: lever selection (Thompson-sampling bandit over the lever catalog) + task synthesis + repair."""
import glob
import json
import os
import re

from .bundle import Bundle, BundleError, parse_files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPTS = os.path.join(ROOT, "prompts")
LEVERS_PATH = os.path.join(ROOT, "configs", "levers.json")
BASE_GENERATOR_PROMPT = os.path.join(PROMPTS, "generator_system.md")          # version 0
EVOLVED_PROMPT_GLOB = os.path.join(PROMPTS, "generator_prompt_v*.md")
EVOLVED_PROMPT_VERSION = re.compile(r"_v(\d+)\.md$")
DOMAIN_NOTES_DIR = os.path.join(PROMPTS, "domain_notes")

GENERATOR_TEMPERATURE = 0.7
GENERATOR_MAX_TOKENS = 40000
REPAIR_FEEDBACK_CHARS = 9000
THETA_SEED_RANGE = 10 ** 9
THETA_UNIFORM_DRAWS = 8
THETA_DECIMALS = 4
FROZEN_SCORE_EXPONENT = 0.5      # generation mode: posterior mean x random**0.5, a mild shuffle without exploration

DIFFICULTY = {
    "easy": "EASY. A competent engineer solves it in 5-10 minutes with one or two simulator runs; a capable "
            "LLM agent should pass most of the time. Use ONE lever-driven twist, 1-3 numeric limits with "
            "generous windows, and a design space with one or two free parameters. It must still be impossible "
            "to pass without doing the (small) engineering step: the starter and trivial baselines must fail.",
    "medium": "MEDIUM. Real design iteration is needed (not one textbook formula) but a competent engineer "
              "finishes in under 30 minutes; a strong LLM agent should succeed only some of the time.",
    "hard": "HARD. Several tightly interacting limits where the naive design fails and co-optimisation across "
            "corners is required; a strong LLM agent should usually fail, yet the reference must pass with margin.",
}
DEFAULT_DIFFICULTY = "medium"


def load_levers(path=None):
    with open(path or LEVERS_PATH) as levers_file:
        return json.load(levers_file)["levers"]


def active_prompt():
    """(version, text) of the newest generator prompt. v0 is prompts/generator_system.md; evolved versions are
    prompts/generator_prompt_v{k}.md."""
    newest_version, newest_path = 0, BASE_GENERATOR_PROMPT
    for path in glob.glob(EVOLVED_PROMPT_GLOB):
        match = EVOLVED_PROMPT_VERSION.search(path)
        if match and int(match.group(1)) > newest_version:
            newest_version, newest_path = int(match.group(1)), path
    with open(newest_path) as prompt_file:
        return newest_version, prompt_file.read()


class LeverSelector:
    """training:   Thompson sampling on Beta(1 + reward_sum, 1 + n - reward_sum) per lever (explores).
    generation: frozen weights: sample proportional to the posterior mean, no exploration bonus, no updates."""

    def __init__(self, cfg, stats, mode, rng):
        self.cfg, self.stats, self.mode, self.rng = cfg, stats, mode, rng
        self.catalog = [lever for lever in load_levers() if self._in_scope(lever)]
        if not self.catalog:
            raise RuntimeError(f"no enabled levers for DOMAINS={cfg.DOMAINS} TOOLS={cfg.TOOLS}")

    def _in_scope(self, lever):
        """Enabled, and within DOMAINS (ignored when TOOLS is set) and needing one of TOOLS (when set)."""
        wanted_tools, domains = self.cfg.tool_list, self.cfg.domains
        if not lever.get("enabled", True):
            return False
        if domains and not wanted_tools and lever["domain"] not in domains:
            return False
        return not wanted_tools or bool(set(lever.get("requires", [])) & set(wanted_tools))

    def _beta_parameters(self, lever_id):
        """(alpha, beta) of the lever's Beta posterior from its telemetry."""
        lever_stats = self.stats.get(lever_id, {})
        uses, reward_sum = lever_stats.get("n", 0), lever_stats.get("reward_sum", 0.0)
        return 1.0 + reward_sum, 1.0 + max(uses - reward_sum, 0.0)

    def weights(self):
        """{lever id: posterior mean reward}."""
        return {lever["id"]: round(alpha / (alpha + beta), 3) for lever in self.catalog
                for alpha, beta in [self._beta_parameters(lever["id"])]}

    def pick(self, tools=None, want_tool=None):
        """Levers for one task, all from one randomly chosen domain. `tools` = what the worker image reports;
        `want_tool` = force a lever that needs this tool."""
        runnable = [lever for lever in self.catalog
                    if all((tools or {}).get(tool, True) for tool in lever.get("requires", []))
                    and (not want_tool or want_tool in lever.get("requires", []))]
        if not runnable:
            raise RuntimeError(f"no runnable levers (want tool {want_tool!r}); worker tools: {tools}")
        domain = self.rng.choice(sorted({lever["domain"] for lever in runnable}))
        candidates = [lever for lever in runnable if lever["domain"] == domain]
        scored = [(self._score(lever), lever) for lever in candidates]
        scored.sort(key=lambda score_and_lever: -score_and_lever[0])
        lever_count = max(1, min(self.cfg.LEVERS_PER_TASK, len(candidates)))
        return [lever for _, lever in scored[:lever_count]]

    def _score(self, lever):
        alpha, beta = self._beta_parameters(lever["id"])
        if self.mode == "training":
            return self.rng.betavariate(alpha, beta)
        return (alpha / (alpha + beta)) * self.rng.random() ** FROZEN_SCORE_EXPONENT


def domain_notes(domain):
    """Per-domain, hand-verified tool rules (prompts/domain_notes/<domain>.md), injected into the request."""
    path = os.path.join(DOMAIN_NOTES_DIR, f"{domain}.md")
    if not os.path.exists(path):
        return ""
    with open(path) as notes_file:
        return notes_file.read()


def sample_theta(rng):
    """Parameter vector theta for G(theta): the generator must derive every numeric spec from these draws, so
    re-running with a new seed yields a different concrete instance of the same task family."""
    return {"seed": rng.randrange(THETA_SEED_RANGE),
            "u": [round(rng.random(), THETA_DECIMALS) for _ in range(THETA_UNIFORM_DRAWS)]}


class TaskGenerator:
    """Writes new task bundles and repairs failing ones with the generator model and the active generator prompt."""

    def __init__(self, cfg, llm):
        self.cfg, self.llm = cfg, llm
        self.version, self.system = active_prompt()

    def generate(self, levers, theta, tools):
        """A new bundle for these levers and parameters. Returns (bundle, generator reply text)."""
        files, reply = self._ask_for_files(self._generation_request(levers, theta, tools))
        return Bundle(files), reply

    def repair(self, bundle, feedback):
        """Feed exact gate failures back; the generator returns only the files it changes.
        Returns (repaired bundle, whether any file changed, generator reply text)."""
        request = ("The task bundle below FAILED verification. Fix the root cause and return ONLY the files you "
                   "change, each as a complete file in the same <<<FILE path>>> ... <<<END>>> format (unchanged files "
                   "must be omitted; to fix a spec/grader mismatch change whichever side is wrong). Keep the task "
                   "family, levers and difficulty; do not make the task trivial to get past the gates.\n\n"
                   f"=== VERIFICATION FAILURES ===\n{feedback[:REPAIR_FEEDBACK_CHARS]}\n\n"
                   f"=== CURRENT BUNDLE ===\n{bundle.render()}")
        changed_files, reply = self._ask_for_files(request)
        merged = dict(bundle.files)
        merged.update(changed_files)
        return Bundle(merged), bool(changed_files), reply

    def _generation_request(self, levers, theta, tools):
        domain = levers[0]["domain"]
        lever_lines = "\n".join(f"- {lever['id']} ({lever['domain']}): {lever['description']}" for lever in levers)
        available_tools = ", ".join(sorted(tool for tool, is_installed in (tools or {}).items() if is_installed))
        notes = domain_notes(domain)
        notes_section = (f"=== DOMAIN NOTES (verified on the worker image; follow them exactly, they override any "
                         f"ngspice-specific wording above) ===\n{notes}\n\n" if notes else "")
        difficulty_text = DIFFICULTY.get(self.cfg.DIFFICULTY, DIFFICULTY[DEFAULT_DIFFICULTY])
        return (f"Generate ONE new task bundle.\n\nDomain: {domain}\nMutation levers to apply:\n{lever_lines}\n\n"
                f"Target difficulty: {difficulty_text}\n\n" + notes_section +
                f"Parameter vector theta (derive every numeric spec value from these; record the mapping in "
                f"meta.json \"parameters\"): {json.dumps(theta)}\n\nSolvers installed in the worker image: "
                f"{available_tools}\nmeta.json \"lever_ids\" must be {json.dumps([lever['id'] for lever in levers])}.")

    def _ask_for_files(self, request):
        """({path: content} parsed from the generator's reply, reply text). An unparseable reply gives no files and
        the parse error is prepended to the saved reply."""
        reply = self.llm.text(self.cfg.GENERATOR_MODEL, self.system, request, temperature=GENERATOR_TEMPERATURE,
                              max_tokens=GENERATOR_MAX_TOKENS, tag="generator", reasoning=self.cfg.GENERATOR_REASONING)
        try:
            return parse_files(reply), reply
        except BundleError as e:
            return {}, f"{e}\n{reply}"
