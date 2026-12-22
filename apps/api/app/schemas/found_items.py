import uuid
from datetime import datetime

from pydantic import BaseModel, Field

from core.db.models import DisposalMethod
from core.lostfound.categories import DetailKind


class FoundItemCreated(BaseModel):
    reference_code: str  # staff write this on the tag


class StaffHome(BaseModel):
    drafts_to_review: int  # waiting for the vision step or for staff to confirm
    oldest_draft_waiting_minutes: int | None  # a draft isn't searchable yet, so its age matters
    claims_to_decide: int  # answered claims on my counters, being judged or waiting for staff
    suggested_matches: int  # lost reports that might fit an item at my counters
    transfers_due: int  # items to send to the central office
    transfers_arriving: int  # items on their way to my counter


class HiddenDetailIn(BaseModel):
    detail_kind: DetailKind
    value: str = Field(min_length=1, max_length=200)


class CategoryOut(BaseModel):
    slug: str
    display_name: str
    min_details_for_likely_owner: int  # fewer hidden details, and no claim can reach it
    photo_can_be_public: bool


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
    public_photo_id: uuid.UUID | None = None  # the photo passengers may see


class PublicPhoto(BaseModel):
    photo_id: uuid.UUID | None  # null: passengers see no photo


class VoidDraft(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    # A confirmed item (supervisors only): the reference code of the record that stays.
    duplicate_of: str | None = Field(default=None, max_length=40)


class Dispose(BaseModel):
    reason: str = Field(min_length=1, max_length=500)  # staff only, never shown to passengers
    method: DisposalMethod


class InventoryItem(BaseModel):
    reference_code: str
    summary: str | None
    status: str
    shelf_location: str | None
    handed_in_at: datetime
    missing: bool
    overdue: bool
    open_claims: int


class ItemClaim(BaseModel):
    id: uuid.UUID
    claim_code: str
    status: str
    claimant: str  # masked email, or "Walk-in"
    system_recommendation: str | None


class StaffItem(BaseModel):
    reference_code: str
    summary: str | None
    category_slug: str | None
    photo_ids: list[uuid.UUID]
    public_photo_id: uuid.UUID | None  # the one passengers see
    photo_can_be_public: bool  # never for a phone, laptop, wallet or ID document
    status: str
    shelf_location: str | None
    handed_in_at: datetime
    counter_name: str
    destination_name: str | None
    sent_at: datetime | None
    overdue: bool
    missing_since: datetime | None
    claims_paused_since: datetime | None  # online claims refused until a supervisor resumes
    status_reason: str | None  # why it was disposed of or voided, staff only
    disposal_method: str | None
    duplicate_of: str | None  # reference code of the record that stays
    claims: list[ItemClaim]  # open claims
