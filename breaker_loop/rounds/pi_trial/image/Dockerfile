# KiCad worker image plus the pi coding agent (MIT, github.com/badlogic/pi-mono), for Ergo authoring on Bedrock.
FROM node:22-slim AS node
FROM ee-worker:local-adb46
USER root
COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules /usr/local/lib/node_modules
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
 && npm install -g @mariozechner/pi-coding-agent@0.73.1 \
 && pi --version
USER sandbox
ENTRYPOINT []
