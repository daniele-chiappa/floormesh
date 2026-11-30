# syntax=docker/dockerfile:1
#
# Development workspace image: Python + uv + Node.js + git + pre-commit.
#
# Used by deploy/docker-compose.yml for the backend and frontend dev servers and
# for one-off tooling (tests, linters, pre-commit), so contributors need nothing
# but Docker on the host. Dependencies live in named volumes, never in the
# bind-mounted source tree.

ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=24
ARG UV_VERSION=0.12

FROM node:${NODE_VERSION}-trixie-slim AS node
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim-trixie

# Match the host user so files written into the bind mount keep sane ownership.
ARG UID=1000
ARG GID=1000
ARG PRE_COMMIT_VERSION=4.6.2

# fonts-dejavu-core: the texts of render_floor's images, as in production. curl: the queue
# of performance tests (scripts/perf-slot.sh).
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

COPY --from=node /usr/local/bin/node /usr/local/bin/node
COPY --from=node /usr/local/lib/node_modules/npm /usr/local/lib/node_modules/npm
RUN ln -s ../lib/node_modules/npm/bin/npm-cli.js /usr/local/bin/npm \
    && ln -s ../lib/node_modules/npm/bin/npx-cli.js /usr/local/bin/npx
COPY --from=uv /uv /uvx /usr/local/bin/

RUN groupadd --gid "${GID}" dev \
    && useradd --uid "${UID}" --gid "${GID}" --create-home --shell /bin/bash dev \
    && mkdir -p /opt/venv /opt/agent-venv /workspace/frontend/node_modules \
        /home/dev/.cache/uv /home/dev/.cache/pre-commit /home/dev/.npm \
    && chown -R dev:dev /opt/venv /opt/agent-venv /workspace /home/dev

ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    PATH=/opt/venv/bin:/home/dev/.local/bin:${PATH}

USER dev
RUN uv tool install "pre-commit==${PRE_COMMIT_VERSION}" \
    && git config --global --add safe.directory /workspace

COPY --chmod=755 entrypoint.sh /usr/local/bin/floormesh-dev-entrypoint
WORKDIR /workspace
ENTRYPOINT ["floormesh-dev-entrypoint"]
CMD ["bash"]
