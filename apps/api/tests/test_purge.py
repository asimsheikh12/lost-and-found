"""Personal data is deleted or blanked once its time is up, and not before."""

import uuid
from datetime import timedelta

import pytest
from langchain_core.messages import HumanMessage
from langgraph.checkpoint.postgres.aio import AsyncPostgresSaver
from pydantic import ValidationError
from sqlalchemy import func, select, text, update

from core.config import Settings, get_settings
from core.crypto import encrypt
from core.db.models import (
    AccessEvent,
    AssistantConversation,
    Claim,
    ClaimAnswer,
    FoundItem,
    FoundItemHiddenDetail,
    FoundItemPhoto,
    LostReport,
    MatchCandidate,
    Notification,
    PublicAccount,
    ServiceCounter,
    TransitOperator,
)
from core.lostfound import photos, purge
from core.lostfound.assistant import build_assistant
from core.lostfound.purge import purge_expired_personal_data
from tests import factories
from tests.test_claim_flow import sign_in
from tests.test_item_lifecycle import APPROVE
from tests.test_staff_claims import make_claim, make_item

JUST = timedelta(minutes=1)


def ago(days, less=timedelta(0)):
    return func.now() - timedelta(days=days) + less


async def age(session, model, columns, days, *where):
    """Runs the job with the date a minute short of its limit, then at the limit."""
    for less in (JUST, timedelta(0)):
        await session.execute(
            update(model).where(*where).values(dict.fromkeys(columns.split(), ago(days, less))),
            execution_options={"synchronize_session": False},
        )
        counts = await purge_expired_personal_data(session)
        session.expire_all()
        yield less == timedelta(0), counts


async def photo_of(session, item_id, **fields):
    key = await photos.save_photo(b"jpeg")
    return await factories.add(
        session, FoundItemPhoto(found_item_id=item_id, storage_key=key, upload_sha256="x", **fields)
    )


@pytest.fixture
async def op(db_session, counter_staff):
    return await db_session.get(TransitOperator, counter_staff.transit_operator_id)


@pytest.fixture
async def handed_over(client, db_session, counter_staff, photo_store, op):
    """(item id, claim id) of a wallet given back to its owner, with a photo and a match."""
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")
    report = await factories.add(
        db_session, factories.open_report(op, filed_by_staff_id=counter_staff.id)
    )
    await factories.add(
        db_session,
        MatchCandidate(
            found_item_id=item.id,
            lost_report_id=report.id,
            status="dismissed_by_staff",
            model_reason_encrypted=encrypt("Both say Priya Sharma."),
        ),
    )
    await photo_of(db_session, item.id)
    ids = item.id, claim.id
    assert (await client.post(f"/claims/{ids[1]}/decision", json=APPROVE)).status_code == 204
    db_session.expire_all()
    return ids


async def secrets(session):
    rows = [
        await session.scalar(select(column))
        for column in (
            FoundItemHiddenDetail.value_encrypted,
            ClaimAnswer.answer_encrypted,
            ClaimAnswer.verdict_reason_encrypted,
            MatchCandidate.model_reason_encrypted,
        )
    ]
    return [value is not None for value in rows]


async def test_photos_and_secrets_go_together(
    client, db_session, counter_staff, handed_over, photo_store
):
    _, claim_id = handed_over
    await db_session.refresh(counter_staff)
    still_here = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    other_id = still_here.id
    await photo_of(db_session, other_id)
    leaves = FoundItemPhoto.delete_at.is_not(None)
    async for due, counts in age(db_session, FoundItemPhoto, "delete_at", 0, leaves):
        assert counts["photos"] == int(due)
        assert len(list(photo_store.iterdir())) == (1 if due else 2)  # the other item keeps its own
        gone = select(FoundItemHiddenDetail.value_encrypted).where(
            FoundItemHiddenDetail.found_item_id != other_id
        )
        assert (await db_session.scalar(gone) is None) == due
        if not due:
            assert all(await secrets(db_session))
    kept = select(FoundItemHiddenDetail.value_encrypted).where(
        FoundItemHiddenDetail.found_item_id == other_id
    )
    assert await db_session.scalar(kept) is not None
    claim = await db_session.get(Claim, claim_id)
    assert claim.status == "approved" and claim.decision_reason  # supervisors still need it
    [answer] = await db_session.scalars(select(ClaimAnswer))
    assert answer.answer_encrypted is None and answer.verdict_reason_encrypted is None
    assert answer.answer_verdict == "partly_correct"  # kept for the metrics
    assert await db_session.scalar(select(MatchCandidate.model_reason_encrypted)) is None

    await db_session.commit()
    view = (await client.get(f"/staff/claims/{claim_id}")).json()  # the page still opens
    assert view["status"] == "approved" and view["answers"][0]["hidden_detail"] is None


async def test_a_photo_that_cant_be_deleted_is_tried_again(db_session, handed_over, monkeypatch):
    await db_session.execute(update(FoundItemPhoto).values(delete_at=ago(1)))
    real = purge.delete_photo

    async def refuse(key):
        raise PermissionError

    monkeypatch.setattr(purge, "delete_photo", refuse)
    assert (await purge_expired_personal_data(db_session))["photos"] == 0
    assert not any(await secrets(db_session))  # these don't wait for the file
    monkeypatch.setattr(purge, "delete_photo", real)
    assert (await purge_expired_personal_data(db_session))["photos"] == 1
    assert (await purge_expired_personal_data(db_session))["photos"] == 0


@pytest.mark.parametrize(
    ("category", "operator_days", "kept"),
    [("id_document", 180, 7), ("id_document", 5, 5), ("wallet", 180, 180)],
)
async def test_id_documents_go_sooner(
    client, db_session, counter_staff, photo_store, op, category, operator_days, kept
):
    op.photo_retention_days = operator_days
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    item.category_slug = category
    claim = await make_claim(db_session, item, "a@example.com")
    photo = await photo_of(db_session, item.id)
    await db_session.commit()
    body = APPROVE | {"proof_items_checked": ["collector_id_matches_document"]}
    body = body if category == "id_document" else APPROVE
    response = await client.post(f"/claims/{claim.id}/decision", json=body)
    assert response.status_code == 204, response.text

    now = await db_session.scalar(select(func.now()))
    await db_session.refresh(photo)
    assert photo.delete_at - now == timedelta(days=kept)


async def test_collector_details_follow_the_operators_period(db_session, handed_over, op):
    op.collector_data_retention_days = 20
    async for due, counts in age(db_session, Claim, "closed_at", 20):
        claim = await db_session.scalar(select(Claim))
        details = (claim.collector_name, claim.collector_id_type, claim.collector_id_last4)
        assert (details == (None, None, None)) == due and all(details) != due
        assert (claim.decision_reason is None) == due
        assert counts["claims"] == int(due) and claim.proof_items_checked


async def test_a_rejected_claims_reason_goes_too(client, db_session, counter_staff):
    item = await make_item(db_session, counter_staff.service_counter_id, counter_staff)
    claim = await make_claim(db_session, item, "a@example.com")
    body = {
        "decision": "reject",
        "rejection_reason_code": "proof_did_not_match",
        "decision_reason": "Said Priya Verma, the card says Sharma",
    }
    response = await client.post(f"/claims/{claim.id}/decision", json=body)
    assert response.status_code == 204, response.text
    async for due, _ in age(db_session, Claim, "closed_at", 90):
        assert (await db_session.scalar(select(Claim.decision_reason)) is None) == due


async def test_a_closed_reports_text_goes_and_its_dates_stay(client, db_session, redis, op):
    asha = await sign_in(client, db_session, redis, "asha@example.com")
    words = {
        "reporter_id": asha.id,
        "original_text": "Priya's brown wallet",
        "english_text": "Priya's brown wallet",
        "specific_details": {"written_name": "Priya"},
        "search_text": "wallet Priya",
        "embedding": [0.1] * 384,
    }
    old = factories.open_report(op, status="withdrawn", closed_at=func.now(), **words)
    report_id = (await factories.add(db_session, old)).id
    open_id = (await factories.add(db_session, factories.open_report(op, **words))).id
    await db_session.execute(
        update(LostReport).where(LostReport.id == open_id).values(created_at=ago(900))
    )

    closed = LostReport.id == report_id
    async for due, counts in age(db_session, LostReport, "closed_at", 90, closed):
        report = await db_session.get(LostReport, report_id)
        blanked = [getattr(report, name) is None for name in words if name != "reporter_id"]
        assert blanked == [due] * 5 and counts["reports"] == int(due)
        assert ("priya" in report.search_text_tsv) != due and report.closed_at
    assert (await db_session.get(LostReport, open_id)).original_text
    assert (await purge_expired_personal_data(db_session))["reports"] == 0  # nothing left to do

    await db_session.commit()
    mine = {r["id"]: r["text"] for r in (await client.get("/lost-reports/mine")).json()}
    assert mine == {str(report_id): None, str(open_id): "Priya's brown wallet"}


async def test_only_unconfirmed_drafts_lose_their_note(db_session, counter_staff):
    counter = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    note = {"staff_note_encrypted": encrypt("PAN card inside")}
    await factories.add(db_session, factories.draft_item(counter, **note))
    async for due, _ in age(db_session, FoundItem, "created_at handed_in_at", 7):
        assert (await db_session.scalar(select(FoundItem.staff_note_encrypted)) is None) == due


async def test_old_messages_and_addresses_go(db_session, op, counter_staff):
    staff_id, counter_id = counter_staff.id, counter_staff.service_counter_id
    account = await factories.add(db_session, PublicAccount(email="a@example.com"))
    report = await factories.add(db_session, factories.open_report(op, reporter_id=account.id))
    message = Notification(
        public_account_id=account.id,
        channel="email",
        message_template="report_expired",
        template_data={},
        lost_report_id=report.id,
        dedupe_key="k",
        delivery_status="pending",
    )
    await factories.add(db_session, message)
    async for due, counts in age(db_session, Notification, "created_at", 180):
        assert counts["notifications"] == int(due)
        assert await db_session.scalar(select(func.count()).select_from(Notification)) == 1 - due

    # A trigger lets nobody change this log's dates, so each row is made with its age.
    counter = await db_session.get(ServiceCounter, counter_id)
    item = await factories.add(db_session, factories.draft_item(counter))
    for less in (JUST, timedelta(0)):
        seen = {"staff_account_id": staff_id, "action": "viewed_photo"}
        event = AccessEvent(
            **seen, found_item_id=item.id, ip_address="203.0.113.7", created_at=ago(180, less)
        )
        await factories.add(db_session, event)
    assert (await purge_expired_personal_data(db_session))["ip addresses"] == 1
    rows = select(AccessEvent.ip_address).order_by(AccessEvent.created_at)
    assert [ip is None for ip in await db_session.scalars(rows)] == [True, False]


async def test_a_chat_goes_with_its_messages(db_session, database_url):
    """With LangGraph's real tables, so a new version that renames them fails here."""

    async def messages(chat_id):
        counts = [
            await db_session.scalar(
                text(f"SELECT count(*) FROM {name} WHERE thread_id = :id"), {"id": str(chat_id)}
            )
            for name in ("checkpoints", "checkpoint_blobs", "checkpoint_writes")
        ]
        return all(counts), any(counts)

    old, new = uuid.uuid4(), uuid.uuid4()
    async with AsyncPostgresSaver.from_conn_string(get_settings().psycopg_url) as saver:
        graph = build_assistant(saver)
        for chat_id in (old, new):
            saved = await graph.aupdate_state(
                {"configurable": {"thread_id": str(chat_id)}},
                {"messages": [HumanMessage("my name is Priya")]},
                as_node="__start__",
            )
            await saver.aput_writes(saved, [("messages", "half a reply")], "task")
            chat = AssistantConversation(id=chat_id, anonymous_device_id="x")
            await factories.add(db_session, chat)
        try:
            mine = AssistantConversation.id == old
            async for due, counts in age(
                db_session, AssistantConversation, "last_message_at", 30, mine
            ):
                assert await messages(old) == (not due, not due)
                assert counts["chats"] == int(due)
            assert await messages(new) == (True, True)
            assert await db_session.scalar(select(AssistantConversation.id)) == new
        finally:
            await db_session.rollback()  # let go of the rows before deleting them for real
            for chat_id in (old, new):
                await saver.adelete_thread(str(chat_id))


def test_a_period_of_zero_days_is_refused():
    with pytest.raises(ValidationError):
        Settings(recovery_closed_report_retention_days=0)  # pyright: ignore[reportCallIssue]  # the other fields come from env vars
