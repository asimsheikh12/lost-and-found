import uuid
from datetime import datetime

from pydantic import BaseModel, Field, field_validator


class TransferRow(BaseModel):
    reference_code: str
    summary: str | None
    shelf_location: str | None
    handed_in_at: datetime
    sent_at: datetime | None
    overdue: bool  # sent more than recovery_transfer_overdue_hours ago
    counter_id: uuid.UUID | None  # due: the central office to send it to
    counter_name: str  # due: the central office; arriving: the sender; sent: the destination


class TransferList(BaseModel):
    due: list[TransferRow]
    arriving: list[TransferRow]
    sent: list[TransferRow]


class SendTransfer(BaseModel):
    destination_service_counter_id: uuid.UUID


class OnShelf(BaseModel):
    """Where staff put the item, for receiving or cancelling a transfer."""

    shelf_location: str | None = Field(default=None, max_length=50)

    @field_validator("shelf_location")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        return v and v.strip() or None
