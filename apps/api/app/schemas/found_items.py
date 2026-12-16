from pydantic import BaseModel


class FoundItemCreated(BaseModel):
    reference_code: str  # staff write this on the tag


class StaffHome(BaseModel):
    drafts_to_review: int  # waiting for the vision step or for staff to confirm
    oldest_draft_waiting_minutes: int | None  # a draft isn't searchable yet, so its age matters
