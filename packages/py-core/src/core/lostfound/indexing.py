"""Background indexing and the sweeper (sections 8 and 13)."""

import asyncio
import uuid
from datetime import datetime, timedelta

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.db.models import Claim, FoundItem, LostReport
from core.llm import get_embeddings
from core.lostfound.search import searchable


async def index_found_item(session: AsyncSession, item_id: uuid.UUID) -> bool:
    """Embeds a searchable item's public text. False if the item isn't searchable, or its text
    changed while embedding: the newer text's own job writes that vector.

    shortcut: indexing only; matching against lost reports joins this job with reports
    (milestone 4), and then the job sets matched_at.
    """
    text = await session.scalar(
        select(FoundItem.public_text).where(FoundItem.id == item_id, searchable())
    )
    if text is None:
        return False
    [vector] = await asyncio.to_thread(get_embeddings().embed_documents, [text])
    written = await session.scalar(
        update(FoundItem)
        .where(FoundItem.id == item_id, FoundItem.public_text == text)
        .values(public_embedding=vector, embedding_model=get_settings().embedding_model)
        .returning(FoundItem.id)
    )
    return written is not None


async def stale_jobs(session: AsyncSession, now: datetime) -> list[tuple[str, tuple]]:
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
            FoundItem.public_embedding.is_(None),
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
    judging = select(Claim.id).where(Claim.updated_at < cutoff, Claim.status == "judging_answers")
    return (
        [("describe_found_item", (str(i),)) for i in await session.scalars(describe)]
        + [("index_found_item", (str(i),)) for i in await session.scalars(index)]
        + [
            ("prepare_verification_questions", (str(i), version))
            for i, version in await session.execute(questions)
        ]
        + [("extract_lost_report", (str(i),)) for i in await session.scalars(reading)]
        + [("judge_claim_answers", (str(i),)) for i in await session.scalars(judging)]
    )
