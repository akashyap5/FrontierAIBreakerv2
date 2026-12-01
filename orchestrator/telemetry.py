"""Persistent lever/task history (SQLAlchemy: SQLite locally, Postgres in cloud) and the fsspec artifact
store (local disk, S3 or GCS — selected purely by STORAGE_URI)."""
import datetime as dt, json, os
import fsspec
from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import Session, declarative_base

Base = declarative_base()

SQLITE_URL_PREFIX = "sqlite:///"            # a SQLite URL is this prefix followed by the database file path
JSON_INDENT = 2                             # artifacts are pretty-printed so people can read them on disk
RUN_ROLLOUTS_GLOB = "tasks/*/rollouts/*.json"
RESUME_ONLY_KEYS = ("transcript", "checkpoint")   # needed only to resume an attempt; about half of a rollout file
RESUME_PRUNED_FLAG = "resume_pruned"        # marks a rollout file whose resume data was removed

# Task.band values counted per lever in lever_stats().
BAND_GOLDEN = "golden"
BAND_TOO_EASY = "too_easy"
BAND_FRONTIER_HARD = "frontier_hard"


def utc_now():
    """Current time in UTC, used as the default creation timestamp of new rows."""
    return dt.datetime.now(dt.timezone.utc)


class Task(Base):
    """One generated task and how it fared through the gates and the solver probe."""
    __tablename__ = "tasks"
    id = Column(String, primary_key=True)
    run_id = Column(String, index=True)
    created = Column(DateTime, default=utc_now)
    mode = Column(String)
    title = Column(String)
    domain = Column(String)
    lever_ids = Column(JSON)
    prompt_version = Column(Integer)
    generator_model = Column(String)
    solver_model = Column(String)
    repairs = Column(Integer, default=0)
    stage1_first_try = Column(Boolean)      # passed stage 1 before any repair
    stage1_pass = Column(Boolean)
    stage2_fair = Column(Boolean)
    pass_rate = Column(Float)               # frontier pass@k (fraction of k rollouts that passed)
    k = Column(Integer)
    band = Column(String)                   # golden | too_easy | easy | frontier_hard | unfair_hard | rejected
    lever_reward = Column(Float)
    failure_modes = Column(JSON)
    status = Column(String)                 # valid | rejected_stage1 | rejected_stage2 | rejected_unfair | error
    cost_usd = Column(Float)
    artifact_uri = Column(String)


class Rollout(Base):
    """One solver attempt at a task."""
    __tablename__ = "rollouts"
    id = Column(Integer, primary_key=True, autoincrement=True)
    task_id = Column(String, index=True)
    idx = Column(Integer)
    model = Column(String)
    passed = Column(Boolean)
    reward = Column(Float)
    turns = Column(Integer)
    failure = Column(Text)


class PromptVersion(Base):
    """One version of the evolved generator prompt."""
    __tablename__ = "prompt_versions"
    version = Column(Integer, primary_key=True)
    created = Column(DateTime, default=utc_now)
    path = Column(String)
    tasks_seen = Column(Integer)
    rationale = Column(Text)


def empty_lever_stats():
    """Zeroed counters for one lever (the value shape returned by Telemetry.lever_stats)."""
    return dict(n=0, reward_sum=0.0, stage1_fail=0, stage2_fail=0, golden=0, too_easy=0, hard=0, stage1_first_try=0)


def add_task_to_lever_stats(lever_stats, task):
    """Count one task's outcome in the stats of the lever it was built from."""
    lever_stats["n"] += 1
    lever_stats["reward_sum"] += task.lever_reward or 0.0
    lever_stats["stage1_fail"] += int(task.stage1_pass is False)
    lever_stats["stage1_first_try"] += int(bool(task.stage1_first_try))
    lever_stats["stage2_fail"] += int(task.stage1_pass is True and task.stage2_fair is False)
    lever_stats["golden"] += int(task.band == BAND_GOLDEN)
    lever_stats["too_easy"] += int(task.band == BAND_TOO_EASY)
    lever_stats["hard"] += int(task.band == BAND_FRONTIER_HARD)


def ensure_sqlite_directory(db_url):
    """Create the folder that will hold a SQLite database file; other databases need nothing."""
    if not db_url.startswith(SQLITE_URL_PREFIX):
        return
    db_file_path = db_url[len(SQLITE_URL_PREFIX):]
    os.makedirs(os.path.dirname(os.path.abspath(db_file_path)), exist_ok=True)


class Telemetry:
    """Task and prompt history in the database at cfg.DB_URL, used to weight levers and evolve the prompt."""

    def __init__(self, cfg, enabled=True):
        self.enabled = enabled
        ensure_sqlite_directory(cfg.DB_URL)
        self.engine = create_engine(cfg.DB_URL)
        Base.metadata.create_all(self.engine)

    def save(self, obj):
        """Insert or update one row (Task, Rollout or PromptVersion)."""
        if not self.enabled:        # generation mode: history tracking is off
            return
        with Session(self.engine) as session:
            session.merge(obj)
            session.commit()

    def lever_stats(self):
        """{lever_id: {n, reward_sum, stage1_fail, stage2_fail, golden, too_easy, hard}} from task history."""
        stats_by_lever = {}
        with Session(self.engine) as session:
            for task in session.scalars(select(Task)):
                for lever_id in task.lever_ids or []:
                    add_task_to_lever_stats(stats_by_lever.setdefault(lever_id, empty_lever_stats()), task)
        return stats_by_lever

    def task_count(self):
        """Number of tasks recorded so far."""
        with Session(self.engine) as session:
            return session.scalar(select(func.count()).select_from(Task)) or 0

    def recent_tasks(self, n):
        """The newest `n` tasks as plain dicts (every column except the creation time)."""
        with Session(self.engine) as session:
            newest_tasks = session.scalars(select(Task).order_by(Task.created.desc()).limit(n)).all()
            return [task_as_dict(task) for task in newest_tasks]

    def last_evolution_at(self):
        """Task count at the time of the last prompt evolution (0 if the prompt never evolved)."""
        with Session(self.engine) as session:
            return session.scalar(select(func.max(PromptVersion.tasks_seen))) or 0


def task_as_dict(task):
    """A Task row as {column: value}, leaving out the creation time."""
    return {column.name: getattr(task, column.name) for column in Task.__table__.columns if column.name != "created"}


class ArtifactStore:
    """Run artifacts (bundles, gate reports, rollouts) under STORAGE_URI/<run_id>, on any fsspec filesystem."""

    def __init__(self, cfg, run_id):
        self.fs, storage_root = fsspec.core.url_to_fs(cfg.STORAGE_URI)
        self.root = f"{storage_root.rstrip('/')}/{run_id}"
        self.uri = f"{cfg.STORAGE_URI.rstrip('/')}/{run_id}"

    def prune_resume_data(self, keep_runs):
        """Resume data (the per-attempt transcript and checkpoint, about half of a rollout file) is kept only
        for the newest `keep_runs` runs; older runs keep everything else (trace, grades, submitted files).
        Returns the number of rollout files slimmed. Run folders sort by their timestamp name."""
        if keep_runs <= 0:
            return 0
        slimmed_count = 0
        for run_folder in self._run_folders_oldest_first()[:-keep_runs]:
            for rollout_path in self.fs.glob(f"{run_folder}/{RUN_ROLLOUTS_GLOB}"):
                slimmed_count += int(self._remove_resume_data(rollout_path))
        return slimmed_count

    def _run_folders_oldest_first(self):
        """Every run folder next to this run's, sorted by name (run folders start with their timestamp)."""
        storage_root = os.path.dirname(self.root)
        return sorted(path for path in self.fs.ls(storage_root, detail=False)
                      if self.fs.isdir(path) and os.path.basename(path)[:1].isdigit())

    def _remove_resume_data(self, rollout_path):
        """Drop the resume-only keys from one rollout file; returns whether the file was rewritten."""
        try:
            with self.fs.open(rollout_path, "rb") as handle:
                rollout = json.loads(handle.read())
        except (OSError, ValueError):
            return False
        if not isinstance(rollout, dict) or not any(key in rollout for key in RESUME_ONLY_KEYS):
            return False
        for key in RESUME_ONLY_KEYS:
            rollout.pop(key, None)
        rollout[RESUME_PRUNED_FLAG] = True
        with self.fs.open(rollout_path, "wb") as handle:
            handle.write(json.dumps(rollout, indent=JSON_INDENT, default=str).encode())
        return True

    def write(self, rel, data):
        """Write `data` (text, bytes, or anything JSON-serialisable) to <run root>/<rel>; returns the full path."""
        path = f"{self.root}/{rel}"
        self.fs.makedirs(os.path.dirname(path), exist_ok=True)
        if not isinstance(data, (str, bytes)):
            data = json.dumps(data, indent=JSON_INDENT, default=str)
        with self.fs.open(path, "wb") as handle:
            handle.write(data.encode() if isinstance(data, str) else data)
        return path

    def write_bundle(self, rel, bundle):
        """Write every file of a task bundle under <run root>/<rel>/."""
        for file_name, content in bundle.files.items():
            self.write(f"{rel}/{file_name}", content)
