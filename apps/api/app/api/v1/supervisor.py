import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException

from app.auth import CurrentSupervisor, on_my_counters
from app.deps import Session
from app.schemas.supervisor import Overview
from core.db.models import FoundItem
from core.lostfound import limits, oversight

router = APIRouter(prefix="/supervisor", tags=["supervisor"])

NOT_FOUND: dict[int | str, dict[str, Any]] = {404: {"description": "Not found for your operator"}}


@router.get("/overview", response_model=Overview)
async def overview(staff: CurrentSupervisor, session: Session):
    """Stuck items and signs of misuse across my operator's counters."""
    return await oversight.overview(
        session,
        lambda column: on_my_counters(column, staff),
        staff.transit_operator_id,
        datetime.now(UTC),
    )


@router.post("/staff-accounts/{staff_id}/deactivate", status_code=204, responses=NOT_FOUND)
async def deactivate(staff_id: uuid.UUID, staff: CurrentSupervisor, session: Session):
    """Turns off a staff account at once. There's no route to turn it back on (section 5.5)."""
    try:
        found = await oversight.deactivate_staff(session, staff, staff_id)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    if not found:
        raise HTTPException(404, "No staff account with that id at your operator.")


@router.post("/public-accounts/{account_id}/clear-flag", status_code=204, responses=NOT_FOUND)
async def clear_flag(account_id: uuid.UUID, staff: CurrentSupervisor, session: Session):
    """Clears a flag after review. Claims closed before now no longer count towards a new one."""
    visible = on_my_counters(FoundItem.current_service_counter_id, staff)
    if not await limits.clear_flag(session, account_id, visible):
        raise HTTPException(404, "No flagged account with claims at your operator.")
