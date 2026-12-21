"""Sessions (CAPSTONE_ARCHITECTURE.md section 14).

A session is a random id in an HTTP-only cookie. Redis holds it under its sha256, so a copy of
Redis gives nobody a usable cookie, and deleting the key ends the session at once.
"""

import hashlib
import hmac
import logging
import re
import secrets
import uuid
from contextlib import suppress
from datetime import timedelta
from functools import cache
from typing import Annotated

from aiosmtplib import SMTPDataError, SMTPRecipientRefused, SMTPRecipientsRefused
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
from core.notify.letter import Letter

SESSION_COOKIE = "session"
RESET_LINK_MINUTES = 30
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
    return password, hash_password(password)


def hash_password(password: str) -> str:
    return _hasher.hash(password)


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


async def signed_in_staff(
    redis: Annotated[Redis, Depends(get_redis)],
    session: Session,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> StaffAccount:
    """The signed-in staff member, or 401. Re-checks is_active and the password on every request.
    Routes use CurrentStaff. Only the ones needed to choose a password use this."""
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


SignedInStaff = Annotated[StaffAccount, Depends(signed_in_staff)]


async def current_staff(staff: SignedInStaff) -> StaffAccount:
    """A signed-in staff member, or 403 while they still have the password we emailed."""
    if staff.must_change_password:
        raise HTTPException(403, "Choose your own password first.")
    return staff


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


async def send_email_or_503(to: str, subject: str, letter: Letter) -> None:
    try:
        await send_email(to, subject, letter)
    except Exception as e:  # mail server down, slow or not set up, or it refused this address
        # The mail server's codes, like "550 5.1.1", say why. No address or text: they're personal.
        reply = e.recipients[0] if isinstance(e, SMTPRecipientsRefused) else e
        code = getattr(reply, "code", 0)
        detail = re.search(r"\b[45]\.\d{1,3}\.\d{1,3}\b", str(getattr(reply, "message", "")))
        codes = [str(c) for c in (code, detail and detail[0]) if c]
        log.error("email failed: %s", " ".join([type(e).__name__, *codes]))
        # 5xx is a final no, so trying again won't help. 5.4.5 is our own daily sending limit.
        refused = isinstance(reply, SMTPDataError | SMTPRecipientRefused) and code >= 500
        if refused and "5.4.5" not in codes:
            message = "We couldn't send to this email address. Check it, or try a different one."
        else:
            message = "We couldn't send the email. Try again in a minute."
        raise HTTPException(503, message) from e


async def email_staff_password(email: str, password: str, subject: str, intro: str) -> None:
    """Emails the sign-in details. 503 if it can't go out."""
    letter = Letter(
        heading=subject,
        intro=f"{intro} Sign in with the details below, and you'll choose your own password.",
        details={"Email": email, "Temporary password": password},
        button=("Sign in", f"{get_settings().recovery_web_url}/staff/sign-in"),
        note="The temporary password stops working once you choose your own. Don't forward this "
        "email. If you didn't expect it, tell your supervisor.",
    )
    await send_email_or_503(email, subject, letter)


def _reset_key(token: str) -> str:
    return f"staff_password_reset:{hashlib.sha256(token.encode()).hexdigest()}"


async def new_reset_token(redis: Redis, session: AsyncSession, email: str) -> str | None:
    """A token for a password reset link. None unless it's an active counter staff member: the
    supervisor's password is an env var."""
    staff = await session.scalar(
        select(StaffAccount).where(
            StaffAccount.username == email,
            StaffAccount.role == "counter_staff",
            StaffAccount.is_active,
        )
    )
    if staff is None:
        return None
    token = secrets.token_urlsafe(32)
    # The mark ends the link if the password changes first, in any other way.
    value = f"{staff.id}:{_password_mark(staff)}"
    await redis.set(_reset_key(token), value, ex=RESET_LINK_MINUTES * 60)
    return token


async def use_reset_token(redis: Redis, session: AsyncSession, token: str) -> StaffAccount | None:
    """The account a reset link is for. Works once: reading the token deletes it."""
    staff_id, _, mark = (await redis.getdel(_reset_key(token)) or b"").decode().partition(":")
    staff = await session.get(StaffAccount, uuid.UUID(staff_id)) if staff_id else None
    if staff is None or not staff.is_active or mark != _password_mark(staff):
        return None
    return staff


async def email_reset_link(email: str, token: str) -> None:
    """Runs after the response, so how long it takes doesn't show which emails have an account."""
    with suppress(HTTPException):  # logged already
        await send_email_or_503(
            email,
            "Reset your password",
            Letter(
                heading="Reset your password",
                intro="Someone asked to reset the password of your lost and found staff account. "
                f"This link works once, for {RESET_LINK_MINUTES} minutes.",
                button=(
                    "Choose a new password",
                    f"{get_settings().recovery_web_url}/staff/reset-password?token={token}",
                ),
                note="If you didn't ask for this, you can ignore this email. Your password stays "
                "the same.",
            ),
        )


async def email_code(redis: Redis, email: str, what: str) -> None:
    """Emails a one-time code ("sign-in code", or a code a walk-in reads out at the counter).
    429 past the hourly limit, 503 if the email can't go out, and then the code doesn't count."""
    code = await issue_login_code(redis, email)
    if code is None:
        raise HTTPException(429, "We've sent several codes to this email. Try again in an hour.")
    minutes = get_settings().recovery_login_code_ttl_minutes
    try:
        await send_email_or_503(
            email,
            f"Your {what} is {code}",
            Letter(
                heading=f"Your {what}",
                intro=f"It works for {minutes} minutes.",
                details={"Code": code},
                note="If you didn't ask for it, you can ignore this email.",
            ),
        )
    except HTTPException:
        await refund_login_code(redis, email)
        raise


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
