"""Langfuse tracing. A no-op until LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set."""

from functools import lru_cache

from langchain_core.callbacks import BaseCallbackHandler

from core.config import get_settings


@lru_cache
def get_tracing_callbacks() -> list[BaseCallbackHandler]:
    s = get_settings()
    if not (s.langfuse_public_key and s.langfuse_secret_key):
        return []

    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler

    # Registers the client that CallbackHandler and get_client() look up by public key.
    Langfuse(
        public_key=s.langfuse_public_key,
        secret_key=s.langfuse_secret_key.get_secret_value(),
        base_url=s.langfuse_base_url,
        environment=s.langfuse_environment,
    )
    return [CallbackHandler(public_key=s.langfuse_public_key)]


def trace_metadata(session_id: str, user_id: str | None = None) -> dict[str, str]:
    """Run metadata that groups a chat thread (and optionally a user) in Langfuse."""
    meta = {"langfuse_session_id": session_id}
    if user_id:
        meta["langfuse_user_id"] = user_id
    return meta


def shutdown_tracing() -> None:
    """Send buffered traces and stop the client's background threads. Call on exit."""
    if get_tracing_callbacks():
        from langfuse import get_client

        get_client(public_key=get_settings().langfuse_public_key).shutdown()
