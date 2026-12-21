# Rules for coding agents

Read README.md first for the layout and commands.

## Where code goes

- Model calls, prompts, tools, graphs and RAG code go in `packages/py-core/src/core/`. Never call a model from an API route or a React component.
- API routes in `apps/api/app/api/v1/` stay thin: validate input, call a graph or service, return a schema from `app/schemas/`.
- Slow work (embedding, file parsing, anything over a few seconds) goes in `apps/worker`, queued from the API.
- Database tables are SQLAlchemy models in `core/db/models.py`. Every schema change gets an Alembic migration (`pnpm db:revision "..."`); never create or alter tables at runtime.
- Prompts are `.md` files in `core/prompts/`, loaded with `load_prompt(name)`. Don't inline long prompts in Python.
- The frontend talks to the backend only through `@repo/api-client`. Don't hand-write fetch calls or response types.

## Config and secrets

- All config comes from env vars through `core.config.Settings`. Add new settings there. Add one to `.env.example` only if people have to set it themselves.
- API keys never go in `apps/web` or any `NEXT_PUBLIC_*` variable.
- Build models with `core.llm.get_chat_model()` / `get_embeddings()`, not by importing a provider class directly.

## Before you finish

- Changed an API schema: run `pnpm gen:client` and commit the regenerated files.
- Run `pnpm lint`, `pnpm typecheck` and `pnpm test`. All must pass.
- New endpoints and graph changes get a test in `apps/api/tests/`. Use the fake-model `client` fixture so tests need no API keys.
- Python: ruff formatting, type hints on public functions, async I/O in request paths.
- TypeScript: strict mode, no `any`.
