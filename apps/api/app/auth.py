"""Sessions (CAPSTONE_ARCHITECTURE.md section 14).

A session is a random id in an HTTP-only cookie. Redis holds it under its sha256, so a copy of
Redis gives nobody a usable cookie, and deleting the key ends the session at once.
"""

import hashlib
import secrets
import uuid
from datetime import timedelta
from functools import cache
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException
from pwdlib import PasswordHash
from redis.asyncio import Redis
from sqlalchemy import ColumnElement, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import get_redis, get_session
from core.db.models import ServiceCounter, StaffAccount

SESSION_COOKIE = "session"
_hasher = PasswordHash.recommended()


def _key(session_id: str) -> str:
    return f"session:{hashlib.sha256(session_id.encode()).hexdigest()}"


@cache
def _dummy_hash() -> str:
    return _hasher.hash(secrets.token_urlsafe(12))


async def check_staff_password(
    session: AsyncSession, username: str, password: str
) -> StaffAccount | None:
    staff = await session.scalar(select(StaffAccount).where(StaffAccount.username == username))
    # Hash even for an unknown username, so response time doesn't reveal which usernames exist.
    valid = _hasher.verify(password, staff.password_hash if staff else _dummy_hash())
    return staff if valid and staff and staff.is_active else None


async def start_session(redis: Redis, staff: StaffAccount, lifetime: timedelta) -> str:
    session_id = secrets.token_urlsafe(32)
    await redis.set(_key(session_id), f"staff:{staff.id}", ex=lifetime)
    return session_id


async def end_session(redis: Redis, session_id: str) -> None:
    await redis.delete(_key(session_id))


async def current_staff(
    redis: Annotated[Redis, Depends(get_redis)],
    session: Annotated[AsyncSession, Depends(get_session)],
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> StaffAccount:
    """The signed-in staff member, or 401. Re-checks is_active on every request."""
    value = await redis.get(_key(session_id)) if session_id else None
    kind, _, account_id = (value or b"").decode().partition(":")
    staff = await session.get(StaffAccount, uuid.UUID(account_id)) if kind == "staff" else None
    if staff is None or not staff.is_active:
        raise HTTPException(401, "Sign in to continue.")
    return staff


CurrentStaff = Annotated[StaffAccount, Depends(current_staff)]


def on_my_counters(counter_column, staff: StaffAccount) -> ColumnElement[bool]:
    """Scopes a query to the staff member's counter, or every counter of a supervisor's operator."""
    if staff.service_counter_id is not None:
        return counter_column == staff.service_counter_id
    return counter_column.in_(
        select(ServiceCounter.id).where(
            ServiceCounter.transit_operator_id == staff.transit_operator_id
        )
    )
