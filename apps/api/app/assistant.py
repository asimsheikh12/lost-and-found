"""Who a report assistant chat belongs to (CAPSTONE_ARCHITECTURE.md sections 9 and 14).

A chat belongs to the signed-in account or, for anyone else, to the browser: a random id in an
HTTP-only cookie. The table holds that id's sha256, so a copy of it opens nobody's chat.
"""

import secrets
import uuid
from hashlib import sha256
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Response
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import OptionalPassenger
from app.deps import Session
from core.db.models import AssistantConversation, PublicAccount

DEVICE_COOKIE = "device_id"
DeviceCookie = Annotated[str | None, Cookie(alias=DEVICE_COOKIE)]


def _hash(device_id: str) -> str:
    return sha256(device_id.encode()).hexdigest()


async def start_conversation(
    session: AsyncSession,
    response: Response,
    account: PublicAccount | None,
    device_id: str | None,
) -> AssistantConversation:
    """A new chat. Gives a browser its device cookie the first time."""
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
