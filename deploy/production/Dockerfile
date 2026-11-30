# syntax=docker/dockerfile:1
#
# FloorMesh as it runs in production: the server and the web client in one image.
# Build it from the repository root:
#
#   docker build -f deploy/production/Dockerfile -t floormesh .
#
# PostgreSQL, the S3 storage and an MQTT broker are services of their own. The image
# runs as an unprivileged user, holds no toolchain, applies the database migrations
# when it starts and serves the web client from the same origin as the API.

ARG PYTHON_VERSION=3.13
ARG NODE_VERSION=24
ARG UV_VERSION=0.12

# --- the web client ----------------------------------------------------------------
FROM node:${NODE_VERSION}-trixie-slim AS web
WORKDIR /src/frontend
COPY frontend/package.json frontend/package-lock.json ./
# The workspace's packages (the engine, the contracts): npm ci links them.
COPY frontend/packages/engine/package.json packages/engine/
COPY frontend/packages/contracts/package.json packages/contracts/
RUN npm ci --no-audit --no-fund
COPY contracts /src/contracts
COPY frontend ./
RUN npm run build

# --- the server's environment ------------------------------------------------------
FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim-trixie AS server
COPY --from=uv /uv /usr/local/bin/
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_COMPILE_BYTECODE=1
WORKDIR /src/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project
COPY backend/README.md backend/alembic.ini ./
COPY backend/floormesh ./floormesh
RUN uv sync --frozen --no-dev --no-editable

# --- what runs ---------------------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim-trixie
ARG UID=10001
# The texts of the plans render_floor draws for agents: dashes, quotes, accents, Greek and
# Cyrillic, which Pillow's own font lacks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
RUN groupadd --system --gid "${UID}" floormesh \
    && useradd --system --uid "${UID}" --gid "${UID}" \
        --home-dir /var/lib/floormesh --create-home floormesh
COPY --from=server /opt/venv /opt/venv
COPY --from=web /src/frontend/dist /opt/floormesh/web
# The widgets that come with FloorMesh (AGVs, carts, sensors, doors, workbenches...).
COPY examples/widgets /opt/floormesh/widgets
# The guides and the decisions: the help pages show them, and agents read those on maps
# through the MCP server (ADR-0060, ADR-0075).
COPY docs/*.md /opt/floormesh/docs/
COPY docs/adr/ /opt/floormesh/docs/adr/
ENV PATH=/opt/venv/bin:${PATH} \
    PYTHONUNBUFFERED=1 \
    FLOORMESH_ENV=production \
    FLOORMESH_WEB_DIR=/opt/floormesh/web \
    FLOORMESH_WIDGETS_DIR=/opt/floormesh/widgets \
    FLOORMESH_DOCS_DIR=/opt/floormesh/docs \
    FLOORMESH_ASSETS_PATH=/var/lib/floormesh/assets
USER floormesh
WORKDIR /var/lib/floormesh
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=2m --retries=6 \
    CMD ["python3", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=3)"]
CMD ["floormesh", "serve", "--migrate"]
