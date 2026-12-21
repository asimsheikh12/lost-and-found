"""Sessions (CAPSTONE_ARCHITECTURE.md section 14).

A session is a random id in an HTTP-only cookie. Redis holds it under its sha256, so a copy of
Redis gives nobody a usable cookie, and deleting the key ends the session at once.
"""

import hashlib
import hmac
import logging
import secrets
import uuid
from datetime import timedelta
from functools import cache
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException
from pwdlib import PasswordHash
from redis.asyncio import Redis
from sqlalchemy import ColumnElement, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import Session, get_redis
from core.config import get_settings
from core.db.models import PublicAccount, StaffAccount
from core.notify.email import send_email

SESSION_COOKIE = "session"
_hasher = PasswordHash.recommended()

log = logging.getLogger(__name__)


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


def _password_mark(staff: StaffAccount) -> str:
    """Changes with the password, so a new password ends the sessions started with the old one."""
    return hashlib.sha256(staff.password_hash.encode()).hexdigest()[:16]


def new_staff_password() -> tuple[str, str]:
    """A random password and its hash."""
    password = secrets.token_urlsafe(12)
    return password, _hasher.hash(password)


async def start_session(
    redis: Redis, account: StaffAccount | PublicAccount, lifetime: timedelta
) -> str:
    session_id = secrets.token_urlsafe(32)
    if isinstance(account, StaffAccount):
        value = f"staff:{account.id}:{_password_mark(account)}"
    else:
        value = f"public:{account.id}"
    await redis.set(_key(session_id), value, ex=lifetime)
    return session_id


async def end_session(redis: Redis, session_id: str) -> None:
    await redis.delete(_key(session_id))


async def _session_account(
    redis: Redis, session_id: str | None
) -> tuple[str, uuid.UUID | None, str]:
    """("staff" or "public", account id, password mark) for a live session, or ("", None, "")."""
    value = await redis.get(_key(session_id)) if session_id else None
    kind, _, rest = (value or b"").decode().partition(":")
    account_id, _, mark = rest.partition(":")
    return kind, uuid.UUID(account_id) if account_id else None, mark


async def current_staff(
    redis: Annotated[Redis, Depends(get_redis)],
    session: Session,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> StaffAccount:
    """The signed-in staff member, or 401. Re-checks is_active and the password on every request."""
    kind, account_id, mark = await _session_account(redis, session_id)
    staff = await session.get(StaffAccount, account_id) if kind == "staff" else None
    if staff is None or not staff.is_active or mark != _password_mark(staff):
        raise HTTPException(401, "Sign in to continue.")
    return staff


async def optional_passenger(
    redis: Annotated[Redis, Depends(get_redis)],
    session: Session,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> PublicAccount | None:
    """The signed-in passenger, or None for anyone else. For public pages."""
    kind, account_id, _ = await _session_account(redis, session_id)
    if kind != "public":
        return None
    return await session.scalar(
        select(PublicAccount).where(
            PublicAccount.id == account_id, PublicAccount.deleted_at.is_(None)
        )
    )


OptionalPassenger = Annotated[PublicAccount | None, Depends(optional_passenger)]


async def current_passenger(account: OptionalPassenger) -> PublicAccount:
    """The signed-in passenger, or 401."""
    if account is None:
        raise HTTPException(401, "Sign in to continue.")
    return account


CurrentStaff = Annotated[StaffAccount, Depends(current_staff)]


async def current_supervisor(staff: CurrentStaff) -> StaffAccount:
    """A signed-in supervisor, or 403 for counter staff."""
    if staff.role != "supervisor":
        raise HTTPException(403, "Only a supervisor can do this.")
    return staff


CurrentSupervisor = Annotated[StaffAccount, Depends(current_supervisor)]
CurrentPassenger = Annotated[PublicAccount, Depends(current_passenger)]


def _code_key(email: str) -> str:
    return f"login_code:{email}"


def _code_hash(email: str, code: str) -> str:
    return hashlib.sha256(f"{email}:{code}".encode()).hexdigest()


async def issue_login_code(redis: Redis, email: str) -> str | None:
    """A new 6-digit code for a lowercased email, replacing any earlier one. None once the email
    has had its codes for this hour."""
    settings = get_settings()
    sent = f"login_codes_sent:{email}"
    async with redis.pipeline(transaction=True) as pipe:
        pipe.incr(sent)
        pipe.expire(sent, 3600, nx=True)
        count, _ = await pipe.execute()
    if count > settings.recovery_login_codes_per_email_hour:
        return None
    code = f"{secrets.randbelow(10**6):06d}"
    key = _code_key(email)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.hset(key, mapping={"hash": _code_hash(email, code), "tries": 0})  # replaces both
        pipe.expire(key, settings.recovery_login_code_ttl_minutes * 60)
        await pipe.execute()
    return code


async def refund_login_code(redis: Redis, email: str) -> None:
    """The email never went out: the code doesn't count towards the hour, and it can't be used."""
    async with redis.pipeline(transaction=True) as pipe:
        pipe.decr(f"login_codes_sent:{email}")
        pipe.delete(_code_key(email))
        await pipe.execute()


async def check_login_code(redis: Redis, email: str, code: str) -> bool:
    """True once for the right code. Each guess uses up a try before it's compared, so guesses
    sent at the same moment can't get past the limit."""
    key = _code_key(email)
    async with redis.pipeline(transaction=True) as pipe:
        pipe.hincrby(key, "tries", 1)
        pipe.hget(key, "hash")
        tries, stored = await pipe.execute()
    if stored is None or tries > get_settings().recovery_login_code_max_tries:
        await redis.delete(key)  # also removes the bare counter hincrby made for a missing code
        return False
    if not hmac.compare_digest(stored.decode(), _code_hash(email, code)):
        return False
    await redis.delete(key)
    return True


def on_my_counters(counter_column, staff: StaffAccount) -> ColumnElement[bool]:
    """Scopes a query to the staff member's counter, or to every counter for a supervisor."""
    if staff.service_counter_id is not None:
        return counter_column == staff.service_counter_id
    return counter_column.is_not(None)


async def email_code(redis: Redis, email: str, what: str) -> None:
    """Emails a one-time code ("sign-in code", or a code a walk-in reads out at the counter).
    429 past the hourly limit, 503 if the email can't go out, and then the code doesn't count."""
    code = await issue_login_code(redis, email)
    if code is None:
        raise HTTPException(429, "We've sent several codes to this email. Try again in an hour.")
    minutes = get_settings().recovery_login_code_ttl_minutes
    try:
        await send_email(
            email,
            f"Your {what} is {code}",
            f"Your lost and found {what} is {code}. It works for {minutes} minutes.\n\n"
            "If you didn't ask for it, you can ignore this email.",
        )
    except Exception as e:  # mail server down, slow or not set up
        log.error("code email failed: %s", type(e).__name__)  # no address: it's personal
        await refund_login_code(redis, email)
        raise HTTPException(503, "We couldn't send the email. Try again in a minute.") from e


async def verified_account(session: AsyncSession, email: str) -> uuid.UUID:
    """The account for an email that just passed a code check, made or marked verified. One
    statement, so two checks at the same moment can't both insert the email."""
    account_id = await session.scalar(
        insert(PublicAccount)
        .values(email=email, is_email_verified=True)
        .on_conflict_do_update(
            index_elements=[func.lower(PublicAccount.email)], set_={"is_email_verified": True}
        )
        .returning(PublicAccount.id)
    )
    assert account_id is not None  # an upsert with RETURNING always gives back the row
    return account_id
