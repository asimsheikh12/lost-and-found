import uuid
from datetime import datetime

from pydantic import BaseModel


class ItemSummary(BaseModel):
    """A found item as passengers see it. Only public fields: never hidden details or photos."""

    reference_code: str
    summary: str
    category_slug: str
    handed_in_at: datetime
    counter_name: str  # where to collect it: the destination while it's in transit
    in_transit: bool
    open_status: str  # "Open now" or the next opening time, in IST
    location_note: str
    map_url: str | None


class ServiceCounterOut(BaseModel):
    operator_id: uuid.UUID
    short_code: str
    display_name: str
    station_name: str
    operator_name: str
    open_status: str
