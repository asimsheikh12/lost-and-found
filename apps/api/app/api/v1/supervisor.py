import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from app.auth import CurrentSupervisor, email_staff_password, new_staff_password, on_my_counters
from app.deps import Session
from app.schemas.supervisor import NewStaff, Overview, StaffAccounts
from core.db.models import ServiceCounter
from core.lostfound import limits, oversight

router = APIRouter(prefix="/supervisor", tags=["supervisor"])

NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Not found"}}
NOT_SENT: dict[int | str, dict[str, Any]] = {
    503: {"description": "The email couldn't be sent, so nothing changed"}
}


@router.get("/overview", response_model=Overview)
async def overview(staff: CurrentSupervisor, session: Session):
    """Stuck items and signs of misuse across every counter."""
    return await oversight.overview(
        session,
        lambda column: on_my_counters(column, staff),
        datetime.now(UTC),
    )


@router.get("/staff-accounts", response_model=StaffAccounts)
async def staff_accounts(staff: CurrentSupervisor, session: Session):
    """Every staff account, and the counters new staff can work at."""
    counters = await session.scalars(select(ServiceCounter).order_by(ServiceCounter.display_name))
    return {
        "staff": await oversight.staff_accounts(session),
        "counters": [{"id": c.id, "display_name": c.display_name} for c in counters],
    }


@router.post(
    "/staff-accounts",
    status_code=204,
    responses=NOT_FOUND | NOT_SENT | {409: {"description": "The email already has an account"}},
)
async def create_staff(body: NewStaff, staff: CurrentSupervisor, session: Session):
    """Creates a counter staff account and emails them a temporary password."""
    password, password_hash = new_staff_password()
    try:
        counter = await oversight.create_counter_staff(
            session, body.email, body.service_counter_id, password_hash
        )
    except LookupError as e:
        raise HTTPException(404, "No counter with that id.") from e
    if counter is None:
        raise HTTPException(409, "That email already has a staff account.")
    # Before the commit, so an email that can't go out leaves no account behind.
    await email_staff_password(
        body.email,
        password,
        "Your lost and found staff account",
        f"You now have a staff account for {counter}.",
    )


@router.post(
    "/staff-accounts/{staff_id}/new-password",
    status_code=204,
    responses=NOT_FOUND | NOT_SENT | {409: {"description": "The account has no email"}},
)
async def new_password(staff_id: uuid.UUID, staff: CurrentSupervisor, session: Session):
    """Emails a counter staff member a new temporary password and signs them out everywhere."""
    password, password_hash = new_staff_password()
    username = await oversight.reset_staff_password(session, staff_id, password_hash)
    if username is None:
        raise HTTPException(404, "No active counter staff account with that id.")
    if "@" not in username:
        raise HTTPException(
            409,
            "This account has no email address. Add them again with their email, and deactivate "
            "this one.",
        )
    await email_staff_password(
        username,
        password,
        "Your new temporary password",
        "Your supervisor asked for a new password for you.",
    )


@router.post("/staff-accounts/{staff_id}/deactivate", status_code=204, responses=NOT_FOUND)
async def deactivate(staff_id: uuid.UUID, staff: CurrentSupervisor, session: Session):
    """Turns off a staff account at once. There's no route to turn it back on (section 5.5)."""
    try:
        found = await oversight.deactivate_staff(session, staff, staff_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    if not found:
        raise HTTPException(404, "No staff account with that id.")


@router.post("/public-accounts/{account_id}/clear-flag", status_code=204, responses=NOT_FOUND)
async def clear_flag(account_id: uuid.UUID, staff: CurrentSupervisor, session: Session):
    """Clears a flag after review. Claims closed before now no longer count towards a new one."""
    if not await limits.clear_flag(session, account_id):
        raise HTTPException(404, "No flagged account with that id.")
