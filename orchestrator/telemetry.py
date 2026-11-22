"""Persistent lever/task history (SQLAlchemy: SQLite locally, Postgres in cloud) and the fsspec artifact
store (local disk, S3 or GCS — selected purely by STORAGE_URI)."""
import datetime as dt, json, os
import fsspec
from sqlalchemy import JSON, Boolean, Column, DateTime, Float, Integer, String, Text, create_engine, func, select
from sqlalchemy.orm import Session, declarative_base

Base = declarative_base()


def _now():
    return dt.datetime.now(dt.timezone.utc)


class Task(Base):
    __tablename__ = "tasks"
    id = Column(String, primary_key=True)
    run_id = Column(String, index=True)
    created = Column(DateTime, default=_now)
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
    __tablename__ = "prompt_versions"
    version = Column(Integer, primary_key=True)
    created = Column(DateTime, default=_now)
    path = Column(String)
    tasks_seen = Column(Integer)
    rationale = Column(Text)


class Telemetry:
    def __init__(self, cfg, enabled=True):
        self.enabled = enabled
        if cfg.DB_URL.startswith("sqlite:///"):
            os.makedirs(os.path.dirname(os.path.abspath(cfg.DB_URL[len("sqlite:///"):])), exist_ok=True)
        self.engine = create_engine(cfg.DB_URL)
        Base.metadata.create_all(self.engine)

    def save(self, obj):
        if not self.enabled:        # generation mode: history tracking is off
            return
        with Session(self.engine) as s:
            s.merge(obj)
            s.commit()

    def lever_stats(self):
        """{lever_id: {n, reward_sum, stage1_fail, stage2_fail, golden, too_easy, hard}} from task history."""
        stats = {}
        with Session(self.engine) as s:
            for t in s.scalars(select(Task)):
                for lv in t.lever_ids or []:
                    d = stats.setdefault(lv, dict(n=0, reward_sum=0.0, stage1_fail=0, stage2_fail=0, golden=0,
                                                  too_easy=0, hard=0, stage1_first_try=0))
                    d["n"] += 1
                    d["reward_sum"] += t.lever_reward or 0.0
                    d["stage1_fail"] += int(t.stage1_pass is False)
                    d["stage1_first_try"] += int(bool(t.stage1_first_try))
                    d["stage2_fail"] += int(t.stage1_pass is True and t.stage2_fair is False)
                    d["golden"] += int(t.band == "golden")
                    d["too_easy"] += int(t.band == "too_easy")
                    d["hard"] += int(t.band == "frontier_hard")
        return stats

    def task_count(self):
        with Session(self.engine) as s:
            return s.scalar(select(func.count()).select_from(Task)) or 0

    def recent_tasks(self, n):
        with Session(self.engine) as s:
            rows = s.scalars(select(Task).order_by(Task.created.desc()).limit(n)).all()
            return [{c.name: getattr(r, c.name) for c in Task.__table__.columns if c.name != "created"} for r in rows]

    def last_evolution_at(self):
        with Session(self.engine) as s:
            return s.scalar(select(func.max(PromptVersion.tasks_seen))) or 0


class ArtifactStore:
    def __init__(self, cfg, run_id):
        self.fs, root = fsspec.core.url_to_fs(cfg.STORAGE_URI)
        self.root = f"{root.rstrip('/')}/{run_id}"
        self.uri = f"{cfg.STORAGE_URI.rstrip('/')}/{run_id}"

    def prune_resume_data(self, keep_runs):
        """Resume data (the per-attempt transcript and checkpoint, about half of a rollout file) is kept only
        for the newest `keep_runs` runs; older runs keep everything else (trace, grades, submitted files).
        Returns the number of rollout files slimmed. Run folders sort by their timestamp name."""
        base = os.path.dirname(self.root)
        runs = sorted(d for d in self.fs.ls(base, detail=False) if self.fs.isdir(d) and os.path.basename(d)[:1].isdigit())
        n = 0
        for run in runs[:-keep_runs] if keep_runs > 0 else []:
            for f in self.fs.glob(f"{run}/tasks/*/rollouts/*.json"):
                try:
                    with self.fs.open(f, "rb") as h:
                        r = json.loads(h.read())
                except (OSError, ValueError):
                    continue
                if isinstance(r, dict) and ("transcript" in r or "checkpoint" in r):
                    r.pop("transcript", None), r.pop("checkpoint", None)
                    r["resume_pruned"] = True
                    with self.fs.open(f, "wb") as h:
                        h.write(json.dumps(r, indent=2, default=str).encode())
                    n += 1
        return n

    def write(self, rel, data):
        path = f"{self.root}/{rel}"
        self.fs.makedirs(os.path.dirname(path), exist_ok=True)
        if not isinstance(data, (str, bytes)):
            data = json.dumps(data, indent=2, default=str)
        with self.fs.open(path, "wb") as f:
            f.write(data.encode() if isinstance(data, str) else data)
        return path

    def write_bundle(self, rel, bundle):
        for k, v in bundle.files.items():
            self.write(f"{rel}/{k}", v)
