# Build from the repo root: docker build -f apps/worker/Dockerfile .
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /repo
COPY pyproject.toml uv.lock ./
COPY packages/py-core packages/py-core
COPY apps/worker apps/worker
COPY apps/api/pyproject.toml apps/api/pyproject.toml
RUN uv sync --frozen --package worker --no-dev
WORKDIR /repo/apps/worker
CMD ["uv", "run", "--no-sync", "arq", "worker.main.WorkerSettings"]
