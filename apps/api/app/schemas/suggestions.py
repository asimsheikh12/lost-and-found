import uuid
from datetime import date, datetime

from pydantic import BaseModel


class SuggestedMatch(BaseModel):
    """A found item and a lost report for staff to compare. Nothing about who sent the report."""

    id: uuid.UUID
    reference_code: str
    summary: str
    shelf_location: str | None
    found_location: str
    handed_in_at: datetime
    report_text: str | None
    report_english_text: str | None  # None when the model couldn't read the report
    lost_on: date | None
    lost_location: str | None
    reported_after_hand_in: bool  # then staff compare public details only, like the model did
    reason: str | None  # None: the model check failed, so staff compare the two themselves
