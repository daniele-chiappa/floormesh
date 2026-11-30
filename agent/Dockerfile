# The agent of FloorMesh's map editor (ADR-0071): Claude Code, through the Claude Agent
# SDK, with FloorMesh's MCP server as its only tool. Build it yourself and run it with
# your own credentials: FloorMesh publishes no image of it, since Claude Code is
# Anthropic's, under its terms (docs/agent.md).
#
#   docker build -t floormesh-agent agent/

ARG PYTHON_VERSION=3.13
ARG UV_VERSION=0.12

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

FROM python:${PYTHON_VERSION}-slim-trixie AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never UV_COMPILE_BYTECODE=1
WORKDIR /app
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY floormesh_agent ./floormesh_agent
# Without the cache: uv would install the package it built last time, whose version is the same.
RUN uv sync --frozen --no-dev --no-editable --no-cache

FROM python:${PYTHON_VERSION}-slim-trixie
ARG UID=10001
# Its home holds Claude Code's configuration and the sessions' transcripts: a volume.
RUN useradd --uid "${UID}" --home-dir /var/lib/floormesh-agent --create-home agent
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:${PATH} \
    PYTHONUNBUFFERED=1 \
    HOME=/var/lib/floormesh-agent \
    FLOORMESH_AGENT_HOME=/var/lib/floormesh-agent
USER agent
WORKDIR /var/lib/floormesh-agent
EXPOSE 8100
HEALTHCHECK --interval=10s --timeout=5s --start-period=30s --retries=6 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=4).status != 200)"]
CMD ["python", "-m", "floormesh_agent"]
