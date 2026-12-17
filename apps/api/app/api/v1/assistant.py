from typing import Annotated

from fastapi import APIRouter, Depends, Response
from redis.asyncio import Redis

from app.assistant import DeviceCookie, start_conversation
from app.auth import OptionalPassenger
from app.deps import Session, get_redis
from app.schemas.assistant import ConversationStarted

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post(
    "/conversations",
    status_code=201,
    response_model=ConversationStarted,
    responses={429: {"description": "Over a daily limit. The form still works"}},
)
async def start(
    response: Response,
    account: OptionalPassenger,
    session: Session,
    redis: Annotated[Redis, Depends(get_redis)],
    device_id: DeviceCookie = None,
):
    """Starts a chat with the report assistant. No sign-in needed."""
    return ConversationStarted(
        id=(await start_conversation(session, redis, response, account, device_id)).id
    )
