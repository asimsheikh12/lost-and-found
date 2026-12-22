"""Langfuse tracing. A no-op until LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set.

Steps that only see a passenger's own words or public data pass get_tracing_callbacks() and are
traced in full. Steps that see photos or hidden details use private_step(), which never sends text.
"""

import json
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Literal

from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage

from core.config import get_settings

if TYPE_CHECKING:
    from langfuse import Langfuse
    from langfuse.types import MaskOtelSpansParams, MaskOtelSpansResult

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# 10 digits or more: phone, Aadhaar and card numbers. Not dates, or the decimals of a float.
_LONG_NUMBER = re.compile(r"(?<!\d)(?<!\d\.)(?!\d{4}-\d\d-\d\d)\d(?:[ ()-]{0,2}\d){9,}")


def _is_id(key: str) -> bool:
    """Langfuse pairs tool calls with results, and turns with chats, by ids that can look like
    numbers, so those aren't masked."""
    return key == "id" or key.endswith((".id", "_id"))


def _mask(value: Any) -> Any:
    if isinstance(value, str):
        return _LONG_NUMBER.sub("[number]", _EMAIL.sub("[email]", value))
    if isinstance(value, dict):
        return {k: v if _is_id(k) else _mask(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask(v) for v in value]
    if isinstance(value, int) and _LONG_NUMBER.search(str(value)):
        return "[number]"
    return value


def _mask_attribute(text: str) -> str:
    """Attributes are JSON or plain text. JSON is decoded first, so its escapes can't hide a
    number and the result is still JSON."""
    try:
        value = json.loads(text)
    except ValueError:
        return _mask(text)
    masked = _mask(value)
    return text if masked == value else json.dumps(masked, ensure_ascii=False)


def _mask_spans(*, params: "MaskOtelSpansParams") -> "MaskOtelSpansResult":
    """Runs on everything just before it's sent, error messages included."""
    from langfuse.types import MaskOtelSpansResult, OtelSpanPatch

    patches = {}
    for identifier, span in params.spans.items():
        changed = {
            key: masked
            for key, value in span.attributes.items()
            if isinstance(value, str) and not _is_id(key)
            if (masked := _mask_attribute(value)) != value
        }
        if changed:
            patches[identifier] = OtelSpanPatch(set_attributes=changed)
    return MaskOtelSpansResult(span_patches=patches)


@lru_cache
def _client() -> "Langfuse | None":
    s = get_settings()
    if not (s.langfuse_public_key and s.langfuse_secret_key):
        return None

    from langfuse import Langfuse

    return Langfuse(
        public_key=s.langfuse_public_key,
        secret_key=s.langfuse_secret_key.get_secret_value(),
        base_url=s.langfuse_base_url,
        environment=s.langfuse_environment,
        mask_otel_spans=_mask_spans,
    )


@lru_cache
def get_tracing_callbacks() -> list[BaseCallbackHandler]:
    """For a run whose text may be sent to Langfuse. Never for one that sees hidden details."""
    if _client() is None:
        return []

    from langfuse.langchain import CallbackHandler

    # Finds the client made above by its public key.
    return [CallbackHandler(public_key=get_settings().langfuse_public_key)]


@contextmanager
def chat_turn(
    name: str, session_id: str, text: str
) -> Iterator[tuple[list[BaseCallbackHandler], list[str], list[str]]]:
    """One trace for one answer in a chat: `text` in, and what's added to the first list out. An
    error type added to the second list marks it as failed. Run the graph with the callbacks. It
    never becomes the current span, because a streamed reply can start and end in different
    contexts."""
    said: list[str] = []
    errors: list[str] = []
    client = _client()
    if client is None:
        yield [], said, errors
        return

    from langfuse import propagate_attributes
    from langfuse.langchain import CallbackHandler

    with propagate_attributes(session_id=session_id):
        turn = client.start_observation(name=name, as_type="agent", input=text)
    handler = CallbackHandler(
        public_key=get_settings().langfuse_public_key,
        trace_context={"trace_id": turn.trace_id, "parent_span_id": turn.id},
    )
    try:
        yield [handler], said, errors
    except Exception as e:
        errors.append(type(e).__name__)
        raise
    finally:  # also when the passenger closes the page in the middle
        if errors:
            turn.update(level="ERROR", status_message=errors[-1])
        turn.update(output="".join(said)).end()


def trace_metadata(session_id: str, user_id: str | None = None) -> dict[str, str]:
    """Run metadata that groups a chat thread (and optionally a user) in Langfuse."""
    meta = {"langfuse_session_id": session_id}
    if user_id:
        meta["langfuse_user_id"] = user_id
    return meta


@contextmanager
def private_step(
    name: str, as_type: Literal["span", "generation"] = "span", **ids: str
) -> Iterator[Callable[[AIMessage], None]]:
    """A step that sees photos or hidden details. Langfuse gets its name, `ids`, how long it took
    and the type of any error. Inside a model call ("generation"), pass the reply to the function
    this gives you, to add the model name and token counts."""
    client = _client()
    if client is None:
        yield lambda reply: None
        return

    error = None
    with client.start_as_current_observation(
        name=name, as_type=as_type, metadata=ids or None
    ) as span:

        def record(reply: AIMessage) -> None:
            used = reply.usage_metadata
            span.update(
                model=reply.response_metadata.get("model_name"),
                usage_details={
                    "input": used["input_tokens"],
                    "output": used["output_tokens"],
                    "total": used["total_tokens"],
                }
                if used
                else None,
            )

        try:
            yield record
        except BaseException as e:
            # Raised again only after the span closes: it would record the message, and a
            # ValidationError's message quotes the model's answer.
            span.update(level="ERROR", status_message=type(e).__name__)
            error = e
    if error:
        raise error


def shutdown_tracing() -> None:
    """Send buffered traces and stop the client's background threads. Call on exit."""
    if client := _client():
        client.shutdown()
