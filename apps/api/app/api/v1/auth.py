import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, HTTPException, Request, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SESSION_COOKIE,
    CurrentPassenger,
    SignedInStaff,
    check_login_code,
    check_staff_password,
    email_code,
    email_reset_link,
    end_session,
    hash_password,
    new_reset_token,
    start_session,
    use_reset_token,
    verified_account,
)
from app.deps import Session, get_redis
from app.limits import limit_codes, limit_staff_logins, over_limit, visitor
from app.schemas.auth import (
    PassengerCodeRequest,
    PassengerMe,
    PassengerVerify,
    StaffForgotPassword,
    StaffLogin,
    StaffMe,
    StaffNewPassword,
    StaffResetPassword,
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
        must_change_password=staff.must_change_password,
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
    staff = await _checked_staff(request, session, redis, body.username, body.password)
    if staff is None:
        raise HTTPException(401, "That username and password don't match.")
    await _start_staff_session(response, redis, staff)
    return await _staff_me(session, staff)


def _tries_key(request: Request, username: str) -> str:
    # Per username and address: by username alone, anyone could lock staff out from afar.
    return f"staff_login_tries:{visitor(request)}:{username}"


async def _checked_staff(
    request: Request, session: AsyncSession, redis: Redis, username: str, password: str
) -> StaffAccount | None:
    """The account if the password is right. 429 after too many wrong ones."""
    settings = get_settings()
    tries = _tries_key(request, username)
    seconds = settings.recovery_staff_login_wait_minutes * 60
    if await over_limit(redis, tries, settings.recovery_staff_login_max_tries, seconds):
        raise HTTPException(429, "Too many wrong passwords. Wait a few minutes and try again.")
    staff = await check_staff_password(session, username, password)
    if staff is not None:
        await redis.delete(tries)  # only wrong passwords count
    return staff


async def _start_staff_session(response: Response, redis: Redis, staff: StaffAccount) -> None:
    lifetime = timedelta(hours=get_settings().recovery_staff_session_hours)
    _set_session_cookie(response, await start_session(redis, staff, lifetime), lifetime)


@router.post(
    "/staff/password",
    status_code=204,
    responses={
        403: {"description": "The supervisor's password is an environment variable"},
        409: {"description": "The current password is wrong, or the new one is the same"},
        429: {"description": "Too many wrong passwords"},
    },
)
async def change_staff_password(
    body: StaffNewPassword,
    request: Request,
    response: Response,
    staff: SignedInStaff,
    session: Session,
    redis: RedisDep,
) -> None:
    """Counter staff choose their own password. It ends their other sessions."""
    if staff.role == "supervisor":  # the next seed would put the old one back
        raise HTTPException(403, "Change this password in the server's settings.")
    current = body.current_password
    if await _checked_staff(request, session, redis, staff.username, current) is None:
        raise HTTPException(409, "The current password is wrong.")
    if body.new_password == current:
        raise HTTPException(409, "Choose a password that's different from the current one.")
    staff.password_hash = hash_password(body.new_password)
    staff.must_change_password = False
    await session.flush()
    await _start_staff_session(response, redis, staff)


@router.post(
    "/staff/forgot-password",
    status_code=204,
    dependencies=[Depends(limit_codes)],
    responses={429: {"description": "Too many links this hour, to this email or address"}},
)
async def forgot_staff_password(
    body: StaffForgotPassword, session: Session, redis: RedisDep, later: BackgroundTasks
) -> None:
    """Emails counter staff a link to choose a new password. The answer is the same when there's
    no such account, so it doesn't reveal who works here."""
    limit = get_settings().recovery_login_codes_per_email_hour
    if await over_limit(redis, f"staff_reset_links:{body.email}", limit, 3600):
        raise HTTPException(429, "We've sent several links to this email. Try again in an hour.")
    if token := await new_reset_token(redis, session, body.email):
        later.add_task(email_reset_link, body.email, token)


@router.post(
    "/staff/reset-password",
    status_code=204,
    responses={409: {"description": "The link has expired or was used"}},
)
async def reset_staff_password(
    body: StaffResetPassword, request: Request, session: Session, redis: RedisDep
) -> None:
    """Sets the password chosen from an emailed link, and ends all their sessions."""
    staff = await use_reset_token(redis, session, body.token)
    if staff is None:
        raise HTTPException(409, "This link has expired or was already used. Ask for a new one.")
    staff.password_hash = hash_password(body.new_password)
    staff.must_change_password = False
    # Wrong guesses before they gave up mustn't lock them out now.
    await redis.delete(_tries_key(request, staff.username))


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
async def staff_me(staff: SignedInStaff, session: Session) -> StaffMe:
    """The signed-in staff member, for the staff pages."""
    return await _staff_me(session, staff)
