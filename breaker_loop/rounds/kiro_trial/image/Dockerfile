# KiCad worker image plus Kiro CLI, for one Ergo authoring trial in Amazon's own harness.
FROM ee-worker:local-adb46
USER root
RUN apt-get update && apt-get install -y --no-install-recommends curl unzip ca-certificates && rm -rf /var/lib/apt/lists/*
USER sandbox
RUN curl -fsSL https://cli.kiro.dev/install | bash
ENV PATH="/sandbox/.local/bin:${PATH}"
ENTRYPOINT []
