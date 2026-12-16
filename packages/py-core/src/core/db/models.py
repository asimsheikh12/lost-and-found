"""ORM models. After changing one, generate a migration: `pnpm db:revision "what changed"`."""

# Must match the output size of EMBEDDING_MODEL (BAAI/bge-small-en-v1.5 gives 384).
# Changing the embedding model means a migration that changes every vector column and re-embeds.
EMBEDDING_DIM = 384
