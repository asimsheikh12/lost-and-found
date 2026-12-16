import logging
from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from redis.asyncio import Redis
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SESSION_COOKIE,
    CurrentPassenger,
    CurrentStaff,
    check_login_code,
    check_staff_password,
    end_session,
    issue_login_code,
    refund_login_code,
    start_session,
)
from app.deps import get_redis, get_session
from app.schemas.auth import (
    PassengerCodeRequest,
    PassengerMe,
    PassengerVerify,
    StaffLogin,
    StaffMe,
)
from core.config import get_settings
from core.db.models import PublicAccount, ServiceCounter, StaffAccount, TransitOperator
from core.notify.email import send_email

router = APIRouter(prefix="/auth", tags=["auth"])
log = logging.getLogger(__name__)

Session = Annotated[AsyncSession, Depends(get_session, scope="function")]
RedisDep = Annotated[Redis, Depends(get_redis)]


async def _staff_me(session: AsyncSession, staff: StaffAccount) -> StaffMe:
    operator_name, counter_name = (
        await session.execute(
            select(TransitOperator.name, ServiceCounter.display_name)
            .select_from(TransitOperator)
            .outerjoin(ServiceCounter, ServiceCounter.id == staff.service_counter_id)
            .where(TransitOperator.id == staff.transit_operator_id)
        )
    ).one()
    return StaffMe(
        username=staff.username,
        role=staff.role,
        operator_name=operator_name,
        counter_name=counter_name,
    )


@router.post("/staff/login", response_model=StaffMe)
async def staff_login(
    body: StaffLogin, response: Response, session: Session, redis: RedisDep
) -> StaffMe:
    """Signs a staff member in and sets the session cookie."""
    staff = await check_staff_password(session, body.username, body.password)
    if staff is None:
        raise HTTPException(401, "That username and password don't match.")
    lifetime = timedelta(hours=get_settings().recovery_staff_session_hours)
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
    responses={
        429: {"description": "Three codes were already sent to this email this hour"},
        503: {"description": "The email couldn't be sent"},
    },
)
async def passenger_code(body: PassengerCodeRequest, redis: RedisDep) -> None:
    """Emails a sign-in code. Works for any email: the account is made when the code is used."""
    code = await issue_login_code(redis, body.email)
    if code is None:
        raise HTTPException(429, "We've sent several codes to this email. Try again in an hour.")
    minutes = get_settings().recovery_login_code_ttl_minutes
    try:
        await send_email(
            body.email,
            f"Your sign-in code is {code}",
            f"Your lost and found sign-in code is {code}. It works for {minutes} minutes.\n\n"
            "If you didn't ask for it, you can ignore this email.",
        )
    except Exception as e:  # mail server down, slow or not set up
        log.error("sign-in email failed: %s", type(e).__name__)  # no address: it's personal
        await refund_login_code(redis, body.email)
        raise HTTPException(503, "We couldn't send the email. Try again in a minute.") from e


@router.post("/public/verify", response_model=PassengerMe)
async def passenger_verify(
    body: PassengerVerify, response: Response, session: Session, redis: RedisDep
) -> PassengerMe:
    """Checks the code, makes or verifies the account, and sets the session cookie."""
    if not await check_login_code(redis, body.email, body.code):
        raise HTTPException(401, "That code is wrong or has expired. Ask for a new one.")
    # One statement, so two verifies at the same moment can't both insert the email.
    account_id = await session.scalar(
        insert(PublicAccount)
        .values(email=body.email, is_email_verified=True)
        .on_conflict_do_update(
            index_elements=[func.lower(PublicAccount.email)], set_={"is_email_verified": True}
        )
        .returning(PublicAccount.id)
    )
    account = await session.get_one(PublicAccount, account_id)
    lifetime = timedelta(days=get_settings().recovery_public_session_days)
    _set_session_cookie(response, await start_session(redis, account, lifetime), lifetime)
    return PassengerMe(email=account.email)


@router.get("/public/me", response_model=PassengerMe)
async def passenger_me(passenger: CurrentPassenger) -> PassengerMe:
    """The signed-in passenger."""
    return PassengerMe(email=passenger.email)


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
