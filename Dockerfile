# syntax=docker/dockerfile:1.7
# Service image for the Business-Aware Security Testing Agent (REST API, one worker).
#
# Two stages: the builder resolves the locked runtime dependencies with a PINNED uv, and the
# final stage only copies the finished virtualenv, so no compiler, uv or cache ships. Runs as
# non-root. Built by the developer with Docker; CI does not build it yet, and pushing or
# deploying it is deferred.
#
# Build:  docker build -t bast-agent:dev .
# Run:    docker compose up --build        (see compose.yaml)

ARG PYTHON_VERSION=3.12
ARG UV_VERSION=0.13.10

FROM python:${PYTHON_VERSION}-slim AS builder
ARG UV_VERSION
COPY --from=ghcr.io/astral-sh/uv:${UV_VERSION} /uv /uvx /bin/
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_NO_DEV=1 \
    UV_PYTHON_DOWNLOADS=0
WORKDIR /app

# Layer 1: third-party dependencies only (cached until uv.lock or pyproject.toml change).
RUN --mount=type=cache,target=/root/.cache/uv \
    --mount=type=bind,source=uv.lock,target=uv.lock \
    --mount=type=bind,source=pyproject.toml,target=pyproject.toml \
    uv sync --frozen --no-install-project --no-editable

# Layer 2: the project itself. --locked fails the build when uv.lock is out of date.
COPY pyproject.toml uv.lock README.md ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-editable

FROM python:${PYTHON_VERSION}-slim AS runtime
RUN groupadd --system --gid 10001 app \
    && useradd --system --uid 10001 --gid app --home-dir /home/app --create-home app \
    && mkdir -p /data/runs \
    && chown app:app /data/runs
COPY --from=builder --chown=app:app /app/.venv /app/.venv
ENV PATH="/app/.venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    BAST_RUNS_ROOT=/data/runs
USER app
WORKDIR /home/app
VOLUME ["/data/runs"]
EXPOSE 8000

# python:slim has no curl; the stdlib is enough for GET /healthz.
HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD ["python", "-c", "import sys, urllib.request; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]

# --factory: create_app() builds a fresh app per process; --workers 1: runs are tracked in
# one process and artifacts live in the runs volume, so scale by running more containers.
CMD ["uvicorn", "bast_agent.entrypoints.api.app:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
