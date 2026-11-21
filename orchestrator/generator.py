"""Stage 0: lever selection (Thompson-sampling bandit over the lever catalog) + task synthesis + repair."""
import glob, json, os, random, re
from .bundle import Bundle, BundleError, parse_files

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROMPTS = os.path.join(ROOT, "prompts")


def load_levers(path=None):
    with open(path or os.path.join(ROOT, "configs", "levers.json")) as f:
        return json.load(f)["levers"]


def active_prompt():
    """(version, text) of the newest generator prompt. v0 is prompts/generator_system.md; evolved
    versions are prompts/generator_prompt_v{k}.md."""
    best, path = 0, os.path.join(PROMPTS, "generator_system.md")
    for p in glob.glob(os.path.join(PROMPTS, "generator_prompt_v*.md")):
        m = re.search(r"_v(\d+)\.md$", p)
        if m and int(m.group(1)) > best:
            best, path = int(m.group(1)), p
    with open(path) as f:
        return best, f.read()


class LeverSelector:
    """training:   Thompson sampling on Beta(1 + reward_sum, 1 + n - reward_sum) per lever (explores).
    generation: frozen weights — sample proportional to the posterior mean, no exploration bonus, no updates."""

    def __init__(self, cfg, stats, mode, rng):
        self.cfg, self.stats, self.mode, self.rng = cfg, stats, mode, rng
        want = cfg.tool_list
        self.catalog = [l for l in load_levers() if l.get("enabled", True)
                        and (not cfg.domains or want or l["domain"] in cfg.domains)
                        and (not want or set(l.get("requires", [])) & set(want))]
        if not self.catalog:
            raise RuntimeError(f"no enabled levers for DOMAINS={cfg.DOMAINS} TOOLS={cfg.TOOLS}")

    def _ab(self, lever_id):
        s = self.stats.get(lever_id, {})
        n, r = s.get("n", 0), s.get("reward_sum", 0.0)
        return 1.0 + r, 1.0 + max(n - r, 0.0)

    def weights(self):
        return {l["id"]: round(a / (a + b), 3) for l in self.catalog for a, b in [self._ab(l["id"])]}

    def pick(self, tools=None, want_tool=None):
        """`tools` = what the worker image reports; `want_tool` = force a lever that needs this tool."""
        runnable = [l for l in self.catalog if all((tools or {}).get(t, True) for t in l.get("requires", []))
                    and (not want_tool or want_tool in l.get("requires", []))]
        if not runnable:
            raise RuntimeError(f"no runnable levers (want tool {want_tool!r}); worker tools: {tools}")
        domain = self.rng.choice(sorted({l["domain"] for l in runnable}))
        pool = [l for l in runnable if l["domain"] == domain]
        scored = []
        for l in pool:
            a, b = self._ab(l["id"])
            score = self.rng.betavariate(a, b) if self.mode == "training" else (a / (a + b)) * self.rng.random() ** 0.5
            scored.append((score, l))
        scored.sort(key=lambda x: -x[0])
        return [l for _, l in scored[: max(1, min(self.cfg.LEVERS_PER_TASK, len(pool)))]]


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


def domain_notes(domain):
    """Per-domain, hand-verified tool rules (prompts/domain_notes/<domain>.md), injected into the request."""
    path = os.path.join(PROMPTS, "domain_notes", f"{domain}.md")
    return open(path).read() if os.path.exists(path) else ""


def sample_theta(rng):
    """Parameter vector theta for G(theta): the generator must derive every numeric spec from these draws,
    so re-running with a new seed yields a different concrete instance of the same task family."""
    return {"seed": rng.randrange(10 ** 9), "u": [round(rng.random(), 4) for _ in range(8)]}


class TaskGenerator:
    def __init__(self, cfg, llm):
        self.cfg, self.llm = cfg, llm
        self.version, self.system = active_prompt()

    def _call(self, user):
        raw = self.llm.text(self.cfg.GENERATOR_MODEL, self.system, user, temperature=0.7, max_tokens=40000,
                            tag="generator", reasoning=self.cfg.GENERATOR_REASONING)
        try:
            return parse_files(raw), raw
        except BundleError as e:
            return {}, f"{e}\n{raw}"

    def generate(self, levers, theta, tools):
        lever_txt = "\n".join(f"- {l['id']} ({l['domain']}): {l['description']}" for l in levers)
        avail = ", ".join(sorted(t for t, ok in (tools or {}).items() if ok))
        notes = domain_notes(levers[0]["domain"])
        user = (f"Generate ONE new task bundle.\n\nDomain: {levers[0]['domain']}\nMutation levers to apply:\n{lever_txt}\n\n"
                f"Target difficulty: {DIFFICULTY.get(self.cfg.DIFFICULTY, DIFFICULTY['medium'])}\n\n"
                + (f"=== DOMAIN NOTES (verified on the worker image; follow them exactly, they override any "
                   f"ngspice-specific wording above) ===\n{notes}\n\n" if notes else "") +
                f"Parameter vector theta (derive every numeric spec value from these; record the mapping in "
                f"meta.json \"parameters\"): {json.dumps(theta)}\n\nSolvers installed in the worker image: {avail}\n"
                f"meta.json \"lever_ids\" must be {json.dumps([l['id'] for l in levers])}.")
        files, raw = self._call(user)
        return Bundle(files), raw

    def repair(self, bundle, feedback):
        """Feed exact gate failures back; the generator returns only the files it changes."""
        user = ("The task bundle below FAILED verification. Fix the root cause and return ONLY the files you "
                "change, each as a complete file in the same <<<FILE path>>> ... <<<END>>> format (unchanged files "
                "must be omitted; to fix a spec/grader mismatch change whichever side is wrong). Keep the task "
                "family, levers and difficulty; do not make the task trivial to get past the gates.\n\n"
                f"=== VERIFICATION FAILURES ===\n{feedback[:9000]}\n\n=== CURRENT BUNDLE ===\n{bundle.render()}")
        files, raw = self._call(user)
        merged = dict(bundle.files)
        merged.update(files)
        return Bundle(merged), bool(files), raw
