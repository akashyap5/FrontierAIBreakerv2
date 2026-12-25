# Local developer workflow (Docker Desktop Kubernetes). Cloud uses the same targets with ENV=cloud.
ENV      ?= local
TIER     ?= full
CTX      ?= docker-desktop
PY       ?= .venv/bin/python

.PHONY: venv check task-data image ergo-image deploy status smoke poc train generate clean-pods dashboard

venv:
	scripts/setup_venv.sh

# What this machine still lacks, feature by feature. Only looks; starts nothing and shows no key.
check:
	$(PY) -m orchestrator.job_readiness

# Board, starting grader and example task of a breaker-loop config, from R2: make task-data CONFIG=kria_nets
task-data:
	$(PY) scripts/fetch_task_data.py $(CONFIG)

# Build the worker image (TIER=full has KiCad, which every PCB task needs; TIER=core is SPICE only) and pin the overlay to an immutable, content-addressed tag. Cluster nodes cache
# images by tag (imagePullPolicy=IfNotPresent), so a mutable tag like ":local" would silently go stale.
image:
	docker build --build-arg TIER=$(TIER) -t ee-worker:build -f docker/Dockerfile.ee-worker docker
	$(PY) scripts/pin_image.py $(ENV)

# Ergo's image for re-author jobs: the worker image plus the pi coding agent.
ergo-image:
	docker build -t ee-pi:trial breaker_loop/rounds/pi_trial/image

deploy:
	kubectl --context $(CTX) apply -k deploy/overlays/$(ENV)
	kubectl --context $(CTX) -n ee-rlvr rollout status deploy/ee-worker-pool --timeout=180s

status:
	kubectl --context $(CTX) -n ee-rlvr get pods -L pool,run

smoke:
	$(PY) -m orchestrator.main --env configs/$(ENV).env --smoke

poc:
	$(PY) -m orchestrator.main --mode training --env configs/local.env

train:
	$(PY) -m orchestrator.main --mode training --env configs/$(ENV).env

generate:
	$(PY) -m orchestrator.main --mode generation --env configs/$(ENV).env

dashboard:
	$(PY) -m orchestrator.dashboard --env configs/$(ENV).env

clean-pods:
	$(PY) -m orchestrator.main --env configs/$(ENV).env --cleanup
