import uuid
from collections.abc import AsyncIterable, AsyncIterator
from typing import Annotated, Any

import anyio
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.sse import EventSourceResponse
from redis.asyncio import Redis

from app.assistant import DeviceCookie, OwnConversation, start_conversation
from app.auth import OptionalPassenger
from app.deps import Session, get_assistant, get_redis, get_sessions
from app.limits import visitor
from app.schemas.assistant import ChatEvent, Conversation, ConversationStarted, PassengerMessage
from core.lostfound.assistant import AssistantGraph, Sessions, read_chat, reply

router = APIRouter(prefix="/assistant", tags=["assistant"])

RedisDep = Annotated[Redis, Depends(get_redis)]
Assistant = Annotated[AssistantGraph, Depends(get_assistant)]
NOT_YOURS: dict[int | str, dict[str, Any]] = {
    404: {"description": "Not your chat, or it never existed"}
}


@router.post(
    "/conversations",
    status_code=201,
    response_model=ConversationStarted,
    responses={429: {"description": "Over a daily limit. The form still works"}},
)
async def start(
    request: Request,
    response: Response,
    account: OptionalPassenger,
    session: Session,
    redis: RedisDep,
    device_id: DeviceCookie = None,
):
    """Starts a chat with the report assistant. No sign-in needed."""
    chat = await start_conversation(session, redis, response, account, device_id, visitor(request))
    return ConversationStarted(id=chat.id)


@router.get(
    "/conversations/{conversation_id}", response_model=Conversation, responses={**NOT_YOURS}
)
async def read(chat: OwnConversation, assistant: Assistant):
    """The chat and its draft so far, for a passenger who comes back to the page."""
    return await read_chat(assistant, chat.id)


async def _one_at_a_time(conversation_id: uuid.UUID, redis: RedisDep) -> AsyncIterator[None]:
    """Held until the reply has been sent: two replies at once would overwrite each other's
    draft. It expires by itself if the API stops in the middle."""
    key = f"assistant_replying:{conversation_id}"
    if not await redis.set(key, 1, nx=True, ex=90):
        raise HTTPException(409, "Wait for the reply to your last message.")
    try:
        yield
    finally:
        with anyio.CancelScope(shield=True):  # also when the passenger closed the page
            await redis.delete(key)


def _uncompressed(response: Response) -> None:
    """Next.js would hold the whole reply back to compress it. A dependency, because a streaming
    route's own code starts after the headers are sent."""
    response.headers["Cache-Control"] = "no-transform"


@router.post(
    "/conversations/{conversation_id}/messages",
    response_class=EventSourceResponse,
    responses={**NOT_YOURS, 409: {"description": "Still replying to the last message"}},
    dependencies=[Depends(_one_at_a_time), Depends(_uncompressed)],
)
async def send_message(
    body: PassengerMessage,
    chat: OwnConversation,
    assistant: Assistant,
    sessions: Annotated[Sessions, Depends(get_sessions)],
) -> AsyncIterable[ChatEvent]:
    """Answers a message as server-sent events, while the reply is being written."""
    async for event in reply(assistant, chat.id, body.text, sessions):
        yield ChatEvent(**event)
