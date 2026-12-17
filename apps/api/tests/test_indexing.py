from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from core.config import get_settings
from core.db.models import FoundItem
from core.lostfound import indexing
from core.lostfound.search import rrf
from tests import factories
from tests.conftest import FAKE_EMBEDDINGS


async def setup(db_session):
    op = await factories.add(db_session, factories.operator())
    counter = await factories.add(db_session, factories.counter(op, "RCK-1"))
    staff = await factories.add(db_session, factories.staff(op, "counter_staff", counter.id))
    return counter, staff


def test_rrf_ranks_items_in_both_lists_first():
    assert list(rrf([["a", "b"], ["c", "b"]], k=60)) == ["b", "a", "c"]


async def test_search_finds_items_by_meaning_and_by_keyword(client, db_session):
    counter, staff = await setup(db_session)
    navy = FAKE_EMBEDDINGS.embed_query("navy backpack")
    meaning = await factories.add(
        db_session,
        factories.held_item(counter, staff, public_summary="Dark blue bag", public_embedding=navy),
    )
    keyword = await factories.add(
        db_session, factories.held_item(counter, staff, public_summary="Wildcraft navy backpack")
    )
    await factories.add(
        db_session, factories.draft_item(counter, public_summary="Blue bag", public_embedding=navy)
    )
    umbrella = FAKE_EMBEDDINGS.embed_query("purple umbrella")  # unrelated: below the floor
    await factories.add(
        db_session,
        factories.held_item(
            counter, staff, public_summary="Purple umbrella", public_embedding=umbrella
        ),
    )

    results = (await client.get("/search", params={"q": "navy backpack"})).json()

    assert {r["reference_code"] for r in results} == {
        meaning.reference_code,
        keyword.reference_code,
    }


async def test_indexing_embeds_searchable_items_only(db_session, monkeypatch):
    monkeypatch.setattr(indexing, "get_embeddings", lambda: FAKE_EMBEDDINGS)
    counter, staff = await setup(db_session)
    held = await factories.add(db_session, factories.held_item(counter, staff))
    draft = await factories.add(db_session, factories.draft_item(counter))

    assert await indexing.index_found_item(db_session, held.id)
    assert not await indexing.index_found_item(db_session, draft.id)

    await db_session.refresh(held)
    expected = FAKE_EMBEDDINGS.embed_documents([held.public_text])[0]
    assert list(held.public_embedding) == pytest.approx(expected, rel=1e-5)  # stored as float32
    assert held.embedding_model == get_settings().embedding_model


async def test_indexing_drops_a_vector_of_text_that_changed_meanwhile(db_session, monkeypatch):
    counter, staff = await setup(db_session)
    held = await factories.add(db_session, factories.held_item(counter, staff))

    async def staff_edit_during_embedding(fn, texts):
        await db_session.execute(
            update(FoundItem).where(FoundItem.id == held.id).values(public_summary="Edited")
        )
        return FAKE_EMBEDDINGS.embed_documents(texts)

    monkeypatch.setattr(indexing, "get_embeddings", lambda: FAKE_EMBEDDINGS)
    monkeypatch.setattr(indexing.asyncio, "to_thread", staff_edit_during_embedding)

    assert not await indexing.index_found_item(db_session, held.id)


async def test_sweeper_requeues_work_that_waited_too_long(db_session):
    counter, staff = await setup(db_session)
    now = datetime.now(UTC)
    old = now - timedelta(minutes=get_settings().recovery_sweeper_stale_minutes + 1)
    model = get_settings().embedding_model
    stuck_draft = await factories.add(
        db_session, factories.draft_item(counter, status="awaiting_description", updated_at=old)
    )
    await factories.add(db_session, factories.draft_item(counter, status="awaiting_description"))
    unindexed = await factories.add(db_session, factories.held_item(counter, staff, updated_at=old))
    old_model = await factories.add(
        db_session,
        factories.held_item(
            counter,
            staff,
            updated_at=old,
            public_embedding=[0.1] * 384,
            embedding_model="old",
            matched_at=old,
        ),
    )
    unmatched = await factories.add(
        db_session,
        factories.held_item(
            counter, staff, updated_at=old, public_embedding=[0.1] * 384, embedding_model=model
        ),
    )
    await factories.add(
        db_session,
        factories.held_item(
            counter,
            staff,
            updated_at=old,
            public_embedding=[0.1] * 384,
            embedding_model=model,
            matched_at=old,
        ),
    )

    assert sorted(await indexing.stale_jobs(db_session, now)) == sorted(
        [
            ("describe_found_item", (str(stuck_draft.id),)),
            ("index_and_match_found_item", (str(unindexed.id),)),
            ("index_and_match_found_item", (str(old_model.id),)),
            ("index_and_match_found_item", (str(unmatched.id),)),
        ]
    )
