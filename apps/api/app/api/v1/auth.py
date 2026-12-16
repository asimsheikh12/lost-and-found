from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import (
    SESSION_COOKIE,
    CurrentStaff,
    check_staff_password,
    end_session,
    start_session,
)
from app.deps import get_redis, get_session
from app.schemas.auth import StaffLogin, StaffMe
from core.config import get_settings
from core.db.models import ServiceCounter, StaffAccount, TransitOperator

router = APIRouter(prefix="/auth", tags=["auth"])

Session = Annotated[AsyncSession, Depends(get_session)]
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
    response.set_cookie(
        SESSION_COOKIE,
        await start_session(redis, staff, lifetime),
        max_age=int(lifetime.total_seconds()),
        httponly=True,
        secure=True,
        samesite="lax",
    )
    return await _staff_me(session, staff)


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
