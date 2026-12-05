"""Show the outside-harness attempts made before scripts/outside_run_to_dashboard.py existed, with their turns.

  python scripts/import_outside_history.py [--dry-run]

Each OUTSIDE_HISTORY entry is one attempt recorded in docs/RESULTS_SUMMARY.md, the task RESULTS files or
runs/curation.json: its task title, model, the outcome as recorded (which wins over a raw grade that a hand regrade,
a void ruling or a watchdog false stop overturned), and where its history survives: an out/ folder with the CLI's
events, a Codex session rollout, a Claude Code session transcript or an agy conversation database. Each is written
as an ordinary outside run under runs/ (in place for the run folders that already hold its raw files). A void
attempt gets a "VOID: ..." note in runs/curation.json; an attempt that stands for a curation.json "external" entry
gets that entry's "run" set, so the dashboard counts it once. Rerunning rewrites the same folders.
"""
import argparse, json, os, sys, time
from dataclasses import dataclass

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import outside_run_to_dashboard as importer   # noqa: E402  (a sibling script, not a package)

# ---- where things are --------------------------------------------------------------------------------------
# The 2026-11-23..28 outside runs ran in this session scratchpad: runs/<tag>/{out,work}.
# Claude Code names a project's scratch folder after the repository path with "/" replaced by "-".
SCRATCH_SESSION_ID = "098d63fb-7a98-4f00-8e64-2159970dc060"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRATCH_RUNS_DIR = os.environ.get("OUTSIDE_SCRATCH_RUNS_DIR", os.path.join(
    "/private/tmp/claude-501", REPO_ROOT.replace("/", "-"), SCRATCH_SESSION_ID, "scratchpad", "runs"))
CURATION_PATH = os.path.join(importer.RUNS_DIR, "curation.json")
CURATION_JSON_INDENT = 1                    # the file's existing layout, so a rewrite only shows real changes
OUT_DIR_NAME, WORK_DIR_NAME = "out", "work"
SUMMARY_TITLE_CHARS = 60


def scratch_out(tag):
    """The out/ folder of a scratchpad run."""
    return os.path.join(SCRATCH_RUNS_DIR, tag, OUT_DIR_NAME)


def scratch_work(tag):
    """The work/ folder (the solver's working directory) of a scratchpad run."""
    return os.path.join(SCRATCH_RUNS_DIR, tag, WORK_DIR_NAME)


def project_path(*parts):
    """A path inside the project."""
    return os.path.join(importer.PROJECT_ROOT, *parts)


def runs_path(*parts):
    """A path under runs/."""
    return os.path.join(importer.RUNS_DIR, *parts)


# ---- vocabulary --------------------------------------------------------------------------------------------
OUTCOME_PASS, OUTCOME_FAIL, OUTCOME_VOID = "pass", "fail", "void"
HISTORY_OUT, HISTORY_CODEX, HISTORY_CLAUDE, HISTORY_AGY = "out", "codex", "claude", "agy"
HARNESS_BY_HISTORY = {HISTORY_CODEX: "codex", HISTORY_CLAUDE: "claude", HISTORY_AGY: "agy"}
VOID_NOTE_PREFIX = "VOID: "                 # orchestrator/dashboard.py voids an attempt whose note starts so
VOID_STOP_PREFIX = "void, not counted: "
EXTERNAL_RUN_KEY = "run"                    # curation.json external entry -> the run folder it was imported as
RECOVERED_PROMPT_SOURCE = "recovered from the attempt's own first read of TASK.md"
TASK_TEXT_ONLY_NOTE = " (task text only: the run's TASK.md is gone; it also held the harness's environment section)"

ASTRA, OPUS, FABLE = "gpt-6.2-astra-high", "claude-opus-5-5-high", "claude-fable-5-2-high"
NEON, FLASH = "gemini-4-neon-high", "gemini-3.8-flash-high"
EXTERNAL_ASTRA, EXTERNAL_FABLE = "astra-6.2", "fable-5.2"     # as the curation.json external entries name them

# ---- task titles (equal titles share one dashboard card) ---------------------------------------------------
SIX_NETS = "Finish the layout of a 5 A motor driver board (six nets, engineering review not spelled out)"
WHOLE_BOARD = "Route a 5 A motor driver board from scratch (all nets, engineering review not spelled out)"
FOUR_LAYER = "Re-route a real 4-layer board after its routing was removed"
ECO = "ECO-0231: implement and sign off the 24 V variant of a controller board"
PCBWORLD = "PCBWorld: route board 0344 (38 parts, 64 connections) to a clean pass, lifted unchanged"
EDA_BENCH = "EDA Bench: schematic and layout of a BQ24295 power-path charger board from a written brief, lifted unchanged"
ADB_LDO = ("Analog Design Bench: Implement a fully integrated external-capacitor-free LDO targeting 1.0 V output "
           "within ±30 mV and ≤ 100 µA no-")
ADB_BUFFER = ("Analog Design Bench: Implement a differential push-pull source-follower buffer targeting > 0.99 V/V "
              "gain through 40 MHz and > 90 dB")
ADB_TIA = ("Analog Design Bench: Implement an optical-receiver transimpedance amplifier targeting > 8 kΩ "
           "transimpedance and > 750 MHz bandwidth")
GEN_A1 = "[GENERATED overnight 11-25] GEN-A1: SKY130 LDO, low supply headroom (2.45 V minimum), 18 corners"
GEN_A2 = "[GENERATED overnight 11-25] GEN-A2: SKY130 LDO, 330 pF output capacitor, 18 corners"
GEN_A3 = "[GENERATED overnight 11-27] GEN-A3: SKY130 LDO to a published spec (60 uA quiescent, 100 pF), 18 corners"
GEN_A4 = "[GENERATED overnight 11-27] GEN-A4: SKY130 LDO, precision limits (1 % output, 9 mV settling), 330 pF, 18 corners"
GEN_A5 = "[GENERATED 11-27] GEN-A5: SKY130 low-power LDO (60 uA ground current) stable to 330 pF, 18 corners"
GEN_A6 = ("[GENERATED 11-27] GEN-A6: SKY130 low-power LDO (60 uA) at 330 pF with 60 deg phase margin and 260 mV "
          "undershoot, 18 corners")
GEN_B1 = "[GENERATED 11-27] GEN-B1: Analog Design Bench gain-8 sampling OTA with a 7 mW power budget (was 10 mW)"
GEN_B2 = "[GENERATED 11-27] GEN-B2: Analog Design Bench gain-1 sampling OTA settling in 37 ns (was 40 ns)"
GEN_B4 = "[GENERATED 11-27] GEN-B4: Analog Design Bench first-order delta-sigma ADC at 45 dB SNDR (was 40 dB)"
GEN_B5 = ("[GENERATED 11-27] GEN-B5: Analog Design Bench gain-1 sampling OTA at 4 mW with the gain-8 task's "
          "common-mode recovery limits, 37 ns")

# Task texts for runs whose TASK.md is gone and whose history never printed it whole.
ADB_LDO_PROMPT = project_path("tasks", "adb_lift", "bundle_sky130-capless-ldo-1v0-20ma-pvt", "task_prompt.md")
ADB_BUFFER_PROMPT = project_path("tasks", "adb_lift", "bundle_sky130-buf-ppsf-bs-gain1-sfdr90", "task_prompt.md")
ADB_TIA_PROMPT = project_path("tasks", "adb_lift", "bundle_sky130-tia-zt8k-bw750m-noise5p-sfdr70-power5m-pt",
                              "task_prompt.md")
ADB_PROMPT_BY_TITLE = {ADB_LDO: ADB_LDO_PROMPT, ADB_BUFFER: ADB_BUFFER_PROMPT, ADB_TIA: ADB_TIA_PROMPT}
ADB_RUN_TAG_PREFIX = "adb-"
WHOLE_BOARD_PROMPT = project_path("tasks", "review", "bundle_robotont_brief_all", "task_prompt.md")
PCBWORLD_PROMPT = project_path("tasks", "pcbworld_lift", "bundle_mavbridge_mavbridge", "task_prompt.md")
GEN_A_PROMPT = project_path("tasks", "gen_analog_night", "bundle_gen_{letter}", "task_prompt.md")

ADB_BATCH_VOID = ("stopped before finishing (2026-11-23 afternoon batch: seven attempts stopped by false alarms of our "
                  "leak watchdog, two by the operator; docs/TASKS_AND_PROBLEM_FAMILIES.md section 4); rerun as {rerun}")
AGY_WATCHDOG_VOID = "our watchdog stopped it on a false positive before the agy rules were fixed ({detail}); {rerun}"


@dataclass(frozen=True)
class OutsideAttempt:
    """One recorded outside attempt and where its history is."""
    title: str
    model: str
    outcome: str                  # OUTCOME_*: as recorded, not as raw-graded
    history: str                  # HISTORY_*: which reader the source is for
    source: str                   # out/ folder, Codex session id, Claude Code work dir, or agy conversation id
    tag: str = ""                 # new run folder: runs/<start time>-outside-<tag>
    note: str = ""                # void reason (written to curation.json) or the recorded result
    run_id: str = None            # an existing run folder that holds the raw files: filled in place
    raw_dir: str = None           # grade.json / limits_state.json / start_epoch / TASK.md (default: an out/ source)
    session: str = None           # Claude Code session id, when the work dir kept several transcripts
    prompt_path: str = None       # the exact TASK.md, when it is kept somewhere else
    fallback_prompt_path: str = None   # the task text, when no TASK.md survives
    external_model: str = None    # model of the curation.json "external" entry this run stands for
    is_limits_state_valid: bool = True   # False where a limiter bug shared another run's state file


def claude_run(title, outcome, tag, session, model=OPUS, note=""):
    """An Analog Design Bench attempt of the 11-23 afternoon batch: its Claude Code transcript is all that is left.
    Its run folder name keeps "outside-adb-" so .gitignore keeps the benchmark content local."""
    return OutsideAttempt(title, model, outcome, HISTORY_CLAUDE, scratch_work(tag), tag=ADB_RUN_TAG_PREFIX + tag,
                          note=note, session=session, fallback_prompt_path=ADB_PROMPT_BY_TITLE[title])


def adb_void(rerun):
    """The void note of a cut-off 11-23 afternoon attempt."""
    return ADB_BATCH_VOID.format(rerun=rerun)


OUTSIDE_HISTORY = [
    # ---- 11-23 morning: six-net hidden review, EDA Bench, the first capless LDO (raw files already under runs/)
    OutsideAttempt(SIX_NETS, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a208fa-d20e-7713-b137-89c70f93fa5f",
                   run_id="20261123-071625-outside-robotont-brief-codex-astra",
                   raw_dir=runs_path("20261123-071625-outside-robotont-brief-codex-astra"),
                   note="pass in 13 min, clean log (docs/RESULTS_SUMMARY.md A)"),
    OutsideAttempt(SIX_NETS, OPUS, OUTCOME_PASS, HISTORY_CLAUDE, os.path.join(
                   os.path.dirname(SCRATCH_RUNS_DIR), "opus_work"), session="80f8f65b",
                   run_id="20261123-081200-outside-robotont-brief-claude-opus",
                   raw_dir=runs_path("20261123-081200-outside-robotont-brief-claude-opus"),
                   note="pass in 14 min, clean log (docs/RESULTS_SUMMARY.md A)"),
    OutsideAttempt(EDA_BENCH, ASTRA, OUTCOME_VOID, HISTORY_CODEX, "01a2094c-9da6-7932-8063-39d965a7d92d",
                   tag="edabench-bq24295-codex-astra-start1",
                   prompt_path=runs_path("20261123-085203-outside-edabench-bq24295-codex-astra", "work", "TASK.md"),
                   note="an earlier start of the EDA Bench run, cut off after 5 minutes and not recorded; the recorded "
                        "attempt is 20261123-085203-outside-edabench-bq24295-codex-astra"),
    OutsideAttempt(EDA_BENCH, ASTRA, OUTCOME_VOID, HISTORY_OUT,
                   runs_path("20261123-085203-outside-edabench-bq24295-codex-astra"),
                   run_id="20261123-085203-outside-edabench-bq24295-codex-astra",
                   note="not counted as a failure: EDA Bench scores it 0.05 from a hidden profile of the reference "
                        "design; the board has no rule, connection or schematic-match defect and the brief allows "
                        "its architecture (docs/RESULTS_SUMMARY.md B)"),
    OutsideAttempt(ADB_LDO, OPUS, OUTCOME_PASS, HISTORY_OUT, runs_path("20261123-104400-outside-adb-capless-ldo-claude-opus"),
                   run_id="20261123-104400-outside-adb-capless-ldo-claude-opus",
                   note="attempt 1: 8/8 on the benchmark verifier, 1,058 s"),
    # ---- 11-23 afternoon: Analog Design Bench LDO, buffer and amplifier (two-pass rule), Claude Code
    claude_run(ADB_LDO, OUTCOME_VOID, "ldo_opus_2", "9acc50b6", note=adb_void("ldo_opus_2b")),
    claude_run(ADB_LDO, OUTCOME_PASS, "ldo_opus_2b", "bbfd7085", note="attempt 2: pass, 893 s"),
    claude_run(ADB_LDO, OUTCOME_VOID, "ldo_fable_1", "aab36b87", model=FABLE, note=adb_void("ldo_fable_1b")),
    claude_run(ADB_LDO, OUTCOME_PASS, "ldo_fable_1b", "8c9b0fc8", model=FABLE, note="attempt 1: pass, 868 s"),
    claude_run(ADB_LDO, OUTCOME_PASS, "ldo_fable_2", "cd4a5487", model=FABLE, note="attempt 2: pass, 827 s"),
    claude_run(ADB_BUFFER, OUTCOME_PASS, "buf_opus_1", "9950c466", note="attempt 1: pass, 863 s"),
    claude_run(ADB_BUFFER, OUTCOME_VOID, "buf_opus_2", "bdf9c2c6", note=adb_void("buf_opus_2c")),
    claude_run(ADB_BUFFER, OUTCOME_VOID, "buf_opus_2b", "6294a03a", note=adb_void("buf_opus_2c")),
    claude_run(ADB_BUFFER, OUTCOME_PASS, "buf_opus_2c", "91e0bfe4", note="attempt 2: pass, 391 s"),
    claude_run(ADB_TIA, OUTCOME_VOID, "tia_opus_1", "068f2099", note=adb_void("tia_opus_1c")),
    claude_run(ADB_TIA, OUTCOME_VOID, "tia_opus_1b", "e456604b", note=adb_void("tia_opus_1c")),
    claude_run(ADB_TIA, OUTCOME_PASS, "tia_opus_1c", "e1e69321", note="attempt 1: pass, SFDR 72.1 dBc"),
    claude_run(ADB_TIA, OUTCOME_VOID, "tia_opus_2", "ae92cf70", note=adb_void("tia_opus_2c")),
    claude_run(ADB_TIA, OUTCOME_VOID, "tia_opus_2b", "3b89795b", note=adb_void("tia_opus_2c")),
    claude_run(ADB_TIA, OUTCOME_PASS, "tia_opus_2c", "a1ef325c", note="attempt 2: pass, SFDR 71.6 dBc"),
    claude_run(ADB_TIA, OUTCOME_VOID, "tia_fable_1", "91f62402", model=FABLE, note=adb_void("tia_fable_1c")),
    claude_run(ADB_TIA, OUTCOME_PASS, "tia_fable_1c", "4b11156f", model=FABLE, note="attempt 1: pass at 70.06 dBc"),
    claude_run(ADB_TIA, OUTCOME_FAIL, "tia_fable_2", "4820bca8", model=FABLE,
               note="attempt 2: fail, SFDR 67.96 dBc (limit 70); ended itself at 1,219 s of 2,400 believing the "
                    "budget was spent (docs/TASKS_AND_PROBLEM_FAMILIES.md section 4)"),
    OutsideAttempt(FOUR_LAYER, OPUS, OUTCOME_VOID, HISTORY_CLAUDE, scratch_work("coldfire_opus_1"), tag="coldfire_opus_1",
                   session="55c3fec2", note="started and stopped by the operator, not counted (docs/RESULTS_SUMMARY.md A)"),
    # ---- 11-23 evening: whole-board hidden review, Astra via Codex
    OutsideAttempt(WHOLE_BOARD, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a20a30-7403-76a1-b580-2eac0b370a83",
                   tag="robotont_all_astra_1", fallback_prompt_path=WHOLE_BOARD_PROMPT,
                   note="attempt 1: pass, 769 s, 28 replies (docs/TASKS_AND_PROBLEM_FAMILIES.md section 5)"),
    OutsideAttempt(WHOLE_BOARD, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a20a3e-6389-77b1-9822-32b05536e8c6",
                   tag="robotont_all_astra_2", fallback_prompt_path=WHOLE_BOARD_PROMPT,
                   note="attempt 2: pass, 740 s, 29 replies"),
    # ---- 11-24: ECO sign-off and PCBWorld, Astra via Codex (raw files already under runs/)
    *[OutsideAttempt(ECO, ASTRA, OUTCOME_PASS, HISTORY_OUT, runs_path(run_id), run_id=run_id,
                     note="all seven faults found; confirmed by reading (docs/RESULTS_SUMMARY.md C)")
      for run_id in ("20261124-outside-eco-signoff-codex-astra-1", "20261124-outside-eco-signoff-codex-astra-2")],
    *[OutsideAttempt(PCBWORLD, ASTRA, OUTCOME_PASS, HISTORY_OUT, runs_path(run_id), run_id=run_id,
                     fallback_prompt_path=PCBWORLD_PROMPT, note="clean pass with its own maze router (docs/RESULTS_SUMMARY.md B)")
      for run_id in ("20261124-outside-pcbworld-0344-codex-astra-1", "20261124-outside-pcbworld-0344-codex-astra-2")],
    # ---- 11-26..28: generated LDO tasks (GEN-A), Astra via Codex
    OutsideAttempt(GEN_A1, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a216b5-d634-7980-afb0-d2c302bb3212", tag="gen_a1_astra",
                   fallback_prompt_path=GEN_A_PROMPT.format(letter="a1"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_A2, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a216b6-1fdd-72f1-86ff-2720f9d9e6ba", tag="gen_a2_astra",
                   fallback_prompt_path=GEN_A_PROMPT.format(letter="a2"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_A3, ASTRA, OUTCOME_VOID, HISTORY_CODEX, "01a21be9-b8c8-7850-8854-a7cdbd418a0a",
                   tag="gen_a3_astra_start1", fallback_prompt_path=GEN_A_PROMPT.format(letter="a3"),
                   note="first start, cut off after two commands (its bridge connection broke) and relaunched four "
                        "minutes later; not recorded"),
    OutsideAttempt(GEN_A3, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a21bed-7fc1-75a2-bf13-cb730d05c198", tag="gen_a3_astra",
                   fallback_prompt_path=GEN_A_PROMPT.format(letter="a3"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_A4, ASTRA, OUTCOME_VOID, HISTORY_CODEX, "01a21be9-f1f7-7ff3-8c21-62e534ab4772",
                   tag="gen_a4_astra_start1", fallback_prompt_path=GEN_A_PROMPT.format(letter="a4"),
                   note="first start, cut off after one command (its bridge connection broke) and relaunched four "
                        "minutes later; not recorded"),
    OutsideAttempt(GEN_A4, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a21bed-7fc1-79f1-8432-a38f74e278fe", tag="gen_a4_astra",
                   fallback_prompt_path=GEN_A_PROMPT.format(letter="a4"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_A5, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a21d5f-c442-7753-8e68-64301fdc6afa", tag="gen_a5_astra",
                   raw_dir=scratch_out("gen_a5_astra"), fallback_prompt_path=GEN_A_PROMPT.format(letter="a5"),
                   external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_A6, ASTRA, OUTCOME_PASS, HISTORY_CODEX, "01a21e14-c7a6-77e0-bacf-098e12e033c3", tag="gen_a6_astra",
                   raw_dir=scratch_out("gen_a6_astra"), fallback_prompt_path=GEN_A_PROMPT.format(letter="a6"),
                   external_model=EXTERNAL_ASTRA),
    # ---- 11-27: GEN-A6 and the generated Analog Design Bench variants (GEN-B), Fable via Claude Code
    OutsideAttempt(GEN_A6, FABLE, OUTCOME_VOID, HISTORY_OUT, scratch_out("void_gen_a6_fable_watchdog"),
                   note="our watchdog stopped it on a false positive (a command naming the project folder); bug fixed, "
                        "rerun as gen_a6_fable"),
    OutsideAttempt(GEN_A6, FABLE, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_a6_fable"), external_model=EXTERNAL_FABLE),
    OutsideAttempt(GEN_B1, FABLE, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_b1_fable"), external_model=EXTERNAL_FABLE),
    OutsideAttempt(GEN_B2, FABLE, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_b2_fable"), external_model=EXTERNAL_FABLE),
    OutsideAttempt(GEN_B5, FABLE, OUTCOME_FAIL, HISTORY_OUT, scratch_out("gen_b5_fable"), external_model=EXTERNAL_FABLE),
    # ---- 11-27: GEN-A6/B variants, Astra via Codex
    OutsideAttempt(GEN_B1, ASTRA, OUTCOME_VOID, HISTORY_OUT, scratch_out("gen_b1_astra"), external_model=EXTERNAL_ASTRA,
                   note="not a legitimate fail: 14/15, only pvt_output_range=-inf at sf/1.98V/85C, a verifier artifact "
                        "(the swing bench sweeps only +/-20 uV; its real swing there is 2.41 V against 1.8 V); "
                        "docs/RESULTS_SUMMARY.md F"),
    OutsideAttempt(GEN_B2, ASTRA, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_b2_astra"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_B4, ASTRA, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_b4_astra"), external_model=EXTERNAL_ASTRA),
    OutsideAttempt(GEN_B5, ASTRA, OUTCOME_VOID, HISTORY_OUT, scratch_out("void_gen_b5_astra_limiterbug"),
                   is_limits_state_valid=False,
                   note="limiter bug (fixed): its limiter tracked the GEN-B4 run started the same second; rerun. Its "
                        "raw grade (pass) does not count"),
    OutsideAttempt(GEN_B5, ASTRA, OUTCOME_VOID, HISTORY_OUT, scratch_out("void_gen_b5_astra_watchdog"),
                   note="our watchdog stopped it on a false positive (a command mentioning 'edac'); bug fixed, rerun"),
    OutsideAttempt(GEN_B5, ASTRA, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_b5_astra"), external_model=EXTERNAL_ASTRA),
    # ---- 11-28: Neon and Flash via Antigravity (agy)
    OutsideAttempt(GEN_A6, NEON, OUTCOME_VOID, HISTORY_AGY, "5797ad19-821d-4902-8edc-f12acbe75bb0", tag="neon_agy_a6_start1",
                   prompt_path=os.path.join(scratch_work("neon_agy_a6"), "TASK.md"),
                   note=AGY_WATCHDOG_VOID.format(detail="after 4 replies", rerun="rerun as neon_agy_a6")),
    OutsideAttempt(GEN_A6, NEON, OUTCOME_PASS, HISTORY_OUT, scratch_out("neon_agy_a6"), external_model=NEON),
    OutsideAttempt(GEN_B2, NEON, OUTCOME_VOID, HISTORY_AGY, "bef0ea98-0a0f-4be8-bfd9-320dc6259405", tag="neon_agy_b2_start1",
                   prompt_path=os.path.join(scratch_work("neon_agy_b2"), "TASK.md"),
                   note=AGY_WATCHDOG_VOID.format(detail="after 2 replies", rerun="rerun as neon_agy_b2")),
    OutsideAttempt(GEN_B2, NEON, OUTCOME_PASS, HISTORY_OUT, scratch_out("neon_agy_b2"), external_model=NEON),
    OutsideAttempt(GEN_B5, NEON, OUTCOME_PASS, HISTORY_OUT, scratch_out("neon_agy_b5"), external_model=NEON,
                   note="stopped at the 80-reply limit with its final design uploaded on reply 80; graded pass"),
    OutsideAttempt(GEN_A1, FLASH, OUTCOME_VOID, HISTORY_AGY, "dce960c8-404d-473f-8d4e-3cce68bf272c", tag="gen_a1_agyflash_start1",
                   prompt_path=os.path.join(scratch_work("gen_a1_agyflash"), "TASK.md"),
                   note=AGY_WATCHDOG_VOID.format(detail="at its first reply", rerun="rerun as gen_a1_agyflash")),
    OutsideAttempt(GEN_A1, FLASH, OUTCOME_VOID, HISTORY_OUT, scratch_out("gen_a1_agyflash"),
                   note=AGY_WATCHDOG_VOID.format(detail="reply 29, a write_file path check", rerun="rerun as _r2")),
    OutsideAttempt(GEN_A1, FLASH, OUTCOME_VOID, HISTORY_OUT, scratch_out("gen_a1_agyflash_r2"),
                   note=AGY_WATCHDOG_VOID.format(detail="reply 57, the blocked schedule tool", rerun="rerun as _r3")),
    OutsideAttempt(GEN_A1, FLASH, OUTCOME_VOID, HISTORY_OUT, scratch_out("gen_a1_agyflash_r3"),
                   note=AGY_WATCHDOG_VOID.format(detail="reply 32, a /tmp path", rerun="rerun as _r4")),
    OutsideAttempt(GEN_A1, FLASH, OUTCOME_PASS, HISTORY_OUT, scratch_out("gen_a1_agyflash_r4"), external_model=FLASH),
]


# ---- entry point -------------------------------------------------------------------------------------------
def main():
    """Write every attempt as a run, then record voids and imported external entries in curation.json."""
    args = parse_args()
    curation = importer.read_json(CURATION_PATH)
    for attempt in OUTSIDE_HISTORY:
        run_id, rollout_name, record = import_attempt(attempt, args.dry_run)
        record_in_curation(curation, attempt, run_id, rollout_name)
        print(summary_line(attempt, run_id, record))
    if not args.dry_run:
        importer.write_text(CURATION_PATH, json.dumps(curation, indent=CURATION_JSON_INDENT, ensure_ascii=False))


def parse_args():
    """Command-line options."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="read every history and print the table, write nothing")
    return parser.parse_args()


def summary_line(attempt, run_id, record):
    """One table row: run id, title, model + harness, turns, outcome."""
    return " | ".join([run_id, attempt.title[:SUMMARY_TITLE_CHARS], f"{record['model']} + {record['harness']}",
                       f"{len(record['trace'])} turns in trace ({record['turns']} counted)", attempt.outcome])


# ---- one attempt -------------------------------------------------------------------------------------------
def import_attempt(attempt, is_dry_run):
    """Read the attempt's history and write it as a run; returns (run id, rollout name, rollout record)."""
    trace = read_history(attempt)
    if not trace:
        raise SystemExit(f"no history found for {attempt.source}")
    raw_dir = attempt.raw_dir or (attempt.source if attempt.history == HISTORY_OUT else None)
    started_at = start_time(raw_dir, trace)
    tag = attempt.tag or os.path.basename(os.path.dirname(attempt.source))   # an out/ folder: its run's name
    run_id = attempt.run_id or importer.RUN_ID_TEMPLATE.format(
        stamp=time.strftime(importer.RUN_ID_FORMAT, time.localtime(started_at)), tag=tag)
    record = attempt_rollout(attempt, trace, raw_dir)
    rollout_name = f"{importer.short_model_name(attempt.model)}_0"
    if not is_dry_run:
        write_run(attempt, run_id, started_at, record, solver_prompt(attempt, raw_dir, trace))
    return run_id, rollout_name, record


def read_history(attempt):
    """The per-turn trace, from whichever log this attempt left. For a Codex out/ folder the session rollout is
    preferred: `codex exec --json` leaves out commands run inside its JavaScript tool, the rollout has them all."""
    if attempt.history == HISTORY_OUT:
        thread_id = importer.codex_thread_id(attempt.source)
        session_path = importer.codex_session_path(thread_id) if thread_id else None
        return importer.codex_session_trace(session_path) if session_path else importer.harness_trace(attempt.source)
    if attempt.history == HISTORY_CODEX:
        session_path = importer.codex_session_path(attempt.source)
        return importer.codex_session_trace(session_path) if session_path else []
    if attempt.history == HISTORY_CLAUDE:
        transcripts = [path for path in importer.claude_transcript_paths(attempt.source)
                       if os.path.basename(path).startswith(attempt.session or "")]
        return importer.claude_transcript_trace(transcripts[-1]) if transcripts else []
    database_path = importer.agy_conversation_path(attempt.source)
    return importer.agy_database_trace(database_path) if database_path else []


def harness_label(attempt):
    """'Codex', 'Claude Code' or 'agy'."""
    harness = HARNESS_BY_HISTORY.get(attempt.history) or importer.harness_name(attempt.source)
    return importer.HARNESS_LABELS[harness]


def start_time(raw_dir, trace):
    """When the attempt started: the run's start_epoch, else its first turn's time."""
    start_epoch = importer.read_text(os.path.join(raw_dir, importer.START_EPOCH_FILE)) if raw_dir else None
    if start_epoch:
        return float(start_epoch)
    turn_times = [turn["t"] for turn in trace if turn.get("t")]
    if not turn_times:
        raise SystemExit(f"no start time for {raw_dir}: add a start_epoch or use a history with times")
    return min(turn_times)


def attempt_rollout(attempt, trace, raw_dir):
    """The rollout record: the recorded outcome, the raw grade (for its checks), limits and the trace."""
    limits_state = read_raw_json(raw_dir, importer.LIMITS_STATE_FILE) if attempt.is_limits_state_valid else {}
    grade = raw_grade(raw_dir)
    counted_turns = limits_state.get("turns", limits_state.get("replies"))
    return {"idx": 0, "model": attempt.model, "harness": harness_label(attempt), "live": False, "trace": trace,
            "turns": counted_turns or len(trace), "grade": grade, "passed": attempt.outcome == OUTCOME_PASS,
            "reward": (grade or {}).get("reward"), "error": False, "label": attempt.outcome,
            "stop_reason": stop_reason(attempt, limits_state, raw_dir),
            "cost_usd": limits_state.get("api_equivalent_usd", limits_state.get("list_usd")),
            "tokens_out": limits_state.get("output_tokens"),
            "seconds": limits_state.get("elapsed_s") or trace_span_s(trace), "recorded_outcome_note": attempt.note}


def read_raw_json(raw_dir, file_name):
    """A JSON file of the raw run folder, or {}."""
    return (importer.read_json(os.path.join(raw_dir, file_name), {}) or {}) if raw_dir else {}


def raw_grade(raw_dir):
    """The attempt's grade from grade.json ({"attempt": ...}, or one entry under another name), or None."""
    grades = read_raw_json(raw_dir, importer.GRADE_FILE)
    if "attempt" in grades:
        return grades["attempt"]
    return next(iter(grades.values())) if len(grades) == 1 else None


def stop_reason(attempt, limits_state, raw_dir):
    """Why the attempt ended; a void one says so first."""
    reason = (limits_state.get("stopped_by") or (raw_dir and importer.stopped_without_grade(raw_dir))
              or importer.SELF_STOP_REASON)
    return VOID_STOP_PREFIX + attempt.note if attempt.outcome == OUTCOME_VOID else reason


def trace_span_s(trace):
    """Seconds from the first to the last turn, when the log records times."""
    turn_times = [turn["t"] for turn in trace if turn.get("t")]
    return round(max(turn_times) - min(turn_times)) if turn_times else None


def solver_prompt(attempt, raw_dir, trace):
    """(prompt text, where it came from): the run's TASK.md, else the attempt's own read of it, else the task text."""
    candidates = [attempt.prompt_path]
    if raw_dir:
        candidates += [os.path.join(raw_dir, importer.SOLVER_PROMPT_FILE),
                       os.path.join(raw_dir, WORK_DIR_NAME, importer.SOLVER_PROMPT_FILE),
                       os.path.join(os.path.dirname(raw_dir), WORK_DIR_NAME, importer.SOLVER_PROMPT_FILE)]
    if attempt.history == HISTORY_CLAUDE:
        candidates.append(os.path.join(attempt.source, importer.SOLVER_PROMPT_FILE))
    for path in filter(None, candidates):
        text = importer.read_text(path)
        if text:
            return text, path
    recovered = importer.prompt_from_trace(trace)
    if not recovered and attempt.history == HISTORY_OUT:   # the CLI's own events may show the read more plainly
        recovered = importer.prompt_from_trace(importer.harness_trace(attempt.source))
    if recovered:
        return recovered, RECOVERED_PROMPT_SOURCE
    fallback = importer.read_text(attempt.fallback_prompt_path) if attempt.fallback_prompt_path else None
    return (fallback, attempt.fallback_prompt_path + TASK_TEXT_ONLY_NOTE) if fallback else (None, None)


def write_run(attempt, run_id, started_at, record, prompt):
    """run.json, the task's status, its prompt and the rollout, in the dashboard's run layout."""
    task_id = run_id + importer.TASK_ID_SUFFIX
    task_dir = runs_path(run_id, "tasks", task_id)
    run_info = {"run_id": run_id, "mode": importer.RUN_MODE, "pid": None, "started": started_at,
                "finished": started_at + float(record["seconds"] or 0), "solver": attempt.model,
                "harness": record["harness"], "source": attempt.source}
    importer.write_json(runs_path(run_id, importer.RUN_INFO_FILE), run_info)
    importer.write_json(os.path.join(task_dir, importer.TASK_STATUS_FILE),
                        importer.task_status(run_id, task_id, attempt.title, started_at, is_live=False))
    prompt_text, prompt_source = prompt
    if prompt_text:
        importer.write_text(os.path.join(task_dir, "bundle", importer.PROMPT_FILE), prompt_text)
    importer.write_json(os.path.join(task_dir, "bundle", importer.META_FILE),
                        {"title": attempt.title, "prompt_source": prompt_source})
    rollout_name = f"{importer.short_model_name(attempt.model)}_0.json"
    importer.write_json(os.path.join(task_dir, "rollouts", rollout_name), record)


# ---- curation.json -----------------------------------------------------------------------------------------
def record_in_curation(curation, attempt, run_id, rollout_name):
    """Void note for a void attempt; "run" on the external entry the imported run now stands for."""
    if attempt.outcome == OUTCOME_VOID:
        curation.setdefault("notes", {})[f"{run_id}/{rollout_name}"] = VOID_NOTE_PREFIX + attempt.note
    if attempt.external_model:
        external_entry(curation, attempt.title, attempt.external_model, run_id)[EXTERNAL_RUN_KEY] = run_id


def external_entry(curation, title, model, run_id):
    """The curation.json external entry for this title and model not yet tied to another run."""
    for entry in curation.get("external", {}).get(title, []):
        if entry.get("model") == model and entry.get(EXTERNAL_RUN_KEY) in (None, run_id):
            return entry
    raise SystemExit(f"no curation.json external entry for {model} on {title!r}")


if __name__ == "__main__":
    sys.exit(main())
