# syntax=docker/dockerfile:1.20
# One image recipe for every Vane service. The build context is the repository
# root and SERVICE names the workspace package to install:
#
#   docker build -f infra/docker/Dockerfile --build-arg SERVICE=vane-replayer \
#       --target replayer .
#
# Targets: replayer (vane-replayer), contract-consumer (vane-consumer),
# pipeline-runner (vane-runner) and analytics-agent (vane-agent). Only
# pipeline-runner copies warehouse/, so the others build without it.

ARG PYTHON_IMAGE=python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.9@sha256:d3b601f0c7b118bc1753febf7c41cc80981df678445e0254284eecf84db79a7d

FROM ${UV_IMAGE} AS uv

FROM ${PYTHON_IMAGE} AS builder
ARG SERVICE
ENV UV_PYTHON_DOWNLOADS=never \
    UV_PYTHON_PREFERENCE=only-system \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/app/.venv
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /src

# Dependency layer: only the manifests and the lock file, so it is rebuilt when
# dependencies change and not when source does.
COPY pyproject.toml uv.lock .python-version ./
COPY --parents packages/*/pyproject.toml services/*/pyproject.toml ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-install-workspace --package "${SERVICE}"

# Project layer: install the service and the workspace packages it needs.
COPY packages ./packages
COPY services ./services
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package "${SERVICE}"

FROM ${PYTHON_IMAGE} AS runtime
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH=/app/.venv/bin:$PATH \
    HOME=/home/vane
RUN groupadd --gid 10001 vane \
    && useradd --uid 10001 --gid vane --create-home --shell /usr/sbin/nologin vane
COPY --from=builder /app/.venv /app/.venv
WORKDIR /app
USER 10001:10001

FROM runtime AS replayer
CMD ["vane-replayer", "run"]

FROM runtime AS contract-consumer
CMD ["vane-consumer"]

FROM runtime AS pipeline-runner
# DuckDB reads Bronze from the object store through httpfs; fetch the extension
# now so the container needs no internet access at run time.
RUN python -c "import duckdb; duckdb.install_extension('httpfs')"
COPY --chown=10001:10001 warehouse /app/warehouse
ENV VANE_DBT_PROJECT_DIR=/app/warehouse
CMD ["vane-runner", "run"]

FROM runtime AS analytics-agent
# The labelled examples the question classifiers are trained from.
COPY --chown=10001:10001 services/analytics-agent/training /app/training
ENV VANE_AGENT_TRAINING_DIR=/app/training \
    VANE_AGENT_HOST=0.0.0.0 \
    VANE_AGENT_PORT=8080
CMD ["vane-agent", "serve"]
