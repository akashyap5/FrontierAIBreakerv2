# Local developer workflow (Docker Desktop Kubernetes). Cloud uses the same targets with ENV=cloud.
ENV      ?= local
TIER     ?= core
CTX      ?= docker-desktop
PY       ?= .venv/bin/python

.PHONY: venv image deploy status smoke poc train generate clean-pods dashboard

venv:
	python3 -m venv .venv && .venv/bin/pip -q install -r requirements.txt

# Build the worker image and pin the overlay to an immutable, content-addressed tag. Cluster nodes cache
# images by tag (imagePullPolicy=IfNotPresent), so a mutable tag like ":local" would silently go stale.
image:
	docker build --build-arg TIER=$(TIER) -t ee-worker:build -f docker/Dockerfile.ee-worker docker
	$(PY) scripts/pin_image.py $(ENV)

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
