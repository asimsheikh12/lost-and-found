import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SESSION_COOKIE,
    CurrentPassenger,
    CurrentStaff,
    check_login_code,
    check_staff_password,
    email_code,
    end_session,
    start_session,
    verified_account,
)
from app.deps import Session, get_redis
from app.limits import limit_codes, limit_staff_logins, over_limit, visitor
from app.schemas.auth import (
    PassengerCodeRequest,
    PassengerMe,
    PassengerVerify,
    StaffLogin,
    StaffMe,
)
from core.config import get_settings
from core.db.models import PublicAccount, ServiceCounter, StaffAccount, TransitOperator
from core.lostfound import accounts

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger(__name__)

RedisDep = Annotated[Redis, Depends(get_redis)]


async def _staff_me(session: AsyncSession, staff: StaffAccount) -> StaffMe:
    operator_name, counter_name = (
        await session.execute(
            select(TransitOperator.name, ServiceCounter.display_name)
            .select_from(StaffAccount)
            .outerjoin(TransitOperator, TransitOperator.id == StaffAccount.transit_operator_id)
            .outerjoin(ServiceCounter, ServiceCounter.id == StaffAccount.service_counter_id)
            .where(StaffAccount.id == staff.id)
        )
    ).one()
    return StaffMe(
        username=staff.username,
        role=staff.role,
        operator_name=operator_name,
        counter_name=counter_name,
    )


@router.post(
    "/staff/login",
    response_model=StaffMe,
    dependencies=[Depends(limit_staff_logins)],
    responses={
        401: {"description": "Wrong username or password"},
        429: {"description": "Too many wrong passwords, or too many sign-ins from this address"},
    },
)
async def staff_login(
    body: StaffLogin, request: Request, response: Response, session: Session, redis: RedisDep
) -> StaffMe:
    """Signs a staff member in and sets the session cookie."""
    settings = get_settings()
    # Per username and address: by username alone, anyone could lock staff out from afar.
    tries = f"staff_login_tries:{visitor(request)}:{body.username}"
    seconds = settings.recovery_staff_login_wait_minutes * 60
    if await over_limit(redis, tries, settings.recovery_staff_login_max_tries, seconds):
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    staff = await check_staff_password(session, body.username, body.password)
    if staff is None:
        raise HTTPException(401, "That username and password don't match.")
    await redis.delete(tries)  # only wrong passwords count
    lifetime = timedelta(hours=settings.recovery_staff_session_hours)
    _set_session_cookie(response, await start_session(redis, staff, lifetime), lifetime)
    return await _staff_me(session, staff)


def _set_session_cookie(response: Response, session_id: str, lifetime: timedelta) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session_id,
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
    )


@router.post(
    "/public/code",
    status_code=204,
    dependencies=[Depends(limit_codes)],
    responses={
        429: {"description": "Too many codes this hour, to this email or from this address"},
        503: {"description": "The email couldn't be sent"},
    },
)
async def passenger_code(body: PassengerCodeRequest, redis: RedisDep) -> None:
    """Emails a sign-in code. Works for any email: the account is made when the code is used."""
    await email_code(redis, body.email, "sign-in code")


@router.post("/public/verify", response_model=PassengerMe)
async def passenger_verify(
    body: PassengerVerify, response: Response, session: Session, redis: RedisDep
) -> PassengerMe:
    """Checks the code, makes or verifies the account, and sets the session cookie."""
    if not await check_login_code(redis, body.email, body.code):
        raise HTTPException(401, "That code is wrong or has expired. Ask for a new one.")
    account = await session.get_one(PublicAccount, await verified_account(session, body.email))
    lifetime = timedelta(days=get_settings().recovery_public_session_days)
    _set_session_cookie(response, await start_session(redis, account, lifetime), lifetime)
    return PassengerMe(email=account.email)


@router.get("/public/me", response_model=PassengerMe)
async def passenger_me(passenger: CurrentPassenger) -> PassengerMe:
    """The signed-in passenger."""
    return PassengerMe(email=passenger.email)


@router.delete(
    "/public/me",
    status_code=204,
    responses={409: {"description": "A claim of theirs is still open"}},
)
async def delete_me(
    passenger: CurrentPassenger,
    response: Response,
    session: Session,
    redis: RedisDep,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> None:
    """Deletes the signed-in passenger's account and signs them out (section 16)."""
    try:
        await accounts.delete_account(session, passenger.id)
    except accounts.ClaimStillOpen as e:
        raise HTTPException(
            409, "One of your claims is still open. Withdraw it, or wait until it closes."
        ) from e
    await logout(response, redis, session_id)


@router.post("/logout", status_code=204)
async def logout(
    response: Response,
    redis: RedisDep,
    session_id: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
) -> None:
    """Ends the session, if there is one."""
    if session_id:
        await end_session(redis, session_id)
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=True, samesite="lax")


@router.get("/staff/me", response_model=StaffMe)
async def staff_me(staff: CurrentStaff, session: Session) -> StaffMe:
    """The signed-in staff member, for the staff pages."""
    return await _staff_me(session, staff)
