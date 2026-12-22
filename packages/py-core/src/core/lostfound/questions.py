"""Verification questions (CAPSTONE_ARCHITECTURE.md section 10): one fixed set per item version.

Hidden details reach the model here, inside a worker job, and never leave it. If the model is
down or answers badly, every question comes from the category templates, so claims never wait
on the model.
"""

import logging
import uuid
from collections.abc import Iterable

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.crypto import decrypt
from core.db.models import FoundItem, FoundItemHiddenDetail
from core.llm import get_chat_model
from core.lostfound import custody
from core.lostfound.categories import CATEGORIES
from core.lostfound.guards import leaks
from core.prompts import load_prompt
from core.tracing import private_step

log = logging.getLogger(__name__)

MAX_QUESTIONS = 4
# Most specific first: a serial number proves more than a description of the marks.
SPECIFICITY = (
    "serial_number",
    "id_number_last4",
    "written_name",
    "lock_screen",
    "contents",
    "marks",
    "other",
)


def most_specific(details: Iterable[FoundItemHiddenDetail]) -> list[FoundItemHiddenDetail]:
    """The hidden details that get a question, most specific first."""
    return sorted(details, key=lambda d: SPECIFICITY.index(d.detail_kind))[:MAX_QUESTIONS]


class _Questions(BaseModel):
    questions: list[str]


class _LeakCheck(BaseModel):
    reveals: list[bool]


async def _ask[T: BaseModel](prompt: str, text: str, schema: type[T]) -> T:
    # temperature 0: the same item should get the same questions and verdicts
    model = get_chat_model().bind(response_format={"type": "json_object"}, temperature=0)
    with private_step(prompt.replace("_", "-"), "generation") as record:
        reply = await model.ainvoke([SystemMessage(load_prompt(prompt)), HumanMessage(text)])
        record(reply)
        return schema.model_validate_json(reply.text)


async def write_questions(
    category_slug: str, public_summary: str, details: list[tuple[str, str]]
) -> list[tuple[str, str]]:
    """(question, source) for each (detail_kind, value). A question that fails the code or the
    model leak check gets the category's template for its detail kind, with no second try."""
    templates = CATEGORIES[category_slug].question_templates
    fallback = [(templates[kind], "template") for kind, _ in details]
    if not details:
        return []
    try:
        listed = "\n".join(f"{i}. ({kind}) {value}" for i, (kind, value) in enumerate(details, 1))
        text = f"Public description: {public_summary}\nHidden details:\n{listed}"
        generated = (await _ask("verify_questions", text, _Questions)).questions
        if len(generated) != len(details):
            raise ValueError("one question per detail expected")
        pairs = "\n".join(
            f"{i}. Question: {q}\n   Answer: {value}"
            for i, (q, (_, value)) in enumerate(zip(generated, details, strict=True), 1)
        )
        reveals = (await _ask("verify_leak_check", pairs, _LeakCheck)).reveals
        if len(reveals) != len(details):
            raise ValueError("one verdict per question expected")
    except Exception as e:  # timeout, rate limit, invalid answer: templates are always safe
        log.warning("question writing failed: %s", type(e).__name__)  # no content: it's private
        return fallback
    return [
        template if revealed or leaks(q, value, kind) else (q, "generated")
        for template, q, revealed, (kind, value) in zip(
            fallback, generated, reveals, details, strict=True
        )
    ]


async def prepare_verification_questions(
    session: AsyncSession, item_id: uuid.UUID, version: int
) -> bool:
    """Writes question set `version` and makes it current. False if a newer version was handed
    out since (its own job writes that one) or this one is already current."""
    item = await session.get(FoundItem, item_id)
    if (
        item is None
        or item.latest_question_set_version != version
        or item.current_question_set_version == version
    ):
        return False
    rows = await session.scalars(
        select(FoundItemHiddenDetail).where(
            FoundItemHiddenDetail.found_item_id == item_id,
            FoundItemHiddenDetail.removed_at.is_(None),
            FoundItemHiddenDetail.value_encrypted.is_not(None),
        )
    )
    chosen = most_specific(rows)
    details = [(d.detail_kind, decrypt(d.value_encrypted)) for d in chosen if d.value_encrypted]
    with private_step("prepare-questions", item_id=str(item_id)):
        written = await write_questions(
            item.category_slug or "other", item.public_summary or "", details
        )
    questions = [(d.id, q, source) for d, (q, source) in zip(chosen, written, strict=True)]
    return await custody.publish_question_set(session, item_id, version, questions)
