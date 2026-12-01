"""Runtime configuration: one flat env file per environment (configs/local.env, configs/cloud.env).
Real environment variables override the file, so secrets never need to be written to disk."""
import os
from dataclasses import dataclass, fields


@dataclass
class Cfg:
    # TODO: move to external config file iiuc this is defaults. keep this file short. Keep models as their own constants.
    # all numbers and strings are currently magic constants. but use discretion. numbers actually mostly seem good. "z-ai/glm-5.3" could be another constant.
    # --- infrastructure ---
    KUBE_CONTEXT: str = "docker-desktop"
    K8S_NAMESPACE: str = "ee-rlvr"
    MAX_CONCURRENCY: int = 4            # parallel sandboxes (rollouts) at once
    SANDBOX_CLAIM_TIMEOUT_S: int = 180
    STORAGE_URI: str = "file://./runs"  # fsspec URI: file://, s3://, gs://
    DB_URL: str = "sqlite:///./runs/telemetry.db"
    # --- models (OpenRouter ids) ---
    OPENROUTER_BASE_URL: str = "https://openrouter.ai/api/v1"
    GENERATOR_MODEL: str = "z-ai/glm-5.3"
    JUDGE_MODEL: str = "google/gemini-3.8-flash"
    SOLVER_MODEL: str = "deepseek/deepseek-v4.1-flash-1017"
    CEILING_MODEL: str = ""             # optional frontier ceiling check, e.g. z-ai/glm-5.3
    # Solver ladder: "name=model@k,name=model@k,...", cheapest first. Each step runs k rollouts; the next
    # step only runs if the pass rate is <= BAND_HI (so cheap models filter out easy tasks before any
    # money is spent on expensive ones). Empty = one step: SOLVER_MODEL with PASS_K rollouts.
    SOLVER_LADDER: str = ""
    LADDER_RUN_ALL: int = 0             # 1 = run every ladder step regardless of pass rate (comparison runs)
    EVOLVER_MODEL: str = "z-ai/glm-5.3"
    # reasoning effort per role (low|medium|high|max, "" = provider default). A model may offer only some of
    # these (GLM 5.3 and Kimi K3.1: low, high, max); OpenRouter maps an unsupported value to the nearest one,
    # so set a value the model lists. An explicit value keeps
    # reasoning models from spending minutes / the whole token budget before the first output token.
    GENERATOR_REASONING: str = "medium"
    JUDGE_REASONING: str = "medium"
    SOLVER_REASONING: str = "medium"
    # OpenRouter provider slugs for solver calls, comma separated, tried in order with no fallback (for example
    # "z-ai/fp8" or "moonshotai/mxfp4"; slugs are the `tag` values of /api/v1/models/<model>/endpoints). Empty =
    # OpenRouter's default routing, which favours the cheapest hosts; those can serve a more heavily quantized
    # copy of the model than its maker does, and prices differ up to 20x between hosts.
    SOLVER_PROVIDER: str = ""
    # Price ceiling "input,output" in $ per million tokens: OpenRouter keeps its default routing but skips hosts
    # above it (one host charging 4x the usual price otherwise eats a run's budget). Empty = no ceiling.
    SOLVER_MAX_PRICE: str = ""
    MAX_RUN_COST_USD: float = 3.0       # hard stop for LLM spend per invocation
    # --- pipeline knobs ---
    DOMAINS: str = "analog_spice"       # comma list; levers outside these domains are not sampled ("" = all)
    TOOLS: str = ""                     # comma list of worker tools (ngspice, openems, kicad, iverilog, skrf ...).
                                        # When set, task i uses a lever that requires TOOLS[i % n] (round-robin)
    DIFFICULTY: str = "medium"          # easy | medium | hard — target difficulty given to the generator
    LEVERS_PER_TASK: int = 2
    MAX_REPAIR_RETRIES: int = 3         # generator repair attempts per task (stage 1 + stage 2 share it)
    MIN_REF_MARGIN: float = 0.03        # reference must clear every numeric limit by this relative margin
    PASS_K: int = 8                     # rollouts per task for pass@k
    # --- solver budget per attempt (docs/FAILURE_DEFINITION.md). Turns and tokens are the real budget:
    # they measure work done and are the same for every model. The two timeouts are safety nets only.
    MAX_SOLVER_TURNS: int = 80
    SOLVER_TOKEN_BUDGET: int = 360000   # total output tokens per attempt, thinking included
    SOLVER_REPLY_MAX_TOKENS: int = 32000  # output tokens for one reply, thinking included
    SOLVER_REPLY_TIMEOUT_S: int = 900   # one reply; the first timeout costs a turn, the second ends the attempt
    SOLVER_ATTEMPT_TIMEOUT_S: int = 3600  # whole attempt, wall clock
    SOLVER_ATTEMPT_MAX_USD: float = 0.0   # model spend per attempt; reaching it ends the attempt like a turn limit (0 = off)
    NET_OUTAGE_WAIT_S: int = 3600         # wait this long for our own network to come back before failing a call
    RESUME_FROM: str = ""                 # rollouts directory of an interrupted run to keep / continue attempts from
    KEEP_RESUME_RUNS: int = 20            # resume data (transcript + checkpoint) is kept for this many newest runs
    SOLVER_WRAPUP_TURNS: int = 3          # hand-in replies after the budget is spent (0 = off)
    SOLVER_CMD_TIMEOUT_S: int = 300
    # --- conversation history re-sent to the solver each turn (failure definition v1.4). The full transcript is
    # always logged; these only shape what the model is sent. SOLVER_HISTORY_FULL_TURNS=0 sends everything (v1.3).
    SOLVER_HISTORY_FULL_TURNS: int = 10   # command output of the newest N turns is sent in full
    SOLVER_HISTORY_TRIM_BATCH: int = 5    # older output is shortened in steps of this many turns, so the start of
                                          # the conversation stays identical between steps (provider prompt cache)
    SOLVER_HISTORY_KEEP_CHARS: int = 400  # characters kept of a shortened output (its first and last part)
    GRADE_TIMEOUT_S: int = 180
    STAGE2_BLOCKING: int = 0            # 0 = the LLM fairness judge is advisory (recorded, never rejects a task);
                                        # tasks are gated on the deterministic checks of stage 1. 1 = old behaviour
    BAND_LO: float = 0.125              # golden learnable band (inclusive)
    BAND_HI: float = 0.625
    EVOLVE_EVERY_N_TASKS: int = 50      # 0 disables prompt evolution
    EVOLVE_MAX_GROWTH: float = 1.5      # evolvable section may grow at most this factor per evolution
    # --- run control ---
    MAX_TASKS: int = 5                  # candidate tasks to attempt per invocation
    STOP_AFTER_VALID: int = 0           # stop once this many tasks are fully validated (0 = no early stop)

    @classmethod
    # TODO: Same with cls as below comments. I'm not sure what that means or what it does without tracing.
    def load(cls, env_path=None, **overrides):
        # TODO: vals rename to something more descriptive.
        vals = {}
        if env_path:
            # TODO: Refactor out into a separate funciton, descriptive of what's going on.
            with open(env_path) as f:
                for line in f:
                    line = line.split("#", 1)[0].strip()
                    if "=" in line:
                        k, v = line.split("=", 1)
                        vals[k.strip()] = v.strip().strip('"').strip("'")
        cfg = cls()
        for f_ in fields(cls):
            # TODO: Same as above. I should know what raw is without tracing the var. Also refactor the loop into
            # clear description.
            raw = overrides.get(f_.name)
            if raw is None:
                raw = os.environ.get(f_.name, vals.get(f_.name))
            if raw is not None:
                setattr(cfg, f_.name, type(getattr(cfg, f_.name))(raw))
        return cfg

    @property
    def ladder(self):
        """[{"name", "model", "k"}] parsed from SOLVER_LADDER (or the single SOLVER_MODEL/PASS_K step)."""
        steps = []
        # TODO: Extract into helper function same as above. also what is part here? more descriptive please.
        for part in self.SOLVER_LADDER.split(","):
            if not part.strip():
                continue
            # TODO: what is name/model distinction? comment explaining pls. maybe with example.
            name, rest = part.strip().split("=", 1)
            model, _, k = rest.rpartition("@")
            steps.append({"name": name.strip(), "model": model.strip(), "k": int(k)})
        # TODO: Refactor second part into another variable.
        return steps or [{"name": "rollout", "model": self.SOLVER_MODEL, "k": self.PASS_K}]

    @property
    def tool_list(self):
        return [t.strip() for t in self.TOOLS.split(",") if t.strip()]

    @property
    def domains(self):
        return [d.strip() for d in self.DOMAINS.split(",") if d.strip()]
