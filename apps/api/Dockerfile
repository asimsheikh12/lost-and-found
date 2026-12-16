# Build from the repo root: docker build -f apps/api/Dockerfile .
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
WORKDIR /repo
COPY pyproject.toml uv.lock ./
COPY packages/py-core packages/py-core
COPY apps/api apps/api
COPY apps/worker/pyproject.toml apps/worker/pyproject.toml
RUN uv sync --frozen --package api --no-dev
WORKDIR /repo/apps/api
EXPOSE 8000
CMD ["uv", "run", "--no-sync", "fastapi", "run", "app/main.py", "--port", "8000"]
