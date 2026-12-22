# AI monorepo boilerplate

A starter for AI apps with a Next.js frontend, a FastAPI backend, and an arq worker, with LangChain and LangGraph for model calls. It's the base for the lost and found service in [docs/CAPSTONE_ARCHITECTURE.md](docs/CAPSTONE_ARCHITECTURE.md). JavaScript packages are managed with pnpm workspaces, Python packages with uv workspaces, and Turborepo runs tasks across both.

## Layout

The lost and found design (data model, flows, API, pages and build order) is in [docs/CAPSTONE_ARCHITECTURE.md](docs/CAPSTONE_ARCHITECTURE.md), and what each person sees is in [docs/USER_JOURNEYS.md](docs/USER_JOURNEYS.md).

```
apps/
  web/          Next.js 16 (App Router, Tailwind v4), a placeholder home page for now
  api/          FastAPI: /health for now
                Alembic migrations live here too (alembic.ini, migrations/)
  worker/       arq worker for slow jobs, with one placeholder job for now
packages/
  py-core/      shared Python used by api and worker
    src/core/
      config.py       settings from env (pydantic-settings)
      llm.py          chat model and embeddings, built from "provider:model" strings
      prompts/        prompt files (.md), loaded by name
      tracing.py      Langfuse traces, on when the keys are set
      db/             SQLAlchemy models, async engine and sessions
  api-client/   TS client generated from the FastAPI OpenAPI schema
  tsconfig/     shared TypeScript configs
```

The API and worker both import `core`, so the model setup, prompts and database code exist once.

## Requirements

Node 22+, pnpm 10+, uv, and Docker for Postgres and Redis. uv downloads Python 3.12 on first sync if you don't have it.

## Getting started

```bash
make setup      # pnpm install, uv sync, copies .env.example into each app
# put your keys in apps/api/.env and apps/worker/.env
make services   # Postgres with pgvector, and Redis
make migrate    # apply the migrations
make dev        # web on :3000, api on :8000, worker
```

Open http://localhost:3000. API docs are at http://localhost:8000/docs.

## Configuration

Everything is set through environment variables; `.env.example` has the ones you set yourself, and `packages/py-core/src/core/config.py` has them all with their defaults.

| Variable | Default | Notes |
|---|---|---|
| `CHAT_MODEL` | `groq:openai/gpt-oss-120b` | Any `init_chat_model` string. Needs `GROQ_API_KEY` for Groq |
| `EMBEDDING_MODEL` | `fastembed:BAAI/bge-small-en-v1.5` | Runs locally on CPU with no key, since Groq has no embeddings API. Other `init_embeddings` strings also work |
| `DATABASE_URL` | local Postgres | One Postgres for app tables, vectors (pgvector) and the optional checkpointer. Keep the `postgresql+psycopg://` prefix |
| `REDIS_URL` | local Redis | Job queue between api and worker |
| `CHECKPOINTER` | `memory` | For the report assistant's conversations, once it exists. Set to `postgres` to keep them across restarts |
| `LANGFUSE_*` | off | Set the public and secret keys, for the API and the worker, to trace model calls in Langfuse. The assistant and report extraction are traced in full, with email addresses and long numbers masked. Steps that see photos or hidden details send timings and token counts only: wrap a new one in `private_step()` from `core/tracing.py`. `LANGFUSE_BASE_URL` points at a self-hosted or EU/US instance, and `LANGFUSE_ENVIRONMENT` keeps dev and prod traces apart |

Switching providers means changing `CHAT_MODEL` and installing that provider's package (`uv add --package py-core langchain-google-genai`, for example).

The first embedding call downloads the FastEmbed model (about 70 MB) into the temp directory. Vector columns have a fixed size (`EMBEDDING_DIM = 384` in `core/db/models.py`). To switch to a model with a different size, change `EMBEDDING_DIM`, add a migration, and re-embed the stored rows.

## Common tasks

| Command | What it does |
|---|---|
| `pnpm dev` | runs every app in watch mode |
| `pnpm test` | pytest for the API (needs Postgres from `make services`, no keys) |
| `pnpm lint` / `pnpm typecheck` | ESLint, tsc, ruff |
| `pnpm build` | production build of the web app |
| `pnpm db:migrate` / `make migrate` | applies Alembic migrations to `DATABASE_URL` |
| `pnpm db:revision "add users"` | autogenerates a migration from changes in `core/db/models.py` |
| `pnpm gen:client` | exports the API's OpenAPI schema and regenerates `packages/api-client/src/schema.d.ts` |
| `docker compose up --build` | runs the whole stack in containers; a one-off `migrate` service applies migrations before the api and worker start. Open https://localhost: Caddy serves it with a certificate from its own local authority, so the browser warns until you trust it. On a server, point the domain's DNS at it, open ports 80 and 443, and set `SITE_ADDRESS` to the domain; Caddy gets a real certificate by itself |

Run `pnpm gen:client` whenever you change a Pydantic schema in `apps/api/app/schemas`. CI fails if the generated client is out of date.

## Extending it

Model calls, prompts and graphs go in `packages/py-core/src/core/`. AGENTS.md has the rules for where each kind of code goes.

To add an endpoint, put the router in `apps/api/app/api/v1/`, its request and response models in `app/schemas/`, include it in `app/main.py`, and regenerate the client.

To add a table, write a model in `packages/py-core/src/core/db/models.py`, run `pnpm db:revision "add users"`, read the generated file in `apps/api/migrations/versions/`, then `pnpm db:migrate`. In a route, get a session with `session: Annotated[AsyncSession, Depends(get_session)]` from `app.deps`; it commits when the handler returns and rolls back if it raises. Alembic only manages tables defined in the models, so it leaves LangGraph's checkpoint tables alone.

To add a background job, write an async function in `apps/worker/worker/main.py`, add it to `WorkerSettings.functions` (in place of the placeholder `ping` job), and enqueue it from the API with `queue.enqueue_job("name", ...)`.

## Using this as a template

Copy the folder, delete `.git`, and run `git init`. Rename the root `name` in `package.json` and `pyproject.toml`. Everything else works under any project name.
