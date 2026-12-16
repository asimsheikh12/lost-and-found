import uuid
from typing import Literal

from pydantic import BaseModel, Field

from core.lostfound.categories import DETAIL_KINDS


class FoundItemCreated(BaseModel):
    reference_code: str  # staff write this on the tag


class StaffHome(BaseModel):
    drafts_to_review: int  # waiting for the vision step or for staff to confirm
    oldest_draft_waiting_minutes: int | None  # a draft isn't searchable yet, so its age matters
    claims_to_decide: int  # answered claims on my counters, being judged or waiting for staff
    transfers_due: int  # items to send to the central office
    transfers_arriving: int  # items on their way to my counter


class HiddenDetailIn(BaseModel):
    detail_kind: Literal[DETAIL_KINDS]
    value: str = Field(min_length=1, max_length=200)


class CategoryOut(BaseModel):
    slug: str
    display_name: str


class DraftOut(BaseModel):
    """A draft as staff review it. Hidden details are here, so every listing is logged."""

    reference_code: str
    is_describing: bool  # the vision step is running; fields come later
    waiting_minutes: int
    category_slug: str | None
    colour: str | None
    brand: str | None
    public_summary: str | None
    found_location: str | None
    shelf_location: str | None
    vision_confidence: dict[str, float] | None
    has_redaction_warning: bool
    vision_failed: bool  # the vision step gave up: staff fill in the fields
    photo_ids: list[uuid.UUID]
    hidden_details: list[HiddenDetailIn]
    duplicate_of: str | None  # "LF-2026-00398 at Rajiv Chowk ..." when a photo matches


class DraftList(BaseModel):
    drafts: list[DraftOut]
    categories: list[CategoryOut]


class ConfirmDraft(BaseModel):
    category_slug: str
    colour: str | None = Field(default=None, max_length=50)
    brand: str | None = Field(default=None, max_length=50)
    public_summary: str = Field(min_length=1, max_length=200)
    found_location: str = Field(min_length=1, max_length=200)
    shelf_location: str | None = Field(default=None, max_length=50)
    hidden_details: list[HiddenDetailIn] = Field(max_length=10)


class VoidDraft(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
