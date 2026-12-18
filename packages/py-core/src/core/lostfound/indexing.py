"""Background indexing and the sweeper (sections 8 and 13)."""

import asyncio
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, FoundItem, LostReport, ServiceCounter
from core.llm import get_embeddings
from core.lostfound.search import searchable


async def embed(text: str) -> list[float]:
    [vector] = await asyncio.to_thread(get_embeddings().embed_documents, [text])
    return vector


async def index_found_item(session: AsyncSession, item_id: uuid.UUID) -> bool:
    """Embeds a searchable item's public text. False if the item isn't searchable, or its text
    changed while embedding: the newer text's own job writes that vector."""
    text = await session.scalar(
        select(FoundItem.public_text).where(FoundItem.id == item_id, searchable())
    )
    if text is None:
        return False
    vector = await embed(text)
    written = await session.scalar(
        update(FoundItem)
        .where(FoundItem.id == item_id, FoundItem.public_text == text)
        .values(public_embedding=vector, embedding_model=get_settings().embedding_model)
        .returning(FoundItem.id)
    )
    return written is not None


async def index_lost_report(session: AsyncSession, report_id: uuid.UUID) -> list[uuid.UUID]:
    """Embeds an open report, once per embedding model. Returns the items to match again: those
    handed in after the report was filed whose own job ran before the report could be found. Only
    their job compares hidden details, so the report's job can't cover them. The caller commits,
    then queues them."""
    model = get_settings().embedding_model
    report = await session.scalar(
        select(LostReport).where(LostReport.id == report_id, LostReport.status == "open")
    )
    if report is None or (report.embedding is not None and report.embedding_model == model):
        return []
    vector = await embed(report.search_text or "")
    # Items before the report, the order matching locks them in.
    later = await session.scalars(
        select(FoundItem)
        .join(ServiceCounter, ServiceCounter.id == FoundItem.current_service_counter_id)
        .where(
            ServiceCounter.transit_operator_id == report.transit_operator_id,
            FoundItem.handed_in_at > report.created_at,
            searchable(),
        )
        .order_by(FoundItem.reference_code)
        .with_for_update(of=FoundItem)
    )
    items = list(later)
    for item in items:
        match_again(item)
    await session.flush()
    report.embedding, report.embedding_model = vector, model
    await session.flush()
    return [item.id for item in items]


def match_again(item: FoundItem) -> None:
    """The item's matching job has to run again, with fresh attempts. The caller commits, then
    queues index_and_match_found_item. The sweeper queues it if that fails."""
    item.matched_at = None
    item.match_failed_attempts = 0


async def stale_jobs(session: AsyncSession, now: datetime) -> Sequence[tuple[str, tuple]]:
    """(job name, job arguments) for work that waited too long: its job was lost, or queueing failed
    after the commit. Running a job twice is safe, since every job writes conditionally."""
    settings = get_settings()
    cutoff = now - timedelta(minutes=settings.recovery_sweeper_stale_minutes)
    waiting = FoundItem.updated_at < cutoff
    describe = select(FoundItem.id).where(waiting, FoundItem.status == "awaiting_description")
    index = select(FoundItem.id).where(
        waiting,
        searchable(),
        or_(
            FoundItem.matched_at.is_(None),
            # a model change leaves old vectors that can't be compared with new queries
            FoundItem.embedding_model.is_distinct_from(settings.embedding_model),
        ),
    )
    questions = select(FoundItem.id, FoundItem.latest_question_set_version).where(
        waiting,
        searchable(),
        FoundItem.current_question_set_version.is_(None),
    )
    reading = select(LostReport.id).where(
        LostReport.updated_at < cutoff, LostReport.status == "processing"
    )
    match = select(LostReport.id).where(
        LostReport.updated_at < cutoff,
        LostReport.status == "open",
        or_(
            LostReport.matched_at.is_(None),
            LostReport.embedding_model.is_distinct_from(settings.embedding_model),
        ),
    )
    judging = select(Claim.id).where(Claim.updated_at < cutoff, Claim.status == "judging_answers")
    return (
        [("describe_found_item", (str(i),)) for i in await session.scalars(describe)]
        + [("index_and_match_found_item", (str(i),)) for i in await session.scalars(index)]
        + [
            ("prepare_verification_questions", (str(i), version))
            for i, version in await session.execute(questions)
        ]
        + [("extract_lost_report", (str(i),)) for i in await session.scalars(reading)]
        + [("index_and_match_lost_report", (str(i),)) for i in await session.scalars(match)]
        + [("judge_claim_answers", (str(i),)) for i in await session.scalars(judging)]
    )
