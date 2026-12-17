import uuid

from fastapi import APIRouter, HTTPException

from app.auth import CurrentPassenger
from app.deps import Session
from app.schemas.notifications import Alert
from core.notify import alerts

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[Alert])
async def my_alerts(passenger: CurrentPassenger, session: Session):
    """The passenger's alerts, newest first."""
    return await alerts.alerts_of(session, passenger)


@router.post(
    "/{alert_id}/read",
    status_code=204,
    responses={404: {"description": "No such alert of yours"}},
)
async def mark_read(alert_id: uuid.UUID, passenger: CurrentPassenger, session: Session):
    try:
        await alerts.mark_read(session, alert_id, passenger)
    except LookupError as e:
        raise HTTPException(404, "No such alert.") from e
