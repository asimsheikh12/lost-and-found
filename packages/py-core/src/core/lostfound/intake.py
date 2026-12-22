"""Photo intake: photos and the staff note become a draft for staff to check (section 7).

describe (vision model, JSON) -> validate (pydantic) -> redact (code) -> draft. Traces of the
model call have no text or photos: it sees hidden details.
"""

import base64
import logging
import uuid

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt, encrypt
from core.db.models import FoundItem, FoundItemHiddenDetail, FoundItemPhoto
from core.llm import get_vision_model
from core.lostfound import custody
from core.lostfound.categories import CATEGORIES, DETAIL_KINDS, CategorySlug, DetailKind
from core.lostfound.guards import as_data, id_last4, leaking_fields
from core.lostfound.photos import read_photo
from core.prompts import load_prompt
from core.tracing import private_step

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3  # then staff get an empty draft and fill it in themselves


class HiddenDetail(BaseModel):
    detail_kind: DetailKind
    value: str = Field(min_length=1, max_length=200)


class VisionDraft(BaseModel):
    category_slug: CategorySlug
    colour: str = Field(min_length=1, max_length=50)
    brand: str | None = Field(default=None, max_length=50)
    public_summary: str = Field(min_length=1, max_length=200)
    found_location: str | None = Field(default=None, max_length=200)
    hidden_details: list[HiddenDetail] = Field(min_length=1, max_length=4)
    category_confidence: float = Field(ge=0, le=1)
    colour_confidence: float = Field(ge=0, le=1)


class TryAgainLater(Exception):
    """The model call failed and the item has attempts left. The worker retries after `seconds`."""

    def __init__(self, seconds: int) -> None:
        super().__init__(f"retry in {seconds}s")
        self.seconds = seconds


def _prompt() -> str:
    return (
        load_prompt("intake_vision")
        .replace("{categories}", ", ".join(CATEGORIES))
        .replace("{detail_kinds}", ", ".join(DETAIL_KINDS))
    )


async def _ask_model(images: list[bytes], note: str) -> VisionDraft:
    """One call with every photo and the note; one more if the answer doesn't validate."""
    model = get_vision_model().bind(response_format={"type": "json_object"})
    note_text = f"Staff note: {as_data('note', note)}" if note else "No staff note."
    messages: list[BaseMessage] = [
        SystemMessage(_prompt()),
        HumanMessage(
            [
                {"type": "text", "text": note_text},
                *(
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/jpeg;base64,{base64.b64encode(i).decode()}"
                        },
                    }
                    for i in images
                ),
            ]
        ),
    ]
    for attempt in range(2):
        with private_step("describe-photos", "generation") as record:
            reply = await model.ainvoke(messages)
            record(reply)
            try:
                return VisionDraft.model_validate_json(reply.text)
            except ValidationError as e:
                if attempt:
                    raise
                # include_input=False: the error goes back to the model, never the values to logs.
                errors = e.errors(include_input=False, include_url=False)
        messages += [
            reply,
            HumanMessage(f"Invalid answer: {errors}. Send one valid JSON object."),
        ]
    raise AssertionError("unreachable")


def _redact(draft: VisionDraft) -> tuple[dict, list[HiddenDetail], bool]:
    """Public fields with any leaked hidden detail removed, the hidden details with ID numbers cut
    to their last 4 digits, and whether anything was removed."""
    hidden = [
        HiddenDetail(detail_kind=d.detail_kind, value=id_last4(d.value))
        if d.detail_kind == "id_number_last4"
        else d
        for d in draft.hidden_details
    ]
    public: dict[str, str | None] = {
        "public_summary": draft.public_summary,
        "colour": draft.colour,
        "brand": draft.brand,
        "found_location": draft.found_location,
    }
    leaked = leaking_fields(public, [(d.detail_kind, d.value) for d in hidden])
    for name in leaked:
        public[name] = None
    if public["public_summary"] is None:  # rebuilt from fields that are already safe
        category = CATEGORIES[draft.category_slug].display_name.lower()
        words = [public["colour"], public["brand"], category]
        summary = " ".join(w for w in words if w)
        public["public_summary"] = summary[0].upper() + summary[1:]
    return public, hidden, bool(leaked)


async def describe_found_item(session: AsyncSession, item_id: uuid.UUID) -> None:
    """Writes the draft and moves the item to awaiting_review. Raises TryAgainLater after a
    failed model call with attempts left. Does nothing if the item was already described."""
    item = await session.get(FoundItem, item_id)
    if item is None or item.status != "awaiting_description":
        return
    note = decrypt(item.staff_note_encrypted) if item.staff_note_encrypted else ""

    try:
        # Inside the try: a photo the worker can't read counts as a failed attempt too.
        keys = await session.scalars(
            select(FoundItemPhoto.storage_key)
            .where(FoundItemPhoto.found_item_id == item_id)
            .order_by(FoundItemPhoto.created_at)
        )
        images = [await read_photo(key) for key in keys]
        with private_step("describe-found-item", item_id=str(item_id)):
            draft = await _ask_model(images, note)
    except Exception as e:  # unreadable photo, timeout, rate limit, or two invalid answers
        log.warning(
            "vision failed for %s: %s", item_id, type(e).__name__
        )  # no content: it's private
        attempts = item.vision_failed_attempts + 1
        if attempts >= MAX_ATTEMPTS:
            await custody.finish_description(session, item_id, {}, failed=True)
            return
        await session.execute(
            update(FoundItem)
            .where(FoundItem.id == item_id, FoundItem.status == "awaiting_description")
            .values(vision_failed_attempts=FoundItem.vision_failed_attempts + 1)
        )
        await session.commit()
        raise TryAgainLater(60 * attempts) from e

    public, hidden, redacted = _redact(draft)
    fields = {
        "category_slug": draft.category_slug,
        **public,
        "vision_confidence": {
            "category": draft.category_confidence,
            "colour": draft.colour_confidence,
        },
        "has_redaction_warning": redacted,
    }
    if await custody.finish_description(session, item_id, fields):
        session.add_all(
            FoundItemHiddenDetail(
                found_item_id=item_id, detail_kind=d.detail_kind, value_encrypted=encrypt(d.value)
            )
            for d in hidden
        )
        await session.flush()
