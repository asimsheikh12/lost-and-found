import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class ItemSummary(BaseModel):
    """A found item as passengers see it. Only public fields: never hidden details."""

    reference_code: str
    summary: str
    category_slug: str
    handed_in_at: datetime
    counter_name: str  # where to collect it: the destination while it's in transit
    in_transit: bool
    open_status: str  # "Open now" or the next opening time, in IST
    location_note: str
    map_url: str | None
    has_photo: bool = False  # staff chose one to show, at /items/{reference_code}/photo


class ItemPage(ItemSummary):
    """The item page. The extra fields are only ever set for a passenger with a match on it."""

    your_match: Literal["possible", "not_mine"] | None
    staff_locating: bool  # marked missing from its shelf
    delayed: bool  # its transfer is overdue


class ServiceCounterOut(BaseModel):
    operator_id: uuid.UUID
    short_code: str
    display_name: str
    station_name: str
    operator_name: str
    open_status: str
