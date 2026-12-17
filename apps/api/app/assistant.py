"""Who a report assistant chat belongs to, and how many may start (CAPSTONE_ARCHITECTURE.md
sections 9 and 14).

A chat belongs to the signed-in account or, for anyone else, to the browser: a random id in an
HTTP-only cookie. The table holds that id's sha256, so a copy of it opens nobody's chat.
"""

import secrets
import uuid
from datetime import datetime
from hashlib import sha256
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Response
from redis.asyncio import Redis
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import OptionalPassenger
from app.deps import Session
from core.config import get_settings
from core.db.models import AssistantConversation, PublicAccount
from core.lostfound.hours import IST

DEVICE_COOKIE = "device_id"
DeviceCookie = Annotated[str | None, Cookie(alias=DEVICE_COOKIE)]


def _hash(device_id: str) -> str:
    return sha256(device_id.encode()).hexdigest()


async def _over(redis: Redis, who: str, limit: int) -> bool:
    """Counts one more chat today for `who`. Counting before comparing means chats started at the
    same moment can't all slip under the limit."""
    key = f"assistant_chats:{datetime.now(IST).date()}:{who}"
    async with redis.pipeline(transaction=True) as pipe:
        count, _ = await pipe.incr(key).expire(key, 86400, nx=True).execute()
    return count > limit


async def start_conversation(
    session: AsyncSession,
    redis: Redis,
    response: Response,
    account: PublicAccount | None,
    device_id: str | None,
) -> AssistantConversation:
    """A new chat, or 429 past a daily limit. Gives a browser its device cookie the first time.

    shortcut: no per-IP limit, for the reason in auth.issue_login_code. Someone clearing cookies
    can use up the day's anonymous chats, and then anonymous visitors get the form.
    """
    settings = get_settings()
    if account is None and not device_id:
        device_id = secrets.token_urlsafe(32)
        response.set_cookie(
            DEVICE_COOKIE,
            device_id,
            max_age=365 * 86400,
            httponly=True,
            secure=True,
            samesite="lax",
        )
    # Never both: a device id on an account's chat would open it after signing out.
    device = None if account else _hash(device_id or "")
    owner = f"account:{account.id}" if account else f"device:{device}"
    if await _over(redis, owner, settings.recovery_assistant_conversations_per_day):
        raise HTTPException(429, "You've used today's chats. You can still fill in the form.")
    if account is None and await _over(
        redis, "anonymous", settings.recovery_anonymous_conversations_per_day_total
    ):
        raise HTTPException(429, "The chat is busy today. You can still fill in the form.")
    chat = AssistantConversation(
        public_account_id=account.id if account else None, anonymous_device_id=device
    )
    session.add(chat)
    await session.flush()
    return chat


async def own_conversation(
    conversation_id: uuid.UUID,
    account: OptionalPassenger,
    session: Session,
    device_id: DeviceCookie = None,
) -> AssistantConversation:
    """The caller's own chat, or the same 404 for someone else's and one that doesn't exist. An
    account's chat needs that account, even in the browser it was started in."""
    mine = AssistantConversation.anonymous_device_id == _hash(device_id or "")
    if account:
        mine = or_(mine, AssistantConversation.public_account_id == account.id)
    chat = await session.scalar(
        select(AssistantConversation).where(AssistantConversation.id == conversation_id, mine)
    )
    if chat is None:
        raise HTTPException(404, "This chat isn't available.")
    return chat


OwnConversation = Annotated[AssistantConversation, Depends(own_conversation)]
